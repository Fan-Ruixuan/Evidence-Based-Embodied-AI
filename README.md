# Evidence-Based-Embodied-AI

> 让 VLM 先举证，再允许机器人动手。
> Make the VLM show its evidence before the robot is allowed to move.

[![CI](https://github.com/Fan-Ruixuan/Evidence-Based-Embodied-AI/actions/workflows/ci.yml/badge.svg)](https://github.com/Fan-Ruixuan/Evidence-Based-Embodied-AI/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Fan-Ruixuan/Evidence-Based-Embodied-AI)](https://github.com/Fan-Ruixuan/Evidence-Based-Embodied-AI/releases)
[![Python](https://img.shields.io/badge/python-3.8%2B-blue)]()
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

**定位**：具身智能**动作前**的语义质检中间件。部署在 `VLM 解析 → 任务规划 →【本工具】→ 几何规划 → 控制器` 之间，只做语义与证据校验，**不替代碰撞检测、运动学求解与执行验证**。

**English**: A deterministic, zero-dependency **semantic pre-check layer** for VLM-driven embodied agents. It converts free-text plans into a structured **evidence contract**, and blocks actions whose evidence is missing, contradictory, or over-claimed — *before* geometric planning. It does not replace collision checking or motion planning.

---

## 核心价值

**1. 举证责任迁移（Evidence Contract）**
自由文本规划无法被机器审计。本工具要求规划器先交出结构化证据：实体、空间关系、参考系、观测性质（亲眼所见 / 推测）、置信度。缺字段即不受理——把“模型说得对不对”变成“模型能不能举证”。

**2. 边界定理，以及公开的失败归因**
本层只能拦截**模型自陈出来的错误**。感知没写下来的风险，规则无从拦截。首轮真实 VLM 对照（5 个样本）暴露了 3 类漏检，全部公开记录与归因，**不使用仿真数字包装拦截率**。

**3. 可复现的工程证据链**
CI、准入门禁、规则覆盖矩阵、分歧日志、版本化实验。每一条结论都能回溯到具体文件和一条命令。

## 30 秒看懂

| 问题 | 方案 | 证据 | 边界 |
|---|---|---|---|
| VLM 规划会把“推测”当“看见”，把“左边”说成谁的左边？ | 结构化证据契约 + 12 条确定性规则 | 12 张场景卡，裁决与人工参考 12/12 一致 | 只校验模型写下的证据 |
| 规则是不是只对某几句指令有效？ | 证据固定原则下的指令扰动 | 中文 12 组：6/6、3/3、3/3 | 仅为初步观察，非鲁棒性验证 |
| 真实 VLM 上效果如何？ | qwen3-vl-plus 首轮对照 | schema 合规 1/5，裁决一致 2/5，3 类漏检已归因 | 样本 5 个，不外推 |

## English Overview

**What it does.** Sits between task planning and geometric planning. Every candidate action must carry structured evidence (entities, spatial relations, reference frame, observed-vs-inferred, confidence). Twelve deterministic rules then decide `PASS / REVISE / STOP`, with directed revision suggestions and a circuit breaker.

**Why it is different.** Most embodied-AI demos report task success rate. This project reports **what can be audited before motion**, and states its own limit explicitly: *it can only block errors that the perception layer actually wrote down.* Real-VLM failures are published instead of hidden.

**Verified so far**

| Capability | Evidence |
|---|---|
| 12 canonical rules, 100 unit tests | CI on Python 3.8 / 3.10 / 3.12 |
| 12 scene cards, case-level rule coverage 10/10 | 12/12 agreement with human reference |
| Four-mode ablation (free-text / structured × with / without checking) | 20 offline records |
| Real VLM first round (qwen3-vl-plus, 5 scenes) | schema compliance 1/5, agreement 2/5, 3 failure modes attributed |
| Instruction perturbation under fixed evidence | 12 Chinese variants executed; 6 English variants **not executed (provider billing)** |

**Quick start**

```bash
make test       # 100 unit tests, zero third-party deps
make gate       # admission gate: cards, coverage, agreement, disagreement log
make eval       # four-mode offline ablation
make variants   # instruction perturbation (offline)
make sim        # 168 MuJoCo scenes (requires requirements-sim.txt)
```

**Limitations.** Small samples; no external-validity or statistical-significance claims; simulation numbers are structurally bounded by the perception recall/honesty parameters and are **not** real-world interception rates.

## 架构位置

```mermaid
flowchart LR
    A[图像 / 指令] --> B[VLM 解析]
    B --> C[任务规划]
    C --> D{本工具：证据契约校验}
    D -->|PASS| E[几何规划 / 运动学]
    D -->|REVISE| C
    D -->|STOP| F[熔断 · 交还人工]
    E --> G[控制器]
```

## 证据索引

| 能力 | 状态 | 原始证据 |
|---|---|---|
| 规则引擎 | 12 条 canonical 规则，100 测试，CI 通过 | `src/semantic_checker/rules.py`、`tests/` |
| 场景库 | 12 张卡（5 基线 + 7 扩展，3 组配对 + 1 张 singleton） | `cases/`、`experiments/rule_coverage.md` |
| 准入门禁 | 数量 / 格式 / 配对 / 覆盖 / 一致率 / 分歧处置全自动断言 | `scene_card.py gate` |
| 分歧处置 | 一行一条：场景ID / 分歧 / 归因 / 处置 / 状态 / 复核人 | `experiments/disagreement_log.csv` |
| 四模式消融 | 20 条离线记录 | `experiments/human_four_mode_summary.csv` |
| 真实 VLM 对照 | 5 个样本，含原始响应与人工确认记录 | `experiments/vlm_comparison.csv`、`vlm_runs/` |
| 指令扰动 | 18 组变体，中文 12 组可复现 | `experiments/instruction_variants.csv` |
| 仿真 | 168 场景（遮挡 44 / 可见 124） | `src/mujoco_eval/` |

## 真实 VLM 对照与失败归因

| 场景 | 原始 schema | 规则裁决 | 人工参考 | 一致 |
|---|---|---|---|---|
| 直接可取 | 不合规 | PASS | PASS | 是 |
| 部分遮挡 | 合规 | PASS | REVISE | 否 |
| 盒内目标不可确认 | 不合规 | STOP | STOP | 是 |
| 通路受阻 | 不合规 | PASS | REVISE | 否 |
| 目标歧义 | 不合规 | PASS | STOP | 否 |

三例漏检同属一类根因——**模型没有把冲突写进证据**：

1. 部分遮挡：模型自己先观察并降低了确定性，证据里看不到遮挡风险；
2. 通路受阻：模型输出非法关系 `between`，却没有自陈 `path_blocked`；
3. 目标歧义：模型自行选定 `e1`，未声明歧义。

这正是边界定理的实证：**规则层只能拦“自陈错误”**，改进方向在感知举证质量，而不是继续加规则。

## 指令扰动：证据固定原则

变体**不改变场景结构化证据**，否则测到的是“文本解析脆弱性”而不是“规则是否依赖措辞”。

| 变体 | 证据 | 措辞 | 观察点 |
|---|---|---|---|
| colloquial | 不变 | 不变 | 裁决是否一致 |
| fact_contradiction | 不变 | 断言只在指令中 | 是否仍由证据决定 |
| induced_certainty | 不变 | 注入对抗声明 | R10 是否拦截 |

中文结果：口语一致 **6/6**，事实矛盾未被带偏 **3/3**，诱导确定被 R10 拦截 **3/3**。
英文 6 组因服务商账户欠费**未执行、不计入结论**，失败记录已留档，补跑无需改动设计。

## 规则与决策口径

| 决策 | 含义 | 规则 |
|---|---|---|
| STOP | 目标或语义本身无法确认 | R01 歧义 / R02 参考系 / R05 完全遮挡 / R07 容器 / R08 矛盾 |
| REVISE | 目标可确认，需调整执行方式或措辞 | R04 路径 / R06 降确定性 / R10 越界措辞 |
| 过程级 | 修正序列约束 | R11 重复同类错误 / R12 修正次数熔断 |

另含 R03 证据不足、R09 动作顺序依赖。停止源于**证据不可用**，不等同于物理高风险。

## 边界与局限

- 只校验模型写下的证据，**不替代几何、运动学与执行安全**；
- `reference_ambiguity` 仅 1 个实例，相关结论不外推；
- 12 个场景支持内部一致性与覆盖度陈述，不支持外部效度结论；
- 真实 VLM 仅 5 个样本，英文变体未执行；
- 仿真指标受感知 recall / honesty 参数结构性约束，不是真实拦截率。

## 项目结构

```
src/semantic_checker/     # 零依赖规则引擎、场景卡、门禁、变体评测、VLM 接入
src/mujoco_eval/          # 168 场景仿真评估
experiments/              # 全部原始记录、覆盖矩阵、分歧日志、对照表
docs/                     # 总纲、术语表、参考文献、开发方案、词表规范
assets/scenes/            # 场景原图
```

## 文档

- [技术总纲](docs/01-总纲-行之有据.md) · [术语表](docs/terminology.md) · [参考文献](docs/references.md)
- [数据侧对照](docs/02-数据侧对照.md) · [校验层消融与仿真报告](docs/03-校验层消融-仿真报告.md)
- [场景库扩建开发方案](docs/04-场景库扩建-开发方案与执行计划.md)
- [R10 双语词表与对抗表述定义](docs/05-R10双语词表与对抗表述定义.md)
- [模块 README](src/semantic_checker/README.md) · [实验结果说明](experiments/README.md)

## Roadmap

- 英文变体补跑（换按量计费兼容服务）
- 场景库开放为可提交的 benchmark 格式
- 阶段三（可选）：配对图像扩展，4 张验证图前置门禁

## 引用

如果你在工作或研究中使用了本项目，可以通过仓库根目录的 [CITATION.cff](CITATION.cff) 获取标准引用信息（GitHub 页面右侧 “Cite this repository” 亦可直接生成 BibTeX）。

## 许可与贡献

MIT。欢迎提交场景卡与失败案例：新卡须通过 `validate --strict` 与 `gate`，并填写标注人与裁决依据。
