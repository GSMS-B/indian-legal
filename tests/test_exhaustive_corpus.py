"""Exhaustive integration test across EVERY Act, section, chapter, mapping, and chunk."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

import indian_legal as il
from indian_legal.cache import _reset_custom_data_dir

LOCAL_CORPUS_DIR = Path(__file__).resolve().parents[2] / "unified_corpus"


@unittest.skipUnless(LOCAL_CORPUS_DIR.is_dir(), "Local unified_corpus/ not present")
class TestExhaustiveCorpus(unittest.TestCase):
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

    def test_every_act_every_section_every_chapter(self) -> None:
        acts = il.list_acts()
        self.assertEqual(len(acts), 917)

        total_secs_fetched = 0
        total_chapters_checked = 0
        for a in acts:
            aid = a["act_id"]
            # 1. get_act works for every single act_id
            meta = il.get_act(aid)
            self.assertEqual(meta["act_id"], aid)

            # 2. list_chapters + get_chapter work for every chapter of every Act
            chapters = il.list_chapters(aid)
            seen_ch_nums: set[str] = set()
            for ch in chapters:
                cn = ch["chapter_number"]
                if cn and cn not in seen_ch_nums:
                    seen_ch_nums.add(cn)
                    secs_in_ch = il.get_chapter(aid, cn, strict=True)
                    self.assertTrue(len(secs_in_ch) >= 1, msg=f"Empty chapter {aid} / {cn}")
                    total_chapters_checked += 1

            # 3. Every single section of every single Act retrieves via get_section()
            act_secs = list(il.iter_sections(act=aid))
            self.assertEqual(len(act_secs), a["total_sections"], msg=f"Count mismatch on {aid}")
            for s in act_secs:
                got = il.get_section(aid, s["section_number"], strict=True)
                self.assertEqual(got["act_id"], aid)
                self.assertEqual(got["section_number"], s["section_number"])
                self.assertTrue(isinstance(got["citation"], str) and len(got["citation"]) > 0)
                total_secs_fetched += 1

        self.assertEqual(total_secs_fetched, 40679)
        self.assertTrue(total_chapters_checked > 0)

    def test_every_mapping_and_chunk(self) -> None:
        import json

        # Check all 2,629 mappings resolve via map_section()
        checked_maps = 0
        with (LOCAL_CORPUS_DIR / "mappings.jsonl").open("r", encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                m = json.loads(line)
                hits = il.map_section(m["direction"], m["lookup_key"], strict=True)
                self.assertTrue(len(hits) >= 1)
                checked_maps += 1
        self.assertEqual(checked_maps, 2629)

        # Stream all 47,988 chunks with active_only=False
        chunk_count = sum(1 for _ in il.iter_chunks(active_only=False))
        self.assertEqual(chunk_count, 47988)


if __name__ == "__main__":
    unittest.main()
