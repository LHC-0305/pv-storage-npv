"""Run the bundled example case and write reproducible outputs to outputs/.

Usage:
    python scripts/run_example.py
"""
from __future__ import annotations

import csv
import sys

import numpy as np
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
    run_monte_carlo,
)


def _fmt(value, spec: str = ".2f") -> str:
    return "—" if value is None else format(value, spec)


def _write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    scenario = load_scenario(city="beijing", load_kind="commercial", peak_kw=800.0)
    tilt_info = optimal_tilt(
        scenario.ghi_w_m2, scenario.timestamps, scenario.latitude_deg
    )
    result = run_analysis(
        scenario,
        strategy="tou",
        max_pv_kw=1200.0,
        pv_step=100.0,
        max_battery_kwh=3000.0,
        battery_step=300.0,
        include_joint_lp=True,
        include_milp_sizing=True,
        include_full_year_milp=True,
        include_robust_sizing=True,
        robust_samples=80,
        robust_top_k=5,
    )
    best = result.best
    s = best.summary
    fin = result.finance
    opt = result.optimization
    mc = run_monte_carlo(
        scenario, best.pv_kw, best.battery_kwh, strategy="tou", n_samples=300, seed=42
    )
    out_dir = ROOT / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)

    candidates = sorted(opt.candidates, key=lambda c: c.npv, reverse=True)
    _write_csv(
        out_dir / "example_candidates.csv",
        [
            {
                "pv_kw": c.pv_kw,
                "battery_kwh": c.battery_kwh,
                "npv_cny": round(c.npv, 2),
                "irr": None if c.irr is None else round(c.irr, 6),
                "lcoe_cny_per_kwh": None if c.lcoe is None else round(c.lcoe, 6),
                "payback_simple_yr": None if c.payback_simple is None else round(c.payback_simple, 4),
                "payback_discounted_yr": None if c.payback_discounted is None else round(c.payback_discounted, 4),
                "capex_cny": round(c.capex, 2),
                "annual_savings_cny": round(c.annual_savings, 2),
                "self_consumption_rate": round(c.self_consumption_rate, 6),
                "self_sufficiency_rate": round(c.self_sufficiency_rate, 6),
                "battery_cycles_per_yr": round(c.battery_cycles, 4),
            }
            for c in candidates
        ],
    )

    _write_csv(
        out_dir / "example_sensitivity.csv",
        [
            {
                "parameter": r.parameter,
                "change": r.change,
                "npv_cny": round(r.npv, 2),
                "delta_npv_cny": round(r.delta_npv, 2),
                "irr": None if r.irr is None else round(r.irr, 6),
                "lcoe_cny_per_kwh": None if r.lcoe is None else round(r.lcoe, 6),
                "payback_simple_yr": None if r.payback_simple is None else round(r.payback_simple, 4),
            }
            for r in result.sensitivity
        ],
    )

    _write_csv(out_dir / "example_cashflows.csv", fin.cashflows)
    if result.milp_sizing is not None:
        _write_csv(
            out_dir / "example_milp_sizing.csv",
            [
                {
                    "pv_kw": c.pv_kw,
                    "battery_kwh": c.battery_kwh,
                    "npv_cny": round(c.npv, 2),
                    "irr": None if c.irr is None else round(c.irr, 6),
                    "lcoe_cny_per_kwh": None if c.lcoe is None else round(c.lcoe, 6),
                    "payback_simple_yr": None if c.payback_simple is None else round(c.payback_simple, 4),
                    "annual_savings_cny": round(c.annual_savings, 2),
                }
                for c in result.milp_sizing.candidates
            ],
        )
    if result.full_year_milp is not None:
        fm = result.full_year_milp
        _write_csv(
            out_dir / "example_full_year_milp.csv",
            [
                {
                    "solver": fm.solver,
                    "status": fm.status,
                    "pv_kw": round(fm.pv_kw, 4),
                    "battery_kwh": round(fm.battery_kwh, 4),
                    "pv_step_kw": fm.pv_step_kw,
                    "battery_step_kwh": fm.battery_step_kwh,
                    "solve_seconds": round(fm.solve_seconds, 3),
                    "annual_savings_cny": round(fm.summary.annual_savings, 2),
                    "npv_cny": round(fm.finance.npv, 2),
                    "irr": None if fm.finance.irr is None else round(fm.finance.irr, 6),
                    "lcoe_cny_per_kwh": None if fm.finance.lcoe is None else round(fm.finance.lcoe, 6),
                    "battery_cycles_per_yr": round(fm.summary.battery_cycles, 4),
                }
            ],
        )
    if result.robust_sizing is not None:
        rs = result.robust_sizing
        _write_csv(
            out_dir / "example_robust_sizing.csv",
            [
                {
                    "pv_kw": r.pv_kw,
                    "battery_kwh": r.battery_kwh,
                    "base_npv_cny": round(r.base_npv, 2),
                    "mean_npv_cny": round(r.mean_npv, 2),
                    "std_npv_cny": round(r.std_npv, 2),
                    "p5_npv_cny": round(r.p5_npv, 2),
                    "p50_npv_cny": round(r.p50_npv, 2),
                    "p95_npv_cny": round(r.p95_npv, 2),
                    "cvar5_npv_cny": round(r.cvar5_npv, 2),
                    "prob_positive": round(r.prob_positive, 6),
                }
                for r in rs.candidates
            ],
        )
    if result.battery_health is not None:
        _write_csv(
            out_dir / "example_battery_health.csv",
            [
                {
                    "dod_low": h["dod_low"],
                    "dod_high": h["dod_high"],
                    "cycles": h["cycles"],
                }
                for h in result.battery_health.dod_histogram
            ],
        )
    _write_csv(
        out_dir / "example_montecarlo.csv",
        [
            {
                "sample": i + 1,
                "npv_cny": round(float(mc.npvs[i]), 2),
                "irr": None if np.isnan(mc.irrs[i]) else round(float(mc.irrs[i]), 6),
                "lcoe_cny_per_kwh": None if np.isnan(mc.lcoes[i]) else round(float(mc.lcoes[i]), 6),
            }
            for i in range(mc.n_samples)
        ],
    )
    (out_dir / "example_results.xlsx").write_bytes(build_excel_bytes(result, scenario))
    (out_dir / "example_report.md").write_text(
        build_markdown_report(result, scenario), encoding="utf-8"
    )

    lines = [
        "# 示例算例结果（由 `scripts/run_example.py` 实际运行生成）",
        "",
        f"- 场景：{scenario.name}（北京，NASA POWER 2023 逐时辐照/温度 + 合成商业负荷，峰值 800 kW）",
        f"- 策略：峰谷套利（TOU）",
        f"- 搜索网格：光伏 0–{opt.pv_grid[-1]:.0f} kW（步长 {opt.pv_grid[1] - opt.pv_grid[0]:.0f} kW），"
        f"储能 0–{opt.battery_grid[-1]:.0f} kWh（步长 {opt.battery_grid[1] - opt.battery_grid[0]:.0f} kWh），"
        f"共 {len(opt.candidates)} 个候选方案",
        "",
        "## 最优方案",
        "",
        "| 指标 | 数值 |",
        "| --- | --- |",
        f"| 光伏容量 | {best.pv_kw:,.0f} kW |",
        f"| 储能容量 | {best.battery_kwh:,.0f} kWh |",
        f"| 初始投资 CAPEX | {best.capex / 1e4:,.1f} 万元 |",
        f"| 25 年 NPV | {best.npv / 1e4:,.1f} 万元 |",
        f"| IRR | {_fmt(None if best.irr is None else best.irr * 100, '.2f')}% |",
        f"| LCOE | {_fmt(best.lcoe, '.3f')} 元/kWh |",
        f"| 静态回收期 | {_fmt(best.payback_simple, '.2f')} 年 |",
        f"| 折现回收期 | {_fmt(best.payback_discounted, '.2f')} 年 |",
        f"| 首年节省电费 | {best.annual_savings / 1e4:,.1f} 万元 |",
        f"| 光伏年发电量 | {s.pv_generation_kwh / 1e3:,.0f} MWh |",
        f"| 光伏上网电量 | {s.pv_export_kwh / 1e3:,.0f} MWh |",
        f"| 电网购电量 | {s.grid_import_kwh / 1e3:,.0f} MWh |",
        f"| 自发自用率 | {best.self_consumption_rate * 100:.1f}% |",
        f"| 自给率（光伏+储能供负荷） | {best.self_sufficiency_rate * 100:.1f}% |",
        f"| 电池等效循环 | {best.battery_cycles:,.0f} 次/年 |",
        "",
        "## 敏感性分析（固定最优容量，参数 ±20%）",
        "",
        "| 参数 | 变动 | NPV (万元) | NPV 变化 (万元) | IRR (%) | LCOE (元/kWh) | 静态回收期 (年) |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in result.sensitivity:
        lines.append(
            f"| {r.parameter} | {'基准' if r.change == 0 else f'{r.change * 100:+.0f}%'} "
            f"| {r.npv / 1e4:,.1f} | {r.delta_npv / 1e4:,.1f} "
            f"| {_fmt(None if r.irr is None else r.irr * 100, '.2f')} "
            f"| {_fmt(r.lcoe, '.3f')} | {_fmt(r.payback_simple, '.2f')} |"
        )

    if result.lp_dispatch is not None and result.lp_finance is not None:
        lpf = result.lp_finance
        lps = result.lp_dispatch.summary
        lines += [
            "",
            "## 调度策略对照（规则启发式 vs 线性规划最优）",
            "",
            "| 指标 | 规则策略（当前） | 线性规划最优 | 差异（LP − 规则） |",
            "| --- | ---: | ---: | ---: |",
            f"| 首年节省电费 (万元) | {best.annual_savings / 1e4:,.1f} | {lpf.annual_savings / 1e4:,.1f} "
            f"| {(lpf.annual_savings - best.annual_savings) / 1e4:+,.1f} |",
            f"| 全周期 NPV (万元) | {best.npv / 1e4:,.1f} | {lpf.npv / 1e4:,.1f} "
            f"| {(lpf.npv - best.npv) / 1e4:+,.1f} |",
            f"| 电池等效循环 (次/年) | {best.battery_cycles:,.0f} | {lps.battery_cycles:,.0f} "
            f"| {lps.battery_cycles - best.battery_cycles:+,.0f} |",
            f"| 电网购电量 (MWh) | {s.grid_import_kwh / 1e3:,.0f} | {lps.grid_import_kwh / 1e3:,.0f} "
            f"| {(lps.grid_import_kwh - s.grid_import_kwh) / 1e3:+,.0f} |",
            "",
            "> 线性规划为固定最优容量下的完美预见调度上界（期末储能 ≥ 期初储能），"
            "用于衡量规则启发式策略的改进空间，不代表可直接实现的收益。",
        ]

    lines += [
        "",
        "## 光伏阵列倾角（Erbs + Liu-Jordan POA）",
        "",
        f"- 水平面年辐照：{tilt_info['horizontal_kwh_m2']:,.0f} kWh/m²",
        f"- 最佳倾角（正南）：{tilt_info['best_tilt_deg']:.0f}°，年 POA：{tilt_info['annual_poa_kwh_m2']:,.0f} kWh/m²"
        f"（较水平面 {tilt_info['gain_pct']:+.1f}%）",
        "- 默认算例采用水平面（倾角 0°）；在界面调整倾角后自动重算。",
    ]

    if result.joint_lp is not None or result.full_year_milp is not None:
        lines += [
            "",
            "## 联合容量-调度 LP / 全年 MILP 优化",
            "",
            "| 方案 | 光伏 (kW) | 储能 (kWh) | 首年节省电费 (万元) | NPV (万元) | LCOE (元/kWh) | 电池循环 (次/年) |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
            f"| 网格搜索 + 规则策略（当前） | {best.pv_kw:,.0f} | {best.battery_kwh:,.0f} "
            f"| {best.annual_savings / 1e4:,.1f} | {best.npv / 1e4:,.1f} "
            f"| {_fmt(best.lcoe, '.3f')} | {best.battery_cycles:,.1f} |",
        ]
        if result.joint_lp is not None:
            jl = result.joint_lp
            lines.append(
                f"| 联合 LP（连续容量 + 最优调度） | {jl.pv_kw:,.1f} | {jl.battery_kwh:,.1f} "
                f"| {jl.summary.annual_savings / 1e4:,.1f} | {jl.finance.npv / 1e4:,.1f} "
                f"| {_fmt(jl.finance.lcoe, '.3f')} | {jl.summary.battery_cycles:,.1f} |"
            )
        if result.full_year_milp is not None:
            fm = result.full_year_milp
            lines.append(
                f"| 全年 MILP（离散容量 + 最优调度） | {fm.pv_kw:,.0f} | {fm.battery_kwh:,.0f} "
                f"| {fm.summary.annual_savings / 1e4:,.1f} | {fm.finance.npv / 1e4:,.1f} "
                f"| {_fmt(fm.finance.lcoe, '.3f')} | {fm.summary.battery_cycles:,.1f} |"
            )
        lines += [
            "",
            "> 联合 LP 同时优化连续容量与逐时调度（完美预见），是理论上界；全年 MILP 在离散步长上"
            "联合优化容量与 8,760 小时调度，是离散容量下可实现的调度最优基准（仍假设完美预见）。",
        ]
        if result.full_year_milp is not None:
            fm = result.full_year_milp
            lines += [
                f"- 全年 MILP 求解：{fm.solver.upper()}，状态 {fm.status}，耗时 {fm.solve_seconds:.1f} 秒；"
                f"容量 {fm.pv_kw:,.0f} kW + {fm.battery_kwh:,.0f} kWh。",
            ]
        if result.mpc_dispatch is not None and result.mpc_finance is not None:
            mps = result.mpc_dispatch.summary
            mpf = result.mpc_finance
            lines += [
                f"- 日前滚动 MPC：首年节省 {mpf.annual_savings / 1e4:,.1f} 万元"
                f"（较规则 {(mpf.annual_savings - best.annual_savings) / 1e4:+,.1f} 万元），"
                f"NPV {mpf.npv / 1e4:,.1f} 万元，循环 {mps.battery_cycles:,.1f} 次/年。",
            ]

    if result.year_by_year is not None:
        yby = result.year_by_year
        lines += [
            "",
            "## 逐年退化仿真校核（最优方案）",
            "",
            "| 指标 | 首年 × 衰减系数近似 | 逐年 8760h 仿真 | 差异（逐年 − 近似） |",
            "| --- | ---: | ---: | ---: |",
            f"| NPV (万元) | {fin.npv / 1e4:,.1f} | {yby.npv / 1e4:,.1f} "
            f"| {(yby.npv - fin.npv) / 1e4:+,.1f} |",
            "",
            "> 逐年校核按光伏年衰减与电池容量年衰减逐年重跑 8760 小时仿真（电池更换后容量重启）；"
            "主财务模型仍采用首年结果 × 衰减系数的近似口径。",
        ]

    lines += [
        "",
        "## 蒙特卡洛不确定性分析（最优容量，300 次抽样）",
        "",
        "- 抽样假设：电价 σ=15%、光伏单价 σ=10%、储能单价 σ=10%、辐照 σ=5%（独立正态，因子截断）。",
        f"- 基准 NPV：{mc.base_npv / 1e4:,.1f} 万元；均值 {mc.mean / 1e4:,.1f} 万元；标准差 {mc.std / 1e4:,.1f} 万元",
        f"- P5 / P50 / P95：{mc.p5 / 1e4:,.1f} / {mc.p50 / 1e4:,.1f} / {mc.p95 / 1e4:,.1f} 万元",
        f"- P(NPV > 0)：{mc.prob_npv_positive * 100:.1f}%",
        "- 结果用于风险区间参考，不构成投资建议。",
    ]

    if result.battery_health is not None:
        bh = result.battery_health
        lines += [
            "",
            "## 电池健康校核（雨流计数 + DoD 循环寿命）",
            "",
            f"- 年雨流循环 {bh.rainflow_cycles:,.1f} 次（等效满循环 {bh.equivalent_full_cycles:,.1f} 次），"
            f"最大 DoD {bh.max_dod * 100:.0f}%、平均 DoD {bh.mean_dod * 100:.0f}%。",
            f"- 循环寿命 {_fmt(bh.cycle_life_years, '.1f')} 年，日历寿命 {_fmt(bh.calendar_life_years, '.0f')} 年，"
            f"综合 EOL {_fmt(bh.eol_years, '.1f')} 年；主财务模型更换年份为第 {bh.model_replacement_year} 年。",
            "- 雨流计数（ASTM E1049）+ N(DoD)=N_full×(1/DoD)^k + 线性损伤累积；主模型仍采用等效满循环近似口径。",
        ]

    if result.robust_sizing is not None:
        rs = result.robust_sizing
        lines += [
            "",
            "## 稳健容量选型（Top 5 × 80 抽样，均值 / CVaR5）",
            "",
            f"- 共同随机数抽样 {rs.n_samples} 次；σ：电价 {rs.price_sigma * 100:.0f}%、光伏单价 {rs.pv_cost_sigma * 100:.0f}%、"
            f"储能单价 {rs.battery_cost_sigma * 100:.0f}%、辐照 {rs.irradiance_sigma * 100:.0f}%、负荷 {rs.load_sigma * 100:.0f}%。",
            "",
            "| 光伏 (kW) | 储能 (kWh) | 基准 NPV (万元) | 均值 (万元) | 标准差 (万元) | P5 (万元) | P50 (万元) | P95 (万元) | CVaR5 (万元) | P(NPV>0) |",
            "| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        for r in rs.candidates:
            lines.append(
                f"| {r.pv_kw:,.0f} | {r.battery_kwh:,.0f} | {r.base_npv / 1e4:,.1f} | {r.mean_npv / 1e4:,.1f} "
                f"| {r.std_npv / 1e4:,.1f} | {r.p5_npv / 1e4:,.1f} | {r.p50_npv / 1e4:,.1f} | {r.p95_npv / 1e4:,.1f} "
                f"| {r.cvar5_npv / 1e4:,.1f} | {r.prob_positive * 100:.0f}% |"
            )
        lines += [
            "",
            f"- 确定性最优：{rs.deterministic.pv_kw:g} kW + {rs.deterministic.battery_kwh:g} kWh；"
            f"均值最优：{rs.best_mean.pv_kw:g} kW + {rs.best_mean.battery_kwh:g} kWh；"
            f"CVaR5 最优：{rs.best_cvar.pv_kw:g} kW + {rs.best_cvar.battery_kwh:g} kWh。",
            "- 结果用于风险决策参考，不构成投资建议。",
        ]

    if result.milp_sizing is not None:
        ms = result.milp_sizing
        lines += [
            "",
            "## 典型日聚类 + 离散容量 MILP 选型",
            "",
            f"- 典型日聚类：k-means++ 将全年聚为 {ms.n_clusters} 个代表日；离散步长：光伏 {ms.pv_step_kw:g} kW、储能 {ms.battery_step_kwh:g} kWh。",
            f"- MILP 选型容量：{ms.pv_kw:g} kW 光伏 + {ms.battery_kwh:g} kWh 储能；全年规则策略校核 NPV {ms.milp_candidate.npv / 1e4:,.1f} 万元。",
            f"- 全年邻域校核最优：{ms.refined.pv_kw:g} kW + {ms.refined.battery_kwh:g} kWh，NPV {ms.refined.npv / 1e4:,.1f} 万元（网格+规则最优 {best.npv / 1e4:,.1f} 万元）。",
            "- 典型日 MILP 为筛选近似，最终方案均在全年 8,760 小时逐时校核。",
        ]

    lines += [
        "",
        "## 候选方案 Top 10",
        "",
        "| 排名 | 光伏 (kW) | 储能 (kWh) | NPV (万元) | IRR (%) | LCOE (元/kWh) | 回收期 (年) | 自发自用率 (%) |",
        "| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for i, c in enumerate(candidates[:10], start=1):
        lines.append(
            f"| {i} | {c.pv_kw:,.0f} | {c.battery_kwh:,.0f} | {c.npv / 1e4:,.1f} "
            f"| {_fmt(None if c.irr is None else c.irr * 100, '.2f')} "
            f"| {_fmt(c.lcoe, '.3f')} | {_fmt(c.payback_simple, '.2f')} "
            f"| {c.self_consumption_rate * 100:.1f} |"
        )

    lines += [
        "",
        "> 说明：以上数字均由脚本实际运行得到；负荷为合成示例数据，结果仅用于演示，不构成投资建议。",
        "",
    ]
    (out_dir / "example_summary.md").write_text("\n".join(lines), encoding="utf-8")

    print("\n".join(lines[:36]))
    print(f"\nOutputs written to: {out_dir}")


if __name__ == "__main__":
    main()
