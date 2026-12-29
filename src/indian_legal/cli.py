"""UTF-8 safe command-line interface for ``indian-legal``."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Sequence

from . import __version__
from .api import (
    compare_sections,
    get_chapter,
    get_section,
    list_acts,
    map_section,
    search,
)
from .cache import download, info
from .exceptions import IndianLegalError


def _ensure_utf8_stdout() -> None:
    """Prevent UnicodeEncodeError on Windows PowerShell cp1252 consoles."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _print_json(data) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="indian-legal",
        description="Offline CLI for 917 Indian Central Acts (1838-2026) and criminal law mappings.",
    )
    parser.add_argument("--version", action="version", version=f"indian-legal {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    # 1. download
    p_dl = sub.add_parser("download", help="Download the corpus once for offline use.")
    p_dl.add_argument("--no-chunks", action="store_true", help="Skip sections_chunked.jsonl.")
    p_dl.add_argument("--force", action="store_true", help="Re-download existing files.")
    p_dl.add_argument("--source", choices=["auto", "huggingface", "github"], default="auto")

    # 2. info
    p_info = sub.add_parser("info", help="Show corpus status, counts, and cache path.")
    p_info.add_argument("--json", action="store_true", help="Print JSON output.")

    # 3. acts
    p_acts = sub.add_parser("acts", help="List Central Acts with optional filters.")
    p_acts.add_argument("--status", default=None, help="Filter by status (e.g. in_force, spent, replaced).")
    p_acts.add_argument("--year-from", type=int, default=None)
    p_acts.add_argument("--year-to", type=int, default=None)
    p_acts.add_argument("--limit", type=int, default=50)
    p_acts.add_argument("--json", action="store_true")

    # 4. get
    p_get = sub.add_parser("get", help="Fetch a single section (e.g. indian-legal get BNS 103).")
    p_get.add_argument("act", help="Act ID, acronym (BNS, IPC, DPDP), or name.")
    p_get.add_argument("section", help="Section or Article number.")
    p_get.add_argument("--json", action="store_true")

    # 5. chapter
    p_ch = sub.add_parser("chapter", help="Fetch all sections in a chapter.")
    p_ch.add_argument("act", help="Act ID, acronym, or name.")
    p_ch.add_argument("chapter_number", help="Chapter number (e.g. V, VI, 2, PART III).")
    p_ch.add_argument("--json", action="store_true")

    # 6. search
    p_sr = sub.add_parser("search", help="Search all 40,679 sections offline (BM25).")
    p_sr.add_argument("query", help="Search keywords.")
    p_sr.add_argument("--act", default=None, help="Restrict search to one Act.")
    p_sr.add_argument("--active-only", action="store_true", help="Search only active laws.")
    p_sr.add_argument("--top", type=int, default=10, help="Number of results.")
    p_sr.add_argument("--json", action="store_true")

    # 7. map
    p_map = sub.add_parser("map", help="Map old/new criminal code sections (e.g. map ipc_to_bns 302).")
    p_map.add_argument("direction", help="bns_to_ipc | ipc_to_bns | bnss_to_crpc | crpc_to_bnss | bsa_to_iea | iea_to_bsa")
    p_map.add_argument("section", help="Section number.")
    p_map.add_argument("--json", action="store_true")

    # 8. compare
    p_cmp = sub.add_parser("compare", help="Compare old and new criminal code sections side by side.")
    p_cmp.add_argument("direction", help="bns_to_ipc | ipc_to_bns | bnss_to_crpc | crpc_to_bnss | bsa_to_iea | iea_to_bsa")
    p_cmp.add_argument("section", help="Section number.")
    p_cmp.add_argument("--json", action="store_true")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    _ensure_utf8_stdout()
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "download":
            path = download(
                include_chunks=not args.no_chunks,
                force=args.force,
                source=args.source,
            )
            print(f"Downloaded corpus to: {path}")
            return 0

        if args.command == "info":
            data = info()
            if args.json:
                _print_json(data)
            else:
                print(f"Corpus version : {data['corpus_version']}")
                print(f"Downloaded     : {data['downloaded']}")
                print(f"Data dir       : {data['data_dir']}")
                print(f"Index ready    : {data['index_ready']}")
                print(f"Size (MB)      : {data['total_size_mb']}")
                if data["counts"]:
                    print("Counts         :", ", ".join(f"{k}={v:,}" for k, v in data["counts"].items()))
            return 0

        if args.command == "acts":
            rows = list_acts(
                status=args.status,
                year_from=args.year_from,
                year_to=args.year_to,
            )
            shown = rows[: max(args.limit, 0)] if args.limit is not None else rows
            if args.json:
                _print_json(shown)
            else:
                print(f"Matched {len(rows)} Act(s) (showing {len(shown)}):")
                for a in shown:
                    print(f"  {a['act_id']:18s} | {a['status']:15s} | {a['total_sections']:4d} secs | {a['act_name']}")
            return 0

        if args.command == "get":
            sec = get_section(args.act, args.section, strict=True)
            if args.json:
                _print_json(sec)
            else:
                print(f"{sec['citation']} — {sec['section_title']}")
                print(f"Status: {sec['status']} | Chapter: {sec['chapter_number']} {sec['chapter_title']}".strip())
                print("-" * 72)
                print(sec["text"])
            return 0

        if args.command == "chapter":
            secs = get_chapter(args.act, args.chapter_number, strict=True)
            if args.json:
                _print_json(secs)
            else:
                first = secs[0]
                print(f"{first['act_name']} ({first['act_id']}) — Chapter {first['chapter_number']} {first['chapter_title']}")
                print(f"Sections: {len(secs)}")
                print("-" * 72)
                for s in secs:
                    print(f"  s. {s['section_number']}: {s['section_title']}")
            return 0

        if args.command == "search":
            hits = search(
                args.query,
                act=args.act,
                active_only=args.active_only,
                top_k=args.top,
            )
            if args.json:
                _print_json(hits)
            else:
                if not hits:
                    print(f"No matches found for {args.query!r}.")
                    return 0
                for i, h in enumerate(hits, 1):
                    print(f"{i}. {h['citation']} — {h['section_title']} [{h['status']}] (score={h['score']})")
                    if h.get("snippet"):
                        print(f"   {h['snippet'].replace(chr(10), ' ')}")
            return 0

        if args.command == "map":
            rows = map_section(args.direction, args.section, strict=False)
            if args.json:
                _print_json(rows)
            else:
                if not rows:
                    print(f"No mapping found for {args.direction} section {args.section!r}.")
                    return 0
                for r in rows:
                    print(f"[{r['status']}] {r['mapping_statement']}")
            return 0

        if args.command == "compare":
            rows = compare_sections(args.direction, args.section, strict=False)
            if args.json:
                _print_json(rows)
            else:
                if not rows:
                    print(f"No mapping found for {args.direction} section {args.section!r}.")
                    return 0
                for r in rows:
                    print(f"[{r['status']}] {r['mapping_statement']}")
                    print("-" * 72)
                    src = r.get("source_section")
                    tgt = r.get("target_section")
                    if src:
                        print(f"SOURCE ({src['citation']}):\n{src['text']}\n")
                    if tgt:
                        print(f"TARGET ({tgt['citation']}):\n{tgt['text']}\n")
            return 0

    except IndianLegalError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
