"""Unit & edge-case tests for indian-legal v1.0.1 (unittest & pytest compatible)."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

import indian_legal as il
from indian_legal.aliases import ACT_ALIASES
from indian_legal.cache import _reset_custom_data_dir
from indian_legal.normalize import escape_fts_query, parse_act_references

LOCAL_CORPUS_DIR = Path(__file__).resolve().parents[2] / "unified_corpus"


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
        self.assertEqual(il.__version__, "1.0.1")
        info = il.info()
        self.assertTrue(info["downloaded"])
        self.assertTrue(info["index_ready"])
        self.assertEqual(info["counts"]["acts"], 917)
        self.assertEqual(info["counts"]["sections"], 40679)
        rep = il.verify()
        self.assertTrue(rep["ok"], msg=f"verify errors: {rep['errors']}")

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
        res_typo = il.resolve_act("Compnies Act", top_k=5)
        self.assertTrue(any(r["act_id"] == "2013-18" for r in res_typo))
        self.assertEqual(il.resolve_act(""), [])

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
        with self.assertRaises(il.SectionNotFoundError):
            il.get_sections("BNS", [103, 999999], strict=True)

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
