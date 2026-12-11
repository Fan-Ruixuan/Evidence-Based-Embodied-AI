# 行之有据 · Evidence-Based Embodied AI

> 面向具身开发者的**证据契约与动作前质检工具**：在任务规划之后、几何规划与执行之前，用确定性规则检查空间证据与能力声明，输出可解释的**通过 / 定向修正 / 停止**。

部署位置：`VLM 场景解析 → LLM 任务规划 →【本工具】→ 几何规划 / 碰撞检测 → 机器人控制器`

![CI](https://github.com/Fan-Ruixuan/Evidence-Based-Embodied-AI/actions/workflows/ci.yml/badge.svg) ![License](https://img.shields.io/badge/license-MIT-green) ![Python](https://img.shields.io/badge/Python-3.8%2B-blue) ![status](https://img.shields.io/badge/stage-demo__prototype-orange) ![community](https://img.shields.io/badge/%E6%8E%A2%E6%9C%88%E5%85%B7%E8%BA%AB%E6%99%BA%E8%83%BD%E7%A4%BE%E5%8C%BA-%E6%8A%80%E6%9C%AF%E4%B8%93%E6%A0%8F-9cf)

核心思想：把软件世界成熟的"举证责任"搬进物理世界——**每个候选动作必须出示结构化空间证据**（含观测性质与置信度），证据不足就停止，而非强行规划。本仓库交付可运行的零训练规则校验器（`src/semantic_checker/`，零第三方依赖）与 MuJoCo 仿真评估（`src/mujoco_eval/`）。

> 系列论述的另一半"过程留证"（低成本示教数据采集前端）目前**暂缓**，仅保留设计文档；本仓库代码与评测全部聚焦动作出口。完整论述见 [docs/01-总纲-行之有据.md](docs/01-总纲-行之有据.md)。

## 与已有工作的差异

- **能力边界检查（R10）：拦措辞，不拦物理错误。** 没有深度、尺寸、机械臂参数时，"无碰撞""必然可达"这类断言**无权被声明**，一律拦截并给出合规模板。SafeGate 对照 ISO 标准校验物理动作、Pre-VLA 学习 action chunk 有效性、Agentic Harnesses 用多模型评审计划——三者都不检查"模型是否越界声明了输入信息支撑不了的结论"。
- **定向修正携带机器可读约束**：拦截必回传规则编号、冲突证据与修正建议（"先移开遮挡物「书本」"），而非一句"再想一遍"。
- **零训练、确定性、可回归**：同一输入必得同一裁决，可直接进 CI 做规划器回归测试。

## 架构总览

```mermaid
flowchart LR
    A["底座：图文多模态 RAG<br/>双链路解析 · 父子分块<br/>混合检索 · 证据溯源<br/>（已工程验证）"]
    A -->|"迁移核心：举证责任"| B["过程留证（时间朝后）<br/>数据入口 · 低成本采集前端<br/>原型迭代 · 未落地"]
    A -->|"迁移核心：举证责任"| C["动作举证（时间朝前）<br/>动作出口 · 零训练前置校验<br/>演示原型 · 见 src/"]
    B <-->|"证据单元 Evidence Unit<br/>同一 schema 贯穿两端"| C
```

校验器像施工现场的安全员：不替工人干活、不做力学计算，只拿清单追问——"你说墙后有杯子，亲眼看见了吗？没看见就不许伸手。"

```mermaid
flowchart LR
    A["候选计划<br/>+ 实体与空间关系元组"] --> B{"确定性规则链<br/>R10 能力边界最前<br/>R01~R09 证据与语义风险"}
    B -->|"通过"| C{"语义模型<br/>柔性复核（可选）"}
    B -->|"REVISE / STOP"| R["规则编号 + 冲突证据<br/>+ 定向修正建议"]
    C -->|"不通过"| R
    C -->|"通过"| P["PASS：仅语义候选合规<br/>仍待几何与执行验证"]
    R --> F{"修正流程 R11/R12<br/>重复错误或两次修正上限"}
    F -->|"可定向修正"| A
    F -->|"停止"| O["交还人工 / 请求补充观测"]
```

## 当前成熟度（诚实声明）

| 能力 | 状态 | 证据（点击可查） |
|---|---|---|
| 前置校验器（动作举证） | 演示原型 | 12 条 canonical 规则、56 个单测（[rules.py](src/semantic_checker/rules.py)、[checker.py](src/semantic_checker/checker.py)）；保留旧 `rule_id`，支持 `PASS / REVISE / STOP` |
| 场景库与人工裁决对照 | 12 卡通过准入门禁 | 12 张场景卡（5 基线 + 7 扩展），case 级规则覆盖 **10/10**，裁决与人工参考 **12/12 一致**（[覆盖矩阵](experiments/rule_coverage.md)、[分歧日志](experiments/disagreement_log.csv)）；离线四模式 20 条记录见[汇总表](experiments/human_four_mode_summary.csv)，输入为人工结构化事实，**不是真实 VLM 有效性测量** |
| 真实 VLM 接入 | 首轮实测已完成 | qwen3-vl-plus 跑五张原图：原始 schema 合规 1/5，规则裁决与人工一致 2/5（[对照表](experiments/vlm_comparison.csv)、[原始记录](experiments/vlm_runs/)）；样本仅 5 个，不外推拦截率 |
| 仿真评估 | 规则行为演示 | MuJoCo 168 个场景（遮挡 44 / 可见 124），展示规则层行为边界（[指标](experiments/sim_metrics.csv)、[报告](docs/03-校验层消融-仿真报告.md)）；**非拦截率实测** |
| 底座：图文多模态 RAG | 外部项目经验 | 举证责任思想的来源，代码不在本仓库 |

## Boundaries & Limitations

- **边界定理（本仓库最重要的结论）**：本层的拦截上限 = 感知模型的**自陈诚实度**。模型自信地犯错时，规则无法发现；仿真中 TPR 在数值上等于输入参数 recall，属**结构性上限**而非实测有效性。一旦强制 JSON schema 使字段不再缺失，缺字段分支随之失效，校验器退化为"只拦模型自己承认的错误"。因此本仓库**不宣称拦截率**，只声明这一边界；
- **离线对照不是真实感知评测**：五场景的结构化事实与人工裁决来自同一冻结参考，因此结构化模式的关系正确率 100% 是构造结果，只验证规则与评测管线；自由文本正则也只是词面基线。真实 VLM 首轮实测已完成，但样本仅 5 个（见上方证据表）；
- 本工具仅停留在**软件侧语义推演**，不包含三维重建、物理碰撞检测、运动学求解；这类问题遇到即熔断，交还几何/控制模块；
- 采集前端三条链路仍是设计，**没有真机、没有实测数据**，当前暂缓；
- 本路线不覆盖端到端 VLA、纯三维几何、传统控制路线；原型成熟度不等于产业级可靠性。

## 快速开始

零第三方依赖，Python >= 3.8：

```bash
# 运行演示：拦截"遮挡仍抓取 / 参考系混淆 / 证据不足 / 能力越界措辞"四类错误
python src/semantic_checker/demo.py

# 运行单元测试（零依赖，标准库即可）
python -m unittest discover -s src/semantic_checker/tests -t src -v
# 或（装有 pytest 时）
pytest src/semantic_checker/tests -q
```

也可以使用 Makefile（Linux / macOS / Git Bash）：

```bash
make test       # 零依赖单元测试
make eval       # 五场景四模式离线对照
make sim        # 168 场景仿真评估（需先安装 requirements-sim.txt）
make gate       # 阶段一准入门禁（场景卡、覆盖、一致率、分歧处置）
```

阶段三五场景人工裁决集与四模式离线对照：

```bash
python src/semantic_checker/evaluate.py --output-dir experiments
# 输出 human_four_mode.json（20 条记录）与 human_four_mode_summary.csv
```

真实 VLM 使用 OpenAI 兼容接口，原始响应保存后必须人工确认草稿才能运行规则；命令见[校验器模块说明](src/semantic_checker/README.md)。五张冻结场景原图已归档在 `assets/scenes/`，首轮 qwen3-vl-plus 对照结果见 [vlm_comparison.csv](experiments/vlm_comparison.csv)。

阶段二仿真实验（需 `pip install -r requirements-sim.txt`，CPU 即可）：

```bash
python src/mujoco_eval/run.py            # 168 个场景（遮挡 44 / 可见 124）批量评估 -> experiments/
python src/mujoco_eval/run.py --render   # 额外渲染遮挡/可见示例图 -> assets/sim/
```

示例——拦截"杯子被书本挡住仍规划去拿"：

```python
from semantic_checker.schema import ActionCandidate, SpatialRelation
from semantic_checker.checker import SemanticChecker

# 规划器候选动作："抓取杯子"，但证据明确显示杯子被书本完全遮挡
action = ActionCandidate(
    action="grasp",
    target="杯子",
    evidence=[
        SpatialRelation(subject="杯子", relation="occluded", object="书本",
                        reference_frame="image", confidence=0.9, observed=True),
    ],
)

verdict = SemanticChecker().check(action)
print(verdict.passed)             # False
print(verdict.decision)           # REVISE
print(verdict.canonical_rule_id)  # R05
print(verdict.suggestion)         # 先移开遮挡物「书本」，确认可见后重新规划
```

## 项目结构

```text
.
├── README.md                    # 门面（本文件）
├── LICENSE                      # MIT
├── docs/                        # 长篇文档
│   ├── 01-总纲-行之有据.md       # 系列第一篇：完整论述（含 20 篇参考文献）
│   ├── 02-数据侧对照.md          # 占位符，第二篇开展后替换
│   ├── 03-校验层消融-仿真报告.md  # 第三篇第一版：MuJoCo 遮挡场景消融
│   ├── terminology.md           # 术语表（RAG / VLA / CBF / 阶段幻觉……）
│   └── references.md            # 参考文献一览表
├── assets/                      # 图片
│   ├── framework.png            # 图 1 框架总览图
│   ├── positioning-map.png      # 图 2 安全机制二维定位图
│   └── sim/                     # 仿真示例图（遮挡 / 可见）
├── experiments/                 # 实验结果与逐文件说明（见 experiments/README.md）
├── requirements-sim.txt         # 阶段二依赖（mujoco / numpy / Pillow）
├── src/
│   ├── semantic_checker/        # 阶段一/三：零训练规则校验与人工对照（可运行）
│   │   ├── schema.py            # 实体 / 空间关系 / 候选步骤 / 三态裁决
│   │   ├── parser.py            # 词面文本解析 + 严格 JSON 结构校验
│   │   ├── rules.py             # 冻结方案 R01~R12（旧 rule_id 保持兼容）
│   │   ├── checker.py           # 计划顺序检查 + R11/R12 修正状态 + 原熔断器
│   │   ├── evaluate.py          # 五场景 × 四模式离线对照
│   │   ├── vlm.py               # OpenAI 兼容 VLM + Mock + 人工确认门闩
│   │   ├── scene_card.py        # 场景卡校验 + 规则覆盖矩阵
│   │   ├── cases/               # 五场景人工裁决集 + 场景卡 JSON Schema
│   │   ├── demo.py              # 阶段一七个文本案例演示
│   │   └── tests/               # 单元测试（100 个）
│   └── mujoco_eval/             # 阶段二：MuJoCo 仿真评估
│       ├── scene.py             # 桌面 / 杯子 / 书本 MJCF 场景
│       ├── geometry.py          # 射线几何真值 + 相机布置
│       ├── perception.py        # 感知基线（Oracle / NoisyVLM 误差模型）
│       ├── evaluate.py          # 消融网格与指标
│       ├── run.py               # 命令行入口
│       └── tests/               # 几何真值冒烟测试
└── .github/                     # Issue 模板（Bug 反馈 / 知识飞轮）
```

## Roadmap

进度同步维护在 GitHub Projects 看板（Todo / In Progress / Done 三列）：
> 看板地址：[Roadmap 看板](https://github.com/users/Fan-Ruixuan/projects/2/views/1?layout_template=board)

| 篇 | 主题 | 核心工程问题 | 状态 |
|---|---|---|---|
| 一 | 总纲：经验证据化的工程范式 | —— | 本仓库发布 |
| 二 | 数据侧对照 | 证据化处理能否提升下游规划成功率？ | 计划中 |
| 三 | 校验层消融 | 规则与模型的分工、熔断阈值、同期对比 | 进行中（仿真 v1 + 五场景离线对照 + 真实 VLM 首轮已完成，下一步扩样） |
| 四 | 产品化调研 | 低打断交互对记录意愿的真实影响 | 计划中 |
| 五 | 飞轮方向 | 跨路线语义对齐 + 难例回流 | 计划中 |

代码侧里程碑：

- **阶段一（已完成）**：Python 文本模拟——自由文本指令 -> 空间元组 -> 规则拦截 -> 熔断；含能力边界规则 R10；
- **阶段二 v1（已完成）**：MuJoCo 桌面遮挡场景批量评估——168 个场景、射线几何真值，展示规则行为边界（[报告](docs/03-校验层消融-仿真报告.md)）；
- **阶段三（首轮实测已完成）**：12 个 canonical 规则、五场景人工参考裁决集（含五张原图）、四模式 20 条离线记录、OpenAI 兼容 VLM 接入均已完成；已用 qwen3-vl-plus 跑通五张原图首轮对照（原始 schema 合规 1/5，与人工一致 2/5），样本仅 5 个，不外推拦截率。

暂缓：过程留证采集前端（帧差抽帧、三重绑定），待动作出口闭环后再评估。

## FAQ / Known Criticisms

**Q1：没有真机，怎么证明这套东西有意义？**
本工具的定位是分层防御中**最便宜的第一道**语义过滤，验证不需要真机：规则是确定性函数，正确性由单元测试与反事实输入保证（修改遮挡、参考系、证据字段，裁决随之改变）。真正需要外部数据回答的不是"规则对不对"，而是"上游模型多常自陈不实"——这正是边界定理所指的依赖项，也是先接真实 VLM、再扩样本的原因。真机只有在进入几何/控制层时才必需，而那已超出本工具声明的能力边界。

**Q2：为什么不用 MADRA / SafeGate / VIRF 那样的重机制？**
差异不在"谁更安全"——它们保证更强——而在**组织原则的来源**：MADRA 来自辩论理论，SafeGate 来自形式化安全标准，VIRF 来自可验证逻辑；本框架"每个候选动作必须出示空间关系元组作为证据"来自 RAG 举证责任，因而不需要多智能体交互、形式化分解或仿真基建。代价是只给语义级弱保证——它不替代重机制，而是与控制屏障函数、安全强化学习**层叠部署**：弱保证模块便宜拦住低级错误，强保证模块守住底线。

**Q3：规则校验器误报了怎么办？**
承认这是核心风险。设计上的应对有三：规则只拦"人类一眼看出蠢"的语义错误，不碰几何；拦截时必带定向修正建议（"先移开遮挡物"）而非单纯拒绝，规划可低成本改写重试；熔断阈值可配置，宁可"看不清就不动"，把最终裁决权交还人工。仿真显示：误拦率对"感知模型是否如实标注字段"极其敏感（诚实度 100% 时 0%，50% 时约 54%）——所以第一优先级不是加规则，而是强制结构化输出。**注意这组数字来自自设误差模型，是规则行为的参数扫描，不是真实误报率**（[报告](docs/03-校验层消融-仿真报告.md)）。

**Q4：和 SayCan 的 affordance 打分有什么区别？**
SayCan 在"语言说有用"与"affordance 说可行"之间做概率相乘，依赖一个**学出来的**可供性模型；本框架的规则是**零训练**的确定性检查，且强制要求证据出示"观测性质"（亲眼所见/推测）与参考坐标系——专治主流轻量流水线"VLM 自由描述 + LLM 一次性出动作"里"画面没证据也敢出动作"的问题。二者可叠加：affordance 管可行性，本框架管证据合规。

**Q5："单模型不可自我审查"，校验器自己不也是模型/规则吗？**
校验器是独立于生成模型的**外部确定性检查**，与 IETF Asimov 草案"确定性拒绝名单 + LLM 复核"的双门设计独立同构：规则优先于模型，模型只做柔性复核。它不审查自己，只审查别人。

**Q6：和 Agentic Harnesses / Pre-VLA 这些前置校验工作有什么区别？**
它们校验的是**计划与动作的物理可行性**：Agentic Harnesses 用 LLM-as-a-Judge 集成评审计划，Pre-VLA 训练双分支头预测 action chunk 有效性，都需要多模型推理或训练数据。本工具零训练，检查的是另外两样东西：**证据契约合规**（字段、观测性质、参考系）与**能力声明边界**（R10 拦"无碰撞"这类越界措辞）。二者不冲突，可层叠部署：本工具先做低成本的契约与措辞检查，重机制再做物理可行性判断。

## 文档导航

- [总纲：行之有据（第一篇完整论述）](docs/01-总纲-行之有据.md)
- [校验层消融：MuJoCo 遮挡场景仿真实验（第三篇 v1）](docs/03-校验层消融-仿真报告.md)
- [术语表：RAG / VLA / CBF / 阶段幻觉 / 证据单元……](docs/terminology.md)
- [参考文献一览（20 篇，行业数据 / 学术 / 法律案例）](docs/references.md)
- [数据侧对照实验设计（占位）](docs/02-数据侧对照.md)
- [校验器模块说明：12 规则、人工裁决集与真实 VLM 接入](src/semantic_checker/README.md)

## 参与

- 发现论述错误、逻辑漏洞 → 提 [Bug report](.github/ISSUE_TEMPLATE/bug_report.yml)；
- 论文线索、行业观察、复现尝试 → 提 [知识飞轮](.github/ISSUE_TEMPLATE/knowledge_flywheel.yml)，本仓库长期沉淀为具身智能证据化知识库；
- 想先聊聊 → GitHub Discussions。

> 探月具身智能社区 · 技术专栏 系列总纲第一篇。记录让好经验不必重来，校验让坏动作不必发生。
