"""Local cache, offline configuration, and zero-dependency dataset downloader.

How downloads work (no API keys required):
- Full corpus (`download()`): downloads the public JSONL files directly from
  Hugging Face (`resolve/main/data/...`) with automatic fallback to GitHub
  (`media.githubusercontent.com` / `raw.githubusercontent.com`). Every file is
  written atomically via a temporary ``.part`` file so interrupted downloads
  never leave corrupted files in your cache.
- Single Act or group of Acts (`download_acts()`): fetches individual non-LFS
  Act JSON files directly from GitHub ``raw.githubusercontent.com`` (typically
  < 0.5 s per Act, no authentication required).
- Offline / Kaggle (`set_data_dir()`): points the library at any existing
  folder containing ``acts.jsonl``, ``sections.jsonl``, and ``mappings.jsonl``.
  The SQLite search index (``corpus.db``) is always stored in a writable cache
  directory so read-only folders like ``/kaggle/input/...`` work seamlessly.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Iterable, Sequence

from .exceptions import CorpusNotFoundError, DownloadError
from .progress import ProgressBar, bytes_to_mb, emit_status, format_size

CORPUS_VERSION = "v2.3.3"
CORE_FILES = ("acts.jsonl", "sections.jsonl", "mappings.jsonl")
OPTIONAL_FILES = ("sections_chunked.jsonl",)

HF_BASE_URL = (
    "https://huggingface.co/datasets/GSMS-B/indian-legal-central-acts-corpus"
    "/resolve/main/data"
)
GH_RAW_BASE_URL = (
    "https://raw.githubusercontent.com/GSMS-B/indian-legal-central-acts-corpus"
    "/main/data"
)
GH_MEDIA_BASE_URL = (
    "https://media.githubusercontent.com/media/GSMS-B/"
    "indian-legal-central-acts-corpus/main/data"
)
# Large files stored in Git LFS on GitHub need media.githubusercontent.com.
_LFS_FILES = frozenset({"sections.jsonl", "sections_chunked.jsonl"})

_CUSTOM_DATA_DIR: Path | None = None
_ACTIVE_DB_RESET_CALLBACK = None


def _register_db_reset(callback) -> None:
    """Internal hook so changing data dirs resets any cached SQLite handle."""
    global _ACTIVE_DB_RESET_CALLBACK
    _ACTIVE_DB_RESET_CALLBACK = callback


def _default_cache_root() -> Path:
    env_override = os.environ.get("INDIAN_LEGAL_CACHE_DIR")
    if env_override:
        return Path(env_override).expanduser().resolve()
    xdg = os.environ.get("XDG_CACHE_HOME")
    if xdg:
        return Path(xdg).expanduser().resolve() / "indian-legal"
    return Path.home() / ".cache" / "indian-legal"


def get_cache_root() -> Path:
    """Return the writable root cache directory used by ``indian-legal``."""
    return _default_cache_root()


def get_default_data_dir() -> Path:
    """Return the default folder where downloaded corpus JSONL files live."""
    return get_cache_root() / "data" / CORPUS_VERSION


def get_data_dir(require_exists: bool = True) -> Path:
    """Return the active corpus data directory (custom or default cache)."""
    env_data = os.environ.get("INDIAN_LEGAL_DATA_DIR")
    if _CUSTOM_DATA_DIR is not None:
        data_dir = _CUSTOM_DATA_DIR
    elif env_data:
        data_dir = Path(env_data).expanduser().resolve()
    else:
        data_dir = get_default_data_dir()

    if require_exists:
        missing = [fn for fn in CORE_FILES if not (data_dir / fn).is_file()]
        if missing:
            raise CorpusNotFoundError(
                f"Corpus directory {str(data_dir)!r} is missing required files: "
                f"{', '.join(missing)}. Run `indian_legal.download()` once, or "
                "call `indian_legal.set_data_dir('/path/to/data')` with a folder "
                "containing acts.jsonl, sections.jsonl, and mappings.jsonl."
            )
    return data_dir


def get_index_path(data_dir: Path | None = None) -> Path:
    """Return a writable SQLite index path for the active ``data_dir``."""
    dd = data_dir if data_dir is not None else get_data_dir(require_exists=True)
    # Fingerprint path + file sizes + mtimes so updates rebuild cleanly.
    parts = [str(dd.resolve()), CORPUS_VERSION]
    for fn in CORE_FILES:
        fp = dd / fn
        if fp.is_file():
            st = fp.stat()
            parts.append(f"{fn}:{st.st_size}:{int(st.st_mtime)}")
    digest = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:16]
    idx_dir = get_cache_root() / "index"
    idx_dir.mkdir(parents=True, exist_ok=True)
    return idx_dir / f"corpus_{digest}.db"


def set_data_dir(path: str | Path) -> Path:
    """Point ``indian-legal`` to an existing local or Kaggle dataset folder.

    Parameters
    ----------
    path:
        Directory containing ``acts.jsonl``, ``sections.jsonl``, and
        ``mappings.jsonl`` (and optionally ``sections_chunked.jsonl``).

    Returns
    -------
    pathlib.Path
        The resolved directory path now active.
    """
    global _CUSTOM_DATA_DIR
    resolved = Path(path).expanduser().resolve()
    if not resolved.is_dir():
        raise CorpusNotFoundError(
            f"Directory does not exist: {str(resolved)!r}. "
            "Pass a folder that contains acts.jsonl, sections.jsonl, and mappings.jsonl."
        )
    missing = [fn for fn in CORE_FILES if not (resolved / fn).is_file()]
    if missing:
        raise CorpusNotFoundError(
            f"Directory {str(resolved)!r} is missing required files: {', '.join(missing)}. "
            "For Kaggle datasets, use '/kaggle/input/datasets/gsmsb06/indian-legal-central-acts-corpus/data' "
            "(older Kaggle notebooks may mount it at '/kaggle/input/indian-legal-central-acts-corpus/data' — "
            "copy the exact path from Kaggle's Input sidebar if unsure)."
        )
    _CUSTOM_DATA_DIR = resolved
    if _ACTIVE_DB_RESET_CALLBACK is not None:
        _ACTIVE_DB_RESET_CALLBACK()
    return resolved


def _reset_custom_data_dir() -> None:
    """Reset any in-process custom directory override (mainly used by tests)."""
    global _CUSTOM_DATA_DIR
    _CUSTOM_DATA_DIR = None
    if _ACTIVE_DB_RESET_CALLBACK is not None:
        _ACTIVE_DB_RESET_CALLBACK()


def _hash_and_count_file(path: Path) -> tuple[str, int]:
    """Compute SHA-256 hex digest and non-empty line count in a single pass."""
    h = hashlib.sha256()
    rows = 0
    pending = b""
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
            parts = (pending + chunk).split(b"\n")
            pending = parts[-1]
            for line in parts[:-1]:
                if line.strip():
                    rows += 1
    if pending.strip():
        rows += 1
    return h.hexdigest(), rows


_VALID_SOURCES = frozenset({"auto", "huggingface", "github"})


def _validate_source(source: str) -> str:
    src = str(source or "").lower().strip()
    if src not in _VALID_SOURCES:
        raise DownloadError(
            f"Unknown download source {source!r}. Use 'auto', 'huggingface', or 'github'."
        )
    return src


def _candidate_urls(filename: str, source: str) -> list[str]:
    src = _validate_source(source)
    hf_url = f"{HF_BASE_URL}/{filename}"
    gh_url = (
        f"{GH_MEDIA_BASE_URL}/{filename}"
        if filename in _LFS_FILES
        else f"{GH_RAW_BASE_URL}/{filename}"
    )
    if src == "github":
        return [gh_url, hf_url]
    return [hf_url, gh_url]


def _parse_content_length(headers) -> int | None:
    """Return uncompressed Content-Length in bytes, or None if missing/encoded."""
    if headers is None:
        return None
    encoding = headers.get("Content-Encoding")
    if encoding and encoding.strip().lower() not in {"identity", "none"}:
        # Decoded byte count can exceed compressed Content-Length; omit %.
        return None
    raw_len = headers.get("Content-Length")
    if not raw_len:
        return None
    try:
        val = int(raw_len.strip())
    except (ValueError, AttributeError):
        return None
    return val if val > 0 else None


def _download_file_atomic(
    urls: Sequence[str],
    dest: Path,
    timeout: int = 60,
    min_bytes: int = 1,
    *,
    label: str = "",
    progress: bool = True,
    count_rows: bool = False,
) -> tuple[str, int, str, int]:
    """Download from the first working URL atomically with single-pass SHA-256."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []
    display_label = label or dest.name

    for url in urls:
        tmp_fd, tmp_name = tempfile.mkstemp(prefix=f".{dest.name}.", suffix=".part", dir=str(dest.parent))
        os.close(tmp_fd)
        tmp_path = Path(tmp_name)
        bar = None
        try:
            from . import __version__

            mirror = "Hugging Face" if "huggingface.co" in url else "GitHub"
            emit_status(f"{display_label}: connecting to {mirror}...", enabled=progress)
            req = urllib.request.Request(
                url,
                headers={"User-Agent": f"indian-legal-python/{__version__}"},
            )
            hasher = hashlib.sha256()
            row_count = 0
            pending = b""
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status >= 400:
                    raise DownloadError(f"HTTP {resp.status} from {url}")
                total = _parse_content_length(getattr(resp, "headers", None))
                bar = ProgressBar(
                    f"{display_label} [{mirror}]",
                    total=total,
                    enabled=progress,
                )
                bar.start()
                with tmp_path.open("wb") as out:
                    while True:
                        chunk = resp.read(131072)
                        if not chunk:
                            break
                        out.write(chunk)
                        hasher.update(chunk)
                        if count_rows:
                            parts = (pending + chunk).split(b"\n")
                            pending = parts[-1]
                            for line in parts[:-1]:
                                if line.strip():
                                    row_count += 1
                        bar.update(len(chunk))
            if count_rows and pending.strip():
                row_count += 1
            size = tmp_path.stat().st_size
            if size < min_bytes:
                raise DownloadError(f"Downloaded file too small ({size} bytes) from {url}")
            # Guard against accidental Git LFS pointer text files.
            if size < 512:
                head = tmp_path.read_text(encoding="utf-8", errors="ignore")
                if head.startswith("version https://git-lfs.github.com/spec/"):
                    raise DownloadError(
                        f"Received a Git LFS pointer instead of data from {url}"
                    )
            tmp_path.replace(dest)
            bar.finish()
            return url, size, hasher.hexdigest(), row_count
        except (urllib.error.URLError, TimeoutError, OSError, DownloadError) as exc:
            if bar is not None:
                bar.abort()
            errors.append(f"{url} -> {exc}")
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            if len(urls) > 1 and url != urls[-1]:
                emit_status(
                    f"{display_label}: mirror failed ({exc}), trying fallback...",
                    enabled=progress,
                )

    raise DownloadError(
        f"Failed to download {dest.name} from all mirrors:\n  - " + "\n  - ".join(errors)
    )


def download(
    version: str | None = None,
    include_chunks: bool = True,
    force: bool = False,
    source: str = "auto",
    timeout: int = 120,
    progress: bool = True,
) -> Path:
    """Download the Indian Legal Central Acts corpus for offline use.

    No API keys or tokens are required. Files are downloaded from public
    Hugging Face (with GitHub fallback) into ``~/.cache/indian-legal/data/``.

    Parameters
    ----------
    version:
        Optional corpus version label (defaults to ``v2.3.3``).
    include_chunks:
        If ``True`` (default), also download ``sections_chunked.jsonl`` (66.40 MB)
        for RAG and ML pipelines.
    force:
        If ``True``, re-download files even if they already exist locally.
    source:
        Preferred mirror: ``"auto"`` (default), ``"huggingface"``, or ``"github"``.
    timeout:
        Per-file network timeout in seconds.
    progress:
        If ``True`` (default), print live ASCII progress bars and summaries to
        ``sys.stderr`` (never ``sys.stdout``).

    Returns
    -------
    pathlib.Path
        Directory where the downloaded corpus files are stored.
    """
    ver = version or CORPUS_VERSION
    if ver != CORPUS_VERSION:
        raise DownloadError(
            f"This release of indian-legal pins corpus version {CORPUS_VERSION!r}. "
            f"Requested version {ver!r} is not configured."
        )
    # Validate mirror source up front — even when files are already cached.
    validated_source = _validate_source(source)

    dest_dir = get_default_data_dir()
    dest_dir.mkdir(parents=True, exist_ok=True)

    files = list(CORE_FILES) + (list(OPTIONAL_FILES) if include_chunks else [])
    manifest: dict[str, dict] = {}
    manifest_path = dest_dir / "manifest.json"
    if manifest_path.is_file() and not force:
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            manifest = {}

    t0 = time.monotonic()
    emit_status(
        f"Downloading indian-legal corpus {ver} ({len(files)} files, source={validated_source}) -> {dest_dir}",
        enabled=progress,
    )

    total_bytes = 0
    for idx, fn in enumerate(files, 1):
        label = f"[{idx}/{len(files)}] {fn}"
        target = dest_dir / fn
        if target.is_file() and target.stat().st_size > 0 and not force:
            size = target.stat().st_size
            total_bytes += size
            entry = manifest.get(fn)
            if (
                not isinstance(entry, dict)
                or entry.get("size") != size
                or "sha256" not in entry
                or not isinstance(entry.get("rows"), int)
            ):
                digest, rows = _hash_and_count_file(target)
                manifest[fn] = {
                    "size": size,
                    "sha256": digest,
                    "rows": rows,
                    "source": (entry.get("source") if isinstance(entry, dict) else None) or "cached",
                }
            emit_status(f"{label} (cached, {format_size(size)})", enabled=progress)
            continue
        urls = _candidate_urls(fn, source=validated_source)
        used_url, size, digest, rows = _download_file_atomic(
            urls,
            target,
            timeout=timeout,
            min_bytes=1024,
            label=label,
            progress=progress,
            count_rows=True,
        )
        total_bytes += size
        manifest[fn] = {
            "size": size,
            "sha256": digest,
            "rows": rows,
            "source": used_url,
        }

    # Final integrity guard: confirm every expected file exists and is non-empty before returning.
    missing_or_empty = [
        fn for fn in files
        if not (dest_dir / fn).is_file() or (dest_dir / fn).stat().st_size < 1024
    ]
    if missing_or_empty:
        raise DownloadError(
            f"Download incomplete — missing or empty files in {str(dest_dir)!r}: "
            f"{', '.join(missing_or_empty)}. Please retry `indian_legal.download()`."
        )

    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    if _ACTIVE_DB_RESET_CALLBACK is not None:
        _ACTIVE_DB_RESET_CALLBACK()
    elapsed = time.monotonic() - t0
    emit_status(
        f"Done in {elapsed:.1f}s: {len(files)} files ({format_size(total_bytes)}), "
        f"SHA-256 manifest saved -> {dest_dir}",
        enabled=progress,
    )
    return dest_dir


def _resolve_act_file_from_jsonl(acts_jsonl_path: Path, identifier: str) -> tuple[str, str]:
    """Resolve an Act identifier directly from ``acts.jsonl`` without requiring SQLite."""
    from .aliases import ACT_ALIASES
    from .exceptions import ActNotFoundError, AmbiguousActError
    from .normalize import (
        is_act_id,
        normalize_act_name,
        normalize_act_name_with_year,
    )

    ACTIVE = frozenset({"in_force", "constitutional"})
    raw = str(identifier or "").strip()
    if not raw:
        raise ActNotFoundError(raw)

    rows: list[dict] = []
    with acts_jsonl_path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))

    if is_act_id(raw):
        for r in rows:
            if r["act_id"].upper() == raw.upper():
                return r["act_id"], r["output_file"]
        raise ActNotFoundError(raw)

    low = raw.lower()
    norm_yr = normalize_act_name_with_year(raw)
    norm = normalize_act_name(raw)
    has_year = any(tok.isdigit() and len(tok) == 4 for tok in norm_yr.split())
    alias_id = ACT_ALIASES.get(low) or ACT_ALIASES.get(norm_yr) or (None if has_year else ACT_ALIASES.get(norm))
    if alias_id:
        for r in rows:
            if r["act_id"] == alias_id:
                return r["act_id"], r["output_file"]

    if has_year:
        yr_matches = [r for r in rows if normalize_act_name_with_year(r["act_name"]) == norm_yr]
        if len(yr_matches) == 1:
            return yr_matches[0]["act_id"], yr_matches[0]["output_file"]
        yr_val = [int(tok) for tok in norm_yr.split() if tok.isdigit() and len(tok) == 4][-1]
        base_yr = [r for r in rows if normalize_act_name(r["act_name"]) == norm and r.get("year") == yr_val]
        if len(base_yr) == 1:
            return base_yr[0]["act_id"], base_yr[0]["output_file"]
        if len(base_yr) > 1:
            raise AmbiguousActError(raw, base_yr)
        raise ActNotFoundError(raw)

    base_matches = [r for r in rows if normalize_act_name(r["act_name"]) == norm]
    if len(base_matches) == 1:
        return base_matches[0]["act_id"], base_matches[0]["output_file"]
    if len(base_matches) > 1:
        active = [r for r in base_matches if r.get("status") in ACTIVE]
        if len(active) == 1:
            return active[0]["act_id"], active[0]["output_file"]
        raise AmbiguousActError(raw, base_matches)

    raise ActNotFoundError(raw)


def download_acts(
    acts: str | Iterable[str],
    dest_dir: str | Path | None = None,
    force: bool = False,
    timeout: int = 60,
    progress: bool = True,
) -> list[Path]:
    """Download one or more individual full Act JSON files (with footnotes & schedules).

    Uses ``acts.jsonl`` from your active corpus cache (or downloads just the tiny
    0.81 MB ``acts.jsonl`` file if needed), then fetches only the requested Act JSON
    files directly from GitHub ``raw.githubusercontent.com`` (non-LFS, zero auth).

    Parameters
    ----------
    acts:
        A single Act identifier (e.g. ``"BNS"`` or ``"2023-45"``) or an iterable
        of identifiers (e.g. ``["BNS", "BNSS", "BSA"]``).
    dest_dir:
        Optional output folder. Defaults to ``~/.cache/indian-legal/acts/``.
    force:
        Re-download even if the file already exists locally.
    timeout:
        Per-file network timeout in seconds.
    progress:
        If ``True`` (default), print live ASCII progress bars and summaries to
        ``sys.stderr``.

    Returns
    -------
    list[pathlib.Path]
        Local paths to the downloaded Act JSON files.
    """
    if isinstance(acts, str):
        items = [acts]
    else:
        items = list(acts)
    if not items:
        return []

    out_dir = (
        Path(dest_dir).expanduser().resolve()
        if dest_dir is not None
        else get_cache_root() / "acts"
    )
    out_dir.mkdir(parents=True, exist_ok=True)

    # Use local acts.jsonl if available, otherwise download just the 0.81 MB acts.jsonl file.
    try:
        acts_fp = get_data_dir(require_exists=True) / "acts.jsonl"
    except CorpusNotFoundError:
        dd = get_default_data_dir()
        acts_fp = dd / "acts.jsonl"
        if not acts_fp.is_file() or acts_fp.stat().st_size < 1024:
            emit_status("Fetching acts.jsonl index (0.81 MB)...", enabled=progress)
            _download_file_atomic(
                _candidate_urls("acts.jsonl", source="auto"),
                acts_fp,
                timeout=timeout,
                min_bytes=1024,
                label="acts.jsonl",
                progress=progress,
            )

    t0 = time.monotonic()
    emit_status(
        f"Downloading {len(items)} Act JSON file(s) -> {out_dir}",
        enabled=progress,
    )
    paths: list[Path] = []
    total_bytes = 0
    for idx, identifier in enumerate(items, 1):
        _, rel_file = _resolve_act_file_from_jsonl(acts_fp, identifier)
        fname = Path(rel_file).name
        label = f"[{idx}/{len(items)}] {fname}"
        target = out_dir / fname
        if target.is_file() and target.stat().st_size > 0 and not force:
            size = target.stat().st_size
            total_bytes += size
            emit_status(f"{label} (cached, {format_size(size)})", enabled=progress)
            paths.append(target)
            continue
        urls = [
            f"{GH_RAW_BASE_URL}/acts/{fname}",
            f"{HF_BASE_URL}/acts/{fname}",
        ]
        _, size, _, _ = _download_file_atomic(
            urls,
            target,
            timeout=timeout,
            min_bytes=64,
            label=label,
            progress=progress,
        )
        total_bytes += size
        paths.append(target)
    emit_status(
        f"Done in {time.monotonic() - t0:.1f}s: {len(paths)} Act file(s) "
        f"({format_size(total_bytes)}) -> {out_dir}",
        enabled=progress,
    )
    return paths


def load_act_json(
    act_id: str,
    output_file: str | None,
    *,
    auto_download: bool = True,
    progress: bool = True,
) -> tuple[dict, str]:
    """Load one full per-Act JSON file (local corpus, cache, or on-demand download).

    Returns ``(payload_dict, source_location_str)``.
    """
    if not output_file:
        raise CorpusNotFoundError(
            f"Act {act_id!r} does not have an output_file recorded in acts.jsonl."
        )
    fname = Path(output_file).name
    candidates: list[tuple[Path, str]] = []
    # 1. Check active data dir (supports offline local repos and Kaggle mounts).
    try:
        active_dir = get_data_dir(require_exists=False)
        candidates.append((active_dir / "acts" / fname, "local_corpus"))
    except CorpusNotFoundError:
        pass
    # 2. Check standalone download_acts() cache directory.
    candidates.append((get_cache_root() / "acts" / fname, "cache"))

    for path, origin in candidates:
        if path.is_file() and path.stat().st_size > 0:
            return json.loads(path.read_text(encoding="utf-8")), origin

    if not auto_download:
        raise CorpusNotFoundError(
            f"Full Act JSON for {act_id!r} ({fname}) is not cached locally. "
            f"Call `indian_legal.download_acts([{act_id!r}])` or pass auto_download=True."
        )
    paths = download_acts([act_id], progress=progress)
    if not paths or not paths[0].is_file():
        raise DownloadError(f"Unable to download full Act JSON for {act_id!r}.")
    return json.loads(paths[0].read_text(encoding="utf-8")), "downloaded"


def verify(*, progress: bool = True) -> dict:
    """Validate local corpus files, JSONL syntax, counts, and SHA-256 checksums.

    Parameters
    ----------
    progress:
        If ``True`` (default), print verification progress to ``sys.stderr``.

    Returns
    -------
    dict
        Report containing ``ok`` (bool), ``data_dir``, ``files``, ``counts``,
        and ``errors``.
    """
    dd = get_data_dir(require_exists=True)
    manifest_path = dd / "manifest.json"
    manifest: dict = {}
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            manifest = {}

    file_list = list(CORE_FILES) + list(OPTIONAL_FILES)
    file_report: dict[str, dict] = {}
    counts: dict[str, int] = {}
    errors: list[str] = []
    t0 = time.monotonic()
    emit_status(f"Verifying corpus in {dd}...", enabled=progress)

    for idx, fn in enumerate(file_list, 1):
        label = f"[{idx}/{len(file_list)}] {fn}"
        fp = dd / fn
        if not fp.is_file():
            if fn in CORE_FILES:
                errors.append(f"Missing required file: {fn}")
                emit_status(f"{label} -> MISSING", enabled=progress)
            else:
                emit_status(f"{label} -> skipped (optional)", enabled=progress)
            file_report[fn] = {"present": False}
            continue
        size = fp.stat().st_size
        expected_sha = (
            manifest[fn]["sha256"]
            if isinstance(manifest.get(fn), dict) and "sha256" in manifest[fn]
            else None
        )
        hasher = hashlib.sha256() if expected_sha is not None else None
        bar = ProgressBar(label, total=size, enabled=progress)
        bar.start()
        row_count = 0
        bad_lines = 0
        with fp.open("rb") as f:
            for raw_line in f:
                if hasher is not None:
                    hasher.update(raw_line)
                bar.update(len(raw_line))
                line = raw_line.decode("utf-8", errors="replace")
                if not line.strip():
                    continue
                try:
                    json.loads(line)
                    row_count += 1
                except json.JSONDecodeError:
                    bad_lines += 1
        checksum_ok: bool | None = None
        if hasher is not None:
            checksum_ok = hasher.hexdigest() == expected_sha
            if not checksum_ok:
                errors.append(f"SHA-256 mismatch for {fn}")
        if bad_lines:
            errors.append(f"{fn} has {bad_lines} invalid JSON lines")
        sha_note = (
            "SHA-256 ok"
            if checksum_ok is True
            else ("SHA-256 FAIL" if checksum_ok is False else "no manifest hash")
        )
        bar.finish(f"{row_count:,} rows, {sha_note}")
        counts[fn.replace(".jsonl", "")] = row_count
        file_report[fn] = {
            "present": True,
            "size_bytes": size,
            "rows": row_count,
            "bad_lines": bad_lines,
            "checksum_ok": checksum_ok,
        }

    ok = len(errors) == 0
    emit_status(
        f"Verify {'PASSED' if ok else 'FAILED'} in {time.monotonic() - t0:.1f}s "
        f"({len(errors)} error(s)).",
        enabled=progress,
    )
    return {
        "ok": ok,
        "data_dir": str(dd),
        "version": CORPUS_VERSION,
        "counts": counts,
        "files": file_report,
        "errors": errors,
    }


def info() -> dict:
    """Return a concise summary of the local corpus, cache folder, and index."""
    try:
        dd = get_data_dir(require_exists=True)
        ready = True
    except CorpusNotFoundError:
        dd = get_data_dir(require_exists=False)
        ready = False

    if not ready:
        return {
            "downloaded": False,
            "corpus_version": CORPUS_VERSION,
            "data_dir": str(dd),
            "cache_root": str(get_cache_root()),
            "index_ready": False,
            "total_size_mb": 0.0,
            "counts": {},
        }

    manifest: dict = {}
    manifest_path = dd / "manifest.json"
    if manifest_path.is_file():
        try:
            loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                manifest = loaded
        except json.JSONDecodeError:
            manifest = {}

    idx_path = get_index_path(dd)
    db_counts: dict[str, int] | None = None
    if idx_path.is_file():
        from .db import get_indexed_counts

        db_counts = get_indexed_counts(idx_path)

    total_bytes = 0
    counts: dict[str, int] = {}
    for fn in list(CORE_FILES) + list(OPTIONAL_FILES):
        fp = dd / fn
        if not fp.is_file():
            continue
        size = fp.stat().st_size
        total_bytes += size
        key = fn.replace(".jsonl", "")
        entry = manifest.get(fn)
        if (
            isinstance(entry, dict)
            and entry.get("size") == size
            and isinstance(entry.get("rows"), int)
        ):
            counts[key] = entry["rows"]
        elif db_counts is not None and key in db_counts:
            counts[key] = db_counts[key]
        else:
            with fp.open("rb") as f:
                counts[key] = sum(1 for line in f if line.strip())

    return {
        "downloaded": True,
        "corpus_version": CORPUS_VERSION,
        "data_dir": str(dd),
        "cache_root": str(get_cache_root()),
        "index_path": str(idx_path),
        "index_ready": idx_path.is_file(),
        "total_size_mb": bytes_to_mb(total_bytes),
        "counts": counts,
        "has_chunks": (dd / "sections_chunked.jsonl").is_file(),
    }


def clear_cache(confirm: bool = True) -> dict:
    """Remove cached downloads and built SQLite indexes.

    Parameters
    ----------
    confirm:
        Must be ``True`` (default) to actually delete files. Pass ``confirm=False``
        to preview what would be removed.
    """
    cache_root = get_cache_root()
    if not cache_root.exists():
        return {"removed": False, "path": str(cache_root), "freed_mb": 0.0}
    total_bytes = sum(
        p.stat().st_size for p in cache_root.rglob("*") if p.is_file()
    )
    if confirm:
        if _ACTIVE_DB_RESET_CALLBACK is not None:
            _ACTIVE_DB_RESET_CALLBACK()
        shutil.rmtree(cache_root, ignore_errors=False)
    return {
        "removed": bool(confirm),
        "path": str(cache_root),
        "freed_mb": bytes_to_mb(total_bytes),
    }
