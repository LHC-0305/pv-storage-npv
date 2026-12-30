# 更新日志（Release Notes）

## v0.1.0 — 日前滚动 MPC 调度 + 向量化批量仿真 + 全网格随机寻优（SAA/CVaR5）

### 新增
- **日前滚动 MPC 调度（可实现的预测调度基准）**
  - 新增 `src/pvstorage/mpc_dispatch.py`：每日用 24h 日前完美预测求解调度 LP，SOC 跨日传递，并施加“日末储能 ≥ 日初储能”日循环约束；8,760 小时约 4.2 秒。
  - 默认算例（1,200/1,800）：首年节省 **142.4 万元**（较规则 +4.6 万元），NPV **1,000.8 万元**，循环 406.5 次/年，与全年完美预见 LP 几乎一致；说明规则策略少省的 4.6 万元来自规则本身而非预测视野。（注：本行 1,000.8 / 142.4 / 953.8 / 942.5 万元均为首发默认 RTE 90.25% 旧效率口径的历史快照值，仅作版本历史留痕；现行默认 RTE 85% 基准为 NPV 923.4 万元，见 README 现行基准表。）
  - 接入 `run_analysis`（默认 `include_mpc=True`，需量电费 > 0 时跳过）、Markdown 报告、Excel「调度对照」表、界面总览对照说明；能量守恒与 SOC 边界有测试。
- **向量化批量仿真 + 全网格随机寻优（SAA + CVaR5）**
  - `simulate_batch` 将规则仿真向量化到候选维度，与标量 `simulate` 数值一致（最大误差 6.1e-9）；143 个候选一次仿真约 1.21 秒。
  - `run_full_grid_robust_sizing` 对全部 13 × 11 = 143 个候选、40 个共同随机场景做样本平均近似（SAA），耗时约 43 秒；输出确定性/均值/CVaR5 最优。
  - 默认算例：确定性最优与均值最优均为 **1,200/1,800**（均值 953.8 万、P5 637.5 万、CVaR5 555.8 万）；**CVaR5 最优为 1,200/1,500**（均值 942.5 万、P5 640.0 万、CVaR5 558.6 万）。与 Top 5 × 80 的 CVaR5 最优（1,200/1,800）不同，说明稳健选型对候选集与抽样次数敏感。（注：本行 1,000.8 / 142.4 / 953.8 / 942.5 万元均为首发默认 RTE 90.25% 旧效率口径的历史快照值，仅作版本历史留痕；现行默认 RTE 85% 基准为 NPV 923.4 万元，见 README 现行基准表。）
  - 新增 `scripts/run_full_grid_robust.py`、`outputs/example_robust_fullgrid.csv`、`outputs/example_fullgrid_robust_summary.md`；界面「敏感性」页签新增「▶️ 运行全网格随机寻优（约 50 秒）」按钮（需量电费为 0 时可用）。
- **文档与测试**：README 与 `docs/methodology.md` 同步；含专项进阶测试模块 `tests/test_v8_advanced.py`（当前全量 pytest 收集并通过 65 项）。

### 变更
- 版本号升级至 **0.1.0**（`pyproject.toml`、`pvstorage.__version__`、打包脚本同步）。
- `scripts/run_example.py` 摘要增加日前滚动 MPC 一行；`outputs/example_report.md` 与 Excel「调度对照」表新增 MPC 对照。

### 验证
- 当前全量 pytest 实跑通过 **65 项**（详见最新 CI 运行结果）。
- `scripts/run_example.py`（约 83 秒）、`scripts/run_full_grid_robust.py`（43.3 秒）、`scripts/run_real_household.py`、`scripts/run_demand_case.py` 正常生成输出；`scripts/make_figures.py` 12 张 PNG。
- Streamlit AppTest：默认商业场景（含 MPC）0 exceptions / 0 errors（30.9 s），指标 1,200/1,800、NPV 944.3 万元（注：此系首发时默认 RTE 90.25% 旧效率口径的首版快照记录；现行默认 RTE 85%（NREL ATB 2025）口径下对应 NPV 为 923.4 万元，详见 README 现行基准表），按钮含「全网格随机寻优」；全新虚拟环境实际启动 HTTP 200。

