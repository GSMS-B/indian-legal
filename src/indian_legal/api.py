"""Public Python API for querying the Indian Legal Central Acts Corpus."""

from __future__ import annotations

import csv
import difflib
import heapq
import json
import os
import random
import sqlite3
import tempfile
import threading
from pathlib import Path
from typing import Any, Iterable, Iterator, NamedTuple, Sequence

from .aliases import ACT_ALIASES
from .cache import get_data_dir, load_act_json
from .db import get_connection, get_generation, register_reset_callback
from .progress import emit_status, format_size
from .exceptions import (
    ActNotFoundError,
    AmbiguousActError,
    ChapterNotFoundError,
    CorpusNotFoundError,
    InvalidDirectionError,
    SectionNotFoundError,
)
from .normalize import (
    chapter_number_candidates,
    escape_fts_query,
    is_act_id,
    make_citation,
    normalize_act_name,
    normalize_act_name_with_year,
    normalize_section_number,
    parse_act_references,
    section_number_candidates,
)

# Allowlist for "currently active law" filtering (safer than blocklists when new statuses appear).
ACTIVE_STATUSES = frozenset({"in_force", "constitutional"})
INACTIVE_SECTION_STATUSES = frozenset({"omitted", "repealed"})
VALID_SUPPLEMENTARY_KINDS = frozenset(
    {"footnotes", "schedules", "annexures", "appendices", "forms"}
)
_INITIALS_STOPWORDS = frozenset({"the", "of", "and", "for", "in", "act"})

VALID_DIRECTIONS = InvalidDirectionError.VALID_DIRECTIONS
_DIRECTION_ACTS: dict[str, tuple[str, str]] = {
    "bns_to_ipc": ("2023-45", "1860-45"),
    "ipc_to_bns": ("1860-45", "2023-45"),
    "bnss_to_crpc": ("2023-46", "1974-2"),
    "crpc_to_bnss": ("1974-2", "2023-46"),
    "bsa_to_iea": ("2023-47", "1872-1"),
    "iea_to_bsa": ("1872-1", "2023-47"),
}


def _row_to_act(row: sqlite3.Row) -> dict:
    return {
        "act_id": row["act_id"],
        "act_name": row["act_name"],
        "year": row["year"],
        "act_number": row["act_number"],
        "enactment_date": row["enactment_date"],
        "act_definition": row["act_definition"],
        "status": row["status"],
        "repealed_by": row["repealed_by"],
        "replaced_by": row["replaced_by"],
        "repealed_by_refs": parse_act_references(row["repealed_by"]),
        "replaced_by_refs": parse_act_references(row["replaced_by"]),
        "text_source": row["text_source"],
        "source_file": row["source_file"],
        "output_file": row["output_file"],
        "total_sections": row["total_sections"],
        "supplementary_counts": json.loads(row["supplementary_counts"] or "{}"),
    }


def _row_to_section(row: sqlite3.Row) -> dict:
    return {
        "act_id": row["act_id"],
        "act_name": row["act_name"],
        "year": row["year"],
        "status": row["status"],
        "section_number": row["section_number"],
        "section_title": row["section_title"],
        "chapter_number": row["chapter_number"],
        "chapter_title": row["chapter_title"],
        "citation": make_citation(row["act_name"], row["section_number"]),
        "text": row["text"],
    }


def list_acts(
    *,
    status: str | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    source: str | None = None,
) -> list[dict]:
    """List Central Acts in the corpus with optional filters.

    Parameters
    ----------
    status:
        Filter by exact status (``"in_force"``, ``"replaced"``, ``"repealed"``,
        ``"partly_repealed"``, ``"spent"``, ``"struck_down"``, ``"constitutional"``).
    year_from, year_to:
        Inclusive enactment year range (e.g. ``year_from=2020, year_to=2026``).
    source:
        Filter by ``text_source`` (``"India Code"``, ``"Zenodo 5088102"``, or
        ``"Public web consolidation"``).

    Returns
    -------
    list[dict]
        Matching Act metadata dictionaries sorted by ``(year, act_id)``.
    """
    conn = get_connection()
    clauses: list[str] = []
    params: list = []
    if status is not None:
        clauses.append("status = ?")
        params.append(status.strip())
    if year_from is not None:
        clauses.append("year >= ?")
        params.append(int(year_from))
    if year_to is not None:
        clauses.append("year <= ?")
        params.append(int(year_to))
    if source is not None:
        clauses.append("text_source = ?")
        params.append(source.strip())

    sql = "SELECT * FROM acts"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY year ASC, act_id ASC"
    return [_row_to_act(r) for r in conn.execute(sql, params).fetchall()]


def _char_trigrams(text: str) -> frozenset[str]:
    """Return unique 3-char substrings for fast candidate pre-filtering."""
    s = f" {text} "
    if len(s) < 3:
        return frozenset((s,)) if s.strip() else frozenset()
    return frozenset(s[i : i + 3] for i in range(len(s) - 2))


def _make_initials(name_norm: str) -> str:
    """Build lowercase initials for an Act name, skipping common stop words."""
    parts = [tok[0] for tok in name_norm.split() if tok and tok not in _INITIALS_STOPWORDS]
    return "".join(parts)


class _ActEntry(NamedTuple):
    act_id: str
    name_norm: str
    name_year_norm: str
    tokens: frozenset[str]
    trigram_count: int
    year_sort: int
    is_active: bool


class _AliasEntry(NamedTuple):
    alias_norm: str
    entry_pos: int
    tokens: frozenset[str]
    trigram_count: int


class _ActIndex:
    """Lightweight pre-normalized in-memory index for fast ``resolve_act()`` lookups."""

    __slots__ = (
        "generation",
        "entries",
        "by_id",
        "by_name_year",
        "by_name",
        "by_initials",
        "trigram_postings",
        "alias_entries",
        "alias_trigram_postings",
    )

    def __init__(self, conn: sqlite3.Connection, generation: int) -> None:
        self.generation = generation
        rows = conn.execute(
            "SELECT act_id, name_norm, name_year_norm, year, status FROM acts"
        ).fetchall()
        entries: list[_ActEntry] = []
        by_id: dict[str, _ActEntry] = {}
        id_to_pos: dict[str, int] = {}
        by_name_year: dict[str, list[_ActEntry]] = {}
        by_name: dict[str, list[_ActEntry]] = {}
        by_initials: dict[str, list[_ActEntry]] = {}
        trigram_postings: dict[str, list[int]] = {}
        for idx_num, r in enumerate(rows):
            aid = r["act_id"]
            nn = r["name_norm"]
            ny = r["name_year_norm"]
            yr = int(r["year"] or 0)
            active = r["status"] in ACTIVE_STATUSES
            tris = _char_trigrams(nn) | _char_trigrams(ny)
            entry = _ActEntry(
                act_id=aid,
                name_norm=nn,
                name_year_norm=ny,
                tokens=frozenset(nn.split()) if nn else frozenset(),
                trigram_count=len(tris),
                year_sort=yr,
                is_active=active,
            )
            entries.append(entry)
            by_id[aid.upper()] = entry
            id_to_pos[aid.upper()] = idx_num
            by_name_year.setdefault(ny, []).append(entry)
            by_name.setdefault(nn, []).append(entry)
            initials = _make_initials(nn)
            if len(initials) >= 3:
                by_initials.setdefault(initials, []).append(entry)
            for tg in tris:
                trigram_postings.setdefault(tg, []).append(idx_num)

        for bucket in by_name_year.values():
            bucket.sort(key=lambda e: -e.year_sort)
        for bucket in by_name.values():
            bucket.sort(key=lambda e: (not e.is_active, -e.year_sort))
        for bucket in by_initials.values():
            bucket.sort(key=lambda e: (not e.is_active, -e.year_sort))

        # Index curated alias keys so typos in real shortcuts (e.g. "Arbitraton Act") resolve cleanly.
        alias_entries: list[_AliasEntry] = []
        alias_trigram_postings: dict[str, list[int]] = {}
        for alias_raw, target_id in ACT_ALIASES.items():
            pos = id_to_pos.get(target_id.upper())
            if pos is None:
                continue
            a_norm = normalize_act_name_with_year(alias_raw)
            if not a_norm:
                continue
            a_tris = _char_trigrams(a_norm)
            a_idx = len(alias_entries)
            alias_entries.append(
                _AliasEntry(
                    alias_norm=a_norm,
                    entry_pos=pos,
                    tokens=frozenset(a_norm.split()),
                    trigram_count=len(a_tris),
                )
            )
            for tg in a_tris:
                alias_trigram_postings.setdefault(tg, []).append(a_idx)

        self.entries = tuple(entries)
        self.by_id = by_id
        self.by_name_year = by_name_year
        self.by_name = by_name
        self.by_initials = by_initials
        # Convert postings to compact tuples after construction.
        self.trigram_postings = {k: tuple(v) for k, v in trigram_postings.items()}
        self.alias_entries = tuple(alias_entries)
        self.alias_trigram_postings = {k: tuple(v) for k, v in alias_trigram_postings.items()}


_ACT_INDEX_LOCK = threading.Lock()
_ACT_INDEX_CACHE: _ActIndex | None = None


def _reset_act_index() -> None:
    """Clear the cached lightweight Act index (invoked on DB/corpus resets)."""
    global _ACT_INDEX_CACHE
    with _ACT_INDEX_LOCK:
        _ACT_INDEX_CACHE = None


register_reset_callback(_reset_act_index)


def _get_act_index(conn: sqlite3.Connection) -> _ActIndex:
    global _ACT_INDEX_CACHE
    gen = get_generation()
    cached = _ACT_INDEX_CACHE
    if cached is not None and cached.generation == gen:
        return cached
    with _ACT_INDEX_LOCK:
        gen = get_generation()
        if _ACT_INDEX_CACHE is None or _ACT_INDEX_CACHE.generation != gen:
            _ACT_INDEX_CACHE = _ActIndex(conn, gen)
        return _ACT_INDEX_CACHE


def _hydrate_acts(conn: sqlite3.Connection, ranked: list[tuple[str, float, str]]) -> list[dict]:
    """Fetch full metadata rows only for the final ``top_k`` hits as fresh dicts."""
    if not ranked:
        return []
    ids = [aid for aid, _, _ in ranked]
    placeholders = ",".join("?" for _ in ids)
    rows = conn.execute(
        f"SELECT * FROM acts WHERE act_id IN ({placeholders})", ids
    ).fetchall()
    by_id = {r["act_id"]: r for r in rows}
    out: list[dict] = []
    for aid, score, match_type in ranked:
        row = by_id.get(aid)
        if row is not None:
            item = _row_to_act(row)
            item["score"] = round(score, 3)
            item["match_type"] = match_type
            out.append(item)
    return out


def resolve_act(query: str, *, top_k: int = 5) -> list[dict]:
    """Find candidate Acts matching an ``act_id``, acronym, or approximate name.

    Combines a curated alias table (``BNS``, ``IPC``, ``DPDP``, ``RTI``, etc.)
    with exact normalized matching and ``difflib`` fuzzy ranking. For topic-based
    questions (like ``"murder law"``), use ``search("murder")`` instead.

    Returns
    -------
    list[dict]
        Ranked Act dicts (each includes a ``score`` float from ``0.0`` to ``1.0``
        and ``match_type``). Returns ``[]`` if nothing scores reasonably close.
    """
    raw = str(query or "").strip()
    if not raw or top_k <= 0:
        return []
    conn = get_connection()
    idx = _get_act_index(conn)
    low = raw.lower()
    norm = normalize_act_name(raw)
    norm_yr = normalize_act_name_with_year(raw)

    picked: list[tuple[str, float, str]] = []
    seen: set[str] = set()

    def _push(act_id: str, score: float, match_type: str) -> None:
        if act_id in seen:
            return
        seen.add(act_id)
        picked.append((act_id, score, match_type))

    # 1. Exact act_id match (O(1))
    if is_act_id(raw):
        entry = idx.by_id.get(raw.upper())
        if entry is not None:
            _push(entry.act_id, 1.0, "act_id")
            return _hydrate_acts(conn, picked[:top_k])

    # 2. Curated alias match (O(1)) — respect explicit year (e.g. "Consumer Protection Act, 1986")
    has_year = any(tok.isdigit() and len(tok) == 4 for tok in norm_yr.split())
    alias_id = (
        ACT_ALIASES.get(low)
        or ACT_ALIASES.get(norm_yr)
        or (None if has_year else ACT_ALIASES.get(norm))
    )
    if alias_id and alias_id.upper() in idx.by_id:
        _push(idx.by_id[alias_id.upper()].act_id, 1.0, "alias")
        if len(picked) >= top_k:
            return _hydrate_acts(conn, picked[:top_k])

    # 3. Exact normalized name with year; also check (name_norm, year) when title omits year.
    yr_matches = idx.by_name_year.get(norm_yr, ())
    for entry in yr_matches:
        _push(entry.act_id, 0.99, "exact_name_year")
        if len(picked) >= top_k:
            return _hydrate_acts(conn, picked[:top_k])

    if has_year and not yr_matches:
        yr_tokens = [int(tok) for tok in norm_yr.split() if tok.isdigit() and len(tok) == 4]
        yr_val = yr_tokens[-1]
        for entry in idx.by_name.get(norm, ()):
            if entry.year_sort == yr_val:
                _push(entry.act_id, 0.99, "exact_name_year")
                if len(picked) >= top_k:
                    return _hydrate_acts(conn, picked[:top_k])

    for entry in idx.by_name.get(norm, ()):
        _push(entry.act_id, 0.97, "exact_name")
        if len(picked) >= top_k:
            return _hydrate_acts(conn, picked[:top_k])

    # 4. Fast substring scan + trigram pre-filtered SequenceMatcher scoring
    need = top_k - len(picked)
    if need > 0 and norm:
        entries = idx.entries
        tokens = frozenset(norm.split())
        n_tokens = len(tokens)
        len_norm = len(norm)
        eps = 1e-9

        # Min-heap of (final_score, year_sort, -order_idx, match_type, act_id)
        heap: list[tuple[float, int, int, str, str]] = []
        order_idx = 0

        # 4a. Check all substring hits first (ultra-fast C `in` check; scores >= 0.85)
        sub_seen: set[int] = set()
        for pos, e in enumerate(entries):
            if e.act_id in seen:
                continue
            r_norm = e.name_norm
            r_yr = e.name_year_norm
            if norm in r_norm or norm_yr in r_yr:
                sub_seen.add(pos)
                ratio = 0.85 + 0.1 * (len_norm / max(len(r_norm), 1))
                boost = 0.02 if e.is_active else 0.0
                final_score = min(ratio + boost, 0.96)
                item = (final_score, e.year_sort, -order_idx, "substring", e.act_id)
                order_idx += 1
                if len(heap) < need:
                    heapq.heappush(heap, item)
                elif item > heap[0]:
                    heapq.heapreplace(heap, item)

        # 4b. Retrieve top fuzzy candidates via character trigrams (ignores boilerplate misses)
        q_tris = _char_trigrams(norm) | _char_trigrams(norm_yr)
        postings = idx.trigram_postings
        counts: dict[int, int] = {}
        for tg in q_tris:
            plist = postings.get(tg)
            if plist is None:
                continue
            for pos in plist:
                counts[pos] = counts.get(pos, 0) + 1

        q_tri_n = len(q_tris)
        max_fuzzy = max(need * 4, 24)
        cand_scores: list[tuple[float, int]] = []
        for pos, shared in counts.items():
            if pos in sub_seen:
                continue
            e = entries[pos]
            if e.act_id in seen:
                continue
            # Dice similarity over character trigrams (handles typos + length differences cleanly)
            dice = (2.0 * shared) / (q_tri_n + e.trigram_count) if (q_tri_n + e.trigram_count) else 0.0
            if dice >= 0.15 or (n_tokens and (tokens & e.tokens)):
                cand_scores.append((dice, pos))

        # Keep only the strongest fuzzy candidates before calling expensive SequenceMatcher
        if len(cand_scores) > max_fuzzy:
            top_cands = heapq.nlargest(max_fuzzy, cand_scores)
        else:
            cand_scores.sort(reverse=True)
            top_cands = cand_scores

        # Reuse two SequenceMatcher instances so b2j is built once per query
        sm_base = difflib.SequenceMatcher(None, "", norm)
        sm_yr = difflib.SequenceMatcher(None, "", norm_yr)
        same_query = norm == norm_yr
        fuzzy_best: dict[int, tuple[float, str]] = {}

        for _, pos in top_cands:
            e = entries[pos]
            r_norm = e.name_norm
            r_yr = e.name_year_norm
            boost = 0.02 if e.is_active else 0.0
            cutoff_raw = 0.45 if len(heap) < need else max(0.45, heap[0][0] - boost)

            best = (len(tokens & e.tokens) / n_tokens) * 0.78 if n_tokens else 0.0
            target = max(cutoff_raw, best) - eps

            sm_base.set_seq1(r_norm)
            if sm_base.real_quick_ratio() >= target and sm_base.quick_ratio() >= target:
                s_base = sm_base.ratio()
                if s_base > best:
                    best = s_base
                    target = max(cutoff_raw, best) - eps

            if not (same_query and r_norm == r_yr):
                sm_yr.set_seq1(r_yr)
                if sm_yr.real_quick_ratio() >= target and sm_yr.quick_ratio() >= target:
                    s_yr = sm_yr.ratio()
                    if s_yr > best:
                        best = s_yr

            if best >= 0.45:
                final_score = min(best + boost, 0.96)
                prev = fuzzy_best.get(pos)
                if prev is None or final_score > prev[0]:
                    fuzzy_best[pos] = (final_score, "fuzzy")

        # 4c. Fuzzy match against indexed ACT_ALIASES keys (e.g. "Arbitraton Act")
        alias_counts: dict[int, int] = {}
        alias_postings = idx.alias_trigram_postings
        q_alias_tris = _char_trigrams(norm_yr)
        for tg in q_alias_tris:
            plist = alias_postings.get(tg)
            if plist is None:
                continue
            for a_idx in plist:
                alias_counts[a_idx] = alias_counts.get(a_idx, 0) + 1

        q_alias_tri_n = len(q_alias_tris)
        alias_cands: list[tuple[float, int]] = []
        alias_entries = idx.alias_entries
        tokens_yr = frozenset(norm_yr.split())
        for a_idx, shared in alias_counts.items():
            ae = alias_entries[a_idx]
            if ae.entry_pos in sub_seen or entries[ae.entry_pos].act_id in seen:
                continue
            denom = q_alias_tri_n + ae.trigram_count
            dice = (2.0 * shared) / denom if denom else 0.0
            if dice >= 0.25 or (tokens_yr and (tokens_yr & ae.tokens)):
                alias_cands.append((dice, a_idx))
        alias_cands.sort(reverse=True)
        for _, a_idx in alias_cands[:max_fuzzy]:
            ae = alias_entries[a_idx]
            e = entries[ae.entry_pos]
            boost = 0.02 if e.is_active else 0.0
            sm_yr.set_seq1(ae.alias_norm)
            if sm_yr.real_quick_ratio() >= 0.50 and sm_yr.quick_ratio() >= 0.50:
                s_alias = sm_yr.ratio()
                if s_alias >= 0.50:
                    final_score = min(s_alias + boost, 0.96)
                    prev = fuzzy_best.get(ae.entry_pos)
                    if prev is None or final_score > prev[0]:
                        fuzzy_best[ae.entry_pos] = (final_score, "alias_fuzzy")

        for pos, (final_score, mtype) in fuzzy_best.items():
            e = entries[pos]
            item = (final_score, e.year_sort, -order_idx, mtype, e.act_id)
            order_idx += 1
            if len(heap) < need:
                heapq.heappush(heap, item)
            elif item > heap[0]:
                heapq.heapreplace(heap, item)

        heap.sort(key=lambda x: (-x[0], -x[1], -x[2]))
        for final_score, _, _, mtype, aid in heap:
            _push(aid, final_score, mtype)

    # 5. Low-priority auto-generated initials fallback (resolve_act() ONLY; never get_act()).
    #    Scored strictly below the 0.45 fuzzy cutoff so result order stays descending
    #    and top_k=1 agrees with top_k=10.
    if len(picked) < top_k and norm and " " not in norm and norm.isalpha() and len(norm) >= 3:
        for entry in idx.by_initials.get(norm, ()):
            _push(entry.act_id, 0.44 if entry.is_active else 0.42, "initials")
            if len(picked) >= top_k:
                break

    return _hydrate_acts(conn, picked[:top_k])


def get_act(identifier: str, *, prefer_active: bool = True) -> dict:
    """Return metadata for a single Act by ``act_id``, acronym, or exact name.

    Handles duplicate base names across years (e.g. *Boilers Act* 1923 vs 2025):
    when ``prefer_active=True`` and exactly one matching Act is active
    (``in_force`` or ``constitutional``), that Act is returned. Otherwise
    ``AmbiguousActError`` is raised listing all matching ``act_id``s.
    """
    raw = str(identifier or "").strip()
    if not raw:
        raise ActNotFoundError(raw)
    conn = get_connection()

    # 1. Exact act_id
    if is_act_id(raw):
        row = conn.execute(
            "SELECT * FROM acts WHERE UPPER(act_id) = UPPER(?)", (raw,)
        ).fetchone()
        if row is not None:
            return _row_to_act(row)
        raise ActNotFoundError(raw)

    # 2. Curated alias (only ignore the year if the caller did NOT specify one!)
    low = raw.lower()
    norm_yr = normalize_act_name_with_year(raw)
    norm = normalize_act_name(raw)
    has_year = any(tok.isdigit() and len(tok) == 4 for tok in norm_yr.split())
    alias_id = ACT_ALIASES.get(low) or ACT_ALIASES.get(norm_yr) or (None if has_year else ACT_ALIASES.get(norm))
    if alias_id:
        row = conn.execute("SELECT * FROM acts WHERE act_id = ?", (alias_id,)).fetchone()
        if row is not None:
            return _row_to_act(row)

    # 3. If caller included a year (e.g. "Consumer Protection Act, 1986" or "Boilers Act 2025"),
    #    match with year first (and fall back to base name + exact year column).
    if has_year:
        exact_yr = conn.execute(
            "SELECT * FROM acts WHERE name_year_norm = ? ORDER BY year DESC", (norm_yr,)
        ).fetchall()
        if len(exact_yr) == 1:
            return _row_to_act(exact_yr[0])
        if len(exact_yr) > 1:
            active = [r for r in exact_yr if r["status"] in ACTIVE_STATUSES]
            if prefer_active and len(active) == 1:
                return _row_to_act(active[0])
            raise AmbiguousActError(raw, [_row_to_act(r) for r in exact_yr])

        # Also match records whose act_name omits the year (e.g. "Consumer Protection Act", year=2019)
        yr_tokens = [int(tok) for tok in norm_yr.split() if tok.isdigit() and len(tok) == 4]
        yr_val = yr_tokens[-1]
        by_base_and_yr = conn.execute(
            "SELECT * FROM acts WHERE name_norm = ? AND year = ? ORDER BY act_id ASC",
            (norm, yr_val),
        ).fetchall()
        if len(by_base_and_yr) == 1:
            return _row_to_act(by_base_and_yr[0])
        if len(by_base_and_yr) > 1:
            raise AmbiguousActError(raw, [_row_to_act(r) for r in by_base_and_yr])
        # Caller gave a specific year that doesn't match — do NOT return a different year silently!
        cands = resolve_act(raw, top_k=3)
        suggestions = [f"{c['act_id']} ({c['act_name']})" for c in cands]
        raise ActNotFoundError(raw, suggestions=suggestions)

    # 4. Match normalized base name (without year) — handles mixed year-in-title records
    exact_base = conn.execute(
        "SELECT * FROM acts WHERE name_norm = ? ORDER BY year DESC", (norm,)
    ).fetchall()
    if len(exact_base) == 1:
        return _row_to_act(exact_base[0])
    if len(exact_base) > 1:
        active = [r for r in exact_base if r["status"] in ACTIVE_STATUSES]
        if prefer_active and len(active) == 1:
            return _row_to_act(active[0])
        raise AmbiguousActError(raw, [_row_to_act(r) for r in exact_base])

    # Fallback: match name_year_norm even without explicit year token
    if not has_year:
        exact_yr = conn.execute(
            "SELECT * FROM acts WHERE name_year_norm = ? ORDER BY year DESC", (norm_yr,)
        ).fetchall()
        if len(exact_yr) == 1:
            return _row_to_act(exact_yr[0])
        if len(exact_yr) > 1:
            active = [r for r in exact_yr if r["status"] in ACTIVE_STATUSES]
            if prefer_active and len(active) == 1:
                return _row_to_act(active[0])
            raise AmbiguousActError(raw, [_row_to_act(r) for r in exact_yr])

    # 5. Suggestions via resolve_act
    cands = resolve_act(raw, top_k=3)
    suggestions = [f"{c['act_id']} ({c['act_name']})" for c in cands]
    raise ActNotFoundError(raw, suggestions=suggestions)


def list_chapters(act: str, *, prefer_active: bool = True) -> list[dict]:
    """Return ordered chapters and section counts for an Act.

    Returns ``[]`` if the Act has no chapter divisions in the corpus (449 of 917 Acts).
    """
    meta = get_act(act, prefer_active=prefer_active)
    conn = get_connection()
    rows = conn.execute(
        """
        SELECT chapter_number, chapter_title
        FROM sections
        WHERE act_id = ?
        ORDER BY id ASC
        """,
        (meta["act_id"],),
    ).fetchall()

    ordered: list[dict] = []
    seen_idx: dict[tuple[str, str], int] = {}
    for r in rows:
        cn = (r["chapter_number"] or "").strip()
        ct = (r["chapter_title"] or "").strip()
        if not cn and not ct:
            continue
        key = (cn, ct)
        if key not in seen_idx:
            seen_idx[key] = len(ordered)
            ordered.append(
                {
                    "act_id": meta["act_id"],
                    "chapter_number": cn,
                    "chapter_title": ct,
                    "section_count": 1,
                }
            )
        else:
            ordered[seen_idx[key]]["section_count"] += 1
    return ordered


def _lookup_single_section(
    conn: sqlite3.Connection,
    act_id: str,
    section_number: int | str,
) -> sqlite3.Row | None:
    cands = section_number_candidates(section_number)
    for cand in cands:
        compact = cand if cand.startswith("-") else cand.replace("-", "")
        row = conn.execute(
            """
            SELECT * FROM sections
            WHERE act_id = ? AND section_number_norm = ?
            ORDER BY id ASC LIMIT 1
            """,
            (act_id, cand),
        ).fetchone()
        if row is not None:
            return row
        row = conn.execute(
            """
            SELECT * FROM sections
            WHERE act_id = ? AND section_number_compact = ?
            ORDER BY id ASC LIMIT 1
            """,
            (act_id, compact),
        ).fetchone()
        if row is not None:
            return row
    return None


def get_section(
    act: str,
    section_number: int | str,
    *,
    strict: bool = True,
    prefer_active: bool = True,
) -> dict | None:
    """Fetch a single section (or Constitutional Article) by Act and section number.

    Accepts ``int`` or ``str`` section numbers (``103``, ``"103"``, ``"s. 103"``,
    ``"45-IA"``, ``"45IA"``). Raises ``SectionNotFoundError`` when missing if
    ``strict=True``; returns ``None`` if ``strict=False``.
    """
    meta = get_act(act, prefer_active=prefer_active)
    conn = get_connection()
    row = _lookup_single_section(conn, meta["act_id"], section_number)
    if row is not None:
        return _row_to_section(row)
    if not strict:
        return None
    all_nums = [
        r["section_number"]
        for r in conn.execute(
            "SELECT section_number FROM sections WHERE act_id = ?", (meta["act_id"],)
        ).fetchall()
    ]
    norm = normalize_section_number(section_number)
    suggestions = difflib.get_close_matches(norm, all_nums, n=5, cutoff=0.5)
    raise SectionNotFoundError(
        meta["act_id"],
        meta["act_name"],
        str(section_number),
        suggestions=suggestions,
    )


def get_sections(
    act: str,
    section_numbers: int | str | Sequence[int | str],
    *,
    strict: bool = False,
    prefer_active: bool = True,
) -> list[dict]:
    """Batch-fetch one or more sections from an Act while preserving input order.

    Accepts a single ``int``/``str`` (e.g. ``"103"`` — never iterated character
    by character) or a sequence of section numbers, always returning ``list[dict]``.
    When ``strict=False`` (default), missing section numbers are silently skipped.
    When ``strict=True``, raises ``SectionNotFoundError`` listing all missing numbers.
    """
    if isinstance(section_numbers, bool):
        raise TypeError("section_numbers must be an int, str, or sequence of section numbers, not bool.")
    if isinstance(section_numbers, (int, str)):
        items: Sequence[int | str] = [section_numbers]
    else:
        items = section_numbers
    meta = get_act(act, prefer_active=prefer_active)
    conn = get_connection()
    found: list[dict] = []
    missing: list[str] = []
    for sn in items:
        row = _lookup_single_section(conn, meta["act_id"], sn)
        if row is not None:
            found.append(_row_to_section(row))
        else:
            missing.append(str(sn))
    if strict and missing:
        raise SectionNotFoundError(meta["act_id"], meta["act_name"], missing)
    return found


def get_chapter(
    act: str,
    chapter_number: int | str,
    *,
    strict: bool = True,
    prefer_active: bool = True,
) -> list[dict]:
    """Fetch every section inside a chapter of an Act.

    Normalizes Roman numerals, digits, ``PART `` prefixes, trailing periods
    (``III.``), and extra spacing (``VII A``).
    """
    meta = get_act(act, prefer_active=prefer_active)
    conn = get_connection()
    chapters = list_chapters(meta["act_id"])
    if not chapters:
        if not strict:
            return []
        raise ChapterNotFoundError(
            meta["act_id"],
            meta["act_name"],
            str(chapter_number),
            has_chapters=False,
        )

    cands = chapter_number_candidates(chapter_number)
    rows: list[sqlite3.Row] = []
    for cand in cands:
        rows = conn.execute(
            """
            SELECT * FROM sections
            WHERE act_id = ? AND chapter_number_norm = ?
            ORDER BY id ASC
            """,
            (meta["act_id"], cand),
        ).fetchall()
        if rows:
            break
    if not rows:
        # Try matching raw compact representation (e.g. "VIIA" vs "VII A")
        compact_set = {c.replace(" ", "") for c in cands}
        all_rows = conn.execute(
            "SELECT * FROM sections WHERE act_id = ? ORDER BY id ASC",
            (meta["act_id"],),
        ).fetchall()
        rows = [
            r
            for r in all_rows
            if r["chapter_number_norm"].replace(" ", "") in compact_set
            or r["chapter_number"].strip().upper().rstrip(".").replace(" ", "") in compact_set
        ]

    if rows:
        return [_row_to_section(r) for r in rows]
    if not strict:
        return []
    avail = [c["chapter_number"] for c in chapters if c["chapter_number"]]
    raise ChapterNotFoundError(
        meta["act_id"],
        meta["act_name"],
        str(chapter_number),
        has_chapters=True,
        available=avail,
    )


def iter_sections(
    *,
    act: str | None = None,
    status: str | None = None,
    active_only: bool = False,
) -> Iterator[dict]:
    """Stream sections lazily from the local SQLite database with low memory use."""
    conn = get_connection()
    clauses: list[str] = []
    params: list = []
    if act is not None:
        meta = get_act(act)
        clauses.append("act_id = ?")
        params.append(meta["act_id"])
    if status is not None:
        clauses.append("status = ?")
        params.append(status.strip())
    if active_only:
        placeholders = ",".join("?" for _ in ACTIVE_STATUSES)
        clauses.append(f"status IN ({placeholders})")
        params.extend(sorted(ACTIVE_STATUSES))

    sql = "SELECT * FROM sections"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY id ASC"
    cursor = conn.execute(sql, params)
    for row in cursor:
        yield _row_to_section(row)


def search(
    query: str,
    *,
    act: str | None = None,
    status: str | None = None,
    active_only: bool = False,
    year_from: int | None = None,
    year_to: int | None = None,
    top_k: int = 10,
    raw_fts: bool = False,
) -> list[dict]:
    """Offline BM25 keyword search over all 40,679 sections (SQLite FTS5).

    By default, punctuation and special operators (``-``, ``:``, ``"``, ``()``,
    ``AND``, ``OR``, ``NOT``) are safely escaped so user input never crashes
    FTS5. Set ``raw_fts=True`` only if you intentionally write FTS5 syntax.
    """
    q = str(query or "").strip()
    if not q or top_k <= 0:
        return []
    fts_query = q if raw_fts else escape_fts_query(q)
    if not fts_query:
        return []

    conn = get_connection()
    clauses = ["sections_fts MATCH ?"]
    params: list = [fts_query]
    if act is not None:
        meta = get_act(act)
        clauses.append("s.act_id = ?")
        params.append(meta["act_id"])
    if status is not None:
        clauses.append("s.status = ?")
        params.append(status.strip())
    if active_only:
        placeholders = ",".join("?" for _ in ACTIVE_STATUSES)
        clauses.append(f"s.status IN ({placeholders})")
        params.extend(sorted(ACTIVE_STATUSES))
    if year_from is not None:
        clauses.append("s.year >= ?")
        params.append(int(year_from))
    if year_to is not None:
        clauses.append("s.year <= ?")
        params.append(int(year_to))
    exact_title = "" if raw_fts else " ".join(q.lower().split()).rstrip(".")
    rank_expr = "bm25(sections_fts, 4.0, 1.0, 2.0)"
    select_params: list = []
    if exact_title:
        rank_expr = (
            "(bm25(sections_fts, 4.0, 1.0, 2.0) + "
            "CASE WHEN lower(rtrim(trim(s.section_title), '.')) = ? THEN -100.0 ELSE 0.0 END)"
        )
        select_params.append(exact_title)
    params.append(int(top_k))

    sql = f"""
        SELECT
            s.*,
            {rank_expr} AS rank_score,
            snippet(sections_fts, 1, '[', ']', ' ... ', 24) AS match_snippet
        FROM sections_fts
        JOIN sections s ON s.id = sections_fts.rowid
        WHERE {' AND '.join(clauses)}
        ORDER BY rank_score ASC
        LIMIT ?
    """
    try:
        rows = conn.execute(sql, select_params + params).fetchall()
    except sqlite3.OperationalError as exc:
        if raw_fts:
            raise ValueError(
                f"Invalid raw FTS5 query {query!r}: {exc}. "
                "Call search() with raw_fts=False for automatic safe escaping."
            ) from exc
        return []

    out: list[dict] = []
    for r in rows:
        item = _row_to_section(r)
        item["score"] = round(-float(r["rank_score"]), 4)
        item["snippet"] = r["match_snippet"]
        out.append(item)
    return out


def _validate_direction(direction: str) -> str:
    d = str(direction or "").strip().lower().replace("-", "_").replace(" ", "_")
    if d not in VALID_DIRECTIONS:
        raise InvalidDirectionError(str(direction))
    return d


def map_section(
    direction: str,
    section_number: int | str,
    *,
    strict: bool = False,
) -> list[dict]:
    """Look up old-to-new or new-to-old criminal law mappings (2,629 total).

    Parameters
    ----------
    direction:
        One of ``"bns_to_ipc"``, ``"ipc_to_bns"``, ``"bnss_to_crpc"``,
        ``"crpc_to_bnss"``, ``"bsa_to_iea"``, or ``"iea_to_bsa"``.
    section_number:
        Source section number (e.g. ``302`` or ``"302"``).
    strict:
        If ``True``, raise ``SectionNotFoundError`` when no mapping matches.
        If ``False`` (default), return ``[]``.
    """
    d = _validate_direction(direction)
    conn = get_connection()
    cands = section_number_candidates(section_number)
    rows: list[sqlite3.Row] = []
    for cand in cands:
        rows = conn.execute(
            """
            SELECT * FROM mappings
            WHERE direction = ? AND lookup_key_norm = ?
            ORDER BY id ASC
            """,
            (d, cand),
        ).fetchall()
        if rows:
            break
    if not rows and strict:
        src_act_id, _ = _DIRECTION_ACTS[d]
        raise SectionNotFoundError(src_act_id, d, str(section_number))

    out: list[dict] = []
    for r in rows:
        out.append(
            {
                "direction": r["direction"],
                "id": r["mapping_id"],
                "lookup_key": r["lookup_key"],
                "status": r["status"],
                "mapping_statement": r["mapping_statement"],
                "source": json.loads(r["source_json"]),
                "target": json.loads(r["target_json"]),
            }
        )
    return out


def compare_sections(
    direction: str,
    section_number: int | str,
    *,
    strict: bool = False,
) -> list[dict]:
    """Return criminal law mappings enriched with side-by-side full section text."""
    d = _validate_direction(direction)
    src_act_id, tgt_act_id = _DIRECTION_ACTS[d]
    mappings = map_section(d, section_number, strict=strict)
    out: list[dict] = []
    for m in mappings:
        src_sec_num = (m.get("source") or {}).get("section")
        tgt_sec_num = (m.get("target") or {}).get("section")
        src_sec = (
            get_section(src_act_id, src_sec_num, strict=False)
            if src_sec_num
            else None
        )
        tgt_sec = (
            get_section(tgt_act_id, tgt_sec_num, strict=False)
            if tgt_sec_num
            else None
        )
        enriched = dict(m)
        enriched["source_section"] = src_sec
        enriched["target_section"] = tgt_sec
        out.append(enriched)
    return out


def _act_summary(row: sqlite3.Row) -> dict:
    return {
        "act_id": row["act_id"],
        "act_name": row["act_name"],
        "year": row["year"],
        "status": row["status"],
    }


def get_act_lineage(act: str, *, prefer_active: bool = True) -> dict:
    """Return forward and reverse repeal/replacement links for an Act.

    Forward links come from the Act's ``repealed_by`` and ``replaced_by`` fields
    (splitting parsed Central Act IDs into resolved Act summaries and any
    ``unresolved_*_ids`` that lie outside the 917-Act corpus). Reverse links scan
    the corpus for Acts whose notes reference this ``act_id``.
    """
    meta = get_act(act, prefer_active=prefer_active)
    target_id = meta["act_id"]
    conn = get_connection()

    rep_ids = list(meta["repealed_by_refs"])
    rpl_ids = list(meta["replaced_by_refs"])
    lookup_ids = list(dict.fromkeys(rep_ids + rpl_ids))
    summary_by_id: dict[str, dict] = {}
    if lookup_ids:
        placeholders = ",".join("?" for _ in lookup_ids)
        rows = conn.execute(
            f"SELECT act_id, act_name, year, status FROM acts WHERE act_id IN ({placeholders})",
            lookup_ids,
        ).fetchall()
        summary_by_id = {r["act_id"]: _act_summary(r) for r in rows}

    repealed_by_acts = [summary_by_id[i] for i in rep_ids if i in summary_by_id]
    unresolved_repealed_by_ids = [i for i in rep_ids if i not in summary_by_id]
    replaced_by_acts = [summary_by_id[i] for i in rpl_ids if i in summary_by_id]
    unresolved_replaced_by_ids = [i for i in rpl_ids if i not in summary_by_id]

    repeals: list[dict] = []
    replaces: list[dict] = []
    rev_rows = conn.execute(
        """
        SELECT act_id, act_name, year, status, repealed_by, replaced_by
        FROM acts
        WHERE (repealed_by IS NOT NULL AND repealed_by != '')
           OR (replaced_by IS NOT NULL AND replaced_by != '')
        ORDER BY year ASC, act_id ASC
        """
    ).fetchall()
    for r in rev_rows:
        if r["act_id"] == target_id:
            continue
        if target_id in parse_act_references(r["repealed_by"]):
            repeals.append(_act_summary(r))
        if target_id in parse_act_references(r["replaced_by"]):
            replaces.append(_act_summary(r))

    return {
        "act_id": target_id,
        "act_name": meta["act_name"],
        "status": meta["status"],
        "repealed_by": meta["repealed_by"],
        "replaced_by": meta["replaced_by"],
        "repealed_by_acts": repealed_by_acts,
        "replaced_by_acts": replaced_by_acts,
        "unresolved_repealed_by_ids": unresolved_repealed_by_ids,
        "unresolved_replaced_by_ids": unresolved_replaced_by_ids,
        "repeals": repeals,
        "replaces": replaces,
    }


def get_supplementary(
    act: str,
    kind: str | None = None,
    *,
    auto_download: bool = True,
    prefer_active: bool = True,
    progress: bool = True,
) -> dict:
    """Fetch supplementary material from an Act's full JSON (0 MB added to core download).

    Reads from the active local corpus ``acts/`` folder first (offline), then
    the ``download_acts()`` cache, and finally downloads just that single Act
    JSON on demand if ``auto_download=True``.

    Parameters
    ----------
    act:
        Act ID, acronym, or exact name.
    kind:
        Optional filter: ``"footnotes"``, ``"schedules"``, ``"annexures"``,
        ``"appendices"``, or ``"forms"``.
    auto_download:
        If ``True`` (default), download the single Act JSON automatically when missing.
    prefer_active:
        Prefer the active statute when duplicate base names exist across years.
    progress:
        If ``True`` (default), print download status to ``sys.stderr``.
    """
    normalized_kind: str | None = None
    if kind is not None:
        normalized_kind = str(kind).strip().lower()
        if normalized_kind not in VALID_SUPPLEMENTARY_KINDS:
            valid_list = ", ".join(sorted(VALID_SUPPLEMENTARY_KINDS))
            raise ValueError(
                f"Unknown supplementary kind {kind!r}. Choose one of: {valid_list}."
            )

    meta = get_act(act, prefer_active=prefer_active)
    payload, origin = load_act_json(
        meta["act_id"],
        meta.get("output_file"),
        auto_download=auto_download,
        progress=progress,
    )
    raw_sm = payload.get("supplementary_material")
    sm = raw_sm if isinstance(raw_sm, dict) else {}
    if normalized_kind is not None:
        data = sm.get(normalized_kind)
        return {
            "act_id": meta["act_id"],
            "act_name": meta["act_name"],
            "status": meta["status"],
            "source": origin,
            "kind": normalized_kind,
            "data": data if isinstance(data, (dict, list)) else {},
        }

    counts = {
        k: len(sm[k]) if isinstance(sm.get(k), (dict, list)) else 0
        for k in sorted(VALID_SUPPLEMENTARY_KINDS)
    }
    return {
        "act_id": meta["act_id"],
        "act_name": meta["act_name"],
        "status": meta["status"],
        "source": origin,
        "counts": counts,
        "supplementary_material": {
            k: sm.get(k) if isinstance(sm.get(k), (dict, list)) else {}
            for k in sorted(VALID_SUPPLEMENTARY_KINDS)
        },
    }


def get_footnotes(
    act: str,
    *,
    auto_download: bool = True,
    prefer_active: bool = True,
    progress: bool = True,
) -> dict:
    """Return all footnotes stored for an Act (Act-only; no ``section`` filter).

    Footnotes in Parashar (2021)-derived Acts (774 of 917; 720 page-keyed) are
    indexed by page rather than section number, so this returns the raw
    ``footnotes`` dict from the Act's JSON file.
    """
    res = get_supplementary(
        act,
        kind="footnotes",
        auto_download=auto_download,
        prefer_active=prefer_active,
        progress=progress,
    )
    return {
        "act_id": res["act_id"],
        "act_name": res["act_name"],
        "status": res["status"],
        "source": res["source"],
        "footnotes": res["data"],
    }


def get_schedules(
    act: str,
    *,
    auto_download: bool = True,
    prefer_active: bool = True,
    progress: bool = True,
) -> dict:
    """Return all schedules stored for an Act (Act-only; headings vary across Acts)."""
    res = get_supplementary(
        act,
        kind="schedules",
        auto_download=auto_download,
        prefer_active=prefer_active,
        progress=progress,
    )
    return {
        "act_id": res["act_id"],
        "act_name": res["act_name"],
        "status": res["status"],
        "source": res["source"],
        "schedules": res["data"],
    }


def iter_chunks(
    *,
    active_only: bool = True,
    text_as_of: str | None = None,
    act: str | None = None,
) -> Iterator[dict]:
    """Stream ``sections_chunked.jsonl`` lazily for RAG, embeddings, and ML jobs.

    When ``active_only=True`` (default), uses an **allowlist**: keeps only rows
    where ``status`` is in ``{"in_force", "constitutional"}`` and
    ``section_status`` is not in ``{"omitted", "repealed"}``.
    """
    dd = get_data_dir(require_exists=True)
    chunk_path = dd / "sections_chunked.jsonl"
    if not chunk_path.is_file():
        raise CorpusNotFoundError(
            f"sections_chunked.jsonl was not found in {str(dd)!r}. "
            "Run `indian_legal.download(include_chunks=True)` to download it."
        )
    target_act_id: str | None = None
    if act is not None:
        target_act_id = get_act(act)["act_id"]

    with chunk_path.open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            row = json.loads(line)
            if target_act_id is not None and row.get("act_id") != target_act_id:
                continue
            if active_only:
                if row.get("status") not in ACTIVE_STATUSES:
                    continue
                if row.get("section_status") in INACTIVE_SECTION_STATUSES:
                    continue
            if text_as_of is not None and row.get("text_as_of") != text_as_of:
                continue
            yield row


def train_val_split(
    *,
    val_ratio: float = 0.15,
    test_ratio: float = 0.15,
    seed: int = 42,
    active_only: bool = False,
) -> dict[str, list[str]]:
    """Split ``act_id``s deterministically into ``train``, ``val``, and ``test`` sets.

    Always split legal ML datasets **by Act** (never randomly by section/chunk)
    to prevent boilerplate clauses from leaking across evaluation splits.
    """
    if val_ratio < 0 or test_ratio < 0 or (val_ratio + test_ratio) >= 1.0:
        raise ValueError(
            "Invalid split ratios: val_ratio and test_ratio must be >= 0 and sum to < 1.0."
        )
    acts = list_acts()
    if active_only:
        acts = [a for a in acts if a["status"] in ACTIVE_STATUSES]
    act_ids = sorted(a["act_id"] for a in acts)
    rng = random.Random(seed)
    rng.shuffle(act_ids)

    n = len(act_ids)
    n_test = int(round(n * test_ratio))
    n_val = int(round(n * val_ratio))
    test_ids = sorted(act_ids[:n_test])
    val_ids = sorted(act_ids[n_test : n_test + n_val])
    train_ids = sorted(act_ids[n_test + n_val :])
    return {"train": train_ids, "val": val_ids, "test": test_ids}


_VALID_EXPORT_FORMATS = frozenset({"json", "jsonl", "csv"})


def _resolve_export_format(out_path: Path, fmt: str | None) -> str:
    if fmt is not None:
        normalized = str(fmt).strip().lower().lstrip(".")
    else:
        normalized = out_path.suffix.strip().lower().lstrip(".")
    if normalized not in _VALID_EXPORT_FORMATS:
        raise ValueError(
            f"Unsupported export format {fmt or out_path.suffix!r}. "
            "Use '.json', '.jsonl', or '.csv' (or pass fmt='json'|'jsonl'|'csv')."
        )
    return normalized


def _csv_cell(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return value


def export(
    data: Any,
    path: str | Path,
    *,
    fmt: str | None = None,
    progress: bool = True,
) -> Path:
    """Save query results, sections, or streamed chunks to ``.json``, ``.jsonl``, or ``.csv``.

    Zero external dependencies. Writes atomically via a temporary file in the
    target folder, creates missing parent directories automatically, uses
    ``encoding="utf-8"`` and ``newline=""`` on CSV (preventing blank lines on
    Windows), and JSON-encodes nested ``dict``/``list`` fields in CSV cells.

    Parameters
    ----------
    data:
        A single ``dict``, a ``list[dict]``, or any iterable/generator yielding
        ``dict`` rows (such as ``iter_sections()`` or ``iter_chunks()``).
    path:
        Destination file path. Extension selects format unless ``fmt`` is given.
    fmt:
        Optional explicit format: ``"json"``, ``"jsonl"``, or ``"csv"``.
    progress:
        If ``True`` (default), print a short summary line to ``sys.stderr``.

    Returns
    -------
    pathlib.Path
        Resolved path to the saved file.
    """
    out_path = Path(path).expanduser().resolve()
    out_fmt = _resolve_export_format(out_path, fmt)
    if isinstance(data, (str, bytes, bytearray)):
        raise TypeError(
            f"export() expects a dict or an iterable of dicts, not {type(data).__name__}."
        )
    out_path.parent.mkdir(parents=True, exist_ok=True)

    is_single_dict = isinstance(data, dict)
    if not is_single_dict and not isinstance(data, list):
        emit_status(f"Exporting stream to {out_path.name}...", enabled=progress)
    tmp_fd, tmp_name = tempfile.mkstemp(
        prefix=f".{out_path.name}.", suffix=".part", dir=str(out_path.parent)
    )
    os.close(tmp_fd)
    tmp_path = Path(tmp_name)

    row_count = 0
    try:
        if out_fmt == "json":
            payload = data if (is_single_dict or isinstance(data, list)) else list(data)
            row_count = 1 if is_single_dict else len(payload)
            with tmp_path.open("w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2, ensure_ascii=False)
                f.write("\n")

        elif out_fmt == "jsonl":
            rows_iter: Iterable[Any] = [data] if is_single_dict else data
            with tmp_path.open("w", encoding="utf-8") as f:
                for row in rows_iter:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
                    row_count += 1

        else:  # csv
            rows_list: list[Any] = [data] if is_single_dict else list(data)
            row_count = len(rows_list)
            fieldnames: list[str] = []
            seen_fields: set[str] = set()
            for r in rows_list:
                if not isinstance(r, dict):
                    raise TypeError(
                        f"CSV export expects dict rows, got {type(r).__name__}."
                    )
                for k in r.keys():
                    if k not in seen_fields:
                        seen_fields.add(k)
                        fieldnames.append(k)
            with tmp_path.open("w", encoding="utf-8", newline="") as f:
                if fieldnames:
                    writer = csv.DictWriter(
                        f, fieldnames=fieldnames, extrasaction="ignore"
                    )
                    writer.writeheader()
                    for r in rows_list:
                        writer.writerow({k: _csv_cell(r.get(k)) for k in fieldnames})

        tmp_path.replace(out_path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise

    size_txt = format_size(out_path.stat().st_size)
    label = "record" if row_count == 1 else "rows"
    emit_status(f"Saved {row_count:,} {label} ({size_txt}) to {out_path}", enabled=progress)
    return out_path
