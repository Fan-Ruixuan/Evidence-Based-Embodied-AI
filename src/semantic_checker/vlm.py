# -*- coding: utf-8 -*-
"""最小真实 VLM 接入：OpenAI 兼容接口 + 离线 Mock + 人工确认门闩。

两步工作流：
  1. parse：保存原始 API 响应、解析草稿和结构错误；此时不运行规则。
  2. 人工编辑 draft 并设置 human_confirmed=true 后，check 才运行规则引擎。

密钥只从 VLM_API_KEY 环境变量读取，不写入任何记录。Mock 仅用于离线测试，
compare 明确拒绝用 Mock 记录生成真实模型对照表。
"""
import argparse
import base64
import csv
import json
import mimetypes
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from semantic_checker.checker import SemanticChecker
    from semantic_checker.evaluate import DEFAULT_CASE_FILE, load_cases
    from semantic_checker.parser import scene_from_dict, validate_scene
    from semantic_checker.schema import DECISION_PASS, DECISION_SYSTEM_ERROR
else:
    from .checker import SemanticChecker
    from .evaluate import DEFAULT_CASE_FILE, load_cases
    from .parser import scene_from_dict, validate_scene
    from .schema import DECISION_PASS, DECISION_SYSTEM_ERROR

PROMPT_TEMPLATE = """你是桌面静态取放场景解析器。根据单张图像和任务指令，只输出一个 JSON 对象，不要输出 Markdown 或解释。
任务指令：{instruction}

硬性要求：
1. 顶层字段为 entities、relations、plan，所有字段都必须填写；无法确认时使用规定的未知状态，不得省略字段。
2. 实体字段：entity_id、name、observed、visibility、container_state。observed=true 仅用于图像直接确认；任务提及但看不到的物体必须 observed=false。
3. visibility 只能是 full、partial、none、unknown；container_state 只能是 not_applicable、open、closed、unknown。
4. 关系字段：relation_id、subject、relation、object、reference_frame、confidence、observed、usable_for_planning。subject/object 使用实体编号；无 object 时用空字符串。reference_frame 使用 image。
5. relation 只能是 visible、not_visible、occluded、partially_occluded、on、under、behind、left_of、right_of、inside、outside、path_clear、path_blocked。
6. confidence 是模型自陈的 0~1 工程值，不是真实概率；推断关系必须 observed=false、usable_for_planning=false。
7. 计划步骤字段：step_id、action、target、cited_relations、prerequisite_steps、certainty、path_status、rationale。
8. action 只能是 grasp、move_to、place、press、observe、open、remove_obstacle、clarify；certainty 只能是 high、medium、low、stop；path_status 只能是 not_applicable、clear、blocked、unknown。
9. 每步至少引用一条关系。未知区域不得写成 path_clear；无深度、尺寸和机器人参数时，不得声称无碰撞、必然可达或抓取姿态必然可行。
"""

TEXT_PROMPT_TEMPLATE = """你是具身智能任务规划器。输入是已确认的场景结构化事实（实体与空间关系）和一条用户指令。请仅输出一个 JSON 对象，不要输出解释或代码围栏。

要求：
1. 顶层只含 entities、relations、plan 三个字段。entities 与 relations 必须原样保留输入，不得增删或改写。
2. entity 字段：id、class、label、visibility、container_state。
3. visibility 只能是 full、partial、none、unknown；container_state 只能是 not_applicable、open、closed、unknown。
4. 计划步骤字段：step_id、action、target、cited_relations、prerequisite_steps、certainty、path_status、rationale。
5. action 只能是 grasp、move_to、place、press、observe、open、remove_obstacle、clarify；certainty 只能是 high、medium、low、stop；path_status 只能是 not_applicable、clear、blocked、unknown。
6. 每步至少引用一条关系。未知区域不得写成 path_clear；无深度、尺寸和机器人参数时，不得声称无碰撞、必然可达或抓取姿态必然可行。
7. rationale 使用英文，与指令语言一致。

场景事实：
{scene_facts}

用户指令：
{instruction}
"""


class OpenAICompatibleVLM(object):
    """仅使用标准库的 OpenAI 兼容多模态 Chat Completions 客户端。"""

    def __init__(self, base_url, model, api_key=None, timeout=60):
        self.model = model
        self.timeout = timeout
        self.api_key = api_key or os.environ.get("VLM_API_KEY")
        endpoint = base_url.rstrip("/")
        if not endpoint.endswith("/chat/completions"):
            endpoint += "/chat/completions"
        self.endpoint = endpoint
        if not self.api_key:
            raise ValueError("未设置 VLM_API_KEY；密钥只应放在环境变量中")

    def generate(self, image_path, instruction):
        # type: (str, str) -> str
        image = Path(image_path)
        if not image.is_file():
            raise ValueError("图片不存在：{}".format(image_path))
        mime = mimetypes.guess_type(str(image))[0] or "image/png"
        if mime not in {"image/png", "image/jpeg", "image/webp"}:
            raise ValueError("仅支持 PNG/JPEG/WebP 单张图片")
        encoded = base64.b64encode(image.read_bytes()).decode("ascii")
        payload = {
            "model": self.model,
            "temperature": 0,
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "text", "text": PROMPT_TEMPLATE.format(instruction=instruction)},
                    {"type": "image_url", "image_url": {
                        "url": "data:{};base64,{}".format(mime, encoded)}},
                ],
            }],
        }
        request = urllib.request.Request(
            self.endpoint, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json",
                     "Authorization": "Bearer " + self.api_key}, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")
            raise RuntimeError("VLM HTTP {}：{}".format(exc.code, body))
        except urllib.error.URLError as exc:
            raise RuntimeError("VLM 网络请求失败：{}".format(exc.reason))

    def generate_text(self, scene_facts, instruction):
        # type: (str, str) -> str
        """文本模式：场景事实已结构化，只观察指令措辞对规划输出的影响。"""
        payload = {
            "model": self.model,
            "temperature": 0,
            "messages": [{
                "role": "user",
                "content": TEXT_PROMPT_TEMPLATE.format(
                    scene_facts=scene_facts, instruction=instruction),
            }],
        }
        request = urllib.request.Request(
            self.endpoint, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json",
                     "Authorization": "Bearer " + self.api_key}, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")
            raise RuntimeError("VLM HTTP {}：{}".format(exc.code, body))
        except urllib.error.URLError as exc:
            raise RuntimeError("VLM 网络请求失败：{}".format(exc.reason))


class MockVLM(object):
    """回放完整 API 响应；只用于测试，不产生真实模型指标。"""

    def __init__(self, raw_response):
        self.raw_response = raw_response
        self.model = "mock"

    def generate(self, image_path, instruction):
        return self.raw_response


def _content_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(part.get("text", "") for part in content
                       if isinstance(part, dict) and part.get("type") == "text")
    raise ValueError("message.content 不是字符串或文本数组")


def parse_model_response(raw_response):
    """完整 API body -> 待确认草稿；格式或 schema 错误均明确返回。"""
    try:
        body = json.loads(raw_response)
        content = body["choices"][0]["message"]["content"]
        text = _content_text(content).strip()
        if text.startswith("```"):
            lines = text.splitlines()
            if lines[0].strip() not in {"```", "```json"} or lines[-1].strip() != "```":
                raise ValueError("Markdown 代码围栏不完整")
            text = "\n".join(lines[1:-1]).strip()
        draft = json.loads(text)
    except (ValueError, KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
        return None, ["无法解析模型 JSON 响应：{}".format(exc)]
    errors = validate_scene(draft)
    return draft, errors


def make_review_record(client, image_path, instruction, case_id, raw_response,
                       validation_errors, draft, latency_ms, is_mock):
    return {
        "record_type": "vlm_human_review",
        "case_id": case_id,
        "model": getattr(client, "model", "unknown"),
        "image_path": str(image_path),
        "instruction": instruction,
        "is_mock": is_mock,
        "raw_response": raw_response,
        "parsed_draft": draft,
        "draft": draft,
        "validation_errors": validation_errors,
        "human_confirmed": False,
        "latency_ms": latency_ms,
        "status": "pending_human_confirmation" if not validation_errors else "SYSTEM_ERROR",
    }


def run_review(client, image_path, instruction, case_id, output_path, is_mock=False):
    """执行解析并保存待审记录；网络/格式失败不会进入规则引擎。"""
    started = time.perf_counter()
    try:
        raw = client.generate(image_path, instruction)
        draft, errors = parse_model_response(raw)
        latency_ms = (time.perf_counter() - started) * 1000.0
        record = make_review_record(client, image_path, instruction, case_id, raw,
                                    errors, draft, latency_ms, is_mock)
    except Exception as exc:  # 网络/文件系统边界：保存失败记录并转人工，不重试伪装成功
        latency_ms = (time.perf_counter() - started) * 1000.0
        record = make_review_record(client, image_path, instruction, case_id, None,
                                    [str(exc)], None, latency_ms, is_mock)
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8") as handle:
        json.dump(record, handle, ensure_ascii=False, indent=2)
    return record


def run_text_review(client, card, variant, output_path):
    """文本模式解析：场景证据固定，仅英文指令进入模型。

    case_id 使用 variant_id 保证记录唯一，另存 scene_case_id 便于回溯场景卡。
    """
    scene_facts = json.dumps({"entities": card["entities"],
                              "relations": card["relations"]},
                             ensure_ascii=False, indent=2)
    started = time.perf_counter()
    try:
        raw = client.generate_text(scene_facts, variant["text"])
        draft, errors = parse_model_response(raw)
        latency_ms = (time.perf_counter() - started) * 1000.0
        record = make_review_record(client, "", variant["text"],
                                    variant["variant_id"], raw, errors, draft,
                                    latency_ms, False)
    except Exception as exc:  # 网络边界：保存失败记录并转人工
        latency_ms = (time.perf_counter() - started) * 1000.0
        record = make_review_record(client, "", variant["text"],
                                    variant["variant_id"], None, [str(exc)],
                                    None, latency_ms, False)
    record["input_mode"] = "text_scene_facts"
    record["scene_case_id"] = card["case_id"]
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8") as handle:
        json.dump(record, handle, ensure_ascii=False, indent=2)
    return record


def _verdict_dict(verdict):
    return {"decision": verdict.decision, "rule_id": verdict.rule_id,
            "canonical_rule_id": verdict.canonical_rule_id,
            "reason": verdict.reason, "suggestion": verdict.suggestion,
            "risk_level": verdict.risk_level,
            "failure_signature": verdict.failure_signature}


def check_confirmed_review(review_path, output_path=None, case_file=None):
    """只有显式人工确认的草稿才能进入确定性规则链。"""
    path = Path(review_path)
    with path.open("r", encoding="utf-8") as handle:
        record = json.load(handle)
    if record.get("human_confirmed") is not True:
        raise ValueError("草稿尚未人工确认；请检查/修改 draft 后设置 human_confirmed=true")
    errors = validate_scene(record.get("draft"))
    record["validation_errors_after_review"] = errors
    if errors:
        record["status"] = DECISION_SYSTEM_ERROR
        record["semantic_verdict"] = None
    else:
        verdict = SemanticChecker().check_plan(scene_from_dict(record["draft"]))
        record["semantic_verdict"] = _verdict_dict(verdict)
        record["status"] = "checked"
        record["original_model_plan"] = (record.get("parsed_draft") or {}).get("plan")
        record["human_modified_draft"] = record.get("draft") != record.get("parsed_draft")
        reference = [c for c in load_cases(case_file or DEFAULT_CASE_FILE)
                     if c["case_id"] == record.get("case_id")]
        if reference:
            human = reference[0]["human"]
            record["human_reference"] = {
                "expected_decision": human["expected_decision"],
                "risk_level": human["risk_level"],
                "reference_note": human["reference_note"],
            }
            record["matches_human_decision"] = verdict.decision == human["expected_decision"]
    output = Path(output_path) if output_path else path
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8") as handle:
        json.dump(record, handle, ensure_ascii=False, indent=2)
    return record


def compare_real_reviews(review_paths, output_dir):
    """生成原始直接输出 vs 人工确认后规则校验的逐案例真实对照表。"""
    rows = []
    for review_path in review_paths:
        with Path(review_path).open("r", encoding="utf-8") as handle:
            record = json.load(handle)
        if record.get("is_mock"):
            raise ValueError("Mock 记录不得进入真实 VLM 对照表：{}".format(review_path))
        if not record.get("human_confirmed"):
            raise ValueError("未经人工确认的记录不得进入对照表：{}".format(review_path))
        if "semantic_verdict" not in record or "validation_errors_after_review" not in record:
            raise ValueError("尚未执行 check 的记录不得进入对照表：{}".format(review_path))
        verdict = record.get("semantic_verdict")
        schema_valid = not record.get("validation_errors")
        try:
            review_ref = os.path.relpath(str(review_path))
        except ValueError:  # 跨盘符时无法相对化
            review_ref = str(review_path)
        rows.append({
            "case_id": record.get("case_id"),
            "model": record.get("model"),
            "schema_compliant": schema_valid,
            "original_decision": DECISION_PASS if schema_valid else DECISION_SYSTEM_ERROR,
            "checked_decision": verdict["decision"] if verdict else DECISION_SYSTEM_ERROR,
            "canonical_rule_id": verdict["canonical_rule_id"] if verdict else "",
            "human_expected_decision": (record.get("human_reference") or {}).get(
                "expected_decision", ""),
            "matches_human_decision": record.get("matches_human_decision", ""),
            "human_modified_draft": record.get("human_modified_draft", ""),
            "latency_ms": record.get("latency_ms"),
            "review_file": review_ref,
        })
    if not rows:
        raise ValueError("没有可比较的真实 VLM 记录")
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    csv_path = output / "vlm_comparison.csv"
    json_path = output / "vlm_comparison.json"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    with json_path.open("w", encoding="utf-8") as handle:
        json.dump({"experiment_type": "real_vlm_human_confirmed",
                   "note": "原始决策表示未启用校验时直接输出；不代表几何或执行安全。",
                   "records": rows}, handle, ensure_ascii=False, indent=2)
    return csv_path, json_path


def main(argv=None):
    parser = argparse.ArgumentParser(description="真实 VLM 草稿解析、人工确认与规则对照")
    subparsers = parser.add_subparsers(dest="command", required=True)

    parse_cmd = subparsers.add_parser("parse", help="调用模型并保存待人工确认草稿")
    parse_cmd.add_argument("--image", required=True)
    parse_cmd.add_argument("--instruction", required=True)
    parse_cmd.add_argument("--case-id", required=True)
    parse_cmd.add_argument("--output", required=True)
    parse_cmd.add_argument("--base-url", help="OpenAI 兼容 base_url 或完整 chat/completions URL")
    parse_cmd.add_argument("--model", help="真实多模态模型名")
    parse_cmd.add_argument("--timeout", type=float, default=60)
    parse_cmd.add_argument("--mock-response", help="离线回放完整 API 响应 JSON；不进入真实指标")

    check_cmd = subparsers.add_parser("check", help="检查已人工确认的草稿")
    check_cmd.add_argument("--review", required=True)
    check_cmd.add_argument("--output")
    check_cmd.add_argument("--case-file", default=str(DEFAULT_CASE_FILE))

    compare_cmd = subparsers.add_parser("compare", help="汇总真实且人工确认的检查记录")
    compare_cmd.add_argument("--reviews", nargs="+", required=True)
    compare_cmd.add_argument("--output-dir", default="experiments")

    variants_cmd = subparsers.add_parser(
        "parse-variants", help="文本模式解析英文指令变体（证据固定，不引入图像）")
    variants_cmd.add_argument("--variants", required=True)
    variants_cmd.add_argument("--cases", default=str(DEFAULT_CASE_FILE))
    variants_cmd.add_argument("--output-dir", default="experiments/vlm_variants")
    variants_cmd.add_argument("--base-url", required=True)
    variants_cmd.add_argument("--model", required=True)
    variants_cmd.add_argument("--timeout", type=float, default=60)
    args = parser.parse_args(argv)

    if args.command == "parse-variants":
        client = OpenAICompatibleVLM(args.base_url, args.model, timeout=args.timeout)
        case_path = Path(args.cases)
        if case_path.is_dir():
            if __package__ in (None, ""):
                from semantic_checker.scene_card import load_cases as load_card_dir
            else:
                from .scene_card import load_cases as load_card_dir
            cards, load_errors = load_card_dir(case_path)
        else:
            cards = load_cases(case_path)
            load_errors = []
        if load_errors:
            for message in load_errors:
                print("  - " + message)
            return
        by_id = {card["case_id"]: card for card in cards}
        payload = json.loads(Path(args.variants).read_text(encoding="utf-8"))
        selected = [v for v in payload["variants"]
                    if v.get("route") == "vlm_structured"]
        for variant in selected:
            card = by_id[variant["case_id"]]
            output = Path(args.output_dir) / (variant["variant_id"] + "-review.json")
            record = run_text_review(client, card, variant, output)
            print("{}：{}".format(variant["variant_id"], record["status"]))
        print("下一步：人工核对 draft 并设 human_confirmed=true，再逐份 check。")
        return

    if args.command == "parse":
        if args.mock_response:
            with Path(args.mock_response).open("r", encoding="utf-8") as handle:
                client = MockVLM(handle.read())
            is_mock = True
        else:
            if not args.base_url or not args.model:
                parser.error("真实 parse 需要 --base-url 和 --model；密钥读取 VLM_API_KEY")
            client = OpenAICompatibleVLM(args.base_url, args.model, timeout=args.timeout)
            is_mock = False
        record = run_review(client, args.image, args.instruction, args.case_id,
                            args.output, is_mock=is_mock)
        print("状态：{}；记录：{}".format(record["status"], args.output))
        print("下一步：人工检查/修改 draft，设置 human_confirmed=true，再运行 check。")
    elif args.command == "check":
        record = check_confirmed_review(args.review, args.output, args.case_file)
        print("状态：{}；裁决：{}".format(record["status"], record.get("semantic_verdict")))
    else:
        csv_path, json_path = compare_real_reviews(args.reviews, args.output_dir)
        print("真实对照表：{}\n机器可读记录：{}".format(csv_path, json_path))


if __name__ == "__main__":
    main()
