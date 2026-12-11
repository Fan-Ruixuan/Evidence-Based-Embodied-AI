# 实验结果说明

本目录只存放**可追溯的运行产物**，不手工编辑。修改评测逻辑请改代码后重跑，避免结果与代码脱节。

## 文件清单

| 文件 | 内容 | 生成命令 | 输入性质 | 一键复现 |
|---|---|---|---|---|
| `human_four_mode.json` | 五场景 × 四模式共 20 条逐案例记录 | `python src/semantic_checker/evaluate.py --output-dir experiments` | 人工冻结场景 + 人工参考裁决 | 是（确定性） |
| `human_four_mode_summary.csv` | 四模式的汇总指标 | 同上 | 同上 | 是（确定性） |
| `sim_metrics.csv` | 168 场景 × 9 组感知参数的消融指标 | `python src/mujoco_eval/run.py --out-dir experiments` | MuJoCo 射线几何真值 + `NoisyVLM` 误差模型 | 是（确定性，需 `requirements-sim.txt`） |
| `sim_report.md` | 自动生成的场景统计与消融表 | 同上 | 同上 | 是 |
| `vlm_comparison.csv` / `.json` | 5 个冻结案例的真实 VLM 对照 | `python src/semantic_checker/vlm.py compare --reviews experiments/vlm_runs/*-review.json --output-dir experiments` | qwen3-vl-plus 原始响应 + 人工确认草稿 | 否（需 API Key 与人工确认） |
| `vlm_runs/*.json` | 每案例的原始响应、解析草稿、结构校验与人工确认标记 | `python src/semantic_checker/vlm.py parse ...`（见模块说明） | 真实模型输出 | 部分（随模型版本变化） |
| `rule_coverage.csv` / `.md` | 12 条规则 × 场景的覆盖矩阵与未覆盖清单 | `python src/semantic_checker/scene_card.py coverage --out-dir experiments` | 场景卡 `human.coverage_rules` 声明 | 是（确定性） |
| `instruction_variants.csv` / `.json` | 18 组指令变体的扰动观察记录与汇总 | `python src/semantic_checker/variants_eval.py --output-dir experiments` | 场景卡 + 变体集，证据固定 | 中文 12 组可复现；英文 6 组因账户欠费记为 error_system，不计入指标 |
| `disagreement_log.csv` | 场景卡分歧记录（场景ID / 分歧 / 归因 / 处置 / 状态 / 复核人） | 人工填写，由 `python src/semantic_checker/scene_card.py gate` 自动核验 | 人工判断 | 是（人工）；未解决项只能是已记录的场景缺陷，否则门禁失败 |
| `vlm_variants/*-review.json` | 英文指令变体的真实 VLM 调用记录，当前 6 份均为 `SYSTEM_ERROR`（DashScope 账户欠费 HTTP 400 Arrearage） | `python src/semantic_checker/vlm.py parse-variants --variants src/semantic_checker/cases/variants/instruction_variants.json --cases src/semantic_checker/cases --base-url ... --model ...` | 真实 API 调用（失败） | 否；属过程留痕，**不进入任何指标**，补跑后由 `variants_eval.py` 自动合并 |

## 阅读这些数字时的注意事项

1. **`schema_compliant`** 指模型**原始输出**是否直接通过结构校验。5 份真实记录中只有 1 份通过，另外 4 份做了仅限标识符、非实体 `object`、非法关系枚举的结构归一，改动记录在 `normalization_notes`，对应 `human_modified_draft=true`。
2. **`matches_human_decision`** 只比较最终三态裁决（PASS / REVISE / STOP），不比较推理过程或中间步骤。
3. **仿真 TPR / FPR 不是真实 VLM 测量**：它来自 `NoisyVLM` 误差模型的参数扫描，用来说明规则行为随“感知自陈诚实度”变化的趋势；在数值上 TPR 受输入 recall 约束，属结构性上限。
4. **样本量**：真实 VLM 为 5 个案例、单模型单次调用；仿真为 168 个场景、9 组参数。均不外推为拦截率、误报率或线上效果。
5. `review_file` 字段为相对仓库根的路径；跨盘符时才回退为绝对路径。
6. **覆盖矩阵的判定一致数**是“声明覆盖 ∩ 整体一致”的联合指标，不是逐规则独立命中的证明；process 级规则（R11/R12）该列记为 —。若后续加入 per-rule trace，本口径需同步更新。
