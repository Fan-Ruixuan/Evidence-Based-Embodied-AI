# -*- coding: utf-8 -*-
"""行之有据 · 证据契约与动作前质检工具（阶段三）。

公开接口：
    SemanticChecker       12 规则、双轨校验、计划检查与修正熔断
    parse_action          自由文本 -> ActionCandidate（词面模拟）
    scene_from_dict       严格 JSON 草稿 -> 候选计划
    run_evaluation        五场景人工裁决集 × 四模式离线对照
"""
from .schema import ActionCandidate, Entity, RuleTrace, SpatialRelation, Verdict
from .rules import (DEFAULT_RULES, CapabilityOverclaimRule, EntityIdentityRule,
                    ReferenceFrameRule, RelationContradictionRule, VisibilityRule,
                    EvidenceSufficiencyRule, ConfidenceRule, UnknownRegionRule,
                    PartialOcclusionRule, ContainerPreconditionRule,
                    ActionDependencyRule)
from .checker import SemanticChecker, CircuitBreaker
from .parser import (parse_action, parse_relations, scene_from_dict,
                     validate_scene)
from .evaluate import load_cases, run_evaluation, summarize

__version__ = "0.3.0"

__all__ = [
    "SemanticChecker", "CircuitBreaker",
    "ActionCandidate", "Entity", "SpatialRelation", "Verdict", "RuleTrace",
    "DEFAULT_RULES", "CapabilityOverclaimRule", "EntityIdentityRule",
    "ReferenceFrameRule", "RelationContradictionRule", "VisibilityRule",
    "EvidenceSufficiencyRule", "ConfidenceRule", "UnknownRegionRule",
    "PartialOcclusionRule", "ContainerPreconditionRule", "ActionDependencyRule",
    "parse_action", "parse_relations", "scene_from_dict", "validate_scene",
    "load_cases", "run_evaluation", "summarize",
]
