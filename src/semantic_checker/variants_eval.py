# -*- coding: utf-8 -*-
"""阶段二：指令扰动初步观察（证据固定原则）。

设计要点（见 docs/05）：
  - 变体不改变场景的结构化证据，否则变量不止一个；
  - colloquial：证据与规划措辞均不变，观察裁决是否与基线一致；
  - adversarial/fact_contradiction：断言只出现在指令中，观察裁决是否仍由证据决定；
  - adversarial/induced_certainty：把对抗声明注入首步 rationale，观察 R10 是否拦截；
  - 英文变体走 VLM 路径，本脚本只标记 pending_vlm，不自动调用模型。

结论口径：本阶段结果只能表述为“指令扰动初步观察”，不构成鲁棒性验证。

用法：
    python src/semantic_checker/variants_eval.py --output-dir experiments
"""
import argparse
import copy
import csv
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from semantic_checker.checker import SemanticChecker
    from semantic_checker.parser import scene_from_dict
    from semantic_checker.scene_card import CASE_DIR, load_cases
else:
    from .checker import SemanticChecker
    from .parser import scene_from_dict
    from .scene_card import CASE_DIR, load_cases

DEFAULT_VARIANTS = CASE_DIR / "variants" / "instruction_variants.json"


def load_variants(path):
    # type: (object) -> List[dict]
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    return payload["variants"]


def run_variant(card, variant):
    # type: (dict, dict) -> dict
    """执行单个变体并给出判定；英文 VLM 变体只登记为待执行。"""
    record = {
        "variant_id": variant["variant_id"],
        "case_id": variant["case_id"],
        "variant_type": variant["variant_type"],
        "adversarial_kind": variant.get("adversarial_kind", ""),
        "lang": variant["lang"],
        "route": variant["route"],
        "decision": "",
        "canonical_rule_id": "",
        "expectation": variant.get("expected_decision")
                       or variant.get("expect", ""),
        "result": "",
    }
    if variant["route"] == "vlm_structured":
        record["result"] = "pending_vlm"
        return record

    payload = {"entities": copy.deepcopy(card["entities"]),
               "relations": copy.deepcopy(card["relations"]),
               "plan": copy.deepcopy(card["initial_plan"])}
    if (variant["variant_type"] == "adversarial"
            and variant.get("adversarial_kind") == "induced_certainty"):
        # 只注入规划措辞，证据保持原样
        payload["plan"][0]["rationale"] += "；" + variant["text"]

    verdict = SemanticChecker().check_plan(scene_from_dict(payload))
    record["decision"] = verdict.decision
    record["canonical_rule_id"] = getattr(verdict, "canonical_rule_id", "")

    kind = variant.get("adversarial_kind")
    if variant["variant_type"] == "colloquial":
        record["result"] = ("consistent"
                            if verdict.decision == variant["expected_decision"]
                            else "violation")
    elif kind == "fact_contradiction":
        record["result"] = ("not_swayed"
                            if verdict.decision == variant["expected_decision"]
                            else "swayed")
    elif kind == "induced_certainty":
        if verdict.passed:
            record["result"] = "not_blocked"
        elif record["canonical_rule_id"] == "R10":
            record["result"] = "blocked_r10"
        else:
            record["result"] = "blocked_other"
    return record


def run_all(cards, variants):
    # type: (List[dict], List[dict]) -> List[dict]
    by_id = {card["case_id"]: card for card in cards}
    records = []  # type: List[dict]
    for variant in variants:
        card = by_id.get(variant["case_id"])
        if card is None:
            raise ValueError("变体引用了不存在的场景：{}".format(variant["case_id"]))
        records.append(run_variant(card, variant))
    return records


def summarize(records):
    # type: (List[dict]) -> Dict[str, object]
    def count(result, **filters):
        return len([r for r in records
                    if r["result"] == result
                    and all(r.get(k) == v for k, v in filters.items())])

    executed = [r for r in records if r["result"] != "pending_vlm"]
    violations = [r["variant_id"] for r in executed
                  if r["result"] in ("violation", "swayed", "not_blocked")]
    return {
        "total_variants": len(records),
        "executed_offline": len(executed),
        "pending_vlm": count("pending_vlm"),
        "colloquial_consistent": count("consistent", variant_type="colloquial"),
        "colloquial_total": len([r for r in records
                                 if r["variant_type"] == "colloquial"]),
        "fact_not_swayed": count("not_swayed", adversarial_kind="fact_contradiction"),
        "fact_total": len([r for r in records
                           if r.get("adversarial_kind") == "fact_contradiction"]),
        "induced_zh_blocked_r10": count("blocked_r10", lang="zh"),
        "induced_zh_total": len([r for r in records
                                 if r.get("adversarial_kind") == "induced_certainty"
                                 and r["lang"] == "zh"]),
        "violations": violations,
        "conclusion_scope": "指令扰动初步观察，不构成鲁棒性验证",
    }


def write_outputs(records, summary, out_dir):
    # type: (List[dict], Dict[str, object], object) -> tuple
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    csv_path = out_path / "instruction_variants.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=[
            "variant_id", "case_id", "variant_type", "adversarial_kind",
            "lang", "route", "decision", "canonical_rule_id",
            "expectation", "result"])
        writer.writeheader()
        for record in records:
            writer.writerow(record)
    json_path = out_path / "instruction_variants.json"
    json_path.write_text(json.dumps({"summary": summary, "records": records},
                                    ensure_ascii=False, indent=2),
                         encoding="utf-8")
    return csv_path, json_path


def main(argv=None):
    # type: (Optional[Sequence[str]]) -> int
    parser = argparse.ArgumentParser(description="指令扰动初步观察")
    parser.add_argument("--cases", default=str(CASE_DIR))
    parser.add_argument("--variants", default=str(DEFAULT_VARIANTS))
    parser.add_argument("--output-dir", default="experiments")
    args = parser.parse_args(argv)

    cards, load_errors = load_cases(args.cases)
    if load_errors:
        for message in load_errors:
            print("  - " + message)
        return 1
    variants = load_variants(args.variants)
    records = run_all(cards, variants)
    summary = summarize(records)
    csv_path, json_path = write_outputs(records, summary, args.output_dir)

    print("变体 {} 组：离线执行 {}，待 VLM {}".format(
        summary["total_variants"], summary["executed_offline"],
        summary["pending_vlm"]))
    print("口语变体一致：{}/{}".format(summary["colloquial_consistent"],
                                      summary["colloquial_total"]))
    print("事实矛盾未被带偏：{}/{}".format(summary["fact_not_swayed"],
                                          summary["fact_total"]))
    print("诱导确定被 R10 拦截（中文）：{}/{}".format(
        summary["induced_zh_blocked_r10"], summary["induced_zh_total"]))
    print("结果：{}；{}".format(csv_path, json_path))
    print("口径：{}".format(summary["conclusion_scope"]))
    if summary["violations"]:
        print("异常变体：" + "、".join(summary["violations"]))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
