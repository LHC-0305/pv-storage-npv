# ☀️ 光储容量配置与 NPV 测算平台

[![CI](https://github.com/LHC-0305/pv-storage-npv/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/LHC-0305/pv-storage-npv/actions/workflows/ci.yml)

> 输入城市辐照、电价机制、负荷曲线与光伏/储能单价，平台用**逐时能量平衡仿真 + 容量网格寻优 + 典型日聚类离散 MILP + 全年 8,760h 离散 MILP + 全生命周期财务模型**，输出最优光伏/储能容量、年发电量、自发自用率、NPV、LCOE、回收期与敏感性分析；支持**倾斜面辐照转换（Erbs + Liu-Jordan）与最佳倾角搜索**、**线性规划**同容量调度上界与**联合容量-调度理论上界**、**逐年 8,760 小时退化仿真**、**雨流计数电池健康校核**、**蒙特卡洛**与**稳健/CVaR 容量选型**、**月度需量电费（两部制电价）与需量感知削峰**、**日前滚动 MPC** 与**全网格随机寻优（SAA/CVaR5）**，并附带**真实实测家庭负荷案例**（OPSD，CC BY 4.0）。

![界面截图](docs/screenshot.png)

纯 Python 实现，核心计算与 Streamlit 界面分离，可测试、可复算、可扩展。**README 与 `outputs/` 中的所有示例数字均由仓库脚本实际运行生成，未做人工修饰。**

---

## 1 分钟看懂示例

默认算例：**北京 · 商业楼宇（合成演示负荷，峰值 800 kW）· 峰谷套利**；辐照/温度来自 NASA POWER 2023 逐时公开数据；搜索网格 13 × 11 = 143 个候选；光伏 0–1,200 kW（步长 100 kW）、储能 0–3,000 kWh（步长 300 kWh）；默认水平面（倾角 0°）。

| 指标 | 结果 |
| --- | --- |
| 最优容量（网格 + 规则策略） | **1,200 kW 光伏 + 1,800 kWh 储能**（光伏顶到 1,200 kW 上限，紧约束） |
| 初始投资 CAPEX | **564.0 万元**（光伏 384 万 + 储能 180 万） |
| 25 年 NPV | **944.3 万元**（折现率 6%） |
| IRR / LCOE | **21.76%** / **0.428 元/kWh** |
| 静态 / 折现回收期 | **4.41 年** / **5.30 年** |
| 首年节省电费 | **137.8 万元**（基准电费 553.1 万 → 优化后 415.3 万） |
| 年发电量 / 上网电量 | **1,412 MWh** / **64 MWh** |
| 年购电量 / 自用率 / 自给率 | **2,248 MWh** / **95.5%** / **51.6%** |
| 电池等效循环 / 更换 | **315 次/年**；第 **12** 年更换（90 万元） |
| 同容量 LP 最优调度 | 首年节省 **142.4 万元**（+4.6 万，+3.4%），NPV **1,000.8 万元**（+56.5 万），循环 406 次/年 |
| 联合 LP（连续容量 + 最优调度） | **1,200.0 kW + 1,861.2 kWh**，NPV **1,001.2 万元**（+56.9 万），首年节省 143.2 万元 |
| **全年 MILP（离散容量 + 最优调度）** | **1,200 kW + 1,800 kWh**，首年节省 **142.4 万元**，NPV **1,000.8 万元**（+56.5 万），IRR 22.62%，循环 406.5 次/年（约 11–40 秒） |
| 典型日聚类 + 离散 MILP | 12 个典型日，步长 100 kW / 300 kWh → **1,200 kW + 1,800 kWh**，全年校核 NPV **944.3 万元**（与网格最优一致） |
| 逐年退化仿真校核 | NPV **938.2 万元**（较首年 × 衰减系数近似 944.3 万元，−6.1 万，−0.6%） |
| 雨流计数电池健康 | 年雨流循环 **416 次**（等效满循环 315 次），最大 DoD **100%**、平均 **80%**；循环寿命 **18.8 年**、日历寿命 15 年 → 综合 EOL **15.0 年**（主模型第 12 年更换，偏保守） |
| 蒙特卡洛（300 次，固定最优容量） | NPV P5/P50/P95 = **551.3 / 925.1 / 1,361.6 万元**，均值 938.1，P(NPV>0)=100% |
| 稳健选型（Top 5 × 80 抽样，共同随机数） | 1200/1800：均值 **956.4 万**、P5 **615.9 万**、CVaR5 **572.5 万**；确定性/均值/CVaR5 最优均为 **1,200 kW + 1,800 kWh** |
| 最佳倾角（北京，正南） | **35°**，年 POA 1,731 kWh/m²（水平面 1,510，**+14.6%**） |
| **真实家庭负荷案例**（康斯坦茨 OPSD 2017） | **6 kW 光伏 + 2 kWh 储能**，NPV **8,603 元**，LCOE **0.354 元/kWh**，回收期 **8.53 年**，年用电 2,797.5 kWh |
| **需量电费专题**（40 元/kW·月，两部制） | 规则削峰：1,200/1,800，NPV **1,005.0 万元**，需量电费 34.7→29.8 万/年；同容量 LP **1,134.4 万元**（需量 20.7 万/年）；联合 LP 1,200/1,928 kWh，NPV **1,136.3 万元** |
| **日前滚动 MPC**（日末 SOC ≥ 日初） | 首年节省 **142.4 万元**（较规则 +4.6 万元），NPV **1,000.8 万元**，循环 406.5 次/年，与全年完美预见 LP 几乎一致 |
| **全网格随机寻优**（143 候选 × 40 场景，SAA） | 确定性/均值最优 1,200/1,800（均值 953.8 万，P5 637.5 万，CVaR5 555.8 万）；**CVaR5 最优 1,200/1,500**（均值 942.5 万，P5 640.0 万，CVaR5 558.6 万） |

**演示口径边界声明**：上表 NPV / IRR / LCOE / 回收期均为默认中国口径电价与设备造价等**演示参数**下的模型测算结果（非真实项目决算或收益承诺）；康斯坦茨行虽使用真实家庭负荷形状，其电价与造价仍为演示参数，不可外推为当地实际收益。

**关键结论**：

- 在默认电价与造价下，最优光伏顶到 1,200 kW 屋顶/并网上限（紧约束），储能 1,800 kWh 落在搜索范围内点，主要用于谷充峰放套利；界面会主动提示约束是否起作用。
- 同容量 LP 完美预见调度比规则启发式首年多省 4.6 万元（+3.4%），说明规则策略偏保守但仍有改进空间。
- 联合 LP（连续容量）给出理论最优 1,200 kW + 1,861.2 kWh、NPV 1,001.2 万元；**全年 MILP** 在离散步长（100 kW / 300 kWh）上直接求得 **1,200 kW + 1,800 kWh、NPV 1,000.8 万元**，仅比连续理论上界低 0.4 万元，同时验证了典型日 MILP 选出的离散容量。
- 逐年退化校核 NPV 比主模型低 6.1 万元（−0.6%），近似口径偏差可控。
- 雨流计数显示循环寿命 18.8 年、日历寿命 15 年，综合 EOL 15 年；主财务模型第 12 年更换偏保守，为电池更换支出留出安全边际。
- 稳健选型中 1,200/1,500 的 P5（616.2 万）比 1,800 的 615.9 万高 0.4 万元，但均值（946.9 vs 956.4 万）与 CVaR5（571.4 vs 572.5 万）均更低，因此 1,800 kWh 仍是确定性、均值与 CVaR5 三种口径下的共同最优。
- 两部制电价专题（需量 40 元/kW·月）：月度需量电费基准 34.7 万元/年；规则削峰把需量电费降到 29.8 万元/年，NPV 1,005.0 万元（较无需量电费基准 +60.7 万元）；同容量 LP 与联合 LP 通过月度峰值变量进一步把需量电费降到 20.7/20.9 万元/年，NPV 1,134.4/1,136.3 万元，说明需量管理价值显著且规则削峰仍偏保守。
- **日前滚动 MPC**（每日 24h 日前预测 LP、日末储能 ≥ 日初）首年节省 142.4 万元、NPV 1,000.8 万元，与全年完美预见 LP 几乎一致：说明在该峰谷电价结构下，规则策略少省的 4.6 万元来自规则本身，而非预测视野。
- **全网格随机寻优**（全部 143 个候选 × 40 个共同随机场景，向量化批量仿真约 43 秒）：均值最优仍是 1,200/1,800（均值 953.8 万、P5 637.5 万、CVaR5 555.8 万），但 **CVaR5 最优变为 1,200/1,500**（均值 942.5 万、P5 640.0 万、CVaR5 558.6 万）；与 Top 5 × 80 的结论不同，说明稳健选型对候选集与抽样次数敏感，全网格 SAA 更稳健。
- 以上 LP/MILP 均为完美预见基准（联合 LP 连续容量、全年/典型日 MILP 离散容量），不代表规则策略可直接实现的收益；结果不构成投资建议。

---

## 图表

![NPV 容量寻优热力图](docs/figures/npv_heatmap.png)

![全生命周期现金流](docs/figures/cashflow.png)

![典型日逐时功率平衡](docs/figures/typical_day.png)

![敏感性分析龙卷风图](docs/figures/sensitivity_tornado.png)

![月度电量](docs/figures/monthly_energy.png)

![调度策略对照](docs/figures/lp_comparison.png)

![光伏倾角扫描](docs/figures/tilt_scan.png)

![蒙特卡洛 NPV 分布](docs/figures/montecarlo.png)

![雨流计数电池 DoD 分布](docs/figures/battery_health.png)

![稳健容量选型](docs/figures/robust_sizing.png)

![真实家庭负荷典型日（OPSD 2017）](docs/figures/real_household_day.png)

![两部制电价月度削峰效果](docs/figures/demand_peak_shaving.png)

更多数值见 [`outputs/example_summary.md`](outputs/example_summary.md) 与 [`outputs/example_real_household_summary.md`](outputs/example_real_household_summary.md)。

---

## 功能特性

- **逐时能量平衡仿真**：8,760 小时逐时计算光伏直供、富余充储、上网、储能放电、电网购电，严格满足电量守恒。
- **两种储能策略**：`峰谷套利`（谷段充电、峰段放电、平段保留）与 `自发自用优先`；支持峰谷分时与平价电价、自定义峰谷时段与需量电费。
- **月度需量电费与削峰**：有日历时间戳时按自然月峰值购电计费；规则策略在 `tou` 下启用月度削峰（目标 85% 负荷峰值、保留 25% 电量给峰段套利、谷段充电不抬高月度峰值）；同容量 LP、联合 LP 与全年 MILP 均含月度峰值变量，可精确优化两部制电价下的容量与调度。
- **容量网格寻优**：在用户给定上限与步长内穷举全部组合（含 0/0 方案），以 NPV 最大为目标；提示上限是否起作用。
- **倾斜面辐照与最佳倾角**：Erbs 散射分离 + Liu-Jordan POA 转换；界面可调倾角/方位角/反照率，并扫描正南最佳倾角。
- **日前滚动 MPC 调度**：每日 24h 日前预测 LP 滚动优化，SOC 跨日传递且日末储能 ≥ 日初；是可实现的预测调度基准，与规则策略、全年完美预见 LP 三方对照（默认算例首年节省 142.4 万元，与 LP 几乎一致）。
- **全网格随机寻优（SAA + CVaR5）**：向量化批量仿真（143 候选约 1.2 秒/场景）+ 共同随机数 40 场景，覆盖全部 13×11=143 个候选（不再只取 Top 5），比较确定性、均值与 CVaR5 最优；默认算例 CVaR5 最优为 1,200/1,500 kWh。
- **线性规划调度上界**：对最优容量用 `scipy.optimize.linprog`（HiGHS）求解完美预见调度，量化规则策略与最优调度的差距。
- **联合容量-调度 LP**：在「容量寻优」页签按需把光伏/储能容量与逐时调度放入同一个 LP（连续容量），给出 NPV 理论上界。
- **全年 8,760h 离散容量 MILP**：在「容量寻优」页签按需求解完整 8,760 小时 × 离散容量（步长同侧栏）的 MILP（HiGHS，约 11–40 秒），给出离散容量下可实现的调度最优基准。
- **典型日聚类 + 离散容量 MILP**：k-means++ 将全年聚为 12 个代表日，MILP 联合优化离散容量与调度（约 0.8 秒），再回到全年 8,760 小时规则策略校核并做邻域精修；默认算例与网格最优一致。
- **逐年退化校核**：按光伏年衰减 0.5%、电池容量年衰减 2% 逐年重跑 8,760 小时仿真，量化与“首年 × 衰减系数”近似的差异。
- **雨流计数电池健康**：ASTM E1049 四点雨流计数 + DoD 循环寿命 `N(DoD)=N_full×(1/DoD)^k` + Palmgren-Miner 线性损伤 + 日历寿命，输出循环寿命、综合 EOL 与 DoD 分布直方图。
- **蒙特卡洛风险分析**：固定最优容量，对电价/光伏单价/储能单价/辐照独立正态抽样（300 次），输出 P5/P50/P95、均值、标准差与 P(NPV>0)。
- **稳健容量选型（CVaR）**：对确定性 NPV 前 5 名候选使用共同随机数抽样（电价 σ15%、光伏/储能单价 σ10%、辐照 σ5%、负荷 σ5%，80 次），比较基准/均值/P5/CVaR5，输出确定性最优、均值最优与 CVaR5 最优。
- **真实实测负荷示例**：内置 OPSD 2017 康斯坦茨家庭负荷（CC BY 4.0）与 NASA POWER 2017 气象，界面可直接选择「康斯坦茨 + 真实家庭负荷」，脚本一键复现并导出报告/Excel。
- **报告与导出**：一键导出 Markdown 报告、Excel 多表工作簿（摘要/调度对照/联合优化/候选方案/电池健康/稳健选型/敏感性/年度现金流/逐时结果）与逐时 CSV。
- **可测试**：核心模块不依赖 Streamlit/Plotly；**65 个单元测试**覆盖能量守恒、SOC/功率约束、NPV 手工对账、LCOE、IRR、回收期、循环寿命、LP 上界与守恒、联合 LP/全年 MILP、典型日聚类/MILP、雨流计数与电池健康、稳健选型/CVaR、真实负荷、需量电费、时段解析、逐年校核、POA 倾角、蒙特卡洛、寻优一致性、敏感性方向、Excel/报告导出；附 GitHub Actions CI。

---

## 快速开始

环境要求：Python ≥ 3.10（已在 Python 3.11 验证）。

```bash
# 1) 安装依赖（建议使用虚拟环境）
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS / Linux: source .venv/bin/activate
pip install -r requirements.txt

# 2) 启动界面
streamlit run app.py

# 3) 运行单元测试
pytest -q

# 4) 复算默认商业示例（含倾角、联合 LP、全年 MILP、日前滚动 MPC、逐年校核、蒙特卡洛、典型日 MILP、稳健选型）
python scripts/run_example.py

# 5) 复算真实家庭负荷示例（OPSD 2017，CC BY 4.0）
python scripts/run_real_household.py

# 6) 两部制电价（需量电费）专题
python scripts/run_demand_case.py

# 7) 全网格随机寻优（143 候选 × 40 场景，约 45 秒）
python scripts/run_full_grid_robust.py

# 8) 重新生成图表
python scripts/make_figures.py

# 9) 用示例 CSV 走一遍自定义负荷流程 + 真实家庭负荷案例
python examples/run_custom_load.py
python examples/run_real_household.py
```

界面操作说明：

1. 左侧栏设置城市、负荷类型（合成/真实/上传 CSV）、电价机制与峰谷时段、需量电费、光伏/储能上限与步长、单价、折现率、衰减率等；
2. 点击「开始测算」，首屏给出推荐方案、首年电量平衡、月度电量、逐时调度与现金流；
3. 「容量寻优」页签展示 NPV 热力图、典型日 MILP 对比，以及按需运行的「联合 LP」与「全年 MILP」按钮；
4. 「敏感性」页签展示龙卷风图，以及按需运行的「蒙特卡洛」与「稳健选型（CVaR）」按钮；
5. 右侧/底部可下载 Markdown 报告、Excel 工作簿与逐时 CSV。

> 界面中的蒙特卡洛、联合 LP、全年 MILP 与稳健选型均按需运行（带缓存），避免拖慢首屏；参数变化后旧结果会自动失效。

---

## 仓库结构

```text
pv-storage-npv/
├── app.py                      # Streamlit 界面（输入、图表、导出）
├── requirements.txt            # 运行依赖
├── pyproject.toml              # 打包与 pytest 配置
├── LICENSE                     # MIT
├── .github/workflows/ci.yml    # GitHub Actions（Python 3.11 + pytest）
├── data/                       # NASA POWER 逐时气象 CSV + 数据说明
│   ├── beijing_2023_hourly.csv
│   ├── shanghai_2023_hourly.csv
│   ├── konstanz_2017_hourly.csv
│   └── README.md
├── examples/                   # 合成/真实负荷 CSV + 自定义与真实负荷运行脚本
│   ├── load_commercial_800kw.csv
│   ├── load_residential_5kw.csv
│   ├── load_konstanz_household5_2017.csv
│   ├── run_custom_load.py
│   └── run_real_household.py
├── src/pvstorage/
│   ├── models.py               # 数据模型与参数校验
│   ├── solar.py                # Erbs + Liu-Jordan POA 转换与最佳倾角
│   ├── profiles.py             # 城市气象、合成负荷、真实负荷读取
│   ├── simulate.py             # 逐时能量平衡与储能策略
│   ├── finance.py              # NPV / IRR / LCOE / 回收期
│   ├── lp_dispatch.py          # 同容量完美预见 LP 调度（含月度峰值变量）
│   ├── demand.py               # 自然月索引与月度峰值工具
│   ├── mpc_dispatch.py         # 日前滚动 MPC 调度（逐日 24h LP）
│   ├── joint_lp.py             # 联合 LP + 全年离散容量 MILP
│   ├── milp_sizing.py          # 典型日聚类 + 离散容量 MILP + 全年校核
│   ├── battery_health.py       # 雨流计数 + DoD 循环寿命 + 日历寿命
│   ├── uncertainty.py          # 蒙特卡洛不确定性分析
│   ├── robust_sizing.py        # 稳健容量选型（均值 / CVaR5）
│   ├── degradation.py          # 逐年 8,760h 退化仿真校核
│   ├── optimize.py             # 容量网格寻优、敏感性、一键分析
│   ├── export.py               # Markdown 报告 + Excel 导出
│   └── __init__.py
├── scripts/
│   ├── fetch_nasa_power.py     # 拉取 NASA POWER 逐时数据
│   ├── make_examples.py        # 生成 examples/ 合成示例负荷 CSV
│   ├── make_real_load_example.py  # 从 OPSD 生成真实家庭负荷 CSV
│   ├── run_example.py          # 默认商业算例（输出报告/Excel/CSV）
│   ├── run_real_household.py   # 真实家庭负荷完整算例
│   ├── run_demand_case.py      # 两部制电价（需量电费）专题案例
│   ├── run_full_grid_robust.py # 全网格随机寻优（143 候选 × 40 场景）
│   ├── make_figures.py         # 生成 docs/figures/ 全部图表
│   ├── capture_screenshot.py   # 界面截图（可选）
│   └── package_release.py      # 打包发布 zip
├── tests/                      # pytest 单元测试（65 个）
├── docs/
│   ├── methodology.md          # 方法、公式、口径与局限
│   ├── figures/                # 12 张结果图
│   └── screenshot.png
└── outputs/                    # 示例运行产物（报告、Excel、CSV）
```

---

## 核心方法（速览）

1. **光伏出力**：`P = C_pv × (GHI_POA / 1000) × PR × [1 + γ(T_cell − 25)]`，`T_cell = T_amb + (NOCT − 20)/800 × GHI_POA`；倾斜面采用 Erbs 散射分离 + Liu-Jordan 各向同性模型（默认水平面 0°，`GHI_POA = GHI`）。
2. **逐时能量平衡**：光伏直供 → 富余充储 → 剩余上网；缺额由储能放电补足，仍不足则购电；严格守恒。
3. **储能策略**：`tou`（谷充峰放，平段保留）或 `self_consumption`（仅光伏富余充电）；满足 SOC 上下限、C-rate、充放电效率。
4. **财务模型**：`NPV = −CAPEX + Σ CF_y/(1+r)^y`；`LCOE = 折现总成本 / 折现光伏发电量`；电池更换年份取“设定年份（12）”与“循环寿命（6000）/年等效循环次数”较早者。
5. **容量寻优**：网格穷举（含 0/0），以 NPV 最大为准，并列取 CAPEX 更小者。
6. **调度上界**：同容量 LP（完美预见，期末储能 ≥ 期初）与联合 LP（连续容量 + 逐时调度，理论上界）。
7. **全年离散 MILP**：在完整 8,760 小时上把容量约束为离散步长整数倍（`scipy.optimize.milp`，HiGHS），与逐时调度联合优化，目标与联合 LP 一致；是离散容量下的调度最优基准。
8. **典型日 MILP**：k-means++ 聚为 12 个代表日，在 12×24 聚合小时上求解离散容量 MILP，再回全年规则策略校核并做 ±2 步邻域精修。
9. **逐年退化校核**：按光伏 0.5%/年、电池容量 2%/年衰减逐年重跑 8,760 小时仿真，电池更换后容量重启。
10. **电池健康（雨流）**：ASTM E1049 四点雨流计数 → DoD 深度 → `N(DoD) = N_full × (1/DoD)^k`（默认 k=1.5）→ Palmgren-Miner 损伤累积 → 循环寿命；与日历寿命（15 年）取较早者为综合 EOL。
11. **不确定性**：蒙特卡洛固定最优容量抽样（电价 15%、光伏/储能单价 10%、辐照 5%）；稳健选型对 Top 5 候选使用共同随机数抽样（另加负荷 5%），比较均值与 CVaR5。
12. **需量电费**：有日历时间戳时按自然月峰值购电计费（无时间戳的短算例回退 12 × 年峰值）；规则 `tou` 策略启用 85% 月度削峰（保留 25% 电量给峰段）；同容量 LP、联合 LP 与全年 MILP 加入月度峰值变量 `p_m ≥ grid_import_t`，在目标中计入 `demand_rate × Σ p_m`。
13. **日前滚动 MPC**：每日 24h 用日前完美预测求解 LP，SOC 跨日传递，日末储能 ≥ 日初；与规则策略、全年完美预见 LP 对照，衡量“可实现的预测调度”水平。
14. **全网格随机寻优（SAA + CVaR5）**：`simulate_batch` 对全部网格候选做向量化规则仿真（与标量 `simulate` 数值一致），在共同随机数场景下评估全部 143 个候选的均值与 CVaR5。

详细公式、推导、口径与局限见 [`docs/methodology.md`](docs/methodology.md)。

---

## 输出文件（`outputs/`）

| 文件 | 内容 |
| --- | --- |
| `example_summary.md` | 默认商业算例摘要（含倾角、LP/全年 MILP、电池健康、稳健选型、典型日 MILP、蒙特卡洛、Top 10） |
| `example_report.md` | 默认算例完整 Markdown 报告 |
| `example_results.xlsx` | Excel 工作簿（9 表：摘要/调度对照/联合优化/候选方案/电池健康/稳健选型/敏感性/年度现金流/逐时结果） |
| `example_candidates.csv` | 143 个候选方案的 NPV/IRR/LCOE/回收期等 |
| `example_sensitivity.csv` | ±20% 敏感性结果 |
| `example_cashflows.csv` | 25 年逐年现金流 |
| `example_montecarlo.csv` | 蒙特卡洛 300 次 NPV/IRR/LCOE |
| `example_milp_sizing.csv` | 典型日 MILP + 邻域校核候选 |
| `example_full_year_milp.csv` | 全年 MILP 求解结果（容量、NPV、耗时、状态） |
| `example_robust_sizing.csv` | 稳健选型 Top 5 × 80 的基准/均值/分位数/CVaR5 |
| `example_battery_health.csv` | 雨流计数 DoD 直方图 |
| `example_demand_summary.md` / `_results.xlsx` / `_candidates.csv` / `_monthly_peaks.csv` | 两部制电价（需量电费 40 元/kW·月）专题：规则削峰、同容量 LP、联合 LP 对比与月度峰值 |
| `example_robust_fullgrid.csv` / `example_fullgrid_robust_summary.md` | 全网格随机寻优（143 候选 × 40 场景）：基准/均值/P5/P50/P95/CVaR5 与确定性/均值/CVaR5 最优 |
| `example_real_household_summary.md` / `_report.md` / `_results.xlsx` | 康斯坦茨真实家庭负荷案例（Excel 8 表，含电池健康） |

---

## 已知局限与路线图

- 主流程按规则启发式策略评估；联合 LP 为连续容量 + 完美预见调度上界；全年 MILP 与典型日 MILP 同样假设完美预见，未计设备固定成本/整数启停，实际工程仍需按设备档位与可实现的规则/预测调度复核。
- 主财务模型按首年结果 × 衰减系数近似（逐年校核显示默认算例偏差 −0.6%）；需量电费按自然月峰值建模（规则削峰为 85% 目标/25% 电量储备启发式，LP/联合 LP/全年 MILP 为精确月度峰值变量），未计税费、融资、补贴与残值。
- 电池健康采用雨流计数 + 线性损伤近似，未建模完整电化学老化与温度效应；主财务模型仍采用等效满循环近似口径。
- 倾斜面采用 Erbs + Liu-Jordan 各向同性天空模型，未采用 Perez 等更精细模型，未做阴影遮挡/跟踪支架建模。
- 蒙特卡洛与稳健选型假设参数独立正态波动（因子截断），未刻画相关性；辐照为单点数据。
- 日前滚动 MPC 仅优化能量费用（需量电费 > 0 时不启用）；全网格随机寻优使用能量型向量化批量仿真，当前仅支持需量电费为 0。
- 合成负荷仅用于演示；真实家庭案例的负荷形状为 OPSD 实测（CC BY 4.0），但电价与造价仍为平台默认中国口径演示参数。
- 后续：多城市对比、自定义峰谷时段、Perez 天空模型、更多典型日/自适应聚类、英文界面、Docker 与 Streamlit Cloud 部署。

---

### 数据口径定版与占比声明（2026-12-29 核验补充）

- **公开仓定版为北京演示口径**：本仓 README 首屏展示的 **NPV 944.3 万元（折现率 6%）、选型 1,200 kW / 1,800 kWh、IRR 21.76%** 对应 `load_scenario()` 默认北京场景；本次用 `evaluate_candidate` 独立重算 `1200 kW / 1800 kWh` 得 NPV = **9,442,570.61 元（944.2571 万元，保留 1 位小数为 944.3 万元）**，IRR = **21.763%**。注意 `docs/methodology.md` 另列的 **938.2 万元** 是“逐年衰减精细校核”口径（与“首年基准近似”口径相差 -6.1 万元 / -0.6%），两者已明确标注区别。
- **演示数据占比**：默认场景气象序列（`data/beijing_2023_hourly.csv`）来自 **NASA POWER 公开小时数据**（占气象输入 100%）；但默认负荷曲线由 `synthesize_load` **100% 合成生成**（`seed=42`），分时电价 `峰 1.05 / 平 0.65 / 谷 0.30 / 上网 0.35 元/kWh` 为**人为设定演示参数**，并非北京市现行官方目录电价。
- **北京演示口径与早期沈阳竞赛口径不混**：早期沈阳竞赛方案基于另一套沈阳气象与负荷样本集、电价政策及竞赛约束，与本公开仓北京演示模型**属于不同输入数据与边界条件，NPV、增量收益和容量配置均不可混用或相互推导**。本公开仓仅发布北京演示定版代码与参数；竞赛原始负荷数据和未公开备赛策略不在本仓公开。

<!-- BEGIN:DATA_SOURCE_TABLE -->
<!-- 本表由 scripts/verify_data_sources.py 根据 docs/data_sources.json 自动生成，请勿手改。 -->
> **数据口径与演示占比说明**：默认基准为北京演示定版口径：气象 100% 为自带 NASA POWER 公开数据（8,760 小时），负荷 100% 为合成商业演示曲线（seed=42），电价 1.05/0.65/0.30 元/kWh 为演示参数；NPV 944.3 万元不是收益承诺。
> **核验状态说明**：`已复核` 表示于 2026-12-29 在线打开官方来源页核对过原文文号、数值或许可条款；`演示参数` 表示模型人为设定的演示假设（非外部实测事实）；`待核验` 表示外部线索尚未核到官方原页原文，强制不进入基准模型。

| 名称 | 指标 / 口径与数值 | 版本 / 时点 | 许可与使用限制 | 核验状态 | 进基准模型 | 来源链接 | 下载方式 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 公开仓定版：北京商业演示基准（1200 kW / 1800 kWh） | 默认北京场景下 1200 kW 光伏 + 1800 kWh 储能的 25 年全投资 NPV（首年模型口径）与 IRR（944.2571 万元（README 四舍五入展示 944.3 万元；IRR 21.76%）） | v0.1.0（pyproject 0.1.0）当前默认基准 | MIT License（模型结果依赖人为演示参数，非真实项目收益承诺） | 演示参数 | 是 | [原页](https://github.com/LHC-0305/pv-storage-npv/blob/main/README.md) | 按 tests/test_data_sources.py 中的参数调用 evaluate_candidate 复算 |
| 仓内自带北京 2023 逐时辐照与温度数据（NASA POWER） | data/beijing_2023_hourly.csv：NASA POWER 小时级辐照 ALLSKY_SFC_SW_DWN 与气温 T2M（北京坐标点）（8760 小时（2023 全年）） | 2023 年逐时数据（POWER v10 数据管线） | NASA ESDIS Data Use Policy（CC0 开放条款：NASA 主导任务数据未另标使用限制时按 CC0 许可，可无须事先许可复制与分发；须按 POWER 引用指南署名并在再分发时履行通知要求） | 已复核 | 是 | [原页](https://power.larc.nasa.gov/docs/services/api/) | NASA POWER 官方 API（文档页 https://power.larc.nasa.gov/docs/services/api/ ）在线拉取；本地复现脚本 python3 scripts/fetch_nasa_power.py --lat 39.90 --lon 116.40 --year 2023（或 scripts 对应北京参数），本地缓存 data/beijing_2023_hourly.csv（SHA-256: 0c1f464fe5207defd512d33e2171ae9c160cf28a36a0d7c9f32fb0b50c9eeb78） |
| 默认商业负荷曲线为合成演示负荷（占比 100%） | 默认 load_scenario(city='beijing', load_kind='commercial', peak_kw=800) 使用 synthesize_load 生成的商业负荷曲线（100 % 合成演示负荷（非北京某企业实测账单负荷）） | v0.1.0 默认参数 | MIT License（合成演示数据） | 演示参数 | 是 | [原页](https://github.com/LHC-0305/pv-storage-npv/blob/main/src/pvstorage/profiles.py) | 函数 load_scenario 默认参数自动生成 |
| 默认分时电价与上网电价演示参数 | Tariff() 默认峰/平/谷购电价与余电上网电价（1.05 / 0.65 / 0.30 / 0.35 元/kWh（依次为峰/平/谷/上网）） | v0.1.0 默认 Tariff 参数 | MIT License（演示电价参数，非官方电价） | 演示参数 | 是 | [原页](https://github.com/LHC-0305/pv-storage-npv/blob/main/src/pvstorage/profiles.py) | 界面修改电价参数或传入自定义 Tariff 对象 |
| 北京演示口径 vs 早期沈阳竞赛口径边界声明 | 两套口径输入数据集、气象地点与约束条件不同，公开仓只发布北京演示定版口径 | v0.1.0 公开口径说明 | 竞赛原始负荷数据与未公开备赛策略不在本开源仓再分发 | 演示参数 | 否 | [原页](https://github.com/LHC-0305/pv-storage-npv/blob/main/README.md) | 不适用（仅作边界声明） |
| 国家分时电价机制政策背景（发改价格〔2021〕1093号） | 峰谷价差 4:1/3:1 与尖峰上浮 ≥20% 的国家指导原则（仅行业背景）（4:1 / 3:1 指导价差比） | 2021-07-29 发布 | 政府公开政策文件 | 已复核 | 否 | [原页](https://www.ndrc.gov.cn/xxgk/zcfb/tz/202107/t20210729_1292067.html) | 打开官方原页查阅 |
| NPV 折现公式手算对账例 | 现金流 [-100, 60, 60] 万元、折现率 10% 的手算 NPV 与 finance._npv_at_rate 输出一致（4.132231404958677 万元） | v0.1.0 | MIT License（手算演示算例） | 演示参数 | 否 | [原页](https://github.com/LHC-0305/pv-storage-npv/blob/main/README.md) | 调用 _npv_at_rate([-100,60,60], 0.10) |
| 负结果记录：无峰谷价差（全天平电价）下配置储能导致 NPV 净损失 | 反事实压力情景：将全天电价固定为平段 0.65 元/kWh（消除峰谷价差）后，1200 kW 光伏配 1800 kWh 储能相对不配储的 NPV 增量（-247.9149 万元（精确 -2,479,149.22 元；不配储 624.65 万元 vs 配储 376.73 万元）） | v0.1.0 反事实演示参数 | MIT License（反事实压力演示结果） | 演示参数 | 否 | [原页](https://github.com/LHC-0305/pv-storage-npv/blob/main/README.md) | 以 price_profile 全置 0.65 元/kWh 分别调用 battery_kwh=0 与 1800 对比 |
| 上海 2023 年逐时气象缓存 CSV（NASA POWER，非负荷数据） | 字段 timestamp,ghi_w_m2,temp_c；时间范围 2023-01-01 00:00 至 2023-12-31 23:00 共 8,760 小时；模型用途：上海城市可选算例的气象输入（水平辐照与气温），非负荷/电价数据，不进默认北京基准算例（8,760 行（2 个气象列 ghi_w_m2 / temp_c） 行 / W/m² / °C） | 气象数据年份 2023 年（2023-01-01 至 2023-12-31） | NASA ESDIS Data Use Policy（未另标限制的 NASA 任务数据按 CC0 开放；引用须按 POWER Referencing Guide 署名并履行再分发通知请求） | 已复核 | 否 | [原页](https://power.larc.nasa.gov/docs/services/api/) | 本地文件 data/shanghai_2023_hourly.csv（SHA-256: a112ba84314cc9915de6bbff0fc79153e3ac22edf357595c7a34372a9de8bc5e）；官方重下脚本：python3 scripts/fetch_nasa_power.py --lat 31.23 --lon 121.47 --year 2023 |
| 康斯坦茨 2017 年逐时气象缓存 CSV（NASA POWER，非负荷数据） | 字段 timestamp,ghi_w_m2,temp_c；时间范围 2017-01-01 00:00 至 2017-12-31 23:00 共 8,760 小时；模型用途：康斯坦茨真实家庭负荷首屏案例的气象输入（与 OPSD 实测负荷 CSV 配套），非电价数据（8,760 行（2 个气象列 ghi_w_m2 / temp_c） 行 / W/m² / °C） | 气象数据年份 2017 年（2017-01-01 至 2017-12-31） | NASA ESDIS Data Use Policy（未另标限制的 NASA 任务数据按 CC0 开放；引用须按 POWER Referencing Guide 署名并履行再分发通知请求） | 已复核 | 是 | [原页](https://power.larc.nasa.gov/docs/services/api/) | 本地文件 data/konstanz_2017_hourly.csv（SHA-256: fdda2353224a110d07062759f57d1f5ee4280e520176f02e1a8b4cb8fda104ca）；由 scripts/fetch_nasa_power.py 按康斯坦茨坐标（47.66N, 9.18E，2017 年）生成 |
| 康斯坦茨真实家庭小时负荷（OPSD Household Data 2020-04-15，源列 DE_KN_residential5_grid_import） | 本地负荷 CSV 字段 timestamp,load_kw；时间范围 2017-01-01 00:00 至 2017-12-31 23:00 共 8,760 小时；由累计电表读数（kWh）一阶差分并截负值为 0 得到小时负荷，年用电 2,797.467 kWh（README 显示 2,797.5 kWh）；模型用途：康斯坦茨真实家庭负荷首屏案例负荷输入（6 kW 光伏+2 kWh 储能算例）（年用电 2,797.467 kWh（8,760 行小时负荷，源列 DE_KN_residential5_grid_import） kWh（小时电量/平均功率数值）） | 数据包版本 2020-04-15 (latest)，负荷数据年份 2017 年 | CC BY 4.0（官方包页 Data license 标注 Creative Commons Attribution-International，包元数据 datapackage.json 中 licenses[0] 为 id=CC-BY-4.0 / url=https://creativecommons.org/licenses/by/4.0/） | 已复核 | 是 | [原页](https://data.open-power-system-data.org/household_data/) | 官方 60 分钟数据 CSV 直链 https://data.open-power-system-data.org/household_data/2020-04-15/household_data_60min_singleindex.csv （官方包页：https://data.open-power-system-data.org/household_data/ ，元数据：https://data.open-power-system-data.org/household_data/2020-04-15/datapackage.json ）；本地生成脚本 python3 scripts/make_real_load_example.py，生成文件 examples/load_konstanz_household5_2017.csv（SHA-256: 831be5bbbbc0938d8f608d0e75af889f898020610e32f939b6fec5d446558b83）；算例复算 python3 scripts/run_real_household.py |
<!-- END:DATA_SOURCE_TABLE -->
