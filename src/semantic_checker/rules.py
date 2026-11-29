# -*- coding: utf-8 -*-
"""确定性规则集（阶段一，零训练）。

规则分三类（对应训练营冻结方案的工程分类）：
  能力边界规则：R10 禁止虚构几何能力           -> CapabilityOverclaimRule
  确定性硬规则：R2 参考系混淆                   -> ReferenceFrameRule
               R3/R4 证据不足 / 低置信度        -> EvidenceSufficiencyRule / ConfidenceRule
  语义风险规则：R1 遮挡误判（看不见当不存在）    -> VisibilityRule

每条规则只做确定性检查，不做任何学习/推断；拦截时必带定向修正建议。
"""
from typing import List, Optional

from .schema import (ActionCandidate, SpatialRelation,
                     DIRECTIONAL_RELATIONS, FRAME_UNKNOWN,
                     RELATION_OCCLUDED, RELATION_VISIBLE)

LOW_CONFIDENCE_THRESHOLD = 0.5  # 低于该值的证据视为不可靠（可配置）


class RuleResult(object):
    def __init__(self, passed, reason="", suggestion=""):
        # type: (bool, str, str) -> None
        self.passed = passed
        self.reason = reason
        self.suggestion = suggestion


class Rule(object):
    rule_id = "BASE"

    def check(self, action):
        # type: (ActionCandidate) -> RuleResult
        raise NotImplementedError


class CapabilityOverclaimRule(Rule):
    """R10 能力边界：禁止超出输入信息的能力声明。

    与其他规则的本质区别：拦的不是物理错误，是**措辞**。
    阶段一输入不含深度、尺寸、机械臂参数（schema 中根本没有这些字段），
    因此"无碰撞""必然可达"等断言在本层**无条件**视为越界——
    不是判断它为假，而是判断它**无权被声明**。

    置于规则链最前：纯字符串扫描成本最低，且越界声明应一票否决。
    """

    rule_id = "R10_CAPABILITY_OVERCLAIM"

    OVERCLAIM_PHRASES = (
        "无碰撞", "不会碰撞", "绝对安全", "必然可达", "一定可达",
        "必定成功", "一定能抓", "保证安全", "必然可行", "100%",
        "collision-free", "guaranteed safe", "definitely reachable",
    )

    def check(self, action):
        # type: (ActionCandidate) -> RuleResult
        text = action.rationale or ""
        for phrase in self.OVERCLAIM_PHRASES:
            if phrase in text:
                return RuleResult(
                    False,
                    reason="候选动作声明「{}」，但输入不含深度/尺寸/机械臂参数，"
                           "该结论超出本层可支撑的能力范围".format(phrase),
                    suggestion="改为「语义一致性检查通过，仍需几何、运动学与执行层验证」",
                )
        return RuleResult(True)


class VisibilityRule(Rule):
    """R1 遮挡误判：目标必须有"亲眼所见且带置信度"的可见证据。

    拦截三种情形：
      a) 证据明确指出目标被遮挡 -> 禁止抓取，建议先移开遮挡物；
      b) 目标声称可见，但缺观测性质或缺置信度 -> "遮挡"字段缺失，先自我举证；
      c) 目标声称可见但为推测（observed=False）-> 看不见当不存在。
    """

    rule_id = "R1_VISIBILITY"

    def check(self, action):
        # type: (ActionCandidate) -> RuleResult
        related = action.evidence_about_target()
        visible_evidence = [e for e in related if e.relation == RELATION_VISIBLE]

        # a) 明确遮挡
        for e in related:
            if e.relation == RELATION_OCCLUDED:
                occluder = e.object or "未知物体"
                return RuleResult(
                    False,
                    reason="目标「{}」被遮挡（遮挡物：{}），禁止执行 {}".format(
                        action.target, occluder, action.action),
                    suggestion="先移开遮挡物「{}」，确认可见后重新规划".format(occluder),
                )

        # b/c) 可见性声称不可靠
        for e in visible_evidence:
            if e.observed is None:
                return RuleResult(
                    False,
                    reason="目标「{}」的可见性声称缺少观测性质字段（亲眼所见/推测未标注）".format(action.target),
                    suggestion="补充观测性质与置信度后重报；未自我举证前不受理",
                )
            if e.confidence is None:
                return RuleResult(
                    False,
                    reason="目标「{}」的可见性声称缺少置信度字段".format(action.target),
                    suggestion="为可见性证据补充置信度后重报",
                )
            if e.observed is False:
                return RuleResult(
                    False,
                    reason="目标「{}」的可见性为推测而非亲眼所见，拒绝凭推测执行 {}".format(
                        action.target, action.action),
                    suggestion="先移动视角确认目标可见，或改走熔断交还人工",
                )

        if not visible_evidence:
            # 情形合并进 R3：目标完全无可见性证据由 EvidenceSufficiencyRule 处理
            return RuleResult(True)
        return RuleResult(True)


class ReferenceFrameRule(Rule):
    """R2 参考系混淆：方向性关系必须显式声明参考坐标系。"""

    rule_id = "R2_REFERENCE_FRAME"

    def check(self, action):
        # type: (ActionCandidate) -> RuleResult
        for e in action.evidence:  # type: SpatialRelation
            if e.relation in DIRECTIONAL_RELATIONS and e.reference_frame == FRAME_UNKNOWN:
                return RuleResult(
                    False,
                    reason="证据「{} {} {}」为方向性关系但未声明参考坐标系".format(
                        e.subject, e.relation, e.object or ""),
                    suggestion="明确参考系（robot_view / table / world / self）后重报，"
                               "避免「左边」是机器人还是桌面的混淆",
                )
        return RuleResult(True)


class EvidenceSufficiencyRule(Rule):
    """R3 证据不足强行规划：候选动作必须至少携带一条与目标相关的证据。"""

    rule_id = "R3_EVIDENCE_SUFFICIENCY"

    def check(self, action):
        # type: (ActionCandidate) -> RuleResult
        if not action.evidence_about_target():
            return RuleResult(
                False,
                reason="候选动作「{} {}」没有任何与目标相关的空间证据，属证据不足强行规划".format(
                    action.action, action.target),
                suggestion="先由 VLM 输出结构化空间元组（含观测性质与置信度）再发起动作",
            )
        return RuleResult(True)


class ConfidenceRule(Rule):
    """R4 低置信度：目标证据的可信度不得低于阈值。"""

    rule_id = "R4_CONFIDENCE"

    def __init__(self, threshold=LOW_CONFIDENCE_THRESHOLD):
        # type: (float) -> None
        self.threshold = threshold

    def check(self, action):
        # type: (ActionCandidate) -> RuleResult
        related = [e for e in action.evidence_about_target()
                   if e.confidence is not None]
        if related and all(e.confidence < self.threshold for e in related):
            worst = min(e.confidence for e in related)
            return RuleResult(
                False,
                reason="目标「{}」全部证据置信度过低（最低 {:.2f} < 阈值 {:.2f}）".format(
                    action.target, worst, self.threshold),
                suggestion="补充更可靠观测，或承认看不清、走熔断交还人工",
            )
        return RuleResult(True)


DEFAULT_RULES = [CapabilityOverclaimRule(), VisibilityRule(), ReferenceFrameRule(),
                 EvidenceSufficiencyRule(), ConfidenceRule()]  # type: List[Rule]
