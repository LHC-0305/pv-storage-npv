# 数据说明

## 1. 逐时气象数据（NASA POWER）

| 文件 | 城市 | 纬度 | 经度 | 年份 | 年水平面辐照 |
| --- | --- | ---: | ---: | ---: | ---: |
| `beijing_2023_hourly.csv` | 北京 | 39.90°N | 116.40°E | 2023 | ≈ 1510 kWh/m² |
| `shanghai_2023_hourly.csv` | 上海 | 31.23°N | 121.47°E | 2023 | ≈ 1409 kWh/m² |
| `konstanz_2017_hourly.csv` | 康斯坦茨（德国） | 47.66°N | 9.18°E | 2017 | ≈ 1279 kWh/m² |

- 来源：NASA POWER Hourly API（<https://power.larc.nasa.gov/>），community = `RE`，时间标准 = `LST`。
- 参数：`ALLSKY_SFC_SW_DWN`（逐时平均水平面总辐照，W/m²）、`T2M`（2 m 气温，°C）。
- 缺失值（API 返回 -999）处理：辐照记为 0，气温记为 25°C；当前两年数据无缺失。
- 列：`timestamp`（YYYY-MM-DD HH:MM，LST）、`ghi_w_m2`、`temp_c`，共 8760 行。

重新获取（需安装 `requests`）：

```bash
python scripts/fetch_nasa_power.py --lat 39.9 --lon 116.4 --year 2023 --out data/beijing_2023_hourly.csv
python scripts/fetch_nasa_power.py --lat 31.23 --lon 121.47 --year 2023 --out data/shanghai_2023_hourly.csv
```

NASA POWER 数据的使用请遵循其官方说明与引用要求；本仓库仅作演示与教学用途。

## 2. 负荷曲线

**仓库不包含真实用户负荷数据。** 默认负荷由 `pvstorage.profiles.synthesize_load` 生成，属于合成示例数据：

- 商业楼宇：工作日/周末典型日形状 + 夏季空调季节因子 + 固定种子随机扰动；
- 居民家庭：早晚高峰形状 + 周末日间抬升 + 季节因子 + 固定种子随机扰动。

自定义负荷请上传 8760 行 CSV，包含 `load_kw` 列（也兼容 `load` 或第一列）；编码支持 UTF-8 / GBK，时间顺序需与气象数据一致（默认 2023-01-01 00:00 起逐时）。

## 3. 真实家庭负荷示例（OPSD，CC BY 4.0）

- 来源：**Open Power System Data — Household Data（2020-04-15）**，<https://data.open-power-system-data.org/household_data/2020-04-15/>；项目来源 CoSSMic（德国康斯坦茨）。许可：**CC BY 4.0**。
- 字段：`DE_KN_residential5_grid_import`（累计电表读数，kWh），取 2017 年 8,760 小时；逐时负荷由相邻读数差分得到（首小时用第一段差分填充）。
- 结果文件：`examples/load_konstanz_household5_2017.csv`；年用电 **2,797.5 kWh**，峰值 **2.22 kW**，均值 0.319 kW，无缺失。
- 配套气象：`konstanz_2017_hourly.csv`（NASA POWER 2017，47.66°N, 9.18°E）。
- 时间口径：OPSD 为 UTC 小时；本示例直接按小时顺序对齐 NASA LST 字符串（当地太阳时与 UTC 相差约 0.6 h，忽略该偏移）。
- 复现命令：`python scripts/make_real_load_example.py`（需 `requests`、`pandas`）。
- 注意：该示例的**负荷形状为实测数据**，但电价与设备造价仍使用平台默认的中国口径演示参数（CNY），不代表德国真实电价；引用/展示时请保留 OPSD / CoSSMic 署名与 CC BY 4.0 许可说明。
