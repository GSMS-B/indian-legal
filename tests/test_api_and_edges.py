"""Unit & edge-case tests for indian-legal (unittest & pytest compatible)."""

from __future__ import annotations

import contextlib
import csv
import io
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import indian_legal as il
from indian_legal.aliases import ACT_ALIASES
from indian_legal.cache import (
    CORE_FILES,
    OPTIONAL_FILES,
    _parse_content_length,
    _reset_custom_data_dir,
    get_default_data_dir,
)
from indian_legal.normalize import escape_fts_query, parse_act_references
from indian_legal.progress import ProgressBar, bytes_to_mb, format_size

LOCAL_CORPUS_DIR = Path(__file__).resolve().parents[2] / "unified_corpus"


class _FakeTTYStream(io.StringIO):
    def isatty(self) -> bool:
        return True


class _FakeNonTTYStream(io.StringIO):
    def isatty(self) -> bool:
        return False


class _FakeHTTPResponse:
    def __init__(self, payload: bytes, headers: dict[str, str], status: int = 200) -> None:
        self._buf = io.BytesIO(payload)
        self.headers = headers
        self.status = status

    def read(self, n: int = -1) -> bytes:
        return self._buf.read(n)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False


class TestV110CoreFeatures(unittest.TestCase):
    """Pure unit tests that run everywhere (even on CI without unified_corpus/)."""

    def test_decimal_size_helpers(self) -> None:
        self.assertEqual(bytes_to_mb(123_541_960), 123.54)
        self.assertEqual(bytes_to_mb(57_138_980), 57.14)
        self.assertEqual(format_size(123_541_960), "123.54 MB")
        self.assertEqual(format_size(807_710), "0.81 MB")
        self.assertEqual(format_size(2_500), "2.5 KB")
        self.assertEqual(format_size(42), "42 B")

    def test_parse_content_length_handles_missing_and_compressed(self) -> None:
        self.assertEqual(_parse_content_length({"Content-Length": "12345"}), 12345)
        self.assertIsNone(_parse_content_length({"Content-Length": "12345", "Content-Encoding": "gzip"}))
        self.assertIsNone(_parse_content_length({"Content-Length": "0"}))
        self.assertIsNone(_parse_content_length({"Content-Length": "not-a-number"}))
        self.assertIsNone(_parse_content_length({}))
        self.assertIsNone(_parse_content_length(None))

    def test_progress_bar_tty_nontty_unknown_and_silent(self) -> None:
        # TTY mode: draws \r ASCII bar with %
        tty = _FakeTTYStream()
        bar = ProgressBar("[1/4] acts.jsonl", total=100, enabled=True, interval=0.0, stream=tty)
        bar.start()
        bar.update(50)
        bar.update(50)
        bar.finish("ok")
        out = tty.getvalue()
        self.assertIn("\r", out)
        self.assertIn("[", out)
        self.assertIn("100%", out)
        self.assertTrue(out.endswith("\n"))

        # Non-TTY mode: NO \r redraws
        nontty = _FakeNonTTYStream()
        bar2 = ProgressBar("[1/4] acts.jsonl", total=100, enabled=True, interval=0.0, stream=nontty)
        bar2.start()
        bar2.update(50)
        bar2.finish("ok")
        out2 = nontty.getvalue()
        self.assertNotIn("\r", out2)
        self.assertIn("100%", out2)

        # Unknown/compressed total: NO % and never crashes or prints >100%
        unk = _FakeTTYStream()
        bar3 = ProgressBar("[2/4] sections.jsonl", total=None, enabled=True, interval=0.0, stream=unk)
        bar3.start()
        bar3.update(5000)
        bar3.finish()
        out3 = unk.getvalue()
        self.assertNotIn("%", out3)
        self.assertIn("5.0 KB", out3)

        # Abort ends TTY line cleanly
        abt = _FakeTTYStream()
        bar4 = ProgressBar("fail.jsonl", total=100, enabled=True, interval=0.0, stream=abt)
        bar4.start()
        bar4.abort()
        self.assertTrue(abt.getvalue().endswith("\n"))

        # Silent when enabled=False
        sil = _FakeTTYStream()
        bar5 = ProgressBar("silent", total=100, enabled=False, interval=0.0, stream=sil)
        bar5.start()
        bar5.update(100)
        bar5.finish()
        self.assertEqual(sil.getvalue(), "")

    def test_download_validates_source_even_when_cached(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            old_cache = os.environ.get("INDIAN_LEGAL_CACHE_DIR")
            try:
                _reset_custom_data_dir()
                os.environ["INDIAN_LEGAL_CACHE_DIR"] = tmp
                dd = get_default_data_dir()
                dd.mkdir(parents=True, exist_ok=True)
                for fn in list(CORE_FILES) + list(OPTIONAL_FILES):
                    (dd / fn).write_bytes(b"x" * 2048)
                with self.assertRaises(il.DownloadError):
                    il.download(source="kaggle")
            finally:
                if old_cache is not None:
                    os.environ["INDIAN_LEGAL_CACHE_DIR"] = old_cache
                else:
                    os.environ.pop("INDIAN_LEGAL_CACHE_DIR", None)

    def test_download_compressed_response_omits_pct_and_stdout_clean(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            old_cache = os.environ.get("INDIAN_LEGAL_CACHE_DIR")
            try:
                _reset_custom_data_dir()
                os.environ["INDIAN_LEGAL_CACHE_DIR"] = tmp
                payload = b'{"ok": true}\n' * 200  # 2,600 bytes > declared compressed 500
                fake_resp = lambda req, timeout=120: _FakeHTTPResponse(
                    payload,
                    headers={"Content-Length": "500", "Content-Encoding": "gzip"},
                )
                out, err = io.StringIO(), io.StringIO()
                with (
                    mock.patch("urllib.request.urlopen", side_effect=fake_resp),
                    contextlib.redirect_stdout(out),
                    contextlib.redirect_stderr(err),
                ):
                    il.download(include_chunks=False, progress=True)
                self.assertEqual(out.getvalue(), "")
                self.assertIn("connecting to Hugging Face", err.getvalue())
                self.assertIn("Done in", err.getvalue())
                self.assertNotIn("%", err.getvalue())
                manifest = json.loads((get_default_data_dir() / "manifest.json").read_text(encoding="utf-8"))
                self.assertEqual(manifest["acts.jsonl"]["rows"], 200)
                self.assertEqual(len(manifest["acts.jsonl"]["sha256"]), 64)
            finally:
                if old_cache is not None:
                    os.environ["INDIAN_LEGAL_CACHE_DIR"] = old_cache
                else:
                    os.environ.pop("INDIAN_LEGAL_CACHE_DIR", None)

    def test_export_json_jsonl_csv_edges(self) -> None:
        rows = [
            {
                "act_id": "2023-45",
                "title": "Bharatiya Nyaya Sanhita — ₹100",
                "tags": ["criminal", "active"],
                "meta": {"sections": 358},
                "note": None,
            },
            {
                "act_id": "1860-45",
                "title": "Indian Penal Code",
                "extra_col": "union-test",
                "meta": {"sections": 511},
            },
        ]
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)

            # 1. JSON (list + single dict + auto-created subdir)
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                p_json = il.export(rows, base / "nested" / "dir" / "out.json")
            self.assertEqual(out.getvalue(), "")
            self.assertIn("Saved 2 rows", err.getvalue())
            self.assertEqual(json.loads(p_json.read_text(encoding="utf-8")), rows)

            p_single = il.export(rows[0], base / "single.json", progress=False)
            self.assertEqual(json.loads(p_single.read_text(encoding="utf-8")), rows[0])

            # 2. JSONL from generator
            p_jsonl = il.export((r for r in rows), base / "out.jsonl", progress=False)
            loaded_jl = [
                json.loads(line)
                for line in p_jsonl.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            self.assertEqual(loaded_jl, rows)

            # 3. CSV: nested JSON-encoded, union fieldnames, None -> "", NO blank lines on Windows
            p_csv = il.export((r for r in rows), base / "out.csv", progress=False)
            raw_bytes = p_csv.read_bytes()
            self.assertNotIn(b"\r\r\n", raw_bytes)
            with p_csv.open("r", encoding="utf-8", newline="") as f:
                parsed = list(csv.DictReader(f))
            self.assertEqual(len(parsed), 2)
            self.assertEqual(json.loads(parsed[0]["tags"]), ["criminal", "active"])
            self.assertEqual(json.loads(parsed[0]["meta"]), {"sections": 358})
            self.assertEqual(parsed[0]["note"], "")
            self.assertEqual(parsed[1]["extra_col"], "union-test")

            # 4. Empty exports
            self.assertEqual(json.loads(il.export([], base / "empty.json", progress=False).read_text(encoding="utf-8")), [])
            self.assertEqual(il.export([], base / "empty.jsonl", progress=False).read_text(encoding="utf-8"), "")
            self.assertEqual(il.export([], base / "empty.csv", progress=False).read_text(encoding="utf-8"), "")

            # 5. Errors & silent mode
            err_sil = io.StringIO()
            with contextlib.redirect_stderr(err_sil):
                il.export(rows, base / "silent.json", progress=False)
            self.assertEqual(err_sil.getvalue(), "")

            with self.assertRaises(ValueError):
                il.export(rows, base / "bad.xml", progress=False)
            with self.assertRaises(TypeError):
                il.export(["not-a-dict"], base / "bad.csv", progress=False)
            with self.assertRaises(TypeError):
                il.export("hello", base / "bad.jsonl", progress=False)


class TestNotDownloaded(unittest.TestCase):
    def test_raises_corpus_not_found_without_silent_download(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            old_cache = os.environ.get("INDIAN_LEGAL_CACHE_DIR")
            old_data = os.environ.get("INDIAN_LEGAL_DATA_DIR")
            try:
                _reset_custom_data_dir()
                os.environ["INDIAN_LEGAL_CACHE_DIR"] = tmp
                os.environ.pop("INDIAN_LEGAL_DATA_DIR", None)
                with self.assertRaises(il.CorpusNotFoundError):
                    il.get_section("BNS", 103)
                st = il.info()
                self.assertFalse(st["downloaded"])
            finally:
                if old_cache is not None:
                    os.environ["INDIAN_LEGAL_CACHE_DIR"] = old_cache
                else:
                    os.environ.pop("INDIAN_LEGAL_CACHE_DIR", None)
                if old_data is not None:
                    os.environ["INDIAN_LEGAL_DATA_DIR"] = old_data


@unittest.skipUnless(LOCAL_CORPUS_DIR.is_dir(), "Local unified_corpus/ not present")
class TestApiAndEdgeCases(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls._old_cache = os.environ.get("INDIAN_LEGAL_CACHE_DIR")
        os.environ["INDIAN_LEGAL_CACHE_DIR"] = cls._tmp.name
        il.set_data_dir(LOCAL_CORPUS_DIR)
        il.build_index(force=False)

    @classmethod
    def tearDownClass(cls) -> None:
        _reset_custom_data_dir()
        if cls._old_cache is not None:
            os.environ["INDIAN_LEGAL_CACHE_DIR"] = cls._old_cache
        else:
            os.environ.pop("INDIAN_LEGAL_CACHE_DIR", None)
        cls._tmp.cleanup()

    def test_version_and_info_and_verify(self) -> None:
        self.assertEqual(il.__version__, "1.3.0")
        info = il.info()
        self.assertTrue(info["downloaded"])
        self.assertTrue(info["index_ready"])
        self.assertEqual(info["total_size_mb"], 123.54)
        self.assertEqual(info["counts"]["acts"], 917)
        self.assertEqual(info["counts"]["sections"], 40679)
        rep = il.verify(progress=False)
        self.assertTrue(rep["ok"], msg=f"verify errors: {rep['errors']}")

    def test_progress_output_strictly_on_stderr(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            il.verify(progress=True)
        self.assertEqual(out.getvalue(), "")
        self.assertIn("Verify PASSED", err.getvalue())

        out2, err2 = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out2), contextlib.redirect_stderr(err2):
            il.build_index(force=True, progress=True)
        self.assertEqual(out2.getvalue(), "")
        self.assertIn("Search index ready", err2.getvalue())

        out3, err3 = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out3), contextlib.redirect_stderr(err3):
            il.build_index(force=True, progress=False)
        self.assertEqual(out3.getvalue(), "")
        self.assertEqual(err3.getvalue(), "")

    def test_rebuild_index_after_query_does_not_leave_closed_connection(self) -> None:
        # Regression test for 1.0.0 bug: query -> build_index(force=True) -> query
        self.assertEqual(il.get_act("BNS")["act_id"], "2023-45")
        il.build_index(force=True)
        self.assertEqual(il.get_section("BNS", 103)["section_number"], "103")

    def test_standalone_act_resolver_from_jsonl(self) -> None:
        from indian_legal.cache import _resolve_act_file_from_jsonl
        acts_fp = LOCAL_CORPUS_DIR / "acts.jsonl"
        self.assertEqual(_resolve_act_file_from_jsonl(acts_fp, "BNS")[0], "2023-45")
        self.assertEqual(_resolve_act_file_from_jsonl(acts_fp, "Consumer Protection Act, 1986")[0], "1986-68")
        self.assertEqual(_resolve_act_file_from_jsonl(acts_fp, "Boilers Act")[0], "2025-12")
        with self.assertRaises(il.AmbiguousActError):
            _resolve_act_file_from_jsonl(acts_fp, "Police Act")
        with self.assertRaises(il.ActNotFoundError):
            _resolve_act_file_from_jsonl(acts_fp, "Consumer Protection Act, 1999")

    def test_list_acts_filters_including_spent(self) -> None:
        self.assertEqual(len(il.list_acts()), 917)
        self.assertEqual(len(il.list_acts(status="spent")), 5)
        self.assertEqual(len(il.list_acts(status="struck_down")), 3)
        self.assertEqual(len(il.list_acts(status="constitutional")), 1)
        self.assertEqual(len(il.list_acts(status="in_force")), 770)
        self.assertEqual(len(il.list_acts(status="repealed")), 44)
        self.assertEqual(len(il.list_acts(status="replaced")), 69)
        self.assertEqual(len(il.list_acts(status="partly_repealed")), 25)
        recent = il.list_acts(year_from=2020, year_to=2026)
        self.assertTrue(len(recent) >= 50)
        self.assertTrue(all(2020 <= a["year"] <= 2026 for a in recent))

    def test_all_aliases_exist_in_corpus(self) -> None:
        all_ids = {a["act_id"] for a in il.list_acts()}
        bad = {k: v for k, v in ACT_ALIASES.items() if v not in all_ids}
        self.assertEqual(bad, {}, msg=f"Invalid aliases: {bad}")

    def test_duplicate_base_names_prefer_active_and_ambiguous(self) -> None:
        # Boilers Act: 1923-5 (replaced) and 2025-12 (in_force) -> prefers active
        act = il.get_act("Boilers Act", prefer_active=True)
        self.assertEqual(act["status"], "in_force")
        with self.assertRaises(il.AmbiguousActError):
            il.get_act("Boilers Act", prefer_active=False)
        # Indian Tolls Act: 1851-8 (in_force) and 1864-15 (in_force) -> always ambiguous
        with self.assertRaises(il.AmbiguousActError) as ctx:
            il.get_act("Indian Tolls Act")
        self.assertEqual(len(ctx.exception.candidates), 2)

    def test_resolve_act_fuzzy_and_alias(self) -> None:
        res_alias = il.resolve_act("DPDP", top_k=3)
        self.assertEqual(res_alias[0]["act_id"], "2023-22")
        res_id = il.resolve_act("2023-45", top_k=1)
        self.assertEqual(res_id[0]["act_id"], "2023-45")
        self.assertEqual(res_id[0]["match_type"], "act_id")

        typo_expectations = {
            "Compnies Act": "2013-18",
            "Consmer Protecton": "2019-35",
            "Incom Tax": "2025-30",
            "Bharatiya Nyay Sanhita": "2023-45",
            "Bankruptsy Code": "2016-31",
        }
        for query, expected_id in typo_expectations.items():
            hits = il.resolve_act(query, top_k=5)
            self.assertTrue(len(hits) >= 1, msg=f"No hits for {query}")
            self.assertEqual(hits[0]["act_id"], expected_id, msg=f"Wrong #1 for {query}: {hits[0]}")

        # top_k=1 vs top_k=10 parity
        top1 = il.resolve_act("Bharatiya Nyaya Sanhita, 2023", top_k=1)
        top10 = il.resolve_act("Bharatiya Nyaya Sanhita, 2023", top_k=10)
        self.assertEqual(len(top1), 1)
        self.assertTrue(len(top1) < len(top10) <= 10)
        self.assertEqual(top1[0]["act_id"], top10[0]["act_id"])
        self.assertEqual(top1[0]["score"], top10[0]["score"])

        # Immutability: mutating a returned dict must NOT affect subsequent calls
        mutated = il.resolve_act("BNS", top_k=1)
        mutated[0]["act_name"] = "CORRUPTED"
        mutated[0]["supplementary_counts"]["hacked"] = 999
        fresh = il.resolve_act("BNS", top_k=1)
        self.assertNotEqual(fresh[0]["act_name"], "CORRUPTED")
        self.assertNotIn("hacked", fresh[0]["supplementary_counts"])

        self.assertEqual(il.resolve_act(""), [])

    def test_resolve_act_cache_invalidation(self) -> None:
        # 1. After build_index(force=True)
        self.assertEqual(il.resolve_act("BNS", top_k=1)[0]["act_id"], "2023-45")
        il.build_index(force=True, progress=False)
        self.assertEqual(il.resolve_act("BNS", top_k=1)[0]["act_id"], "2023-45")

        # 2. After set_data_dir() switches to a synthetic 1-Act corpus and back
        with tempfile.TemporaryDirectory() as synth_dir:
            sd = Path(synth_dir)
            (sd / "acts.jsonl").write_text(
                json.dumps({
                    "act_id": "2099-1",
                    "act_name": "Synthetic Space Law Act, 2099",
                    "year": 2099,
                    "act_number": "1",
                    "status": "in_force",
                    "total_sections": 1,
                    "supplementary_counts": {},
                }) + "\n",
                encoding="utf-8",
            )
            (sd / "sections.jsonl").write_text(
                json.dumps({
                    "act_id": "2099-1",
                    "act_name": "Synthetic Space Law Act, 2099",
                    "year": 2099,
                    "status": "in_force",
                    "section_number": "1",
                    "section_title": "Short title",
                    "chapter_number": "",
                    "chapter_title": "",
                    "text": "1. Short title.",
                }) + "\n",
                encoding="utf-8",
            )
            (sd / "mappings.jsonl").write_text("", encoding="utf-8")
            try:
                il.set_data_dir(sd)
                il.build_index(force=True, progress=False)
                # Old corpus Act MUST NOT leak from cached index!
                self.assertEqual(il.resolve_act("BNS", top_k=3), [])
                self.assertEqual(il.resolve_act("Synthetic Space", top_k=1)[0]["act_id"], "2099-1")
            finally:
                il.set_data_dir(LOCAL_CORPUS_DIR)
                il.build_index(force=False, progress=False)
        self.assertEqual(il.resolve_act("BNS", top_k=1)[0]["act_id"], "2023-45")

    def test_section_lookup_formats_and_hyphenated(self) -> None:
        s1 = il.get_section("BNS", 103)
        s2 = il.get_section("2023-45", "s. 103")
        self.assertEqual(s1["text"], s2["text"])
        self.assertEqual(s1["citation"], "Bharatiya Nyaya Sanhita, 2023, s. 103")

        art21 = il.get_section("COI", "Art. 21")
        self.assertIn("Constitution of India, Art. 21", art21["citation"])

        # Hyphenated section number (45-IA vs 45IA)
        rbi_a = il.get_section("RBI", "45-IA")
        rbi_b = il.get_section("RBI", "45IA")
        self.assertEqual(rbi_a["text"], rbi_b["text"])

        # strict=False returns None instead of raising; negative numbers must NOT match positive ones
        self.assertIsNone(il.get_section("BNS", "999999", strict=False))
        with self.assertRaises(il.SectionNotFoundError):
            il.get_section("BNS", "999999", strict=True)
        with self.assertRaises(il.SectionNotFoundError):
            il.get_section("BNS", -5, strict=True)
        # Explicit year must NOT silently fall back to a newer Act alias
        self.assertEqual(il.get_act("Consumer Protection Act, 1986")["act_id"], "1986-68")
        self.assertEqual(il.get_act("Consumer Protection Act, 2019")["act_id"], "2019-35")
        self.assertEqual(il.get_act("Boilers Act, 1923")["act_id"], "1923-5")
        self.assertEqual(il.get_act("Boilers Act 2025")["act_id"], "2025-12")

    def test_get_sections_preserves_order_and_strict(self) -> None:
        got = il.get_sections("BNS", [103, 999999, 101], strict=False)
        self.assertEqual([g["section_number"] for g in got], ["103", "101"])
        # Single str/int MUST NOT iterate characters ("103" -> ["1", "0", "3"])
        single_str = il.get_sections("BNS", "103", strict=True)
        self.assertEqual([g["section_number"] for g in single_str], ["103"])
        single_int = il.get_sections("BNS", 103, strict=True)
        self.assertEqual([g["section_number"] for g in single_int], ["103"])
        with self.assertRaises(TypeError):
            il.get_sections("BNS", True)
        with self.assertRaises(il.SectionNotFoundError):
            il.get_sections("BNS", [103, 999999], strict=True)

    def test_resolve_act_alias_fuzzy_and_initials(self) -> None:
        hits = il.resolve_act("Arbitraton Act", top_k=5)
        self.assertTrue(len(hits) >= 1)
        self.assertEqual(hits[0]["act_id"], "1996-26", msg=f"Got: {hits[0]}")

        # Explicit year MUST rank the exact historical Act #1 over a yearless newer alias
        cpa86 = il.resolve_act("THE CONSUMER PROTECTION ACT, 1986", top_k=3)
        self.assertEqual(cpa86[0]["act_id"], "1986-68", msg=f"Got: {cpa86}")

        # Explicit year ALSO resolves Acts whose act_name omits the year
        ra23 = il.resolve_act("Repealing and Amending Act, 2023", top_k=3)
        self.assertEqual(ra23[0]["act_id"], "2023-37", msg=f"Got: {ra23}")

        # Scores must stay strictly non-increasing even when initials fallback runs
        for q in ("nicd", "icla", "hdp", "pocc", "crt"):
            res = il.resolve_act(q, top_k=5)
            scores = [r["score"] for r in res]
            self.assertEqual(scores, sorted(scores, reverse=True), msg=f"Unsorted for {q}: {res}")

        # Auto-generated initials fallback works in resolve_act() only (never get_act())
        from indian_legal.api import _INITIALS_STOPWORDS
        alias_keys = {k.lower() for k in ACT_ALIASES}
        initials_counts: dict[str, list[str]] = {}
        for a in il.list_acts():
            from indian_legal.normalize import normalize_act_name
            nn = normalize_act_name(a["act_name"])
            ini = "".join(t[0] for t in nn.split() if t and t not in _INITIALS_STOPWORDS)
            if len(ini) >= 4 and ini.isalpha() and ini not in alias_keys:
                initials_counts.setdefault(ini, []).append(a["act_id"])
        unique_ini = next((k, v[0]) for k, v in initials_counts.items() if len(v) == 1)
        ini_query, expected_id = unique_ini
        res_ini = il.resolve_act(ini_query, top_k=5)
        self.assertTrue(any(r["act_id"] == expected_id for r in res_ini), msg=f"Initials {ini_query!r} missed {expected_id}: {res_ini}")
        with self.assertRaises(il.ActNotFoundError):
            il.get_act(ini_query)

    def test_get_act_lineage_forward_reverse_and_unresolved(self) -> None:
        ipc = il.get_act_lineage("IPC")
        self.assertEqual(ipc["act_id"], "1860-45")
        self.assertTrue(any(a["act_id"] == "2023-45" for a in ipc["replaced_by_acts"]))
        self.assertEqual(ipc["unresolved_replaced_by_ids"], [])

        bns = il.get_act_lineage("BNS")
        self.assertTrue(any(a["act_id"] == "1860-45" for a in bns["replaces"]))

        # Out-of-corpus repealing Act IDs are transparently reported as unresolved
        rep_out = il.get_act_lineage("1952-74")
        self.assertIn("2015-20", rep_out["unresolved_repealed_by_ids"])

        # State Act replacement retains raw text with empty parsed Central IDs
        delhi = il.get_act_lineage("1972-35")
        self.assertIn("Delhi Act 3 of 2004", delhi["replaced_by"])
        self.assertEqual(delhi["replaced_by_acts"], [])

    def test_supplementary_footnotes_schedules_offline_and_validation(self) -> None:
        supp = il.get_supplementary("IPC")
        self.assertEqual(supp["act_id"], "1860-45")
        self.assertEqual(supp["source"], "local_corpus")
        self.assertTrue(supp["counts"]["footnotes"] > 0)

        fn = il.get_footnotes("IPC")
        self.assertEqual(fn["act_id"], "1860-45")
        self.assertTrue(len(fn["footnotes"]) > 0)

        sc = il.get_schedules("COI")
        self.assertEqual(sc["act_id"], "CONSTITUTION-1950")
        self.assertTrue(len(sc["schedules"]) > 0)

        with self.assertRaises(ValueError):
            il.get_supplementary("IPC", kind="bogus")

        # auto_download=False fails cleanly when Act JSON is absent locally & uncached
        with tempfile.TemporaryDirectory() as synth_dir:
            sd = Path(synth_dir)
            row = il.get_act("BNS")
            (sd / "acts.jsonl").write_text(json.dumps({
                "act_id": row["act_id"],
                "act_name": row["act_name"],
                "year": row["year"],
                "act_number": row["act_number"],
                "status": row["status"],
                "output_file": row["output_file"],
                "total_sections": row["total_sections"],
                "supplementary_counts": {},
            }) + "\n", encoding="utf-8")
            (sd / "sections.jsonl").write_text("", encoding="utf-8")
            (sd / "mappings.jsonl").write_text("", encoding="utf-8")
            old_cache = os.environ.get("INDIAN_LEGAL_CACHE_DIR")
            with tempfile.TemporaryDirectory() as empty_cache:
                try:
                    os.environ["INDIAN_LEGAL_CACHE_DIR"] = empty_cache
                    il.set_data_dir(sd)
                    il.build_index(force=True, progress=False)
                    with self.assertRaises(il.CorpusNotFoundError):
                        il.get_footnotes("BNS", auto_download=False)
                finally:
                    if old_cache is not None:
                        os.environ["INDIAN_LEGAL_CACHE_DIR"] = old_cache
                    il.set_data_dir(LOCAL_CORPUS_DIR)
                    il.build_index(force=False, progress=False)

    def test_single_pass_verify_and_manifest_info_counts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            old_cache = os.environ.get("INDIAN_LEGAL_CACHE_DIR")
            try:
                _reset_custom_data_dir()
                os.environ["INDIAN_LEGAL_CACHE_DIR"] = tmp
                dd = get_default_data_dir()
                dd.mkdir(parents=True, exist_ok=True)
                import hashlib
                manifest = {}
                for fn in CORE_FILES:
                    data = (b'{"act_id":"2023-45"}\n' * 3) if fn == "acts.jsonl" else b'{"ok":1}\n'
                    (dd / fn).write_bytes(data)
                    manifest[fn] = {
                        "size": len(data),
                        "sha256": hashlib.sha256(data).hexdigest(),
                        "rows": 999,  # sentinel proves info() trusts manifest when size matches
                    }
                (dd / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
                self.assertEqual(il.info()["counts"]["acts"], 999)
                self.assertTrue(il.verify(progress=False)["ok"])
                # Corrupt bytes of same length -> single-pass verify catches SHA-256 mismatch
                bad = b'{"act_id":"2023-46"}\n' * 3
                (dd / "acts.jsonl").write_bytes(bad)
                rep = il.verify(progress=False)
                self.assertFalse(rep["ok"])
                self.assertTrue(any("SHA-256 mismatch" in e for e in rep["errors"]))
            finally:
                if old_cache is not None:
                    os.environ["INDIAN_LEGAL_CACHE_DIR"] = old_cache
                else:
                    os.environ.pop("INDIAN_LEGAL_CACHE_DIR", None)
                il.set_data_dir(LOCAL_CORPUS_DIR)

    def test_thread_safety_across_generation_reset(self) -> None:
        from indian_legal.db import reset_connections

        errors: list[Exception] = []
        results: list[str] = []
        lock = threading.Lock()

        def worker(idx: int) -> None:
            try:
                for step in range(8):
                    if idx == 0 and step == 4:
                        reset_connections()
                    sec = il.get_section("BNS", 103)
                    with lock:
                        results.append(sec["section_number"])
            except Exception as exc:
                with lock:
                    errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [], msg=f"Thread errors: {errors}")
        self.assertEqual(len(results), 48)
        self.assertTrue(all(r == "103" for r in results))

    def test_shared_act_index_pruned_handles_and_cold_start_lock(self) -> None:
        from indian_legal import api, db

        # 1. Two threads calling resolve_act() share the exact same _ActIndex object
        idx_ids: list[int] = []

        def grab_idx() -> None:
            conn = db.get_connection()
            idx_ids.append(id(api._get_act_index(conn)))

        t1 = threading.Thread(target=grab_idx)
        t2 = threading.Thread(target=grab_idx)
        t1.start()
        t1.join()
        t2.start()
        t2.join()
        self.assertEqual(len(idx_ids), 2)
        self.assertEqual(idx_ids[0], idx_ids[1])

        # 2. Exited-thread handles are pruned on subsequent get_connection() calls
        for _ in range(5):
            tw = threading.Thread(target=db.get_connection)
            tw.start()
            tw.join()
        # One call from a fresh thread triggers pruning of all dead threads above
        t_prune = threading.Thread(target=db.get_connection)
        t_prune.start()
        t_prune.join()
        dead_left = sum(
            1 for tref, _ in db._TRACKED_HANDLES if tref() is None or not tref().is_alive()
        )
        # Only the just-finished t_prune thread can still be pending next prune
        self.assertLessEqual(dead_left, 1, msg=f"Leaked dead handles: {dead_left}")

        # 3. Cold-start concurrent get_connection() builds the missing index cleanly once
        old_cache = os.environ.get("INDIAN_LEGAL_CACHE_DIR")
        with tempfile.TemporaryDirectory() as fresh_cache:
            try:
                os.environ["INDIAN_LEGAL_CACHE_DIR"] = fresh_cache
                db.reset_connections()
                cold_errors: list[Exception] = []
                build_calls = 0
                build_lock = threading.Lock()
                real_build = db.build_index

                def spy_build(*args, **kwargs):
                    nonlocal build_calls
                    with build_lock:
                        build_calls += 1
                    return real_build(*args, **kwargs)

                def cold_worker() -> None:
                    try:
                        sec = il.get_section("BNS", 103)
                        assert sec["section_number"] == "103"
                    except Exception as exc:
                        cold_errors.append(exc)

                with mock.patch("indian_legal.db.build_index", side_effect=spy_build):
                    workers = [threading.Thread(target=cold_worker) for _ in range(4)]
                    for w in workers:
                        w.start()
                    for w in workers:
                        w.join()
                self.assertEqual(cold_errors, [], msg=f"Cold-start errors: {cold_errors}")
                self.assertEqual(build_calls, 1, msg=f"Expected 1 build, got {build_calls}")
                db.reset_connections()
            finally:
                if old_cache is not None:
                    os.environ["INDIAN_LEGAL_CACHE_DIR"] = old_cache
                else:
                    os.environ.pop("INDIAN_LEGAL_CACHE_DIR", None)
                il.set_data_dir(LOCAL_CORPUS_DIR)
                db.get_connection()

    def test_chapter_normalization_and_no_chapter_acts(self) -> None:
        ch = il.get_chapter("BNS", "Chapter VI")
        self.assertTrue(len(ch) > 10)
        ch_short = il.get_chapter("BNS", "vi.")
        self.assertEqual(len(ch), len(ch_short))

        # Find an Act with no chapters
        no_ch_id = next(
            a["act_id"] for a in il.list_acts() if not il.list_chapters(a["act_id"])
        )
        self.assertEqual(il.get_chapter(no_ch_id, "I", strict=False), [])
        with self.assertRaises(il.ChapterNotFoundError) as ctx:
            il.get_chapter(no_ch_id, "I", strict=True)
        self.assertFalse(ctx.exception.has_chapters)
        self.assertIn("no chapter divisions", str(ctx.exception).lower())

    def test_search_safe_fts_escaping_and_filters(self) -> None:
        # Punctuation and reserved operators MUST NOT crash search()
        for tricky in [
            'anticipatory-bail (urgent) "section:482" * AND OR NOT',
            "---",
            "()",
            'unclosed "quote',
        ]:
            res = il.search(tricky, top_k=5)
            self.assertIsInstance(res, list)
        self.assertEqual(escape_fts_query("---"), "")
        hits = il.search("apprehending arrest", act="BNSS", top_k=5)
        self.assertTrue(len(hits) > 0)
        self.assertTrue(any(h["section_number"] == "482" for h in hits))
        self.assertTrue(all(h["act_id"] == "2023-46" for h in hits))
        active_hits = il.search("murder", active_only=True, top_k=10)
        self.assertTrue(all(h["status"] in il.ACTIVE_STATUSES for h in active_hits))

        # Exact section-title ranking boost when raw_fts=False (raw_fts=True stays unboosted)
        theft_hits = il.search("theft", act="BNS", top_k=5)
        self.assertEqual(theft_hits[0]["section_number"], "303")
        theft_scores = [h["score"] for h in theft_hits]
        self.assertEqual(theft_scores, sorted(theft_scores, reverse=True))
        self.assertGreater(theft_hits[0]["score"], 100.0)

        murder_hits = il.search("punishment for murder", act="BNS", top_k=5)
        self.assertEqual(murder_hits[0]["section_number"], "103")
        murder_scores = [h["score"] for h in murder_hits]
        self.assertEqual(murder_scores, sorted(murder_scores, reverse=True))
        self.assertGreater(murder_hits[0]["score"], 100.0)

        raw_theft = il.search("theft", act="BNS", top_k=5, raw_fts=True)
        self.assertTrue(all(h["score"] < 100.0 for h in raw_theft))

    def test_map_and_compare_sections(self) -> None:
        m = il.map_section("ipc_to_bns", 302)
        self.assertTrue(len(m) >= 1)
        self.assertEqual(m[0]["target"]["section"], "103")
        cmp = il.compare_sections("ipc_to_bns", 302)
        self.assertIsNotNone(cmp[0]["source_section"])
        self.assertIsNotNone(cmp[0]["target_section"])
        self.assertEqual(il.map_section("ipc_to_bns", "999999"), [])
        with self.assertRaises(il.InvalidDirectionError):
            il.map_section("ipc_to_cpc", 302)

    def test_parse_act_references_helper(self) -> None:
        self.assertEqual(parse_act_references("Repealing Act (23 of 2016) & (2 of 2018)"), ["2016-23", "2018-2"])
        self.assertEqual(parse_act_references(None), [])

    def test_iter_chunks_allowlist_and_split_leakage(self) -> None:
        active_chunks = list(il.iter_chunks(active_only=True))
        self.assertTrue(len(active_chunks) > 35000)
        self.assertTrue(all(c["status"] in il.ACTIVE_STATUSES for c in active_chunks))
        self.assertTrue(all(c["section_status"] not in {"omitted", "repealed"} for c in active_chunks))

        # No spent Act chunks should appear when active_only=True
        spent_ids = {a["act_id"] for a in il.list_acts(status="spent")}
        self.assertTrue(spent_ids.isdisjoint({c["act_id"] for c in active_chunks}))

        splits = il.train_val_split(val_ratio=0.15, test_ratio=0.15, seed=42)
        t, v, te = set(splits["train"]), set(splits["val"]), set(splits["test"])
        self.assertTrue(t.isdisjoint(v) and t.isdisjoint(te) and v.isdisjoint(te))
        self.assertEqual(len(t) + len(v) + len(te), 917)
        # Deterministic
        self.assertEqual(splits, il.train_val_split(val_ratio=0.15, test_ratio=0.15, seed=42))


if __name__ == "__main__":
    unittest.main()
