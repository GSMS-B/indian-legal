"""Normalization helpers for Act names, chapter numbers, section numbers, and FTS5."""

from __future__ import annotations

import re

_ACT_ID_RE = re.compile(r"^\d{4}-\d+[A-Z]*$", re.IGNORECASE)
_LEAD_SEC_RE = re.compile(
    r"^(?:(?:sections?|secs?|articles?|arts?)\.?|s\.)\s*",
    re.IGNORECASE,
)
_LEAD_CH_RE = re.compile(
    r"^(?:chapter|chap\.?|ch\.?|part|pt\.?)\s+",
    re.IGNORECASE,
)
_LEAD_THE_RE = re.compile(r"^(?:the|an?)\s+", re.IGNORECASE)
_TRAIL_YEAR_RE = re.compile(r"[,\s]+\d{4}\s*$")
_NON_ALNUM_SPACE_RE = re.compile(r"[^a-z0-9]+")
_FTS_TOKEN_RE = re.compile(r"[A-Za-z0-9]+")
_HYPHEN_ALPHA_SPLIT_RE = re.compile(r"^(\d+)([A-Z]+)$")
_ACT_REF_RE = re.compile(r"\((\d+)\s+of\s+(\d{4})\)")


def is_act_id(value: str) -> bool:
    """Return True if ``value`` looks like a canonical ``act_id`` (e.g. ``2023-45``)."""
    v = value.strip()
    return bool(_ACT_ID_RE.match(v) or v.upper() == "CONSTITUTION-1950")


def normalize_act_name(name: str) -> str:
    """Normalize an Act name for exact/fuzzy comparison."""
    s = str(name or "").strip()
    s = _LEAD_THE_RE.sub("", s)
    s = _TRAIL_YEAR_RE.sub("", s)
    s = _NON_ALNUM_SPACE_RE.sub(" ", s.lower())
    return re.sub(r"\s+", " ", s).strip()


def normalize_act_name_with_year(name: str) -> str:
    """Normalize an Act name while retaining any trailing year."""
    s = str(name or "").strip()
    s = _LEAD_THE_RE.sub("", s)
    s = _NON_ALNUM_SPACE_RE.sub(" ", s.lower())
    return re.sub(r"\s+", " ", s).strip()


def normalize_section_number(section_number: int | str) -> str:
    """Normalize a section or article number (e.g. ``'s. 103 '`` -> ``'103'``)."""
    s = str(section_number if section_number is not None else "").strip()
    s = _LEAD_SEC_RE.sub("", s)
    s = s.rstrip(".").strip()
    s = re.sub(r"\s+", "", s).upper()
    return s


def section_number_candidates(section_number: int | str) -> list[str]:
    """Return ordered lookup candidates, handling hyphenated sections like ``45-IA``."""
    raw = str(section_number if section_number is not None else "").strip()
    norm = normalize_section_number(raw)
    if not norm:
        return []
    # Never strip a leading minus sign (so -5 does NOT silently match section 5).
    if norm.startswith("-"):
        return [norm]
    cands: list[str] = []
    for item in (norm, norm.replace("-", "")):
        if item and item not in cands:
            cands.append(item)
    # Hyphen-aware fallback: "45IA" -> "45-IA", "171I" -> "171-I"
    compact = norm.replace("-", "")
    m = _HYPHEN_ALPHA_SPLIT_RE.match(compact)
    if m:
        hyphened = f"{m.group(1)}-{m.group(2)}"
        if hyphened not in cands:
            cands.append(hyphened)
    # Trailing letter hyphen split for cases like "45ZI" -> "45Z-I"
    if len(compact) >= 3 and compact[-1].isalpha() and compact[-2].isalpha() and compact[:-2].isdigit():
        alt = f"{compact[:-1]}-{compact[-1]}"
        if alt not in cands:
            cands.append(alt)
    return cands


def normalize_chapter_number(chapter_number: int | str) -> str:
    """Normalize chapter numbers across Roman, digit, and ``PART`` styles."""
    s = str(chapter_number if chapter_number is not None else "").strip()
    # Strip trailing period like "III." -> "III"
    s = s.rstrip(".").strip()
    # Remove leading "CHAPTER ", "PART ", etc.
    s = _LEAD_CH_RE.sub("", s)
    s = re.sub(r"\s+", " ", s).upper().strip()
    # Normalize "VII A" -> "VIIA" alternative handled via candidates
    return s


def chapter_number_candidates(chapter_number: int | str) -> list[str]:
    """Return ordered chapter lookup candidates (handles ``PART I``, ``VII A``, ``III.``)."""
    raw = str(chapter_number if chapter_number is not None else "").strip().upper().rstrip(".")
    norm = normalize_chapter_number(chapter_number)
    cands: list[str] = []
    for item in (
        norm,
        raw,
        re.sub(r"\s+", "", norm),
        re.sub(r"\s+", " ", raw),
        f"PART {norm}" if norm and not norm.startswith("PART ") else "",
    ):
        if item and item not in cands:
            cands.append(item)
    return cands


def escape_fts_query(query: str) -> str:
    """Convert plain user text into a safe SQLite FTS5 query (no syntax errors).

    Punctuation and reserved operators (``-``, ``:``, ``"``, ``*``, ``()``,
    ``AND``, ``OR``, ``NOT``, ``NEAR``) are safely quoted as literal tokens.
    """
    tokens = _FTS_TOKEN_RE.findall(str(query or ""))
    if not tokens:
        return ""
    return " ".join(f'"{t}"' for t in tokens)


def parse_act_references(text: str | None) -> list[str]:
    """Best-effort extraction of ``(No of Year)`` Act IDs from free-text legal notes."""
    if not text:
        return []
    found: list[str] = []
    for num, yr in _ACT_REF_RE.findall(text):
        aid = f"{yr}-{num}"
        if aid not in found:
            found.append(aid)
    return found


def make_citation(act_name: str, section_number: str) -> str:
    """Build a human-friendly citation string for a section or Article."""
    name = str(act_name or "").strip()
    sec = str(section_number or "").strip()
    if "CONSTITUTION OF INDIA" in name.upper():
        return f"Constitution of India, Art. {sec}"
    return f"{name}, s. {sec}"
