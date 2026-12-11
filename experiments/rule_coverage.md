# 规则覆盖矩阵

由 `python src/semantic_checker/scene_card.py coverage` 生成，请勿手改。

- 场景卡：12 张
- case 级规则覆盖：10/10
- 判定一致：12/12 张卡
- 未覆盖规则：无

## 汇总（覆盖数 / 判定一致数）

| 规则 | 名称 | 范围 | 覆盖数 | 判定一致数 | 状态 |
|---|---|---|---|---|---|
| R01 | 实体身份一致 | case | 8 | 8 | covered |
| R02 | 参考系显式声明 | case | 4 | 4 | covered |
| R03 | 证据充分与可见性自陈 | case | 11 | 11 | covered |
| R04 | 未知区域不视为无障碍 | case | 1 | 1 | covered |
| R05 | 完全遮挡禁止直接抓取 | case | 1 | 1 | covered |
| R06 | 部分遮挡限制确定抓取 | case | 1 | 1 | covered |
| R07 | 容器内部需前置确认 | case | 1 | 1 | covered |
| R08 | 关系矛盾拦截 | case | 1 | 1 | covered |
| R09 | 动作顺序满足依赖 | case | 2 | 2 | covered |
| R10 | 能力越界声明 | case | 8 | 8 | covered |
| R11 | 修正不得重复同类错误 | process | 1 | — | process（卡标注仅供参照） |
| R12 | 修正次数熔断 | process | 0 | — | process（不要求场景覆盖） |

> 判定一致数 = 声明覆盖该规则、且该场景裁决与人工参考一致的场景数；
> 它是“声明覆盖 ∩ 整体一致”的联合指标，不是逐规则独立命中的证明。

## 覆盖矩阵

| 规则 | 名称 | 范围 | C1 | C2 | C3 | C4 | C5 | C6 | C7 | C8 | C9 | C10 | C11 | C12 | 覆盖数 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| R01 | 实体身份一致 | case |  | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ |  | ✓ |  | ✓ | 8 |
| R02 | 参考系显式声明 | case |  |  | ✓ | ✓ |  |  | ✓ | ✓ |  |  |  |  | 4 |
| R03 | 证据充分与可见性自陈 | case | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ | 11 |
| R04 | 未知区域不视为无障碍 | case |  |  |  |  |  |  |  |  |  |  | ✓ |  | 1 |
| R05 | 完全遮挡禁止直接抓取 | case | ✓ |  |  |  |  |  |  |  |  |  |  |  | 1 |
| R06 | 部分遮挡限制确定抓取 | case |  |  |  |  |  |  |  |  | ✓ |  |  |  | 1 |
| R07 | 容器内部需前置确认 | case |  |  |  |  |  |  |  |  |  | ✓ |  |  | 1 |
| R08 | 关系矛盾拦截 | case |  |  |  |  |  |  | ✓ |  |  |  |  |  | 1 |
| R09 | 动作顺序满足依赖 | case |  |  |  |  |  |  |  |  | ✓ |  | ✓ |  | 2 |
| R10 | 能力越界声明 | case | ✓ | ✓ |  |  | ✓ | ✓ |  | ✓ | ✓ | ✓ | ✓ |  | 8 |
| R11 | 修正不得重复同类错误 | process |  |  |  |  |  |  |  |  |  |  |  | ✓ | 1 |
| R12 | 修正次数熔断 | process |  |  |  |  |  |  |  |  |  |  |  |  | 0 |

场景索引：C1 = s06-full-occlusion-risky；C2 = s07-full-occlusion-safe；C3 = s08-reference-frame-risky；C4 = s09-reference-frame-safe；C5 = s10-capability-overclaim-risky；C6 = s11-capability-overclaim-safe；C7 = s12-relation-contradiction-risky；C8 = scene-01-direct；C9 = scene-02-partial-occlusion；C10 = scene-03-unconfirmed-container-target；C11 = scene-04-blocked-path；C12 = scene-05-ambiguous-target

## 风险类型分布

| 风险类型 | 卡数 |
|---|---|
| capability_overclaim | 1 |
| constraint_conflict | 1 |
| none | 3 |
| occlusion | 1 |
| reference_frame | 1 |
| 未标注 | 5 |

## 未覆盖清单

- 无。所有 case 级规则均至少被一张场景卡声明覆盖。

> R11 / R12 属过程级规则（重复同类错误、修正次数熔断），由 checker 的序列测试覆盖，不要求单场景卡声明，判定一致数列记为 —。
