# 示例算例（examples/）

本目录提供可直接使用的示例输入，便于复现与自定义负荷测试。

| 文件 | 说明 |
| --- | --- |
| `load_commercial_800kw.csv` | 合成商业楼宇负荷（演示数据，8760 小时，峰值 800 kW） |
| `load_residential_5kw.csv` | 合成居民家庭负荷（演示数据，8760 小时，峰值 5 kW） |
| `load_konstanz_household5_2017.csv` | **真实实测家庭负荷**（OPSD Household Data，康斯坦茨 CoSSMic，CC BY 4.0；2017 年 8760 小时，年用电 2,797.5 kWh，峰值 2.22 kW） |
| `run_custom_load.py` | 读取 `load_commercial_800kw.csv`，执行完整分析并生成报告 |
| `run_real_household.py` | 读取康斯坦茨真实家庭负荷 + NASA POWER 2017 气象，执行完整分析并生成报告 |

> `load_commercial_800kw.csv` 与 `load_residential_5kw.csv` 由 `pvstorage.profiles.synthesize_load` 生成，属于合成演示数据。
> `load_konstanz_household5_2017.csv` 是公开实测数据（OPSD / CoSSMic，CC BY 4.0），由 `scripts/make_real_load_example.py` 从累计电表读数差分生成；电价/造价仍为演示假设。

## CSV 格式

- 8,760 行（2023 年逐时，与 `data/*_hourly.csv` 的时间顺序一致）；
- 至少包含一列负荷值：优先读取 `load_kw` 列，其次 `load` 列，否则使用第一列；
- 支持 UTF-8（含 BOM）或 GBK 编码；负荷必须为非负有限数值。

## 运行

```bash
python examples/run_custom_load.py
python examples/run_real_household.py   # 等价于 scripts/run_real_household.py
```

输出：控制台摘要 + `outputs/example_custom_load_report.md` / `outputs/example_real_household_summary.md`、`example_real_household_report.md`、`example_real_household_results.xlsx`。

在 Streamlit 界面中上传本目录 CSV 即可替换默认负荷曲线。
