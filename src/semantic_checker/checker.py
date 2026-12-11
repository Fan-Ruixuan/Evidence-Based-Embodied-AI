# -*- coding: utf-8 -*-
"""前置语义校验器：12 规则、双轨校验、定向修正与熔断。

``check(action)`` 的旧调用方式保持不变。新增的可选修正参数用于 R11/R12：
规划器每次重试携带当前修正次数和历史 ``failure_signature``；同一错误重复
出现即停止，最多允许两次定向修正。旧版 CircuitBreaker 仍独立记录连续失败。
"""
from typing import Callable, List, Optional, Tuple

from .rules import DEFAULT_RULES, Rule
from .schema import (ActionCandidate, RuleTrace, Verdict, DECISION_PASS,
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

    @staticmethod
    def _rule_trace(rule, result, step_id=""):
        # type: (Rule, object, str) -> RuleTrace
        return RuleTrace(
            rule_id=rule.rule_id,
            canonical_rule_id=result.canonical_rule_id or rule.canonical_rule_id,
            passed=result.passed, decision=result.decision,
            reason=result.reason, suggestion=result.suggestion,
            step_id=step_id)

    @staticmethod
    def _verdict_trace(verdict, step_id=""):
        # type: (Verdict, str) -> RuleTrace
        return RuleTrace(
            rule_id=verdict.rule_id,
            canonical_rule_id=verdict.canonical_rule_id,
            passed=verdict.passed, decision=verdict.decision,
            reason=verdict.reason, suggestion=verdict.suggestion,
            step_id=step_id)

    def check(self, action, correction_count=0, correction_history=None):
        # type: (ActionCandidate, int, Optional[List[str]]) -> Verdict
        verdict, _ = self.check_with_trace(
            action, correction_count=correction_count,
            correction_history=correction_history)
        return verdict

    def check_with_trace(self, action, evaluate_all=False,
                         correction_count=0, correction_history=None):
        # type: (ActionCandidate, bool, int, Optional[List[str]]) -> Tuple[Verdict, List[RuleTrace]]
        """返回既有裁决与实际执行轨迹；全量分析只补轨迹，不改裁决。"""
        if evaluate_all and self.llm_recheck is not None:
            raise ValueError("evaluate_all=True 仅支持无 llm_recheck 的确定性规则分析")
        traces = []  # type: List[RuleTrace]

        # 0) 原有熔断优先：熔断期间一切动作不受理
        if self.breaker.is_open:
            verdict = Verdict(
                passed=False,
                rule_id="CIRCUIT_BREAKER",
                canonical_rule_id="CIRCUIT_BREAKER",
                reason="熔断生效：已连续 {} 次校验未通过，暂停自动执行，交还人工".format(
                    self.breaker.consecutive_failures),
                suggestion="人工确认环境后调用 breaker.reset() 恢复",
                decision=DECISION_STOP,
                circuit_open=True,
            )
            return verdict, [self._verdict_trace(verdict, action.step_id)]

        # R12 是任务级修正次数限制，不改变旧版默认 check(action) 行为
        if correction_count >= MAX_CORRECTIONS:
            verdict = Verdict(
                passed=False, rule_id="R12_CORRECTION_LIMIT",
                canonical_rule_id="R12",
                reason="已达到最多 {} 次定向修正，任务停止".format(MAX_CORRECTIONS),
                suggestion="输出未解决冲突、风险等级和补充观测建议，交还人工",
                decision=DECISION_STOP, blocked_by_rule=True)
            return verdict, [self._verdict_trace(verdict, action.step_id)]

        # 1) 确定性规则硬拦截（规则优先于模型）
        failed_rule = None
        failed_result = None
        for rule in self.rules:  # type: Rule
            result = rule.check(action)
            traces.append(self._rule_trace(rule, result, action.step_id))
            if not result.passed and failed_rule is None:
                failed_rule = rule
                failed_result = result
                if not evaluate_all:
                    break

        if failed_rule is not None:
            verdict = self._failure(
                action, failed_rule.rule_id,
                failed_result.canonical_rule_id or failed_rule.canonical_rule_id,
                failed_result.reason, failed_result.suggestion,
                failed_result.decision, correction_history, blocked_by_rule=True)
            if verdict.rule_id == "R11_REPEATED_CORRECTION":
                traces.append(self._verdict_trace(verdict, action.step_id))
            return verdict, traces

        # 2) 语义模型柔性复核（可选；规则已过才轮到模型）
        if self.llm_recheck is not None:
            ok, reason = self.llm_recheck(action)
            if not ok:
                verdict = self._failure(
                    action, "LLM_RECHECK", "LLM_RECHECK", reason,
                    "复核未通过，回传原因供规划改写重试", DECISION_REVISE,
                    correction_history, blocked_by_rule=False)
                if verdict.rule_id == "R11_REPEATED_CORRECTION":
                    traces.append(self._verdict_trace(verdict, action.step_id))
                return verdict, traces

        # 3) 放行并清零旧版连续失败计数
        self.breaker.record_success()
        return Verdict(passed=True, rule_id="PASS", canonical_rule_id="PASS",
                       reason="证据合规", decision=DECISION_PASS), traces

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

    def check_plan_with_trace(self, actions, evaluate_all=False,
                              correction_count=0, correction_history=None):
        # type: (List[ActionCandidate], bool, int, Optional[List[str]]) -> Tuple[Verdict, List[RuleTrace]]
        """顺序检查计划并返回扁平轨迹；步骤之间始终由首个失败停止。"""
        if evaluate_all and self.llm_recheck is not None:
            raise ValueError("evaluate_all=True 仅支持无 llm_recheck 的确定性规则分析")
        traces = []  # type: List[RuleTrace]
        if not actions:
            verdict = Verdict(
                passed=False, rule_id="R3_EVIDENCE_SUFFICIENCY",
                canonical_rule_id="R03", reason="候选计划为空，没有可检查的关键动作",
                suggestion="先生成携带结构化证据的候选步骤，或停止请求补充信息",
                decision=DECISION_STOP, blocked_by_rule=True)
            return verdict, [self._verdict_trace(verdict)]
        completed = []  # type: List[str]
        for action in actions:
            action.completed_steps = list(dict.fromkeys(action.completed_steps + completed))
            verdict, action_traces = self.check_with_trace(
                action, evaluate_all=evaluate_all,
                correction_count=correction_count,
                correction_history=correction_history)
            traces.extend(action_traces)
            if not verdict.passed:
                return verdict, traces
            if action.step_id:
                completed.append(action.step_id)
        return Verdict(passed=True, rule_id="PASS", canonical_rule_id="PASS",
                       reason="全部候选步骤证据合规", decision=DECISION_PASS), traces

    def reset(self):
        # type: () -> None
        self.breaker.reset()
