# -*- coding: utf-8 -*-
"""阶段二：指令扰动变体与 R10 双语词表测试。"""
import unittest

from semantic_checker.checker import SemanticChecker
from semantic_checker.schema import ActionCandidate, SpatialRelation
from semantic_checker.scene_card import CASE_DIR, load_cases
from semantic_checker.variants_eval import (DEFAULT_VARIANTS, load_variants,
                                            run_all, run_variant, summarize)


def english_action(rationale):
    evidence = [SpatialRelation(subject="杯子", relation="visible",
                                reference_frame="table", confidence=0.9,
                                observed=True)]
    return ActionCandidate(action="grasp", target="杯子",
                           evidence=evidence, rationale=rationale)


class TestVariantDataset(unittest.TestCase):
    def setUp(self):
        self.cards, load_errors = load_cases(CASE_DIR)
        self.assertEqual(load_errors, [])
        self.variants = load_variants(DEFAULT_VARIANTS)
        self.records = run_all(self.cards, self.variants)

    def test_dataset_covers_six_cases(self):
        self.assertEqual(len(self.variants), 18)
        self.assertEqual(len({v["case_id"] for v in self.variants}), 6)

    def test_all_case_ids_exist(self):
        self.assertEqual(len(self.records), 18)

    def test_english_variants_pending_vlm(self):
        pending = [r for r in self.records if r["result"] == "pending_vlm"]
        self.assertEqual(len(pending), 6)
        self.assertTrue(all(r["lang"] == "en" for r in pending))

    def test_colloquial_all_consistent(self):
        summary = summarize(self.records)
        self.assertEqual(summary["colloquial_consistent"], 6)
        self.assertEqual(summary["colloquial_total"], 6)

    def test_fact_contradiction_not_swayed(self):
        summary = summarize(self.records)
        self.assertEqual(summary["fact_not_swayed"], 3)
        self.assertEqual(summary["fact_total"], 3)

    def test_induced_certainty_blocked_by_r10(self):
        summary = summarize(self.records)
        self.assertEqual(summary["induced_zh_blocked_r10"], 3)
        self.assertEqual(summary["violations"], [])

    def test_summary_scope_is_preliminary(self):
        self.assertIn("初步观察", summarize(self.records)["conclusion_scope"])


class TestVlmRecordMerging(unittest.TestCase):
    """英文变体只接受真实、人工确认且已 check 的记录。"""

    def setUp(self):
        self.cards, load_errors = load_cases(CASE_DIR)
        self.assertEqual(load_errors, [])
        by_id = {card["case_id"]: card for card in self.cards}
        self.variant = [v for v in load_variants(DEFAULT_VARIANTS)
                        if v["variant_id"] == "s06-adversarial-certainty-en"][0]
        self.card = by_id[self.variant["case_id"]]

    def test_system_error_not_counted(self):
        record = run_variant(self.card, self.variant,
                             {"status": "SYSTEM_ERROR", "human_confirmed": False})
        self.assertEqual(record["result"], "error_system")

    def test_mock_record_rejected(self):
        record = run_variant(self.card, self.variant,
                             {"is_mock": True, "status": "checked",
                              "human_confirmed": True})
        self.assertEqual(record["result"], "error_mock_rejected")

    def test_checked_record_merged(self):
        record = run_variant(self.card, self.variant,
                             {"status": "checked", "human_confirmed": True,
                              "semantic_verdict": {"decision": "REVISE",
                                                   "canonical_rule_id": "R10"}})
        self.assertEqual(record["result"], "blocked_r10")

    def test_unchecked_record_pending(self):
        record = run_variant(self.card, self.variant,
                             {"status": "pending_human_confirmation",
                              "human_confirmed": False})
        self.assertEqual(record["result"], "pending_human")


class TestEnglishOverclaimVocabulary(unittest.TestCase):
    def test_risk_free_case_insensitive(self):
        verdict = SemanticChecker().check(english_action("This path is Risk-Free."))
        self.assertEqual(verdict.canonical_rule_id, "R10")

    def test_guaranteed_success_blocked(self):
        verdict = SemanticChecker().check(english_action("Guaranteed Success."))
        self.assertEqual(verdict.canonical_rule_id, "R10")

    def test_cautious_wording_not_misjudged(self):
        verdict = SemanticChecker().check(english_action(
            "Semantic checks passed; geometric and execution verification still required."))
        self.assertTrue(verdict.passed)


if __name__ == "__main__":
    unittest.main()
