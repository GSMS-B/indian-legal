<div align="center">

<p align="center">
  &#9878;&#65039; Open-source Python infrastructure for Indian Central Acts. &#9878;&#65039;
</p>

<p align="center">
  <img src="https://raw.githubusercontent.com/GSMS-B/indian-legal/main/docs/images/banner.png" alt="INDIAN-LEGAL — The Law of India, in One Local Import" width="100%" />
</p>

**Fast, zero-dependency, offline Python library & CLI for Indian statutory law.**

*Indian-Legal · 917 Central Acts (1838–2026) · 40,679 sections · 47,988 RAG chunks · 2,629 criminal law mappings*

<p align="center">
  <a href="https://github.com/GSMS-B/indian-legal"><img src="https://img.shields.io/badge/GitHub-indian--legal-181717?logo=github&logoColor=white" alt="GitHub Repository" /></a>
  <a href="https://huggingface.co/datasets/GSMS-B/indian-legal-central-acts-corpus"><img src="https://img.shields.io/badge/Hugging%20Face-Dataset-f59e0b?logo=huggingface&logoColor=white" alt="Hugging Face Dataset" /></a>
  <a href="https://www.kaggle.com/datasets/gsmsb06/indian-legal-central-acts-corpus"><img src="https://img.shields.io/badge/Kaggle-Dataset-20beff?logo=kaggle&logoColor=white" alt="Kaggle Dataset" /></a>
  <a href="https://doi.org/10.5281/zenodo.25781126"><img src="https://img.shields.io/badge/Zenodo-DOI-1e40af" alt="Zenodo Concept DOI" /></a>
  <br />
  <a href="https://archive.org/details/indian-legal-central-acts-corpus"><img src="https://img.shields.io/badge/Internet%20Archive-Mirror-334155?logo=internetarchive&logoColor=white" alt="Internet Archive Mirror" /></a>
  <a href="https://pypi.org/project/indian-legal/"><img src="https://img.shields.io/badge/Python-3.9%2B-16a34a?logo=python&logoColor=white" alt="Python 3.9+" /></a>
  <a href="https://github.com/GSMS-B/indian-legal/blob/main/LICENSE"><img src="https://img.shields.io/badge/code-MIT-475569" alt="Code License: MIT" /></a>
  <br />
  <a href="https://creativecommons.org/licenses/by/4.0/"><img src="https://img.shields.io/badge/data-CC%20BY%204.0-0284c7" alt="Data License: CC BY 4.0" /></a>
  <a href="https://github.com/GSMS-B/indian-legal/blob/main/pyproject.toml"><img src="https://img.shields.io/badge/dependencies-0-0d9488" alt="Zero Dependencies" /></a>
  <br />
  <a href="https://pypi.org/project/indian-legal/"><img src="https://img.shields.io/badge/PyPI-indian--legal-2563eb?logo=pypi&logoColor=white" alt="PyPI Package" /></a>
</p>

<p align="center">
  <strong>Contents:</strong>&nbsp;
  <a href="#what-you-get">What You Get</a> &middot;
  <a href="#install">Install</a> &middot;
  <a href="#quick-start">Quick Start</a> &middot;
  <a href="#interactive-terminal-ui-tui--cli-indian-legal">TUI &amp; CLI</a> &middot;
  <a href="#full-documentation">Docs</a> &middot;
  <a href="#dataset-coverage--limitations">Coverage</a> &middot;
  <a href="#license--citation">Citation</a> &middot;
  <a href="#related-links">Links</a>
</p>

</div>

---

> **Current release:** `v1.3.0` &nbsp;|&nbsp; **Pinned corpus:** `v2.3.3` &nbsp;|&nbsp; **Zenodo DOI:** [`10.5281/zenodo.25781126`](https://doi.org/10.5281/zenodo.25781126) &nbsp;|&nbsp; **No API keys or accounts required.**

## What You Get

`indian-legal` lets you look up exact Indian laws, search every section in milliseconds, compare old and new criminal codes, trace repealed/replaced Acts, inspect footnotes and schedules, and build AI/RAG pipelines — all locally on your own computer without scraping websites or paying for APIs.

- **&#9878;&#65039; Broad statutory coverage:** **917 Indian Central Acts (1838–2026)**, including the Constitution of India, cleaned into **40,679 sections** with chapter metadata and explicit enactment statuses (`in_force`, `replaced`, `repealed`, `partly_repealed`, `spent`, `struck_down`, `constitutional`).
- **&#128269; Instant offline search:** Builds one local SQLite FTS5/BM25 search index (`corpus.db`) inside `~/.cache/indian-legal/` once — query all 40,679 sections in milliseconds with no internet connection.
- **&#128260; Old-to-new criminal law mappings:** **2,629 bidirectional mappings** (`IPC ↔ BNS`, `CrPC ↔ BNSS`, `IEA ↔ BSA`) with side-by-side full text comparison.
- **&#128209; Footnotes, schedules & lineage:** Fetch supplementary materials (`footnotes`, `schedules`, `annexures`, `appendices`, `forms`) on demand without bloating the default download, and trace which Acts repealed or replaced another with `get_act_lineage()`.
- **&#128421;&#65039; Interactive Terminal UI (TUI):** Run bare `indian-legal` (or `python -m indian_legal`) in a terminal to open a guided, color-aware menu — search offline, read multiple sections, browse chapters, compare criminal codes, trace lineage, inspect footnotes/schedules, download the corpus, and export results without memorizing flags.
- **&#129302; Ready for RAG & machine learning:** **47,988 lossless chunks** tagged with snapshot dates and section statuses, plus safe `active_only` filtering and leakage-free `train_val_split()` grouped by Act.
- **&#128161; Human-friendly lookups:** Use short acronyms (`BNS`, `IPC`, `DPDP`, `RTI`, `COI`, `SEBI`, and 100+ more), official names, Act IDs, or even misspelled names and aliases — works with integers or strings (`103`, `"103"`, `"s. 103"`, `"45-IA"`).
- **&#128230; Zero runtime dependencies:** Pure Python (`sqlite3` + `fts5` built in, Python `3.9`–`3.13`), fully typed (`py.typed`), thread-safe for web apps (FastAPI/Streamlit), and callable via `indian-legal` or `python -m indian_legal`. No API keys — downloads directly from public **Hugging Face** (with **GitHub** fallback).
- **&#128187; Kaggle-ready & single-Act downloads:** Point `set_data_dir()` at `/kaggle/input/datasets/gsmsb06/indian-legal-central-acts-corpus/data` (older Kaggle notebooks may mount it at `/kaggle/input/indian-legal-central-acts-corpus/data` — copy the exact path from Kaggle's Input sidebar if unsure) with zero re-downloading, or fetch only `BNS` / `["BNS", "BNSS", "BSA"]` with `download_acts()`.
- **&#128190; Built-in export & live feedback:** Save any result or streamed generator to `.json`, `.jsonl`, or `.csv` via `il.export()` or CLI `--out`. Live ASCII progress bars and status lines run on slow/network operations (written to `stderr` so `--json` pipes stay clean).

---

## Install

```bash
pip install indian-legal
```

Then download the dataset once (no token or account needed; decimal MB units throughout, `1 MB = 1,000,000 bytes`):

```python
import indian_legal as il

il.download()          # 123.54 MB on disk (one-time, live progress bar on stderr)
# or skip the 66.40 MB chunked file for a smaller 57.14 MB download:
# il.download(include_chunks=False)
# pass progress=False to run silently
```

| File | Size (decimal MB) | Included when `include_chunks=False`? |
| --- | ---: | :---: |
| `acts.jsonl` | `0.81 MB` | Yes |
| `sections.jsonl` | `54.20 MB` | Yes |
| `mappings.jsonl` | `2.13 MB` | Yes |
| `sections_chunked.jsonl` | `66.40 MB` | No |
| **Total** | **`123.54 MB`** | **`57.14 MB`** |

Or use it in **Kaggle Notebooks** without downloading:

```python
import indian_legal as il

il.set_data_dir("/kaggle/input/datasets/gsmsb06/indian-legal-central-acts-corpus/data")
# Older Kaggle notebooks may mount it at:
# il.set_data_dir("/kaggle/input/indian-legal-central-acts-corpus/data")
```

Or download **only one Act or a group of Acts** (full JSON including footnotes & schedules):

```python
import indian_legal as il

paths = il.download_acts(["BNS", "BNSS", "BSA"])
print(paths)
```

---

## Quick Start

```python
import indian_legal as il

# 1. Look up a section by acronym, act_id, or name (int or str section numbers)
murder = il.get_section("BNS", 103)
print(murder["citation"])       # Bharatiya Nyaya Sanhita, 2023, s. 103
print(murder["section_title"])  # Punishment for murder
print(murder["text"])

# 2. Fetch one or several sections in order (accepts single int/str or a list)
secs = il.get_sections("CONSTITUTION-1950", [14, 19, 21])

# 3. Search all 40,679 sections offline (BM25 / SQLite FTS5)
# Note: Indian statutes say "apprehending arrest" (BNSS s. 482) rather than "anticipatory bail"
hits = il.search("apprehending arrest", act="BNSS", top_k=5)
for h in hits:
    print(h["citation"], h["section_title"], "->", h["score"])

# 4. Compare old vs new criminal law side by side
comparison = il.compare_sections("ipc_to_bns", 302)
print(comparison[0]["mapping_statement"])

# 5. Trace repeal / replacement lineage (forward and reverse)
lineage = il.get_act_lineage("IPC")
print(lineage["replaced_by"], "->", [a["act_id"] for a in lineage["replaced_by_acts"]])

# 6. Fetch footnotes, schedules, or other supplementary material on demand
footnotes = il.get_footnotes("IPC")
schedules = il.get_schedules("COI")
supp = il.get_supplementary("CPC")

# 7. Browse Acts by status or year
spent_acts = il.list_acts(status="spent")            # 5 expired Delhi Laws Acts
new_acts = il.list_acts(year_from=2020, year_to=2026)

# 8. Export any result or generator to .json, .jsonl, or .csv (Windows-safe UTF-8 CSV)
il.export(new_acts, "exports/recent_acts.csv")
il.export(il.iter_sections(act="DPDP"), "exports/dpdp_sections.jsonl")

# 9. Stream active RAG chunks (allowlist: in_force / constitutional, skips omitted/repealed)
for chunk in il.iter_chunks(active_only=True, act="DPDP"):
    print(chunk["chunk_id"], len(chunk["text"]))

# 10. Leakage-free ML split (always splits by act_id, never randomly by section)
splits = il.train_val_split(val_ratio=0.15, test_ratio=0.15, seed=42)
print(len(splits["train"]), len(splits["val"]), len(splits["test"]))
```

---

## Interactive Terminal UI (TUI) & CLI (`indian-legal`)

Run bare `indian-legal` (or `python -m indian_legal`) in any interactive terminal to launch the built-in **Terminal UI (TUI)** — zero extra installs, pure Python, responsive to terminal width (`wide` / `medium` / `narrow`), with live ANSI colors and pure ASCII fallback when needed:

<p align="center">
  <img src="https://raw.githubusercontent.com/GSMS-B/indian-legal/main/docs/images/tui-home.png" alt="indian-legal v1.3.0 Interactive Terminal UI" width="100%" />
</p>

- **Read & Search (`[1]`–`[3]`):** BM25 search with optional Act, active-only, and year filters; single/multi-section reader (handles `101, s. 103`, `Art. 21`, `45IA` / `45-IA`); and ordered chapter browser with pagination.
- **Compare & Explore (`[4]`–`[7]`):** Side-by-side criminal law comparisons across all 6 directions, Act finder/browser by status or year, interactive repeal/replacement lineage drill-down, and on-demand footnotes/schedules/annexures/appendices/forms.
- **Data & Setup (`[8]`–`[9]`):** Guided first-run download (full `123.54 MB`, core `57.14 MB`, single-Act JSONs, or existing Kaggle/local folder), SHA-256 verification, index rebuild, and safe cache clearing (requires typing exact `yes`).
- **Built-in guidance:** Every screen includes a copyable direct CLI shortcut, a two-step `.json` / `.jsonl` / `.csv` export flow with overwrite protection, and `/b` (back), `/m` (main menu), or `Ctrl+C` navigation. When `stdin`/`stdout` is piped or non-interactive, bare `indian-legal` prints help and exits cleanly with code `2`.

Or call any of the 18 CLI subcommands directly (use `python -m indian_legal` if your `Scripts` folder is not on `PATH`):

```bash
# Interactive Terminal UI (TUI — TTY only)
indian-legal                                                # opens guided terminal menu

# Setup & maintenance
indian-legal download                                       # downloads + builds search index (pass --no-index to skip)
indian-legal download --no-chunks --no-progress             # core files only, silent stderr
indian-legal download-acts BNS BNSS BSA                     # download individual full Act JSONs
indian-legal info                                           # instant corpus summary & paths
indian-legal verify                                         # single-pass SHA-256 + JSONL check
indian-legal build-index --force                            # rebuild SQLite FTS5 index
indian-legal clear-cache --dry-run                          # preview cache size (use --yes to delete)

# Discovery & browsing
indian-legal acts --status spent
indian-legal acts --status in_force --out active.csv        # exports all matching rows
indian-legal acts --limit 0 --json                          # --limit 0 = all rows
indian-legal resolve "arbitraton act"                       # fuzzy search across 917 Acts & aliases
indian-legal chapters BNS                                   # list chapters in an Act
indian-legal lineage IPC                                    # repeal/replacement history

# Reading, search & concordance
indian-legal get BNS 103                                    # single section
indian-legal get BNS 101 103 105 --json                     # multiple sections as JSON list
indian-legal chapter COI "PART III"                         # prints Art. 12, Art. 13, ...
indian-legal footnotes IPC                                  # Act footnotes (on demand)
indian-legal schedules COI                                  # Act schedules (on demand)
indian-legal supplementary CPC --kind appendices            # footnotes|schedules|annexures|appendices|forms
indian-legal search "apprehending arrest" --act BNSS --top 5
indian-legal search "murder" --active-only --year-from 2020 --top 0 --out murder_all.jsonl
indian-legal map ipc_to_bns 302 --out map_302.json
indian-legal compare ipc_to_bns 302 --out compare_302.csv
```

> **Note:** On `acts`, passing `--out` without `--limit` exports **all** matching Acts automatically. On `search`, `--out` respects `--top` (default `10`) unless you pass `--top 0` for all matches. All progress and export summaries print to `stderr`, so `--json` pipelines stay pure JSON.

---

## Full Documentation

See [`docs/API_REFERENCE.md`](https://github.com/GSMS-B/indian-legal/blob/main/docs/API_REFERENCE.md) for every function, parameter, return dictionary, exception class, and edge-case behavior.

### Error Handling Design
- Single-item getters (`get_act`, `get_section`, `get_chapter`) raise a typed exception inheriting from `IndianLegalError` (`ActNotFoundError`, `AmbiguousActError`, `SectionNotFoundError`, `ChapterNotFoundError`, `CorpusNotFoundError`, `InvalidDirectionError`) when something is missing or ambiguous, with clear suggestions.
- Pass `strict=False` on `get_section()`, `get_chapter()`, or `map_section()` to get `None` / `[]` instead of an exception.
- Plural/search helpers (`list_acts`, `list_chapters`, `resolve_act`, `search`, `map_section`) always return a `list` (`[]` when empty).

---

## Dataset Coverage & Limitations

- **Corpus version pinned:** `v2.3.3` (`917` Central Acts from `1838–2026`, `40,679` sections, `47,988` chunks, `2,629` criminal law mappings).
- **Snapshot dates:** 142 India Code Acts reflect updates up to **2026**; 773 Zenodo-derived Acts reflect the law up to around **2020**; Income-tax Act, 1961 (`1961-43`) is tagged **`2019-hybrid`** (base statute text consolidated around 2019 with selected later section notes/amendments merged); IEA 1872 is `pre-repeal`. Check `text_as_of` in `iter_chunks()`.
- **Footnotes note:** Footnotes in Acts derived from Parashar (2021) (720 of 726 Acts with footnotes are page-keyed) are indexed by page rather than section number, so `get_footnotes(act)` returns all footnotes for the Act as stored in its source JSON.

| Act Status | Count | Meaning |
| --- | ---: | --- |
| `in_force` | `770` | Currently active Central Acts |
| `replaced` | `69` | Superseded by a newer statute (e.g., IPC, CrPC, IEA, Income-tax Act 1961) |
| `repealed` | `44` | Repealed Acts retained for historical reference |
| `partly_repealed` | `25` | Acts with portions repealed |
| `spent` | `5` | Temporary enactments whose operational window expired |
| `struck_down` | `3` | Acts struck down by courts |
| `constitutional` | `1` | Constitution of India (`CONSTITUTION-1950`) |

> **Not legal advice.** Occasional parsing mistakes or minor inaccuracies may exist across historical texts. Always verify active provisions against the official Gazette of India (`indiacode.nic.in`).

---

## License & Citation

- **Package code:** [MIT License](https://github.com/GSMS-B/indian-legal/blob/main/LICENSE)
- **Downloaded dataset:** **CC BY 4.0** — **Indian Legal: Central Acts Corpus (`v2.3.3`, Zenodo DOI: [`10.5281/zenodo.25781127`](https://doi.org/10.5281/zenodo.25781127), Concept DOI: [`10.5281/zenodo.25781126`](https://doi.org/10.5281/zenodo.25781126))**, built from **India Code / Gazette of India**, **Indian Legal Knowledge Base (`v3.2.1`, Zenodo DOI: [`10.5281/zenodo.25780007`](https://doi.org/10.5281/zenodo.25780007); previous: `v3.2.0` `25705182`, `v3.1.0` `25677268`; Concept DOI: [`10.5281/zenodo.25677267`](https://doi.org/10.5281/zenodo.25677267))**, and **Sakshi Parashar (2021), Zenodo DOI: [`10.5281/zenodo.5088102`](https://doi.org/10.5281/zenodo.5088102)**.

<details>
<summary><strong>Click to expand BibTeX citations</strong></summary>

```bibtex
@dataset{indian_legal_central_acts_corpus_2026,
  author       = {Bugatha, Ganasyam Mani Sankar},
  title        = {Indian Legal: Central Acts Corpus (1838–2026)},
  year         = {2026},
  publisher    = {Zenodo},
  version      = {v2.3.3},
  license      = {CC-BY-4.0},
  doi          = {10.5281/zenodo.25781127},
  url          = {https://doi.org/10.5281/zenodo.25781126},
  note         = {Maintained independently by GSMS-B. Concept DOI (always latest): 10.5281/zenodo.25781126. Built from India Code,
                  Indian Legal Knowledge Base (v3.2.1, DOI: 10.5281/zenodo.25780007), and Parashar (2021)
                  Zenodo DOI: 10.5281/zenodo.5088102.}
}

@dataset{parashar_2021_annotated_central_acts,
  author       = {Parashar, Sakshi},
  title        = {An annotated dataset of Central Acts enacted by the Indian
                  Parliament for legal research},
  year         = {2021},
  publisher    = {Zenodo},
  version      = {v1},
  doi          = {10.5281/zenodo.5088102},
  url          = {https://doi.org/10.5281/zenodo.5088102}
}

@dataset{indian_legal_knowledge_base_2026,
  author       = {Bugatha, Ganasyam Mani Sankar},
  title        = {Indian Legal Knowledge Base: Structured JSON Corpus of Indian Acts and Codes},
  year         = {2026},
  publisher    = {Zenodo / Hugging Face},
  version      = {v3.2.1},
  doi          = {10.5281/zenodo.25780007},
  url          = {https://doi.org/10.5281/zenodo.25677267},
  note         = {Concept DOI (always latest): 10.5281/zenodo.25677267. Previous versions: v3.2.0 (10.5281/zenodo.25705182), v3.1.0 (10.5281/zenodo.25677268).}
}
```

</details>

> **Related Paper (Upstream Dataset):** Parashar, S. et al. (2023). *CASRank: A ranking algorithm for legal statute retrieval*. DOI: [`10.1007/s11042-023-15464-0`](https://doi.org/10.1007/s11042-023-15464-0).

---

## Related Links

**Package & Docs**
- **PyPI Package:** https://pypi.org/project/indian-legal/
- **GitHub Repository:** https://github.com/GSMS-B/indian-legal
- **Changelog:** https://github.com/GSMS-B/indian-legal/blob/main/CHANGELOG.md
- **Issues:** https://github.com/GSMS-B/indian-legal/issues

**917-Act Central Acts Corpus (`v2.3.3`)**
- **GitHub:** https://github.com/GSMS-B/indian-legal-central-acts-corpus
- **Hugging Face:** https://huggingface.co/datasets/GSMS-B/indian-legal-central-acts-corpus
- **Kaggle:** https://www.kaggle.com/datasets/gsmsb06/indian-legal-central-acts-corpus
- **Internet Archive:** https://archive.org/details/indian-legal-central-acts-corpus
- **Zenodo Concept DOI (always latest):** https://doi.org/10.5281/zenodo.25781126
- **Zenodo v2.3.3 DOI:** https://doi.org/10.5281/zenodo.25781127

**150-Act Indian Legal Knowledge Base (`v3.2.1`)**
- **Hugging Face:** https://huggingface.co/datasets/GSMS-B/indian-legal-knowledge-base-json
- **Zenodo Concept DOI (always latest):** https://doi.org/10.5281/zenodo.25677267
- **Zenodo v3.2.1 DOI:** https://doi.org/10.5281/zenodo.25780007 *(previous: [v3.2.0](https://doi.org/10.5281/zenodo.25705182), [v3.1.0](https://doi.org/10.5281/zenodo.25677268))*

---

<div align="center">
  <p><strong>Also by GSMS-B — connect Indian statutory law directly to AI assistants:</strong></p>
  <p>
    <a href="https://huggingface.co/spaces/GSMS-B/indian-legal-mcp"><img src="https://img.shields.io/badge/Indian%20Legal%20MCP-Live%20on%20Hugging%20Face%20Spaces-7c3aed?style=for-the-badge&logo=huggingface&logoColor=white" alt="Indian Legal MCP on Hugging Face Spaces" /></a>
  </p>
  <p>Made with &hearts; by <a href="https://github.com/GSMS-B"><strong>GSMS-B</strong></a> (Ganasyam Mani Sankar Bugatha) for the Indian legal community, legal researchers, RAG developers, and open-source AI builders.</p>
  <p><sub>Code: MIT License &middot; Data: CC BY 4.0 &middot; Not legal advice.</sub></p>
</div>
