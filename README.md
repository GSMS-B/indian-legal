# ⚖️ `indian-legal` (`v1.0.0`)

A fast, zero-dependency, offline Python library and CLI for **917 Indian Central Acts (1838–2026)**, **40,679 sections**, **47,988 RAG-ready chunks**, and **2,629 old-to-new criminal law mappings** (`IPC ↔ BNS`, `CrPC ↔ BNSS`, `IEA ↔ BSA`).

- **Tiny install:** Pure Python (`sqlite3` + `fts5` built in — zero heavy dependencies).
- **No API keys required:** Downloads directly from public **Hugging Face** (with **GitHub** fallback).
- **Works offline:** Builds one local SQLite search index (`corpus.db`) once inside `~/.cache/indian-legal/`.
- **Single-Act downloads supported:** Fetch just `BNS` or `["BNS", "BNSS", "BSA"]` with `download_acts()`.
- **Kaggle-ready:** Point `set_data_dir()` at `/kaggle/input/indian-legal-central-acts-corpus/data` with zero re-downloading.

---

## Install

```bash
pip install indian-legal
```

Then download the dataset once (no token or account needed):

```python
import indian_legal as il

il.download()          # ~123 MB uncompressed (one-time)
# or skip the chunked file for a smaller ~57 MB download:
# il.download(include_chunks=False)
```

Or use it in **Kaggle Notebooks** without downloading:

```python
import indian_legal as il

il.set_data_dir("/kaggle/input/indian-legal-central-acts-corpus/data")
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

# 2. Fetch several sections in order
secs = il.get_sections("CONSTITUTION-1950", [14, 19, 21])

# 3. Search all 40,679 sections offline (BM25 / SQLite FTS5)
# Note: Indian statutes say "apprehending arrest" (BNSS s. 482) rather than "anticipatory bail"
hits = il.search("apprehending arrest", act="BNSS", top_k=5)
for h in hits:
    print(h["citation"], h["section_title"], "->", h["score"])

# 4. Compare old vs new criminal law side by side
comparison = il.compare_sections("ipc_to_bns", 302)
print(comparison[0]["mapping_statement"])

# 5. Browse Acts by status or year
spent_acts = il.list_acts(status="spent")            # 5 expired Delhi Laws Acts
new_acts = il.list_acts(year_from=2020, year_to=2026)

# 6. Stream active RAG chunks (allowlist: in_force / constitutional, skips omitted/repealed)
for chunk in il.iter_chunks(active_only=True, act="DPDP"):
    print(chunk["chunk_id"], len(chunk["text"]))

# 7. Leakage-free ML split (always splits by act_id, never randomly by section)
splits = il.train_val_split(val_ratio=0.15, test_ratio=0.15, seed=42)
print(len(splits["train"]), len(splits["val"]), len(splits["test"]))
```

---

## Command-Line Tool (`indian-legal`)

```bash
indian-legal download
indian-legal info
indian-legal acts --status spent
indian-legal get BNS 103
indian-legal get BNS 103 --json
indian-legal chapter BNS VI
indian-legal search "apprehending arrest" --act BNSS --top 5
indian-legal map ipc_to_bns 302
indian-legal compare ipc_to_bns 302
```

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
- **Act statuses:** `in_force` (`770`), `replaced` (`69`), `repealed` (`44`), `partly_repealed` (`25`), `spent` (`5`), `struck_down` (`3`), `constitutional` (`1`).
- **Snapshot dates:** 142 India Code Acts reflect updates up to **2026**; 773 Zenodo-derived Acts reflect the law up to around **2020**; Income-tax Act, 1961 is **2019**; IEA 1872 is `pre-repeal`. Check `text_as_of` in `iter_chunks()`.
- **Not legal advice.** Always verify active provisions against the official Gazette of India (`indiacode.nic.in`).

---

## License & Citation

- **Package code:** [MIT License](https://github.com/GSMS-B/indian-legal/blob/main/LICENSE)
- **Downloaded dataset:** **CC BY 4.0** — built from **India Code / Gazette of India**, **Indian Legal Knowledge Base (v3.2.0, Zenodo DOI: [`10.5281/zenodo.25705182`](https://doi.org/10.5281/zenodo.25705182))**, and **Sakshi Parashar (2021), Zenodo DOI: [`10.5281/zenodo.5088102`](https://doi.org/10.5281/zenodo.5088102)**.

```bibtex
@dataset{indian_legal_knowledge_base_2026,
  author       = {Bugatha, Ganasyam Mani Sankar},
  title        = {Indian Legal Knowledge Base: Complete Structured JSON Corpus
                  of 150 Indian Acts and Codes (159 Files, 14,083 Sections)},
  year         = {2026},
  publisher    = {Zenodo / Hugging Face},
  version      = {3.2.0},
  doi          = {10.5281/zenodo.25705182},
  url          = {https://doi.org/10.5281/zenodo.25677267}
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

@dataset{indian_legal_central_acts_corpus_2026,
  author       = {Bugatha, Ganasyam Mani Sankar},
  title        = {Indian Legal: Central Acts Corpus (1838–2026)},
  year         = {2026},
  version      = {v2.3.3},
  license      = {CC-BY-4.0},
  note         = {Maintained independently by GSMS-B. Built from India Code,
                  Indian Legal Knowledge Base (v3.2.0), and Parashar (2021)
                  Zenodo DOI: 10.5281/zenodo.5088102.}
}
```

> **Related Paper (Upstream Dataset):** Parashar, S. et al. (2023). *CASRank: A ranking algorithm for legal statute retrieval*. DOI: [`10.1007/s11042-023-15464-0`](https://doi.org/10.1007/s11042-023-15464-0).

### Related Links
- **Dataset (GitHub):** https://github.com/GSMS-B/indian-legal-central-acts-corpus
- **Dataset (Hugging Face):** https://huggingface.co/datasets/GSMS-B/indian-legal-central-acts-corpus
- **Dataset (Kaggle):** https://www.kaggle.com/datasets/gsmsb06/indian-legal-central-acts-corpus
- **Zenodo Concept DOI:** https://doi.org/10.5281/zenodo.25677267
