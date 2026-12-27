from io import BytesIO

import numpy as np
from openpyxl import load_workbook

from pvstorage import (
    FinanceParams,
    Scenario,
    Tariff,
    TechParams,
    build_excel_bytes,
    build_markdown_report,
    run_analysis,
)


def _small_analysis():
    n = 48
    day = np.array(
        [0, 0, 0, 0, 0, 0, 50, 200, 450, 700, 850, 900,
         850, 700, 450, 200, 50, 0, 0, 0, 0, 0, 0, 0], dtype=float
    )
    ghi = np.tile(day, 2)
    temp = np.full(n, 20.0)
    load = np.full(n, 80.0)
    timestamps = np.array(
        [f"2023-01-0{1 + i // 24} {i % 24:02d}:00" for i in range(n)]
    )
    scenario = Scenario(
        name="export-test",
        ghi_w_m2=ghi,
        temp_c=temp,
        load_kw=load,
        tariff=Tariff(),
        tech=TechParams(),
        finance=FinanceParams(),
        timestamps=timestamps,
    )
    result = run_analysis(
        scenario,
        strategy="tou",
        max_pv_kw=80.0,
        pv_step=40.0,
        max_battery_kwh=200.0,
        battery_step=100.0,
        include_joint_lp=True,
        include_milp_sizing=True,
    )
    return scenario, result


def test_excel_export_has_expected_sheets_and_rows():
    scenario, result = _small_analysis()
    data = build_excel_bytes(result, scenario)
    assert isinstance(data, bytes) and len(data) > 10_000
    wb = load_workbook(BytesIO(data), read_only=True)
    assert set(wb.sheetnames) == {
        "摘要", "调度对照", "联合优化", "候选方案", "敏感性", "年度现金流", "逐时结果"
    }
    ws_summary = wb["摘要"]
    values = [value for row in ws_summary.iter_rows(values_only=True) for value in row]
    assert "光储容量配置与 NPV 测算结果" in values
    assert "NPV" in values

    ws_cand = wb["候选方案"]
    assert ws_cand.max_row == len(result.optimization.candidates) + 1
    ws_hourly = wb["逐时结果"]
    assert ws_hourly.max_row == scenario.n_hours + 1
    hourly_first = next(ws_hourly.iter_rows(min_row=2, max_row=2, values_only=True))
    assert hourly_first[0] == "2023-01-01 00:00"
    ws_lp = wb["调度对照"]
    first_lp_row = next(ws_lp.iter_rows(min_row=1, max_row=1, values_only=True))
    assert first_lp_row[0] == "指标"
    second_lp_row = next(ws_lp.iter_rows(min_row=2, max_row=2, values_only=True))
    assert second_lp_row[0] == "首年节省电费"
    wb.close()


def test_markdown_report_contains_consistent_numbers():
    scenario, result = _small_analysis()
    report = build_markdown_report(result, scenario)
    best = result.best
    assert "# 光储容量配置与 NPV 测算报告" in report
    assert "## 二、推荐方案" in report
    assert "## 四、调度策略对照" in report
    assert "## 五、联合容量-调度 LP 优化" in report
    assert "## 六、逐年退化仿真校核" in report
    assert "典型日聚类 + 离散容量 MILP 校核" in report
    assert "## 七、敏感性分析" in report
    assert f"| 最优光伏容量 | {best.pv_kw:,.0f} kW |" in report
    assert f"| 最优储能容量 | {best.battery_kwh:,.0f} kWh |" in report
    assert f"| 25 年 NPV | {best.npv / 1e4:,.1f} 万元 |" in report
    assert "线性规划最优" in report
    assert "不构成投资建议" in report
