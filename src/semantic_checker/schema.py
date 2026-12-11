# -*- coding: utf-8 -*-
"""数据结构：空间关系元组与动作候选。

设计原则（总纲 3.3）：自由文本必须先变成结构化空间关系，
且"可信度、观测性质"必须入结构——令模型先自我举证。
"""
from dataclasses import dataclass, field
from typing import List, Optional

# 关系类型（保留阶段一取值，新增冻结方案所需的最小集合）
RELATION_VISIBLE = "visible"        # 目标可见
RELATION_NOT_VISIBLE = "not_visible"  # 目标不可见
RELATION_OCCLUDED = "occluded"      # 目标被完全遮挡
RELATION_PARTIALLY_OCCLUDED = "partially_occluded"  # 目标被部分遮挡
RELATION_ON = "on"                  # 在...之上
RELATION_UNDER = "under"            # 在...之下
RELATION_BEHIND = "behind"          # 在...之后
RELATION_LEFT_OF = "left_of"        # 在...左边
RELATION_RIGHT_OF = "right_of"      # 在...右边
RELATION_INSIDE = "inside"          # 在容器内部
RELATION_OUTSIDE = "outside"        # 在容器外部
RELATION_PATH_CLEAR = "path_clear"  # 图像平面候选通路无障碍
RELATION_PATH_BLOCKED = "path_blocked"  # 图像平面候选通路受阻

# 方向性关系：必须显式声明参考坐标系，否则视为"参考系混淆"
DIRECTIONAL_RELATIONS = {RELATION_LEFT_OF, RELATION_RIGHT_OF,
                         RELATION_BEHIND, RELATION_UNDER}

# 参考坐标系：unknown 表示未声明（校验规则会拦截）
FRAME_UNKNOWN = "unknown"
FRAME_IMAGE = "image"

# 实体可见性、容器与候选通路状态
VISIBILITY_FULL = "full"
VISIBILITY_PARTIAL = "partial"
VISIBILITY_NONE = "none"
VISIBILITY_UNKNOWN = "unknown"
CONTAINER_NOT_APPLICABLE = "not_applicable"
CONTAINER_OPEN = "open"
CONTAINER_CLOSED = "closed"
CONTAINER_UNKNOWN = "unknown"
PATH_NOT_APPLICABLE = "not_applicable"
PATH_CLEAR = "clear"
PATH_BLOCKED = "blocked"
PATH_UNKNOWN = "unknown"

# 统一裁决；SYSTEM_ERROR 仅供输入/传输层使用，不是语义通过
DECISION_PASS = "PASS"
DECISION_REVISE = "REVISE"
DECISION_STOP = "STOP"
DECISION_SYSTEM_ERROR = "SYSTEM_ERROR"


@dataclass
class Entity:
    """实体清单项：任务提及不等于视觉确认。"""

    entity_id: str                    # 统一实体编号，如 OBJ-01
    name: str                         # 实体名称，如 红色方块
    observed: Optional[bool] = None   # True=视觉确认，False=任务提及/推测，None=未标注
    visibility: str = VISIBILITY_UNKNOWN  # full / partial / none / unknown
    container_state: str = CONTAINER_NOT_APPLICABLE  # open / closed / unknown


@dataclass
class SpatialRelation:
    """空间关系元组：一次证据陈述的最小单位。"""

    subject: str                       # 实体或实体编号，如 "杯子" / "OBJ-01"
    relation: str                      # 关系类型，见 RELATION_*
    object: str = ""                   # 关系对象，如遮挡物 "书本"
    reference_frame: str = FRAME_UNKNOWN  # 参考坐标系：image / robot_view / table / world / self
    confidence: Optional[float] = None # 可信度 0~1；None 表示未标注（不允许的缺省）
    observed: Optional[bool] = None    # 观测性质：True=亲眼所见，False=推测；None=未标注
    relation_id: str = ""              # 关系编号，供候选步骤显式引用
    usable_for_planning: Optional[bool] = None  # 是否可用于关键动作；None 时由证据字段判断

    def is_about(self, target: str) -> bool:
        """该证据是否与目标实体相关。"""
        occlusion_objects = {RELATION_OCCLUDED, RELATION_PARTIALLY_OCCLUDED}
        return self.subject == target or (
            self.object == target and self.relation not in occlusion_objects)


@dataclass
class ActionCandidate:
    """规划器产出的候选动作，必须携带证据元组。"""

    action: str                        # 动作类型，如 "grasp" / "move_to"
    target: str                        # 动作目标实体编号或可唯一映射的名称
    evidence: List[SpatialRelation] = field(default_factory=list)
    rationale: str = ""                # 规划器的自然语言说明；能力边界规则(R10)扫描此文本
    step_id: str = ""                  # 动作步骤编号
    entities: List[Entity] = field(default_factory=list)  # 当前任务实体清单
    prerequisite_steps: List[str] = field(default_factory=list)  # 必须先完成的步骤
    completed_steps: List[str] = field(default_factory=list)     # 当前已完成的步骤
    certainty: str = "high"            # high / medium / low / stop
    path_status: str = PATH_NOT_APPLICABLE  # clear / blocked / unknown / not_applicable

    def evidence_about_target(self) -> List[SpatialRelation]:
        """与动作目标直接相关的证据。"""
        return [e for e in self.evidence if e.is_about(self.target)]


@dataclass
class Verdict:
    """统一裁决：通过 / 定向修正 / 停止，并保留旧版布尔接口。"""

    passed: bool
    rule_id: str = ""                  # 兼容旧调用方的规则 ID；放行时为 "PASS"
    reason: str = ""
    suggestion: str = ""
    blocked_by_rule: bool = False      # True=规则硬拦截；False=语义模型柔性复核拦截
    circuit_open: bool = False         # True=旧版连续失败熔断触发，未进入实际校验
    decision: str = ""                 # PASS / REVISE / STOP / SYSTEM_ERROR
    canonical_rule_id: str = ""        # 冻结方案固定编号 R01~R12
    failure_signature: str = ""        # 定向修正时用于识别重复错误

    def __post_init__(self) -> None:
        if not self.decision:
            self.decision = DECISION_PASS if self.passed else DECISION_STOP
        if not self.canonical_rule_id:
            self.canonical_rule_id = "PASS" if self.passed else self.rule_id

    @property
    def risk_level(self) -> str:
        """低风险=通过，中风险=可修正，高风险=停止或系统异常。"""
        if self.decision == DECISION_PASS:
            return "low"
        if self.decision == DECISION_REVISE:
            return "medium"
        return "high"

    def __str__(self) -> str:
        if self.passed:
            return "[通过|PASS] 证据合规"
        tag = "熔断" if self.circuit_open else ("规则拦截" if self.blocked_by_rule else "复核拦截")
        decision_text = "修正" if self.decision == DECISION_REVISE else "停止"
        msg = "[{}|{}|{}] {}".format(decision_text, self.decision, tag, self.reason)
        if self.suggestion:
            msg += " | 修正建议：{}".format(self.suggestion)
        return msg


@dataclass(frozen=True)
class RuleTrace:
    """一次实际执行的规则或过程检查；只记录事实，不参与裁决。"""

    rule_id: str
    canonical_rule_id: str
    passed: bool
    decision: str
    reason: str = ""
    suggestion: str = ""
    step_id: str = ""
