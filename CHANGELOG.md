# Changelog

All notable changes to the `indian-legal` Python package are documented here.
This project follows [Semantic Versioning](https://semver.org/):
- **PATCH (`1.0.x`)**: bug fixes, doc updates, or minor polish.
- **MINOR (`1.x.0`)**: new backwards-compatible features (e.g., footnotes, schedules, pandas export).
- **MAJOR (`x.0.0`)**: breaking API changes.

## Package ↔ Dataset Compatibility

| Package Version | Default Dataset Version | Summary |
|---|---|---|
| `1.3.x` | `v2.3.3` | 917 Acts (1838–2026), 40,679 sections, 47,988 chunks, 2,629 mappings |
| `1.2.x` | `v2.3.3` | 917 Acts (1838–2026), 40,679 sections, 47,988 chunks, 2,629 mappings |
| `1.1.x` | `v2.3.3` | 917 Acts (1838–2026), 40,679 sections, 47,988 chunks, 2,629 mappings |
| `1.0.x` | `v2.3.3` | 917 Acts (1838–2026), 40,679 sections, 47,988 chunks, 2,629 mappings |

---

## [1.3.0] - 2026-12-31

Default dataset: **`v2.3.3`** (no dataset changes; zero new runtime dependencies; all 25 public functions and 18 CLI subcommands unchanged).

### Added
- **Guided interactive terminal menu** (`src/indian_legal/menu.py`, zero runtime dependencies): running bare `indian-legal` or `python -m indian_legal` in a TTY launches a responsive, color-aware menu covering search (with optional Act, active-only, and year filters), reading one or more sections, browsing chapters, comparing old vs. new criminal laws across all 6 directions, finding/browsing Acts, tracing repeal/replacement lineage, inspecting footnotes/schedules/forms, downloading/updating the corpus, and managing status/verification/index/cache — complete with pagination, two-step export prompts, and copyable CLI shortcuts. Non-TTY / piped invocations print help and exit with code `2`.
  - Lazily imported from `cli.py` so existing subcommands (`indian-legal get BNS 103`, etc.) pay zero extra startup time.
  - Responsive 3-tier header (`>= 94`, `58–93`, `< 58` columns) with safe Windows VT100 console detection (`ctypes`), `NO_COLOR`/`TERM=dumb` awareness, and pure ASCII fallback when stdout cannot encode box-drawing characters.
- Unit & flow test suite in `tests/test_menu.py` (`unittest`-compatible).

### Fixed
- **Exact section-title ranking boost in `search()`:** when `raw_fts=False`, exact (case- and trailing-period-insensitive) section-title matches now rank first with a `+100.0` score boost (e.g. `search("theft", act="BNS")` puts s. 303 `#1`, `search("punishment for murder", act="BNS")` puts s. 103 `#1`). Non-exact BM25 scores and `raw_fts=True` remain unchanged; no index rebuild required.
- **`README.md` PyPI caption rule alignment (Option A):** replaced the 89 Unicode `─` (`U+2500`) dashes with 89 plain ASCII `-` dashes so the caption stays centered inside the horizontal rules on PyPI as well as GitHub while preserving the 3D ANSI Shadow `INDIAN-LEGAL` logo.
- Updated stale `v1.1.0` module docstrings in `tests/test_api_and_edges.py` and `tests/test_cli.py`.

## [1.2.0] - 2026-12-31

Default dataset: **`v2.3.3`** (no dataset changes; zero new runtime dependencies; 100% backwards-compatible with `1.1.0`).

### Added
- **Supplementary material tools** (`get_supplementary`, `get_footnotes`, `get_schedules`, plus `VALID_SUPPLEMENTARY_KINDS`): reads from the active local corpus `acts/` folder first (offline), then the `download_acts()` cache, and downloads only the single requested Act JSON on demand when `auto_download=True` (adds **0 MB** to the default download). Act-only (`footnotes` are page-keyed in 720 of 726 non-empty Acts; `schedules` use varied free-text headings across 374 Acts).
- **Act lineage tool** (`get_act_lineage(act)`): returns forward links (`repealed_by`, `replaced_by`, resolved `*_acts`, and `unresolved_*_ids` outside the 917-Act corpus) and reverse links (`repeals`, `replaces`).
- **Full CLI parity (10 new subcommands, 18 total):** `download-acts`, `verify`, `build-index`, `clear-cache` (safe dry-run default; requires `--yes` to delete), `resolve`, `chapters`, `lineage`, `footnotes`, `schedules`, and `supplementary`. Added `--status`, `--year-from`, and `--year-to` to `search`, `--no-index` to `download`, and copy-paste examples in `indian-legal --help`.
- **Pro-package internals:** PEP 561 `src/indian_legal/py.typed` marker (+ `"Typing :: Typed"` classifier), `src/indian_legal/__main__.py` (`python -m indian_legal`), and thread-safe per-thread SQLite connections in `db.py` (`threading.local()` with a lock-protected generation counter).
- **Mirror metadata links:** added `Dataset-InternetArchive` (`https://archive.org/details/indian-legal-central-acts-corpus`) and `MCP-Server` (`https://huggingface.co/spaces/GSMS-B/indian-legal-mcp`) to `pyproject.toml` `[project.urls]`.

### Fixed & Improved
- **`get_sections()` bare-string bug:** `get_sections("BNS", "103")` now wraps a single `int`/`str` into a 1-item list instead of iterating `"1"`, `"0"`, `"3"` (CLI `indian-legal get` now accepts 1 or more sections via `nargs="+"`).
- **Fuzzy search across aliases & initials:** indexed all `ACT_ALIASES` keys inside `_ActIndex` (so typos like `"Arbitraton Act"` resolve to `1996-26`) and added a low-priority auto-generated initials fallback inside `resolve_act()` only (scored strictly below the fuzzy threshold so scores remain descending; never used in `get_act()`).
- **Explicit-year precision in `resolve_act()`:** explicit-year queries like `"THE CONSUMER PROTECTION ACT, 1986"` skip yearless aliases so exact historical Acts rank `#1` (and when a title omits its year, `(name_norm, year)` matches entries like `"Repealing and Amending Act, 2023"` → `2023-37`).
- **Shared thread-safe internals:** `_ActIndex` now validates against `db.get_generation()` (one shared index across all threads, zero pinned SQLite connections), cold-start `build_index()` is protected by double-checked `_BUILD_LOCK`, and exited-thread SQLite handles are pruned automatically inside `get_connection()`.
- **No-freeze UX & single-pass hashing:** prints `Connecting to <mirror>...` on `stderr` before HTTP calls, computes SHA-256 and row counts in a single pass during `download()`, performs single-pass SHA-256 + JSONL validation in `verify()`, makes `info()` instant via cached `manifest.json` row counts or SQLite counts, prints a streaming notice before generator exports, and auto-builds the SQLite index at the end of `indian-legal download` (with `--no-index` opt-out).
- **Redesigned `README.md`** for PyPI/GitHub with crisp spaced ANSI Shadow banner, centered badges, full ecosystem links, and collapsible BibTeX citations.

## [1.1.0] - 2026-12-29

Default dataset: **`v2.3.3`** (no dataset changes).

### Added
- **Live built-in ASCII progress bars** (`src/indian_legal/progress.py`, zero external dependencies) on `download()`, `download_acts()`, `build_index()`, and `verify()` with `progress=True` default (and `--no-progress` CLI flag on `download`).
  - Written strictly to `sys.stderr` so `sys.stdout` (e.g., `--json` pipes) is never corrupted.
  - Throttled `\r` redraws (`0.1s`) only when `sys.stderr.isatty()` is `True`.
  - Gracefully handles missing/zero `Content-Length` and compressed `Content-Encoding` responses without crashing or exceeding `100%`.
- **`export(data, path, fmt=None, progress=True)` helper** (`.json`, `.jsonl`, `.csv`) with zero external dependencies, atomic writes, automatic parent directory creation, streaming `.jsonl`, Windows-safe UTF-8 CSV (`newline=""`), and JSON-encoding of nested `dict`/`list` fields.
- **CLI `--out PATH` flag** on `acts`, `get`, `chapter`, `search`, `map`, and `compare`.
- **`--limit 0` on `indian-legal acts`** (exports all matching rows automatically when `--out` is passed without `--limit`) and **`--top 0` on `indian-legal search`** (keeps respecting `--top` default `10` unless `--top 0` is given).

### Fixed
- **23×–58× faster `resolve_act()`:** added a thread-safe cached `_ActIndex` with O(1) lookup dicts, a character-trigram pre-filter, two reused `difflib.SequenceMatcher` instances, `heapq` top-`k` pruning, and on-demand hydration of only the final `top_k` hits (`top_k=10` exact: `355.14` → `14.99 ms/call`; typos: `173.83` → `5.03 ms/call`; aliases: `60.39` → `1.04 ms/call`). Cache resets automatically via `register_reset_callback()` on `build_index(force=True)`, `set_data_dir()`, and `clear_cache()`.
- **Upfront `source` validation in `download()`:** invalid mirrors (e.g., `download(source="kaggle")`) now raise `DownloadError` immediately even when files are already cached.
- **Constitution chapter display:** `indian-legal chapter COI "PART III"` now prints `Art. 12` instead of `s. 12`.
- **Consistent decimal MB units (`1 MB = 1,000,000 bytes`)** across `info()`, `download()`, `download_acts()`, `clear_cache()`, `export()`, `README.md`, and `docs/API_REFERENCE.md` (`123.54 MB` full / `57.14 MB` core).

### Changed
- Clarified `2019-hybrid` (`1961-43`, Income-tax Act, 1961) wording and labeled Zenodo Concept DOI `10.5281/zenodo.25677267` explicitly as the 150-Act Indian Legal Knowledge Base archive in `README.md` and `docs/API_REFERENCE.md`.

## [1.0.1] - 2026-12-29

Default dataset: **`v2.3.3`** (no dataset changes).

### Fixed
- Fixed `sqlite3.ProgrammingError: Cannot operate on a closed database.` when calling `build_index(force=True)` after an earlier query had already opened the SQLite connection (`_ACTIVE_CONN` is now properly reset via `reset_connections()`).
- Fixed `download_acts()` so it works standalone when only `acts.jsonl` (0.8 MB) is downloaded, without requiring `sections.jsonl` and `mappings.jsonl`.
- Added final post-download integrity check in `download()` verifying every expected file exists and is non-empty before returning success.
- Used direct atomic `tmp_path.replace(idx_path)` in `build_index()` (no `unlink()` gap).
- Added regression tests covering query → `build_index(force=True)` → query and standalone `_resolve_act_file_from_jsonl()`.

## [1.0.0] - 2026-12-29

Default dataset: **`v2.3.3`** (917 Acts, 40,679 sections, 2,629 old-to-new criminal law mappings, 47,988 chunks).

### Added
- Zero-dependency pure-Python library built on standard `sqlite3` + FTS5/BM25 (`0.42 ms` avg `get_section`, `17.8 ms` avg full-text search).
- **20 core functions:**
  - Setup & cache: `download`, `download_acts`, `set_data_dir`, `info`, `verify`, `clear_cache`, `build_index`
  - Discovery: `list_acts`, `get_act`, `resolve_act`, `list_chapters`
  - Reading: `get_section`, `get_sections`, `get_chapter`, `iter_sections`
  - Search: `search` (safe FTS5 query escaping by default; `raw_fts=True` opt-in)
  - Criminal law concordance: `map_section`, `compare_sections` (all 6 directions)
  - AI / ML utilities: `iter_chunks` (allowlist filtering for `active_only`), `train_val_split` (deterministic Act-level split)
- **8 UTF-8 safe CLI commands:** `download`, `info`, `acts`, `get`, `chapter`, `search`, `map`, `compare` (with `--json` support).
- **111 curated Indian law Act aliases** (including `BNS`, `BNSS`, `BSA`, `IPC`, `CrPC`, `IEA`, `COI`, `DPDP`, `IBC`, `RTI`, `JJ Act` → `2016-2`).
- Typed exception hierarchy (`IndianLegalError` and subclasses) with actionable error messages and suggestions.
- Support for `spent` status (5 expired Delhi Laws Special Provisions Acts), hyphenated section numbers (`45-IA` / `45IA`), mixed/blank chapters (`PART III`, `II.`, `VII A`), and read-only Kaggle dataset directories (`set_data_dir()`).
- Zero-API-key downloads from public Hugging Face with automatic GitHub fallback, atomic `.part` writes, LFS-pointer guards, and SHA-256 `manifest.json`.
- GitHub Actions workflow for PyPI Trusted Publishing (`.github/workflows/publish.yml`).
- Complete documentation (`README.md`, `docs/API_REFERENCE.md`) and unit, CLI, and exhaustive corpus test suites.
