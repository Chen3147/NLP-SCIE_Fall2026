import hashlib
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from lecture_concepts import LectureConcepts
from lecture_corrections import apply_corrections
from retrieval import PRIMARY_LIMIT, Retriever
from sources import PROJECT, compact


class LectureConceptTests(unittest.TestCase):
    def setUp(self):
        catalog = json.loads((PROJECT / "lecture_concepts.json").read_text(encoding="utf-8"))
        self.catalog = catalog
        self.retriever = Retriever.__new__(Retriever)
        self.retriever.by_id = {
            chunk_id: {"id": chunk_id, "quote": chunk_id}
            for node in catalog["nodes"] for group in node["evidence"].values() for chunk_id in group
        }
        for link in catalog["links"]:
            for chunk_id in link["evidence"].values():
                self.retriever.by_id[chunk_id] = {"id": chunk_id, "quote": chunk_id}
        self.retriever.concepts = LectureConcepts(self.retriever.by_id)
        self.primary = [{"id": str(i), "quote": str(i)} for i in range(PRIMARY_LIMIT)]

    def test_photo_inventory_and_catalog(self):
        review = json.loads((PROJECT / "ppt_review.json").read_text(encoding="utf-8"))
        self.assertEqual([p["photo"] for p in review["photos"]], list(range(732, 776)))
        photo_nodes = {id for p in review["photos"] for id in p["concepts"]}
        recorded = set()
        aliases = {}
        for node in self.catalog["nodes"]:
            id = node["id"]
            self.assertNotIn(id, recorded)
            recorded.add(id)
            self.assertTrue(id in photo_nodes or set(node.get("enables", [])) & photo_nodes)
            for name in (node["name"], *node["aliases"]):
                alias = compact(name)
                self.assertEqual(aliases.setdefault(alias, id), id)
        self.assertLessEqual(photo_nodes, recorded)
        legacy = json.loads((PROJECT / "concept_links.json").read_text(encoding="utf-8"))
        self.assertTrue(all(link in self.catalog["links"] for link in legacy))

    def test_definition_and_conditions_are_reserved_in_budget(self):
        selected = self.retriever.cover_concept_links("请说明少数载流子寿命", self.primary)
        ids = {chunk["id"] for chunk in selected}
        self.assertEqual(len(selected), PRIMARY_LIMIT)
        self.assertLessEqual({"lecture-3:5:1", "lecture-3:6:1"}, ids)

    def test_bridge_is_reserved_alongside_both_concepts(self):
        selected = self.retriever.cover_concept_links("陷阱效应怎样改变光电导弛豫？", self.primary)
        ids = {chunk["id"] for chunk in selected}
        self.assertEqual(len(selected), PRIMARY_LIMIT)
        self.assertLessEqual({"lecture-3:44:1", "lecture-3:49:1", "lecture-5:22:1"}, ids)

    def test_overlapping_alias_keeps_specific_concept(self):
        self.assertEqual(self.retriever.concepts.match("怎么估计杂质光电导？"), ["impurity-photoconductivity"])
        self.assertEqual(self.retriever.concepts.match("准费米能级是什么？"), ["quasi-fermi"])

    def test_unrelated_question_keeps_ranking(self):
        self.assertEqual(self.retriever.cover_concept_links("实验室何时开放？", self.primary), self.primary)


class LectureCorrectionTests(unittest.TestCase):
    def test_correction_retains_source_and_checks_exact_slice(self):
        raw = "乱码公式"
        chunk = {"id": "lecture-2:57:1", "section": "电阻率", "quote": raw, "text": raw, "page": 57}
        revision = {"chunk": chunk["id"], "original_sha256": hashlib.sha256(raw.encode()).hexdigest(),
                    "text": "ρ = 1/σ", "review": "复核分子"}

        class Tokenizer:
            def encode(self, value, *, verbose):
                return list(value)

        with TemporaryDirectory() as directory:
            corrections = Path(directory) / "corrections.json"
            corrections.write_text(json.dumps([revision]), encoding="utf-8")
            with patch("lecture_corrections.CORRECTIONS", corrections):
                apply_corrections([chunk], Tokenizer(), 512)
                self.assertEqual(chunk["text"], "电阻率\nρ = 1/σ")
                self.assertEqual(chunk["quote"], raw)
                self.assertEqual(chunk["page"], 57)
                with self.assertRaisesRegex(ValueError, "原文已变更"):
                    apply_corrections([{**chunk, "quote": "更新后原文"}], Tokenizer(), 512)


if __name__ == "__main__":
    unittest.main()
