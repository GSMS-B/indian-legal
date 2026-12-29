"""CLI tests for indian-legal v1.0.0 (unittest & pytest compatible)."""

from __future__ import annotations

import contextlib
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


if __name__ == "__main__":
    unittest.main()
