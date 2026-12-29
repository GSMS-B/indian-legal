# Changelog

All notable changes to the `indian-legal` Python package are documented here.
This project follows [Semantic Versioning](https://semver.org/):
- **PATCH (`1.0.x`)**: bug fixes, doc updates, or minor polish.
- **MINOR (`1.x.0`)**: new backwards-compatible features (e.g., footnotes, schedules, pandas export).
- **MAJOR (`x.0.0`)**: breaking API changes.

## Package ↔ Dataset Compatibility

| Package Version | Default Dataset Version | Summary |
|---|---|---|
| `1.1.x` | `v2.3.3` | 917 Acts (1838–2026), 40,679 sections, 47,988 chunks, 2,629 mappings |
| `1.0.x` | `v2.3.3` | 917 Acts (1838–2026), 40,679 sections, 47,988 chunks, 2,629 mappings |

---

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
