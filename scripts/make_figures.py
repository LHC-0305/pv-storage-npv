"""Generate static PNG figures for the README and reports.

Usage:
    python scripts/make_figures.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib import font_manager  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from pvstorage import (  # noqa: E402
    load_scenario,
    optimal_tilt,
    run_analysis,
    run_monte_carlo,
)

SOLAR = "#F59E0B"
SOLAR_DARK = "#B45309"
BATTERY = "#0D9488"
BATTERY_LIGHT = "#5EEAD4"
GRID = "#64748B"
GRID_LIGHT = "#94A3B8"
LOAD = "#0F172A"
BLUE = "#2563EB"
RED = "#DC2626"
GREEN = "#059669"

FIG_DIR = ROOT / "docs" / "figures"


def _setup_style() -> None:
    available = {f.name for f in font_manager.fontManager.ttflist}
    for name in ("Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "PingFang SC"):
        if name in available:
            plt.rcParams["font.sans-serif"] = [name, "DejaVu Sans"]
            break
    plt.rcParams.update(
        {
            "axes.unicode_minus": False,
            "figure.facecolor": "white",
            "axes.facecolor": "white",
            "axes.edgecolor": "#CBD5E1",
            "axes.grid": True,
            "grid.color": "#E2E8F0",
            "grid.linewidth": 0.8,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "font.size": 10,
            "axes.titlesize": 12,
            "axes.titleweight": "bold",
            "legend.frameon": False,
        }
    )


def _save(fig, name: str) -> None:
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    path = FIG_DIR / name
    fig.savefig(path, dpi=160, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print("saved", path.relative_to(ROOT))


def plot_npv_heatmap(result) -> None:
    opt = result.optimization
    best = result.best
    z = np.array(opt.npv_matrix) / 1e4
    pv = np.array(opt.pv_grid)
    batt = np.array(opt.battery_grid)
    dx = (pv[1] - pv[0]) if len(pv) > 1 else 1.0
    dy = (batt[1] - batt[0]) if len(batt) > 1 else 1.0

    fig, ax = plt.subplots(figsize=(9.0, 5.2))
    im = ax.imshow(
        z,
        origin="lower",
        aspect="auto",
        cmap="viridis",
        extent=[pv[0] - dx / 2, pv[-1] + dx / 2, batt[0] - dy / 2, batt[-1] + dy / 2],
    )
    mid = (z.min() + z.max()) / 2
    if z.shape[0] * z.shape[1] <= 220:
        for i, b in enumerate(batt):
            for j, p in enumerate(pv):
                ax.text(
                    p, b, f"{z[i, j]:.0f}", ha="center", va="center",
                    fontsize=7.5, color="white" if z[i, j] < mid else "#0F172A",
                )
    ax.scatter(
        [best.pv_kw], [best.battery_kwh], marker="*", s=260, color=SOLAR,
        edgecolors="white", linewidths=1.2, zorder=5,
    )
    ax.text(
        0.015, 0.975,
        f"最优：{best.pv_kw:.0f} kW / {best.battery_kwh:.0f} kWh",
        transform=ax.transAxes, va="top", ha="left", fontsize=9,
        color=SOLAR_DARK, fontweight="bold",
        bbox=dict(boxstyle="round,pad=0.35", facecolor="white", edgecolor=SOLAR, alpha=0.92),
    )
    ax.set_xlabel("光伏容量（kW）")
    ax.set_ylabel("储能容量（kWh）")
    ax.set_title("NPV 随光伏 / 储能容量变化（万元）")
    ax.grid(False)
    fig.colorbar(im, ax=ax, label="NPV（万元）", fraction=0.046, pad=0.04)
    _save(fig, "npv_heatmap.png")


def plot_cashflow(result) -> None:
    fin = result.finance
    cf = pd.DataFrame(fin.cashflows)
    fig, ax = plt.subplots(figsize=(9.5, 4.2))
    years = cf["year"].to_numpy()
    ax.bar(years, cf["net_cf"] / 1e4, color=BATTERY, label="年度净现金流", width=0.75)
    ax.axhline(0, color=GRID_LIGHT, lw=0.9, ls=":")
    ax.set_xlabel("运营年份")
    ax.set_ylabel("年度净现金流（万元）")
    ax.set_title("全生命周期现金流（万元）")

    ax2 = ax.twinx()
    ax2.plot(
        years, cf["cumulative_discounted_cf"] / 1e4, color=SOLAR, lw=2.6,
        label="累计折现现金流",
    )
    ax2.set_ylabel("累计折现现金流（万元）")
    ax2.grid(False)
    ax2.spines["right"].set_visible(True)

    if fin.replacement_year > 0:
        ax.annotate(
            f"第 {fin.replacement_year} 年电池更换\n−{fin.replacement_cost / 1e4:.1f} 万元",
            xy=(fin.replacement_year, cf.loc[cf["year"] == fin.replacement_year, "net_cf"].iloc[0] / 1e4),
            xytext=(38, 8), textcoords="offset points", ha="left", va="bottom",
            fontsize=8, color=RED,
            arrowprops=dict(arrowstyle="->", color=RED, lw=0.9),
        )

    handles1, labels1 = ax.get_legend_handles_labels()
    handles2, labels2 = ax2.get_legend_handles_labels()
    ax.legend(
        handles1 + handles2, labels1 + labels2,
        loc="upper center", bbox_to_anchor=(0.5, -0.2), ncol=2,
    )
    _save(fig, "cashflow.png")


def plot_typical_day(scenario, result) -> None:
    series = result.dispatch.series
    ts = pd.to_datetime(pd.Series(scenario.timestamps))
    target = "2023-07-15"
    idx = np.where(ts.dt.strftime("%Y-%m-%d").to_numpy() == target)[0]
    if len(idx) < 24:
        idx = np.arange(24)
    sl = slice(idx[0], idx[0] + 24)
    hours = np.arange(24)
    best = result.best

    fig, ax = plt.subplots(figsize=(10.5, 4.6))
    ax.stackplot(
        hours,
        series["grid_to_load_kw"][sl],
        series["battery_to_load_kw"][sl],
        series["pv_to_load_kw"][sl],
        colors=[GRID_LIGHT, BATTERY, SOLAR],
        labels=["电网供电", "储能放电", "光伏直供"],
        alpha=0.92,
    )
    ax.plot(hours, series["load_kw"][sl], color=LOAD, lw=2.3, label="负荷")
    ax.plot(hours, series["pv_kw"][sl], color=SOLAR_DARK, lw=1.8, ls="--", label="光伏出力")
    ax.set_xlim(0, 23)
    ax.set_xticks(range(0, 24, 2))
    ax.set_xlabel("小时")
    ax.set_ylabel("功率（kW）")
    ax.set_title(
        f"典型日逐时功率平衡（{target}）｜{best.pv_kw:.0f} kW 光伏 + {best.battery_kwh:.0f} kWh 储能"
    )

    ax2 = ax.twinx()
    ax2.plot(hours, series["soc"][sl] * 100, color=BLUE, lw=2.2, label="SOC（%）")
    ax2.set_ylim(0, 105)
    ax2.set_ylabel("SOC（%）")
    ax2.grid(False)
    ax2.spines["right"].set_visible(True)

    handles1, labels1 = ax.get_legend_handles_labels()
    handles2, labels2 = ax2.get_legend_handles_labels()
    ax.legend(
        handles1 + handles2, labels1 + labels2,
        loc="upper center", bbox_to_anchor=(0.5, -0.16), ncol=6, fontsize=9,
    )
    _save(fig, "typical_day.png")


def plot_sensitivity(result) -> None:
    base = result.sensitivity[0]
    rows = result.sensitivity[1:]
    by_param: dict[str, dict[float, float]] = {}
    for r in rows:
        by_param.setdefault(r.parameter, {})[round(r.change, 2)] = r.delta_npv / 1e4
    order = sorted(by_param, key=lambda p: max(abs(v) for v in by_param[p].values()))

    fig, ax = plt.subplots(figsize=(8.8, 4.0))
    y = np.arange(len(order))
    height = 0.36
    low = [by_param[p][-0.2] for p in order]
    high = [by_param[p][0.2] for p in order]
    b1 = ax.barh(y - height / 2, low, height=height, color=RED, label="参数 −20%")
    b2 = ax.barh(y + height / 2, high, height=height, color=GREEN, label="参数 +20%")
    ax.axvline(0, color="#334155", lw=1)
    ax.set_yticks(y)
    ax.set_yticklabels(order)
    ax.set_xlabel("NPV 变化（万元）")
    ax.set_title(f"参数 ±20% 对 NPV 的影响（基准 NPV {base.npv / 1e4:,.0f} 万元）")
    for bars in (b1, b2):
        for bar in bars:
            val = bar.get_width()
            ax.annotate(
                f"{val:+,.0f}",
                xy=(val, bar.get_y() + bar.get_height() / 2),
                xytext=(6 if val >= 0 else -6, 0),
                textcoords="offset points",
                va="center", ha="left" if val >= 0 else "right", fontsize=8,
            )
    ax.legend(loc="lower right")
    ax.margins(x=0.18)
    _save(fig, "sensitivity_tornado.png")


def plot_monthly_energy(scenario, result) -> None:
    series = result.dispatch.series
    ts = pd.to_datetime(pd.Series(scenario.timestamps))
    month = ts.dt.month.to_numpy()[: len(series["pv_kw"])]
    df = (
        pd.DataFrame(
            {
                "month": month,
                "光伏发电": series["pv_kw"] / 1e3,
                "负荷需求": series["load_kw"] / 1e3,
                "电网购电": series["grid_import_kw"] / 1e3,
                "储能放电": series["battery_to_load_kw"] / 1e3,
            }
        )
        .groupby("month")
        .sum()
        .reindex(range(1, 13), fill_value=0.0)
    )
    fig, ax = plt.subplots(figsize=(9.5, 4.0))
    x = np.arange(1, 13)
    width = 0.2
    for k, (col, color) in enumerate(
        [("光伏发电", SOLAR), ("负荷需求", LOAD), ("电网购电", GRID_LIGHT), ("储能放电", BATTERY)]
    ):
        ax.bar(x + (k - 1.5) * width, df[col], width=width, color=color, label=col)
    ax.set_xticks(x)
    ax.set_xlabel("月份")
    ax.set_ylabel("电量（MWh）")
    ax.set_title("月度电量平衡（MWh）")
    ax.legend(ncol=4, loc="upper center", bbox_to_anchor=(0.5, -0.16))
    _save(fig, "monthly_energy.png")


def plot_lp_comparison(result) -> None:
    if result.lp_finance is None or result.lp_dispatch is None:
        return
    best = result.best
    lp_fin = result.lp_finance
    lp = result.lp_dispatch.summary
    labels = ["网格+规则策略"]
    savings_values = [best.annual_savings / 1e4]
    npv_values = [best.npv / 1e4]
    colors = [BATTERY]
    if result.mpc_finance is not None:
        mpc_fin = result.mpc_finance
        labels.append("日前滚动 MPC")
        savings_values.append(mpc_fin.annual_savings / 1e4)
        npv_values.append(mpc_fin.npv / 1e4)
        colors.append(BLUE)
    labels.append("同容量 LP 调度")
    savings_values.append(lp_fin.annual_savings / 1e4)
    npv_values.append(lp_fin.npv / 1e4)
    colors.append(SOLAR)
    if result.joint_lp is not None:
        jl = result.joint_lp
        labels.append("联合 LP 理论界")
        savings_values.append(jl.summary.annual_savings / 1e4)
        npv_values.append(jl.finance.npv / 1e4)
        colors.append("#6366F1")
    fig, axes = plt.subplots(1, 2, figsize=(9.8, 3.8))
    for ax, values, title, unit in (
        (axes[0], savings_values, "首年节省电费", "万元"),
        (axes[1], npv_values, "全周期 NPV", "万元"),
    ):
        bars = ax.bar(labels, values, color=colors, width=0.55)
        ax.set_title(f"{title}（{unit}）")
        ax.set_ylabel(f"{title}（{unit}）")
        for bar in bars:
            ax.annotate(
                f"{bar.get_height():,.1f}",
                xy=(bar.get_x() + bar.get_width() / 2, bar.get_height()),
                xytext=(0, 4), textcoords="offset points",
                ha="center", fontsize=9,
            )
        ax.margins(y=0.15)
    title = (
        f"调度与容量优化对照：同容量 LP 首年节省多 {(lp_fin.annual_savings - best.annual_savings) / 1e4:,.1f} 万元"
        f"（电池循环 {best.battery_cycles:.0f} → {lp.battery_cycles:.0f} 次/年）"
    )
    if result.joint_lp is not None:
        jl = result.joint_lp
        delta_npv = round(jl.finance.npv / 1e4, 1) - round(best.npv / 1e4, 1)
        title += f"；联合 LP 理论 NPV 高 {delta_npv:,.1f} 万元"
    fig.suptitle(title, fontsize=11, fontweight="bold")
    fig.tight_layout()
    _save(fig, "lp_comparison.png")


def plot_tilt_scan(scenario, tilt_info: dict) -> None:
    scan = tilt_info["scan"]
    tilts = [row["tilt_deg"] for row in scan]
    values = [row["poa_kwh_m2"] for row in scan]
    fig, ax = plt.subplots(figsize=(8.2, 3.8))
    ax.plot(tilts, values, color=SOLAR, lw=2.6, marker="o", markersize=5, label="年 POA")
    ax.axhline(tilt_info["horizontal_kwh_m2"], color=GRID_LIGHT, ls=":", lw=1.2,
               label=f"水平面 {tilt_info['horizontal_kwh_m2']:,.0f} kWh/m²")
    best_tilt = tilt_info["best_tilt_deg"]
    best_val = tilt_info["annual_poa_kwh_m2"]
    ax.scatter([best_tilt], [best_val], color=SOLAR_DARK, s=90, zorder=5)
    ax.text(
        0.03, 0.95,
        f"最佳倾角 {best_tilt:.0f}°\n{best_val:,.0f} kWh/m²（{tilt_info['gain_pct']:+.1f}%）",
        transform=ax.transAxes, va="top", ha="left", fontsize=9, color=SOLAR_DARK,
    )
    ax.set_xlabel("倾角（°）")
    ax.set_ylabel("年 POA（kWh/m²）")
    ax.set_title("光伏倾角扫描：年斜面辐照（北京，正南）")
    ax.legend(loc="lower center")
    _save(fig, "tilt_scan.png")


def plot_montecarlo(mc) -> None:
    fig, ax = plt.subplots(figsize=(8.6, 3.8))
    ax.hist(mc.npvs / 1e4, bins=30, color=BATTERY, alpha=0.9, edgecolor="white")
    ax.axvline(mc.base_npv / 1e4, color=SOLAR, ls="--", lw=2,
               label=f"基准 NPV {mc.base_npv / 1e4:,.0f} 万元")
    ax.axvline(mc.p5 / 1e4, color=RED, ls=":", lw=1.4, label=f"P5 {mc.p5 / 1e4:,.0f} 万元")
    ax.axvline(mc.p95 / 1e4, color=GREEN, ls=":", lw=1.4, label=f"P95 {mc.p95 / 1e4:,.0f} 万元")
    ax.set_xlabel("NPV（万元）")
    ax.set_ylabel("频次")
    ax.set_title(
        f"蒙特卡洛 NPV 分布（{mc.n_samples} 次，P50 {mc.p50 / 1e4:,.0f} 万元，"
        f"P(NPV>0) {mc.prob_npv_positive * 100:.1f}%）"
    )
    ax.legend(loc="upper left", fontsize=8)
    _save(fig, "montecarlo.png")


def plot_real_household(scenario, result) -> None:
    series = result.dispatch.series
    ts = pd.to_datetime(pd.Series(scenario.timestamps))
    target = "2017-07-15"
    idx = np.where(ts.dt.strftime("%Y-%m-%d").to_numpy() == target)[0]
    if len(idx) < 24:
        idx = np.arange(24)
    sl = slice(idx[0], idx[0] + 24)
    hours = np.arange(24)
    best = result.best
    fig, ax = plt.subplots(figsize=(10.5, 4.4))
    ax.stackplot(
        hours,
        series["grid_to_load_kw"][sl],
        series["battery_to_load_kw"][sl],
        series["pv_to_load_kw"][sl],
        colors=[GRID_LIGHT, BATTERY, SOLAR],
        labels=["电网供电", "储能放电", "光伏直供"],
        alpha=0.92,
    )
    ax.plot(hours, series["load_kw"][sl], color=LOAD, lw=2.3, label="实测负荷")
    ax.plot(hours, series["pv_kw"][sl], color=SOLAR_DARK, lw=1.8, ls="--", label="光伏出力")
    ax.set_xlim(0, 23)
    ax.set_xticks(range(0, 24, 2))
    ax.set_xlabel("小时")
    ax.set_ylabel("功率（kW）")
    ax.set_title(
        f"真实家庭负荷典型日（OPSD 2017-07-15，CC BY 4.0）｜{best.pv_kw:g} kW 光伏 + {best.battery_kwh:g} kWh 储能"
    )
    ax2 = ax.twinx()
    ax2.plot(hours, series["soc"][sl] * 100, color=BLUE, lw=2.2, label="SOC（%）")
    ax2.set_ylim(0, 105)
    ax2.set_ylabel("SOC（%）")
    ax2.grid(False)
    ax2.spines["right"].set_visible(True)
    handles1, labels1 = ax.get_legend_handles_labels()
    handles2, labels2 = ax2.get_legend_handles_labels()
    ax.legend(
        handles1 + handles2, labels1 + labels2,
        loc="upper center", bbox_to_anchor=(0.5, -0.16), ncol=6, fontsize=9,
    )
    _save(fig, "real_household_day.png")


def plot_battery_health(result) -> None:
    bh = result.battery_health
    if bh is None:
        return
    labels = [
        f"{h['dod_low'] * 100:.0f}–{h['dod_high'] * 100:.0f}%" for h in bh.dod_histogram
    ]
    cycles = [h["cycles"] for h in bh.dod_histogram]
    fig, ax = plt.subplots(figsize=(8.6, 3.8))
    ax.bar(labels, cycles, color=BATTERY, alpha=0.9)
    for i, v in enumerate(cycles):
        if v > 0:
            ax.text(i, v, f"{v:.0f}", ha="center", va="bottom", fontsize=8, color=LOAD)
    ax.set_xlabel("循环 DoD 区间（占可用 SOC 窗口）")
    ax.set_ylabel("年循环次数")
    ax.set_title(
        f"雨流计数电池 DoD 分布｜年雨流循环 {bh.rainflow_cycles:,.0f} 次，"
        f"循环寿命 {bh.cycle_life_years:.1f} 年，综合 EOL {bh.eol_years:.1f} 年"
        if bh.cycle_life_years is not None and bh.eol_years is not None
        else "雨流计数电池 DoD 分布"
    )
    ax.tick_params(axis="x", labelsize=8)
    _save(fig, "battery_health.png")


def plot_robust_sizing(rs) -> None:
    if rs is None:
        return
    labels = [f"{r.pv_kw:g} kW / {r.battery_kwh:g} kWh" for r in rs.candidates]
    x = np.arange(len(labels))
    width = 0.2
    series = [
        ("基准 NPV", [r.base_npv / 1e4 for r in rs.candidates], SOLAR),
        ("均值 NPV", [r.mean_npv / 1e4 for r in rs.candidates], BLUE),
        ("P5", [r.p5_npv / 1e4 for r in rs.candidates], GRID_LIGHT),
        ("CVaR5", [r.cvar5_npv / 1e4 for r in rs.candidates], RED),
    ]
    fig, ax = plt.subplots(figsize=(9.6, 4.2))
    for i, (name, vals, color) in enumerate(series):
        ax.bar(x + (i - 1.5) * width, vals, width=width, color=color, label=name, alpha=0.92)
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=9)
    ax.set_ylabel("NPV（万元）")
    ax.set_title(
        f"稳健容量选型（Top {len(rs.candidates)} × {rs.n_samples} 抽样，共同随机数）"
    )
    ax.legend(
        loc="upper center", bbox_to_anchor=(0.5, -0.16), ncol=4, fontsize=9,
    )
    _save(fig, "robust_sizing.png")


def plot_demand_peak_shaving() -> None:
    path = ROOT / "outputs" / "example_demand_monthly_peaks.csv"
    if not path.exists():
        print("skip demand_peak_shaving.png (run scripts/run_demand_case.py first)")
        return
    df = pd.read_csv(path)
    x = np.arange(len(df))
    width = 0.27
    fig, ax = plt.subplots(figsize=(10.2, 4.2))
    ax.bar(x - width, df["baseline_load_peak_kw"], width=width, color=GRID_LIGHT, label="负荷月度峰值")
    ax.bar(x, df["rule_grid_peak_kw"], width=width, color=SOLAR, label="需量感知规则购电峰值")
    ax.bar(x + width, df["lp_grid_peak_kw"], width=width, color=BLUE, label="LP 最优购电峰值")
    ax.set_xticks(x)
    ax.set_xticklabels([f"{int(m)}月" for m in df["month"]], fontsize=8)
    ax.set_ylabel("月度峰值功率（kW）")
    ax.set_title("两部制电价削峰效果（需量电费 40 元/kW·月，月度峰值购电）")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.14), ncol=3, fontsize=9)
    _save(fig, "demand_peak_shaving.png")


def main() -> None:
    _setup_style()
    scenario = load_scenario(city="beijing", load_kind="commercial", peak_kw=800.0)
    result = run_analysis(
        scenario,
        strategy="tou",
        max_pv_kw=1200.0,
        pv_step=100.0,
        max_battery_kwh=3000.0,
        battery_step=300.0,
        include_joint_lp=True,
        include_robust_sizing=True,
        robust_samples=80,
        robust_top_k=5,
    )
    tilt_info = optimal_tilt(
        scenario.ghi_w_m2, scenario.timestamps, scenario.latitude_deg
    )
    mc = run_monte_carlo(
        scenario, result.best.pv_kw, result.best.battery_kwh,
        strategy="tou", n_samples=300, seed=42,
    )
    plot_npv_heatmap(result)
    plot_cashflow(result)
    plot_typical_day(scenario, result)
    plot_sensitivity(result)
    plot_monthly_energy(scenario, result)
    plot_lp_comparison(result)
    plot_tilt_scan(scenario, tilt_info)
    plot_montecarlo(mc)
    plot_battery_health(result)
    plot_robust_sizing(result.robust_sizing)
    plot_demand_peak_shaving()

    real_scenario = load_scenario(city="konstanz", load_kind="konstanz_real")
    real_result = run_analysis(
        real_scenario,
        strategy="tou",
        max_pv_kw=6.0, pv_step=0.5,
        max_battery_kwh=20.0, battery_step=2.0,
    )
    plot_real_household(real_scenario, real_result)


if __name__ == "__main__":
    main()
