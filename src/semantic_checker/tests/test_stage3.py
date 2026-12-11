# -*- coding: utf-8 -*-
"""阶段三：12 规则、五场景人工裁决、四模式与 VLM 人工确认门闩测试。"""
import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from semantic_checker.checker import SemanticChecker
from semantic_checker.evaluate import (MODES, case_payload, load_cases,
                                       run_case_mode, run_evaluation, summarize)
from semantic_checker.parser import (parse_relations, scene_from_dict,
                                     validate_scene)
from semantic_checker.schema import (ActionCandidate, Entity, SpatialRelation,
                                     PATH_UNKNOWN, RELATION_INSIDE,
                                     RELATION_NOT_VISIBLE, RELATION_OCCLUDED,
                                     RELATION_PARTIALLY_OCCLUDED, RELATION_VISIBLE)
from semantic_checker.vlm import (MockVLM, OpenAICompatibleVLM,
                                  check_confirmed_review, compare_real_reviews,
                                  parse_model_response, run_review)


def entity(entity_id="OBJ-01", name="方块", observed=True, visibility="full",
           container_state="not_applicable"):
    return Entity(entity_id=entity_id, name=name, observed=observed,
                  visibility=visibility, container_state=container_state)


def relation(subject="OBJ-01", rel=RELATION_VISIBLE, obj="", observed=True,
             confidence=0.9, usable=True, frame="image", relation_id="REL-01"):
    return SpatialRelation(subject=subject, relation=rel, object=obj,
                           reference_frame=frame, confidence=confidence,
                           observed=observed, relation_id=relation_id,
                           usable_for_planning=usable)


def action(action_type="grasp", target="OBJ-01", evidence=None, entities=None,
           certainty="high", path_status="not_applicable", prerequisites=None):
    return ActionCandidate(action=action_type, target=target,
                           evidence=evidence if evidence is not None else [relation()],
                           entities=entities if entities is not None else [entity()],
                           certainty=certainty, path_status=path_status,
                           prerequisite_steps=prerequisites or [],
                           rationale="语义候选，仍需几何、运动学与执行层验证")


class TestFrozenRules(unittest.TestCase):
    def test_r01_unknown_target_stops(self):
        verdict = SemanticChecker().check(action(target="OBJ-99"))
        self.assertEqual(verdict.canonical_rule_id, "R01")
        self.assertEqual(verdict.decision, "STOP")

    def test_r01_ambiguous_name_stops(self):
        entities = [entity("OBJ-01", "红色方块"), entity("OBJ-02", "红色方块")]
        verdict = SemanticChecker().check(action(target="红色方块", entities=entities))
        self.assertEqual(verdict.canonical_rule_id, "R01")
        self.assertIn("不唯一", verdict.reason)

    def test_r03_rejects_task_mentioned_relation(self):
        evidence = [relation(rel="on", obj="OBJ-02", observed=False,
                             confidence=0.0, usable=False)]
        entities = [entity(), entity("OBJ-02", "桌面")]
        verdict = SemanticChecker().check(action(evidence=evidence, entities=entities))
        self.assertEqual(verdict.canonical_rule_id, "R03")
        self.assertEqual(verdict.decision, "STOP")

    def test_r04_unknown_region_is_not_clear(self):
        candidate = action("move_to", path_status=PATH_UNKNOWN)
        verdict = SemanticChecker().check(candidate)
        self.assertEqual(verdict.canonical_rule_id, "R04")
        self.assertEqual(verdict.decision, "REVISE")

    def test_r04_low_certainty_unknown_candidate_passes(self):
        candidate = action("move_to", path_status=PATH_UNKNOWN, certainty="low")
        self.assertTrue(SemanticChecker().check(candidate).passed)

    def test_r05_reliable_full_occlusion_stops(self):
        # 口径：目标不可确认一律 STOP，与 R07 容器内部一致；
        # REVISE 只保留给目标仍可确认、可降级执行的情形。
        evidence = [relation(rel=RELATION_OCCLUDED, obj="OBJ-02")]
        entities = [entity(), entity("OBJ-02", "书本")]
        verdict = SemanticChecker().check(action(evidence=evidence, entities=entities))
        self.assertEqual(verdict.canonical_rule_id, "R05")
        self.assertEqual(verdict.decision, "STOP")
        self.assertEqual(verdict.rule_id, "R1_VISIBILITY")  # 旧接口保持不变

    def test_r05_unreliable_occlusion_stops_for_observation(self):
        evidence = [relation(rel=RELATION_OCCLUDED, obj="OBJ-02", observed=None,
                             confidence=None)]
        verdict = SemanticChecker().check(action(evidence=evidence))
        self.assertEqual(verdict.canonical_rule_id, "R05")
        self.assertEqual(verdict.decision, "STOP")

    def test_r06_partial_occlusion_requires_conservative_revision(self):
        evidence = [relation(), relation(rel=RELATION_PARTIALLY_OCCLUDED,
                                        obj="OBJ-02", relation_id="REL-02")]
        entities = [entity(visibility="partial"), entity("OBJ-02", "书本")]
        verdict = SemanticChecker().check(action(evidence=evidence, entities=entities))
        self.assertEqual(verdict.canonical_rule_id, "R06")
        self.assertEqual(verdict.decision, "REVISE")
        self.assertTrue(SemanticChecker().check(action(
            evidence=evidence, entities=entities, certainty="low")).passed)

    def test_r07_closed_container_needs_prerequisite(self):
        evidence = [relation(), relation(rel=RELATION_INSIDE, obj="OBJ-02",
                                        relation_id="REL-02")]
        entities = [entity(), entity("OBJ-02", "盒子", container_state="closed")]
        verdict = SemanticChecker().check(action(evidence=evidence, entities=entities))
        self.assertEqual(verdict.canonical_rule_id, "R07")
        self.assertEqual(verdict.decision, "REVISE")

    def test_r07_open_container_with_visible_target_passes(self):
        evidence = [relation(), relation(rel=RELATION_INSIDE, obj="OBJ-02",
                                        relation_id="REL-02")]
        entities = [entity(), entity("OBJ-02", "盒子", container_state="open")]
        self.assertTrue(SemanticChecker().check(action(evidence=evidence,
                                                       entities=entities)).passed)

    def test_r08_contradictory_visibility_stops(self):
        evidence = [relation(), relation(rel=RELATION_NOT_VISIBLE, relation_id="REL-02")]
        verdict = SemanticChecker().check(action(evidence=evidence))
        self.assertEqual(verdict.canonical_rule_id, "R08")
        self.assertEqual(verdict.decision, "STOP")

    def test_r09_missing_prerequisite_is_revisable(self):
        candidate = action("move_to", prerequisites=["S0"])
        verdict = SemanticChecker().check_plan([candidate])
        self.assertEqual(verdict.canonical_rule_id, "R09")
        self.assertEqual(verdict.decision, "REVISE")

    def test_r11_repeated_correction_stops(self):
        checker = SemanticChecker()
        bad = action(evidence=[])
        first = checker.check(bad)
        second = checker.check(bad, correction_count=1,
                               correction_history=[first.failure_signature])
        self.assertEqual(second.canonical_rule_id, "R11")
        self.assertEqual(second.decision, "STOP")

    def test_r12_two_correction_limit_stops_before_rules(self):
        verdict = SemanticChecker().check(action(), correction_count=2)
        self.assertEqual(verdict.canonical_rule_id, "R12")
        self.assertEqual(verdict.decision, "STOP")


class TestPlanRuleTrace(unittest.TestCase):
    def test_successful_plan_keeps_step_ids_and_execution_order(self):
        first = action()
        first.step_id = "S1"
        second = action("place")
        second.step_id = "S2"
        checker = SemanticChecker()
        verdict, traces = checker.check_plan_with_trace([first, second])
        self.assertTrue(verdict.passed)
        self.assertEqual(len(traces), 2 * len(checker.rules))
        self.assertEqual({t.step_id for t in traces}, {"S1", "S2"})
        self.assertEqual([t.step_id for t in traces],
                         ["S1"] * len(checker.rules) + ["S2"] * len(checker.rules))

    def test_completed_steps_still_satisfy_r09(self):
        first = action()
        first.step_id = "S0"
        second = action("move_to", prerequisites=["S0"])
        second.step_id = "S1"
        verdict, traces = SemanticChecker().check_plan_with_trace([first, second])
        self.assertTrue(verdict.passed)
        self.assertEqual(second.completed_steps, ["S0"])
        self.assertTrue(any(t.step_id == "S1" and t.canonical_rule_id == "R09"
                            for t in traces))

    def test_failed_step_prevents_later_steps_from_executing(self):
        first = action()
        first.step_id = "S1"
        failed = action()
        failed.step_id = "S2"
        failed.rationale = "路径无碰撞"
        later = action()
        later.step_id = "S3"
        verdict, traces = SemanticChecker().check_plan_with_trace(
            [first, failed, later])
        self.assertEqual(verdict.canonical_rule_id, "R10")
        self.assertEqual({t.step_id for t in traces}, {"S1", "S2"})
        self.assertEqual(later.completed_steps, [])

    def test_full_analysis_does_not_cross_failed_step(self):
        failed = action(evidence=[relation(rel=RELATION_OCCLUDED, obj="OBJ-02")])
        failed.step_id = "S1"
        failed.rationale = "路径无碰撞"
        later = action()
        later.step_id = "S2"
        checker = SemanticChecker()
        verdict, traces = checker.check_plan_with_trace(
            [failed, later], evaluate_all=True)
        self.assertEqual(verdict.canonical_rule_id, "R10")
        self.assertEqual([t.canonical_rule_id for t in traces if not t.passed],
                         ["R10", "R05"])
        self.assertEqual({t.step_id for t in traces}, {"S1"})
        self.assertEqual(later.completed_steps, [])
        self.assertEqual(checker.breaker.consecutive_failures, 1)

    def test_empty_plan_keeps_r03_verdict_and_trace(self):
        verdict, traces = SemanticChecker().check_plan_with_trace([])
        self.assertEqual(verdict.canonical_rule_id, "R03")
        self.assertEqual(len(traces), 1)
        self.assertEqual(traces[0].rule_id, "R3_EVIDENCE_SUFFICIENCY")
        self.assertEqual(traces[0].step_id, "")

    def test_legacy_plan_keeps_overridden_check_dispatch(self):
        class RecordingChecker(SemanticChecker):
            def __init__(self):
                super(RecordingChecker, self).__init__()
                self.calls = 0

            def check(self, candidate, correction_count=0, correction_history=None):
                self.calls += 1
                return super(RecordingChecker, self).check(
                    candidate, correction_count=correction_count,
                    correction_history=correction_history)

        checker = RecordingChecker()
        self.assertTrue(checker.check_plan([action()]).passed)
        self.assertEqual(checker.calls, 1)

    def test_plan_full_analysis_rejects_recheck_without_calling_it(self):
        calls = []

        def recheck(candidate):
            calls.append(candidate)
            return True, ""

        checker = SemanticChecker(llm_recheck=recheck)
        with self.assertRaises(ValueError):
            checker.check_plan_with_trace([action()], evaluate_all=True)
        self.assertEqual(calls, [])


class TestHumanReferenceEvaluation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = load_cases()
        cls.records = run_evaluation(cls.cases)
        cls.summaries = summarize(cls.records)

    def test_five_cases_and_twenty_records(self):
        self.assertEqual(len(self.cases), 5)
        self.assertEqual(len(self.records), 20)
        self.assertEqual(len(MODES), 4)

    def test_full_mode_matches_all_human_decisions(self):
        expected = {case["case_id"]: case["human"]["expected_decision"]
                    for case in self.cases}
        rows = [r for r in self.records if r["mode"] == "structured_with_check"]
        self.assertEqual({r["case_id"]: r["initial_decision"] for r in rows}, expected)
        self.assertEqual([r["initial_canonical_rule_id"] for r in rows],
                         ["PASS", "R06", "R07", "R09", "R01"])

    def test_structure_alone_does_not_detect_errors(self):
        rows = [r for r in self.records if r["mode"] == "structured_no_check"]
        self.assertTrue(all(r["initial_decision"] == "PASS" for r in rows))
        self.assertFalse(any(r["error_detected"] for r in rows))

    def test_full_mode_metrics_and_fixed_repair_replay(self):
        summary = [s for s in self.summaries if s["mode"] == "structured_with_check"][0]
        self.assertEqual(summary["error_detection_rate"], 1.0)
        self.assertEqual(summary["correct_plan_false_rejection_rate"], 0.0)
        self.assertEqual(summary["reasonable_stop_rate"], 1.0)
        self.assertEqual(summary["repair_success_rate"], 1.0)
        self.assertEqual(summary["repair_measurement"], "fixed_revised_plan_replay")

    def test_text_mode_exposes_identity_structure_limit(self):
        row = [r for r in self.records
               if r["mode"] == "text_with_check"
               and r["case_id"] == "scene-05-ambiguous-target"][0]
        self.assertEqual(row["initial_decision"], "PASS")
        self.assertFalse(row["matches_human_decision"])

    def test_counterfactual_fact_change_changes_verdict(self):
        case = copy.deepcopy(self.cases[0])
        payload = case_payload(case)
        payload["relations"][0]["reference_frame"] = "unknown"
        verdict = SemanticChecker().check_plan(scene_from_dict(payload))
        self.assertEqual(verdict.canonical_rule_id, "R02")

    def test_human_label_does_not_feed_rule_engine(self):
        case = copy.deepcopy(self.cases[1])
        mode = [m for m in MODES if m.name == "structured_with_check"][0]
        original = run_case_mode(case, mode)
        case["human"]["expected_decision"] = "PASS"
        changed = run_case_mode(case, mode)
        self.assertEqual(original["initial_decision"], changed["initial_decision"])
        self.assertEqual(original["initial_reason"], changed["initial_reason"])


class TestSceneJsonValidation(unittest.TestCase):
    def setUp(self):
        self.payload = case_payload(copy.deepcopy(load_cases()[0]))

    def test_valid_scene_has_no_errors(self):
        self.assertEqual(validate_scene(self.payload), [])

    def test_missing_observation_field_is_rejected(self):
        del self.payload["relations"][0]["observed"]
        self.assertTrue(any("observed" in error for error in validate_scene(self.payload)))

    def test_malformed_nested_types_do_not_crash_validator(self):
        self.payload["relations"][0]["subject"] = []
        self.payload["relations"][0]["relation"] = []
        self.payload["plan"][0]["action"] = []
        self.payload["plan"][0]["prerequisite_steps"] = [[]]
        errors = validate_scene(self.payload)
        self.assertTrue(errors)

    def test_text_parser_distinguishes_partial_occlusion(self):
        relations = parse_relations("以图像为准，红色杯子被厚书部分遮挡，置信度0.9")
        self.assertEqual([r.relation for r in relations], [RELATION_PARTIALLY_OCCLUDED])
        self.assertEqual(relations[0].reference_frame, "image")


class TestVlmWorkflow(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        self.case = load_cases()[0]
        self.payload = case_payload(copy.deepcopy(self.case))
        self.raw = json.dumps({"choices": [{"message": {"role": "assistant",
            "content": json.dumps(self.payload, ensure_ascii=False)}}]}, ensure_ascii=False)

    def tearDown(self):
        self.tempdir.cleanup()

    def _run_mock_review(self):
        path = self.root / "review.json"
        record = run_review(MockVLM(self.raw), "mock.png", self.case["instruction"],
                            self.case["case_id"], path, is_mock=True)
        return path, record

    def test_mock_review_preserves_raw_and_requires_confirmation(self):
        path, record = self._run_mock_review()
        self.assertEqual(record["raw_response"], self.raw)
        self.assertFalse(record["human_confirmed"])
        with self.assertRaises(ValueError):
            check_confirmed_review(path)

    def test_confirmed_mock_can_check_but_cannot_enter_real_table(self):
        path, record = self._run_mock_review()
        record["human_confirmed"] = True
        path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        checked = check_confirmed_review(path)
        self.assertEqual(checked["semantic_verdict"]["decision"], "PASS")
        self.assertEqual(checked["raw_response"], self.raw)
        with self.assertRaises(ValueError):
            compare_real_reviews([str(path)], self.root / "out")

    def test_invalid_model_json_never_enters_rules(self):
        path = self.root / "invalid.json"
        record = run_review(MockVLM("not-json"), "mock.png", "抓取方块",
                            self.case["case_id"], path, is_mock=True)
        self.assertEqual(record["status"], "SYSTEM_ERROR")
        self.assertIsNone(record["parsed_draft"])
        self.assertNotIn("semantic_verdict", record)

    def test_real_checked_record_can_be_compared(self):
        path, record = self._run_mock_review()
        record["human_confirmed"] = True
        record["is_mock"] = False  # 仅测试表格 I/O；临时目录，不作为真实实验结果
        record["model"] = "transport-fixture"
        path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        check_confirmed_review(path)
        csv_path, json_path = compare_real_reviews([str(path)], self.root / "out")
        self.assertTrue(csv_path.is_file())
        data = json.loads(json_path.read_text(encoding="utf-8"))
        self.assertEqual(data["records"][0]["original_decision"], "PASS")
        self.assertEqual(data["records"][0]["checked_decision"], "PASS")

    def test_openai_compatible_request_with_fake_transport(self):
        image = self.root / "scene.png"
        image.write_bytes(b"fake-image-for-request-test")

        class FakeResponse(object):
            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def read(self):
                return self.raw

        response = FakeResponse()
        response.raw = self.raw.encode("utf-8")
        with patch("urllib.request.urlopen", return_value=response) as mocked:
            client = OpenAICompatibleVLM("https://example.test/v1", "vlm-test",
                                         api_key="not-stored")
            self.assertEqual(client.generate(str(image), "抓取红色方块"), self.raw)
            request = mocked.call_args[0][0]
            body = json.loads(request.data.decode("utf-8"))
            self.assertEqual(body["model"], "vlm-test")
            self.assertTrue(request.full_url.endswith("/chat/completions"))
            self.assertEqual(request.get_header("Authorization"), "Bearer not-stored")

    def test_missing_api_key_fails_before_network(self):
        with patch.dict(os.environ, {"VLM_API_KEY": ""}):
            with self.assertRaises(ValueError):
                OpenAICompatibleVLM("https://example.test/v1", "vlm-test")


if __name__ == "__main__":
    unittest.main()
