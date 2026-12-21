import json
import unittest

from retrieval import PRIMARY_LIMIT, Retriever
from sources import PROJECT, compact, load_textbook_concepts


class ConceptLinkTests(unittest.TestCase):
    def setUp(self):
        self.retriever = Retriever.__new__(Retriever)
        self.retriever.concept_links = json.loads((PROJECT / "concept_links.json").read_text(encoding="utf-8"))
        self.retriever.concept_aliases = {
            item["id"]: tuple(compact(term) for term in (item["name"], *item["aliases"]))
            for item in load_textbook_concepts()
        }
        self.definition = {"id": "lecture-1:23:1", "quote": "价带顶、导带底和禁带宽度"}
        self.threshold = {"id": "lecture-5:3:1", "quote": "本征吸收要求光子能量达到禁带宽度"}
        self.retriever.by_id = {chunk["id"]: chunk for chunk in (self.definition, self.threshold)}
        self.primary = [self.threshold, *({"id": str(i), "quote": str(i)} for i in range(PRIMARY_LIMIT - 1))]

    def test_aliases_supply_missing_definition_within_budget(self):
        result = self.retriever.cover_concept_links("带隙为什么决定吸收边？", self.primary)
        self.assertEqual(result, [*self.primary[:-1], self.definition])
        self.assertEqual(len(result), PRIMARY_LIMIT)

    def test_no_duplicate_or_reordering_when_already_covered(self):
        primary = [self.definition, *self.primary[:-1]]
        self.assertEqual(self.retriever.cover_concept_links("禁带宽度与本征吸收有什么关系？", primary), primary)

    def test_single_concept_keeps_existing_ranking(self):
        self.assertEqual(self.retriever.cover_concept_links("什么是禁带宽度？", self.primary), self.primary)

    def test_missing_anchor_never_turns_into_generated_evidence(self):
        del self.retriever.by_id[self.definition["id"]]
        self.assertEqual(self.retriever.cover_concept_links("带隙为什么决定吸收边？", self.primary), self.primary)


if __name__ == "__main__":
    unittest.main()
