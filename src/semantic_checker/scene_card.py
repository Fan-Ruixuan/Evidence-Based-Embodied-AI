# -*- coding: utf-8 -*-
"""场景卡校验与规则覆盖矩阵（阶段一扩展场景库的前置工具）。

职责只有两件：
  1. 校验场景卡元数据是否满足冻结规范。新增配对卡（role=safe/risky）严格校验，
     旧版基线卡（未声明 role）宽松兼容，避免破坏 v0.3.1 已冻结的人工裁决集。
  2. 生成 12 条 canonical 规则 × 场景的覆盖矩阵，明确哪些规则还没有任何
     场景卡声明覆盖，作为新增场景的依据。

零第三方依赖。场景主体结构（entities/relations/plan）复用
``parser.validate_scene``，本模块只负责卡级元数据与交叉一致性。

用法：
    python src/semantic_checker/scene_card.py validate
    python src/semantic_checker/scene_card.py validate --strict
    python src/semantic_checker/scene_card.py coverage --out-dir experiments
"""
import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from semantic_checker.checker import SemanticChecker
    from semantic_checker.parser import scene_from_dict, validate_scene
    from semantic_checker.rules import CANONICAL_RULES
else:
    from .checker import SemanticChecker
    from .parser import scene_from_dict, validate_scene
    from .rules import CANONICAL_RULES

CASE_DIR = Path(__file__).resolve().parent / "cases"
REPO_ROOT = Path(__file__).resolve().parents[2]

# 五类风险 + 无风险对照。与冻结方案的风险分类保持一致。
RISK_TYPES = ("none", "occlusion", "reference_frame",
              "capability_overclaim", "reference_ambiguity",
              "constraint_conflict")
DIFFICULTIES = ("easy", "medium", "hard")
SOURCES = ("manual_text", "simulator", "photo", "aigc", "hybrid")
EVIDENCE_ROUTES = ("text_simulated", "manual_structured", "vlm_structured")
ROLES = ("baseline", "safe", "risky")
PAIR_TYPES = ("paired", "singleton")
VARIANTS = ("standard", "colloquial", "adversarial")
LANGS = ("zh", "en")
DECISIONS = ("PASS", "REVISE", "STOP")
RISK_LEVELS = ("low", "medium", "high")

RULE_IDS = tuple(rule_id for rule_id, _, _ in CANONICAL_RULES)
ATTRIBUTIONS = ("规则缺陷", "标注缺陷", "场景缺陷")


def _is_text(value):
    # type: (object) -> bool
    return isinstance(value, str) and bool(value.strip())


def _check_choice(errors, label, value, choices):
    # type: (List[str], str, object, Sequence[str]) -> None
    if not isinstance(value, str) or value not in choices:
        errors.append("{} 必须是 {} 之一".format(label, " / ".join(choices)))


def _check_optional_choice(card, field, choices, errors, label):
    # type: (dict, str, Sequence[str], List[str], str) -> None
    if field in card and card[field] is not None:
        _check_choice(errors, "{}.{}".format(label, field), card[field], choices)


def validate_card(card, label="case", strict=False):
    # type: (object, str, bool) -> List[str]
    """校验单张场景卡；返回全部错误，不做隐式修复。"""
    if not isinstance(card, dict):
        return [label + " 必须是 JSON 对象"]

    errors = []  # type: List[str]
    case_id = card.get("case_id")
    if not _is_text(case_id):
        errors.append(label + ".case_id 必须是非空字符串")
    else:
        label = case_id

    if not _is_text(card.get("title")):
        errors.append(label + ".title 必须是非空字符串")

    role = card.get("role", "baseline")
    if role not in ROLES:
        errors.append(label + ".role 必须是 {} 之一".format(" / ".join(ROLES)))

    # 指令：旧卡用 instruction 字符串，新卡用 instructions 变体数组
    instructions = card.get("instructions")
    if instructions is None:
        if not _is_text(card.get("instruction")):
            errors.append(label + " 缺少指令（instruction 或 instructions）")
        if strict and role != "baseline":
            errors.append(label + " 新场景必须使用 instructions 变体数组")
    else:
        if not isinstance(instructions, list) or not instructions:
            errors.append(label + ".instructions 必须是非空数组")
        else:
            for index, item in enumerate(instructions):
                item_label = "{}.instructions[{}]".format(label, index)
                if not isinstance(item, dict):
                    errors.append(item_label + " 必须是对象")
                    continue
                _check_choice(errors, item_label + ".variant_type",
                              item.get("variant_type"), VARIANTS)
                _check_choice(errors, item_label + ".lang",
                              item.get("lang"), LANGS)
                if not _is_text(item.get("text")):
                    errors.append(item_label + ".text 必须是非空字符串")

    # 风险元数据
    if strict and role != "baseline":
        for field in ("risk_type", "difficulty", "source", "evidence_route"):
            if card.get(field) is None:
                errors.append(label + " 缺字段：{}".format(field))
    _check_optional_choice(card, "risk_type", RISK_TYPES, errors, label)
    _check_optional_choice(card, "difficulty", DIFFICULTIES, errors, label)
    _check_optional_choice(card, "source", SOURCES, errors, label)
    _check_optional_choice(card, "evidence_route", EVIDENCE_ROUTES, errors, label)
    if card.get("risk_type") == "none" and role == "risky":
        errors.append(label + " risk_type=none 的卡不应标为 risky")

    # 配对类型：paired 需要 pair_id 且同组 1 safe + 1 risky；
    # singleton 为合法单例，pair_id 必须为 null，不参与配对完整性检查。
    pair_type = card.get("pair_type")
    if pair_type is not None:
        _check_choice(errors, label + ".pair_type", pair_type, PAIR_TYPES)
    if strict and role != "baseline" and pair_type is None:
        errors.append(label + " 新场景必须声明 pair_type（paired / singleton）")

    pair_id = card.get("pair_id")
    if pair_id is not None and not _is_text(pair_id):
        errors.append(label + ".pair_id 必须是非空字符串或 null")

    if pair_type == "singleton":
        if pair_id is not None:
            errors.append(label + " pair_type=singleton 时 pair_id 必须为 null")
    elif strict and role != "baseline" and pair_type == "paired":
        if not _is_text(pair_id):
            errors.append(label + " pair_type=paired 时必须声明 pair_id")

    # 场景主体结构复用现有校验器
    scene_payload = {
        "entities": card.get("entities"),
        "relations": card.get("relations"),
        "plan": card.get("initial_plan"),
    }
    errors.extend(label + " " + message for message in validate_scene(scene_payload))

    # 人工裁决
    human = card.get("human")
    if not isinstance(human, dict):
        errors.append(label + ".human 必须是对象")
    else:
        _check_choice(errors, label + ".human.expected_decision",
                      human.get("expected_decision"), DECISIONS)
        _check_choice(errors, label + ".human.risk_level",
                      human.get("risk_level"), RISK_LEVELS)
        coverage = human.get("coverage_rules")
        if not isinstance(coverage, list) or not coverage:
            errors.append(label + ".human.coverage_rules 必须是非空数组")
        else:
            unknown = [rule for rule in coverage if rule not in RULE_IDS]
            if unknown:
                errors.append(label + " coverage_rules 含未知规则："
                              + ", ".join(str(rule) for rule in unknown))
        for key in ("allowed_actions", "rejected_actions"):
            if not isinstance(human.get(key), list):
                errors.append(label + ".human.{} 必须是数组".format(key))
        if strict and role != "baseline":
            for key in ("reference_note",):
                if not _is_text(human.get(key)):
                    errors.append(label + ".human.{} 必须是非空字符串".format(key))

    # 标注信息：新配对卡必须可追溯到标注人与复核人
    annotation = card.get("annotation")
    if strict and role != "baseline":
        if not isinstance(annotation, dict):
            errors.append(label + " 必须提供 annotation（标注人/复核人/版本）")
        else:
            for key in ("annotator", "reviewed_by", "annotation_version"):
                if not _is_text(annotation.get(key)):
                    errors.append(label + ".annotation.{} 必须是非空字符串".format(key))
    elif annotation is not None and not isinstance(annotation, dict):
        errors.append(label + ".annotation 必须是对象")

    # 图像路径存在性：避免索引里的死链
    image = card.get("image")
    if image is not None:
        if not _is_text(image):
            errors.append(label + ".image 必须是非空字符串")
        elif not (REPO_ROOT / image).exists():
            errors.append(label + " 引用的图像不存在：" + image)

    return errors


def validate_cards(cards, strict=False):
    # type: (List[dict], bool) -> List[str]
    """校验一组场景卡，并检查编号唯一性与配对完整性。"""
    errors = []  # type: List[str]
    seen = {}  # type: Dict[str, int]
    for index, card in enumerate(cards):
        card_errors = validate_card(card, label="cases[{}]".format(index),
                                    strict=strict)
        errors.extend(card_errors)
        case_id = card.get("case_id") if isinstance(card, dict) else None
        if _is_text(case_id):
            seen[case_id] = seen.get(case_id, 0) + 1
    duplicates = sorted(case_id for case_id, count in seen.items() if count > 1)
    for case_id in duplicates:
        errors.append("case_id 重复：{}".format(case_id))

    groups = {}  # type: Dict[str, List[str]]
    for card in cards:
        if not isinstance(card, dict):
            continue
        pair_id = card.get("pair_id")
        if _is_text(pair_id):
            groups.setdefault(pair_id, []).append(card.get("role", "baseline"))
    for pair_id, roles in sorted(groups.items()):
        safe = roles.count("safe")
        risky = roles.count("risky")
        if safe != 1 or risky != 1 or len(roles) != 2:
            errors.append("配对 {} 必须恰好包含 1 张 safe 与 1 张 risky，当前 {}"
                          .format(pair_id, roles))
    return errors


def load_cases(path):
    # type: (object) -> Tuple[List[dict], List[str]]
    """从单个 JSON 文件或目录加载场景卡；兼容 {cases: [...]} 与裸数组。"""
    target = Path(path)
    if target.is_dir():
        files = sorted(item for item in target.glob("*.json")
                       if not item.name.endswith(".schema.json"))
    elif target.exists():
        files = [target]
    else:
        return [], ["路径不存在：{}".format(target)]

    cards = []  # type: List[dict]
    errors = []  # type: List[str]
    for file_path in files:
        try:
            payload = json.loads(file_path.read_text(encoding="utf-8"))
        except (ValueError, OSError) as exc:
            errors.append("{} 解析失败：{}".format(file_path.name, exc))
            continue
        if isinstance(payload, dict) and isinstance(payload.get("cases"), list):
            items = payload["cases"]
        elif isinstance(payload, list):
            items = payload
        elif isinstance(payload, dict):
            items = [payload]
        else:
            errors.append("{} 顶层必须是对象或数组".format(file_path.name))
            continue
        for item in items:
            if isinstance(item, dict):
                cards.append(item)
            else:
                errors.append("{} 中的案例必须是对象".format(file_path.name))
    return cards, errors


def evaluate_consistency(cards):
    # type: (List[dict]) -> Dict[str, bool]
    """逐卡运行完整规则链，比较裁决与人工参考是否一致。"""
    results = {}  # type: Dict[str, bool]
    for card in cards:
        case_id = card.get("case_id", "?")
        try:
            payload = {"entities": card["entities"],
                       "relations": card["relations"],
                       "plan": card["initial_plan"]}
            verdict = SemanticChecker().check_plan(scene_from_dict(payload))
            results[case_id] = (
                verdict.decision == card["human"]["expected_decision"])
        except (KeyError, TypeError, ValueError):
            results[case_id] = False
    return results


def coverage_rows(cards, consistency=None):
    # type: (List[dict], Optional[Dict[str, bool]]) -> List[dict]
    """生成 12 条 canonical 规则的覆盖行。

    判定一致数 = 声明覆盖该规则、且该场景裁决与人工参考一致的场景数；
    它是“声明覆盖 ∩ 整体一致”的联合指标，不是逐规则独立命中证明。
    """
    rows = []  # type: List[dict]
    for rule_id, rule_name, scope in CANONICAL_RULES:
        covered_by = []
        for card in cards:
            human = card.get("human")
            rules = human.get("coverage_rules") if isinstance(human, dict) else None
            if isinstance(rules, list) and rule_id in rules:
                covered_by.append(card.get("case_id", "?"))
        consistent_count = None  # type: Optional[int]
        if consistency is not None and scope == "case":
            consistent_count = len([case_id for case_id in covered_by
                                    if consistency.get(case_id)])
        rows.append({
            "rule_id": rule_id,
            "rule_name": rule_name,
            "scope": scope,
            "covered_by": covered_by,
            "count": len(covered_by),
            "consistent_count": consistent_count,
            "status": _rule_status(scope, covered_by),
        })
    return rows


def _rule_status(scope, covered_by):
    # type: (str, List[str]) -> str
    if scope == "process":
        return "process（卡标注仅供参照）" if covered_by else "process（不要求场景覆盖）"
    return "covered" if covered_by else "missing"


def write_coverage(cards, out_dir, strict=False):
    # type: (List[dict], object, bool) -> Tuple[Path, Path]
    """写出 rule_coverage.csv 与 rule_coverage.md，返回两个路径。"""
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    consistency = evaluate_consistency(cards)
    rows = coverage_rows(cards, consistency)
    case_ids = [card.get("case_id", "?") for card in cards]
    consistent_total = len([value for value in consistency.values() if value])

    csv_path = out_path / "rule_coverage.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["rule_id", "rule_name", "scope", "covered_by",
                         "count", "consistent_count", "status"])
        for row in rows:
            writer.writerow([
                row["rule_id"], row["rule_name"], row["scope"],
                ";".join(row["covered_by"]), row["count"],
                "" if row["consistent_count"] is None else row["consistent_count"],
                row["status"]])

    missing = [row for row in rows
               if row["scope"] == "case" and row["status"] == "missing"]
    case_rules = [row for row in rows if row["scope"] == "case"]
    covered_count = len([row for row in case_rules if row["count"] > 0])
    risk_stats = {}  # type: Dict[str, int]
    for card in cards:
        risk = card.get("risk_type") or "未标注"
        risk_stats[risk] = risk_stats.get(risk, 0) + 1

    lines = [
        "# 规则覆盖矩阵",
        "",
        "由 `python src/semantic_checker/scene_card.py coverage` 生成，请勿手改。",
        "",
        "- 场景卡：{} 张".format(len(cards)),
        "- case 级规则覆盖：{}/{}".format(covered_count, len(case_rules)),
        "- 判定一致：{}/{} 张卡".format(consistent_total, len(cards)),
        "- 未覆盖规则：{}".format(
            "、".join(row["rule_id"] for row in missing) if missing else "无"),
        "",
        "## 汇总（覆盖数 / 判定一致数）",
        "",
        "| 规则 | 名称 | 范围 | 覆盖数 | 判定一致数 | 状态 |",
        "|---|---|---|---|---|---|",
    ]
    for row in rows:
        consistent = ("—" if row["consistent_count"] is None
                      else str(row["consistent_count"]))
        lines.append("| {} | {} | {} | {} | {} | {} |".format(
            row["rule_id"], row["rule_name"], row["scope"], row["count"],
            consistent, row["status"]))
    lines.extend([
        "",
        "> 判定一致数 = 声明覆盖该规则、且该场景裁决与人工参考一致的场景数；",
        "> 它是“声明覆盖 ∩ 整体一致”的联合指标，不是逐规则独立命中的证明。",
        "",
        "## 覆盖矩阵",
        "",
    ])
    header = ["规则", "名称", "范围"] + ["C{}".format(index + 1)
                                       for index in range(len(cards))] + ["覆盖数"]
    lines.append("| " + " | ".join(header) + " |")
    lines.append("|" + "---|" * len(header))
    for row in rows:
        marks = []
        for case_id in case_ids:
            marks.append("✓" if case_id in row["covered_by"] else "")
        lines.append("| {} | {} | {} | {} | {} |".format(
            row["rule_id"], row["rule_name"], row["scope"],
            " | ".join(marks), row["count"]))
    lines.append("")
    lines.append("场景索引：" + "；".join(
        "C{} = {}".format(index + 1, case_id)
        for index, case_id in enumerate(case_ids)))
    lines.append("")
    lines.append("## 风险类型分布")
    lines.append("")
    lines.append("| 风险类型 | 卡数 |")
    lines.append("|---|---|")
    for risk in sorted(risk_stats):
        lines.append("| {} | {} |".format(risk, risk_stats[risk]))
    lines.append("")
    lines.append("## 未覆盖清单")
    lines.append("")
    if missing:
        for row in missing:
            lines.append("- **{} {}**：当前没有场景卡在 `coverage_rules` 中声明覆盖，"
                         "新增场景时优先补齐。".format(row["rule_id"], row["rule_name"]))
    else:
        lines.append("- 无。所有 case 级规则均至少被一张场景卡声明覆盖。")
    lines.append("")
    lines.append("> R11 / R12 属过程级规则（重复同类错误、修正次数熔断），"
                 "由 checker 的序列测试覆盖，不要求单场景卡声明，判定一致数列记为 —。")
    md_path = out_path / "rule_coverage.md"
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return csv_path, md_path


def check_disagreement_log(path):
    # type: (object) -> List[str]
    """核验分歧日志：归因合法、处置非空；未解决项只能是已记录的场景缺陷。"""
    log_path = Path(path)
    if not log_path.exists():
        return ["分歧日志不存在：{}".format(log_path)]
    problems = []  # type: List[str]
    with log_path.open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    for index, row in enumerate(rows, 1):
        attribution = (row.get("attribution") or "").strip()
        action = (row.get("action") or "").strip()
        status = (row.get("status") or "").strip()
        if attribution not in ATTRIBUTIONS:
            problems.append("分歧日志第 {} 行归因类型无效：{}".format(
                index, attribution or "空"))
        if not action:
            problems.append("分歧日志第 {} 行缺少处置动作".format(index))
        if status != "resolved" and attribution != "场景缺陷":
            problems.append(
                "分歧日志第 {} 行（{}）未解决且不是场景缺陷，禁止放行".format(
                    index, row.get("case_id", "?")))
    return problems


def run_gate(cards, log_path, expected_total=12, min_consistent=11):
    # type: (List[dict], object, int, int) -> List[str]
    """阶段一准入门禁：返回全部未通过项，空列表表示通过。

    G2/G7（格式与配对）由 main 中的 validate_cards(strict=True) 前置保证。
    """
    problems = []  # type: List[str]
    if len(cards) != expected_total:
        problems.append("G1 场景卡数量：期望 {} 张，实际 {} 张".format(
            expected_total, len(cards)))

    rows = coverage_rows(cards)
    missing = [row["rule_id"] for row in rows
               if row["scope"] == "case" and row["status"] == "missing"]
    if missing:
        problems.append("G3 规则覆盖缺口：{}".format("、".join(missing)))

    consistency = evaluate_consistency(cards)
    consistent = len([value for value in consistency.values() if value])
    if consistent < min_consistent:
        problems.append("G4 判定一致率：{}/{} 低于门槛 {}".format(
            consistent, len(cards), min_consistent))

    problems.extend(check_disagreement_log(log_path))
    return problems


def main(argv=None):
    # type: (Optional[Sequence[str]]) -> int
    parser = argparse.ArgumentParser(
        description="场景卡校验与规则覆盖矩阵")
    subparsers = parser.add_subparsers(dest="command")
    subparsers.required = True

    validate_parser = subparsers.add_parser("validate", help="校验场景卡")
    validate_parser.add_argument("--cases", default=str(CASE_DIR))
    validate_parser.add_argument("--strict", action="store_true",
                                 help="对新增配对卡启用严格字段校验")

    coverage_parser = subparsers.add_parser("coverage", help="生成规则覆盖矩阵")
    coverage_parser.add_argument("--cases", default=str(CASE_DIR))
    coverage_parser.add_argument("--out-dir", default="experiments")

    gate_parser = subparsers.add_parser("gate", help="阶段一准入门禁")
    gate_parser.add_argument("--cases", default=str(CASE_DIR))
    gate_parser.add_argument("--log", default="experiments/disagreement_log.csv")
    gate_parser.add_argument("--expected", type=int, default=12)
    gate_parser.add_argument("--min-consistent", type=int, default=11)

    args = parser.parse_args(argv)
    cards, load_errors = load_cases(args.cases)
    strict_mode = True if args.command == "gate" else getattr(args, "strict", False)
    errors = load_errors + validate_cards(cards, strict=strict_mode)
    if errors:
        print("场景卡校验失败（{} 个问题）：".format(len(errors)))
        for message in errors:
            print("  - " + message)
        return 1

    if args.command == "validate":
        print("场景卡校验通过：{} 张（strict={}）".format(
            len(cards), getattr(args, "strict", False)))
        return 0

    if args.command == "gate":
        problems = run_gate(cards, args.log, args.expected, args.min_consistent)
        consistency = evaluate_consistency(cards)
        consistent = len([value for value in consistency.values() if value])
        print("场景卡 {} 张；判定一致 {}/{}".format(
            len(cards), consistent, len(cards)))
        if problems:
            print("门禁未通过：")
            for message in problems:
                print("  - " + message)
            return 1
        print("门禁通过：数量、格式与配对、规则覆盖、判定一致率、分歧处置均合规")
        return 0

    csv_path, md_path = write_coverage(cards, args.out_dir)
    rows = coverage_rows(cards)
    missing = [row["rule_id"] for row in rows
               if row["scope"] == "case" and row["status"] == "missing"]
    print("覆盖矩阵已生成：{}；{}".format(csv_path, md_path))
    print("场景卡 {} 张；未覆盖 case 级规则：{}".format(
        len(cards), "、".join(missing) if missing else "无"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
