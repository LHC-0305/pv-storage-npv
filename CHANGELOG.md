# 技术口径与变更记录

## [0.2.0] - 2026-12-30

- 接入磷酸铁锂储能公开锚点与参数登记：新增 `src/pvstorage/lfp_anchors.py` 与 `docs/lfp_parameter_registry.md`，汇总 Sandia/PNNL/NREL ATB/BLAST/Keil/阳光/Tesla/Naumann 等公开端点、数据集与口径边界，无来源年率不采用；`FinanceParams.battery_degradation=0.02` 与 `battery_cycle_life=6000` 演示默认值保持不变并明确标注演示假设。
- 接入折现率与融资政策参数：新增 `src/pvstorage/finance_policy_anchors.py` 与 `docs/discount_parameter_registry.md`，落实概念六分法、LPR 与政策时点锚（as_of 与有效期说明）、136/114 号文机制参数、IEA/IRENA WACC 区间与 WACC 输入护栏；`FinanceParams.discount_rate=0.06` 演示默认值保持不变。manifest 新增来源登记并接入离线一致性守卫与测试断言。

## v0.1.0（当前 main 基准参数更新）

### 储能默认效率与寿命基准切换

- **交流侧往返效率默认基准**：由演示对称充放电效率 `η_c = η_d = 0.95`（交流 RTE = 90.25%）切换为 `√0.85`（交流 RTE = **85%**，来源 NREL ATB 2025 公用事业级电池储能规划页）。模型内部所有显式传入效率的求解器与测试夹具不受影响，仅默认 `TechParams` 采用新中心值。
- **寿命与 FOM 口径**：默认日历寿命上限 `battery_calendar_life_years=15.0` 与 NREL 15 年一致；NREL 同页固定运维 FOM = 初始投资 4%（含 augmentation 补容）作为对照说明记录，仓内默认演示运维率 `om_rate=0.015` 与第 12 年换电池 50% 仍标独立演示假设，两套口径不混用、不叠加。
- **新增模块 `src/pvstorage/public_benchmarks.py`**：提供 `tech_at_rte`、RTE 敏感性带评估（82.21% / 85% / 89.23% / 92.5%，分别注明转载层级、效率口径与厂商峰值冲突）、CNESA 2025-10 系统层与 EPC 层分层对照（4h 系统 601.7 vs 4h EPC 791.4 元/kWh）、BNEF 2026 交钥匙中国 75 美元/kWh 设备层对照（注明非 EPC），以及 `evaluate_life_augmentation`（15 年无补容基准 vs 20 年延保计补容情景，二选一计费不叠加 FOM 补容与换电投资）。

### 默认算例基准数值重算（旧 RTE=90.25% → 新 RTE=85%）

- 北京商业楼宇默认场景（1,200 kW 光伏 + 1,800 kWh 储能，网格最优容量档位不变）：
  - 25 年 NPV：**944.3 → 923.4 万元**（精确值 9,442,570.61 → 9,234,029.01 元）；IRR：**21.76% → 21.44%**。
  - 静态回收期 4.41 → **4.47 年**；折现回收期 5.30 → **5.38 年**；首年节省电费 137.8 → **136.0 万元**。
  - 首年基准电费口径购电量 2,248 → **2,279 MWh**、自给率 51.6% → **51.3%**、电池等效循环 315 → **308 次/年**。
- 调度上界同步重算：同容量 LP 首年节省 142.4 → **140.2 万元**、NPV 1,000.8 → **973.8 万元**；联合 LP 最优容量 1,861.2 → **1,887.3 kWh**、NPV 1,001.2 → **974.8 万元**；全年 MILP NPV **973.8 万元**。
- 蒙特卡洛 P5/P50/P95：551.3/925.1/1,361.6 → **534.1/903.7/1,335.5 万元**；康斯坦茨真实家庭负荷最优仍为 6 kW + 2 kWh，NPV **8,603 → 8,461 元**；两部制需量专题规则削峰 NPV **1,005.0 → 983.7 万元**（较无需量基准 +60.3 万元）；全网格 SAA 确定性/均值最优仍为 1,200/1,800（均值 **933.2 万**），CVaR5 最优仍为 1,200/1,500（CVaR5 **544.3 万**）。
- `scripts/run_demand_case.py` 原先写死的无需量基准 `944.3`/`+60.7` 已改为实时 `evaluate_candidate` 计算；重跑 `run_example.py`、`run_demand_case.py`、`run_real_household.py`、`run_full_grid_robust.py`、`make_figures.py` 与 `examples/run_custom_load.py` 并同步 README、方法论文档及图表。

### 数据来源清单（`docs/data_sources.json`）

- 条目数由 **11 → 23**：新增 12 条（NREL ATB 2025 效率寿命基准、CNESA 系统与 EPC 价格、BNEF 2026 交钥匙、中电联转载效率边界、阳光白皮书效率上沿、GB/T 36558 参考下限、136 号、江苏 5 号、1192 号背景、江苏 1208 竞价第三方待核验、CESA 2024 历史 EPC 转载待核验）。
- 零价差负结果（全年 0.65 元/kWh 平电价、1,200/1,800 固定容量）在新默认 RTE=85% 下复算：储能增量 NPV 为 **-2,504,085.52 元**（负结果性质保持）。
- `scripts/verify_data_sources.py` 增加默认 RTE=0.85 断言、CNESA/BNEF 锚点与 `public_benchmarks.py` 常量及源码 SHA-256 对账、北京基准 NPV/IRR 实时对账、CC 许可与待核验禁入模型检查。

## 2026-12-30 基准对账与历史快照标注更新

- 来源表 `beijing_demo_case_npv` 与模型实算绑定为 923.4029 万元（对应 README 923.4 万元、IRR 21.44%），verify 增加北京场景 `evaluate_candidate` 在线重算对账，篡改来源数值立即报错。
- `RELEASE_NOTES.md` 中首发默认 RTE 90.25% 旧口径的 NPV/IRR 历史数字逐行补充快照标注，避免与现行 RTE 85% 口径混淆。
