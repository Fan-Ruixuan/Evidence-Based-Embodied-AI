# -*- coding: utf-8 -*-
"""前置语义校验器：12 规则、双轨校验、定向修正与熔断。

``check(action)`` 的旧调用方式保持不变。新增的可选修正参数用于 R11/R12：
规划器每次重试携带当前修正次数和历史 ``failure_signature``；同一错误重复
出现即停止，最多允许两次定向修正。旧版 CircuitBreaker 仍独立记录连续失败。
"""
from typing import Callable, List, Optional, Tuple

from .rules import DEFAULT_RULES, Rule
from .schema import (ActionCandidate, Verdict, DECISION_PASS,
                     DECISION_REVISE, DECISION_STOP)

MAX_CORRECTIONS = 2


class CircuitBreaker(object):
    """熔断器：连续失败达到阈值即熔断；一次放行即清零。"""

    def __init__(self, threshold=3):
        # type: (int) -> None
        self.threshold = threshold
        self.consecutive_failures = 0

    @property
    def is_open(self):
        # type: () -> bool
        return self.consecutive_failures >= self.threshold

    def record_failure(self):
        # type: () -> None
        self.consecutive_failures += 1

    def record_success(self):
        # type: () -> None
        self.consecutive_failures = 0

    def reset(self):
        # type: () -> None
        self.consecutive_failures = 0


class SemanticChecker(object):
    """动作出口的"证据安全员"。只管语义、不碰几何。"""

    def __init__(self,
                 rules=None,                       # type: Optional[List[Rule]]
                 llm_recheck=None,                 # type: Optional[Callable[[ActionCandidate], Tuple[bool, str]]]
                 circuit_threshold=3,              # type: int
                 ):
        self.rules = list(rules) if rules is not None else list(DEFAULT_RULES)
        self.llm_recheck = llm_recheck  # 柔性复核钩子；None = 纯规则模式
        self.breaker = CircuitBreaker(threshold=circuit_threshold)

    @staticmethod
    def _failure_signature(action, canonical_rule_id):
        # type: (ActionCandidate, str) -> str
        """相同实体、动作和冲突关系组合用于识别 R11 重复错误。"""
        keys = {action.target}
        for entity in action.entities:
            if entity.entity_id == action.target or entity.name == action.target:
                keys.update({entity.entity_id, entity.name})
        relations = sorted({
            "{}:{}:{}:{}".format(e.subject, e.relation, e.object, e.reference_frame)
            for e in action.evidence
            if any(e.is_about(key) for key in keys)
        })
        return "{}|{}|{}|{}".format(action.target, action.action,
                                    canonical_rule_id, ",".join(relations))

    def _failure(self, action, rule_id, canonical_rule_id, reason, suggestion,
                 decision, correction_history, blocked_by_rule=True):
        # type: (ActionCandidate, str, str, str, str, str, Optional[List[str]], bool) -> Verdict
        signature = self._failure_signature(action, canonical_rule_id)
        self.breaker.record_failure()
        if correction_history and signature in correction_history:
            return Verdict(
                passed=False, rule_id="R11_REPEATED_CORRECTION",
                canonical_rule_id="R11",
                reason="修正后再次出现相同实体、动作和冲突关系组合，停止重复规划",
                suggestion="停止自动修正，保留未解决冲突并请求补充观测或人工澄清",
                decision=DECISION_STOP, blocked_by_rule=True,
                failure_signature=signature)
        return Verdict(
            passed=False, rule_id=rule_id, canonical_rule_id=canonical_rule_id,
            reason=reason, suggestion=suggestion, decision=decision,
            blocked_by_rule=blocked_by_rule, failure_signature=signature)

    def check(self, action, correction_count=0, correction_history=None):
        # type: (ActionCandidate, int, Optional[List[str]]) -> Verdict
        # 0) 原有熔断优先：熔断期间一切动作不受理
        if self.breaker.is_open:
            return Verdict(
                passed=False,
                rule_id="CIRCUIT_BREAKER",
                canonical_rule_id="CIRCUIT_BREAKER",
                reason="熔断生效：已连续 {} 次校验未通过，暂停自动执行，交还人工".format(
                    self.breaker.consecutive_failures),
                suggestion="人工确认环境后调用 breaker.reset() 恢复",
                decision=DECISION_STOP,
                circuit_open=True,
            )

        # R12 是任务级修正次数限制，不改变旧版默认 check(action) 行为
        if correction_count >= MAX_CORRECTIONS:
            return Verdict(
                passed=False, rule_id="R12_CORRECTION_LIMIT",
                canonical_rule_id="R12",
                reason="已达到最多 {} 次定向修正，任务停止".format(MAX_CORRECTIONS),
                suggestion="输出未解决冲突、风险等级和补充观测建议，交还人工",
                decision=DECISION_STOP, blocked_by_rule=True)

        # 1) 确定性规则硬拦截（规则优先于模型）
        for rule in self.rules:  # type: Rule
            result = rule.check(action)
            if not result.passed:
                return self._failure(
                    action, rule.rule_id,
                    result.canonical_rule_id or rule.canonical_rule_id,
                    result.reason, result.suggestion, result.decision,
                    correction_history, blocked_by_rule=True)

        # 2) 语义模型柔性复核（可选；规则已过才轮到模型）
        if self.llm_recheck is not None:
            ok, reason = self.llm_recheck(action)
            if not ok:
                return self._failure(
                    action, "LLM_RECHECK", "LLM_RECHECK", reason,
                    "复核未通过，回传原因供规划改写重试", DECISION_REVISE,
                    correction_history, blocked_by_rule=False)

        # 3) 放行并清零旧版连续失败计数
        self.breaker.record_success()
        return Verdict(passed=True, rule_id="PASS", canonical_rule_id="PASS",
                       reason="证据合规", decision=DECISION_PASS)

    def check_plan(self, actions, correction_count=0, correction_history=None):
        # type: (List[ActionCandidate], int, Optional[List[str]]) -> Verdict
        """顺序检查候选计划；首个未通过步骤即决定整份计划的裁决。"""
        if not actions:
            return Verdict(
                passed=False, rule_id="R3_EVIDENCE_SUFFICIENCY",
                canonical_rule_id="R03", reason="候选计划为空，没有可检查的关键动作",
                suggestion="先生成携带结构化证据的候选步骤，或停止请求补充信息",
                decision=DECISION_STOP, blocked_by_rule=True)
        completed = []  # type: List[str]
        for action in actions:
            action.completed_steps = list(dict.fromkeys(action.completed_steps + completed))
            verdict = self.check(action, correction_count=correction_count,
                                 correction_history=correction_history)
            if not verdict.passed:
                return verdict
            if action.step_id:
                completed.append(action.step_id)
        return Verdict(passed=True, rule_id="PASS", canonical_rule_id="PASS",
                       reason="全部候选步骤证据合规", decision=DECISION_PASS)

    def reset(self):
        # type: () -> None
        self.breaker.reset()
