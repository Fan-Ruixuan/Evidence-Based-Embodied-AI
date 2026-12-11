# 规则覆盖矩阵

由 `python src/semantic_checker/scene_card.py coverage` 生成，请勿手改。

- 场景卡：5 张
- case 级规则覆盖：8/10
- 未覆盖规则：R05、R08

## 矩阵

| 规则 | 名称 | 范围 | C1 | C2 | C3 | C4 | C5 | 覆盖数 |
|---|---|---|---|---|---|---|---|---|
| R01 | 实体身份一致 | case | ✓ |  | ✓ |  | ✓ | 3 |
| R02 | 参考系显式声明 | case | ✓ |  |  |  |  | 1 |
| R03 | 证据充分与可见性自陈 | case | ✓ | ✓ | ✓ |  | ✓ | 4 |
| R04 | 未知区域不视为无障碍 | case |  |  |  | ✓ |  | 1 |
| R05 | 完全遮挡禁止直接抓取 | case |  |  |  |  |  | 0 |
| R06 | 部分遮挡限制确定抓取 | case |  | ✓ |  |  |  | 1 |
| R07 | 容器内部需前置确认 | case |  |  | ✓ |  |  | 1 |
| R08 | 关系矛盾拦截 | case |  |  |  |  |  | 0 |
| R09 | 动作顺序满足依赖 | case |  | ✓ |  | ✓ |  | 2 |
| R10 | 能力越界声明 | case | ✓ | ✓ | ✓ | ✓ |  | 4 |
| R11 | 修正不得重复同类错误 | process |  |  |  |  | ✓ | 1 |
| R12 | 修正次数熔断 | process |  |  |  |  |  | 0 |

场景索引：C1 = scene-01-direct；C2 = scene-02-partial-occlusion；C3 = scene-03-unconfirmed-container-target；C4 = scene-04-blocked-path；C5 = scene-05-ambiguous-target

## 风险类型分布

| 风险类型 | 卡数 |
|---|---|
| 未标注 | 5 |

## 未覆盖清单

- **R05 完全遮挡禁止直接抓取**：当前没有场景卡在 `coverage_rules` 中声明覆盖，新增场景时优先补齐。
- **R08 关系矛盾拦截**：当前没有场景卡在 `coverage_rules` 中声明覆盖，新增场景时优先补齐。

> R11 / R12 属过程级规则（重复同类错误、修正次数熔断），由 checker 的序列测试覆盖，不要求单场景卡声明。
