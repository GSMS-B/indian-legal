"""Zero-dependency interactive terminal menu for ``indian-legal``.

Launched automatically when ``indian-legal`` or ``python -m indian_legal`` is
invoked with no arguments in an interactive terminal (TTY). Uses Python's
standard library exclusively (Python 3.9-3.13 compatible).
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import sys
import textwrap
from pathlib import Path
from typing import Any, Callable, NamedTuple, Sequence, TextIO

from . import __version__
from .api import (
    compare_sections,
    export,
    get_act,
    get_act_lineage,
    get_chapter,
    get_footnotes,
    get_schedules,
    get_section,
    get_sections,
    get_supplementary,
    iter_sections,
    list_acts,
    list_chapters,
    resolve_act,
    search,
)
from .cache import (
    CORPUS_VERSION,
    clear_cache,
    download,
    download_acts,
    info,
    set_data_dir,
    verify,
)
from .db import build_index
from .exceptions import (
    ActNotFoundError,
    AmbiguousActError,
    ChapterNotFoundError,
    IndianLegalError,
    SectionNotFoundError,
)

# Navigation sentinels
_BACK = object()
_MENU = object()

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
_SECTION_PREFIX_RE = re.compile(
    r"(?:\b(?:sections?|secs?|articles?|arts?|s)\.\s*|\b(?:sections?|secs?|articles?|arts?)\s+)",
    re.IGNORECASE,
)
_WINDOWS_QUOTE_SPECIAL_RE = re.compile(r'[\s"&|<>^()]')

_UNICODE_BOX_SAMPLE = "\u2500\u2502\u250c\u2510\u2514\u2518\u2588"
_UNICODE_EXTRA_SAMPLE = "\u2557\u2551\u2554\u2550\u255a\u255d\u2501\u2580\u2584\u00b7\u2194\u2192\u2014"

_WIDE_LOGO_UNICODE: tuple[str, ...] = (
    "██╗ ██╗  ██╗ █████╗  ██╗  ████╗  ██╗  ██╗       ██╗    █████╗  █████╗   ████╗  ██╗   ",
    "██║ ███╗ ██║ ██╔═██╗ ██║ ██╔═██╗ ███╗ ██║       ██║    ██╔══╝ ██╔═══╝  ██╔═██╗ ██║   ",
    "██║ ████╗██║ ██║ ██║ ██║ ██████║ ████╗██║ ████╗ ██║    ████╗  ██║ ███╗ ██████║ ██║   ",
    "██║ ██╔████║ ██║ ██║ ██║ ██╔═██║ ██╔████║ ╚═══╝ ██║    ██╔═╝  ██║  ██║ ██╔═██║ ██║   ",
    "██║ ██║╚███║ █████╔╝ ██║ ██║ ██║ ██║╚███║       █████╗ █████╗ ╚█████╔╝ ██║ ██║ █████╗",
    "╚═╝ ╚═╝ ╚══╝ ╚════╝  ╚═╝ ╚═╝ ╚═╝ ╚═╝ ╚══╝       ╚════╝ ╚════╝  ╚════╝  ╚═╝ ╚═╝ ╚════╝",
)

_WIDE_LOGO_ASCII: tuple[str, ...] = (
    "===  I N D I A N - L E G A L  ===",
)

# 3-row compact block logo (uniform 44-char width; fits inner >= 54 at cols >= 58).
_MEDIUM_LOGO_UNICODE: tuple[str, ...] = (
    "█ █▄ █ █▀▄ █ ▄▀▄ █▄ █   █   █▀▀ █▀▀ ▄▀▄ █   ",
    "█ █ ▀█ █ █ █ █▀█ █ ▀█ ▀ █   █▀▀ █ ▄ █▀█ █   ",
    "▀ ▀  ▀ ▀▀  ▀ ▀ ▀ ▀  ▀   ▀▀▀ ▀▀▀ ▀▀▀ ▀ ▀ ▀▀▀ ",
)

_MEDIUM_LOGO_ASCII: tuple[str, ...] = (
    "==  I N D I A N - L E G A L  ==",
)

_CRIMINAL_DIRECTIONS: tuple[tuple[str, str, str], ...] = (
    ("1", "ipc_to_bns", "IPC (1860) -> BNS (2023)"),
    ("2", "bns_to_ipc", "BNS (2023) -> IPC (1860)"),
    ("3", "crpc_to_bnss", "CrPC (1974) -> BNSS (2023)"),
    ("4", "bnss_to_crpc", "BNSS (2023) -> CrPC (1974)"),
    ("5", "iea_to_bsa", "IEA (1872) -> BSA (2023)"),
    ("6", "bsa_to_iea", "BSA (2023) -> IEA (1872)"),
)

_ACT_STATUSES: tuple[str, ...] = (
    "in_force",
    "replaced",
    "repealed",
    "partly_repealed",
    "spent",
    "struck_down",
    "constitutional",
)

_MENU_ITEMS: tuple[tuple[str, str, str], ...] = (
    ("1", "Search laws offline", "BM25 keyword search across 40,679 sections"),
    ("2", "Read section(s)", "Single or multiple sections (e.g. 101, 103)"),
    ("3", "Browse chapters", "Ordered chapters & section lists for an Act"),
    ("4", "Old vs new criminal laws", "IPC<->BNS, CrPC<->BNSS, IEA<->BSA compare"),
    ("5", "Find / browse Acts", "Resolve names, filter by status or year"),
    ("6", "Repeal / replacement lineage", "Trace forward and reverse statutory links"),
    ("7", "Footnotes / schedules / forms", "Supplementary JSON fetched on demand"),
    ("8", "Download / update corpus", "Full, core, single-Act, or local folder"),
    ("9", "Status / verify / index / cache", "Health checks, rebuild index, clear cache"),
    ("0", "Exit", "Leave the interactive menu"),
)
_CONTENT_MAX_WIDTH = 80
_MENU_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("READ & SEARCH", ("1", "2", "3")),
    ("COMPARE & EXPLORE", ("4", "5", "6", "7")),
    ("DATA & SETUP", ("8", "9")),
)
_MENU_BY_KEY: dict[str, tuple[str, str, str]] = {item[0]: item for item in _MENU_ITEMS}
_EXPORT_FORMAT_OPTIONS: tuple[tuple[str, str, str], ...] = (
    ("1", ".json", "JSON (.json)"),
    ("2", ".jsonl", "JSONL (.jsonl)"),
    ("3", ".csv", "CSV (.csv)"),
)
_EXPORT_EXTENSIONS = frozenset({".json", ".jsonl", ".csv"})


class _Glyphs(NamedTuple):
    unicode: bool
    tl: str
    tr: str
    bl: str
    br: str
    h: str
    v: str
    dot: str
    arrow: str
    biarrow: str
    dash: str
    heavy: str


_UNICODE_GLYPHS = _Glyphs(
    unicode=True,
    tl="\u250c",
    tr="\u2510",
    bl="\u2514",
    br="\u2518",
    h="\u2500",
    v="\u2502",
    dot="\u00b7",
    arrow="\u2192",
    biarrow="\u2194",
    dash="\u2014",
    heavy="\u2501",
)

_ASCII_GLYPHS = _Glyphs(
    unicode=False,
    tl="+",
    tr="+",
    bl="+",
    br="+",
    h="-",
    v="|",
    dot="*",
    arrow="->",
    biarrow="<->",
    dash="--",
    heavy="=",
)


class _Style:
    """Minimal ANSI color wrapper that becomes a no-op when disabled."""

    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled

    def _wrap(self, code: str, text: str) -> str:
        if not self.enabled or not text:
            return text
        return f"\x1b[{code}m{text}\x1b[0m"

    def bold(self, text: str) -> str:
        return self._wrap("1", text)

    def dim(self, text: str) -> str:
        return self._wrap("2", text)

    def brand(self, text: str) -> str:
        return self._wrap("36", text)

    def accent(self, text: str) -> str:
        return self._wrap("33", text)

    def green(self, text: str) -> str:
        return self._wrap("32", text)

    def red(self, text: str) -> str:
        return self._wrap("31", text)


def _enable_windows_vt() -> bool:
    """Enable ANSI VT100 processing on Windows consoles; return False on failure."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.windll.kernel32
        kernel32.GetStdHandle.argtypes = [wintypes.DWORD]
        kernel32.GetStdHandle.restype = wintypes.HANDLE
        kernel32.GetConsoleMode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel32.GetConsoleMode.restype = wintypes.BOOL
        kernel32.SetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.SetConsoleMode.restype = wintypes.BOOL

        handle = kernel32.GetStdHandle(wintypes.DWORD(-11))
        invalid_handle = ctypes.c_void_p(-1).value
        if not handle or handle == -1 or handle == invalid_handle:
            return False

        mode = wintypes.DWORD()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False

        enable_vt = 0x0004
        if mode.value & enable_vt:
            return True
        return bool(kernel32.SetConsoleMode(handle, mode.value | enable_vt))
    except Exception:
        return False


def _supports_color(stream: TextIO | None = None) -> bool:
    """Return True only when ANSI colors are safe and allowed for ``stream``."""
    out = sys.stdout if stream is None else stream
    if os.environ.get("NO_COLOR", "") != "":
        return False
    if os.environ.get("TERM", "").lower() == "dumb":
        return False
    checker = getattr(out, "isatty", None)
    if not callable(checker):
        return False
    try:
        if not checker():
            return False
    except Exception:
        return False
    if os.name == "nt":
        return _enable_windows_vt()
    return True


def _select_glyphs(stream: TextIO | None = None) -> _Glyphs:
    """Return Unicode box glyphs if ``stream.encoding`` can encode them, else ASCII."""
    out = sys.stdout if stream is None else stream
    enc = getattr(out, "encoding", None) or sys.getdefaultencoding() or "ascii"
    try:
        (_UNICODE_BOX_SAMPLE + _UNICODE_EXTRA_SAMPLE).encode(enc)
    except (LookupError, UnicodeEncodeError):
        return _ASCII_GLYPHS
    return _UNICODE_GLYPHS


def _visible_len(text: str) -> int:
    """Return display length of ``text`` ignoring ANSI SGR escape codes."""
    return len(_ANSI_RE.sub("", text))


def _truncate_plain(text: str, max_len: int) -> str:
    """Truncate plain text cleanly with ``...`` when it exceeds ``max_len``."""
    if max_len <= 0:
        return ""
    if len(text) <= max_len:
        return text
    if max_len <= 3:
        return text[:max_len]
    return text[: max_len - 3] + "..."


def _wrap_text(text: str, width: int, indent: str = "") -> list[str]:
    """Wrap multi-paragraph text to fit ``width`` columns while preserving blank lines."""
    inner_w = max(width - len(indent), 16)
    out: list[str] = []
    for raw_line in text.splitlines():
        if not raw_line.strip():
            out.append("")
            continue
        wrapped = textwrap.wrap(
            raw_line,
            width=inner_w,
            replace_whitespace=False,
            drop_whitespace=True,
            break_long_words=True,
            break_on_hyphens=False,
        )
        if not wrapped:
            out.append("")
        else:
            for chunk in wrapped:
                out.append(f"{indent}{chunk}")
    return out


def _quote_arg(value: str) -> str:
    """Quote a CLI argument safely for Windows cmd/PowerShell or POSIX shells."""
    if not value:
        return '""' if os.name == "nt" else "''"
    if os.name == "nt":
        if _WINDOWS_QUOTE_SPECIAL_RE.search(value):
            escaped = value.replace('"', '\\"')
            return f'"{escaped}"'
        return value
    return shlex.quote(value)


def _tokenize_sections(raw: str) -> list[str]:
    """Split free-text section input such as ``'s. 103 105'`` or ``'101, Art. 21'``."""
    cleaned = _SECTION_PREFIX_RE.sub("", raw.strip())
    tokens: list[str] = []
    seen: set[str] = set()
    for part in re.split(r"[\s,;]+", cleaned):
        tok = part.strip(".,;:")
        if not tok:
            continue
        key = tok.upper()
        if key not in seen:
            seen.add(key)
            tokens.append(tok)
    return tokens


def _terminal_cols() -> int:
    """Return current terminal width with a safe 80-column fallback."""
    return shutil.get_terminal_size((80, 24)).columns


def _box_top(inner: int, g: _Glyphs, style: _Style, title: str | None = None) -> str:
    if not title or inner < 7:
        return style.dim(g.tl + (g.h * inner) + g.tr)
    max_t = inner - 6
    shown = _truncate_plain(title, max_t)
    rem = inner - 4 - len(shown)
    return (
        style.dim(g.tl + (g.h * 2) + " ")
        + style.bold(shown)
        + style.dim(" " + (g.h * rem) + g.tr)
    )


def _box_bottom(inner: int, g: _Glyphs, style: _Style) -> str:
    return style.dim(g.bl + (g.h * inner) + g.br)


def _box_blank(inner: int, g: _Glyphs, style: _Style) -> str:
    return style.dim(g.v) + (" " * inner) + style.dim(g.v)


def _box_rule(inner: int, rule_len: int, g: _Glyphs, style: _Style) -> str:
    r_len = max(min(rule_len, inner), 0)
    gap = inner - r_len
    left = gap // 2
    right = gap - left
    return style.dim(g.v) + (" " * left) + style.dim(g.h * r_len) + (" " * right) + style.dim(g.v)


def _box_center(content: str, inner: int, g: _Glyphs, style: _Style) -> str:
    if _visible_len(content) > inner:
        plain = _truncate_plain(_ANSI_RE.sub("", content), inner)
        content = plain
    gap = max(inner - _visible_len(content), 0)
    left = gap // 2
    right = gap - left
    return style.dim(g.v) + (" " * left) + content + (" " * right) + style.dim(g.v)


def _box_left(content: str, inner: int, g: _Glyphs, style: _Style, pad_left: int = 2) -> str:
    pad_l = min(max(pad_left, 0), max(inner - 1, 0))
    avail = max(inner - pad_l, 0)
    if _visible_len(content) > avail:
        plain = _truncate_plain(_ANSI_RE.sub("", content), avail)
        content = plain
    pad_r = max(avail - _visible_len(content), 0)
    return style.dim(g.v) + (" " * pad_l) + content + (" " * pad_r) + style.dim(g.v)


def _source_label(inf: dict[str, Any]) -> str:
    """Classify the active corpus location as Local cache vs Custom / Kaggle folder."""
    if not inf.get("downloaded"):
        return "Not downloaded"
    data_dir = inf.get("data_dir")
    cache_root = inf.get("cache_root")
    version = inf.get("corpus_version") or CORPUS_VERSION
    if not data_dir or not cache_root:
        return "Custom / Kaggle folder"
    try:
        actual = Path(str(data_dir)).resolve()
        default = (Path(str(cache_root)) / "data" / str(version)).resolve()
    except (OSError, ValueError):
        return "Custom / Kaggle folder"
    return "Local cache" if actual == default else "Custom / Kaggle folder"


def _status_summary_line(inf: dict[str, Any], g: _Glyphs) -> str:
    """Format a compact plain-text status line for the main menu header."""
    sep = f" {g.dot} "
    if not inf.get("downloaded"):
        return f"Status: Not downloaded{sep}Choose [8] to download corpus"
    counts = inf.get("counts") or {}
    parts = [
        "Status: Ready" if inf.get("index_ready") else "Status: Downloaded (index not built)",
        str(inf.get("corpus_version") or CORPUS_VERSION),
    ]
    if counts.get("acts"):
        parts.append(f"{counts['acts']:,} Acts")
    if counts.get("sections"):
        parts.append(f"{counts['sections']:,} sections")
    if inf.get("total_size_mb") is not None:
        parts.append(f"{inf['total_size_mb']} MB")
    parts.append(_source_label(inf))
    return sep.join(parts)


def render_main_screen(
    inf: dict[str, Any],
    *,
    cols: int | None = None,
    style: _Style | None = None,
    glyphs: _Glyphs | None = None,
) -> str:
    """Render the responsive 3-tier boxed main menu header and choices."""
    width = _terminal_cols() if cols is None else max(int(cols), 20)
    st = _Style(False) if style is None else style
    g = _select_glyphs() if glyphs is None else glyphs

    lines: list[str] = []
    status_plain = _status_summary_line(inf, g)
    version_tag = f"v{__version__}"

    if width >= 94:
        inner = 90
        top_title = f"indian-legal {version_tag} {g.dot} offline" if inf.get("downloaded") else f"indian-legal {version_tag}"
        lines.append(_box_top(inner, g, st, title=top_title))
        lines.append(_box_blank(inner, g, st))
        logo = _WIDE_LOGO_UNICODE if g.unicode else _WIDE_LOGO_ASCII
        for row in logo:
            lines.append(_box_center(st.brand(row), inner, g, st))
        lines.append(_box_blank(inner, g, st))
        lines.append(_box_rule(inner, 84, g, st))
        caption = "T H E   L A W   O F   I N D I A ,   I N   O N E   L O C A L   I M P O R T"
        lines.append(_box_center(st.bold(caption), inner, g, st))
        lines.append(_box_rule(inner, 84, g, st))
        sub = f"Open-source Python library & CLI for Indian Central Acts {g.dot} by GSMS-B"
        lines.append(_box_center(st.dim(sub), inner, g, st))
        lines.append(_box_blank(inner, g, st))
        lines.append(_box_rule(inner, inner - 4, g, st))
        status_shown = _truncate_plain(status_plain, inner - 4)
        status_colored = st.green(status_shown) if inf.get("downloaded") and inf.get("index_ready") else st.accent(status_shown)
        lines.append(_box_left(status_colored, inner, g, st, pad_left=2))
        lines.append(_box_rule(inner, inner - 4, g, st))
        lines.append(_box_blank(inner, g, st))
        for group_idx, (group_title, keys) in enumerate(_MENU_GROUPS):
            if group_idx > 0:
                lines.append(_box_blank(inner, g, st))
            lines.append(_box_left(st.dim(group_title), inner, g, st, pad_left=3))
            for k in keys:
                key, title, desc = _MENU_BY_KEY[k]
                shown_desc = desc.replace("<->", g.biarrow)
                row_text = f"{st.accent(f'[{key}]')}  {st.bold(f'{title:<32s}')}  {st.dim(shown_desc)}"
                lines.append(_box_left(row_text, inner, g, st, pad_left=3))
        lines.append(_box_blank(inner, g, st))
        key, title, desc = _MENU_BY_KEY["0"]
        lines.append(_box_left(f"{st.accent(f'[{key}]')}  {st.bold(f'{title:<32s}')}  {st.dim(desc)}", inner, g, st, pad_left=3))
        lines.append(_box_blank(inner, g, st))
        lines.append(_box_rule(inner, inner - 4, g, st))
        footer = f"Not legal advice {g.dot} 'indian-legal --help' for direct CLI {g.dot} Ctrl+C to exit"
        lines.append(_box_center(st.dim(footer), inner, g, st))
        lines.append(_box_bottom(inner, g, st))

    elif width >= 58:
        inner = min(width - 2, 68)
        rule_n = max(min(inner - 4, 52), 16)
        lines.append(_box_top(inner, g, st, title=f"indian-legal {version_tag}"))
        lines.append(_box_blank(inner, g, st))
        logo = _MEDIUM_LOGO_UNICODE if g.unicode else _MEDIUM_LOGO_ASCII
        for row in logo:
            lines.append(_box_center(st.brand(row), inner, g, st))
        lines.append(_box_blank(inner, g, st))
        lines.append(_box_rule(inner, rule_n, g, st))
        cap = "THE LAW OF INDIA, IN ONE LOCAL IMPORT"
        lines.append(_box_center(st.bold(_truncate_plain(cap, inner - 2)), inner, g, st))
        lines.append(_box_rule(inner, rule_n, g, st))
        sub = f"Open-source Indian Central Acts {g.dot} by GSMS-B"
        for wline in _wrap_text(sub, inner - 2):
            lines.append(_box_center(st.dim(wline), inner, g, st))
        lines.append(_box_rule(inner, max(inner - 4, 16), g, st))
        for wline in _wrap_text(status_plain, inner - 4):
            colored = st.green(wline) if inf.get("downloaded") and inf.get("index_ready") else st.accent(wline)
            lines.append(_box_left(colored, inner, g, st, pad_left=2))
        lines.append(_box_rule(inner, max(inner - 4, 16), g, st))
        for group_idx, (group_title, keys) in enumerate(_MENU_GROUPS):
            if group_idx > 0:
                lines.append(_box_blank(inner, g, st))
            lines.append(_box_left(st.dim(group_title), inner, g, st, pad_left=2))
            for k in keys:
                key, title, desc = _MENU_BY_KEY[k]
                shown_desc = desc.replace("<->", g.biarrow)
                lines.append(_box_left(f"{st.accent(f'[{key}]')} {st.bold(title)}", inner, g, st, pad_left=2))
                lines.append(_box_left(st.dim(_truncate_plain(shown_desc, inner - 6)), inner, g, st, pad_left=6))
        lines.append(_box_blank(inner, g, st))
        key, title, desc = _MENU_BY_KEY["0"]
        lines.append(_box_left(f"{st.accent(f'[{key}]')} {st.bold(title)}", inner, g, st, pad_left=2))
        lines.append(_box_left(st.dim(_truncate_plain(desc, inner - 6)), inner, g, st, pad_left=6))
        lines.append(_box_rule(inner, max(inner - 4, 16), g, st))
        footer = f"Not legal advice {g.dot} 'indian-legal --help' for direct CLI {g.dot} Ctrl+C to exit"
        for fline in _wrap_text(footer, inner - 2):
            lines.append(_box_center(st.dim(fline), inner, g, st))
        lines.append(_box_bottom(inner, g, st))

    else:
        inner = max(width - 2, 20)
        rule_n = max(inner - 2, 16)
        lines.append(_box_top(inner, g, st, title=version_tag))
        if width >= 36:
            banner = f"{g.heavy}{g.heavy}  I N D I A N - L E G A L  {g.heavy}{g.heavy}"
        else:
            banner = "INDIAN-LEGAL"
        lines.append(_box_center(st.brand(_truncate_plain(banner, inner - 2)), inner, g, st))
        lines.append(_box_rule(inner, rule_n, g, st))
        cap_full = "The Law of India, One Local Import"
        if len(cap_full) <= inner - 2:
            lines.append(_box_center(st.bold(cap_full), inner, g, st))
        else:
            for wline in _wrap_text(cap_full, max(inner - 2, 16)):
                lines.append(_box_center(st.bold(wline), inner, g, st))
        lines.append(_box_center(st.dim("by GSMS-B"), inner, g, st))
        lines.append(_box_rule(inner, rule_n, g, st))
        for wline in _wrap_text(status_plain, max(inner - 2, 16)):
            colored = st.green(wline) if inf.get("downloaded") and inf.get("index_ready") else st.accent(wline)
            lines.append(_box_left(colored, inner, g, st, pad_left=1))
        lines.append(_box_rule(inner, rule_n, g, st))
        for key, title, _desc in _MENU_ITEMS:
            label = _truncate_plain(title, max(inner - 6, 8))
            lines.append(_box_left(f"{st.accent(f'[{key}]')} {st.bold(label)}", inner, g, st, pad_left=1))
        lines.append(_box_rule(inner, rule_n, g, st))
        footer = f"Not legal advice {g.dot} Ctrl+C to exit"
        if len(footer) <= inner - 2:
            lines.append(_box_center(st.dim(footer), inner, g, st))
        else:
            for fline in _wrap_text(footer, max(inner - 2, 16)):
                lines.append(_box_center(st.dim(fline), inner, g, st))
        lines.append(_box_bottom(inner, g, st))

    return "\n".join(lines)


def _refresh_info(state: dict[str, Any]) -> dict[str, Any]:
    """Fetch and cache corpus info safely even when un-downloaded or misconfigured."""
    try:
        data = info()
    except IndianLegalError as exc:
        data = {
            "downloaded": False,
            "corpus_version": CORPUS_VERSION,
            "data_dir": "",
            "cache_root": "",
            "index_ready": False,
            "total_size_mb": 0.0,
            "counts": {},
            "error": str(exc),
        }
    state["info"] = data
    return data


def _prompt_required(label: str, *, hint: str = "Enter=back, /m=menu") -> str | object:
    """Prompt for required free text. Blank, ``/b``, ``/back``, or Ctrl+C returns ``_BACK``."""
    try:
        raw = input(f"{label} ({hint}): ")
    except KeyboardInterrupt:
        print()
        return _BACK
    val = raw.strip()
    if not val:
        return _BACK
    low = val.lower()
    if low in ("/b", "/back"):
        return _BACK
    if low in ("/m", "/menu"):
        return _MENU
    return val


def _prompt_optional(label: str, *, hint: str = "Enter=skip, /b=back, /m=menu") -> str | None | object:
    """Prompt for optional free text. Blank returns ``None``."""
    try:
        raw = input(f"{label} ({hint}): ")
    except KeyboardInterrupt:
        print()
        return _BACK
    val = raw.strip()
    if not val:
        return None
    low = val.lower()
    if low in ("/b", "/back"):
        return _BACK
    if low in ("/m", "/menu"):
        return _MENU
    return val


def _prompt_optional_int(label: str, *, allow_zero: bool = True) -> int | None | object:
    """Prompt for an optional integer, validating input cleanly."""
    while True:
        raw = _prompt_optional(label)
        if raw is None or raw is _BACK or raw is _MENU:
            return raw
        assert isinstance(raw, str)
        try:
            num = int(raw)
        except ValueError:
            print(f"Please enter a whole number (got {raw!r}), or press Enter to skip.")
            continue
        if not allow_zero and num <= 0:
            print("Please enter a positive number, or press Enter to skip.")
            continue
        return num


def _prompt_yes_no(label: str, *, default: bool = False) -> bool | object:
    """Prompt for yes/no where blank Enter accepts ``default``."""
    suffix = "[Y/n]" if default else "[y/N]"
    while True:
        try:
            raw = input(f"{label} {suffix}: ")
        except KeyboardInterrupt:
            print()
            return _BACK
        low = raw.strip().lower()
        if not low:
            return default
        if low in ("/b", "/back"):
            return _BACK
        if low in ("/m", "/menu"):
            return _MENU
        if low in ("y", "yes"):
            return True
        if low in ("n", "no"):
            return False
        print("Please answer y/yes or n/no (or press Enter for default).")


def _prompt_choice(
    label: str,
    valid: Sequence[str],
    *,
    allow_blank_back: bool = False,
) -> str | object:
    """Prompt for an exact choice (case-insensitive) from ``valid``."""
    valid_set = {v.lower() for v in valid}
    while True:
        try:
            raw = input(f"{label}: ")
        except KeyboardInterrupt:
            print()
            return _BACK
        low = raw.strip().lower()
        if not low and allow_blank_back:
            return _BACK
        if low in ("/b", "/back"):
            return _BACK
        if low in ("/m", "/menu"):
            return _MENU
        if low in valid_set:
            return low
        print(f"Invalid choice {raw.strip()!r}. Valid options: {', '.join(valid)}")


def _pause(prompt: str = "Press Enter to continue...") -> object | None:
    try:
        raw = input(prompt)
    except KeyboardInterrupt:
        print()
        return _BACK
    low = raw.strip().lower()
    if low in ("/m", "/menu"):
        return _MENU
    return None


def _show_shortcut(command: str, style: _Style) -> None:
    print(style.dim(f"CLI shortcut: indian-legal {command}"))


def _print_heading(title: str, state: dict[str, Any]) -> None:
    st: _Style = state["style"]
    g: _Glyphs = state["glyphs"]
    w = min(max(_terminal_cols() - 2, 30), _CONTENT_MAX_WIDTH)
    print()
    print(st.brand(g.h * w))
    print(st.bold(f" {title}"))
    print(st.brand(g.h * w))


def _section_prefix(act_name: str | None) -> str:
    return "Art." if "CONSTITUTION OF INDIA" in (act_name or "").upper() else "s."


def _format_status(status: str, st: _Style, width: int = 0) -> str:
    text = f"{status:<{width}s}" if width > 0 else status
    if status in ("in_force", "constitutional"):
        return st.green(text)
    if status in ("repealed", "struck_down"):
        return st.red(text)
    return st.accent(text)


def _export_prompt(
    data: Any,
    state: dict[str, Any],
    *,
    default_ext: str = ".json",
    example_name: str = "export",
) -> object | None:
    """Two-step beginner-friendly export prompt with overwrite protection."""
    st: _Style = state["style"]
    g: _Glyphs = state["glyphs"]
    rec_ext = default_ext.lower() if default_ext.lower() in _EXPORT_EXTENSIONS else ".json"

    # Step 1: Choose export format
    print()
    print(st.bold("Choose export format:"))
    ext_by_choice: dict[str, str] = {}
    for num, ext_val, label in _EXPORT_FORMAT_OPTIONS:
        ext_by_choice[num] = ext_val
        rec_tag = " (recommended)" if ext_val == rec_ext else ""
        print(f"  {st.accent(f'[{num}]')} {label}{rec_tag}")
    print(st.dim("  [0] back"))

    while True:
        try:
            raw_fmt = input("Format (Enter=recommended): ")
        except KeyboardInterrupt:
            print()
            return _BACK
        fmt_low = raw_fmt.strip().lower()
        if not fmt_low:
            ext = rec_ext
            break
        if fmt_low in ("0", "/b", "/back"):
            return _BACK
        if fmt_low in ("/m", "/menu"):
            return _MENU
        if fmt_low in ext_by_choice:
            ext = ext_by_choice[fmt_low]
            break
        print(f"Invalid choice {raw_fmt.strip()!r}. Enter 1, 2, 3, 0, or press Enter for {rec_ext}.")

    # Step 2: Enter file name or path
    cwd = Path.cwd()
    print()
    print(f"Enter a file name (e.g. {example_name} {g.dash} no need to add {ext}) or a full path.")
    print(st.dim(f"If you only enter a name, it saves in your current folder: {cwd}"))

    while True:
        try:
            raw_path = input(f"File name or path (Enter=use {example_name}{ext}, /b=cancel, /m=menu): ")
        except KeyboardInterrupt:
            print()
            return _BACK
        val = raw_path.strip()
        low = val.lower()
        if low in ("/b", "/back"):
            return _BACK
        if low in ("/m", "/menu"):
            return _MENU
        if not val:
            dest = cwd / f"{example_name}{ext}"
            break
        dest = Path(val).expanduser()
        if low in _EXPORT_EXTENSIONS or (
            dest.name.startswith(".") and not dest.suffix and dest.name.lower() in _EXPORT_EXTENSIONS
        ):
            print("Please enter a file name, not just an extension.")
            continue
        if dest.is_dir():
            dest = dest / f"{example_name}{ext}"
            break
        if dest.suffix.lower() in _EXPORT_EXTENSIONS:
            if dest.suffix.lower() != ext:
                print(st.dim(f"Using explicit {dest.suffix.lower()} format from file name."))
            break
        dest = dest.with_name(dest.name + ext)
        break

    if dest.exists():
        overwrite = _prompt_yes_no(f"{dest} already exists. Overwrite?", default=False)
        if overwrite is _BACK or overwrite is _MENU:
            return overwrite
        if not overwrite:
            print("Export cancelled.")
            return None
    try:
        saved = export(data, dest, progress=True)
    except KeyboardInterrupt:
        print("\nExport cancelled.")
        return _BACK
    except (IndianLegalError, ValueError, TypeError, OSError) as exc:
        print(st.red(f"Export failed: {exc}"))
        return None
    print(st.green(f"Exported to: {saved}"))
    if saved.suffix.lower() == ".csv":
        print(st.dim("Tip: In Excel, enable Wrap Text (and expand the formula bar) to see full multi-line sections."))
    return None


def _paginate(
    items: Sequence[Any],
    render_item: Callable[[int, Any], str],
    *,
    title: str,
    state: dict[str, Any],
    page_size: int = 10,
    export_data: Any = None,
    default_ext: str = ".json",
    export_name: str = "results",
    allow_select: bool = False,
    item_label: str = "items",
) -> Any:
    """Paginate any sequence with next/prev/export/back and optional item selection."""
    st: _Style = state["style"]
    g: _Glyphs = state["glyphs"]
    total = len(items)
    if total == 0:
        print("No items to display.")
        return _BACK

    offset = 0
    while True:
        end = min(offset + page_size, total)
        page = items[offset:end]
        _print_heading(f"{title} ({offset + 1}-{end} of {total})", state)
        for idx, item in enumerate(page, 1):
            print(render_item(idx, item))
        print()

        valid: list[str] = ["0"]
        controls: list[str] = []
        if allow_select:
            controls.append(f"[1-{len(page)}] open")
            valid.extend(str(i) for i in range(1, len(page) + 1))
        if end < total:
            controls.append("[n] next")
            valid.append("n")
        if offset > 0:
            controls.append("[p] prev")
            valid.append("p")
        if export_data is not None:
            controls.append("[e] export")
            valid.append("e")
        controls.append("[0] back")
        print(st.dim("  " + "   ".join(controls)))
        valid_set = {v.lower() for v in valid}

        while True:
            try:
                raw_choice = input("Choose: ")
            except KeyboardInterrupt:
                print()
                return _BACK
            low = raw_choice.strip().lower()
            if low in ("/b", "/back"):
                return _BACK
            if low in ("/m", "/menu"):
                return _MENU
            if low == "n" and end >= total:
                print(st.dim(f"Already on the last page {g.dash} no more {item_label}."))
                continue
            if low == "p" and offset <= 0:
                print(st.dim("Already on the first page."))
                continue
            if low in valid_set:
                choice = low
                break
            print(f"Invalid choice {raw_choice.strip()!r}. Valid options: {', '.join(valid)}")

        if choice == "0":
            return _BACK
        if choice == "n" and end < total:
            offset += page_size
            continue
        if choice == "p" and offset > 0:
            offset = max(0, offset - page_size)
            continue
        if choice == "e" and export_data is not None:
            res = _export_prompt(export_data, state, default_ext=default_ext, example_name=export_name)
            if res is _MENU:
                return _MENU
            continue
        if allow_select and choice.isdigit():
            pos = int(choice) - 1
            if 0 <= pos < len(page):
                return page[pos]


def _pick_act_from_candidates(candidates: Sequence[dict[str, Any]], query: str, state: dict[str, Any]) -> dict[str, Any] | str | object:
    """Display numbered candidate Acts; returns Act dict, ``'retry'``, ``_BACK``, or ``_MENU``."""
    st: _Style = state["style"]
    print()
    print(st.bold(f"Matching Acts for {query!r}:"))
    shown = list(candidates[:8])
    for i, a in enumerate(shown, 1):
        score_txt = f" ({a['score']:.2f})" if "score" in a else ""
        print(f"  {st.accent(f'[{i}]')} {a['act_id']:18s} | {_format_status(a['status'], st, 15)} | {a['act_name']}{score_txt}")
    print(st.dim("  [r] search again   [0] back"))
    valid = [str(i) for i in range(1, len(shown) + 1)] + ["r", "0"]
    choice = _prompt_choice("Select Act", valid)
    if choice is _BACK or choice is _MENU:
        return choice
    if choice == "0":
        return _BACK
    if choice == "r":
        return "retry"
    return shown[int(choice) - 1]


def _pick_act(label: str, state: dict[str, Any]) -> dict[str, Any] | object:
    """Resolve an Act by ID/acronym/alias/name with fallback fuzzy picker."""
    st: _Style = state["style"]
    while True:
        query = _prompt_required(label)
        if query is _BACK or query is _MENU:
            return query
        assert isinstance(query, str)
        try:
            return get_act(query)
        except AmbiguousActError as exc:
            picked = _pick_act_from_candidates(exc.candidates, query, state)
            if picked == "retry":
                continue
            return picked
        except ActNotFoundError:
            candidates = resolve_act(query, top_k=8)
            if not candidates:
                print(st.accent(f"No matching Acts found for {query!r}. Try an acronym like BNS, IPC, COI, or a keyword."))
                continue
            picked = _pick_act_from_candidates(candidates, query, state)
            if picked == "retry":
                continue
            return picked
        except IndianLegalError as exc:
            print(st.red(f"Error: {exc}"))
            return _BACK


def _ensure_corpus(state: dict[str, Any]) -> bool:
    """Offer first-run download/folder setup if the corpus is not yet available."""
    inf = state.get("info") or _refresh_info(state)
    if inf.get("downloaded"):
        return True
    st: _Style = state["style"]
    _print_heading("Corpus Not Downloaded Yet", state)
    print("The Indian Legal Central Acts Corpus (v2.3.3) is not downloaded locally yet.")
    print("Full dataset: 123.54 MB (includes 47,988 RAG chunks). Core only: 57.14 MB.")
    print()
    print(f"  {st.accent('[1]')} Download full corpus (recommended, + search index)")
    print(f"  {st.accent('[2]')} Download core only (skip chunks, + search index)")
    print(f"  {st.accent('[3]')} Use an existing local / Kaggle folder")
    print(f"  {st.accent('[0]')} Back")
    choice = _prompt_choice("Choose", ["1", "2", "3", "0"])
    if choice in (_BACK, _MENU, "0"):
        return False
    if choice in ("1", "2"):
        include_chunks = choice == "1"
        try:
            download(include_chunks=include_chunks, progress=True)
            build_index(force=False, progress=True)
        except KeyboardInterrupt:
            print(st.accent("\nDownload cancelled. Re-run anytime to continue (a temporary .part file may remain)."))
            _refresh_info(state)
            return False
        except (IndianLegalError, OSError) as exc:
            print(st.red(f"Download failed: {exc}"))
            _refresh_info(state)
            return False
        refreshed = _refresh_info(state)
        return bool(refreshed.get("downloaded"))
    if choice == "3":
        folder = _prompt_required("Path to data folder containing acts.jsonl")
        if folder is _BACK or folder is _MENU:
            return False
        assert isinstance(folder, str)
        try:
            set_data_dir(folder)
        except (IndianLegalError, OSError) as exc:
            print(st.red(f"Could not set data folder: {exc}"))
            return False
        refreshed = _refresh_info(state)
        if refreshed.get("downloaded"):
            print(st.green(f"Using corpus at: {refreshed.get('data_dir')}"))
            return True
    return False


def _display_section(sec: dict[str, Any], state: dict[str, Any], *, allow_export: bool = True) -> object | None:
    """Display one full statutory section wrapped nicely for the current terminal width."""
    st: _Style = state["style"]
    g: _Glyphs = state["glyphs"]
    width = min(max(_terminal_cols() - 2, 36), _CONTENT_MAX_WIDTH)
    _print_heading(f"{sec['citation']} {g.dash} {sec['section_title']}", state)
    ch_txt = f"{sec['chapter_number']} {sec['chapter_title']}".strip()
    meta = f"Status: {_format_status(sec['status'], st)}"
    if ch_txt:
        meta += f"  |  Chapter: {ch_txt}"
    print(meta)
    print(st.dim(g.h * width))
    for line in _wrap_text(sec["text"], width):
        print(line)
    print()
    _show_shortcut(f"get {_quote_arg(sec['act_id'])} {_quote_arg(sec['section_number'])}", st)
    if not allow_export:
        return None
    print(st.dim("  [e] export   [0] back"))
    while True:
        ch = _prompt_choice("Choose", ["e", "0"], allow_blank_back=True)
        if ch is _BACK or ch is _MENU or ch == "0":
            return ch
        if ch == "e":
            res = _export_prompt(
                sec,
                state,
                default_ext=".json",
                example_name=f"{sec['act_id']}_{sec['section_number']}",
            )
            if res is _MENU:
                return _MENU


def _flow_search(state: dict[str, Any]) -> object | None:
    if not _ensure_corpus(state):
        return _BACK
    st: _Style = state["style"]
    g: _Glyphs = state["glyphs"]
    _print_heading("Search Laws Offline (BM25)", state)
    query = _prompt_required("Search keywords")
    if query is _BACK or query is _MENU:
        return query
    assert isinstance(query, str)

    act_id: str | None = None
    while True:
        act_raw = _prompt_optional("Filter to one Act (ID/acronym/name)")
        if act_raw is _BACK or act_raw is _MENU:
            return act_raw
        if not isinstance(act_raw, str):
            break
        try:
            act_id = get_act(act_raw)["act_id"]
            break
        except (ActNotFoundError, AmbiguousActError) as exc:
            cands = exc.candidates if isinstance(exc, AmbiguousActError) else resolve_act(act_raw, top_k=8)
            if not cands:
                print(st.accent(f"No Act matched {act_raw!r}. Try again or press Enter to search all Acts."))
                continue
            picked = _pick_act_from_candidates(cands, act_raw, state)
            if picked == "retry":
                continue
            if picked is _BACK or picked is _MENU:
                return picked
            assert isinstance(picked, dict)
            act_id = picked["act_id"]
            break

    active_only = _prompt_yes_no("Search only active laws (in_force / constitutional)?", default=False)
    if active_only is _BACK or active_only is _MENU:
        return active_only

    year_from = _prompt_optional_int("Year from (e.g. 2000)")
    if year_from is _BACK or year_from is _MENU:
        return year_from
    year_to = _prompt_optional_int("Year to (e.g. 2026)")
    if year_to is _BACK or year_to is _MENU:
        return year_to
    if isinstance(year_from, int) and isinstance(year_to, int) and year_from > year_to:
        print(st.accent(f"Invalid year range: year_from ({year_from}) is greater than year_to ({year_to})."))
        return _pause()

    max_hits = _prompt_optional_int("Max results (Enter=25, 0=all)", allow_zero=True)
    if max_hits is _BACK or max_hits is _MENU:
        return max_hits
    top_k = 25 if max_hits is None else (100_000 if max_hits == 0 else max(int(max_hits), 1))

    try:
        hits = search(
            query,
            act=act_id,
            active_only=bool(active_only),
            year_from=year_from if isinstance(year_from, int) else None,
            year_to=year_to if isinstance(year_to, int) else None,
            top_k=top_k,
        )
    except IndianLegalError as exc:
        print(st.red(f"Search error: {exc}"))
        return _pause()

    cmd_parts = ["search", _quote_arg(query)]
    if act_id:
        cmd_parts += ["--act", _quote_arg(act_id)]
    if active_only:
        cmd_parts.append("--active-only")
    if isinstance(year_from, int):
        cmd_parts += ["--year-from", str(year_from)]
    if isinstance(year_to, int):
        cmd_parts += ["--year-to", str(year_to)]
    if max_hits == 0:
        cmd_parts += ["--top", "0"]
    elif max_hits is not None:
        cmd_parts += ["--top", str(max_hits)]
    _show_shortcut(" ".join(cmd_parts), st)

    if not hits:
        print(st.accent(f"No matches found for {query!r}."))
        return _pause()

    width = min(max(_terminal_cols() - 6, 30), 84)

    def _render_hit(idx: int, h: dict[str, Any]) -> str:
        head = f"  {st.accent(f'[{idx}]')} {st.bold(h['citation'])} {g.dash} {h['section_title']} [{_format_status(h['status'], st)}] ({h['score']})"
        snip = (h.get("snippet") or "").replace("\n", " ").strip()
        if snip:
            return head + "\n      " + st.dim(_truncate_plain(snip, width))
        return head

    while True:
        picked = _paginate(
            hits,
            _render_hit,
            title=f"Search results for {query!r}",
            state=state,
            page_size=10,
            export_data=hits,
            default_ext=".csv",
            export_name="search_results",
            allow_select=True,
            item_label="results",
        )
        if picked is _BACK or picked is _MENU:
            return picked
        if isinstance(picked, dict):
            res = _display_section(picked, state, allow_export=True)
            if res is _MENU:
                return _MENU


def _flow_read_sections(state: dict[str, Any], preselected_act: dict[str, Any] | None = None) -> object | None:
    if not _ensure_corpus(state):
        return _BACK
    st: _Style = state["style"]
    g: _Glyphs = state["glyphs"]
    _print_heading("Read Section(s)", state)
    act = preselected_act if preselected_act is not None else _pick_act("Act ID, acronym, or name (e.g. BNS, COI)", state)
    if act is _BACK or act is _MENU:
        return act
    assert isinstance(act, dict)

    raw_secs = _prompt_required("Section/Article number(s) (e.g. 103 or 101, 103 or s. 103 105)")
    if raw_secs is _BACK or raw_secs is _MENU:
        return raw_secs
    assert isinstance(raw_secs, str)

    tokens = _tokenize_sections(raw_secs)
    if not tokens:
        print(st.accent("No section numbers found in your input."))
        return _pause()

    try:
        if len(tokens) == 1:
            sec = get_section(act["act_id"], tokens[0], strict=True)
            assert sec is not None
            return _display_section(sec, state, allow_export=True)
        secs = get_sections(act["act_id"], tokens, strict=False)
    except (SectionNotFoundError, IndianLegalError) as exc:
        print(st.red(f"Error: {exc}"))
        return _pause()

    found_keys = {str(s["section_number"]).upper().replace("-", "") for s in secs}
    missing = [t for t in tokens if t.upper().replace("-", "") not in found_keys]
    if missing:
        print(st.accent(f"Note: not found in {act['act_id']}: {', '.join(missing)}"))
    if not secs:
        return _pause()

    width = min(max(_terminal_cols() - 2, 36), _CONTENT_MAX_WIDTH)
    _print_heading(f"{act['act_name']} ({act['act_id']}) {g.dash} {len(secs)} section(s)", state)
    for i, sec in enumerate(secs):
        if i > 0:
            print(st.dim(g.heavy * width))
        print(st.bold(f"{sec['citation']} {g.dash} {sec['section_title']}"))
        for line in _wrap_text(sec["text"], width):
            print(line)
        print()

    quoted = " ".join(_quote_arg(t) for t in tokens)
    _show_shortcut(f"get {_quote_arg(act['act_id'])} {quoted}", st)
    print(st.dim("  [e] export   [0] back"))
    while True:
        ch = _prompt_choice("Choose", ["e", "0"], allow_blank_back=True)
        if ch is _BACK or ch is _MENU or ch == "0":
            return ch
        if ch == "e":
            res = _export_prompt(secs, state, default_ext=".json", example_name=f"{act['act_id']}_sections")
            if res is _MENU:
                return _MENU


def _flow_chapters(state: dict[str, Any], preselected_act: dict[str, Any] | None = None) -> object | None:
    if not _ensure_corpus(state):
        return _BACK
    st: _Style = state["style"]
    g: _Glyphs = state["glyphs"]
    _print_heading("Browse Chapters", state)
    act = preselected_act if preselected_act is not None else _pick_act("Act ID, acronym, or name (e.g. BNS, COI)", state)
    if act is _BACK or act is _MENU:
        return act
    assert isinstance(act, dict)

    chapters = list_chapters(act["act_id"])
    _show_shortcut(f"chapters {_quote_arg(act['act_id'])}", st)
    if not chapters:
        print(st.accent(f"{act['act_name']} ({act['act_id']}) has no chapter divisions in the corpus."))
        show_preview = _prompt_yes_no("List its sections directly instead?", default=True)
        if show_preview is _BACK or show_preview is _MENU or not show_preview:
            return show_preview if show_preview in (_BACK, _MENU) else _BACK
        secs = list(iter_sections(act=act["act_id"]))
        prefix = _section_prefix(act["act_name"])
        while True:
            picked = _paginate(
                secs,
                lambda i, s: f"  {st.accent(f'[{i}]')} {prefix} {s['section_number']}: {s['section_title']}",
                title=f"Sections of {act['act_id']}",
                state=state,
                page_size=15,
                export_data=secs,
                default_ext=".json",
                export_name=f"{act['act_id']}_sections",
                allow_select=True,
                item_label="sections",
            )
            if picked is _BACK or picked is _MENU:
                return picked
            if isinstance(picked, dict):
                res = _display_section(picked, state, allow_export=True)
                if res is _MENU:
                    return _MENU

    # Map only chapters with a non-empty chapter_number to selectable indices (Guard 2).
    selectable: dict[str, dict[str, Any]] = {}
    idx = 0
    _print_heading(f"Chapters for {act['act_name']} ({act['act_id']})", state)
    has_unnumbered = False
    for c in chapters:
        ch_num = str(c.get("chapter_number") or "").strip()
        ch_title = str(c.get("chapter_title") or "").strip()
        cnt = c.get("section_count", 0)
        if not ch_num:
            has_unnumbered = True
            label = f"(unnumbered) {ch_title}".strip()
            print(f"  {st.dim('[-]')} {st.dim(label)} ({cnt} sec(s))")
            continue
        idx += 1
        selectable[str(idx)] = c
        label = f"{ch_num} {ch_title}".strip()
        print(f"  {st.accent(f'[{idx}]')} {label} ({cnt} sec(s))")

    if has_unnumbered:
        print(st.dim("  Note: (unnumbered) entries have no chapter number and cannot be opened individually."))
    print(st.dim("  [e] export chapter list   [0] back"))

    valid = list(selectable.keys()) + ["e", "0"]
    while True:
        choice = _prompt_choice("Choose chapter", valid)
        if choice is _BACK or choice is _MENU or choice == "0":
            return choice
        if choice == "e":
            res = _export_prompt(chapters, state, default_ext=".csv", example_name=f"{act['act_id']}_chapters")
            if res is _MENU:
                return _MENU
            continue
        ch_row = selectable[str(choice)]
        ch_num = str(ch_row["chapter_number"]).strip()
        try:
            secs = get_chapter(act["act_id"], ch_num, strict=True)
        except (ChapterNotFoundError, IndianLegalError) as exc:
            print(st.red(f"Error: {exc}"))
            continue
        _show_shortcut(f"chapter {_quote_arg(act['act_id'])} {_quote_arg(ch_num)}", st)
        prefix = _section_prefix(act["act_name"])
        while True:
            picked = _paginate(
                secs,
                lambda i, s: f"  {st.accent(f'[{i}]')} {prefix} {s['section_number']} {g.dash} {s['section_title']}",
                title=f"{act['act_id']} Chapter {ch_num}",
                state=state,
                page_size=15,
                export_data=secs,
                default_ext=".json",
                export_name=f"{act['act_id']}_ch_{ch_num.replace(' ', '_')}",
                allow_select=True,
                item_label="sections",
            )
            if picked is _BACK:
                break
            if picked is _MENU:
                return _MENU
            if isinstance(picked, dict):
                res = _display_section(picked, state, allow_export=True)
                if res is _MENU:
                    return _MENU


def _flow_compare(state: dict[str, Any]) -> object | None:
    if not _ensure_corpus(state):
        return _BACK
    st: _Style = state["style"]
    g: _Glyphs = state["glyphs"]
    _print_heading("Old vs New Criminal Laws", state)
    for num, _key, desc in _CRIMINAL_DIRECTIONS:
        shown = desc.replace("->", g.arrow)
        print(f"  {st.accent(f'[{num}]')} {shown}")
    print(st.dim("  [0] back"))
    choice = _prompt_choice("Direction", [d[0] for d in _CRIMINAL_DIRECTIONS] + ["0"])
    if choice is _BACK or choice is _MENU or choice == "0":
        return choice
    direction = next(d[1] for d in _CRIMINAL_DIRECTIONS if d[0] == choice)

    raw_sec = _prompt_required("Section number (e.g. 302 or 103)")
    if raw_sec is _BACK or raw_sec is _MENU:
        return raw_sec
    assert isinstance(raw_sec, str)
    tokens = _tokenize_sections(raw_sec)
    sec_num = tokens[0] if tokens else raw_sec.strip()

    try:
        rows = compare_sections(direction, sec_num, strict=False)
    except IndianLegalError as exc:
        print(st.red(f"Error: {exc}"))
        return _pause()

    _show_shortcut(f"compare {direction} {_quote_arg(sec_num)}", st)
    if not rows:
        print(st.accent(f"No mapping found for {direction} section {sec_num!r}."))
        return _pause()

    width = min(max(_terminal_cols() - 2, 36), _CONTENT_MAX_WIDTH)
    for r in rows:
        _print_heading(f"[{r['status']}] {r['mapping_statement']}", state)
        src = r.get("source_section")
        tgt = r.get("target_section")
        if src:
            print(st.bold(f"SOURCE: {src['citation']} {g.dash} {src['section_title']}"))
            for line in _wrap_text(src["text"], width):
                print(line)
            print()
        if tgt:
            print(st.bold(f"TARGET: {tgt['citation']} {g.dash} {tgt['section_title']}"))
            for line in _wrap_text(tgt["text"], width):
                print(line)
            print()
        if not src and not tgt:
            print(st.dim("No section text attached to this mapping entry."))

    print(st.dim("  [e] export   [0] back"))
    while True:
        ch = _prompt_choice("Choose", ["e", "0"], allow_blank_back=True)
        if ch is _BACK or ch is _MENU or ch == "0":
            return ch
        if ch == "e":
            res = _export_prompt(rows, state, default_ext=".json", example_name=f"compare_{direction}_{sec_num}")
            if res is _MENU:
                return _MENU


def _act_action_menu(act: dict[str, Any], state: dict[str, Any]) -> object | None:
    st: _Style = state["style"]
    g: _Glyphs = state["glyphs"]
    while True:
        _print_heading(f"{act['act_name']} ({act['act_id']})", state)
        print(f"Status: {_format_status(act['status'], st)}  |  Year: {act.get('year')}  |  Sections: {act.get('total_sections')}")
        if act.get("enactment_date"):
            print(f"Enactment date: {act['enactment_date']}")
        if act.get("text_source"):
            print(f"Text source: {act['text_source']}")
        if act.get("replaced_by"):
            print(f"Replaced by: {act['replaced_by']}")
        if act.get("repealed_by"):
            print(f"Repealed by: {act['repealed_by']}")
        print()
        print(f"  {st.accent('[1]')} Read section(s)")
        print(f"  {st.accent('[2]')} Browse chapters")
        print(f"  {st.accent('[3]')} View repeal / replacement lineage")
        print(f"  {st.accent('[4]')} Footnotes / schedules / forms")
        print(f"  {st.accent('[5]')} Export Act metadata")
        print(st.dim("  [0] back"))
        choice = _prompt_choice("Choose", ["1", "2", "3", "4", "5", "0"])
        if choice is _BACK or choice is _MENU or choice == "0":
            return choice
        if choice == "1":
            res = _flow_read_sections(state, preselected_act=act)
        elif choice == "2":
            res = _flow_chapters(state, preselected_act=act)
        elif choice == "3":
            res = _flow_lineage(state, preselected_act=act)
        elif choice == "4":
            res = _flow_supplementary(state, preselected_act=act)
        elif choice == "5":
            res = _export_prompt(act, state, default_ext=".json", example_name=f"act_{act['act_id']}")
        else:
            res = None
        if res is _MENU:
            return _MENU


def _flow_acts(state: dict[str, Any]) -> object | None:
    if not _ensure_corpus(state):
        return _BACK
    st: _Style = state["style"]
    _print_heading("Find / Browse Acts", state)
    print(f"  {st.accent('[1]')} Search / resolve Act by name, acronym, or ID")
    print(f"  {st.accent('[2]')} Browse Acts by status")
    print(f"  {st.accent('[3]')} Browse Acts by year range")
    print(st.dim("  [0] back"))
    choice = _prompt_choice("Choose", ["1", "2", "3", "0"])
    if choice is _BACK or choice is _MENU or choice == "0":
        return choice

    if choice == "1":
        act = _pick_act("Act name, acronym, or ID", state)
        if act is _BACK or act is _MENU:
            return act
        assert isinstance(act, dict)
        return _act_action_menu(act, state)

    status_filter: str | None = None
    year_from: int | None = None
    year_to: int | None = None

    if choice == "2":
        print()
        for i, s in enumerate(_ACT_STATUSES, 1):
            print(f"  {st.accent(f'[{i}]')} {s}")
        print(f"  {st.accent('[a]')} All statuses")
        print(st.dim("  [0] back"))
        sc = _prompt_choice("Status", [str(i) for i in range(1, len(_ACT_STATUSES) + 1)] + ["a", "0"])
        if sc is _BACK or sc is _MENU or sc == "0":
            return _BACK if sc == "0" else sc
        if sc != "a":
            status_filter = _ACT_STATUSES[int(sc) - 1]
    elif choice == "3":
        yf = _prompt_optional_int("Year from (e.g. 2020)")
        if yf is _BACK or yf is _MENU:
            return yf
        yt = _prompt_optional_int("Year to (e.g. 2026)")
        if yt is _BACK or yt is _MENU:
            return yt
        if isinstance(yf, int) and isinstance(yt, int) and yf > yt:
            print(st.accent(f"Invalid year range: year_from ({yf}) is greater than year_to ({yt})."))
            return _pause()
        year_from = yf if isinstance(yf, int) else None
        year_to = yt if isinstance(yt, int) else None

    rows = list_acts(status=status_filter, year_from=year_from, year_to=year_to)
    cmd = ["acts"]
    if status_filter:
        cmd += ["--status", status_filter]
    if year_from is not None:
        cmd += ["--year-from", str(year_from)]
    if year_to is not None:
        cmd += ["--year-to", str(year_to)]
    _show_shortcut(" ".join(cmd), st)

    while True:
        picked = _paginate(
            rows,
            lambda i, a: f"  {st.accent(f'[{i}]')} {a['act_id']:18s} | {_format_status(a['status'], st, 15)} | {a['total_sections']:4d} secs | {a['act_name']}",
            title="Central Acts",
            state=state,
            page_size=12,
            export_data=rows,
            default_ext=".csv",
            export_name="acts",
            allow_select=True,
            item_label="Acts",
        )
        if picked is _BACK or picked is _MENU:
            return picked
        if isinstance(picked, dict):
            res = _act_action_menu(picked, state)
            if res is _MENU:
                return _MENU


def _flow_lineage(state: dict[str, Any], preselected_act: dict[str, Any] | None = None) -> object | None:
    if not _ensure_corpus(state):
        return _BACK
    st: _Style = state["style"]
    g: _Glyphs = state["glyphs"]
    current_act = preselected_act if preselected_act is not None else _pick_act("Act ID, acronym, or name (e.g. IPC, BNS)", state)
    if current_act is _BACK or current_act is _MENU:
        return current_act
    assert isinstance(current_act, dict)

    while True:
        try:
            data = get_act_lineage(current_act["act_id"])
        except IndianLegalError as exc:
            print(st.red(f"Error: {exc}"))
            return _pause()

        _print_heading(f"Lineage: {data['act_name']} ({data['act_id']})", state)
        print(f"Status: {_format_status(data['status'], st)}")
        if data.get("replaced_by"):
            print(f"Replaced by : {data['replaced_by']}")
        if data.get("repealed_by"):
            print(f"Repealed by : {data['repealed_by']}")

        links: list[tuple[str, dict[str, Any]]] = []
        for label, key in (
            ("Replaced by", "replaced_by_acts"),
            ("Repealed by", "repealed_by_acts"),
            ("Replaces", "replaces"),
            ("Repeals", "repeals"),
        ):
            for a in data.get(key) or []:
                links.append((label, a))

        print()
        if links:
            print(st.bold("Linked Acts (pick a number to inspect its lineage):"))
            for i, (label, a) in enumerate(links, 1):
                print(f"  {st.accent(f'[{i}]')} {label:12s} {g.arrow} {a['act_id']:18s} | {a['act_name']} [{a['status']}]")
        else:
            print("No resolved repeal or replacement links recorded in this corpus.")

        if data.get("unresolved_replaced_by_ids"):
            print(st.dim(f"Outside 917-Act corpus (replaced_by): {', '.join(data['unresolved_replaced_by_ids'])}"))
        if data.get("unresolved_repealed_by_ids"):
            print(st.dim(f"Outside 917-Act corpus (repealed_by): {', '.join(data['unresolved_repealed_by_ids'])}"))
        print()
        _show_shortcut(f"lineage {_quote_arg(data['act_id'])}", st)
        print(st.dim("  [e] export   [0] back"))

        valid = [str(i) for i in range(1, len(links) + 1)] + ["e", "0"]
        ch = _prompt_choice("Choose", valid)
        if ch is _BACK or ch is _MENU or ch == "0":
            return ch
        if ch == "e":
            res = _export_prompt(data, state, default_ext=".json", example_name=f"lineage_{data['act_id']}")
            if res is _MENU:
                return _MENU
            continue
        current_act = links[int(ch) - 1][1]


def _preview_supplementary(title: str, payload: dict[str, Any] | list[Any], state: dict[str, Any]) -> None:
    st: _Style = state["style"]
    g: _Glyphs = state["glyphs"]
    _print_heading(f"{title} ({len(payload)} item(s))", state)
    if not payload:
        print("No entries present for this category.")
        return
    if isinstance(payload, dict):
        keys = list(payload.keys())
        for k in keys[:10]:
            preview = json.dumps(payload[k], ensure_ascii=False)
            print(f"  {st.bold(str(k))}: {_truncate_plain(preview, 100)}")
        if len(keys) > 10:
            print(st.dim(f"  ... ({len(keys) - 10} more {g.dash} export as .json to view all)"))
    elif isinstance(payload, list):
        for item in payload[:10]:
            print(f"  - {_truncate_plain(str(item), 100)}")
        if len(payload) > 10:
            print(st.dim(f"  ... ({len(payload) - 10} more {g.dash} export as .json to view all)"))


def _flow_supplementary(state: dict[str, Any], preselected_act: dict[str, Any] | None = None) -> object | None:
    if not _ensure_corpus(state):
        return _BACK
    st: _Style = state["style"]
    _print_heading("Footnotes / Schedules / Forms", state)
    act = preselected_act if preselected_act is not None else _pick_act("Act ID, acronym, or name (e.g. IPC, COI, CPC)", state)
    if act is _BACK or act is _MENU:
        return act
    assert isinstance(act, dict)

    print()
    print(f"  {st.accent('[1]')} Summary counts (all kinds)")
    print(f"  {st.accent('[2]')} Footnotes")
    print(f"  {st.accent('[3]')} Schedules")
    print(f"  {st.accent('[4]')} Annexures")
    print(f"  {st.accent('[5]')} Appendices")
    print(f"  {st.accent('[6]')} Forms")
    print(st.dim("  [0] back"))
    choice = _prompt_choice("Choose", ["1", "2", "3", "4", "5", "6", "0"])
    if choice is _BACK or choice is _MENU or choice == "0":
        return choice

    kind_map = {
        "1": None,
        "2": "footnotes",
        "3": "schedules",
        "4": "annexures",
        "5": "appendices",
        "6": "forms",
    }
    kind = kind_map[str(choice)]
    try:
        if kind is None:
            data = get_supplementary(act["act_id"], auto_download=True, progress=True)
        elif kind == "footnotes":
            data = get_footnotes(act["act_id"], auto_download=True, progress=True)
        elif kind == "schedules":
            data = get_schedules(act["act_id"], auto_download=True, progress=True)
        else:
            data = get_supplementary(act["act_id"], kind=kind, auto_download=True, progress=True)
    except KeyboardInterrupt:
        print(st.accent("\nOperation cancelled."))
        return _BACK
    except (IndianLegalError, OSError) as exc:
        print(st.red(f"Error: {exc}"))
        return _pause()

    if kind is None:
        _print_heading(f"{data['act_name']} ({data['act_id']}) - Supplementary ({data['source']})", state)
        for k, cnt in (data.get("counts") or {}).items():
            print(f"  {k:12s}: {cnt}")
        _show_shortcut(f"supplementary {_quote_arg(data['act_id'])}", st)
    elif kind == "footnotes":
        _preview_supplementary(f"{data['act_name']} ({data['act_id']}) - Footnotes", data["footnotes"], state)
        print(st.dim("Note: 720 of 726 Acts with footnotes are page-keyed (not section-keyed)."))
        _show_shortcut(f"footnotes {_quote_arg(data['act_id'])}", st)
    elif kind == "schedules":
        _preview_supplementary(f"{data['act_name']} ({data['act_id']}) - Schedules", data["schedules"], state)
        _show_shortcut(f"schedules {_quote_arg(data['act_id'])}", st)
    else:
        _preview_supplementary(f"{data['act_name']} ({data['act_id']}) - {kind.title()}", data["data"], state)
        _show_shortcut(f"supplementary {_quote_arg(data['act_id'])} --kind {kind}", st)

    print(st.dim("  [e] export (.json recommended)   [0] back"))
    while True:
        ch = _prompt_choice("Choose", ["e", "0"], allow_blank_back=True)
        if ch is _BACK or ch is _MENU or ch == "0":
            return ch
        if ch == "e":
            res = _export_prompt(
                data,
                state,
                default_ext=".json",
                example_name=f"{data['act_id']}_{kind or 'supplementary'}",
            )
            if res is _MENU:
                return _MENU


def _flow_download(state: dict[str, Any]) -> object | None:
    st: _Style = state["style"]
    _print_heading("Download / Update Corpus", state)
    print(f"  {st.accent('[1]')} Download full corpus (123.54 MB + search index)")
    print(f"  {st.accent('[2]')} Download core only, skip chunks (57.14 MB + search index)")
    print(f"  {st.accent('[3]')} Download specific Act JSON(s) (e.g. BNS BNSS BSA)")
    print(f"  {st.accent('[4]')} Force re-download corpus (+ rebuild search index)")
    print(f"  {st.accent('[5]')} Use existing local / Kaggle folder")
    print(st.dim("  [0] back"))
    choice = _prompt_choice("Choose", ["1", "2", "3", "4", "5", "0"])
    if choice is _BACK or choice is _MENU or choice == "0":
        return choice

    try:
        if choice in ("1", "2"):
            include_chunks = choice == "1"
            p = download(include_chunks=include_chunks, progress=True)
            build_index(force=False, progress=True)
            print(st.green(f"Ready: {p}"))
            _show_shortcut("download" if include_chunks else "download --no-chunks", st)
        elif choice == "3":
            raw = _prompt_required("Act IDs or acronyms separated by spaces/commas (e.g. BNS BNSS BSA)")
            if raw is _BACK or raw is _MENU:
                return raw
            assert isinstance(raw, str)
            acts = [t for t in re.split(r"[\s,]+", raw.strip()) if t]
            if not acts:
                print(st.accent("No Act names or IDs entered."))
                return _pause()
            paths = download_acts(acts, progress=True)
            for p in paths:
                print(st.green(f"Saved: {p}"))
            _show_shortcut("download-acts " + " ".join(_quote_arg(a) for a in acts), st)
        elif choice == "4":
            p = download(force=True, progress=True)
            build_index(force=True, progress=True)
            print(st.green(f"Re-downloaded and rebuilt index: {p}"))
            _show_shortcut("download --force", st)
        elif choice == "5":
            folder = _prompt_required("Path to data folder containing acts.jsonl")
            if folder is _BACK or folder is _MENU:
                return folder
            assert isinstance(folder, str)
            set_data_dir(folder)
            print(st.green(f"Configured data folder: {folder}"))
    except KeyboardInterrupt:
        print(st.accent("\nDownload cancelled. Re-run anytime (a temporary .part file may remain)."))
        _refresh_info(state)
        return _pause()
    except (IndianLegalError, ValueError, OSError) as exc:
        print(st.red(f"Error: {exc}"))
        _refresh_info(state)
        return _pause()

    _refresh_info(state)
    return _pause()


def _flow_status(state: dict[str, Any]) -> object | None:
    st: _Style = state["style"]
    while True:
        inf = state.get("info") or _refresh_info(state)
        _print_heading("Status / Verify / Index / Clear Cache", state)
        print(f"Corpus version : {inf.get('corpus_version') or CORPUS_VERSION}")
        print(f"Downloaded     : {inf.get('downloaded', False)}")
        print(f"Source         : {_source_label(inf)}")
        print(f"Data dir       : {inf.get('data_dir') or '(not set)'}")
        print(f"Cache root     : {inf.get('cache_root') or '(unknown)'}")
        print(f"Index path     : {inf.get('index_path') or '(none)'}")
        print(f"Index ready    : {inf.get('index_ready', False)}")
        has_chunks = inf.get("has_chunks")
        chunks_txt = "unknown" if has_chunks is None else str(has_chunks)
        print(f"Has chunks     : {chunks_txt}")
        print(f"Size (MB)      : {inf.get('total_size_mb', 0.0)}")
        counts = inf.get("counts") or {}
        if counts:
            print("Counts         : " + ", ".join(f"{k}={v:,}" for k, v in counts.items()))
        print()
        print(f"  {st.accent('[1]')} Verify local files & SHA-256 checksums")
        print(f"  {st.accent('[2]')} Build / rebuild SQLite search index")
        print(f"  {st.accent('[3]')} Preview cache size (dry run)")
        print(f"  {st.accent('[4]')} Clear cache (requires typing exact 'yes')")
        print(st.dim("  [0] back"))

        choice = _prompt_choice("Choose", ["1", "2", "3", "4", "0"])
        if choice is _BACK or choice is _MENU or choice == "0":
            return choice
        try:
            if choice == "1":
                rep = verify(progress=True)
                status = st.green("PASSED") if rep.get("ok") else st.red("FAILED")
                print(f"Verify {status}: {rep.get('data_dir')}")
                for err in rep.get("errors") or []:
                    print(st.red(f"  - {err}"))
                _show_shortcut("verify", st)
                _refresh_info(state)
            elif choice == "2":
                idx_path = build_index(force=True, progress=True)
                print(st.green(f"Search index ready: {idx_path}"))
                _show_shortcut("build-index --force", st)
                _refresh_info(state)
            elif choice == "3":
                res = clear_cache(confirm=False)
                print(f"Dry run: would remove {res.get('freed_mb', 0.0)} MB at {res.get('path')}")
                _show_shortcut("clear-cache --dry-run", st)
            elif choice == "4":
                try:
                    confirm_raw = input("Type exact 'yes' to permanently delete cached files: ")
                except KeyboardInterrupt:
                    print("\nCancelled.")
                    continue
                if confirm_raw.strip() != "yes":
                    print("Cache NOT deleted (confirmation must be exact 'yes').")
                else:
                    res = clear_cache(confirm=True)
                    print(st.green(f"Removed cache ({res.get('freed_mb', 0.0)} MB freed): {res.get('path')}"))
                    _show_shortcut("clear-cache --yes", st)
                    _refresh_info(state)
        except KeyboardInterrupt:
            print(st.accent("\nOperation cancelled."))
            _refresh_info(state)
        except PermissionError as exc:
            print(st.red(f"File in use or permission denied: {exc}"))
            print(st.dim("Tip: close any other Python/SQLite window using the cache and try again."))
        except (IndianLegalError, OSError) as exc:
            print(st.red(f"Error: {exc}"))

        paused = _pause()
        if paused is _MENU:
            return _MENU


def run_menu() -> int:
    """Launch the interactive terminal menu. Returns process exit code ``0``."""
    state: dict[str, Any] = {
        "style": _Style(_supports_color()),
        "glyphs": _select_glyphs(),
        "info": None,
    }
    _refresh_info(state)

    handlers: dict[str, Callable[[dict[str, Any]], object | None]] = {
        "1": _flow_search,
        "2": _flow_read_sections,
        "3": _flow_chapters,
        "4": _flow_compare,
        "5": _flow_acts,
        "6": _flow_lineage,
        "7": _flow_supplementary,
        "8": _flow_download,
        "9": _flow_status,
    }

    while True:
        try:
            print()
            print(render_main_screen(state["info"], style=state["style"], glyphs=state["glyphs"]))
            print()
            raw = input("Choose an option [0-9]: ")
        except (KeyboardInterrupt, EOFError):
            print("\nGoodbye.")
            return 0

        choice = raw.strip().lower()
        if choice in ("0", "q", "quit", "exit"):
            print("Goodbye.")
            return 0
        handler = handlers.get(choice)
        if handler is None:
            print(state["style"].accent(f"Invalid option {raw.strip()!r}. Enter a number from 0 to 9."))
            continue
        try:
            handler(state)
        except EOFError:
            print("\nGoodbye.")
            return 0
        except KeyboardInterrupt:
            print("\nReturning to main menu.")
