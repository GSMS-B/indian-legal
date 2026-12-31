# `indian-legal` v1.3.0 — Complete API Reference

Every public function (**25 total**), parameter, return structure, exception (**8 total**), and CLI subcommand (**18 total**) is documented below in plain English.

> **Important:** Nothing is downloaded silently when you run `import indian_legal`. Call `indian_legal.download()` once, or call `indian_legal.set_data_dir("/path/to/data")` to use an existing local or Kaggle dataset folder. All sizes use **decimal megabytes (`1 MB = 1,000,000 bytes`)** consistently across the library and docs. All progress output goes to **`sys.stderr`** so `sys.stdout` (including `--json` pipes) is never corrupted. Connections are **thread-safe** (`threading.local()` with generation-based invalidation) and the package ships PEP 561 type markers (`py.typed`).

---

## 1. Setup, Download & Cache Management

### `download(version=None, include_chunks=True, force=False, source="auto", timeout=120, progress=True)`
Downloads the pinned dataset (`v2.3.3`) into `~/.cache/indian-legal/data/v2.3.3/` with **no API keys required**. Prints `Connecting to <mirror>...` before opening HTTP connections, uses public Hugging Face direct URLs by default with automatic fallback to GitHub (`media.githubusercontent.com` for LFS files, `raw.githubusercontent.com` for regular files), writes atomically via `.part` temporary files, and computes SHA-256 checksums + row counts in a single pass saved in `manifest.json`.

- **Parameters:**
  - `version` (`str | None`): Defaults to `"v2.3.3"`.
  - `include_chunks` (`bool`): `True` downloads all 4 files (`123.54 MB` total, including `66.40 MB` `sections_chunked.jsonl`). Pass `False` for core files only (`57.14 MB`: `acts.jsonl` `0.81 MB` + `sections.jsonl` `54.20 MB` + `mappings.jsonl` `2.13 MB`).
  - `force` (`bool`): Set `True` to re-download existing files.
  - `source` (`str`): `"auto"` (default), `"huggingface"`, or `"github"`. **Validated up front**, even when files are already cached.
  - `timeout` (`int`): Per-file network timeout in seconds (default `120`).
  - `progress` (`bool`): `True` (default) displays live ASCII progress bars and summaries on `sys.stderr`. Automatically omits `\r` redraws when stderr is not a TTY and omits `%` if `Content-Length` is missing or `Content-Encoding` is set.
- **Returns:** `pathlib.Path` to the downloaded data directory.
- **Raises:** `DownloadError` if `source` is invalid, an unsupported version is requested, or all mirrors fail.

### `download_acts(acts, dest_dir=None, force=False, timeout=60, progress=True)`
Downloads **one Act or a group of Acts** as full JSON files (which include `supplementary_material` footnotes & schedules). Works **standalone** even before running `download()` — if the full corpus isn't cached yet, it fetches only the tiny `0.81 MB` `acts.jsonl` index and then downloads the exact requested Act JSON files from GitHub `raw.githubusercontent.com` (non-LFS, zero auth).

- **Parameters:**
  - `acts` (`str | Iterable[str]`): Example `"BNS"` or `["BNS", "BNSS", "BSA"]` or `["2023-45"]`.
  - `dest_dir` (`str | Path | None`): Defaults to `~/.cache/indian-legal/acts/`.
  - `force` (`bool`): Re-download even if already cached.
  - `timeout` (`int`): Per-file timeout in seconds.
  - `progress` (`bool`): `True` (default) prints progress bars and summary to `sys.stderr`.
- **Returns:** `list[pathlib.Path]` pointing to each downloaded JSON file.
- **Example:**
  ```python
  import indian_legal as il
  files = il.download_acts(["BNS", "DPDP"])
  ```

### `set_data_dir(path)`
Uses any existing folder containing `acts.jsonl`, `sections.jsonl`, and `mappings.jsonl` (for example `/kaggle/input/datasets/gsmsb06/indian-legal-central-acts-corpus/data` — older Kaggle notebooks may still mount it at `/kaggle/input/indian-legal-central-acts-corpus/data`; copy the exact path from Kaggle's Input sidebar if unsure — or a local repo copy). The SQLite search index is **always** written inside a writable cache folder (`~/.cache/indian-legal/index/`), so read-only folders like Kaggle input mounts work without error.

- **Environment variables also supported:** `INDIAN_LEGAL_DATA_DIR`, `INDIAN_LEGAL_CACHE_DIR`.
- **Returns:** resolved `pathlib.Path`.
- **Raises:** `CorpusNotFoundError` if the folder does not exist or lacks required files.

### `info()`
Returns a fast status summary dict with `downloaded`, `corpus_version`, `data_dir`, `cache_root`, `index_ready`, `total_size_mb` (decimal MB), `has_chunks`, and `counts`. Reuses cached row counts from `manifest.json` (when file size matches) or reads `COUNT(*)` directly from the SQLite index when ready, falling back to line-counting only when needed.

### `verify(progress=True)`
Performs a **single-pass** check verifying every local JSONL file exists, parses cleanly line by line, and matches its recorded SHA-256 checksum (if present in `manifest.json`). Prints progress to `sys.stderr` when `progress=True`. Returns `{"ok": bool, "data_dir": str, "version": str, "counts": dict, "files": dict, "errors": list}`.

### `clear_cache(confirm=True)`
Deletes `~/.cache/indian-legal/` (both downloads and SQLite indexes). Pass `confirm=False` to preview how many decimal MB would be freed without deleting anything.

### `build_index(force=False, progress=True)`
Builds (or rebuilds) the single local SQLite FTS5/BM25 database (`corpus.db`). Runs automatically on your first query, printing progress strictly to `sys.stderr` when `progress=True`. Call manually to pre-warm or rebuild after editing files.

---

## 2. Discovering & Browsing Acts

### `list_acts(status=None, year_from=None, year_to=None, source=None)`
Returns a `list[dict]` of Act metadata sorted by `(year, act_id)`.

- **Valid `status` values:** `"in_force"`, `"replaced"`, `"repealed"`, `"partly_repealed"`, `"spent"`, `"struck_down"`, `"constitutional"`.
- **Valid `source` values:** `"India Code"`, `"Zenodo 5088102"`, `"Public web consolidation"`.
- **Example:**
  ```python
  il.list_acts(status="spent")
  il.list_acts(year_from=2020, year_to=2026)
  ```

### `get_act(identifier, prefer_active=True)`
Fetches metadata for one Act by `act_id` (`"2023-45"`), acronym (`"BNS"`, `"DPDP"`, `"COI"`), or exact name.

- **Duplicate base names across years** (18 cases, e.g. *Boilers Act* 1923 vs 2025): when `prefer_active=True` and exactly one matching Act is `in_force`/`constitutional`, that active Act is returned. Otherwise `AmbiguousActError` is raised listing every matching `act_id` and status.
- **Explicit year respected:** asking for `"Consumer Protection Act, 1986"` returns `1986-68` (never silently falls back to `2019-35`).
- **Returned keys:** `act_id`, `act_name`, `year`, `act_number`, `enactment_date`, `act_definition`, `status`, `repealed_by`, `replaced_by`, `repealed_by_refs` (best-effort parsed `act_id`s), `replaced_by_refs`, `text_source`, `source_file`, `output_file`, `total_sections`, `supplementary_counts`.
- **Raises:** `ActNotFoundError` or `AmbiguousActError`.

### `get_act_lineage(act, prefer_active=True)`
Returns forward and reverse repeal/replacement links for an Act:
- **Returned keys:** `act_id`, `act_name`, `status`, `repealed_by` (raw text), `replaced_by` (raw text), `repealed_by_acts`, `replaced_by_acts` (summary dicts for valid Central Act IDs inside the corpus), `unresolved_repealed_by_ids`, `unresolved_replaced_by_ids` (IDs outside the 917-Act corpus), `repeals`, and `replaces` (reverse lookup across all Acts).

### `resolve_act(query, top_k=5)`
Ranks candidate Acts using exact `act_id`, curated alias map (111 common Indian law acronyms/names), exact normalized title, substring match, `difflib` fuzzy matching across official titles **and** indexed `ACT_ALIASES` keys (so typos like `"Arbitraton Act"` resolve to `1996-26`), and a low-priority auto-generated initials fallback (skipping `the`, `of`, `and`, `for`, `in`, `act`; used only in `resolve_act()`, never in `get_act()`). Always returns a `list[dict]` (each with `score` and `match_type`), or `[]` if nothing is close.

> For topic queries like `"murder law"` or `"cheque bounce"`, use `search("murder")` or `search("dishonour of cheque")` instead.

### `list_chapters(act, prefer_active=True)`
Returns ordered chapter dicts (`act_id`, `chapter_number`, `chapter_title`, `section_count`). Returns `[]` if the Act has no chapter divisions (449 of 917 Acts).

---

## 3. Reading Sections & Chapters

### `get_section(act, section_number, strict=True, prefer_active=True)`
Returns a single section (or Constitutional Article).

- **Flexible section input:** accepts `103`, `"103"`, `"s. 103"`, `"Art. 21"`, `"45-IA"`, or `"45IA"` (automatically handles the 93 hyphenated section numbers in the corpus). Negative inputs like `-5` never match positive section `5`.
- **Returned keys:** `act_id`, `act_name`, `year`, `status`, `section_number`, `section_title`, `chapter_number`, `chapter_title`, `citation`, `text`.
- **Missing section:** raises `SectionNotFoundError` (with nearby suggestions) if `strict=True`, or returns `None` if `strict=False`.

### `get_sections(act, section_numbers, strict=False, prefer_active=True)`
Batch-fetches one or more sections while **preserving input order**. Accepts a single `int` / `str` (e.g. `"103"` — wrapped safely, never iterated character by character) or a sequence of section numbers, always returning `list[dict]`.

- `strict=False` (default): skips missing numbers and returns found sections as `list[dict]`.
- `strict=True`: raises `SectionNotFoundError` listing all missing section numbers.

### `get_supplementary(act, kind=None, auto_download=True, prefer_active=True, progress=True)`
Loads supplementary material from an Act's full JSON file without adding any size to the default download. Checks the active corpus `acts/` folder first (offline), then the `download_acts()` cache, and finally downloads just that single Act JSON if `auto_download=True`.

- `kind` (`str | None`): Optional category (`"footnotes"`, `"schedules"`, `"annexures"`, `"appendices"`, or `"forms"`; exported as `VALID_SUPPLEMENTARY_KINDS`).
- Returns `{"act_id", "act_name", "status", "source", "counts", "supplementary_material"}` when `kind=None`, or `{"act_id", "act_name", "status", "source", "kind", "data"}` when `kind` is specified.
- Raises `ValueError` for invalid `kind`, or `CorpusNotFoundError` when missing and `auto_download=False`.

### `get_footnotes(act, auto_download=True, prefer_active=True, progress=True)`
Act-only wrapper returning `{"act_id", "act_name", "status", "source", "footnotes"}` (no `section` parameter because footnotes in 720 of 726 non-empty Acts are page-keyed).

### `get_schedules(act, auto_download=True, prefer_active=True, progress=True)`
Act-only wrapper returning `{"act_id", "act_name", "status", "source", "schedules"}` (schedule headings vary across Acts, e.g. `'SCHEDULE'`, `'SCHEDULE I'`, `'SCHEDULE OF FORMS'`).

### `get_chapter(act, chapter_number, strict=True, prefer_active=True)`
Returns every section in a chapter as `list[dict]`. Normalizes Roman numerals (`"VI"`), digits (`"2"`), `"PART III"`, trailing periods (`"III."`), and spaced letters (`"VII A"`).

- Acts with no chapter divisions raise `ChapterNotFoundError` (explaining there are no chapter divisions) when `strict=True`, or return `[]` when `strict=False`.

### `iter_sections(act=None, status=None, active_only=False)`
Memory-efficient generator yielding section dicts from SQLite. Pass `active_only=True` to keep only `status in {"in_force", "constitutional"}`.

---

## 4. Offline Full-Text Search

### `search(query, act=None, status=None, active_only=False, year_from=None, year_to=None, top_k=10, raw_fts=False)`
Fast BM25 keyword search across all 40,679 sections using SQLite FTS5 (`porter unicode61` tokenizer, weighting `section_title` highest, then `act_name`, then `text`).

- **Safe by default:** punctuation (`-`, `:`, `"`, `()`, `*`) and reserved words (`AND`, `OR`, `NOT`) are automatically escaped so user queries never throw SQLite syntax errors.
- **Extra keys on each result:** `score` (higher = better match) and `snippet` (short excerpt with `[highlighted]` terms).
- **Returns:** `list[dict]` (`[]` if no matches).
- **Advanced:** pass `raw_fts=True` only if you want raw SQLite FTS5 query syntax.

---

## 5. Old ↔ New Criminal Law Concordance (2,629 Mappings)

Valid directions: `"bns_to_ipc"`, `"ipc_to_bns"`, `"bnss_to_crpc"`, `"crpc_to_bnss"`, `"bsa_to_iea"`, `"iea_to_bsa"`.

### `map_section(direction, section_number, strict=False)`
Returns `list[dict]` of matching transition records (`direction`, `id`, `lookup_key`, `status`, `mapping_statement`, `source`, `target`). Raises `InvalidDirectionError` if `direction` is invalid; returns `[]` (or raises `SectionNotFoundError` if `strict=True`) when unmapped.

### `compare_sections(direction, section_number, strict=False)`
Same as `map_section()`, plus attaches full `source_section` and `target_section` dicts (full statutory text side by side!).

---

## 6. RAG / AI / ML Utilities

### `iter_chunks(active_only=True, text_as_of=None, act=None)`
Streams `sections_chunked.jsonl` (47,988 chunks, max 2,398 chars, 0 char loss) lazily with minimal RAM.

- **`active_only=True` uses an allowlist:** keeps only rows where `status in {"in_force", "constitutional"}` and `section_status not in {"omitted", "repealed"}`. That cleanly excludes `replaced`, `repealed`, `partly_repealed`, `spent`, `struck_down`, and any future non-active status automatically.
- **`text_as_of` values:** `"2026"`, `"2020"`, `"2019-hybrid"` (Income-tax Act, 1961 `1961-43`: ~2019 consolidated text with selected later section notes/amendments), `"pre-repeal"`.

### `train_val_split(val_ratio=0.15, test_ratio=0.15, seed=42, active_only=False)`
Returns `{"train": [...], "val": [...], "test": [...]}` containing disjoint lists of `act_id`s. Always split legal ML datasets **by Act** so repeated boilerplate lines cannot leak between train and test.

---

## 7. Exporting Results

### `export(data, path, fmt=None, progress=True)`
Writes query results, a single record, or streamed generators (`iter_sections()`, `iter_chunks()`) to **`.json`**, **`.jsonl`**, or **`.csv`** with zero external dependencies.

- **Parameters:**
  - `data`: `dict`, `list[dict]`, or any iterable/generator of `dict` rows.
  - `path` (`str | Path`): Destination path; missing parent directories are created automatically. Format is inferred from extension unless `fmt` is specified.
  - `fmt` (`str | None`): Optional explicit `"json"`, `"jsonl"`, or `"csv"`.
  - `progress` (`bool`): `True` (default) prints a concise summary (row count, decimal size, resolved path) to `sys.stderr`.
- **Safe atomic writes & CSV rules:**
  - Writes to a `.part` temporary file first and swaps atomically via `replace()`.
  - Opens CSV with `encoding="utf-8", newline=""` (no blank lines between rows on Windows!).
  - Collects the union of fieldnames preserving order, writes `None` as `""`, and **JSON-encodes** nested `dict`/`list` values (e.g. `supplementary_counts`, `repealed_by_refs`, `source`, `target`).
  - Streams `.jsonl` row-by-row with low memory use even for all 47,988 chunks.
- **Returns:** resolved `pathlib.Path`.
- **Raises:** `ValueError` for unsupported format; `TypeError` if CSV rows are not dicts.

---

## 8. Exception Hierarchy

All exceptions inherit from `IndianLegalError`:
- `CorpusNotFoundError` — dataset not downloaded or `set_data_dir()` path invalid/incomplete
- `DownloadError` — invalid source, unsupported version, network/mirror/pointer failure during download
- `ActNotFoundError` — unknown Act ID/acronym/name (includes `.suggestions`)
- `AmbiguousActError` — multiple Acts match (includes `.candidates`)
- `SectionNotFoundError` — missing section (includes `.suggestions` when applicable)
- `ChapterNotFoundError` — missing chapter or Act has no chapters (`.has_chapters`)
- `InvalidDirectionError` — unknown criminal law concordance direction

---

## 9. CLI Reference

Run via `indian-legal` or `python -m indian_legal`. Running with **no arguments** in an interactive terminal (both `stdin` and `stdout` are TTYs) launches the guided **interactive terminal menu** (`indian_legal.menu`); in non-TTY / piped environments it prints help and exits with code `2`. All 18 subcommands automatically configure UTF-8 output (safe on Windows PowerShell `cp1252`), send progress/export summaries to `stderr`, support `--json` and `--out` for scripting, and catch `IndianLegalError` / `ValueError` / `TypeError` to print a clean message with exit code `1`.

```bash
indian-legal --version
indian-legal download [--no-chunks] [--force] [--source auto|huggingface|github] [--no-progress] [--no-index]
indian-legal download-acts ACT [ACT ...] [--dest DIR] [--force] [--no-progress] [--json]
indian-legal info [--json]
indian-legal verify [--no-progress] [--json]
indian-legal build-index [--force] [--no-progress]
indian-legal clear-cache [--dry-run] [--yes] [--json]
indian-legal acts [--status STATUS] [--year-from YEAR] [--year-to YEAR] [--limit N] [--out PATH] [--json]
indian-legal resolve QUERY [--top N] [--out PATH] [--json]
indian-legal chapters ACT [--out PATH] [--json]
indian-legal lineage ACT [--out PATH] [--json]
indian-legal get ACT SECTION [SECTION ...] [--out PATH] [--json]
indian-legal chapter ACT CHAPTER_NUMBER [--out PATH] [--json]
indian-legal footnotes ACT [--no-download] [--out PATH] [--json]
indian-legal schedules ACT [--no-download] [--out PATH] [--json]
indian-legal supplementary ACT [--kind footnotes|schedules|annexures|appendices|forms] [--no-download] [--out PATH] [--json]
indian-legal search QUERY [--act ACT] [--status STATUS] [--year-from YEAR] [--year-to YEAR] [--active-only] [--top N] [--out PATH] [--json]
indian-legal map DIRECTION SECTION [--out PATH] [--json]
indian-legal compare DIRECTION SECTION [--out PATH] [--json]
```

- `download`: automatically builds the SQLite search index after downloading (pass `--no-index` to skip).
- `get`: passing 1 section returns the single record (exact `v1.1.0` format); passing 2+ sections calls `get_sections()` and returns a list on `--json`.
- `clear-cache`: previews cache size safely by default; requires `--yes` (and no `--dry-run`) to delete.
- `acts`: `--limit 0` means all rows. When `--out` is passed without an explicit `--limit`, **all** matching rows are exported automatically.
- `search`: `--top 0` means all matches. When `--out` is passed, `--top` (default `10`) is respected unless `--top 0` is given.
- `chapter`: displays **`Art. 12`** (instead of `s. 12`) for the Constitution of India and preserves `Chapter PART III`.

### Companion Links
- **917-Act Corpus (GitHub / HF / Kaggle / Internet Archive / Zenodo):**
  - https://github.com/GSMS-B/indian-legal-central-acts-corpus
  - https://huggingface.co/datasets/GSMS-B/indian-legal-central-acts-corpus
  - https://www.kaggle.com/datasets/gsmsb06/indian-legal-central-acts-corpus
  - https://archive.org/details/indian-legal-central-acts-corpus
  - https://doi.org/10.5281/zenodo.25781126 (Concept DOI — always latest)
  - https://doi.org/10.5281/zenodo.25781127 (`v2.3.3`)
- **Indian Legal Knowledge Base (`v3.2.1`):** https://doi.org/10.5281/zenodo.25677267 · https://huggingface.co/datasets/GSMS-B/indian-legal-knowledge-base-json
- **Indian Legal MCP Server:** https://huggingface.co/spaces/GSMS-B/indian-legal-mcp
