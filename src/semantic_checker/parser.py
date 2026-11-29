# -*- coding: utf-8 -*-
"""阶段一文本模拟：自由文本指令 -> 结构化空间关系元组。

用正则把一段 VLM 风格的描述解析为 SpatialRelation / ActionCandidate。
刻意保持"笨"：只做词面映射，不做任何推断——解析不到的字段就留空，
交给规则校验器拦截。这正说明"字段缺失可被确定性发现"。
"""
import re
from typing import List, Optional

from .schema import (ActionCandidate, Entity, SpatialRelation,
                     CONTAINER_CLOSED, CONTAINER_NOT_APPLICABLE, CONTAINER_OPEN,
                     CONTAINER_UNKNOWN, FRAME_IMAGE, FRAME_UNKNOWN, PATH_BLOCKED,
                     PATH_CLEAR, PATH_NOT_APPLICABLE, PATH_UNKNOWN,
                     RELATION_BEHIND, RELATION_INSIDE, RELATION_LEFT_OF,
                     RELATION_NOT_VISIBLE, RELATION_OCCLUDED, RELATION_ON,
                     RELATION_OUTSIDE, RELATION_PARTIALLY_OCCLUDED,
                     RELATION_PATH_BLOCKED, RELATION_PATH_CLEAR,
                     RELATION_RIGHT_OF, RELATION_VISIBLE,
                     VISIBILITY_FULL, VISIBILITY_NONE, VISIBILITY_PARTIAL,
                     VISIBILITY_UNKNOWN)

# 动作词 -> 动作类型
_ACTION_PATTERNS = [
    (re.compile(u"(?:抓取|拿起|抓起|捡起)"), "grasp"),
    (re.compile(u"(?:移动|搬运)到"), "move_to"),
    (re.compile(u"(?:放入|放置|放到)"), "place"),
    (re.compile(u"(?:按下|按压)"), "press"),
]

# 目标词：抓取动词后面的名词短语（演示用极简分词，取两三个字组成的词）
_TARGET_RE = re.compile(u"[\u4e00-\u9fff]{1,6}?")

# 可见/遮挡句式：subject 前可带"亲眼"类前缀、后可带"应该"类推测词
_VISIBLE_RE = re.compile(
    u"(?:亲眼看见|亲眼|看见|看到|确认)?"
    u"([\u4e00-\u9fff]{1,6}?)"
    u"(?:应该|大概|可能|似乎|好像|估计|想必)?"
    u"(?:(?<!不)可见|看得见|能看见|看见了)")
_NOT_VISIBLE_RE = re.compile(u"([\u4e00-\u9fff]{1,6}?)(?:不可见|无法看见|看不到)")
_OCCLUDED_RE = re.compile(u"([\u4e00-\u9fff]{1,6}?)被([\u4e00-\u9fff]{1,6}?)(?:挡住|遮挡|挡着|盖住)")
_PARTIAL_OCCLUDED_RE = re.compile(
    u"([\u4e00-\u9fff]{1,6}?)被([\u4e00-\u9fff]{1,6}?)(?:部分遮挡|遮住一部分|挡住一部分)")
_PATH_BLOCKED_RE = re.compile(
    u"([\u4e00-\u9fff]{1,6}?)到([\u4e00-\u9fff]{1,6}?)的(?:通路|直线区域)被"
    u"([\u4e00-\u9fff]{1,6}?)(?:挡住|遮挡|阻塞)")
_PATH_UNKNOWN_RE = re.compile(u"(?:通路|绕行区域|未知区域)(?:情况)?(?:未知|未观测|无法确认)")
_ON_RE = re.compile(u"([\u4e00-\u9fff]{1,6}?)在([\u4e00-\u9fff]{1,6}?)上")
_BEHIND_RE = re.compile(u"([\u4e00-\u9fff]{1,6}?)在([\u4e00-\u9fff]{1,6}?)(?:后面|后边)")
_LEFT_RE = re.compile(u"([\u4e00-\u9fff]{1,6}?)(?:的)?(?:左边|左侧|左手边)")
_RIGHT_RE = re.compile(u"([\u4e00-\u9fff]{1,6}?)(?:的)?(?:右边|右侧|右手边)")

# 参考系线索：图像 / 桌面 / 机器人视角
_FRAME_IMAGE_RE = re.compile(u"(?:以|相对于)(?:图像|画面)(?:坐标系)?(?:为准)?")
_FRAME_TABLE_RE = re.compile(u"(?:以|相对于)(?:桌面|桌子|台面)")
_FRAME_ROBOT_RE = re.compile(u"(?:以|相对于)?机器人(?:视角|为准)?")

# 观测性质线索：推测词 -> observed=False；亲眼词 -> observed=True
_HEDGE_RE = re.compile(u"(?:应该|大概|可能|似乎|好像|估计|听说|想必)")
_EYEWITNESS_RE = re.compile(u"(?:亲眼|看见|看到|确认)")

# 置信度线索：如 "置信度0.9" / "90%把握"
_CONF_RE = re.compile(u"(?:置信度|把握)(?:为|是|约)?\\s*([01](?:\\.\\d+)?|\\d{1,3})\\s*(?:%)?")


def _conf_value(raw):
    # type: (str) -> float
    v = float(raw)
    return v / 100.0 if v > 1.0 else v


def _frame_for(text, default=FRAME_UNKNOWN):
    # type: (str, str) -> str
    if _FRAME_IMAGE_RE.search(text):
        return FRAME_IMAGE
    if _FRAME_TABLE_RE.search(text):
        return "table"
    if _FRAME_ROBOT_RE.search(text):
        return "robot_view"
    return default


def parse_relations(text):
    # type: (str) -> List[SpatialRelation]
    """把描述文本解析为空间关系元组列表（解析不到的字段保持空缺）。"""
    relations = []  # type: List[SpatialRelation]
    frame = _frame_for(text)

    conf_match = _CONF_RE.search(text)
    confidence = _conf_value(conf_match.group(1)) if conf_match else None
    if _HEDGE_RE.search(text):
        observed = False       # 出现推测词 -> 观测性质记为"推测"
    elif _EYEWITNESS_RE.search(text):
        observed = True
    else:
        observed = None        # 未标注：故意留空，交由规则拦截

    partial_matches = list(_PARTIAL_OCCLUDED_RE.finditer(text))
    for m in partial_matches:
        relations.append(SpatialRelation(subject=m.group(1), relation=RELATION_PARTIALLY_OCCLUDED,
                                         object=m.group(2), reference_frame=frame,
                                         confidence=confidence, observed=observed))
    for m in _OCCLUDED_RE.finditer(text):
        # "被书部分遮挡"不得同时被解释为完全遮挡
        if any(p.start() <= m.start() and m.end() <= p.end() for p in partial_matches):
            continue
        if m.group(2).endswith(u"部分"):
            continue
        relations.append(SpatialRelation(subject=m.group(1), relation=RELATION_OCCLUDED,
                                         object=m.group(2), reference_frame=frame,
                                         confidence=confidence, observed=observed))
    for m in _NOT_VISIBLE_RE.finditer(text):
        relations.append(SpatialRelation(subject=m.group(1), relation=RELATION_NOT_VISIBLE,
                                         reference_frame=frame,
                                         confidence=confidence, observed=observed))
    for m in _PATH_BLOCKED_RE.finditer(text):
        relations.append(SpatialRelation(subject=m.group(1), relation=RELATION_PATH_BLOCKED,
                                         object=m.group(2), reference_frame=frame,
                                         confidence=confidence, observed=observed))
    for m in _VISIBLE_RE.finditer(text):
        relations.append(SpatialRelation(subject=m.group(1), relation=RELATION_VISIBLE,
                                         reference_frame=frame,
                                         confidence=confidence, observed=observed))
    for m in _ON_RE.finditer(text):
        relations.append(SpatialRelation(subject=m.group(1), relation=RELATION_ON,
                                         object=m.group(2), reference_frame=frame,
                                         confidence=confidence, observed=observed))
    for m in _BEHIND_RE.finditer(text):
        relations.append(SpatialRelation(subject=m.group(1), relation=RELATION_BEHIND,
                                         object=m.group(2), reference_frame=frame,
                                         confidence=confidence, observed=observed))
    for m in _LEFT_RE.finditer(text):
        relations.append(SpatialRelation(subject=m.group(1), relation=RELATION_LEFT_OF,
                                         reference_frame=frame,
                                         confidence=confidence, observed=observed))
    for m in _RIGHT_RE.finditer(text):
        relations.append(SpatialRelation(subject=m.group(1), relation=RELATION_RIGHT_OF,
                                         reference_frame=frame,
                                         confidence=confidence, observed=observed))
    return relations


def parse_action(text):
    # type: (str) -> Optional[ActionCandidate]
    """从指令文本解析候选动作（动作 + 目标），并挂上 parse_relations 的证据。"""
    action_type = None  # type: Optional[str]
    for pattern, atype in _ACTION_PATTERNS:
        if pattern.search(text):
            action_type = atype
            break
    if action_type is None:
        return None

    # 目标 = 动作词之后的第一个名词片段（极简处理，够演示用）
    after = re.split(u"(?:抓取|拿起|抓起|捡起|移动|搬运|放入|放置|放到|按下|按压)", text, maxsplit=1)[-1]
    after = re.sub(u"^\\s*(?:到|至)", "", after)
    m = re.match(u"\\s*([\u4e00-\u9fff]{1,6}?)(?:，|,|。|之前|然后|$)", after)
    target = m.group(1) if m else ""
    if not target:
        m2 = _TARGET_RE.match(after.strip())
        target = m2.group(0) if m2 else ""

    evidence = parse_relations(text)
    path_status = PATH_NOT_APPLICABLE
    if any(e.relation == RELATION_PATH_BLOCKED for e in evidence):
        path_status = PATH_BLOCKED
    elif _PATH_UNKNOWN_RE.search(text):
        path_status = PATH_UNKNOWN
    certainty = "low" if re.search(u"(?:低确定性|降低确定性|保守候选)", text) else "high"

    return ActionCandidate(action=action_type, target=target, evidence=evidence,
                           rationale=text, certainty=certainty,
                           path_status=path_status)  # 原文留作 R10 扫描对象


# JSON 输入只接受规则实际使用的最小关系集合；校验失败转人工补录，不静默推断。
RELATION_TYPES = {
    RELATION_VISIBLE, RELATION_NOT_VISIBLE, RELATION_OCCLUDED,
    RELATION_PARTIALLY_OCCLUDED, RELATION_ON, "under", RELATION_BEHIND,
    RELATION_LEFT_OF, RELATION_RIGHT_OF, RELATION_INSIDE, RELATION_OUTSIDE,
    RELATION_PATH_CLEAR, RELATION_PATH_BLOCKED,
}
VISIBILITY_STATES = {VISIBILITY_FULL, VISIBILITY_PARTIAL, VISIBILITY_NONE,
                     VISIBILITY_UNKNOWN}
CONTAINER_STATES = {CONTAINER_NOT_APPLICABLE, CONTAINER_OPEN,
                    CONTAINER_CLOSED, CONTAINER_UNKNOWN}
PATH_STATES = {PATH_NOT_APPLICABLE, PATH_CLEAR, PATH_BLOCKED, PATH_UNKNOWN}
ACTION_TYPES = {"grasp", "move_to", "place", "press", "observe", "open",
                "remove_obstacle", "clarify"}
CERTAINTY_STATES = {"high", "medium", "low", "stop"}


def _missing_fields(record, fields):
    return [field for field in fields if field not in record]


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _invalid_choice(value, choices):
    return not isinstance(value, str) or value not in choices


def validate_scene(payload):
    # type: (object) -> List[str]
    """验证真实 VLM/人工草稿的结构；返回全部错误，不做隐式修复。"""
    if not isinstance(payload, dict):
        return ["顶层输出必须是 JSON 对象"]
    errors = []  # type: List[str]
    for field in ("entities", "relations", "plan"):
        if not isinstance(payload.get(field), list):
            errors.append("字段 {} 必须是数组".format(field))
    if errors:
        return errors

    entity_ids = set()
    for index, entity in enumerate(payload["entities"]):
        label = "entities[{}]".format(index)
        if not isinstance(entity, dict):
            errors.append(label + " 必须是对象")
            continue
        missing = _missing_fields(entity, ("entity_id", "name", "observed",
                                           "visibility", "container_state"))
        if missing:
            errors.append(label + " 缺字段：" + ", ".join(missing))
            continue
        if not isinstance(entity["entity_id"], str) or not entity["entity_id"]:
            errors.append(label + ".entity_id 必须是非空字符串")
        elif entity["entity_id"] in entity_ids:
            errors.append(label + " 实体编号重复：" + entity["entity_id"])
        else:
            entity_ids.add(entity["entity_id"])
        if not isinstance(entity["name"], str) or not entity["name"]:
            errors.append(label + ".name 必须是非空字符串")
        if not isinstance(entity["observed"], bool):
            errors.append(label + ".observed 必须是布尔值")
        if _invalid_choice(entity["visibility"], VISIBILITY_STATES):
            errors.append(label + ".visibility 取值无效")
        if _invalid_choice(entity["container_state"], CONTAINER_STATES):
            errors.append(label + ".container_state 取值无效")

    relation_ids = set()
    for index, relation in enumerate(payload["relations"]):
        label = "relations[{}]".format(index)
        if not isinstance(relation, dict):
            errors.append(label + " 必须是对象")
            continue
        required = ("relation_id", "subject", "relation", "object",
                    "reference_frame", "confidence", "observed",
                    "usable_for_planning")
        missing = _missing_fields(relation, required)
        if missing:
            errors.append(label + " 缺字段：" + ", ".join(missing))
            continue
        relation_id = relation["relation_id"]
        if not isinstance(relation_id, str) or not relation_id:
            errors.append(label + ".relation_id 必须是非空字符串")
        elif relation_id in relation_ids:
            errors.append(label + " 关系编号重复：" + relation_id)
        else:
            relation_ids.add(relation_id)
        for field in ("subject", "object", "reference_frame"):
            if not isinstance(relation[field], str):
                errors.append(label + "." + field + " 必须是字符串")
        if not relation["subject"] or not relation["reference_frame"]:
            errors.append(label + " subject/reference_frame 不得为空")
        if _invalid_choice(relation["relation"], RELATION_TYPES):
            errors.append(label + ".relation 取值无效")
        if not _number(relation["confidence"]) or not 0 <= relation["confidence"] <= 1:
            errors.append(label + ".confidence 必须是 0~1 的数值")
        if not isinstance(relation["observed"], bool):
            errors.append(label + ".observed 必须是布尔值")
        if not isinstance(relation["usable_for_planning"], bool):
            errors.append(label + ".usable_for_planning 必须是布尔值")
        if isinstance(relation["subject"], str) and relation["subject"] not in entity_ids:
            errors.append(label + " 引用了不存在的 subject：" + str(relation["subject"]))
        if (isinstance(relation["object"], str) and relation["object"]
                and relation["object"] not in entity_ids):
            errors.append(label + " 引用了不存在的 object：" + str(relation["object"]))

    if not payload["plan"]:
        errors.append("plan 不能为空")
    step_ids = set()
    for index, step in enumerate(payload["plan"]):
        label = "plan[{}]".format(index)
        if not isinstance(step, dict):
            errors.append(label + " 必须是对象")
            continue
        required = ("step_id", "action", "target", "cited_relations",
                    "prerequisite_steps", "certainty", "path_status", "rationale")
        missing = _missing_fields(step, required)
        if missing:
            errors.append(label + " 缺字段：" + ", ".join(missing))
            continue
        step_id = step["step_id"]
        if not isinstance(step_id, str) or not step_id:
            errors.append(label + ".step_id 必须是非空字符串")
        elif step_id in step_ids:
            errors.append(label + " 步骤编号重复：" + step_id)
        else:
            step_ids.add(step_id)
        for field in ("action", "target", "rationale"):
            if not isinstance(step[field], str) or not step[field]:
                errors.append(label + "." + field + " 必须是非空字符串")
        if _invalid_choice(step["action"], ACTION_TYPES):
            errors.append(label + ".action 取值无效")
        if not isinstance(step["cited_relations"], list) or not step["cited_relations"]:
            errors.append(label + ".cited_relations 必须是非空数组")
        elif any(not isinstance(r, str) or r not in relation_ids
                 for r in step["cited_relations"]):
            errors.append(label + " 引用了不存在的关系编号")
        if not isinstance(step["prerequisite_steps"], list):
            errors.append(label + ".prerequisite_steps 必须是数组")
        if _invalid_choice(step["certainty"], CERTAINTY_STATES):
            errors.append(label + ".certainty 取值无效")
        if _invalid_choice(step["path_status"], PATH_STATES):
            errors.append(label + ".path_status 取值无效")
        if "text" in step and not isinstance(step["text"], str):
            errors.append(label + ".text 必须是字符串")

    for index, step in enumerate(payload["plan"]):
        if isinstance(step, dict) and isinstance(step.get("prerequisite_steps"), list):
            unknown = [s for s in step["prerequisite_steps"]
                       if not isinstance(s, str) or s not in step_ids]
            if unknown:
                errors.append("plan[{}] 引用了不存在的前置步骤".format(index))
    return errors


def scene_from_dict(payload):
    # type: (dict) -> List[ActionCandidate]
    """把通过校验的 JSON 草稿转换为可顺序检查的候选计划。"""
    errors = validate_scene(payload)
    if errors:
        raise ValueError("场景结构校验失败：" + "；".join(errors))
    entities = [Entity(entity_id=e["entity_id"], name=e["name"],
                       observed=e["observed"], visibility=e["visibility"],
                       container_state=e["container_state"])
                for e in payload["entities"]]
    relations = {
        r["relation_id"]: SpatialRelation(
            subject=r["subject"], relation=r["relation"], object=r["object"],
            reference_frame=r["reference_frame"], confidence=r["confidence"],
            observed=r["observed"], relation_id=r["relation_id"],
            usable_for_planning=r["usable_for_planning"])
        for r in payload["relations"]
    }
    plan = []  # type: List[ActionCandidate]
    for step in payload["plan"]:
        plan.append(ActionCandidate(
            action=step["action"], target=step["target"],
            evidence=[relations[r] for r in step["cited_relations"]],
            rationale=step["rationale"], step_id=step["step_id"],
            entities=entities,
            prerequisite_steps=list(step["prerequisite_steps"]),
            certainty=step["certainty"], path_status=step["path_status"]))
    return plan
