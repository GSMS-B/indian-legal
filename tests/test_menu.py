"""Unit and flow tests for the interactive terminal menu (unittest & pytest compatible)."""

from __future__ import annotations

import contextlib
import ctypes
from ctypes import wintypes
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import indian_legal as il
from indian_legal import cli, menu
from indian_legal.cache import _reset_custom_data_dir
from indian_legal.exceptions import ActNotFoundError, AmbiguousActError

LOCAL_CORPUS_DIR = Path(__file__).resolve().parents[2] / "unified_corpus"


class _FakeStream(io.StringIO):
    def __init__(self, *, is_tty: bool, encoding: str = "utf-8") -> None:
        super().__init__()
        self._is_tty = is_tty
        self._encoding = encoding

    def isatty(self) -> bool:
        return self._is_tty

    @property
    def encoding(self) -> str:
        return self._encoding


def _make_inputs(values: list[object]):
    it = iter(values)

    def _fake_input(_prompt: str = "") -> str:
        try:
            nxt = next(it)
        except StopIteration:
            raise EOFError()
        if isinstance(nxt, BaseException):
            raise nxt
        return str(nxt)

    return _fake_input


class TestMenuUnit(unittest.TestCase):
    """Pure unit tests (no local corpus required)."""

    def test_cli_no_args_non_tty_prints_help_and_exits_2(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        fake_in = _FakeStream(is_tty=False)
        fake_out = _FakeStream(is_tty=False)
        with (
            mock.patch.object(sys, "stdin", fake_in),
            mock.patch.object(sys, "stdout", fake_out),
            mock.patch("indian_legal.menu.run_menu") as m_menu,
            contextlib.redirect_stderr(err),
        ):
            code = cli.main([])
        self.assertEqual(code, 2)
        self.assertIn("usage: indian-legal", fake_out.getvalue())
        m_menu.assert_not_called()

    def test_cli_no_args_tty_launches_menu_lazily(self) -> None:
        fake_in = _FakeStream(is_tty=True)
        fake_out = _FakeStream(is_tty=True)
        with (
            mock.patch.object(sys, "stdin", fake_in),
            mock.patch.object(sys, "stdout", fake_out),
            mock.patch("indian_legal.menu.run_menu", return_value=0) as m_menu,
        ):
            code = cli.main([])
        self.assertEqual(code, 0)
        m_menu.assert_called_once_with()

    def test_header_tiers_alignment_and_no_overflow(self) -> None:
        sample_info = {
            "downloaded": True,
            "corpus_version": "v2.3.3",
            "data_dir": "/tmp/cache/data/v2.3.3",
            "cache_root": "/tmp/cache",
            "index_ready": True,
            "total_size_mb": 123.54,
            "counts": {"acts": 917, "sections": 40679},
        }
        empty_info = {
            "downloaded": False,
            "corpus_version": "v2.3.3",
            "data_dir": "",
            "cache_root": "/tmp/cache",
            "index_ready": False,
            "total_size_mb": 0.0,
            "counts": {},
        }
        for cols in (110, 70, 40, 34):
            for ansi_on in (False, True):
                for inf, is_dl in ((sample_info, True), (empty_info, False)):
                    st = menu._Style(ansi_on)
                    g = menu._UNICODE_GLYPHS
                    rendered = menu.render_main_screen(inf, cols=cols, style=st, glyphs=g)
                    lines = rendered.splitlines()
                    plain_lines = [menu._ANSI_RE.sub("", line) for line in lines]
                    plain_text = "\n".join(plain_lines)
                    plain_lower = plain_text.lower()

                    self.assertIn("by gsms-b", plain_lower)
                    self.assertIn("lawofindia", plain_lower.replace(" ", ""))
                    self.assertIn("not legal advice", plain_lower)
                    # Embedded top-border title and no duplicate version in body
                    if cols >= 94:
                        expected_title = "indian-legal v1.3.0 · offline" if is_dl else "indian-legal v1.3.0"
                        self.assertIn(expected_title, plain_lines[0])
                        self.assertNotIn("· offline", plain_lines[0]) if not is_dl else None
                        self.assertIn("READ & SEARCH", plain_text)
                        self.assertIn("COMPARE & EXPLORE", plain_text)
                        self.assertIn("DATA & SETUP", plain_text)
                    elif cols >= 58:
                        self.assertIn("indian-legal v1.3.0", plain_lines[0])
                        self.assertIn("READ & SEARCH", plain_text)
                    else:
                        self.assertIn("v1.3.0", plain_lines[0])
                        self.assertNotIn("READ & SEARCH", plain_text)
                    self.assertEqual(plain_text.count("v1.3.0"), 1, msg=f"version duplicated at cols={cols}")

                    widths = [menu._visible_len(line) for line in lines]
                    self.assertEqual(len(set(widths)), 1, msg=f"cols={cols} ansi={ansi_on} uneven widths: {widths}")
                    self.assertLessEqual(widths[0], cols, msg=f"cols={cols} overflowed to {widths[0]}")

                    self.assertTrue(plain_lines[0].startswith(g.tl) and plain_lines[0].endswith(g.tr))
                    self.assertTrue(plain_lines[-1].startswith(g.bl) and plain_lines[-1].endswith(g.br))
                    if not ansi_on:
                        self.assertNotIn("\x1b[", rendered)
                    self.assertNotIn("\033[2J", rendered)

    def test_ascii_fallback_and_color_suppression(self) -> None:
        ascii_stream = _FakeStream(is_tty=True, encoding="ascii")
        g = menu._select_glyphs(ascii_stream)
        self.assertFalse(g.unicode)
        self.assertEqual((g.tl, g.h, g.v, g.dot, g.arrow, g.biarrow), ("+", "-", "|", "*", "->", "<->"))

        cp1252_stream = _FakeStream(is_tty=True, encoding="cp1252")
        self.assertFalse(menu._select_glyphs(cp1252_stream).unicode)

        inf = {"downloaded": False, "corpus_version": "v2.3.3", "counts": {}}
        rendered = menu.render_main_screen(inf, cols=100, style=menu._Style(False), glyphs=g)
        rendered.encode("ascii")  # must not raise UnicodeEncodeError

        # NO_COLOR, TERM=dumb, and non-TTY disable ANSI
        tty = _FakeStream(is_tty=True)
        with mock.patch.dict(os.environ, {"NO_COLOR": "1"}, clear=False):
            self.assertFalse(menu._supports_color(tty))
        with mock.patch.dict(os.environ, {"TERM": "dumb", "NO_COLOR": ""}, clear=False):
            self.assertFalse(menu._supports_color(tty))
        self.assertFalse(menu._supports_color(_FakeStream(is_tty=False)))

    def test_windows_vt_helper_fails_cleanly(self) -> None:
        class _FakeKernel:
            def __init__(self, handle, get_ok, set_ok, mode=0):
                self._handle = handle
                self._get_ok = get_ok
                self._set_ok = set_ok
                self._mode = mode
                self.GetStdHandle = mock.Mock(return_value=handle)
                self.GetConsoleMode = mock.Mock(side_effect=self._gcm)
                self.SetConsoleMode = mock.Mock(return_value=1 if set_ok else 0)

            def _gcm(self, _h, mode_ref):
                mode_ref._obj.value = self._mode
                return 1 if self._get_ok else 0

        fake_ctypes = mock.MagicMock()
        fake_ctypes.windll = mock.MagicMock()
        fake_ctypes.wintypes = wintypes
        fake_ctypes.c_void_p.return_value.value = 0xFFFFFFFFFFFFFFFF
        fake_ctypes.POINTER = ctypes.POINTER
        fake_ctypes.byref = ctypes.byref

        with mock.patch.object(menu.os, "name", "nt"), mock.patch.dict(sys.modules, {"ctypes": fake_ctypes}):
            # Invalid handle (-1 / 0 / INVALID_HANDLE_VALUE)
            for bad_handle in (0, -1, None, 0xFFFFFFFFFFFFFFFF):
                fake_ctypes.windll.kernel32 = _FakeKernel(bad_handle, True, True)
                self.assertFalse(menu._enable_windows_vt())
            # GetConsoleMode fails
            fake_ctypes.windll.kernel32 = _FakeKernel(123, False, True)
            self.assertFalse(menu._enable_windows_vt())
            # SetConsoleMode fails
            fake_ctypes.windll.kernel32 = _FakeKernel(123, True, False, mode=0)
            self.assertFalse(menu._enable_windows_vt())
            # Both succeed
            fake_ctypes.windll.kernel32 = _FakeKernel(123, True, True, mode=0)
            self.assertTrue(menu._enable_windows_vt())

    def test_tokenize_sections_and_quote_arg(self) -> None:
        self.assertEqual(menu._tokenize_sections("103"), ["103"])
        self.assertEqual(menu._tokenize_sections("s. 103 105"), ["103", "105"])
        self.assertEqual(menu._tokenize_sections("101, s. 103"), ["101", "103"])
        self.assertEqual(menu._tokenize_sections("101 103"), ["101", "103"])
        self.assertEqual(menu._tokenize_sections("101, 103"), ["101", "103"])
        self.assertEqual(menu._tokenize_sections("Art. 21"), ["21"])
        self.assertEqual(menu._tokenize_sections("Article 14, Art. 19, 21"), ["14", "19", "21"])
        self.assertEqual(menu._tokenize_sections("45-IA"), ["45-IA"])
        self.assertEqual(menu._tokenize_sections("s.103, s. 103"), ["103"])

        with mock.patch.object(menu.os, "name", "nt"):
            self.assertEqual(menu._quote_arg("BNS"), "BNS")
            self.assertEqual(menu._quote_arg("PART III"), '"PART III"')
            self.assertEqual(menu._quote_arg('a "b" c'), '"a \\"b\\" c"')
        with mock.patch.object(menu.os, "name", "posix"):
            self.assertEqual(menu._quote_arg("PART III"), "'PART III'")

    def test_input_contract_and_exit_semantics(self) -> None:
        # "bha", "b", "back" stay normal free text; blank / "/b" / "/back" / Ctrl+C -> _BACK; "/m" -> _MENU
        for word in ("b", "back", "bha"):
            with mock.patch("builtins.input", _make_inputs([word])):
                self.assertEqual(menu._prompt_required("Query"), word)
        for nav_back in ("", "/b", "/back", KeyboardInterrupt()):
            with mock.patch("builtins.input", _make_inputs([nav_back])), contextlib.redirect_stdout(io.StringIO()):
                self.assertIs(menu._prompt_required("Query"), menu._BACK)
        for nav_menu in ("/m", "/menu"):
            with mock.patch("builtins.input", _make_inputs([nav_menu])):
                self.assertIs(menu._prompt_required("Query"), menu._MENU)

        # Invalid choice re-prompts cleanly
        out = io.StringIO()
        with mock.patch("builtins.input", _make_inputs(["xyz", "2"])), contextlib.redirect_stdout(out):
            self.assertEqual(menu._prompt_choice("Pick", ["1", "2"]), "2")
        self.assertIn("Invalid choice", out.getvalue())

        # Ctrl+C and EOFError on main menu return 0 with Goodbye.
        for exc in (KeyboardInterrupt(), EOFError()):
            buf = io.StringIO()
            with (
                mock.patch("indian_legal.menu.info", return_value={"downloaded": False, "corpus_version": "v2.3.3", "counts": {}}),
                mock.patch("builtins.input", _make_inputs([exc])),
                contextlib.redirect_stdout(buf),
            ):
                self.assertEqual(menu.run_menu(), 0)
            self.assertIn("Goodbye.", buf.getvalue())

    def test_empty_cache_status_and_first_run_gate(self) -> None:
        # Guard 1: info() omits index_path and has_chunks when downloaded=False
        empty_info = {
            "downloaded": False,
            "corpus_version": "v2.3.3",
            "data_dir": "/tmp/empty/data/v2.3.3",
            "cache_root": "/tmp/empty",
            "index_ready": False,
            "total_size_mb": 0.0,
            "counts": {},
        }
        state = {"style": menu._Style(False), "glyphs": menu._ASCII_GLYPHS, "info": empty_info}

        # [9] Status on empty cache must not KeyError
        out = io.StringIO()
        with mock.patch("builtins.input", _make_inputs(["0"])), contextlib.redirect_stdout(out):
            res = menu._flow_status(state)
        self.assertEqual(res, "0")
        txt = out.getvalue()
        self.assertIn("Index path     : (none)", txt)
        self.assertIn("Has chunks     : unknown", txt)

        # First-run gate offers download and respects Back
        out2 = io.StringIO()
        with mock.patch("builtins.input", _make_inputs(["0"])), contextlib.redirect_stdout(out2):
            self.assertFalse(menu._ensure_corpus(state))
        self.assertIn("Corpus Not Downloaded Yet", out2.getvalue())

    def test_download_force_rebuilds_index_and_ctrl_c_caught(self) -> None:
        state = {
            "style": menu._Style(False),
            "glyphs": menu._ASCII_GLYPHS,
            "info": {"downloaded": True, "corpus_version": "v2.3.3", "counts": {}},
        }
        # Guard 4: [8][4] calls download(force=True) AND build_index(force=True)
        out = io.StringIO()
        with (
            mock.patch("builtins.input", _make_inputs(["4", ""])),
            mock.patch("indian_legal.menu.download", return_value=Path("/tmp/d")) as m_dl,
            mock.patch("indian_legal.menu.build_index", return_value=Path("/tmp/i.db")) as m_idx,
            mock.patch("indian_legal.menu.info", return_value=state["info"]),
            contextlib.redirect_stdout(out),
        ):
            menu._flow_download(state)
        m_dl.assert_called_once_with(force=True, progress=True)
        m_idx.assert_called_once_with(force=True, progress=True)

        # Ctrl+C mid-download caught cleanly
        out2 = io.StringIO()
        with (
            mock.patch("builtins.input", _make_inputs(["1", ""])),
            mock.patch("indian_legal.menu.download", side_effect=KeyboardInterrupt()),
            mock.patch("indian_legal.menu.info", return_value=state["info"]),
            contextlib.redirect_stdout(out2),
        ):
            menu._flow_download(state)
        self.assertIn("Download cancelled", out2.getvalue())

    def test_clear_cache_requires_exact_yes_and_handles_permission_error(self) -> None:
        state = {
            "style": menu._Style(False),
            "glyphs": menu._ASCII_GLYPHS,
            "info": {"downloaded": True, "corpus_version": "v2.3.3", "counts": {}},
        }
        for bad_confirm in ("y", "YES", "Yes", "no", ""):
            out = io.StringIO()
            with (
                mock.patch("builtins.input", _make_inputs(["4", bad_confirm, "", "0"])),
                mock.patch("indian_legal.menu.clear_cache") as m_clr,
                contextlib.redirect_stdout(out),
            ):
                menu._flow_status(state)
            m_clr.assert_not_called()
            self.assertIn("NOT deleted", out.getvalue())

        # Exact "yes" proceeds and handles PermissionError cleanly
        out2 = io.StringIO()
        with (
            mock.patch("builtins.input", _make_inputs(["4", "yes", "", "0"])),
            mock.patch("indian_legal.menu.clear_cache", side_effect=PermissionError("locked")),
            contextlib.redirect_stdout(out2),
        ):
            menu._flow_status(state)
        self.assertIn("File in use or permission denied", out2.getvalue())

    def test_pick_act_fast_path_fuzzy_retry_and_ambiguous(self) -> None:
        state = {"style": menu._Style(False), "glyphs": menu._ASCII_GLYPHS, "info": {"downloaded": True}}
        bns = {"act_id": "2023-45", "act_name": "Bharatiya Nyaya Sanhita, 2023", "status": "in_force"}
        ipc = {"act_id": "1860-45", "act_name": "Indian Penal Code, 1860", "status": "replaced"}

        # Fast-path
        with mock.patch("builtins.input", _make_inputs(["BNS"])), mock.patch("indian_legal.menu.get_act", return_value=bns):
            picked = menu._pick_act("Act", state)
            self.assertEqual(picked["act_id"], bns["act_id"])

        # Ambiguous -> pick [2]
        out = io.StringIO()
        with (
            mock.patch("builtins.input", _make_inputs(["code", "2"])),
            mock.patch("indian_legal.menu.get_act", side_effect=AmbiguousActError("code", [bns, ipc])),
            contextlib.redirect_stdout(out),
        ):
            self.assertEqual(menu._pick_act("Act", state), ipc)

        # Not found -> resolve -> retry -> pick [1]
        out2 = io.StringIO()
        with (
            mock.patch("builtins.input", _make_inputs(["nope", "zzz", "r", "bnsy", "1"])),
            mock.patch("indian_legal.menu.get_act", side_effect=ActNotFoundError("x")),
            mock.patch("indian_legal.menu.resolve_act", side_effect=[[], [{**bns, "score": 0.9}], [{**bns, "score": 0.9}]]),
            contextlib.redirect_stdout(out2),
        ):
            picked = menu._pick_act("Act", state)
            self.assertEqual(picked["act_id"], bns["act_id"])

    def test_unnumbered_chapter_not_selectable(self) -> None:
        # Guard 2: empty chapter_number displays as (unnumbered) and cannot call get_chapter(act_id, "")
        state = {"style": menu._Style(False), "glyphs": menu._ASCII_GLYPHS, "info": {"downloaded": True}}
        act = {"act_id": "TEST-1", "act_name": "Test Act", "status": "in_force"}
        fake_chapters = [
            {"act_id": "TEST-1", "chapter_number": "", "chapter_title": "Preliminary Notes", "section_count": 2},
            {"act_id": "TEST-1", "chapter_number": "I", "chapter_title": "Intro", "section_count": 1},
        ]
        fake_secs = [{
            "act_id": "TEST-1", "act_name": "Test Act", "year": 2020, "status": "in_force",
            "section_number": "1", "section_title": "Short title", "chapter_number": "I",
            "chapter_title": "Intro", "citation": "Test Act, s. 1", "text": "Text.",
        }]
        out = io.StringIO()
        with (
            mock.patch("builtins.input", _make_inputs(["1", "0", "0"])),
            mock.patch("indian_legal.menu.list_chapters", return_value=fake_chapters),
            mock.patch("indian_legal.menu.get_chapter", return_value=fake_secs) as m_gc,
            contextlib.redirect_stdout(out),
        ):
            menu._flow_chapters(state, preselected_act=act)
        self.assertIn("(unnumbered) Preliminary Notes", out.getvalue())
        m_gc.assert_called_once_with("TEST-1", "I", strict=True)

    def test_pagination_next_prev_and_export_overwrite_confirm(self) -> None:
        state = {"style": menu._Style(False), "glyphs": menu._ASCII_GLYPHS, "info": {"downloaded": True}}
        items = [{"n": i} for i in range(1, 25)]
        out = io.StringIO()
        with mock.patch("builtins.input", _make_inputs(["p", "n", "n", "n", "p", "0"])), contextlib.redirect_stdout(out):
            res = menu._paginate(
                items,
                lambda idx, item: f"{idx}. item {item['n']}",
                title="Demo",
                state=state,
                page_size=10,
                item_label="sections",
            )
        self.assertIs(res, menu._BACK)
        txt = out.getvalue()
        self.assertIn("Demo (1-10 of 24)", txt)
        self.assertIn("Demo (11-20 of 24)", txt)
        self.assertIn("Demo (21-24 of 24)", txt)
        self.assertIn("Already on the first page.", txt)
        self.assertIn("Already on the last page -- no more sections.", txt)
        self.assertNotIn("Invalid choice", txt)

        # Two-step export tests inside an isolated temporary cwd
        old_cwd = Path.cwd()
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            try:
                os.chdir(base)

                # 1. Overwrite decline keeps original file untouched (format Enter=.json)
                target = base / "keep.json"
                target.write_text('{"keep": true}', encoding="utf-8")
                out2 = io.StringIO()
                with mock.patch("builtins.input", _make_inputs(["", str(target), "n"])), contextlib.redirect_stdout(out2):
                    menu._export_prompt({"new": True}, state, default_ext=".json", example_name="keep")
                self.assertEqual(target.read_text(encoding="utf-8"), '{"keep": true}')
                self.assertIn("Export cancelled", out2.getvalue())

                # 2. Blank Enter uses default filename in cwd
                out3 = io.StringIO()
                with mock.patch("builtins.input", _make_inputs(["", ""])), contextlib.redirect_stdout(out3):
                    menu._export_prompt({"ok": 1}, state, default_ext=".json", example_name="demo_default")
                self.assertTrue((base / "demo_default.json").exists())

                # 3. Bare dot-extensions (.jsonl / .csv) rejected (never creates .jsonl.json)
                out4 = io.StringIO()
                with mock.patch("builtins.input", _make_inputs(["1", ".jsonl", ".csv", "good_name"])), contextlib.redirect_stdout(out4):
                    menu._export_prompt({"ok": 2}, state, default_ext=".json", example_name="x")
                self.assertIn("not just an extension", out4.getvalue())
                self.assertFalse((base / ".jsonl.json").exists())
                self.assertFalse((base / ".csv.json").exists())
                self.assertTrue((base / "good_name.json").exists())

                # 4. Explicit .csv does not double-append .csv.csv and prints Excel tip
                out5 = io.StringIO()
                with mock.patch("builtins.input", _make_inputs(["3", "foo.csv"])), contextlib.redirect_stdout(out5):
                    menu._export_prompt({"a": "line1\nline2"}, state, default_ext=".json", example_name="x")
                self.assertTrue((base / "foo.csv").exists())
                self.assertFalse((base / "foo.csv.csv").exists())
                self.assertIn("Wrap Text", out5.getvalue())

                # 5. Filenames containing dots preserve dots (bns.103 -> bns.103.csv)
                out6 = io.StringIO()
                with mock.patch("builtins.input", _make_inputs(["3", "bns.103"])), contextlib.redirect_stdout(out6):
                    menu._export_prompt({"a": 1}, state, default_ext=".json", example_name="x")
                self.assertTrue((base / "bns.103.csv").exists())
                self.assertFalse((base / "bns.csv").exists())

                # 6. Directory path saves example_name + ext inside that directory
                sub = base / "exports_dir"
                sub.mkdir()
                out7 = io.StringIO()
                with mock.patch("builtins.input", _make_inputs(["2", str(sub)])), contextlib.redirect_stdout(out7):
                    menu._export_prompt([{"a": 1}], state, default_ext=".json", example_name="dir_case")
                self.assertTrue((sub / "dir_case.jsonl").exists())
            finally:
                os.chdir(old_cwd)


@unittest.skipUnless(LOCAL_CORPUS_DIR.is_dir(), "Local unified_corpus/ not present")
class TestMenuIntegration(unittest.TestCase):
    """End-to-end smoke tests across all 9 flows against local unified_corpus/."""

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

    def _state(self) -> dict:
        return {
            "style": menu._Style(False),
            "glyphs": menu._ASCII_GLYPHS,
            "info": il.info(),
        }

    def test_all_6_criminal_directions_and_flows(self) -> None:
        state = self._state()
        self.assertEqual(len(menu._CRIMINAL_DIRECTIONS), 6)
        valid_dirs = {d[1] for d in menu._CRIMINAL_DIRECTIONS}
        self.assertEqual(valid_dirs, set(il.VALID_DIRECTIONS))

        # [1] Search with invalid year range warning, then valid search
        out = io.StringIO()
        with mock.patch("builtins.input", _make_inputs(["murder", "BNS", "n", "2026", "2020", ""])), contextlib.redirect_stdout(out):
            menu._flow_search(state)
        self.assertIn("Invalid year range", out.getvalue())

        out = io.StringIO()
        with mock.patch("builtins.input", _make_inputs(["murder", "BNS", "y", "2020", "2026", "5", "0"])), contextlib.redirect_stdout(out):
            menu._flow_search(state)
        self.assertIn("Search results for 'murder'", out.getvalue())

        # [2] Read sections with "101, s. 103" and hyphen-ignored "45IA, 45IB" in RBI Act
        out = io.StringIO()
        with mock.patch("builtins.input", _make_inputs(["BNS", "101, s. 103", "0"])), contextlib.redirect_stdout(out):
            menu._flow_read_sections(state)
        self.assertIn("103", out.getvalue())

        out = io.StringIO()
        with mock.patch("builtins.input", _make_inputs(["1934-2", "45IA, 45IB", "0"])), contextlib.redirect_stdout(out):
            menu._flow_read_sections(state)
        self.assertIn("45-IA", out.getvalue())
        self.assertNotIn("Note: not found in 1934-2", out.getvalue())

        # [3] Browse chapters (COI uses Art. prefix)
        out = io.StringIO()
        with mock.patch("builtins.input", _make_inputs(["COI", "3", "0", "0"])), contextlib.redirect_stdout(out):
            menu._flow_chapters(state)
        self.assertIn("Art.", out.getvalue())

        # [4] Compare ipc_to_bns 302
        out = io.StringIO()
        with mock.patch("builtins.input", _make_inputs(["1", "302", "0"])), contextlib.redirect_stdout(out):
            menu._flow_compare(state)
        self.assertIn("SOURCE:", out.getvalue())
        self.assertIn("TARGET:", out.getvalue())

        # [5] Browse spent Acts -> open action menu -> back -> back, plus [0] back in status picker
        out = io.StringIO()
        with mock.patch("builtins.input", _make_inputs(["2", "5", "1", "0", "0"])), contextlib.redirect_stdout(out):
            menu._flow_acts(state)
        self.assertIn("spent", out.getvalue())

        out = io.StringIO()
        with mock.patch("builtins.input", _make_inputs(["2", "0"])), contextlib.redirect_stdout(out):
            res = menu._flow_acts(state)
        self.assertIs(res, menu._BACK)
        self.assertIn("[0] back", out.getvalue())

        # [6] Lineage IPC -> drill into [1] (BNS) -> back
        out = io.StringIO()
        with mock.patch("builtins.input", _make_inputs(["IPC", "1", "0"])), contextlib.redirect_stdout(out):
            menu._flow_lineage(state)
        self.assertIn("2023-45", out.getvalue())

        # [7] Footnotes IPC (offline from unified_corpus/acts/) shows page-keyed note
        out = io.StringIO()
        with mock.patch("builtins.input", _make_inputs(["IPC", "2", "0"])), contextlib.redirect_stdout(out):
            menu._flow_supplementary(state)
        self.assertIn("page-keyed", out.getvalue())

        # [9] Status on loaded corpus shows Local cache vs Custom / Kaggle folder
        out = io.StringIO()
        with mock.patch("builtins.input", _make_inputs(["0"])), contextlib.redirect_stdout(out):
            menu._flow_status(state)
        self.assertIn("Custom / Kaggle folder", out.getvalue())
        self.assertIn("Has chunks     : True", out.getvalue())


if __name__ == "__main__":
    unittest.main()
