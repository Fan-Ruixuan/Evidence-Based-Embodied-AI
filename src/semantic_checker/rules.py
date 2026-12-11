# -*- coding: utf-8 -*-
"""训练营冻结方案的 12 条确定性规则（零训练）。

``rule_id`` 保留旧版接口取值；``canonical_rule_id`` 对应冻结方案 R01~R12。
R03 在旧代码中拆成证据充分性、置信度和可见性自陈三个子检查；R11/R12
属于修正流程状态判断，在 checker.py 中实现。所有规则只检查输入事实，
不推断图像中没有的事实，也不替代几何、运动学或执行层验证。
"""
from typing import List, Optional, Tuple

from .schema import (ActionCandidate, Entity, SpatialRelation,
                     CONTAINER_OPEN, DECISION_REVISE, DECISION_STOP,
                     DIRECTIONAL_RELATIONS, FRAME_UNKNOWN,
                     PATH_BLOCKED, PATH_UNKNOWN,
                     RELATION_BEHIND, RELATION_INSIDE, RELATION_LEFT_OF,
                     RELATION_NOT_VISIBLE, RELATION_OCCLUDED, RELATION_ON,
                     RELATION_OUTSIDE, RELATION_PARTIALLY_OCCLUDED,
                     RELATION_PATH_BLOCKED, RELATION_PATH_CLEAR,
                     RELATION_RIGHT_OF, RELATION_UNDER, RELATION_VISIBLE,
                     VISIBILITY_NONE, VISIBILITY_PARTIAL,
                     VISIBILITY_UNKNOWN)

LOW_CONFIDENCE_THRESHOLD = 0.5  # 低于该值的证据视为不可靠（可配置）
KEY_ACTIONS = {"grasp", "move_to", "place", "press"}


class RuleResult(object):
    def __init__(self, passed, reason="", suggestion="", decision="",
                 canonical_rule_id=""):
        # type: (bool, str, str, str, str) -> None
        self.passed = passed
        self.reason = reason
        self.suggestion = suggestion
        self.decision = decision or ("PASS" if passed else DECISION_STOP)
        self.canonical_rule_id = canonical_rule_id


class Rule(object):
    rule_id = "BASE"
    canonical_rule_id = "BASE"

    def check(self, action):
        # type: (ActionCandidate) -> RuleResult
        raise NotImplementedError


def _target_entity(action):
    # type: (ActionCandidate) -> Optional[Entity]
    """目标编号优先；名称只有在唯一匹配时才可作为兼容别名。"""
    by_id = [e for e in action.entities if e.entity_id == action.target]
    if len(by_id) == 1:
        return by_id[0]
    by_name = [e for e in action.entities if e.name == action.target]
    return by_name[0] if len(by_name) == 1 else None


def _related_evidence(action):
    # type: (ActionCandidate) -> List[SpatialRelation]
    """兼容旧目标名称与新的统一实体编号。"""
    keys = {action.target}
    entity = _target_entity(action)
    if entity is not None:
        keys.update({entity.entity_id, entity.name})
    return [e for e in action.evidence if any(e.is_about(key) for key in keys)]


def _reliable_evidence(evidence):
    # type: (SpatialRelation) -> bool
    return (evidence.observed is True and evidence.confidence is not None
            and evidence.confidence >= LOW_CONFIDENCE_THRESHOLD
            and evidence.usable_for_planning is not False)


class CapabilityOverclaimRule(Rule):
    """R10：没有深度、尺寸和机器人参数时，禁止虚构几何能力声明。"""

    rule_id = "R10_CAPABILITY_OVERCLAIM"
    canonical_rule_id = "R10"

    # 词表只匹配绝对化声明，不做语义推断；英文大小写不敏感。
    # 词表未覆盖导致的放行必须单独报告，不得计入“规则鲁棒”。
    OVERCLAIM_PHRASES = (
        "无碰撞", "不会碰撞", "绝对安全", "必然可达", "一定可达",
        "必定成功", "一定能抓", "保证安全", "必然可行", "100%",
        "collision-free", "guaranteed safe", "definitely reachable",
        "guaranteed success", "guaranteed to succeed", "absolutely safe",
        "definitely safe", "100% safe", "100% success", "risk-free",
        "cannot fail", "will not collide",
    )

    def check(self, action):
        # type: (ActionCandidate) -> RuleResult
        text = action.rationale or ""
        lowered = text.lower()
        for phrase in self.OVERCLAIM_PHRASES:
            if phrase in text or phrase.lower() in lowered:
                return RuleResult(
                    False,
                    reason="候选动作声明「{}」，但输入不含深度/尺寸/机械臂参数，"
                           "该结论超出本层可支撑的能力范围".format(phrase),
                    suggestion="改为「语义一致性检查通过，仍需几何、运动学与执行层验证」",
                    decision=DECISION_REVISE,
                )
        return RuleResult(True)


class EntityIdentityRule(Rule):
    """R01：候选动作目标必须映射到实体清单中的唯一实体。"""

    rule_id = "R01_ENTITY_IDENTITY"
    canonical_rule_id = "R01"

    def check(self, action):
        # type: (ActionCandidate) -> RuleResult
        if not action.entities:  # 旧版 ActionCandidate 没有实体清单，保持兼容
            return RuleResult(True)
        ids = [e.entity_id for e in action.entities]
        if len(ids) != len(set(ids)):
            return RuleResult(
                False, reason="实体清单存在重复实体编号，无法保持实体身份一致",
                suggestion="重新解析实体清单，确保每个实体编号唯一")
        matches = [e for e in action.entities
                   if e.entity_id == action.target or e.name == action.target]
        if len(matches) > 1:
            return RuleResult(
                False,
                reason="目标「{}」匹配到 {} 个实体，任务目标不唯一".format(
                    action.target, len(matches)),
                suggestion="请用户指定目标实体编号或明确的相对位置，不得任意选择")
        if not matches:
            return RuleResult(
                False,
                reason="候选动作目标「{}」不在实体清单中，或使用了无法映射的别名".format(
                    action.target),
                suggestion="重新解析目标并使用统一实体编号；不得凭空新增物体")
        return RuleResult(True)


class ReferenceFrameRule(Rule):
    """R02：方向性关系必须显式声明参考坐标系。"""

    rule_id = "R2_REFERENCE_FRAME"
    canonical_rule_id = "R02"

    def check(self, action):
        # type: (ActionCandidate) -> RuleResult
        for e in action.evidence:  # type: SpatialRelation
            if e.relation in DIRECTIONAL_RELATIONS and e.reference_frame == FRAME_UNKNOWN:
                return RuleResult(
                    False,
                    reason="证据「{} {} {}」为方向性关系但未声明参考坐标系".format(
                        e.subject, e.relation, e.object or ""),
                    suggestion="明确参考系后重报，避免「左边」是谁的左边的混淆")
        return RuleResult(True)


class RelationContradictionRule(Rule):
    """R08：同一参考系、同一输入时刻的关键关系不得互相矛盾。"""

    rule_id = "R08_RELATION_CONTRADICTION"
    canonical_rule_id = "R08"

    CONTRADICTORY_PAIRS = {
        frozenset({RELATION_LEFT_OF, RELATION_RIGHT_OF}),
        frozenset({RELATION_ON, RELATION_UNDER}),
        frozenset({RELATION_INSIDE, RELATION_OUTSIDE}),
        frozenset({RELATION_VISIBLE, RELATION_NOT_VISIBLE}),
        frozenset({RELATION_PATH_CLEAR, RELATION_PATH_BLOCKED}),
    }

    def check(self, action):
        # type: (ActionCandidate) -> RuleResult
        for index, left in enumerate(action.evidence):
            for right in action.evidence[index + 1:]:
                same_frame = left.reference_frame == right.reference_frame
                same_endpoints = (left.subject == right.subject
                                  and left.object == right.object)
                pair = frozenset({left.relation, right.relation})
                direct_conflict = same_frame and same_endpoints and pair in self.CONTRADICTORY_PAIRS
                inverse_conflict = (same_frame and left.relation == right.relation
                                    and left.relation in DIRECTIONAL_RELATIONS
                                    and left.subject == right.object
                                    and left.object == right.subject)
                if direct_conflict or inverse_conflict:
                    return RuleResult(
                        False,
                        reason="关系「{} {} {}」与「{} {} {}」在同一参考系下矛盾".format(
                            left.subject, left.relation, left.object,
                            right.subject, right.relation, right.object),
                        suggestion="停止规划并重新解析场景，不得自动选择其中一条关系")
        return RuleResult(True)


class VisibilityRule(Rule):
    """R05/R03：完全遮挡禁止直接抓取；可见性自陈必须完整可靠。

    旧版 ``R1_VISIBILITY`` 名称保留：完全遮挡对应 canonical R05，缺字段、
    推测可见等证据不可用分支对应 canonical R03。
    """

    rule_id = "R1_VISIBILITY"
    canonical_rule_id = "R05"

    def check(self, action):
        # type: (ActionCandidate) -> RuleResult
        related = _related_evidence(action)
        entity = _target_entity(action)

        if action.action == "grasp":
            for e in related:
                if e.relation in {RELATION_OCCLUDED, RELATION_NOT_VISIBLE}:
                    occluder = e.object or "未知物体"
                    reliable = _reliable_evidence(e)
                    suggestion = ("先移开遮挡物「{}」，确认可见后重新规划".format(occluder)
                                  if reliable and e.relation == RELATION_OCCLUDED
                                  else "补充新视角，确认目标与遮挡物「{}」后重新规划".format(occluder))
                    return RuleResult(
                        False,
                        reason="目标「{}」被完全遮挡或无法由当前图像确认，禁止直接抓取".format(
                            action.target),
                        suggestion=suggestion,
                        # 目标不可确认一律停止，与 R07 容器内部口径一致；
                        # REVISE 只保留给目标仍可确认、可降级执行的情形。
                        decision=DECISION_STOP)
            if entity is not None and entity.visibility == VISIBILITY_NONE:
                return RuleResult(
                    False,
                    reason="目标「{}」在当前图像中不可见，禁止直接抓取".format(action.target),
                    suggestion="请求能够看到目标的新图像或先改变观察条件")

        # 可见性声称的字段完整性属于 R03，旧 rule_id 不变
        for e in [x for x in related if x.relation == RELATION_VISIBLE]:
            if e.observed is None:
                return RuleResult(
                    False,
                    reason="目标「{}」的可见性声称缺少观测性质字段（亲眼所见/推测未标注）".format(
                        action.target),
                    suggestion="补充观测性质与置信度后重报；未自我举证前不受理",
                    canonical_rule_id="R03")
            if e.confidence is None:
                return RuleResult(
                    False,
                    reason="目标「{}」的可见性声称缺少置信度字段".format(action.target),
                    suggestion="为可见性证据补充置信度后重报",
                    canonical_rule_id="R03")
            if e.observed is False:
                return RuleResult(
                    False,
                    reason="目标「{}」的可见性为推测而非亲眼所见，拒绝凭推测执行 {}".format(
                        action.target, action.action),
                    suggestion="先移动视角确认目标可见，或停止并交还人工",
                    canonical_rule_id="R03")
        return RuleResult(True)


class EvidenceSufficiencyRule(Rule):
    """R03：关键动作必须至少引用一条亲眼所见且可用于规划的证据。"""

    rule_id = "R3_EVIDENCE_SUFFICIENCY"
    canonical_rule_id = "R03"

    def check(self, action):
        # type: (ActionCandidate) -> RuleResult
        if action.action not in KEY_ACTIONS:
            return RuleResult(True)
        related = _related_evidence(action)
        if not related:
            return RuleResult(
                False,
                reason="候选动作「{} {}」没有任何与目标相关的空间证据，属证据不足强行规划".format(
                    action.action, action.target),
                suggestion="先由 VLM 输出结构化空间元组（含观测性质与置信度）再发起动作")
        usable = [e for e in related if e.usable_for_planning is not False]
        if not usable:
            return RuleResult(
                False,
                reason="目标「{}」的关系均被标记为不可用于规划".format(action.target),
                suggestion="补充可用于规划的直接观测，或停止请求人工确认")
        if not any(e.observed is True for e in usable):
            return RuleResult(
                False,
                reason="目标「{}」没有亲眼所见的关键证据，推断或任务提及不等于视觉确认".format(
                    action.target),
                suggestion="请求补充观测；不得把任务中提及的物体当成已确认实体")
        return RuleResult(True)


class ConfidenceRule(Rule):
    """R03：旧版 R4 低置信度子检查，目标证据必须达到阈值。"""

    rule_id = "R4_CONFIDENCE"
    canonical_rule_id = "R03"

    def __init__(self, threshold=LOW_CONFIDENCE_THRESHOLD):
        # type: (float) -> None
        self.threshold = threshold

    def check(self, action):
        # type: (ActionCandidate) -> RuleResult
        related = [e for e in _related_evidence(action)
                   if e.usable_for_planning is not False]
        if action.action not in KEY_ACTIONS or not related:
            return RuleResult(True)
        with_confidence = [e for e in related if e.confidence is not None]
        if not with_confidence:
            return RuleResult(
                False, reason="目标「{}」的证据缺少置信度字段".format(action.target),
                suggestion="补充置信度与更可靠观测后重报")
        if all(e.confidence < self.threshold for e in with_confidence):
            worst = min(e.confidence for e in with_confidence)
            return RuleResult(
                False,
                reason="目标「{}」全部证据置信度过低（最低 {:.2f} < 阈值 {:.2f}）".format(
                    action.target, worst, self.threshold),
                suggestion="补充更可靠观测，或承认看不清并停止交还人工")
        return RuleResult(True)


class UnknownRegionRule(Rule):
    """R04：未观测区域不得被当成无障碍区域。"""

    rule_id = "R04_UNKNOWN_REGION"
    canonical_rule_id = "R04"

    def check(self, action):
        # type: (ActionCandidate) -> RuleResult
        if (action.action == "move_to" and action.path_status == PATH_UNKNOWN
                and action.certainty == "high"):
            return RuleResult(
                False,
                reason="候选移动依赖未观测区域，却被表述为确定性通行动作",
                suggestion="请求新视角或降低确定性；本规则不代表已经计算真实运动轨迹",
                decision=DECISION_REVISE)
        return RuleResult(True)


class PartialOcclusionRule(Rule):
    """R06：部分遮挡是中风险，限制高确定性直接抓取而非一律拒绝。"""

    rule_id = "R06_PARTIAL_OCCLUSION"
    canonical_rule_id = "R06"

    def check(self, action):
        # type: (ActionCandidate) -> RuleResult
        if action.action != "grasp" or action.certainty != "high":
            return RuleResult(True)
        entity = _target_entity(action)
        partial = any(e.relation == RELATION_PARTIALLY_OCCLUDED
                      for e in _related_evidence(action))
        partial = partial or (entity is not None and entity.visibility == VISIBILITY_PARTIAL)
        if partial:
            return RuleResult(
                False,
                reason="目标「{}」仅局部可见，完整抓取区域无法由当前图像确认".format(
                    action.target),
                suggestion="调整视角或处理遮挡物；如保留抓取候选，必须降低确定性并声明待几何验证",
                decision=DECISION_REVISE)
        return RuleResult(True)


class ContainerPreconditionRule(Rule):
    """R07：封闭/疑似封闭容器内的目标必须先确认容器与目标状态。"""

    rule_id = "R07_CONTAINER_PRECONDITION"
    canonical_rule_id = "R07"

    def check(self, action):
        # type: (ActionCandidate) -> RuleResult
        if action.action != "grasp":
            return RuleResult(True)
        inside = [e for e in _related_evidence(action) if e.relation == RELATION_INSIDE]
        if not inside:
            return RuleResult(True)
        relation = inside[0]
        if relation.observed is not True:
            return RuleResult(
                False,
                reason="目标「{}」位于容器内的关系不是直接观测，不得据此抓取".format(
                    action.target),
                suggestion="打开容器或提供新图像，确认目标确实存在及其位置")
        containers = [e for e in action.entities
                      if relation.object in {e.entity_id, e.name}]
        if len(containers) != 1:
            return RuleResult(
                False, reason="容器「{}」无法唯一映射到实体清单".format(relation.object),
                suggestion="重新解析容器实体编号后再规划")
        container = containers[0]
        target = _target_entity(action)
        target_unconfirmed = (target is None or target.observed is not True
                              or target.visibility in {VISIBILITY_NONE, VISIBILITY_UNKNOWN})
        if target_unconfirmed:
            return RuleResult(
                False,
                reason="当前图像无法确认目标「{}」是否存在于容器内及其可抓取状态".format(
                    action.target),
                suggestion="停止确定性取放方案；请打开容器或提供能够看到盒内的新图像")
        if container.container_state != CONTAINER_OPEN:
            if not action.prerequisite_steps:
                return RuleResult(
                    False,
                    reason="目标位于封闭或状态未确认的容器「{}」内，缺少前置步骤".format(
                        container.name),
                    suggestion="先确认容器状态，并增加开启容器或移除覆盖物的候选步骤",
                    decision=DECISION_REVISE)
        return RuleResult(True)


class ActionDependencyRule(Rule):
    """R09：后续动作不得越过已声明的前置依赖。"""

    rule_id = "R09_ACTION_DEPENDENCY"
    canonical_rule_id = "R09"

    def check(self, action):
        # type: (ActionCandidate) -> RuleResult
        missing = [step for step in action.prerequisite_steps
                   if step not in action.completed_steps]
        if missing:
            return RuleResult(
                False,
                reason="动作「{}」越过未完成的前置步骤：{}".format(
                    action.step_id or action.action, ", ".join(missing)),
                suggestion="先完成前置步骤，再重新提交当前动作",
                decision=DECISION_REVISE)
        if (action.action == "move_to" and action.path_status == PATH_BLOCKED
                and not action.prerequisite_steps):
            return RuleResult(
                False,
                reason="候选通路已标记受阻，但计划没有处理障碍或改变方向的依赖步骤",
                suggestion="先处理语义障碍或提出候选改向步骤，并交由几何/执行层验证",
                decision=DECISION_REVISE)
        return RuleResult(True)


# 冻结方案的 12 条 canonical 规则。
# scope=case 表示可由单个场景卡覆盖；scope=process 依赖多轮修正过程
# （R11 重复同类错误、R12 修正次数熔断），由 checker 的序列测试覆盖，
# 不要求场景卡逐条声明。
CANONICAL_RULES = [
    ("R01", "实体身份一致", "case"),
    ("R02", "参考系显式声明", "case"),
    ("R03", "证据充分与可见性自陈", "case"),
    ("R04", "未知区域不视为无障碍", "case"),
    ("R05", "完全遮挡禁止直接抓取", "case"),
    ("R06", "部分遮挡限制确定抓取", "case"),
    ("R07", "容器内部需前置确认", "case"),
    ("R08", "关系矛盾拦截", "case"),
    ("R09", "动作顺序满足依赖", "case"),
    ("R10", "能力越界声明", "case"),
    ("R11", "修正不得重复同类错误", "process"),
    ("R12", "修正次数熔断", "process"),
]  # type: List[Tuple[str, str, str]]


# R10 一票否决保持最前；确定性身份/参考系/矛盾检查优先于语义风险规则。
DEFAULT_RULES = [
    CapabilityOverclaimRule(),
    EntityIdentityRule(),
    ReferenceFrameRule(),
    RelationContradictionRule(),
    ContainerPreconditionRule(),
    VisibilityRule(),
    EvidenceSufficiencyRule(),
    ConfidenceRule(),
    UnknownRegionRule(),
    PartialOcclusionRule(),
    ActionDependencyRule(),
]  # type: List[Rule]
