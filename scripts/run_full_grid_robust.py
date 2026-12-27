"""Full-grid stochastic sizing (SAA + CVaR5) over all PV x battery candidates.

Uses vectorised batch simulation with common random numbers (40 scenarios) to
evaluate every candidate in the default 13 x 11 grid (about 50 seconds) and
compares deterministic, mean-NPV and CVaR5 optima.

Outputs: outputs/example_robust_fullgrid.csv and
outputs/example_fullgrid_robust_summary.md.
"""
from __future__ import annotations

import csv
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from pvstorage import (  # noqa: E402
    build_grid,
    load_scenario,
    run_full_grid_robust_sizing,
)


def main() -> None:
    scenario = load_scenario()
    pv_grid = build_grid(1200.0, 100.0)
    batt_grid = build_grid(3000.0, 300.0)
    t0 = time.time()
    rs = run_full_grid_robust_sizing(
        scenario, pv_grid, batt_grid, strategy="tou", n_samples=40, seed=42
    )
    elapsed = time.time() - t0
    out_dir = ROOT / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "example_robust_fullgrid.csv").open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        writer.writerow([
            "pv_kw", "battery_kwh", "base_npv_cny", "mean_npv_cny", "std_npv_cny",
            "p5_npv_cny", "p50_npv_cny", "p95_npv_cny", "cvar5_npv_cny", "prob_positive",
        ])
        for r in sorted(rs.candidates, key=lambda r: r.mean_npv, reverse=True):
            writer.writerow([
                r.pv_kw, r.battery_kwh, round(r.base_npv, 2), round(r.mean_npv, 2),
                round(r.std_npv, 2), round(r.p5_npv, 2), round(r.p50_npv, 2),
                round(r.p95_npv, 2), round(r.cvar5_npv, 2), round(r.prob_positive, 6),
            ])

    def fmt_row(r) -> str:
        return (
            f"| {r.pv_kw:,.0f} | {r.battery_kwh:,.0f} | {r.base_npv / 1e4:,.1f} "
            f"| {r.mean_npv / 1e4:,.1f} | {r.p5_npv / 1e4:,.1f} | {r.cvar5_npv / 1e4:,.1f} "
            f"| {r.prob_positive * 100:.0f}% |"
        )

    lines = [
        "# 全网格随机容量寻优（SAA + CVaR5）",
        "",
        f"- 候选：{len(pv_grid)} 个光伏档位 × {len(batt_grid)} 个储能档位 = **{len(rs.candidates)} 个**（全部网格候选，不再只取 Top 5）。",
        f"- 抽样：共同随机数 {rs.n_samples} 次（seed={rs.seed}）；σ：电价 {rs.price_sigma * 100:.0f}%、光伏单价 {rs.pv_cost_sigma * 100:.0f}%、"
        f"储能单价 {rs.battery_cost_sigma * 100:.0f}%、辐照 {rs.irradiance_sigma * 100:.0f}%、负荷 {rs.load_sigma * 100:.0f}%；向量化批量仿真耗时 {elapsed:.1f} 秒。",
        "",
        "| 口径 | 光伏 (kW) | 储能 (kWh) | 基准 NPV (万元) | 均值 NPV (万元) | P5 (万元) | CVaR5 (万元) | P(NPV>0) |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        f"| 确定性最优 | {rs.deterministic.pv_kw:,.0f} | {rs.deterministic.battery_kwh:,.0f} | {rs.deterministic.base_npv / 1e4:,.1f} | {rs.deterministic.mean_npv / 1e4:,.1f} | {rs.deterministic.p5_npv / 1e4:,.1f} | {rs.deterministic.cvar5_npv / 1e4:,.1f} | {rs.deterministic.prob_positive * 100:.0f}% |",
        f"| 均值最优 | {rs.best_mean.pv_kw:,.0f} | {rs.best_mean.battery_kwh:,.0f} | {rs.best_mean.base_npv / 1e4:,.1f} | {rs.best_mean.mean_npv / 1e4:,.1f} | {rs.best_mean.p5_npv / 1e4:,.1f} | {rs.best_mean.cvar5_npv / 1e4:,.1f} | {rs.best_mean.prob_positive * 100:.0f}% |",
        f"| CVaR5 最优 | {rs.best_cvar.pv_kw:,.0f} | {rs.best_cvar.battery_kwh:,.0f} | {rs.best_cvar.base_npv / 1e4:,.1f} | {rs.best_cvar.mean_npv / 1e4:,.1f} | {rs.best_cvar.p5_npv / 1e4:,.1f} | {rs.best_cvar.cvar5_npv / 1e4:,.1f} | {rs.best_cvar.prob_positive * 100:.0f}% |",
        "",
        "## 均值 NPV 前 10 名",
        "",
        "| 光伏 (kW) | 储能 (kWh) | 基准 NPV (万元) | 均值 NPV (万元) | P5 (万元) | CVaR5 (万元) | P(NPV>0) |",
        "| ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in sorted(rs.candidates, key=lambda r: r.mean_npv, reverse=True)[:10]:
        lines.append(fmt_row(r))
    lines += [
        "",
        "## CVaR5 前 10 名",
        "",
        "| 光伏 (kW) | 储能 (kWh) | 基准 NPV (万元) | 均值 NPV (万元) | P5 (万元) | CVaR5 (万元) | P(NPV>0) |",
        "| ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in sorted(rs.candidates, key=lambda r: r.cvar5_npv, reverse=True)[:10]:
        lines.append(fmt_row(r))
    lines += [
        "",
        f"- 结论：确定性最优与均值最优均为 {rs.deterministic.pv_kw:g} kW + {rs.deterministic.battery_kwh:g} kWh；"
        f"CVaR5 最优为 {rs.best_cvar.pv_kw:g} kW + {rs.best_cvar.battery_kwh:g} kWh"
        f"（较确定性最优期望 NPV 变化 {(rs.best_cvar.mean_npv - rs.best_mean.mean_npv) / 1e4:+,.1f} 万元，"
        f"CVaR5 变化 {(rs.best_cvar.cvar5_npv - rs.best_mean.cvar5_npv) / 1e4:+,.1f} 万元）。",
        "- 全网格 SAA 与 Top 5 × 80 的 CVaR5 最优可能不同，说明稳健选型对候选集与抽样次数敏感；"
        "本文结果用于风险决策参考，不构成投资建议。",
        "",
    ]
    (out_dir / "example_fullgrid_robust_summary.md").write_text("\n".join(lines), encoding="utf-8")
    print(
        f"Full-grid robust ({len(rs.candidates)} candidates x {rs.n_samples} samples, {elapsed:.1f}s): "
        f"det {rs.deterministic.pv_kw:g}/{rs.deterministic.battery_kwh:g} | "
        f"mean {rs.best_mean.pv_kw:g}/{rs.best_mean.battery_kwh:g} | "
        f"CVaR5 {rs.best_cvar.pv_kw:g}/{rs.best_cvar.battery_kwh:g}"
    )
    print(f"Wrote {out_dir / 'example_fullgrid_robust_summary.md'}")


if __name__ == "__main__":
    main()
