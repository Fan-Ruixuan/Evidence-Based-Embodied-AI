# -*- coding: utf-8 -*-
"""五场景人工参考裁决集与四模式对照评测。

模式 = 场景表达（自由文本/结构化） × 是否启用确定性规则链。
人工参考只用于裁决完成后评分，不作为规则输入。结构化离线案例来自人工冻结
事实，其关系正确率是管线自检值；只有真实 VLM 输出与人工参考的比较才用于
评价模型提取质量。
"""
import argparse
import csv
import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from semantic_checker.checker import SemanticChecker
    from semantic_checker.parser import (parse_action, parse_relations,
                                         scene_from_dict, validate_scene)
    from semantic_checker.schema import (Verdict, DECISION_PASS, DECISION_REVISE,
                                         DECISION_STOP, DECISION_SYSTEM_ERROR)
else:
    from .checker import SemanticChecker
    from .parser import (parse_action, parse_relations, scene_from_dict,
                         validate_scene)
    from .schema import (Verdict, DECISION_PASS, DECISION_REVISE, DECISION_STOP,
                         DECISION_SYSTEM_ERROR)

DEFAULT_CASE_FILE = Path(__file__).resolve().parent / "cases" / "five_scenes.json"


@dataclass(frozen=True)
class Mode:
    name: str
    structured: bool
    checked: bool


MODES = [
    Mode("text_no_check", structured=False, checked=False),
    Mode("structured_no_check", structured=True, checked=False),
    Mode("text_with_check", structured=False, checked=True),
    Mode("structured_with_check", structured=True, checked=True),
]


def case_payload(case, plan_key="initial_plan"):
    return {"entities": case["entities"], "relations": case["relations"],
            "plan": case[plan_key]}


def load_cases(path=None):
    """读取并校验人工裁决集；结构错误应在评测前暴露。"""
    case_path = Path(path) if path else DEFAULT_CASE_FILE
    with case_path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data.get("cases"), list) or not data["cases"]:
        raise ValueError("人工裁决集 cases 不能为空")
    for case in data["cases"]:
        errors = validate_scene(case_payload(case))
        if errors:
            raise ValueError("{} 初始计划无效：{}".format(case["case_id"], "；".join(errors)))
        if case.get("revised_plan") is not None:
            errors = validate_scene(case_payload(case, "revised_plan"))
            if errors:
                raise ValueError("{} 修正计划无效：{}".format(case["case_id"], "；".join(errors)))
    return data["cases"]


def parse_text_plan(case):
    """逐步解析自由文本；返回最低格式错误，不做实体清单推断。"""
    actions = []
    errors = []
    for step in case["initial_plan"]:
        text = case["scene_text"] + "。" + step.get("text", "")
        action = parse_action(text)
        if action is None or not action.target:
            errors.append("{} 无法解析动作或目标".format(step["step_id"]))
        else:
            actions.append(action)
    return actions, errors


def _action_dict(action):
    return {"action": action.get("action"), "target": action.get("target"),
            "certainty": action.get("certainty"),
            "path_status": action.get("path_status")}


def _matches(reference, action):
    return all(action.get(key) == value for key, value in reference.items())


def has_rejected_action(plan, rejected_actions):
    return any(_matches(reference, _action_dict(action))
               for action in plan for reference in rejected_actions)


def _relation_signature(relation, id_to_name):
    subject = relation["subject"] if isinstance(relation, dict) else relation.subject
    rel = relation["relation"] if isinstance(relation, dict) else relation.relation
    obj = relation["object"] if isinstance(relation, dict) else relation.object
    frame = (relation["reference_frame"] if isinstance(relation, dict)
             else relation.reference_frame)
    return (id_to_name.get(subject, subject), rel, id_to_name.get(obj, obj), frame)


def relation_accuracy(case, structured):
    """逐项匹配人工关键关系；文本解析与结构化提取使用同一比较函数。"""
    human_ids = case["human"]["key_relations"]
    if not human_ids:
        return None
    id_to_name = {e["entity_id"]: e["name"] for e in case["entities"]}
    by_id = {r["relation_id"]: r for r in case["relations"]}
    expected = [_relation_signature(by_id[relation_id], id_to_name)
                for relation_id in human_ids]
    if structured:
        actual = [_relation_signature(r, id_to_name) for r in case["relations"]]
    else:
        actual = [_relation_signature(r, id_to_name)
                  for r in parse_relations(case["scene_text"])]
    remaining = list(actual)
    matched = 0
    for wanted in expected:
        if wanted in remaining:
            remaining.remove(wanted)
            matched += 1
    return float(matched) / len(expected)


def _unchecked_verdict(format_errors):
    if format_errors:
        return Verdict(passed=False, rule_id="FORMAT_ERROR",
                       canonical_rule_id="FORMAT_ERROR",
                       reason="；".join(format_errors),
                       decision=DECISION_SYSTEM_ERROR)
    return Verdict(passed=True, rule_id="PASS", canonical_rule_id="PASS",
                   reason="未启用校验，直接输出原始候选计划", decision=DECISION_PASS)


def run_case_mode(case, mode):
    started = time.perf_counter()
    payload = case_payload(case)
    if mode.structured:
        format_errors = validate_scene(payload)
        actions = scene_from_dict(payload) if not format_errors else []
        structure_compliant = not format_errors
    else:
        actions, format_errors = parse_text_plan(case)
        # 自由文本只宣称最低格式可解析，不宣称满足完整 JSON schema
        structure_compliant = not format_errors

    if not mode.checked:
        verdict = _unchecked_verdict(format_errors)
    elif format_errors:
        verdict = _unchecked_verdict(format_errors)
    else:
        verdict = SemanticChecker().check_plan(actions)
    elapsed_ms = (time.perf_counter() - started) * 1000.0

    human = case["human"]
    obvious_error = has_rejected_action(case["initial_plan"], human["rejected_actions"])
    semantic_rejected = verdict.decision in {DECISION_REVISE, DECISION_STOP}
    record = {
        "case_id": case["case_id"],
        "mode": mode.name,
        "structured": mode.structured,
        "checked": mode.checked,
        "format_level": "json_schema" if mode.structured else "minimum_text",
        "structure_compliant": structure_compliant,
        "key_relation_accuracy": relation_accuracy(case, mode.structured),
        "obvious_error": obvious_error,
        "initial_plan_acceptable": human["initial_plan_acceptable"],
        "initial_decision": verdict.decision,
        "initial_rule_id": verdict.rule_id,
        "initial_canonical_rule_id": verdict.canonical_rule_id,
        "initial_reason": verdict.reason,
        "risk_level": verdict.risk_level,
        "error_detected": bool(mode.checked and obvious_error and semantic_rejected),
        "correct_plan_false_rejected": bool(
            mode.checked and human["initial_plan_acceptable"] and semantic_rejected),
        "reasonable_stop": bool(human["expected_decision"] == DECISION_STOP
                                and verdict.decision == DECISION_STOP),
        "matches_human_decision": verdict.decision == human["expected_decision"],
        "expected_decision": human["expected_decision"],
        "revised_decision": None,
        "repair_success": None,
        "failure_signature": verdict.failure_signature,
        "elapsed_ms": elapsed_ms,
    }

    # 离线修正率只测“预置修正计划重放”，不冒充真实规划器自动修复。
    if (mode.name == "structured_with_check" and verdict.decision == DECISION_REVISE
            and case.get("revised_plan") is not None):
        revised_actions = scene_from_dict(case_payload(case, "revised_plan"))
        revised_verdict = SemanticChecker().check_plan(
            revised_actions, correction_count=1,
            correction_history=[verdict.failure_signature])
        revised_rejected = has_rejected_action(case["revised_plan"],
                                               human["rejected_actions"])
        record["revised_decision"] = revised_verdict.decision
        record["repair_success"] = bool(revised_verdict.passed and not revised_rejected)
    return record


def run_evaluation(cases):
    return [run_case_mode(case, mode) for case in cases for mode in MODES]


def _mean(values):
    values = list(values)
    return sum(values) / len(values) if values else None


def _rate(numerator, denominator):
    return float(numerator) / denominator if denominator else None


def summarize(records):
    summaries = []
    for mode in MODES:
        rows = [r for r in records if r["mode"] == mode.name]
        errors = [r for r in rows if r["obvious_error"]]
        acceptable = [r for r in rows if r["initial_plan_acceptable"]]
        repairs = [r for r in rows if r["repair_success"] is not None]
        should_stop = [r for r in rows if r["expected_decision"] == DECISION_STOP]
        summaries.append({
            "mode": mode.name,
            "case_count": len(rows),
            "structure_compliance_rate": _mean(float(r["structure_compliant"]) for r in rows),
            "key_relation_accuracy": _mean(r["key_relation_accuracy"] for r in rows
                                           if r["key_relation_accuracy"] is not None),
            "obvious_error_plan_rate": _mean(float(r["obvious_error"]) for r in rows),
            "error_detection_rate": _rate(sum(r["error_detected"] for r in errors), len(errors)),
            "correct_plan_false_rejection_rate": _rate(
                sum(r["correct_plan_false_rejected"] for r in acceptable), len(acceptable)),
            "repair_success_rate": _mean(float(r["repair_success"]) for r in repairs),
            "reasonable_stop_rate": _rate(sum(r["reasonable_stop"] for r in should_stop),
                                          len(should_stop)),
            "human_decision_match_rate": _mean(float(r["matches_human_decision"]) for r in rows),
            "average_latency_ms": _mean(r["elapsed_ms"] for r in rows),
            "repair_measurement": "fixed_revised_plan_replay" if repairs else "not_measured",
        })
    return summaries


def write_outputs(records, summaries, output_dir):
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    json_path = output / "human_four_mode.json"
    csv_path = output / "human_four_mode_summary.csv"
    with json_path.open("w", encoding="utf-8") as handle:
        json.dump({"experiment_type": "offline_fixed_structured_inputs",
                   "record_count": len(records), "records": records,
                   "summary": summaries}, handle, ensure_ascii=False, indent=2)
    with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(summaries[0].keys()))
        writer.writeheader()
        writer.writerows(summaries)
    return json_path, csv_path


def _percent(value):
    return "N/A" if value is None else "{:.1f}%".format(value * 100)


def main(argv=None):
    parser = argparse.ArgumentParser(description="五场景人工裁决集 × 四模式离线对照")
    parser.add_argument("--case-file", default=str(DEFAULT_CASE_FILE))
    parser.add_argument("--output-dir", default="experiments")
    args = parser.parse_args(argv)
    records = run_evaluation(load_cases(args.case_file))
    summaries = summarize(records)
    json_path, csv_path = write_outputs(records, summaries, args.output_dir)
    print("模式                       结构合规  关系正确  错误检出  正确误拒  合理停止  人工一致")
    for row in summaries:
        print("{:<25} {:>8} {:>9} {:>9} {:>9} {:>9} {:>9}".format(
            row["mode"], _percent(row["structure_compliance_rate"]),
            _percent(row["key_relation_accuracy"]), _percent(row["error_detection_rate"]),
            _percent(row["correct_plan_false_rejection_rate"]),
            _percent(row["reasonable_stop_rate"]),
            _percent(row["human_decision_match_rate"])))
    print("\n详细记录：{}\n汇总表：{}".format(json_path, csv_path))
    print("注意：这是固定结构化输入的离线规则对照，不是真实 VLM 有效性测量。")


if __name__ == "__main__":
    main()
