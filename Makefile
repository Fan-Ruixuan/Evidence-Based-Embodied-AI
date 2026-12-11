# 统一命令入口（Linux / macOS / Git Bash；Windows 可直接用对应的 python 命令）
PYTHON ?= python

.PHONY: help test test-sim demo eval sim coverage gate variants

help:
	@echo "make test      零依赖单元测试（规则/场景卡/变体，数量以实际输出为准）"
	@echo "make test-sim  仿真几何测试（需 pip install -r requirements-sim.txt）"
	@echo "make demo      运行文本案例演示"
	@echo "make eval      复现五场景四模式离线对照 -> experiments/"
	@echo "make sim       复现 168 场景仿真评估 -> experiments/（需仿真依赖）"
	@echo "make coverage  生成 12 条规则 × 场景的覆盖矩阵"
	@echo "make gate      阶段一准入门禁（数量/格式/配对/覆盖/一致率/分歧处置）"
	@echo "make variants  指令扰动离线观察 -> experiments/"

test:
	$(PYTHON) -m unittest discover -s src/semantic_checker/tests -t src -v

test-sim:
	$(PYTHON) -m unittest discover -s src/mujoco_eval/tests -t src -v

demo:
	$(PYTHON) src/semantic_checker/demo.py

eval:
	$(PYTHON) src/semantic_checker/evaluate.py --output-dir experiments

sim:
	$(PYTHON) src/mujoco_eval/run.py --out-dir experiments

coverage:
	$(PYTHON) src/semantic_checker/scene_card.py coverage --out-dir experiments

gate:
	$(PYTHON) src/semantic_checker/scene_card.py gate

variants:
	$(PYTHON) src/semantic_checker/variants_eval.py --output-dir experiments
