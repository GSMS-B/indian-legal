"""UTF-8 safe command-line interface for ``indian-legal``."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Sequence

from . import __version__
from .api import (
    VALID_SUPPLEMENTARY_KINDS,
    compare_sections,
    export,
    get_act_lineage,
    get_chapter,
    get_footnotes,
    get_schedules,
    get_section,
    get_sections,
    get_supplementary,
    list_acts,
    list_chapters,
    map_section,
    resolve_act,
    search,
)
from .cache import clear_cache, download, download_acts, info, verify
from .db import build_index
from .exceptions import IndianLegalError
from .progress import emit_status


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


def _print_section(sec: dict) -> None:
    print(f"{sec['citation']} — {sec['section_title']}")
    ch_txt = f"{sec['chapter_number']} {sec['chapter_title']}".strip()
    meta_line = f"Status: {sec['status']} | Chapter: {ch_txt}" if ch_txt else f"Status: {sec['status']}"
    print(meta_line)
    print("-" * 72)
    print(sec["text"])


def _print_supp_preview(title: str, mapping: dict | list) -> None:
    print(f"{title} ({len(mapping)} item(s))")
    print("-" * 72)
    if isinstance(mapping, dict):
        keys = list(mapping.keys())
        for k in keys[:10]:
            preview = json.dumps(mapping[k], ensure_ascii=False)
            if len(preview) > 120:
                preview = preview[:117] + "..."
            print(f"  {k}: {preview}")
        if len(keys) > 10:
            print(f"  ... ({len(keys) - 10} more; pass --json or --out to view all)")
    elif isinstance(mapping, list):
        for item in mapping[:10]:
            print(f"  - {str(item)[:120]}")
        if len(mapping) > 10:
            print(f"  ... ({len(mapping) - 10} more; pass --json or --out to view all)")


def _build_parser() -> argparse.ArgumentParser:
    epilog = (
        "Examples:\n"
        "  indian-legal download\n"
        "  indian-legal get BNS 103\n"
        "  indian-legal search \"apprehending arrest\" --act BNSS --top 5\n"
        "  indian-legal compare ipc_to_bns 302 --out compare_302.csv"
    )
    parser = argparse.ArgumentParser(
        prog="indian-legal",
        description="Offline CLI for 917 Indian Central Acts (1838-2026) and criminal law mappings.",
        epilog=epilog,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"indian-legal {__version__}")
    sub = parser.add_subparsers(dest="command", required=False)

    # 1. download
    p_dl = sub.add_parser("download", help="Download the corpus once and build the search index.")
    p_dl.add_argument("--no-chunks", action="store_true", help="Skip sections_chunked.jsonl.")
    p_dl.add_argument("--force", action="store_true", help="Re-download existing files.")
    p_dl.add_argument("--source", choices=["auto", "huggingface", "github"], default="auto")
    p_dl.add_argument("--no-progress", action="store_true", help="Disable progress bar output on stderr.")
    p_dl.add_argument("--no-index", action="store_true", help="Skip building the SQLite search index after download.")

    # 2. download-acts
    p_dla = sub.add_parser("download-acts", help="Download one or more full per-Act JSON files.")
    p_dla.add_argument("acts", nargs="+", help="Act IDs, acronyms, or names (e.g. BNS BNSS BSA).")
    p_dla.add_argument("--dest", default=None, help="Optional destination directory.")
    p_dla.add_argument("--force", action="store_true", help="Re-download even if cached.")
    p_dla.add_argument("--no-progress", action="store_true", help="Disable progress output on stderr.")
    p_dla.add_argument("--json", action="store_true", help="Print downloaded file paths as JSON.")

    # 3. info
    p_info = sub.add_parser("info", help="Show corpus status, counts, and cache path.")
    p_info.add_argument("--json", action="store_true", help="Print JSON output.")

    # 4. verify
    p_ver = sub.add_parser("verify", help="Validate local JSONL files and SHA-256 checksums.")
    p_ver.add_argument("--no-progress", action="store_true", help="Disable progress output on stderr.")
    p_ver.add_argument("--json", action="store_true", help="Print verification report as JSON.")

    # 5. build-index
    p_idx = sub.add_parser("build-index", help="Build or rebuild the local SQLite FTS5 search index.")
    p_idx.add_argument("--force", action="store_true", help="Rebuild from scratch even if it exists.")
    p_idx.add_argument("--no-progress", action="store_true", help="Disable progress output on stderr.")

    # 6. clear-cache
    p_clr = sub.add_parser("clear-cache", help="Preview or delete cached downloads and SQLite indexes.")
    p_clr.add_argument("--dry-run", action="store_true", help="Preview what would be removed without deleting.")
    p_clr.add_argument("--yes", action="store_true", help="Confirm deletion of cached files.")
    p_clr.add_argument("--json", action="store_true", help="Print JSON output.")

    # 7. acts
    p_acts = sub.add_parser("acts", help="List Central Acts with optional filters.")
    p_acts.add_argument("--status", default=None, help="Filter by status (e.g. in_force, spent, replaced).")
    p_acts.add_argument("--year-from", type=int, default=None)
    p_acts.add_argument("--year-to", type=int, default=None)
    p_acts.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum rows to show (0 = all; defaults to 50, or all when --out is used).",
    )
    p_acts.add_argument("--out", default=None, help="Export matching rows to .json, .jsonl, or .csv.")
    p_acts.add_argument("--json", action="store_true")

    # 8. resolve
    p_res = sub.add_parser("resolve", help="Fuzzy search for Acts by name, acronym, alias, or Act ID.")
    p_res.add_argument("query", help="Act name, acronym, alias, or approximate query.")
    p_res.add_argument("--top", type=int, default=5, help="Maximum candidates to return.")
    p_res.add_argument("--out", default=None, help="Export matches to .json, .jsonl, or .csv.")
    p_res.add_argument("--json", action="store_true")

    # 9. chapters
    p_chs = sub.add_parser("chapters", help="List ordered chapters and section counts for an Act.")
    p_chs.add_argument("act", help="Act ID, acronym, or name.")
    p_chs.add_argument("--out", default=None, help="Export chapters to .json, .jsonl, or .csv.")
    p_chs.add_argument("--json", action="store_true")

    # 10. lineage
    p_lin = sub.add_parser("lineage", help="Show forward and reverse repeal/replacement links for an Act.")
    p_lin.add_argument("act", help="Act ID, acronym, or name.")
    p_lin.add_argument("--out", default=None, help="Export lineage to .json, .jsonl, or .csv.")
    p_lin.add_argument("--json", action="store_true")

    # 11. get
    p_get = sub.add_parser("get", help="Fetch one or more sections (e.g. indian-legal get BNS 103).")
    p_get.add_argument("act", help="Act ID, acronym (BNS, IPC, DPDP), or name.")
    p_get.add_argument("sections", nargs="+", help="One or more section or Article numbers.")
    p_get.add_argument("--out", default=None, help="Export section(s) to .json, .jsonl, or .csv.")
    p_get.add_argument("--json", action="store_true")

    # 12. chapter
    p_ch = sub.add_parser("chapter", help="Fetch all sections in a chapter.")
    p_ch.add_argument("act", help="Act ID, acronym, or name.")
    p_ch.add_argument("chapter_number", help="Chapter number (e.g. V, VI, 2, PART III).")
    p_ch.add_argument("--out", default=None, help="Export chapter sections to .json, .jsonl, or .csv.")
    p_ch.add_argument("--json", action="store_true")

    # 13. footnotes
    p_fn = sub.add_parser("footnotes", help="Fetch footnotes for an Act (uses local JSON or downloads on demand).")
    p_fn.add_argument("act", help="Act ID, acronym, or name.")
    p_fn.add_argument("--no-download", action="store_true", help="Fail instead of downloading the Act JSON.")
    p_fn.add_argument("--out", default=None, help="Export footnotes to .json, .jsonl, or .csv.")
    p_fn.add_argument("--json", action="store_true")

    # 14. schedules
    p_sc = sub.add_parser("schedules", help="Fetch schedules for an Act (uses local JSON or downloads on demand).")
    p_sc.add_argument("act", help="Act ID, acronym, or name.")
    p_sc.add_argument("--no-download", action="store_true", help="Fail instead of downloading the Act JSON.")
    p_sc.add_argument("--out", default=None, help="Export schedules to .json, .jsonl, or .csv.")
    p_sc.add_argument("--json", action="store_true")

    # 15. supplementary
    p_sup = sub.add_parser("supplementary", help="Fetch supplementary material (footnotes, schedules, annexures, etc.).")
    p_sup.add_argument("act", help="Act ID, acronym, or name.")
    p_sup.add_argument(
        "--kind",
        choices=sorted(VALID_SUPPLEMENTARY_KINDS),
        default=None,
        help="Optional supplementary material category.",
    )
    p_sup.add_argument("--no-download", action="store_true", help="Fail instead of downloading the Act JSON.")
    p_sup.add_argument("--out", default=None, help="Export result to .json, .jsonl, or .csv.")
    p_sup.add_argument("--json", action="store_true")

    # 16. search
    p_sr = sub.add_parser("search", help="Search all 40,679 sections offline (BM25).")
    p_sr.add_argument("query", help="Search keywords.")
    p_sr.add_argument("--act", default=None, help="Restrict search to one Act.")
    p_sr.add_argument("--status", default=None, help="Filter by Act status (e.g. in_force, replaced).")
    p_sr.add_argument("--year-from", type=int, default=None, help="Inclusive start year filter.")
    p_sr.add_argument("--year-to", type=int, default=None, help="Inclusive end year filter.")
    p_sr.add_argument("--active-only", action="store_true", help="Search only active laws.")
    p_sr.add_argument("--top", type=int, default=10, help="Number of results (0 = all matches).")
    p_sr.add_argument("--out", default=None, help="Export results to .json, .jsonl, or .csv.")
    p_sr.add_argument("--json", action="store_true")

    # 17. map
    p_map = sub.add_parser("map", help="Map old/new criminal code sections (e.g. map ipc_to_bns 302).")
    p_map.add_argument("direction", help="bns_to_ipc | ipc_to_bns | bnss_to_crpc | crpc_to_bnss | bsa_to_iea | iea_to_bsa")
    p_map.add_argument("section", help="Section number.")
    p_map.add_argument("--out", default=None, help="Export mappings to .json, .jsonl, or .csv.")
    p_map.add_argument("--json", action="store_true")

    # 18. compare
    p_cmp = sub.add_parser("compare", help="Compare old and new criminal code sections side by side.")
    p_cmp.add_argument("direction", help="bns_to_ipc | ipc_to_bns | bnss_to_crpc | crpc_to_bnss | bsa_to_iea | iea_to_bsa")
    p_cmp.add_argument("section", help="Section number.")
    p_cmp.add_argument("--out", default=None, help="Export comparison to .json, .jsonl, or .csv.")
    p_cmp.add_argument("--json", action="store_true")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    _ensure_utf8_stdout()
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        if sys.stdin.isatty() and sys.stdout.isatty():
            from .menu import run_menu

            return run_menu()
        parser.print_help()
        return 2

    try:
        if args.command == "download":
            show_progress = not args.no_progress
            path = download(
                include_chunks=not args.no_chunks,
                force=args.force,
                source=args.source,
                progress=show_progress,
            )
            if not args.no_index:
                build_index(force=False, progress=show_progress)
            print(f"Downloaded corpus to: {path}")
            return 0

        if args.command == "download-acts":
            paths = download_acts(
                args.acts,
                dest_dir=args.dest,
                force=args.force,
                progress=not args.no_progress,
            )
            str_paths = [str(p) for p in paths]
            if args.json:
                _print_json(str_paths)
            else:
                for p in str_paths:
                    print(p)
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

        if args.command == "verify":
            rep = verify(progress=not args.no_progress)
            if args.json:
                _print_json(rep)
            else:
                status = "PASSED" if rep["ok"] else "FAILED"
                print(f"Verify {status}: {rep['data_dir']}")
                if rep["counts"]:
                    print("Counts:", ", ".join(f"{k}={v:,}" for k, v in rep["counts"].items()))
                for err in rep["errors"]:
                    print(f"  - {err}")
            return 0 if rep["ok"] else 1

        if args.command == "build-index":
            idx_path = build_index(force=args.force, progress=not args.no_progress)
            print(f"Search index ready: {idx_path}")
            return 0

        if args.command == "clear-cache":
            confirm = bool(args.yes) and not bool(args.dry_run)
            res = clear_cache(confirm=confirm)
            if args.json:
                _print_json(res)
            elif res["removed"]:
                print(f"Removed cache ({res['freed_mb']} MB freed): {res['path']}")
            else:
                print(f"Dry run: would remove {res['freed_mb']} MB at {res['path']}. Pass --yes to delete.")
            return 0

        if args.command == "acts":
            rows = list_acts(
                status=args.status,
                year_from=args.year_from,
                year_to=args.year_to,
            )
            if args.limit is None:
                shown = rows if args.out else rows[:50]
            elif args.limit <= 0:
                shown = rows
            else:
                shown = rows[: args.limit]
            if args.out:
                export(shown, args.out)
                if not args.json:
                    return 0
            if args.json:
                _print_json(shown)
            else:
                print(f"Matched {len(rows)} Act(s) (showing {len(shown)}):")
                for a in shown:
                    print(f"  {a['act_id']:18s} | {a['status']:15s} | {a['total_sections']:4d} secs | {a['act_name']}")
            return 0

        if args.command == "resolve":
            rows = resolve_act(args.query, top_k=args.top)
            if args.out:
                export(rows, args.out)
                if not args.json:
                    return 0
            if args.json:
                _print_json(rows)
            else:
                if not rows:
                    print(f"No matching Acts found for {args.query!r}.")
                    return 0
                for i, a in enumerate(rows, 1):
                    print(
                        f"{i}. {a['act_id']:18s} | {a['score']:.3f} ({a['match_type']}) | "
                        f"{a['status']:15s} | {a['act_name']}"
                    )
            return 0

        if args.command == "chapters":
            rows = list_chapters(args.act)
            if args.out:
                export(rows, args.out)
                if not args.json:
                    return 0
            if args.json:
                _print_json(rows)
            else:
                if not rows:
                    print(f"No chapter divisions found for {args.act!r}.")
                    return 0
                print(f"Chapters for {rows[0]['act_id']} ({len(rows)} total):")
                for c in rows:
                    label = f"{c['chapter_number']} {c['chapter_title']}".strip()
                    print(f"  {label} ({c['section_count']} sec(s))")
            return 0

        if args.command == "lineage":
            data = get_act_lineage(args.act)
            if args.out:
                export(data, args.out)
                if not args.json:
                    return 0
            if args.json:
                _print_json(data)
            else:
                print(f"{data['act_name']} ({data['act_id']}) [{data['status']}]")
                print("-" * 72)
                if data["replaced_by"]:
                    print(f"Replaced by : {data['replaced_by']}")
                if data["repealed_by"]:
                    print(f"Repealed by : {data['repealed_by']}")
                if data["replaces"]:
                    print("Replaces    :", ", ".join(f"{a['act_id']} ({a['act_name']})" for a in data["replaces"]))
                if data["repeals"]:
                    print("Repeals     :", ", ".join(f"{a['act_id']} ({a['act_name']})" for a in data["repeals"]))
                if data["unresolved_repealed_by_ids"]:
                    print("Unresolved repealed_by IDs:", ", ".join(data["unresolved_repealed_by_ids"]))
                if data["unresolved_replaced_by_ids"]:
                    print("Unresolved replaced_by IDs:", ", ".join(data["unresolved_replaced_by_ids"]))
                if not any((
                    data["replaced_by"],
                    data["repealed_by"],
                    data["replaces"],
                    data["repeals"],
                )):
                    print("No repeal or replacement links recorded in this corpus.")
            return 0

        if args.command == "get":
            if len(args.sections) == 1:
                sec = get_section(args.act, args.sections[0], strict=True)
                if args.out:
                    export(sec, args.out)
                    if not args.json:
                        return 0
                if args.json:
                    _print_json(sec)
                else:
                    _print_section(sec)
            else:
                secs = get_sections(args.act, args.sections, strict=True)
                if args.out:
                    export(secs, args.out)
                    if not args.json:
                        return 0
                if args.json:
                    _print_json(secs)
                else:
                    for i, sec in enumerate(secs):
                        if i > 0:
                            print("\n" + "=" * 72 + "\n")
                        _print_section(sec)
            return 0

        if args.command == "chapter":
            secs = get_chapter(args.act, args.chapter_number, strict=True)
            if args.out:
                export(secs, args.out)
                if not args.json:
                    return 0
            if args.json:
                _print_json(secs)
            else:
                first = secs[0]
                sec_label = (
                    "Art."
                    if "CONSTITUTION OF INDIA" in (first["act_name"] or "").upper()
                    else "s."
                )
                print(f"{first['act_name']} ({first['act_id']}) — Chapter {first['chapter_number']} {first['chapter_title']}")
                print(f"Sections: {len(secs)}")
                print("-" * 72)
                for s in secs:
                    print(f"  {sec_label} {s['section_number']}: {s['section_title']}")
            return 0

        if args.command == "footnotes":
            data = get_footnotes(args.act, auto_download=not args.no_download)
            if args.out:
                export(data, args.out)
                if not args.json:
                    return 0
            if args.json:
                _print_json(data)
            else:
                _print_supp_preview(f"{data['act_name']} ({data['act_id']}) — Footnotes", data["footnotes"])
            return 0

        if args.command == "schedules":
            data = get_schedules(args.act, auto_download=not args.no_download)
            if args.out:
                export(data, args.out)
                if not args.json:
                    return 0
            if args.json:
                _print_json(data)
            else:
                _print_supp_preview(f"{data['act_name']} ({data['act_id']}) — Schedules", data["schedules"])
            return 0

        if args.command == "supplementary":
            data = get_supplementary(
                args.act,
                kind=args.kind,
                auto_download=not args.no_download,
            )
            if args.out:
                export(data, args.out)
                if not args.json:
                    return 0
            if args.json:
                _print_json(data)
            elif args.kind is not None:
                _print_supp_preview(
                    f"{data['act_name']} ({data['act_id']}) — {args.kind.title()}",
                    data["data"],
                )
            else:
                print(f"{data['act_name']} ({data['act_id']}) — Supplementary Material ({data['source']})")
                print("-" * 72)
                for k, cnt in data["counts"].items():
                    print(f"  {k:12s}: {cnt}")
            return 0

        if args.command == "search":
            top_k = 100_000 if (args.top is not None and args.top == 0) else args.top
            hits = search(
                args.query,
                act=args.act,
                status=args.status,
                active_only=args.active_only,
                year_from=args.year_from,
                year_to=args.year_to,
                top_k=top_k,
            )
            if args.out:
                export(hits, args.out)
                if args.top and args.top > 0 and len(hits) == args.top:
                    emit_status(
                        f"Note: exported top {args.top} match(es). Use --top 0 to export all matches."
                    )
                if not args.json:
                    return 0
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
            if args.out:
                export(rows, args.out)
                if not args.json:
                    return 0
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
            if args.out:
                export(rows, args.out)
                if not args.json:
                    return 0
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

    except (IndianLegalError, ValueError, TypeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
