"""Run the real measured household-load example.

Load: Open Power System Data (OPSD) Household Data 2020-04-15, column
``DE_KN_residential5_grid_import`` (CoSSMic project, Konstanz, Germany),
hourly first difference for 2017 (CC BY 4.0).
Weather: NASA POWER 2017 hourly data for Konstanz (47.66N, 9.18E).

Note: the load shape is real measured data; tariff and equipment-cost
assumptions remain the platform's China-style CNY defaults (demonstration
assumptions, not German market prices).
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from pvstorage import (  # noqa: E402
    build_excel_bytes,
    build_markdown_report,
    load_scenario,
    optimal_tilt,
    run_analysis,
)


def main() -> None:
    scenario = load_scenario(city="konstanz", load_kind="konstanz_real")
    result = run_analysis(
        scenario,
        strategy="tou",
        max_pv_kw=6.0,
        pv_step=0.5,
        max_battery_kwh=20.0,
        battery_step=2.0,
        include_milp_sizing=True,
    )
    best = result.best
    s = best.summary
    fin = result.finance
    tilt_info = optimal_tilt(
        scenario.ghi_w_m2, scenario.timestamps, scenario.latitude_deg
    )
    out_dir = ROOT / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "example_real_household_report.md").write_text(
        build_markdown_report(result, scenario), encoding="utf-8"
    )
    (out_dir / "example_real_household_results.xlsx").write_bytes(
        build_excel_bytes(result, scenario)
    )

    ms = result.milp_sizing
    lines = [
        "# 真实家庭负荷示例（康斯坦茨，OPSD 2017，CC BY 4.0）",
        "",
        "- 负荷：OPSD Household Data `DE_KN_residential5_grid_import`，2017 年 8,760 小时，"
        "年用电 2,797.5 kWh，峰值 2.22 kW（实测计量，逐时差分）。",
        "- 气象：NASA POWER 2017 康斯坦茨（47.66°N, 9.18°E），年水平面辐照 "
        f"{scenario.ghi_w_m2.sum() / 1000:,.0f} kWh/m²。",
        "- 电价与造价：沿用平台默认中国口径参数（峰谷分时、3.2 元/W、1.0 元/Wh，CNY），"
        "仅用于演示真实负荷形状，不代表德国实际电价。",
        f"- 光伏倾角：默认水平面；正南最佳倾角约 {tilt_info['best_tilt_deg']:.0f}°，"
        f"年 POA 较水平面 {tilt_info['gain_pct']:+.1f}%。",
        "",
        "## 最优方案（网格 0–6 kW / 步长 0.5 kW；储能 0–20 kWh / 步长 2 kWh；峰谷套利）",
        "",
        "| 指标 | 数值 |",
        "| --- | ---: |",
        f"| 光伏 / 储能 | {best.pv_kw:g} kW / {best.battery_kwh:g} kWh |",
        f"| 初始投资 | {best.capex:,.0f} 元 |",
        f"| 25 年 NPV | {best.npv:,.0f} 元 |",
        f"| IRR / LCOE | {'—' if best.irr is None else f'{best.irr * 100:.2f}%'} / "
        f"{'—' if best.lcoe is None else f'{best.lcoe:.3f} 元/kWh'} |",
        f"| 静态回收期 | {'—' if best.payback_simple is None else f'{best.payback_simple:.2f} 年'} |",
        f"| 首年节省电费 | {best.annual_savings:,.0f} 元 |",
        f"| 光伏年发电量 / 上网电量 | {s.pv_generation_kwh:,.0f} / {s.pv_export_kwh:,.0f} kWh |",
        f"| 自发自用率 / 自给率 | {best.self_consumption_rate * 100:.1f}% / {best.self_sufficiency_rate * 100:.1f}% |",
        f"| 电池等效循环 | {best.battery_cycles:.0f} 次/年 |",
        "",
    ]
    if ms is not None:
        lines += [
            "## 典型日聚类 + 离散容量 MILP",
            "",
            f"- MILP 选型：{ms.pv_kw:g} kW + {ms.battery_kwh:g} kWh，全年规则校核 NPV {ms.milp_candidate.npv:,.0f} 元；"
            f"全年邻域校核最优 {ms.refined.pv_kw:g} kW + {ms.refined.battery_kwh:g} kWh，NPV {ms.refined.npv:,.0f} 元。",
            "",
        ]
    lines += [
        "> 说明：负荷为公开实测数据（CC BY 4.0，需注明 OPSD / CoSSMic 来源）；"
        "电价与造价为演示假设；结果不构成投资建议。",
        "",
    ]
    (out_dir / "example_real_household_summary.md").write_text(
        "\n".join(lines), encoding="utf-8"
    )

    print(f"Scenario: {scenario.name}")
    print(f"Best: {best.pv_kw:g} kW PV + {best.battery_kwh:g} kWh battery | NPV {best.npv:,.0f} CNY | "
          f"LCOE {best.lcoe:.3f} CNY/kWh | payback {best.payback_simple:.2f} yr")
    print(f"Self-consumption {best.self_consumption_rate * 100:.1f}% | self-sufficiency {best.self_sufficiency_rate * 100:.1f}%")
    if ms is not None:
        print(f"MILP: {ms.pv_kw:g} kW + {ms.battery_kwh:g} kWh -> refined {ms.refined.pv_kw:g} + {ms.refined.battery_kwh:g}, NPV {ms.refined.npv:,.0f} CNY")
    print(f"Wrote {out_dir / 'example_real_household_summary.md'}")


if __name__ == "__main__":
    main()
