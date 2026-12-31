"""Local SQLite + FTS5/BM25 database builder and connection manager."""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import threading
import time
import weakref
from pathlib import Path

from .cache import _register_db_reset, get_data_dir, get_index_path
from .normalize import (
    normalize_act_name,
    normalize_act_name_with_year,
    normalize_chapter_number,
    normalize_section_number,
)
from .progress import ProgressBar, emit_status, format_size

_SCHEMA_VERSION = "1"
_STATE_LOCK = threading.Lock()
_BUILD_LOCK = threading.Lock()
_GENERATION = 0
_THREAD_LOCAL = threading.local()
_TRACKED_HANDLES: list[tuple[weakref.ReferenceType[threading.Thread], sqlite3.Connection]] = []
_API_RESET_CALLBACKS: list = []


def get_generation() -> int:
    """Return the current connection/index invalidation generation counter."""
    with _STATE_LOCK:
        return _GENERATION


def _get_thread_conns() -> dict[str, sqlite3.Connection]:
    """Return this thread's connection map, closing stale handles after a reset."""
    with _STATE_LOCK:
        current_gen = _GENERATION
    local_gen = getattr(_THREAD_LOCAL, "generation", -1)
    conns: dict[str, sqlite3.Connection] | None = getattr(_THREAD_LOCAL, "conns", None)
    if conns is None or local_gen != current_gen:
        if conns:
            for conn in list(conns.values()):
                try:
                    conn.close()
                except sqlite3.Error:
                    pass
            conns.clear()
        conns = {}
        _THREAD_LOCAL.conns = conns
        _THREAD_LOCAL.generation = current_gen
        _THREAD_LOCAL.active_conn = None
    return conns


def register_reset_callback(callback) -> None:
    """Register a hook cleared whenever SQLite connections are reset."""
    with _STATE_LOCK:
        if callback not in _API_RESET_CALLBACKS:
            _API_RESET_CALLBACKS.append(callback)


def reset_connections() -> None:
    """Close this thread's and dead threads' SQLite handles; signal live threads to reopen."""
    global _GENERATION
    me = threading.current_thread()
    to_close: list[sqlite3.Connection] = []
    with _STATE_LOCK:
        _GENERATION += 1
        current_gen = _GENERATION
        callbacks = list(_API_RESET_CALLBACKS)
        still_live: list[tuple[weakref.ReferenceType[threading.Thread], sqlite3.Connection]] = []
        for tref, conn in _TRACKED_HANDLES:
            owner = tref()
            if owner is None or owner is me or not owner.is_alive():
                to_close.append(conn)
            else:
                still_live.append((tref, conn))
        _TRACKED_HANDLES[:] = still_live
    conns: dict[str, sqlite3.Connection] | None = getattr(_THREAD_LOCAL, "conns", None)
    if conns:
        to_close.extend(conns.values())
        conns.clear()
    _THREAD_LOCAL.conns = {}
    _THREAD_LOCAL.active_conn = None
    _THREAD_LOCAL.generation = current_gen
    seen_ids: set[int] = set()
    for conn in to_close:
        cid = id(conn)
        if cid in seen_ids:
            continue
        seen_ids.add(cid)
        try:
            conn.close()
        except sqlite3.Error:
            pass
    for cb in callbacks:
        try:
            cb()
        except Exception:
            pass


_register_db_reset(reset_connections)


def _create_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE acts (
            act_id TEXT PRIMARY KEY,
            act_name TEXT NOT NULL,
            name_norm TEXT NOT NULL,
            name_year_norm TEXT NOT NULL,
            year INTEGER,
            act_number TEXT,
            enactment_date TEXT,
            act_definition TEXT,
            status TEXT NOT NULL,
            repealed_by TEXT,
            replaced_by TEXT,
            text_source TEXT,
            source_file TEXT,
            output_file TEXT,
            total_sections INTEGER NOT NULL,
            supplementary_counts TEXT
        );
        CREATE INDEX idx_acts_name_norm ON acts(name_norm);
        CREATE INDEX idx_acts_status ON acts(status);
        CREATE INDEX idx_acts_year ON acts(year);

        CREATE TABLE sections (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            act_id TEXT NOT NULL,
            act_name TEXT NOT NULL,
            year INTEGER,
            status TEXT NOT NULL,
            section_number TEXT NOT NULL,
            section_number_norm TEXT NOT NULL,
            section_number_compact TEXT NOT NULL,
            section_title TEXT NOT NULL,
            chapter_number TEXT NOT NULL,
            chapter_number_norm TEXT NOT NULL,
            chapter_title TEXT NOT NULL,
            text TEXT NOT NULL
        );
        CREATE INDEX idx_sec_act_num ON sections(act_id, section_number_norm);
        CREATE INDEX idx_sec_act_compact ON sections(act_id, section_number_compact);
        CREATE INDEX idx_sec_act_ch ON sections(act_id, chapter_number_norm);
        CREATE INDEX idx_sec_act_id ON sections(act_id);

        CREATE VIRTUAL TABLE sections_fts USING fts5(
            section_title,
            text,
            act_name,
            content='sections',
            content_rowid='id',
            tokenize='porter unicode61'
        );

        CREATE TABLE mappings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            direction TEXT NOT NULL,
            mapping_id TEXT,
            lookup_key TEXT NOT NULL,
            lookup_key_norm TEXT NOT NULL,
            status TEXT,
            mapping_statement TEXT,
            source_json TEXT NOT NULL,
            target_json TEXT NOT NULL
        );
        CREATE INDEX idx_map_dir_key ON mappings(direction, lookup_key_norm);
        """
    )


def build_index(force: bool = False, *, progress: bool = True) -> Path:
    """Build (or rebuild) the local SQLite FTS5 database for fast offline queries.

    The database is built automatically the first time you run a lookup or search.
    Call this explicitly only if you want to pre-warm or force a rebuild.

    Parameters
    ----------
    force:
        If ``True``, rebuild the SQLite index from scratch even if it exists.
    progress:
        If ``True`` (default), print build progress to ``sys.stderr`` (never ``stdout``).

    Returns
    -------
    pathlib.Path
        Path to the SQLite database file (always in a writable cache folder).
    """
    data_dir = get_data_dir(require_exists=True)
    idx_path = get_index_path(data_dir)
    if idx_path.is_file() and not force:
        return idx_path

    # Close cached handles and bump generation so dependent caches refresh cleanly.
    reset_connections()

    t0 = time.monotonic()
    emit_status(f"Building SQLite FTS5 search index -> {idx_path}", enabled=progress)

    idx_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_fd, tmp_name = tempfile.mkstemp(prefix=".corpus_", suffix=".db.tmp", dir=str(idx_path.parent))
    os.close(tmp_fd)
    tmp_path = Path(tmp_name)

    sec_bar = None
    conn = sqlite3.connect(str(tmp_path))
    try:
        conn.execute("PRAGMA journal_mode = OFF")
        conn.execute("PRAGMA synchronous = OFF")
        _create_schema(conn)

        # Load acts.jsonl
        acts_rows = []
        with (data_dir / "acts.jsonl").open("r", encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                a = json.loads(line)
                acts_rows.append(
                    (
                        a["act_id"],
                        a["act_name"],
                        normalize_act_name(a["act_name"]),
                        normalize_act_name_with_year(a["act_name"]),
                        a.get("year"),
                        str(a.get("act_number") or ""),
                        a.get("enactment_date"),
                        a.get("act_definition"),
                        a.get("status") or "",
                        a.get("repealed_by"),
                        a.get("replaced_by"),
                        a.get("text_source"),
                        a.get("source_file"),
                        a.get("output_file"),
                        int(a.get("total_sections") or 0),
                        json.dumps(a.get("supplementary_counts") or {}, ensure_ascii=False),
                    )
                )
        conn.executemany(
            """
            INSERT INTO acts (
                act_id, act_name, name_norm, name_year_norm, year, act_number,
                enactment_date, act_definition, status, repealed_by, replaced_by,
                text_source, source_file, output_file, total_sections, supplementary_counts
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            acts_rows,
        )
        emit_status(f"  [1/4] acts.jsonl ({len(acts_rows):,} Acts)", enabled=progress)

        # Load sections.jsonl
        sec_path = data_dir / "sections.jsonl"
        sec_bar = ProgressBar(
            "  [2/4] sections.jsonl",
            total=sec_path.stat().st_size if sec_path.is_file() else None,
            enabled=progress,
        )
        sec_bar.start()
        sec_batch = []
        sec_count = 0
        with sec_path.open("rb") as f:
            for raw_line in f:
                sec_bar.update(len(raw_line))
                line = raw_line.decode("utf-8")
                if not line.strip():
                    continue
                s = json.loads(line)
                sn_raw = str(s.get("section_number") or "")
                sn_norm = normalize_section_number(sn_raw)
                cn_raw = str(s.get("chapter_number") or "")
                cn_norm = normalize_chapter_number(cn_raw)
                sec_batch.append(
                    (
                        s["act_id"],
                        s.get("act_name") or "",
                        s.get("year"),
                        s.get("status") or "",
                        sn_raw,
                        sn_norm,
                        sn_norm.replace("-", ""),
                        s.get("section_title") or "",
                        cn_raw,
                        cn_norm,
                        s.get("chapter_title") or "",
                        s.get("text") or "",
                    )
                )
                sec_count += 1
                if len(sec_batch) >= 2000:
                    conn.executemany(
                        """
                        INSERT INTO sections (
                            act_id, act_name, year, status, section_number,
                            section_number_norm, section_number_compact,
                            section_title, chapter_number, chapter_number_norm,
                            chapter_title, text
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        sec_batch,
                    )
                    sec_batch.clear()
        if sec_batch:
            conn.executemany(
                """
                INSERT INTO sections (
                    act_id, act_name, year, status, section_number,
                    section_number_norm, section_number_compact,
                    section_title, chapter_number, chapter_number_norm,
                    chapter_title, text
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                sec_batch,
            )
        sec_bar.finish(f"{sec_count:,} sections")

        # Build FTS5 inverted index from sections content table
        emit_status("  [3/4] Indexing full-text search (SQLite FTS5)...", enabled=progress)
        conn.execute("INSERT INTO sections_fts(sections_fts) VALUES('rebuild')")

        # Load mappings.jsonl
        map_rows = []
        with (data_dir / "mappings.jsonl").open("r", encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                m = json.loads(line)
                lk_raw = str(m.get("lookup_key") or "")
                map_rows.append(
                    (
                        m.get("direction") or "",
                        m.get("id"),
                        lk_raw,
                        normalize_section_number(lk_raw),
                        m.get("status"),
                        m.get("mapping_statement"),
                        json.dumps(m.get("source") or {}, ensure_ascii=False),
                        json.dumps(m.get("target") or {}, ensure_ascii=False),
                    )
                )
        conn.executemany(
            """
            INSERT INTO mappings (
                direction, mapping_id, lookup_key, lookup_key_norm,
                status, mapping_statement, source_json, target_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            map_rows,
        )
        emit_status(f"  [4/4] mappings.jsonl ({len(map_rows):,} mappings)", enabled=progress)

        conn.executemany(
            "INSERT INTO meta(key, value) VALUES (?, ?)",
            [
                ("schema_version", _SCHEMA_VERSION),
                ("data_dir", str(data_dir)),
            ],
        )
        conn.commit()
        conn.close()
        # Atomic swap (no unlink gap)
        tmp_path.replace(idx_path)
    except Exception:
        if sec_bar is not None:
            sec_bar.abort()
        try:
            conn.close()
        except Exception:
            pass
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise

    idx_size = format_size(idx_path.stat().st_size) if idx_path.is_file() else ""
    emit_status(
        f"Search index ready in {time.monotonic() - t0:.1f}s ({idx_size}) -> {idx_path}",
        enabled=progress,
    )
    return idx_path


def get_connection() -> sqlite3.Connection:
    """Return a thread-local SQLite connection (building the index if needed)."""
    conns = _get_thread_conns()
    active: sqlite3.Connection | None = getattr(_THREAD_LOCAL, "active_conn", None)
    if active is not None:
        return active
    data_dir = get_data_dir(require_exists=True)
    idx_path = get_index_path(data_dir)
    key = str(idx_path)
    conn = conns.get(key)
    if conn is not None:
        _THREAD_LOCAL.active_conn = conn
        return conn
    if not idx_path.is_file():
        with _BUILD_LOCK:
            if not idx_path.is_file():
                build_index(force=False)
        # build_index() calls reset_connections(); refresh thread-local map.
        conns = _get_thread_conns()
    # Each thread owns its own connection; check_same_thread=False only lets
    # reset_connections() close handles left behind by threads that have exited.
    conn = sqlite3.connect(str(idx_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conns[key] = conn
    _THREAD_LOCAL.active_conn = conn
    owner_ref = weakref.ref(threading.current_thread())
    dead_conns: list[sqlite3.Connection] = []
    with _STATE_LOCK:
        still_live: list[tuple[weakref.ReferenceType[threading.Thread], sqlite3.Connection]] = []
        for tref, hconn in _TRACKED_HANDLES:
            owner = tref()
            if owner is None or not owner.is_alive():
                dead_conns.append(hconn)
            else:
                still_live.append((tref, hconn))
        still_live.append((owner_ref, conn))
        _TRACKED_HANDLES[:] = still_live
    for dconn in dead_conns:
        try:
            dconn.close()
        except sqlite3.Error:
            pass
    return conn


def get_indexed_counts(idx_path: Path) -> dict[str, int] | None:
    """Read row counts directly from an existing SQLite index without rebuilding it."""
    if not idx_path.is_file():
        return None
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(str(idx_path))
        return {
            "acts": int(conn.execute("SELECT COUNT(*) FROM acts").fetchone()[0]),
            "sections": int(conn.execute("SELECT COUNT(*) FROM sections").fetchone()[0]),
            "mappings": int(conn.execute("SELECT COUNT(*) FROM mappings").fetchone()[0]),
        }
    except sqlite3.Error:
        return None
    finally:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass
