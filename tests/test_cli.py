"""CLI tests for indian-legal v1.1.0 (unittest & pytest compatible)."""

from __future__ import annotations

import contextlib
import csv
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

import indian_legal as il
from indian_legal.cache import _reset_custom_data_dir
from indian_legal.cli import main

LOCAL_CORPUS_DIR = Path(__file__).resolve().parents[2] / "unified_corpus"


@unittest.skipUnless(LOCAL_CORPUS_DIR.is_dir(), "Local unified_corpus/ not present")
class TestCli(unittest.TestCase):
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

    def _run_cli(self, argv: list[str]) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_info_and_acts_json(self) -> None:
        code, out, _ = self._run_cli(["info", "--json"])
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["counts"]["acts"], 917)

        code, out, _ = self._run_cli(["acts", "--status", "spent", "--json"])
        self.assertEqual(code, 0)
        spent = json.loads(out)
        self.assertEqual(len(spent), 5)

    def test_get_chapter_search_map_compare(self) -> None:
        code, out, _ = self._run_cli(["get", "BNS", "103"])
        self.assertEqual(code, 0)
        self.assertIn("Punishment for murder", out)

        code, out, _ = self._run_cli(["get", "BNS", "103", "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["section_number"], "103")

        code, out, _ = self._run_cli(["chapter", "BNS", "VI"])
        self.assertEqual(code, 0)
        self.assertIn("Sections:", out)

        code, out, _ = self._run_cli(["search", "apprehending arrest", "--act", "BNSS", "--top", "3", "--json"])
        self.assertEqual(code, 0)
        self.assertTrue(len(json.loads(out)) >= 1)

        code, out, _ = self._run_cli(["map", "ipc_to_bns", "302"])
        self.assertEqual(code, 0)
        self.assertIn("103", out)

        code, out, _ = self._run_cli(["compare", "ipc_to_bns", "302"])
        self.assertEqual(code, 0)
        self.assertIn("SOURCE", out)
        self.assertIn("TARGET", out)

    def test_clean_error_exit_codes(self) -> None:
        code, _, err = self._run_cli(["get", "NO_SUCH_ACT_XYZ", "1"])
        self.assertEqual(code, 1)
        self.assertIn("Error:", err)

        code, _, err = self._run_cli(["get", "BNS", "999999"])
        self.assertEqual(code, 1)
        self.assertIn("Error:", err)

        code, _, err = self._run_cli(["map", "invalid_dir", "1"])
        self.assertEqual(code, 1)
        self.assertIn("Error:", err)

    def test_constitution_chapter_uses_art_prefix(self) -> None:
        code, out, _ = self._run_cli(["chapter", "COI", "PART III"])
        self.assertEqual(code, 0)
        self.assertIn("Art. 12:", out)
        self.assertNotIn("  s. 12:", out)

    def test_cli_out_exports_and_limit_top_zero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)

            # acts --out WITHOUT --limit exports ALL matching rows (770 in_force)
            p_active = base / "active.csv"
            code, out, err = self._run_cli(["acts", "--status", "in_force", "--out", str(p_active)])
            self.assertEqual(code, 0)
            self.assertEqual(out, "")
            self.assertIn("Saved 770 rows", err)
            with p_active.open("r", encoding="utf-8", newline="") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 770)
            self.assertEqual(type(json.loads(rows[0]["supplementary_counts"])), dict)

            # acts --limit 0 --json returns all 917
            code, out, _ = self._run_cli(["acts", "--limit", "0", "--json"])
            self.assertEqual(code, 0)
            self.assertEqual(len(json.loads(out)), 917)

            # search --out respects default --top 10 and prints hint
            p_s10 = base / "s10.json"
            code, out, err = self._run_cli(["search", "murder", "--act", "BNS", "--out", str(p_s10)])
            self.assertEqual(code, 0)
            self.assertEqual(len(json.loads(p_s10.read_text(encoding="utf-8"))), 10)
            self.assertIn("--top 0", err)

            # search --top 0 --out exports ALL matches (> 10)
            p_sall = base / "sall.jsonl"
            code, _, _ = self._run_cli(["search", "offence", "--act", "BNS", "--top", "0", "--out", str(p_sall)])
            self.assertEqual(code, 0)
            sall_rows = [l for l in p_sall.read_text(encoding="utf-8").splitlines() if l.strip()]
            self.assertTrue(len(sall_rows) > 10)

            # chapter, map, compare, get --out
            p_ch = base / "ch.csv"
            code, _, _ = self._run_cli(["chapter", "COI", "PART III", "--out", str(p_ch)])
            self.assertEqual(code, 0)
            self.assertNotIn(b"\r\r\n", p_ch.read_bytes())

            p_map = base / "map.csv"
            code, _, _ = self._run_cli(["map", "ipc_to_bns", "302", "--out", str(p_map)])
            self.assertEqual(code, 0)
            with p_map.open("r", encoding="utf-8", newline="") as f:
                mrows = list(csv.DictReader(f))
            self.assertEqual(json.loads(mrows[0]["target"])["section"], "103")

            p_cmp = base / "cmp.json"
            code, _, _ = self._run_cli(["compare", "ipc_to_bns", "302", "--out", str(p_cmp)])
            self.assertEqual(code, 0)
            self.assertIsNotNone(json.loads(p_cmp.read_text(encoding="utf-8"))[0]["target_section"])

            p_get = base / "get.json"
            code, _, _ = self._run_cli(["get", "BNS", "103", "--out", str(p_get)])
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(p_get.read_text(encoding="utf-8"))["section_number"], "103")

            # unsupported --out extension -> clean exit code 1
            code, _, err = self._run_cli(["get", "BNS", "103", "--out", str(base / "bad.xml")])
            self.assertEqual(code, 1)
            self.assertIn("Error:", err)

    def test_lazy_index_build_keeps_stdout_pure_json(self) -> None:
        with tempfile.TemporaryDirectory() as fresh_cache:
            old_cache = os.environ.get("INDIAN_LEGAL_CACHE_DIR")
            try:
                _reset_custom_data_dir()
                os.environ["INDIAN_LEGAL_CACHE_DIR"] = fresh_cache
                il.set_data_dir(LOCAL_CORPUS_DIR)
                code, out, err = self._run_cli(["get", "BNS", "103", "--json"])
                self.assertEqual(code, 0)
                parsed = json.loads(out)
                self.assertEqual(parsed["section_number"], "103")
                self.assertIn("Search index ready", err)
            finally:
                if old_cache is not None:
                    os.environ["INDIAN_LEGAL_CACHE_DIR"] = old_cache
                else:
                    os.environ.pop("INDIAN_LEGAL_CACHE_DIR", None)
                il.set_data_dir(LOCAL_CORPUS_DIR)


if __name__ == "__main__":
    unittest.main()
