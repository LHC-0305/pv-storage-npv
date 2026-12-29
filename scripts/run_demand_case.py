"""Two-part tariff (energy + monthly demand charge) case study.

Uses the default Beijing commercial scenario with a demand charge of
40 CNY/kW/month (typical China C&I two-part tariff order of magnitude) and
compares:
- grid search + demand-aware rule (monthly peak shaving target = 85% of load peak),
- same-capacity perfect-foresight LP with monthly peak variables,
- joint continuous LP (capacity + dispatch + monthly peaks).

Outputs: outputs/example_demand_summary.md, example_demand_results.xlsx,
example_demand_candidates.csv, example_demand_monthly_peaks.csv.
"""
from __future__ import annotations

import csv
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from pvstorage import (  # noqa: E402
    build_excel_bytes,
    load_scenario,
    run_analysis,
)
from pvstorage.demand import monthly_peaks  # noqa: E402


def main() -> None:
    base = load_scenario()
    scenario = load_scenario()
    scenario.tariff = replace(scenario.tariff, demand_charge_rate=40.0)
    result = run_analysis(
        scenario,
        strategy="tou",
        max_pv_kw=1200.0, pv_step=100.0,
        max_battery_kwh=3000.0, battery_step=300.0,
        include_joint_lp=True,
    )
    best = result.best
    s = best.summary
    lpd = result.lp_dispatch
    lpf = result.lp_finance
    jl = result.joint_lp
    out_dir = ROOT / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)

    rows = [
        (
            "网格搜索 + 需量感知规则", best.pv_kw, best.battery_kwh,
            best.annual_savings, s.baseline_demand_cost, s.optimized_demand_cost,
            best.npv, best.irr, best.battery_cycles,
        )
    ]
    if lpd is not None and lpf is not None:
        rows.append(
            (
                "同容量 + 完美预见 LP", best.pv_kw, best.battery_kwh,
                lpf.annual_savings, lpd.summary.baseline_demand_cost,
                lpd.summary.optimized_demand_cost, lpf.npv, lpf.irr,
                lpd.summary.battery_cycles,
            )
        )
    if jl is not None:
        rows.append(
            (
                "联合 LP（连续容量 + 调度 + 月度峰值）", jl.pv_kw, jl.battery_kwh,
                jl.summary.annual_savings, jl.summary.baseline_demand_cost,
                jl.summary.optimized_demand_cost, jl.finance.npv, jl.finance.irr,
                jl.summary.battery_cycles,
            )
        )

    def _fmt(v, fmt):
        return "—" if v is None else format(v, fmt)

    lines = [
        "# 两部制电价（电度 + 月度需量）专题案例",
        "",
        "- 场景：北京商业楼宇（合成演示负荷，峰值 800 kW），NASA POWER 2023 气象，峰谷套利。",
        "- 电价：沿用默认峰谷电度电价，另加 **需量电费 40 元/kW·月**（按自然月计费，月度峰值取当月最大购电功率）。",
        "- 规则策略：`tou` 在需量电价下启用月度削峰——目标峰值为当月负荷峰值的 85%，"
        "非峰段高负荷时放电削峰并保留 25% 电量给峰段套利，谷段充电功率受限以避免抬高月度峰值。",
        "",
        "| 方案 | 光伏 (kW) | 储能 (kWh) | 首年节省电费 (万元) | 基准需量电费 (万元) | 优化后需量电费 (万元) | NPV (万元) | IRR (%) | 电池循环 (次/年) |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name, pv, batt, sav, base_dem, opt_dem, npv, irr, cyc in rows:
        lines.append(
            f"| {name} | {pv:,.0f} | {batt:,.0f} | {sav / 1e4:,.1f} | {base_dem / 1e4:,.1f} "
            f"| {opt_dem / 1e4:,.1f} | {npv / 1e4:,.1f} | {_fmt(None if irr is None else irr * 100, '.2f')} "
            f"| {cyc:,.0f} |"
        )
    from pvstorage import evaluate_candidate, pv_yield_profile
    from dataclasses import replace as _dc_replace
    _py = pv_yield_profile(s.ghi_w_m2 if hasattr(s, 'ghi_w_m2') else base.ghi_w_m2, base.temp_c, base.tech) if 's' in locals() and hasattr(s, 'ghi_w_m2') else pv_yield_profile(base.ghi_w_m2, base.temp_c, base.tech)
    no_demand_npv = evaluate_candidate(pv_kw=best.pv_kw, battery_kwh=best.battery_kwh, pv_yield=_py, load_kw=base.load_kw, price=base.price_profile, feed_in_price=base.tariff.feed_in_price, periods=base.period_profile, tech=base.tech, finance=base.finance, strategy="tou").npv
    lines += [
        "",
        f"- 无储能/光伏的基准需量电费为 **{s.baseline_demand_cost / 1e4:,.1f} 万元/年**（12 个月负荷峰值之和 × 40 元/kW·月）。",
        f"- 网格 + 需量感知规则：NPV **{best.npv / 1e4:,.1f} 万元**（无需量电费基准 {no_demand_npv / 1e4:,.1f} 万元，较无需量基准提升 {(best.npv - no_demand_npv) / 1e4:+,.1f} 万元），"
        f"需量电费从 {s.baseline_demand_cost / 1e4:,.1f} 降至 {s.optimized_demand_cost / 1e4:,.1f} 万元/年，"
        f"需量节省 {(s.baseline_demand_cost - s.optimized_demand_cost) / 1e4:,.1f} 万元/年。",
    ]
    if lpd is not None and lpf is not None:
        lines.append(
            f"- 同容量完美预见 LP：NPV **{lpf.npv / 1e4:,.1f} 万元**，需量电费降至 "
            f"{lpd.summary.optimized_demand_cost / 1e4:,.1f} 万元/年，"
            f"比规则策略多省 {(lpf.annual_savings - best.annual_savings) / 1e4:,.1f} 万元/年。"
        )
    if jl is not None:
        lines.append(
            f"- 联合 LP：容量 **{jl.pv_kw:,.1f} kW + {jl.battery_kwh:,.1f} kWh**，"
            f"NPV **{jl.finance.npv / 1e4:,.1f} 万元**，首年节省 {jl.summary.annual_savings / 1e4:,.1f} 万元，"
            f"需量电费降至 {jl.summary.optimized_demand_cost / 1e4:,.1f} 万元/年。"
        )
    lines += [
        "",
        "> 需量电费专题用于展示两部制电价下的削峰价值；电价与负荷仍为演示假设，结果不构成投资建议。",
        "",
    ]
    (out_dir / "example_demand_summary.md").write_text("\n".join(lines), encoding="utf-8")
    (out_dir / "example_demand_results.xlsx").write_bytes(build_excel_bytes(result, scenario))

    with (out_dir / "example_demand_candidates.csv").open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        writer.writerow([
            "pv_kw", "battery_kwh", "npv_cny", "annual_savings_cny",
            "baseline_demand_cost_cny", "optimized_demand_cost_cny", "battery_cycles",
        ])
        for c in result.optimization.candidates:
            writer.writerow([
                c.pv_kw, c.battery_kwh, round(c.npv, 2), round(c.annual_savings, 2),
                round(c.summary.baseline_demand_cost, 2),
                round(c.summary.optimized_demand_cost, 2), round(c.battery_cycles, 2),
            ])

    months = np.asarray(scenario.months, dtype=int)
    base_peaks = monthly_peaks(scenario.load_kw, months)
    rule_peaks = monthly_peaks(result.dispatch.series["grid_import_kw"], months)
    lp_peaks = (
        monthly_peaks(lpd.series["grid_import_kw"], months)
        if lpd is not None and lpd.series is not None
        else np.zeros_like(base_peaks)
    )
    with (out_dir / "example_demand_monthly_peaks.csv").open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        writer.writerow(["month", "baseline_load_peak_kw", "rule_grid_peak_kw", "lp_grid_peak_kw"])
        for m_i in range(len(base_peaks)):
            writer.writerow([
                m_i + 1, round(float(base_peaks[m_i]), 2),
                round(float(rule_peaks[m_i]), 2), round(float(lp_peaks[m_i]), 2),
            ])

    print(f"Demand case (40 CNY/kW-month): rule {best.pv_kw:g}/{best.battery_kwh:g} NPV {best.npv/1e4:.1f}万 "
          f"| LP NPV {None if lpf is None else round(lpf.npv/1e4, 1)}万 "
          f"| Joint LP {None if jl is None else f'{jl.pv_kw:.0f}/{jl.battery_kwh:.0f} NPV {jl.finance.npv/1e4:.1f}万'}")
    print(f"Wrote {out_dir / 'example_demand_summary.md'}")


if __name__ == "__main__":
    main()
