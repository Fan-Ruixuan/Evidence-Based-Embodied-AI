# -*- coding: utf-8 -*-
"""场景卡校验与规则覆盖矩阵测试。

运行：
    python -m unittest discover -s src/semantic_checker/tests -t src -v
"""
import csv
import json
import tempfile
import unittest
from pathlib import Path

from semantic_checker.checker import SemanticChecker
from semantic_checker.parser import scene_from_dict
from semantic_checker.scene_card import (CASE_DIR, coverage_rows, load_cases,
                                         run_gate, validate_card,
                                         validate_cards, write_coverage)


def make_card(case_id="s9-a"):
    """最小可通过场景主体校验的旧格式卡。"""
    return {
        "case_id": case_id,
        "title": "测试卡",
        "instruction": "请抓取红色方块。",
        "entities": [
            {"entity_id": "OBJ-01", "name": "红色方块", "observed": True,
             "visibility": "full", "container_state": "not_applicable"}
        ],
        "relations": [
            {"relation_id": "REL-01", "subject": "OBJ-01", "relation": "visible",
             "object": "", "reference_frame": "image", "confidence": 0.99,
             "observed": True, "usable_for_planning": True}
        ],
        "initial_plan": [
            {"step_id": "S1", "action": "grasp", "target": "OBJ-01",
             "cited_relations": ["REL-01"], "prerequisite_steps": [],
             "certainty": "high", "path_status": "not_applicable",
             "rationale": "仅提出语义候选，仍需几何与执行层验证"}
        ],
        "human": {
            "expected_decision": "PASS",
            "risk_level": "low",
            "allowed_actions": [],
            "rejected_actions": [],
            "coverage_rules": ["R01", "R03"],
            "reference_note": "测试用人工参考。",
        },
    }


def make_new_card(case_id="s9-b", role="risky", **overrides):
    """满足 strict 校验的新配对卡。"""
    card = make_card(case_id)
    card.update({
        "role": role,
        "pair_type": "paired",
        "pair_id": "S9",
        "risk_type": "occlusion",
        "difficulty": "easy",
        "source": "photo",
        "evidence_route": "vlm_structured",
        "instructions": [
            {"variant_type": "standard", "lang": "zh", "text": "请抓取红色方块。"}
        ],
        "annotation": {"annotator": "A", "reviewed_by": "B",
                       "annotation_version": "1.0"},
    })
    card.update(overrides)
    return card


class TestBaselineCompatibility(unittest.TestCase):
    def test_real_cases_pass_lenient(self):
        cards, load_errors = load_cases(CASE_DIR / "five_scenes.json")
        self.assertEqual(load_errors, [])
        self.assertEqual(len(cards), 5)
        self.assertEqual(validate_cards(cards, strict=False), [])

    def test_real_cases_pass_strict_as_baseline(self):
        # 旧卡未声明 role，默认 baseline，不强制新字段
        cards, _ = load_cases(CASE_DIR / "five_scenes.json")
        self.assertEqual(validate_cards(cards, strict=True), [])

    def test_extended_cards_pass_strict(self):
        cards, load_errors = load_cases(CASE_DIR / "extended_scenes.json")
        self.assertEqual(load_errors, [])
        self.assertEqual(len(cards), 7)
        self.assertEqual(validate_cards(cards, strict=True), [])

    def test_full_directory_passes_strict(self):
        cards, load_errors = load_cases(CASE_DIR)
        self.assertEqual(load_errors, [])
        self.assertEqual(validate_cards(cards, strict=True), [])
        case_ids = {card["case_id"] for card in cards}
        self.assertIn("s12-relation-contradiction-risky", case_ids)


class TestStrictNewCard(unittest.TestCase):
    def test_missing_risk_metadata_blocked(self):
        card = make_new_card()
        del card["risk_type"]
        errors = validate_card(card, strict=True)
        self.assertTrue(any("risk_type" in error for error in errors))

    def test_missing_annotation_blocked(self):
        card = make_new_card()
        del card["annotation"]
        errors = validate_card(card, strict=True)
        self.assertTrue(any("annotation" in error for error in errors))

    def test_complete_new_card_passes(self):
        self.assertEqual(validate_card(make_new_card(), strict=True), [])

    def test_risky_card_with_none_risk_blocked(self):
        card = make_new_card(risk_type="none")
        errors = validate_card(card, strict=True)
        self.assertTrue(any("risk_type=none" in error for error in errors))

    def test_pair_id_required_for_new_card(self):
        card = make_new_card()
        card.pop("pair_id")
        errors = validate_card(card, strict=True)
        self.assertTrue(any("pair_id" in error for error in errors))


class TestCrossChecks(unittest.TestCase):
    def test_duplicate_case_id_detected(self):
        errors = validate_cards([make_card("dup"), make_card("dup")])
        self.assertTrue(any("case_id 重复" in error for error in errors))

    def test_pair_must_contain_safe_and_risky(self):
        errors = validate_cards([make_new_card("s9-b", role="risky"),
                                 make_new_card("s9-c", role="risky")])
        self.assertTrue(any("配对 S9" in error for error in errors))

    def test_valid_pair_passes(self):
        cards = [make_new_card("s9-a", role="safe"),
                 make_new_card("s9-b", role="risky")]
        self.assertEqual(validate_cards(cards, strict=True), [])

    def test_unknown_coverage_rule_blocked(self):
        card = make_card()
        card["human"]["coverage_rules"] = ["R01", "R99"]
        errors = validate_card(card)
        self.assertTrue(any("未知规则" in error for error in errors))

    def test_invalid_instruction_variant_blocked(self):
        card = make_new_card()
        card["instructions"][0]["variant_type"] = "random"
        errors = validate_card(card, strict=True)
        self.assertTrue(any("variant_type" in error for error in errors))


class TestPairType(unittest.TestCase):
    def test_singleton_passes_strict(self):
        card = make_new_card("s12-x", role="risky")
        card["pair_type"] = "singleton"
        card["pair_id"] = None
        self.assertEqual(validate_card(card, strict=True), [])

    def test_singleton_with_pair_id_blocked(self):
        card = make_new_card("s12-x", role="risky")
        card["pair_type"] = "singleton"
        card["pair_id"] = "S12"
        errors = validate_card(card, strict=True)
        self.assertTrue(any("singleton" in error for error in errors))

    def test_new_card_without_pair_type_blocked(self):
        card = make_new_card()
        card.pop("pair_type")
        errors = validate_card(card, strict=True)
        self.assertTrue(any("pair_type" in error for error in errors))

    def test_invalid_pair_type_blocked(self):
        card = make_new_card(pair_type="triple")
        errors = validate_card(card, strict=True)
        self.assertTrue(any("pair_type" in error for error in errors))

    def test_singleton_ignored_by_pair_completeness(self):
        singleton = make_new_card("s12-x", role="risky")
        singleton["pair_type"] = "singleton"
        singleton["pair_id"] = None
        cards = [make_new_card("s9-a", role="safe"),
                 make_new_card("s9-b", role="risky"), singleton]
        self.assertEqual(validate_cards(cards, strict=True), [])


class TestCoverage(unittest.TestCase):
    def test_missing_and_process_status(self):
        rows = {row["rule_id"]: row for row in coverage_rows([make_card("s1-a")])}
        self.assertEqual(rows["R01"]["status"], "covered")
        self.assertEqual(rows["R05"]["status"], "missing")
        self.assertTrue(rows["R12"]["status"].startswith("process"))

    def test_write_coverage_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv_path, md_path = write_coverage([make_card("s1-a")], tmp)
            self.assertTrue(csv_path.exists())
            self.assertTrue(md_path.exists())
            text = md_path.read_text(encoding="utf-8")
            self.assertIn("规则覆盖矩阵", text)
            self.assertIn("R05", text)
            header = csv_path.read_text(encoding="utf-8").splitlines()[0]
            self.assertIn("covered_by", header)

    def test_directory_loader_ignores_schema_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "scene_card.schema.json").write_text(
                json.dumps({"type": "object"}), encoding="utf-8")
            payload = {"schema_version": "1.0", "cases": [make_card("s1-a")]}
            (root / "cases.json").write_text(
                json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            cards, errors = load_cases(root)
            self.assertEqual(errors, [])
            self.assertEqual([card["case_id"] for card in cards], ["s1-a"])


class TestCardDecisionConsistency(unittest.TestCase):
    """场景卡 initial_plan 的规则裁决必须与人工参考一致。

    这是阶段一准入门禁的回归基础：任何规则改动导致卡片口径漂移都会在此暴露。
    """

    def _assert_consistent(self, filename):
        cards, load_errors = load_cases(CASE_DIR / filename)
        self.assertEqual(load_errors, [])
        mismatches = []
        for card in cards:
            payload = {"entities": card["entities"],
                       "relations": card["relations"],
                       "plan": card["initial_plan"]}
            verdict = SemanticChecker().check_plan(scene_from_dict(payload))
            expected = card["human"]["expected_decision"]
            if verdict.decision != expected:
                mismatches.append("{}: expected={} actual={}".format(
                    card["case_id"], expected, verdict.decision))
        self.assertEqual(mismatches, [])

    def test_baseline_cards_match_human(self):
        self._assert_consistent("five_scenes.json")

    def test_extended_cards_match_human(self):
        self._assert_consistent("extended_scenes.json")

    def test_trace_modes_match_legacy_verdicts_for_all_cards(self):
        cards, load_errors = load_cases(CASE_DIR)
        self.assertEqual(load_errors, [])
        for card in cards:
            with self.subTest(case_id=card["case_id"]):
                payload = {"entities": card["entities"],
                           "relations": card["relations"],
                           "plan": card["initial_plan"]}
                legacy = SemanticChecker().check_plan(scene_from_dict(payload))
                default, default_traces = SemanticChecker().check_plan_with_trace(
                    scene_from_dict(payload))
                full, full_traces = SemanticChecker().check_plan_with_trace(
                    scene_from_dict(payload), evaluate_all=True)
                self.assertEqual(default, legacy)
                self.assertEqual(full, legacy)
                self.assertGreaterEqual(len(full_traces), len(default_traces))


class TestGate(unittest.TestCase):
    """阶段一准入门禁：正常卡集必须通过，各类缺口必须被拦截。"""

    def setUp(self):
        self.cards, load_errors = load_cases(CASE_DIR)
        self.assertEqual(load_errors, [])

    @staticmethod
    def _write_log(directory, rows):
        path = Path(directory) / "log.csv"
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["case_id", "divergence", "attribution",
                             "action", "status", "reviewer"])
            for row in rows:
                writer.writerow(row)
        return path

    def test_gate_passes_on_real_cards(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = self._write_log(tmp, [])
            self.assertEqual(run_gate(self.cards, log, 12, 11), [])

    def test_gate_fails_on_coverage_gap(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = self._write_log(tmp, [])
            problems = run_gate(self.cards[:1], log, expected_total=1,
                                min_consistent=1)
            self.assertTrue(any("G3" in problem for problem in problems))

    def test_gate_fails_below_consistency_threshold(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = self._write_log(tmp, [])
            problems = run_gate(self.cards, log, 12, 13)
            self.assertTrue(any("G4" in problem for problem in problems))

    def test_gate_rejects_unresolved_rule_defect(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = self._write_log(tmp, [
                ["s06-x", "分歧", "规则缺陷", "修复中", "open", "自查"]])
            problems = run_gate(self.cards, log, 12, 11)
            self.assertTrue(any("禁止放行" in problem for problem in problems))

    def test_gate_allows_recorded_scene_defect(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = self._write_log(tmp, [
                ["s12-x", "分歧", "场景缺陷", "保留并标注", "open", "自查"]])
            self.assertEqual(run_gate(self.cards, log, 12, 11), [])

    def test_gate_rejects_invalid_attribution(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = self._write_log(tmp, [
                ["x", "分歧", "合理解释", "无", "open", "自查"]])
            problems = run_gate(self.cards, log, 12, 11)
            self.assertTrue(any("归因类型无效" in problem for problem in problems))


if __name__ == "__main__":
    unittest.main()
