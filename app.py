"""Streamlit dashboard: PV + storage capacity sizing and NPV evaluation.

Run with:
    streamlit run app.py
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from pvstorage import (  # noqa: E402
    CITIES,
    DATA_DIR,
    LOAD_KINDS,
    FinanceParams,
    Tariff,
    TechParams,
    build_excel_bytes,
    build_markdown_report,
    load_scenario,
    load_solar_csv,
    optimal_tilt,
    optimize_joint_lp,
    parse_hour_ranges,
    parse_load_csv_bytes,
    run_analysis,
    run_monte_carlo,
    run_full_grid_robust_sizing,
    run_robust_sizing,
    build_grid,
)

# ---------------------------------------------------------------------------
# Palette & helpers
# ---------------------------------------------------------------------------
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
FONT = "Microsoft YaHei, PingFang SC, Noto Sans SC, sans-serif"


def wan(x: float) -> float:
    return x / 1e4


def opt_fmt(value, fmt: str) -> str:
    return "—" if value is None else fmt.format(value)


st.set_page_config(
    page_title="光储容量配置与 NPV 测算平台",
    page_icon="☀️",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
    .block-container {padding-top: 1.6rem; padding-bottom: 2.5rem; max-width: 1420px;}
    [data-testid="stMetric"] {background: #ffffff; border: 1px solid #e2e8f0;
        border-radius: 14px; padding: 14px 16px; box-shadow: 0 1px 2px rgba(15,23,42,0.04);}
    [data-testid="stMetricLabel"] {font-size: 0.82rem; color: #64748b;}
    [data-testid="stMetricValue"] {font-size: 1.5rem; color: #0f172a;}
    .hero {background: linear-gradient(135deg, #fffbeb 0%, #f0fdfa 100%);
        border: 1px solid #fde68a; border-radius: 16px; padding: 18px 22px; margin: 6px 0 14px 0;}
    .hero-title {font-size: 0.82rem; color: #92400e; font-weight: 700;
        letter-spacing: 0.05em; margin-bottom: 6px;}
    .hero-body {font-size: 1.06rem; color: #0f172a; line-height: 1.75;}
    .hero-body b {color: #b45309;}
    .footer {color: #94a3b8; font-size: 0.8rem; margin-top: 26px;
        border-top: 1px solid #e2e8f0; padding-top: 12px;}
    </style>
    """,
    unsafe_allow_html=True,
)


def _build_scenario(params: dict):
    """Build the Scenario from the primitive parameter dictionary."""
    tariff = Tariff(
        mode=params["tariff_mode"],
        flat_price=params["flat_price"],
        peak_price=params["peak_price"],
        valley_price=params["valley_price"],
        feed_in_price=params["feed_in"],
        demand_charge_rate=params["demand_rate"],
        peak_hours=params["peak_hours"],
        valley_hours=params["valley_hours"],
    )
    tech = TechParams(
        pv_unit_cost=params["pv_unit_cost"],
        battery_unit_cost=params["batt_unit_cost"],
        performance_ratio=params["pr"],
        charge_efficiency=params["eta"],
        discharge_efficiency=params["eta"],
        max_c_rate=params["c_rate"],
        soc_min=params["soc_min"],
        soc_max=params["soc_max"],
        battery_replacement_year=params["repl_year"],
        battery_replacement_cost_ratio=params["repl_ratio"],
        battery_cycle_life=params["cycle_life"],
        om_rate=params["om_rate"],
    )
    finance = FinanceParams(
        lifetime_years=params["lifetime"],
        discount_rate=params["discount"],
        pv_degradation=params["deg"],
        battery_degradation=params["battery_deg"],
    )
    load = (
        parse_load_csv_bytes(params["load_csv"])
        if params["load_csv"] is not None
        else None
    )
    return load_scenario(
        city=params["city"],
        load_kind=params["load_kind"],
        peak_kw=params["peak_kw"],
        load_kw=load,
        tariff=tariff,
        tech=tech,
        finance=finance,
        tilt_deg=params["tilt_deg"],
        azimuth_deg=params["azimuth_deg"],
        albedo=params["albedo"],
    )


def _params_signature(params: dict) -> str:
    """Stable cache/session signature for a parameter dictionary."""
    items = []
    for key in sorted(params):
        value = params[key]
        if isinstance(value, bytes):
            value = hashlib.md5(value).hexdigest()
        items.append(f"{key}={value!r}")
    return hashlib.md5("|".join(items).encode()).hexdigest()


@st.cache_data(show_spinner=False, max_entries=32)
def compute_bundle(params: dict) -> dict:
    """Build the scenario from primitive inputs and run the full analysis."""
    scenario = _build_scenario(params)
    result = run_analysis(
        scenario,
        strategy=params["strategy"],
        max_pv_kw=params["max_pv"],
        pv_step=params["pv_step"],
        max_battery_kwh=params["max_batt"],
        battery_step=params["batt_step"],
        include_milp_sizing=True,
    )
    return {
        "scenario": scenario,
        "result": result,
        "excel_bytes": build_excel_bytes(result, scenario),
        "report_md": build_markdown_report(result, scenario),
    }


@st.cache_data(show_spinner=False, max_entries=8)
def compute_joint_lp(params: dict) -> dict:
    """On-demand continuous capacity + dispatch LP upper bound (~20-30 s)."""
    scenario = _build_scenario(params)
    joint = optimize_joint_lp(
        scenario,
        max_pv_kw=params["max_pv"],
        max_battery_kwh=params["max_batt"],
        method="highs-ipm",
    )
    return {"joint": joint, "signature": _params_signature(params)}


@st.cache_data(show_spinner=False, max_entries=8)
def compute_full_year_milp(params: dict) -> dict:
    """On-demand full-year discrete-capacity MILP co-optimisation (~40 s)."""
    scenario = _build_scenario(params)
    milp_res = optimize_joint_lp(
        scenario,
        max_pv_kw=params["max_pv"],
        max_battery_kwh=params["max_batt"],
        method="highs-ipm",
        pv_step=params["pv_step"],
        battery_step=params["batt_step"],
        time_limit=60.0,
        mip_rel_gap=1e-4,
    )
    return {"milp": milp_res, "signature": _params_signature(params)}


@st.cache_data(show_spinner=False, max_entries=8)
def compute_robust(params: dict, candidates: tuple, n_samples: int = 80) -> dict:
    """On-demand risk-aware sizing (common random numbers over a shortlist)."""
    scenario = _build_scenario(params)
    rob = run_robust_sizing(
        scenario,
        list(candidates),
        strategy=params["strategy"],
        n_samples=n_samples,
        seed=42,
    )
    return {"robust": rob, "signature": _params_signature(params)}


@st.cache_data(show_spinner=False, max_entries=4)
def compute_full_grid_robust(params: dict, n_samples: int = 40) -> dict:
    """On-demand full-grid stochastic sizing (SAA over all PV x battery candidates)."""
    scenario = _build_scenario(params)
    pv_grid = build_grid(params["max_pv"], params["pv_step"])
    batt_grid = build_grid(params["max_batt"], params["batt_step"])
    rob = run_full_grid_robust_sizing(
        scenario, pv_grid, batt_grid, strategy=params["strategy"],
        n_samples=n_samples, seed=42,
    )
    return {"robust": rob, "signature": _params_signature(params)}


@st.cache_data(show_spinner=False, max_entries=8)
def compute_montecarlo(
    params: dict, pv_kw: float, battery_kwh: float, n_samples: int = 300
) -> dict:
    """On-demand Monte Carlo uncertainty analysis (~10-15 s for 300 draws)."""
    scenario = _build_scenario(params)
    mc = run_monte_carlo(
        scenario, pv_kw, battery_kwh, strategy=params["strategy"],
        n_samples=n_samples, seed=42,
    )
    return {"mc": mc, "signature": _params_signature(params)}


@st.cache_data(show_spinner=False, max_entries=8)
def compute_tilt_info(city: str, azimuth_deg: float, albedo: float) -> dict:
    """Annual POA-maximising tilt for the selected city (13-angle scan)."""
    meta = CITIES[city]
    solar = load_solar_csv(DATA_DIR / meta["file"])
    return optimal_tilt(
        solar["ghi_w_m2"], solar["timestamps"], meta["lat"],
        azimuth_deg=azimuth_deg, albedo=albedo,
    )


# ---------------------------------------------------------------------------
# Sidebar inputs
# ---------------------------------------------------------------------------
with st.sidebar:
    st.markdown("## ⚙️ 参数设置")
    st.caption("修改任一参数后自动重新测算（结果会缓存）")

    st.markdown("#### 1. 场景与负荷")
    city = st.selectbox(
        "城市（NASA POWER 逐时辐照）",
        list(CITIES),
        format_func=lambda k: (
            f"{CITIES[k]['name']} · {CITIES[k]['lat']}°N, {CITIES[k]['lon']}°E · {CITIES[k].get('year', 2023)}"
        ),
    )
    load_kind = st.selectbox(
        "负荷曲线", list(LOAD_KINDS), format_func=lambda k: LOAD_KINDS[k]
    )
    upload = st.file_uploader(
        "上传自定义负荷 CSV（可选，8760 行，含 load_kw 列）", type=["csv"]
    )
    load_bytes = upload.getvalue() if upload is not None else None
    if load_bytes is not None:
        try:
            custom_load = parse_load_csv_bytes(load_bytes)
            if len(custom_load) != 8760:
                raise ValueError(f"需要 8760 行，当前 {len(custom_load)} 行")
            peak_kw = float(custom_load.max())
            st.success(f"已读取 {len(custom_load):,} 小时，峰值 {peak_kw:,.1f} kW")
        except Exception as exc:  # noqa: BLE001 - surface parse error to user
            st.error(f"负荷 CSV 解析失败：{exc}")
            load_bytes = None
    if load_bytes is None and load_kind == "konstanz_real":
        peak_kw = 2.22
        st.info("使用 examples/load_konstanz_household5_2017.csv（OPSD 实测家庭，年用电 2,797.5 kWh，峰值 2.22 kW）。建议搭配城市“康斯坦茨 2017”。")
    elif load_bytes is None:
        default_peak = 800.0 if load_kind == "commercial" else 5.0
        peak_kw = st.number_input(
            "峰值负荷 (kW)",
            min_value=1.0,
            max_value=200000.0,
            value=default_peak,
            step=50.0 if load_kind == "commercial" else 1.0,
            key=f"peak_{load_kind}",
        )

    st.markdown("##### 光伏阵列朝向")
    c1, c2 = st.columns(2)
    tilt_deg = c1.number_input("倾角 (°，0=水平面)", 0.0, 60.0, 0.0, 5.0)
    azimuth_deg = c2.number_input("方位角 (°，0=正南，正=偏西)", -90.0, 90.0, 0.0, 5.0)
    albedo = st.number_input("地表反照率", 0.0, 1.0, 0.20, 0.05)
    tilt_info = compute_tilt_info(city, float(azimuth_deg), float(albedo))
    st.caption(
        f"POA 采用 Erbs + Liu-Jordan 模型；本城市最佳倾角约 {tilt_info['best_tilt_deg']:.0f}°"
        f"（年 POA {tilt_info['annual_poa_kwh_m2']:,.0f} kWh/m²，较水平面 {tilt_info['gain_pct']:+.1f}%）。"
        "默认 0° 即水平面。"
    )

    st.markdown("#### 2. 电价机制")
    tariff_mode = st.radio(
        "电价模式",
        ["tou", "flat"],
        format_func=lambda m: "峰谷分时" if m == "tou" else "平价电价",
        horizontal=True,
    )
    if tariff_mode == "tou":
        c1, c2 = st.columns(2)
        peak_price = c1.number_input("峰价 (元/kWh)", 0.0, 5.0, 1.05, 0.05)
        flat_price = c2.number_input("平价 (元/kWh)", 0.0, 5.0, 0.65, 0.05)
        c1, c2 = st.columns(2)
        valley_price = c1.number_input("谷价 (元/kWh)", 0.0, 5.0, 0.30, 0.05)
        feed_in = c2.number_input("上网电价 (元/kWh)", 0.0, 5.0, 0.35, 0.05)
        peak_hours_text = st.text_input("峰段时段（起-止，逗号分隔）", value="10-12,18-21")
        valley_hours_text = st.text_input("谷段时段（起-止，逗号分隔）", value="23-24,0-7")
        try:
            peak_hours = parse_hour_ranges(peak_hours_text)
            valley_hours = parse_hour_ranges(valley_hours_text)
            st.caption("其余小时为平段；时段需满足 0 ≤ 起 < 止 ≤ 24，且峰谷不重叠。")
        except ValueError as exc:
            st.error(f"时段格式错误：{exc}")
            peak_hours, valley_hours = ((10, 12), (18, 21)), ((23, 24), (0, 7))
    else:
        flat_price = st.number_input("平电价 (元/kWh)", 0.0, 5.0, 0.65, 0.05)
        peak_price, valley_price = flat_price, flat_price
        feed_in = st.number_input("上网电价 (元/kWh)", 0.0, 5.0, 0.35, 0.05)
        peak_hours, valley_hours = (), ()
    demand_rate = st.number_input(
        "需量电费 (元/kW·月，0=不计)", 0.0, 100.0, 0.0, 1.0
    )
    st.caption(
        "需量电费按自然月峰值购电功率计费（有日历时间戳时）；规则策略启用月度削峰（目标 85% 负荷峰值），"
        "LP / 联合 LP / 全年 MILP 含月度峰值变量；默认 0，不计入基准与优化电费。"
    )

    if tariff_mode == "tou":
        strategy_label = st.radio(
            "储能运行策略", ["峰谷套利", "自发自用优先"], horizontal=True
        )
        strategy = "tou" if strategy_label == "峰谷套利" else "self_consumption"
    else:
        st.info("平价电价无峰谷价差，按「自发自用优先」策略运行。")
        strategy_label = "自发自用优先"
        strategy = "self_consumption"

    if load_kind == "residential":
        def_pv, def_pv_step, def_batt, def_batt_step = 10.0, 1.0, 40.0, 5.0
    elif load_kind == "konstanz_real":
        def_pv, def_pv_step, def_batt, def_batt_step = 6.0, 0.5, 20.0, 2.0
    else:
        def_pv, def_pv_step, def_batt, def_batt_step = 1200.0, 100.0, 3000.0, 300.0

    with st.expander("3. 容量搜索范围", expanded=False):
        max_pv = st.number_input(
            "光伏搜索上限 (kW)", min_value=1.0, value=def_pv,
            step=def_pv_step, key=f"maxpv_{load_kind}",
        )
        pv_step = st.number_input(
            "光伏步长 (kW)", min_value=0.1, value=def_pv_step,
            step=max(def_pv_step, 0.5), key=f"pvstep_{load_kind}",
        )
        max_batt = st.number_input(
            "储能搜索上限 (kWh)", min_value=0.0, value=def_batt,
            step=def_batt_step, key=f"maxbatt_{load_kind}",
        )
        batt_step = st.number_input(
            "储能步长 (kWh)", min_value=0.1, value=def_batt_step,
            step=max(def_batt_step, 0.5), key=f"battstep_{load_kind}",
        )
        st.caption("默认上限对应可用屋顶/并网容量约束；步长越小越精细，计算也越慢。")

    with st.expander("4. 技术与财务假设", expanded=False):
        pv_cost = st.number_input("光伏单价 (元/W)", 0.5, 10.0, 3.2, 0.1, format="%.2f")
        batt_cost = st.number_input("储能单价 (元/Wh)", 0.1, 5.0, 1.0, 0.1, format="%.2f")
        st.caption("3.2 元/W = 3200 元/kW；1.0 元/Wh = 1000 元/kWh")
        discount = st.number_input("折现率 (%)", 0.0, 30.0, 6.0, 0.5)
        lifetime = st.number_input("运营期 (年)", 1, 40, 25, 1)
        om_rate = st.number_input("年运维费率 (% 初始投资)", 0.0, 10.0, 1.5, 0.1)
        deg = st.number_input("光伏年衰减 (%)", 0.0, 5.0, 0.5, 0.1)
        battery_deg = st.number_input("电池年容量衰减 (%)", 0.0, 20.0, 2.0, 0.5)
        repl_year = st.number_input("电池更换年份（0=不更换）", 0, 40, 12, 1)
        repl_ratio = st.number_input("电池更换成本比例 (%)", 0.0, 100.0, 50.0, 5.0)
        cycle_life = st.number_input("电池循环寿命 (次，0=忽略)", 0, 20000, 6000, 500)
        eta = st.number_input("单程充/放电效率 (%)", 50.0, 100.0, 95.0, 0.5)
        c_rate = st.number_input("最大充放电倍率 (C)", 0.1, 4.0, 0.5, 0.1)
        soc_min = st.number_input("SOC 下限 (%)", 0.0, 50.0, 10.0, 1.0)
        soc_max = st.number_input("SOC 上限 (%)", 50.0, 100.0, 95.0, 1.0)
        pr = st.number_input("系统效率 PR（不含温度修正）", 0.3, 1.0, 0.82, 0.01)

    st.divider()
    st.caption("辐照/温度：NASA POWER 2023 逐时数据（LST）。负荷：合成示例，仅用于演示。")

params = {
    "city": city,
    "load_kind": load_kind,
    "peak_kw": float(peak_kw),
    "load_csv": load_bytes,
    "tilt_deg": float(tilt_deg),
    "azimuth_deg": float(azimuth_deg),
    "albedo": float(albedo),
    "tariff_mode": tariff_mode,
    "flat_price": float(flat_price),
    "peak_price": float(peak_price),
    "valley_price": float(valley_price),
    "feed_in": float(feed_in),
    "demand_rate": float(demand_rate),
    "peak_hours": peak_hours,
    "valley_hours": valley_hours,
    "strategy": strategy,
    "max_pv": float(max_pv),
    "pv_step": float(pv_step),
    "max_batt": float(max_batt),
    "batt_step": float(batt_step),
    "pv_unit_cost": float(pv_cost * 1000.0),
    "batt_unit_cost": float(batt_cost * 1000.0),
    "pr": float(pr),
    "eta": float(eta / 100.0),
    "c_rate": float(c_rate),
    "soc_min": float(soc_min / 100.0),
    "soc_max": float(soc_max / 100.0),
    "discount": float(discount / 100.0),
    "lifetime": int(lifetime),
    "om_rate": float(om_rate / 100.0),
    "deg": float(deg / 100.0),
    "battery_deg": float(battery_deg / 100.0),
    "repl_year": int(repl_year),
    "repl_ratio": float(repl_ratio / 100.0),
    "cycle_life": int(cycle_life),
}

# ---------------------------------------------------------------------------
# Header & computation
# ---------------------------------------------------------------------------
st.title("☀️ 光储容量配置与 NPV 测算平台")
st.caption(
    "逐时能量平衡仿真 · 光伏/储能容量网格寻优 · 全生命周期 NPV / LCOE / IRR · 参数敏感性分析"
)

try:
    with st.spinner("正在逐时仿真并搜索最优容量…"):
        bundle = compute_bundle(params)
except Exception as exc:  # noqa: BLE001 - show validation errors instead of a traceback
    st.error(f"测算失败：{exc}")
    st.stop()

scenario = bundle["scenario"]
res = bundle["result"]
best = res.best
s = best.summary
fin = res.finance
opt = res.optimization
n_candidates = len(opt.candidates)

binding_pv = abs(best.pv_kw - max_pv) < 1e-6
binding_batt = abs(best.battery_kwh - max_batt) < 1e-6

st.markdown(
    f"""
    <div class="hero">
      <div class="hero-title">推荐方案 · {scenario.name} · {strategy_label}</div>
      <div class="hero-body">
        配置 <b>{best.pv_kw:,.0f} kW 光伏 + {best.battery_kwh:,.0f} kWh 储能</b>：
        初始投资 <b>{wan(best.capex):,.1f} 万元</b>，{lifetime} 年 NPV <b>{wan(best.npv):,.1f} 万元</b>，
        LCOE <b>{opt_fmt(best.lcoe, "{:.3f}")} 元/kWh</b>，
        静态回收期 <b>{opt_fmt(best.payback_simple, "{:.2f}")} 年</b>，
        自发自用率 <b>{best.self_consumption_rate * 100:.1f}%</b>。
      </div>
    </div>
    """,
    unsafe_allow_html=True,
)

if binding_pv or binding_batt:
    notes = []
    if binding_pv:
        notes.append(f"光伏容量达到搜索上限 {max_pv:,.0f} kW")
    if binding_batt:
        notes.append(f"储能容量达到搜索上限 {max_batt:,.0f} kWh")
    st.caption(
        "⚠️ " + "；".join(notes) + " —— 最优解受容量上限约束，可调高上限或缩小步长继续测算。"
    )

m1, m2, m3, m4, m5, m6 = st.columns(6)
m1.metric("最优光伏容量", f"{best.pv_kw:,.0f} kW")
m2.metric("最优储能容量", f"{best.battery_kwh:,.0f} kWh")
m3.metric("全周期 NPV", f"{wan(best.npv):,.1f} 万元")
m4.metric("内部收益率 IRR", opt_fmt(best.irr, "{:.1%}"))
m5.metric("度电成本 LCOE", f"{opt_fmt(best.lcoe, '{:.3f}')} 元/kWh")
m6.metric("静态回收期", f"{opt_fmt(best.payback_simple, '{:.2f}')} 年")

tab_overview, tab_opt, tab_dispatch, tab_sens, tab_method = st.tabs(
    ["📊 方案总览", "🗺️ 容量寻优", "⏱️ 逐时运行", "🎯 敏感性分析", "📐 方法与数据"]
)

# ---------------------------------------------------------------------------
# Tab 1: overview
# ---------------------------------------------------------------------------
with tab_overview:
    col_left, col_right = st.columns([1.15, 1.0])

    with col_left:
        cf = pd.DataFrame(fin.cashflows)
        fig_cf = make_subplots(specs=[[{"secondary_y": True}]])
        fig_cf.add_trace(
            go.Bar(
                x=cf["year"],
                y=cf["net_cf"] / 1e4,
                name="年度净现金流",
                marker_color=BATTERY,
                hovertemplate="第 %{x} 年<br>净现金流 %{y:,.1f} 万元<extra></extra>",
            ),
            secondary_y=False,
        )
        fig_cf.add_trace(
            go.Scatter(
                x=cf["year"],
                y=cf["cumulative_discounted_cf"] / 1e4,
                name="累计折现现金流",
                mode="lines",
                line=dict(color=SOLAR, width=3),
                hovertemplate="第 %{x} 年<br>累计折现 %{y:,.1f} 万元<extra></extra>",
            ),
            secondary_y=True,
        )
        fig_cf.add_hline(y=0, line_dash="dot", line_color=GRID_LIGHT)
        fig_cf.update_layout(
            title="全生命周期现金流（万元）",
            template="plotly_white",
            height=370,
            margin=dict(l=10, r=40, t=52, b=10),
            font=dict(family=FONT),
            legend=dict(orientation="h", y=-0.2),
        )
        fig_cf.update_xaxes(title_text="运营年份")
        fig_cf.update_yaxes(title_text="年度净现金流 (万元)", secondary_y=False)
        fig_cf.update_yaxes(title_text="累计折现现金流 (万元)", secondary_y=True)
        st.plotly_chart(fig_cf, width="stretch", config={"displayModeBar": False})

    with col_right:
        fig_pie = make_subplots(
            rows=1,
            cols=2,
            specs=[[{"type": "domain"}, {"type": "domain"}]],
            subplot_titles=("光伏电量去向", "负荷电量来源"),
        )
        pv_parts = [
            ("直供负荷", s.pv_to_load_kwh, SOLAR),
            ("充入储能", s.pv_to_battery_kwh, BATTERY),
            ("上网", s.pv_export_kwh, GRID_LIGHT),
            ("弃光", s.pv_curtail_kwh, "#CBD5E1"),
        ]
        pv_parts = [p for p in pv_parts if p[1] > 1e-9]
        if not pv_parts:
            pv_parts = [("无光伏电量", 1.0, "#E2E8F0")]
        fig_pie.add_trace(
            go.Pie(
                labels=[p[0] for p in pv_parts],
                values=[p[1] for p in pv_parts],
                hole=0.55,
                sort=False,
                marker=dict(colors=[p[2] for p in pv_parts]),
                textinfo="percent",
                hovertemplate="%{label}<br>%{value:,.0f} kWh（%{percent}）<extra></extra>",
            ),
            row=1,
            col=1,
        )
        load_parts = [
            ("光伏直供", s.pv_to_load_kwh, SOLAR),
            ("储能放电", s.battery_to_load_kwh, BATTERY),
            ("电网购电", s.grid_to_load_kwh, GRID),
        ]
        load_parts = [p for p in load_parts if p[1] > 1e-9]
        fig_pie.add_trace(
            go.Pie(
                labels=[p[0] for p in load_parts],
                values=[p[1] for p in load_parts],
                hole=0.55,
                sort=False,
                marker=dict(colors=[p[2] for p in load_parts]),
                textinfo="percent",
                hovertemplate="%{label}<br>%{value:,.0f} kWh（%{percent}）<extra></extra>",
            ),
            row=1,
            col=2,
        )
        fig_pie.update_layout(
            template="plotly_white",
            height=370,
            margin=dict(l=10, r=10, t=52, b=10),
            font=dict(family=FONT),
            legend=dict(orientation="h", y=-0.12),
        )
        st.plotly_chart(fig_pie, width="stretch", config={"displayModeBar": False})

    col_a, col_b = st.columns(2)
    with col_a:
        st.markdown("##### 关键指标")
        metrics_df = pd.DataFrame(
            [
                ("初始投资", f"{wan(best.capex):,.1f} 万元"),
                ("首年节省电费", f"{wan(best.annual_savings):,.1f} 万元"),
                ("首年运维费", f"{wan(fin.year1_opex):,.1f} 万元"),
                ("基准年电费", f"{wan(s.baseline_cost):,.1f} 万元"),
                ("优化后年电费", f"{wan(s.optimized_cost):,.1f} 万元"),
                (
                    "电池更换年份（有效）",
                    f"第 {fin.replacement_year} 年（{wan(fin.replacement_cost):,.1f} 万元）"
                    if fin.replacement_year > 0
                    else "不更换",
                ),
                ("电池等效循环", f"{best.battery_cycles:,.0f} 次/年"),
                ("光伏年发电量", f"{s.pv_generation_kwh / 1e3:,.0f} MWh"),
                ("光伏上网电量", f"{s.pv_export_kwh / 1e3:,.0f} MWh"),
                ("电网购电量", f"{s.grid_import_kwh / 1e3:,.0f} MWh"),
                ("自发自用率", f"{best.self_consumption_rate * 100:.1f}%"),
                ("自给率（光伏+储能供负荷）", f"{best.self_sufficiency_rate * 100:.1f}%"),
                ("折现回收期", f"{opt_fmt(best.payback_discounted, '{:.2f}')} 年"),
            ],
            columns=["指标", "数值"],
        )
        st.dataframe(metrics_df, hide_index=True, width="stretch")

    with col_b:
        st.markdown("##### 首年电量平衡")
        balance_df = pd.DataFrame(
            [
                ("光伏发电", s.pv_generation_kwh),
                ("其中：直供负荷", s.pv_to_load_kwh),
                ("其中：充入储能", s.pv_to_battery_kwh),
                ("其中：上网", s.pv_export_kwh),
                ("负荷需求", s.load_kwh),
                ("其中：光伏直供", s.pv_to_load_kwh),
                ("其中：储能放电", s.battery_to_load_kwh),
                ("其中：电网购电", s.grid_to_load_kwh),
                ("储能充电（含电网谷段充电）", s.battery_charge_kwh),
            ],
            columns=["项目", "电量 (kWh)"],
        )
        balance_df["电量 (MWh)"] = (balance_df["电量 (kWh)"] / 1e3).round(1)
        balance_df["电量 (kWh)"] = balance_df["电量 (kWh)"].round(0)
        st.dataframe(
            balance_df[["项目", "电量 (MWh)", "电量 (kWh)"]],
            hide_index=True,
            width="stretch",
        )
        st.caption(
            "电量平衡校验：发电 = 直供 + 充储 + 上网 + 弃光；负荷 = 光伏直供 + 储能放电 + 电网供电。"
        )

    with st.expander("查看年度现金流明细"):
        cf_show = cf.copy()
        for col in ["savings", "opex", "replacement", "net_cf", "cumulative_cf",
                    "discounted_cf", "cumulative_discounted_cf"]:
            cf_show[col] = (cf_show[col] / 1e4).round(1)
        cf_show.columns = [
            "年份", "节省电费(万元)", "运维费(万元)", "电池更换(万元)", "净现金流(万元)",
            "累计净现金流(万元)", "折现净现金流(万元)", "累计折现现金流(万元)",
        ]
        st.dataframe(cf_show, hide_index=True, width="stretch")

    if res.lp_dispatch is not None and res.lp_finance is not None:
        lp_s = res.lp_dispatch.summary
        lp_f = res.lp_finance
        gap_savings = lp_f.annual_savings - best.annual_savings
        gap_pct = (gap_savings / best.annual_savings * 100.0) if best.annual_savings > 0 else 0.0
        with st.expander(
            "🔎 调度策略对照：规则启发式 vs 线性规划最优（完美预见上界）", expanded=True
        ):
            c1, c2, c3 = st.columns(3)
            c1.metric(
                "LP 首年节省电费",
                f"{wan(lp_f.annual_savings):,.1f} 万元",
                delta=f"{gap_savings / 1e4:+,.1f} 万元（{gap_pct:+.1f}%）",
            )
            c2.metric(
                "LP 全周期 NPV",
                f"{wan(lp_f.npv):,.1f} 万元",
                delta=f"{(lp_f.npv - best.npv) / 1e4:+,.1f} 万元",
            )
            c3.metric(
                "LP 电池循环",
                f"{lp_s.battery_cycles:,.0f} 次/年",
                delta=f"{lp_s.battery_cycles - best.battery_cycles:+,.0f} 次",
            )
            lp_df = pd.DataFrame(
                [
                    ("首年节省电费 (万元)", round(wan(best.annual_savings), 1),
                     round(wan(lp_f.annual_savings), 1), round(wan(gap_savings), 1)),
                    ("全周期 NPV (万元)", round(wan(best.npv), 1),
                     round(wan(lp_f.npv), 1), round(wan(lp_f.npv - best.npv), 1)),
                    ("电池等效循环 (次/年)", round(best.battery_cycles, 0),
                     round(lp_s.battery_cycles, 0), round(lp_s.battery_cycles - best.battery_cycles, 0)),
                    ("电网购电量 (MWh)", round(s.grid_import_kwh / 1e3, 0),
                     round(lp_s.grid_import_kwh / 1e3, 0),
                     round((lp_s.grid_import_kwh - s.grid_import_kwh) / 1e3, 0)),
                    ("光伏上网电量 (MWh)", round(s.pv_export_kwh / 1e3, 0),
                     round(lp_s.pv_export_kwh / 1e3, 0),
                     round((lp_s.pv_export_kwh - s.pv_export_kwh) / 1e3, 0)),
                    ("自发自用率 (%)", round(best.self_consumption_rate * 100, 1),
                     round(lp_s.self_consumption_rate * 100, 1),
                     round((lp_s.self_consumption_rate - best.self_consumption_rate) * 100, 1)),
                    ("自给率 (%)", round(best.self_sufficiency_rate * 100, 1),
                     round(lp_s.self_sufficiency_rate * 100, 1),
                     round((lp_s.self_sufficiency_rate - best.self_sufficiency_rate) * 100, 1)),
                ],
                columns=["指标", "规则策略（当前）", "线性规划最优", "差异（LP − 规则）"],
            )
            st.dataframe(lp_df, hide_index=True, width="stretch")
            st.caption(
                "线性规划为固定最优容量下的完美预见调度上界（期末储能 ≥ 期初储能），"
                "用于衡量规则启发式策略的改进空间，不代表可直接实现的收益。"
            )
            if res.mpc_dispatch is not None and res.mpc_finance is not None:
                mps = res.mpc_dispatch.summary
                mpf = res.mpc_finance
                st.caption(
                    f"**日前滚动 MPC**：首年节省 {wan(mpf.annual_savings):,.1f} 万元"
                    f"（较规则 {wan(mpf.annual_savings - best.annual_savings):+,.1f} 万元），"
                    f"NPV {wan(mpf.npv):,.1f} 万元，循环 {mps.battery_cycles:,.0f} 次/年；"
                    "每日 24h 日前预测 LP 滚动、日末储能 ≥ 日初，是可实现的预测调度基准。"
                )

    if res.year_by_year is not None:
        yby = res.year_by_year
        with st.expander("🧪 逐年退化仿真校核（最优方案，8,760h × 全运营期）", expanded=False):
            c1, c2, c3 = st.columns(3)
            c1.metric("近似口径 NPV", f"{wan(fin.npv):,.1f} 万元")
            c2.metric("逐年仿真 NPV", f"{wan(yby.npv):,.1f} 万元")
            c3.metric("差异（逐年 − 近似）", f"{(yby.npv - fin.npv) / 1e4:+,.1f} 万元")
            st.caption(
                "逐年校核按光伏年衰减与电池容量年衰减逐年重跑 8,760 小时仿真（电池更换后容量重启）；"
                "主财务模型仍采用首年结果 × 衰减系数的近似口径。"
            )

    if res.battery_health is not None:
        bh = res.battery_health
        with st.expander("🔋 雨流计数电池健康校核（DoD 循环寿命 + 日历寿命）", expanded=False):
            b1, b2, b3, b4 = st.columns(4)
            b1.metric("年雨流循环", f"{bh.rainflow_cycles:,.0f} 次")
            b2.metric("最大 DoD", f"{bh.max_dod * 100:.0f}%")
            b3.metric("平均 DoD", f"{bh.mean_dod * 100:.0f}%")
            b4.metric("综合 EOL", f"{opt_fmt(bh.eol_years, '{:.1f}')} 年")
            c1, c2, c3 = st.columns(3)
            c1.metric("循环寿命", f"{opt_fmt(bh.cycle_life_years, '{:.1f}')} 年")
            c2.metric("日历寿命", f"{opt_fmt(bh.calendar_life_years, '{:.0f}')} 年")
            c3.metric("主模型更换年份", f"第 {bh.model_replacement_year} 年")
            hist_df = pd.DataFrame(bh.dod_histogram)
            hist_df["DoD 区间"] = hist_df.apply(
                lambda r: f"{r['dod_low'] * 100:.0f}%–{r['dod_high'] * 100:.0f}%", axis=1
            )
            fig_bh = go.Figure(
                go.Bar(
                    x=hist_df["DoD 区间"], y=hist_df["cycles"], marker_color=BATTERY,
                    hovertemplate="DoD %{x}<br>循环 %{y:.0f} 次<extra></extra>",
                )
            )
            fig_bh.update_layout(
                template="plotly_white", height=260,
                margin=dict(l=10, r=10, t=30, b=10), font=dict(family=FONT),
                xaxis_title="DoD 区间（占可用 SOC 窗口）", yaxis_title="年循环次数",
            )
            st.plotly_chart(fig_bh, width="stretch", config={"displayModeBar": False})
            st.caption(
                "雨流计数（ASTM E1049）+ DoD 循环寿命 N(DoD)=N_full×(1/DoD)^k + 线性损伤累积 + 日历寿命；"
                "主财务模型仍采用等效满循环近似口径。"
            )

    st.markdown("##### 导出结果")
    e1, e2, e3 = st.columns(3)
    e1.download_button(
        "⬇️ 下载 Excel 结果工作簿（多表）",
        data=bundle["excel_bytes"],
        file_name="pv_storage_results.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        key="dl_excel",
        width="stretch",
    )
    e2.download_button(
        "⬇️ 下载 Markdown 分析报告",
        data=bundle["report_md"].encode("utf-8"),
        file_name="pv_storage_report.md",
        mime="text/markdown",
        key="dl_report",
        width="stretch",
    )
    e3.download_button(
        "⬇️ 下载年度现金流 CSV",
        data=cf.to_csv(index=False).encode("utf-8-sig"),
        file_name="cashflows.csv",
        mime="text/csv",
        key="dl_cashflow",
        width="stretch",
    )

# ---------------------------------------------------------------------------
# Tab 2: capacity optimization
# ---------------------------------------------------------------------------
with tab_opt:
    z = np.array(opt.npv_matrix) / 1e4
    fig_heat = go.Figure()
    fig_heat.add_trace(
        go.Heatmap(
            x=opt.pv_grid,
            y=opt.battery_grid,
            z=z,
            colorscale="Viridis",
            colorbar=dict(title="NPV (万元)"),
            hovertemplate="光伏 %{x:,.0f} kW<br>储能 %{y:,.0f} kWh<br>NPV %{z:,.1f} 万元<extra></extra>",
        )
    )
    fig_heat.add_trace(
        go.Scatter(
            x=[best.pv_kw],
            y=[best.battery_kwh],
            mode="markers+text",
            marker=dict(symbol="star", size=20, color=SOLAR, line=dict(color="white", width=1.5)),
            text=["最优"],
            textposition="top center",
            textfont=dict(color=SOLAR_DARK, size=13, family=FONT),
            name="最优方案",
            hovertemplate="最优方案<br>光伏 %{x:,.0f} kW<br>储能 %{y:,.0f} kWh<extra></extra>",
        )
    )
    fig_heat.update_layout(
        title="NPV 随光伏 / 储能容量变化（万元）",
        template="plotly_white",
        height=480,
        margin=dict(l=10, r=10, t=56, b=10),
        font=dict(family=FONT),
        xaxis_title="光伏容量 (kW)",
        yaxis_title="储能容量 (kWh)",
        legend=dict(orientation="h", y=-0.16),
    )
    st.plotly_chart(fig_heat, width="stretch", config={"displayModeBar": False})
    st.caption(
        f"在 {len(opt.pv_grid)} × {len(opt.battery_grid)} = {n_candidates} 个候选方案中穷举搜索，"
        f"目标为 NPV 最大；每个方案均执行完整 {scenario.n_hours:,} 小时能量平衡。"
        f"当前步长：光伏 {pv_step:g} kW、储能 {batt_step:g} kWh。"
    )

    if res.milp_sizing is not None:
        ms = res.milp_sizing
        with st.expander("🧮 典型日聚类 + 离散容量 MILP 选型（全年 8,760h 校核）", expanded=False):
            m1_, m2_, m3_ = st.columns(3)
            m1_.metric("MILP 选型容量", f"{ms.pv_kw:g} kW / {ms.battery_kwh:g} kWh")
            m2_.metric("MILP 全年规则校核 NPV", f"{wan(ms.milp_candidate.npv):,.1f} 万元")
            m3_.metric("全年邻域校核最优 NPV", f"{wan(ms.refined.npv):,.1f} 万元")
            milp_rows = [
                ("网格搜索 + 规则策略（最优）", best.pv_kw, best.battery_kwh,
                 round(wan(best.npv), 1), opt_fmt(None if best.irr is None else best.irr * 100, "{:.2f}"),
                 opt_fmt(best.lcoe, ".3f"), round(best.battery_cycles, 0)),
                ("典型日 MILP 选型", ms.milp_candidate.pv_kw, ms.milp_candidate.battery_kwh,
                 round(wan(ms.milp_candidate.npv), 1),
                 opt_fmt(None if ms.milp_candidate.irr is None else ms.milp_candidate.irr * 100, "{:.2f}"),
                 opt_fmt(ms.milp_candidate.lcoe, ".3f"), round(ms.milp_candidate.battery_cycles, 0)),
                ("MILP + 全年邻域校核", ms.refined.pv_kw, ms.refined.battery_kwh,
                 round(wan(ms.refined.npv), 1),
                 opt_fmt(None if ms.refined.irr is None else ms.refined.irr * 100, "{:.2f}"),
                 opt_fmt(ms.refined.lcoe, ".3f"), round(ms.refined.battery_cycles, 0)),
            ]
            st.dataframe(
                pd.DataFrame(milp_rows, columns=["方案", "光伏 (kW)", "储能 (kWh)", "NPV (万元)",
                                                 "IRR (%)", "LCOE (元/kWh)", "电池循环 (次/年)"]),
                hide_index=True, width="stretch",
            )
            st.caption(
                f"k-means++ 将全年聚类为 {ms.n_clusters} 个典型日，MILP 在离散步长（光伏 {ms.pv_step_kw:g} kW / "
                f"储能 {ms.battery_step_kwh:g} kWh）上联合优化容量与调度；最终方案在全年 8,760 小时规则策略下校核。"
            )

    st.markdown("##### 联合容量-调度 LP 优化（连续容量 + 完美预见调度，理论上界）")
    st.caption(
        "在连续容量空间联合优化光伏/储能容量与逐时调度（约 20–30 秒，HiGHS 内点法）；"
        "作为理论上界，不代表可直接实现的收益。"
    )
    sig = _params_signature(params)
    if st.button("▶️ 运行联合 LP 优化（约 20–30 秒）", key="btn_joint_lp"):
        with st.spinner("正在求解联合 LP…"):
            st.session_state["joint_bundle"] = compute_joint_lp(params)
    jb = st.session_state.get("joint_bundle")
    if jb is not None and jb.get("signature") == sig:
        jl = jb["joint"]
        j1, j2, j3, j4 = st.columns(4)
        j1.metric("联合 LP 光伏", f"{jl.pv_kw:,.1f} kW")
        j2.metric("联合 LP 储能", f"{jl.battery_kwh:,.1f} kWh")
        j3.metric("联合 LP NPV", f"{wan(jl.finance.npv):,.1f} 万元")
        j4.metric("NPV 提升 vs 当前", f"{wan(jl.finance.npv - best.npv):+,.1f} 万元")
        joint_rows = [
            ("网格搜索 + 规则策略（当前）", best.pv_kw, best.battery_kwh,
             round(wan(best.annual_savings), 1), round(wan(best.npv), 1),
             opt_fmt(None if best.irr is None else best.irr * 100, "{:.2f}"),
             opt_fmt(best.lcoe, ".3f"), round(best.battery_cycles, 0)),
        ]
        if res.lp_finance is not None and res.lp_dispatch is not None:
            lps = res.lp_dispatch.summary
            joint_rows.append(
                ("同容量 + LP 最优调度", best.pv_kw, best.battery_kwh,
                 round(wan(res.lp_finance.annual_savings), 1), round(wan(res.lp_finance.npv), 1),
                 opt_fmt(None if res.lp_finance.irr is None else res.lp_finance.irr * 100, "{:.2f}"),
                 opt_fmt(res.lp_finance.lcoe, ".3f"), round(lps.battery_cycles, 0))
            )
        joint_rows.append(
            ("联合 LP（连续容量 + 最优调度）", round(jl.pv_kw, 1), round(jl.battery_kwh, 1),
             round(wan(jl.summary.annual_savings), 1), round(wan(jl.finance.npv), 1),
             opt_fmt(None if jl.finance.irr is None else jl.finance.irr * 100, "{:.2f}"),
             opt_fmt(jl.finance.lcoe, ".3f"), round(jl.summary.battery_cycles, 0))
        )
        joint_df = pd.DataFrame(
            joint_rows,
            columns=["方案", "光伏 (kW)", "储能 (kWh)", "首年节省电费 (万元)", "NPV (万元)",
                     "IRR (%)", "LCOE (元/kWh)", "电池循环 (次/年)"],
        )
        st.dataframe(joint_df, hide_index=True, width="stretch")
        st.caption(
            "联合 LP 同时优化连续容量与逐时调度（完美预见），是理论上界；"
            "它不等于网格离散容量 + 规则策略可实现的结果。"
        )
    else:
        st.info(
            "点击上方按钮可求解联合 LP 上界（约 20–30 秒）；"
            "当前表格与热力图基于网格搜索 + 规则策略。"
        )

    st.markdown("##### 全年 8,760h 离散容量 MILP（离散容量 + 最优调度联合优化）")
    st.caption(
        "在完整 8,760 小时上同时优化离散容量（步长同侧栏）与逐时调度（HiGHS MILP，约 40 秒）；"
        "容量满足设备离散步长，调度仍为完美预见基准，可用于检验典型日 MILP 的近似误差。"
    )
    if st.button("▶️ 运行全年 MILP 联合优化（约 40 秒）", key="btn_full_milp"):
        with st.spinner("正在求解全年 MILP（8,760 小时 × 离散容量）…"):
            st.session_state["full_milp_bundle"] = compute_full_year_milp(params)
    fmb = st.session_state.get("full_milp_bundle")
    if fmb is not None and fmb.get("signature") == sig:
        fm = fmb["milp"]
        f1, f2, f3, f4 = st.columns(4)
        f1.metric("全年 MILP 光伏", f"{fm.pv_kw:,.0f} kW")
        f2.metric("全年 MILP 储能", f"{fm.battery_kwh:,.0f} kWh")
        f3.metric("全年 MILP NPV", f"{wan(fm.finance.npv):,.1f} 万元")
        f4.metric("求解耗时", f"{fm.solve_seconds:.0f} 秒")
        fm_rows = [
            ("网格搜索 + 规则策略（当前）", best.pv_kw, best.battery_kwh,
             round(wan(best.annual_savings), 1), round(wan(best.npv), 1),
             opt_fmt(None if best.irr is None else best.irr * 100, "{:.2f}"),
             opt_fmt(best.lcoe, ".3f"), round(best.battery_cycles, 0)),
            ("全年 MILP（离散容量 + 最优调度）", round(fm.pv_kw, 1), round(fm.battery_kwh, 1),
             round(wan(fm.summary.annual_savings), 1), round(wan(fm.finance.npv), 1),
             opt_fmt(None if fm.finance.irr is None else fm.finance.irr * 100, "{:.2f}"),
             opt_fmt(fm.finance.lcoe, ".3f"), round(fm.summary.battery_cycles, 0)),
        ]
        st.dataframe(
            pd.DataFrame(fm_rows, columns=["方案", "光伏 (kW)", "储能 (kWh)", "首年节省电费 (万元)",
                                            "NPV (万元)", "IRR (%)", "LCOE (元/kWh)", "电池循环 (次/年)"]),
            hide_index=True, width="stretch",
        )
        st.caption(
            "全年 MILP 同时优化离散容量与 8,760 小时逐时调度（完美预见），"
            "是离散容量下的调度最优基准；它仍不等于规则策略可实现的收益。"
        )
    else:
        st.info("点击上方按钮可求解全年离散容量 MILP（约 40 秒）；典型日 MILP 结果见上方展开面板。")

    cand_df = pd.DataFrame(
        [
            {
                "光伏 (kW)": c.pv_kw,
                "储能 (kWh)": c.battery_kwh,
                "NPV (万元)": round(c.npv / 1e4, 1),
                "IRR (%)": None if c.irr is None else round(c.irr * 100, 1),
                "LCOE (元/kWh)": None if c.lcoe is None else round(c.lcoe, 3),
                "静态回收期 (年)": None if c.payback_simple is None else round(c.payback_simple, 2),
                "初始投资 (万元)": round(c.capex / 1e4, 1),
                "自发自用率 (%)": round(c.self_consumption_rate * 100, 1),
                "自给率 (%)": round(c.self_sufficiency_rate * 100, 1),
            }
            for c in opt.candidates
        ]
    ).sort_values("NPV (万元)", ascending=False)

    st.markdown("##### 候选方案排名（按 NPV 降序，前 15 名）")
    st.dataframe(cand_df.head(15), hide_index=True, width="stretch")
    st.download_button(
        "⬇️ 下载全部候选方案 CSV",
        data=cand_df.to_csv(index=False).encode("utf-8-sig"),
        file_name="candidates.csv",
        mime="text/csv",
        key="dl_candidates",
    )

# ---------------------------------------------------------------------------
# Tab 3: hourly dispatch
# ---------------------------------------------------------------------------
with tab_dispatch:
    series = res.dispatch.series
    ts = pd.to_datetime(pd.Series(scenario.timestamps))
    dates = ts.dt.date.unique()
    preferred = ["2023-01-15", "2023-04-15", "2023-07-15", "2023-10-15"]
    date_set = set(dates)
    options = [d for d in preferred if pd.Timestamp(d).date() in date_set]
    if not options:
        picks = [0, len(dates) // 4, len(dates) // 2, 3 * len(dates) // 4]
        options = []
        for i in picks:
            val = str(dates[i])
            if val not in options:
                options.append(val)
    sel = st.selectbox("选择典型日", options, index=min(2, len(options) - 1))
    mask = (ts.dt.date == pd.Timestamp(sel).date()).to_numpy()
    idx = np.where(mask)[0]
    if len(idx) >= 24:
        sl = slice(idx[0], idx[0] + 24)
    else:
        sl = slice(0, 24)

    hours = list(range(24))
    fig_day = make_subplots(specs=[[{"secondary_y": True}]])
    fig_day.add_trace(
        go.Bar(x=hours, y=series["grid_to_load_kw"][sl], name="电网供电", marker_color=GRID_LIGHT),
        secondary_y=False,
    )
    fig_day.add_trace(
        go.Bar(x=hours, y=series["battery_to_load_kw"][sl], name="储能放电", marker_color=BATTERY),
        secondary_y=False,
    )
    fig_day.add_trace(
        go.Bar(x=hours, y=series["pv_to_load_kw"][sl], name="光伏直供", marker_color=SOLAR),
        secondary_y=False,
    )
    fig_day.add_trace(
        go.Bar(
            x=hours,
            y=series["pv_to_battery_kw"][sl] + series["grid_to_battery_kw"][sl],
            name="充入储能",
            marker_color=BATTERY_LIGHT,
        ),
        secondary_y=False,
    )
    fig_day.add_trace(
        go.Bar(x=hours, y=series["pv_export_kw"][sl], name="上网", marker_color="#CBD5E1"),
        secondary_y=False,
    )
    fig_day.add_trace(
        go.Scatter(
            x=hours, y=series["load_kw"][sl], name="负荷", mode="lines",
            line=dict(color=LOAD, width=2.5),
        ),
        secondary_y=False,
    )
    fig_day.add_trace(
        go.Scatter(
            x=hours, y=series["pv_kw"][sl], name="光伏出力", mode="lines",
            line=dict(color=SOLAR_DARK, width=2, dash="dot"),
        ),
        secondary_y=False,
    )
    if best.battery_kwh > 0:
        fig_day.add_trace(
            go.Scatter(
                x=hours, y=series["soc"][sl] * 100, name="SOC (%)", mode="lines",
                line=dict(color=BLUE, width=2.2),
            ),
            secondary_y=True,
        )
    fig_day.update_layout(
        title=f"{sel} 逐时功率平衡（{best.pv_kw:,.0f} kW 光伏 + {best.battery_kwh:,.0f} kWh 储能）",
        template="plotly_white",
        height=440,
        barmode="stack",
        hovermode="x unified",
        margin=dict(l=10, r=10, t=56, b=10),
        font=dict(family=FONT),
        legend=dict(orientation="h", y=-0.22),
    )
    fig_day.update_xaxes(title_text="小时", tickmode="array", tickvals=list(range(0, 24, 2)))
    fig_day.update_yaxes(title_text="功率 (kW)", secondary_y=False)
    fig_day.update_yaxes(title_text="SOC (%)", range=[0, 105], secondary_y=True)
    st.plotly_chart(fig_day, width="stretch", config={"displayModeBar": False})

    month = ts.dt.month.to_numpy()[: len(series["pv_kw"])]
    monthly = (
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
        .reset_index()
    )
    fig_month = go.Figure()
    for col, color in [
        ("光伏发电", SOLAR),
        ("负荷需求", LOAD),
        ("电网购电", GRID_LIGHT),
        ("储能放电", BATTERY),
    ]:
        fig_month.add_trace(
            go.Bar(x=monthly["month"], y=monthly[col], name=col, marker_color=color)
        )
    fig_month.update_layout(
        title="月度电量（MWh）",
        template="plotly_white",
        height=330,
        barmode="group",
        margin=dict(l=10, r=10, t=52, b=10),
        font=dict(family=FONT),
        legend=dict(orientation="h", y=-0.18),
        xaxis=dict(title="月份", tickmode="array", tickvals=list(range(1, 13))),
        yaxis=dict(title="电量 (MWh)"),
    )
    st.plotly_chart(fig_month, width="stretch", config={"displayModeBar": False})

    hourly_df = pd.DataFrame(
        {
            "timestamp": scenario.timestamps[: len(series["pv_kw"])],
            "pv_kw": series["pv_kw"],
            "load_kw": series["load_kw"],
            "pv_to_load_kw": series["pv_to_load_kw"],
            "pv_to_battery_kw": series["pv_to_battery_kw"],
            "battery_to_load_kw": series["battery_to_load_kw"],
            "grid_to_load_kw": series["grid_to_load_kw"],
            "grid_to_battery_kw": series["grid_to_battery_kw"],
            "pv_export_kw": series["pv_export_kw"],
            "grid_import_kw": series["grid_import_kw"],
            "soc": series["soc"],
            "price": series["price"],
        }
    )
    st.download_button(
        "⬇️ 下载全年逐时运行结果 CSV",
        data=hourly_df.to_csv(index=False).encode("utf-8-sig"),
        file_name="hourly_dispatch.csv",
        mime="text/csv",
        key="dl_hourly",
    )

# ---------------------------------------------------------------------------
# Tab 4: sensitivity
# ---------------------------------------------------------------------------
with tab_sens:
    base_row = res.sensitivity[0]
    param_rows = res.sensitivity[1:]
    by_param: dict[str, dict[float, object]] = {}
    for row in param_rows:
        by_param.setdefault(row.parameter, {})[round(row.change, 2)] = row
    impact = {p: max(abs(v.delta_npv) for v in d.values()) for p, d in by_param.items()}
    order = sorted(by_param, key=lambda p: impact[p])

    fig_tornado = go.Figure()
    fig_tornado.add_trace(
        go.Bar(
            y=order,
            x=[by_param[p][-0.2].delta_npv / 1e4 for p in order],
            orientation="h",
            name="参数 −20%",
            marker_color=RED,
            text=[f"{by_param[p][-0.2].delta_npv / 1e4:,.0f}" for p in order],
            textposition="outside",
            cliponaxis=False,
        )
    )
    fig_tornado.add_trace(
        go.Bar(
            y=order,
            x=[by_param[p][0.2].delta_npv / 1e4 for p in order],
            orientation="h",
            name="参数 +20%",
            marker_color=GREEN,
            text=[f"{by_param[p][0.2].delta_npv / 1e4:,.0f}" for p in order],
            textposition="outside",
            cliponaxis=False,
        )
    )
    fig_tornado.add_vline(x=0, line_color="#334155", line_width=1)
    fig_tornado.update_layout(
        title=f"参数 ±20% 对 NPV 的影响（基准 NPV {base_row.npv / 1e4:,.0f} 万元）",
        template="plotly_white",
        height=380,
        barmode="group",
        margin=dict(l=10, r=40, t=56, b=10),
        font=dict(family=FONT),
        xaxis_title="NPV 变化 (万元)",
        legend=dict(orientation="h", y=-0.22),
    )
    st.plotly_chart(fig_tornado, width="stretch", config={"displayModeBar": False})

    most = max(by_param, key=lambda p: impact[p])
    st.info(
        f"最敏感因素：**{most}**。该参数上下浮动 20% 时，NPV 最大变动约 "
        f"**{impact[most] / 1e4:,.0f} 万元**（基准 NPV {base_row.npv / 1e4:,.0f} 万元）。"
    )

    sens_table = pd.DataFrame(
        [
            {
                "参数": r.parameter,
                "变动": "基准" if r.change == 0 else f"{r.change * 100:+.0f}%",
                "NPV (万元)": round(r.npv / 1e4, 1),
                "NPV 变化 (万元)": round(r.delta_npv / 1e4, 1),
                "IRR (%)": None if r.irr is None else round(r.irr * 100, 1),
                "LCOE (元/kWh)": None if r.lcoe is None else round(r.lcoe, 3),
                "静态回收期 (年)": None if r.payback_simple is None else round(r.payback_simple, 2),
            }
            for r in res.sensitivity
        ]
    )
    st.dataframe(sens_table, hide_index=True, width="stretch")
    st.caption(
        "敏感性分析固定最优容量方案，仅扰动单一参数：电价（含上网电价）、光伏单价、储能单价、辐照强度各 ±20%。"
    )

    st.markdown("##### 蒙特卡洛不确定性分析（固定最优容量）")
    st.caption(
        "假设电价（σ=15%）、光伏单价（σ=10%）、储能单价（σ=10%）、辐照（σ=5%）独立正态波动"
        "（因子截断于合理区间），每次抽样重跑逐时仿真与财务模型。"
    )
    mc_sig = _params_signature(params)
    if st.button("▶️ 运行蒙特卡洛（300 次，约 10–15 秒）", key="btn_mc"):
        with st.spinner("正在运行蒙特卡洛…"):
            st.session_state["mc_bundle"] = compute_montecarlo(
                params, best.pv_kw, best.battery_kwh
            )
    mc_bundle = st.session_state.get("mc_bundle")
    if mc_bundle is not None and mc_bundle.get("signature") == mc_sig:
        mc = mc_bundle["mc"]
        k1, k2, k3, k4 = st.columns(4)
        k1.metric("NPV P5（保守）", f"{wan(mc.p5):,.1f} 万元")
        k2.metric("NPV P50（中位）", f"{wan(mc.p50):,.1f} 万元")
        k3.metric("NPV P95（乐观）", f"{wan(mc.p95):,.1f} 万元")
        k4.metric("P(NPV > 0)", f"{mc.prob_npv_positive * 100:.1f}%")
        fig_mc = go.Figure()
        fig_mc.add_trace(
            go.Histogram(
                x=mc.npvs / 1e4, nbinsx=30, marker_color=BATTERY, name="NPV 分布",
                hovertemplate="NPV %{x:.0f} 万元<br>频次 %{y}<extra></extra>",
            )
        )
        fig_mc.add_vline(
            x=wan(mc.base_npv), line_dash="dash", line_color=SOLAR,
            annotation_text=f"基准 NPV {wan(mc.base_npv):,.0f} 万元",
            annotation_position="top right",
        )
        fig_mc.update_layout(
            title=(
                f"蒙特卡洛 NPV 分布（{mc.n_samples} 次，均值 {wan(mc.mean):,.1f} 万元，"
                f"标准差 {wan(mc.std):,.1f} 万元）"
            ),
            template="plotly_white", height=360,
            margin=dict(l=10, r=10, t=56, b=10), font=dict(family=FONT),
            xaxis_title="NPV（万元）", yaxis_title="频次",
        )
        st.plotly_chart(fig_mc, width="stretch", config={"displayModeBar": False})
        st.caption(
            "蒙特卡洛假设参数独立波动，未刻画相关性；结果用于风险区间参考，不构成投资建议。"
        )
    else:
        st.info(
            "点击上方按钮运行蒙特卡洛（300 次，约 10–15 秒），"
            "输出 NPV 的 P5/P50/P95 与 P(NPV>0)。"
        )

    st.markdown("##### 稳健容量选型（Top 5 × 80 抽样，均值 / CVaR5）")
    st.caption(
        "对确定性 NPV 前 5 名候选使用共同随机数抽样（电价 σ15%、光伏/储能单价 σ10%、辐照 σ5%、负荷 σ5%），"
        "比较基准 NPV、均值、P5 与 CVaR5（最差 5% 结果的均值）。"
    )
    rob_sig = _params_signature(params)
    if st.button("▶️ 运行稳健选型（Top 5 × 80 抽样，约 10–15 秒）", key="btn_robust"):
        top = tuple(
            (c.pv_kw, c.battery_kwh)
            for c in sorted(opt.candidates, key=lambda c: (c.npv, -c.capex), reverse=True)[:5]
        )
        with st.spinner("正在运行稳健容量选型…"):
            st.session_state["robust_bundle"] = compute_robust(params, top)
    rb = st.session_state.get("robust_bundle")
    if rb is not None and rb.get("signature") == rob_sig:
        rs = rb["robust"]
        r1, r2, r3 = st.columns(3)
        r1.metric("确定性最优", f"{rs.deterministic.pv_kw:g} kW / {rs.deterministic.battery_kwh:g} kWh")
        r2.metric("均值最优", f"{rs.best_mean.pv_kw:g} kW / {rs.best_mean.battery_kwh:g} kWh")
        r3.metric("CVaR5 最优", f"{rs.best_cvar.pv_kw:g} kW / {rs.best_cvar.battery_kwh:g} kWh")
        rob_rows = []
        for r in rs.candidates:
            tag = []
            if r is rs.deterministic:
                tag.append("确定性最优")
            if r is rs.best_mean:
                tag.append("均值最优")
            if r is rs.best_cvar:
                tag.append("CVaR5 最优")
            rob_rows.append(
                {
                    "光伏 (kW)": r.pv_kw,
                    "储能 (kWh)": r.battery_kwh,
                    "基准 NPV (万元)": round(wan(r.base_npv), 1),
                    "均值 (万元)": round(wan(r.mean_npv), 1),
                    "标准差 (万元)": round(wan(r.std_npv), 1),
                    "P5 (万元)": round(wan(r.p5_npv), 1),
                    "P50 (万元)": round(wan(r.p50_npv), 1),
                    "P95 (万元)": round(wan(r.p95_npv), 1),
                    "CVaR5 (万元)": round(wan(r.cvar5_npv), 1),
                    "P(NPV>0)": f"{r.prob_positive * 100:.0f}%",
                    "标记": " / ".join(tag),
                }
            )
        st.dataframe(pd.DataFrame(rob_rows), hide_index=True, width="stretch")
        st.caption(
            "共同随机数（同一组抽样同时作用于全部候选）降低排序噪声；CVaR5 为最差 5% 结果均值。"
            "结果用于风险决策参考，不构成投资建议。"
        )
    else:
        st.info("点击上方按钮运行稳健容量选型（Top 5 × 80 抽样，约 10–15 秒）。")

    st.markdown("##### 全网格随机寻优（全部候选 × 40 场景，SAA / CVaR5）")
    st.caption(
        "对全部光伏 × 储能网格候选使用向量化批量仿真与共同随机数抽样（电价 σ15%、光伏/储能单价 σ10%、"
        "辐照 σ5%、负荷 σ5%，40 次），比较确定性、均值与 CVaR5 最优；当前仅支持需量电费为 0（能量型）。"
    )
    if params["demand_rate"] != 0:
        st.warning("全网格随机寻优当前仅支持需量电费为 0；请将需量电费设为 0 后运行。")
    else:
        if st.button("▶️ 运行全网格随机寻优（约 50 秒）", key="btn_fullgrid_robust"):
            with st.spinner("正在运行全网格随机寻优（全部候选 × 40 场景）…"):
                st.session_state["fullgrid_robust_bundle"] = compute_full_grid_robust(params)
        fb = st.session_state.get("fullgrid_robust_bundle")
        if fb is not None and fb.get("signature") == rob_sig:
            rs2 = fb["robust"]
            g1, g2, g3 = st.columns(3)
            g1.metric("确定性最优", f"{rs2.deterministic.pv_kw:g} kW / {rs2.deterministic.battery_kwh:g} kWh")
            g2.metric("均值最优", f"{rs2.best_mean.pv_kw:g} kW / {rs2.best_mean.battery_kwh:g} kWh")
            g3.metric("CVaR5 最优", f"{rs2.best_cvar.pv_kw:g} kW / {rs2.best_cvar.battery_kwh:g} kWh")
            rows2 = []
            for r in sorted(rs2.candidates, key=lambda r: r.mean_npv, reverse=True)[:6]:
                rows2.append(
                    {
                        "光伏 (kW)": r.pv_kw,
                        "储能 (kWh)": r.battery_kwh,
                        "基准 NPV (万元)": round(wan(r.base_npv), 1),
                        "均值 (万元)": round(wan(r.mean_npv), 1),
                        "P5 (万元)": round(wan(r.p5_npv), 1),
                        "CVaR5 (万元)": round(wan(r.cvar5_npv), 1),
                        "P(NPV>0)": f"{r.prob_positive * 100:.0f}%",
                    }
                )
            st.dataframe(pd.DataFrame(rows2), hide_index=True, width="stretch")
            st.caption(
                f"全网格 {len(rs2.candidates)} 个候选 × {rs2.n_samples} 场景；上表为均值 NPV 前 6 名，"
                f"CVaR5 最优为 {rs2.best_cvar.pv_kw:g} kW / {rs2.best_cvar.battery_kwh:g} kWh。"
            )
        else:
            st.info("点击上方按钮运行全网格随机寻优（全部候选 × 40 场景，约 50 秒）。")

# ---------------------------------------------------------------------------
# Tab 5: method & data
# ---------------------------------------------------------------------------
with tab_method:
    st.markdown(
        f"""
### 1. 模型边界

给定城市逐时辐照/温度、逐时负荷曲线、电价机制与设备单价，平台在 **光伏容量 × 储能容量** 网格上穷举搜索，
对每个候选方案执行 **{scenario.n_hours:,} 小时** 能量平衡仿真，再用全生命周期现金流模型计算 NPV、IRR、LCOE 与回收期，目标为 **NPV 最大**。

### 2. 光伏出力

$$P_{{PV}}(t) = C_{{PV}} \cdot \frac{{GHI(t)}}{{1000}} \cdot PR \cdot \bigl[1 + \gamma\,(T_{{cell}}(t) - 25)\bigr]$$

$$T_{{cell}}(t) = T_{{amb}}(t) + \frac{{NOCT - 20}}{{800}}\,GHI(t)$$

- $C_{{PV}}$：光伏装机容量 (kW)；$GHI$：水平面总辐照 (W/m²)；$PR$：系统效率（默认 0.82，不含温度项）
- $\gamma$：功率温度系数（默认 −0.4%/°C）；$NOCT$：标称工作温度（默认 45°C）
- 倾斜面辐照：Erbs 散射分离 + Liu-Jordan 各向同性天空模型（可选倾角/方位角/反照率），并可扫描最佳倾角。

### 3. 逐时能量平衡与储能策略

每小时按“**光伏直供负荷 → 富余电量充储能 → 剩余上网**”的优先级运行；缺额由储能放电补足，仍不足则从电网购电。

- **自发自用优先**：储能仅由光伏富余电量充电；负荷缺额时放电。
- **峰谷套利**：在自发自用基础上，谷段（默认 23–24、0–7 时）从电网充电至 SOC 上限，峰段（默认 10–12、18–21 时）放电供负荷；平段不放电，保留电量给峰段。
- 储能约束：可用容量 $E_{{usable}} = C_{{bat}}(SOC_{{max}} - SOC_{{min}})$；充放电功率上限 $C_{{bat}} \cdot C\text{{-rate}}$；
  充电效率 $\eta_c$、放电效率 $\eta_d$ 各 95%（往返效率约 90.25%）。
- 峰谷时段可在侧栏自定义（默认峰段 10–12、18–21 时；谷段 23–24、0–7 时）；若填写需量电费（元/kW·月，默认 0），按自然月峰值购电功率计费：规则策略启用月度削峰（目标 85% 负荷峰值，保留 25% 电量给峰段套利，谷段充电不抬高月度峰值），LP / 联合 LP / 全年 MILP 含月度峰值变量。
- 储能策略为**透明启发式规则**，不是全局最优调度；因此结果偏保守、可解释、易复核。

### 4. 财务评价

初始投资：

$$CAPEX = C_{{PV}} \cdot c_{{PV}} + C_{{bat}} \cdot c_{{bat}}$$

第 $y$ 年净现金流（$y=1\dots N$）：

$$CF_y = S_1 (1-d)^{{y-1}}(1+e_p)^{{y-1}} - CAPEX\cdot r_{{om}}(1+e_{{om}})^{{y-1}} - R_y$$

其中 $S_1$ 为首年节省电费（基准电费 − 优化后购电成本 + 上网收益），$R_y$ 为电池更换支出。电池更换年份取“设定年份（默认第 12 年）”与“循环寿命 ÷ 年等效循环次数（默认 6000 次）”两者中的较早者，更换成本默认为初始储能投资的 50%。

$$NPV = -CAPEX + \sum_{{y=1}}^{{N}} \frac{{CF_y}}{{(1+r)^y}}, \qquad
LCOE = \frac{{CAPEX + \sum_{{y=1}}^{{N}} \frac{{OPEX_y + R_y}}{{(1+r)^y}}}}{{\sum_{{y=1}}^{{N}} \frac{{E_{{PV}}(1-d)^{{y-1}}}}{{(1+r)^y}}}}$$

- 静态回收期：累计未折现净现金流首次转正的年份（线性插值）；折现回收期同理但使用折现现金流。
- IRR：使 NPV = 0 的折现率（二分法求解；无正根时显示 “—”）。
- 默认假设：运营期 25 年、折现率 6%、光伏年衰减 0.5%、电池年容量衰减 2%（逐年校核用）、年运维费率 1.5%、电价年涨幅 0%、运维费年涨幅 2%、需量电费默认 0。

### 5. 容量寻优与敏感性

- 在用户给定的光伏/储能上限与步长内穷举全部组合（含 0/0 方案），选择 NPV 最大者；若最优值落在上限，界面会明确提示“约束起作用”。
- 敏感性分析固定最优容量，分别将电价（含上网电价）、光伏单价、储能单价、辐照强度扰动 ±20%，重新仿真/重算财务指标。
- **典型日聚类 + 离散 MILP**：k-means++ 将全年聚为 12 个代表日，HiGHS MILP 在离散步长上联合优化容量与调度，再回到全年 8,760 小时规则策略校核并做邻域精修（约 0.8 秒）。
- **联合 LP 优化**：在「容量寻优」页签可按需求解连续容量 + 完美预见调度的联合线性规划（HiGHS 内点法，约 20–30 秒），得到理论上界并与网格 + 规则策略对照。
- **全年 MILP**：在「容量寻优」页签可按需求解完整 8,760 小时 × 离散容量的 MILP（约 40 秒），容量已满足设备离散步长，调度为完美预见最优基准。

### 6. 调度策略对照、联合 LP 与全年 MILP

对选定的最优容量，平台额外求解一个完美预见线性规划（`scipy.optimize.linprog`，HiGHS）：

$$\min \sum_t p(t)\,[G_{{load}}(t)+G_{{ch}}(t)] - p_{{fi}}\sum_t E_{{exp}}(t)$$

约束包括逐时光伏/负荷平衡、电池动态、充放电功率上限、SOC 上下限，并要求期末储能不低于期初储能。LP 结果作为**规则启发式策略的理论上界**，用于量化调度改进空间；容量网格搜索仍使用规则策略评估（速度快、口径一致），同容量 LP 仅对最终方案求解一次。

进一步地，**联合 LP** 把光伏容量 $C_{{PV}}$、储能容量 $C_{{bat}}$ 也作为线性决策变量，与逐时调度在同一线性规划中联合优化（目标为最大化 NPV：$A\cdot S_1 - B\cdot CAPEX - R_{{bat}}$），给出连续容量 + 完美预见调度的理论上界。**全年 MILP** 将两个容量变量约束为离散步长的整数倍（`scipy.optimize.milp`，HiGHS），其余调度约束相同，给出离散容量下可实现的调度最优基准；两者均假设完美预见，不代表规则策略可直接实现的收益。

### 7. 电池退化、逐年校核与稳健选型

- **逐年退化校核**：按光伏年衰减缩放逐时出力、按电池年容量衰减缩放储能容量（电池更换后容量重启），逐年重跑 8,760 小时仿真并重算 NPV；界面展示与“首年 × 衰减系数”近似口径的差异。
- **雨流计数电池健康校核**：对最优方案逐时 SOC 做 ASTM E1049 四点雨流计数，按 DoD 循环寿命 $N(DoD)=N_{{full}}(1/DoD)^k$（默认 $N_{{full}}=6000$、$k=1.5$）与 Palmgren-Miner 线性损伤累积估算循环寿命，并与日历寿命（默认 15 年）取较早者得到综合 EOL；主财务模型仍保留等效满循环近似口径用于对比。
- **稳健容量选型**：Top 5 × 80 抽样，以及对全部网格候选的向量化全网格随机寻优（40 场景 SAA），均使用共同随机数（电价 σ15%、光伏/储能单价 σ10%、辐照 σ5%、负荷 σ5%），比较基准 NPV、均值、P5/P50/P95、CVaR5 与 P(NPV>0)。
- **日前滚动 MPC**：每日 24h 日前预测 LP 滚动调度（日末储能 ≥ 日初），是可实现的预测调度基准，可与规则策略及全年完美预见 LP 对照。

### 8. 数据来源与诚实声明

- **辐照与气温**：NASA POWER 逐时数据（LST），参数 `ALLSKY_SFC_SW_DWN`、`T2M`，已随仓库附带北京/上海 2023 与康斯坦茨 2017 CSV；可用 `scripts/fetch_nasa_power.py` 重新拉取。
- **负荷曲线**：商业楼宇/居民家庭为**合成示例数据**；真实家庭案例使用 **OPSD Household Data（CoSSMic，康斯坦茨，CC BY 4.0）** 2017 年 8,760 小时实测负荷差分（年用电 2,797.5 kWh、峰值 2.22 kW），电价与造价仍为平台默认中国口径演示参数；支持上传自定义 8,760 小时 CSV。
- **结果**：README 与 `outputs/` 中的示例数字均来自实际运行输出，未做人工修饰；不构成投资建议。

### 9. 已知局限与后续路线

- 主流程按规则启发式策略评估；联合 LP 为连续容量 + 完美预见调度上界；全年 MILP 与典型日 MILP 也假设完美预见，且未计设备固定成本/整数启停；实际工程仍需按设备档位与可实现的规则/预测调度复核。
- 主财务模型按首年仿真结果 × 年衰减系数折算（界面附逐年校核差异）；电池健康采用雨流计数 + 线性损伤近似，未建模完整电化学老化与温度效应；需量电费按自然月峰值建模（规则削峰为 85% 目标启发式，LP/联合 LP/全年 MILP 为精确月度峰值变量），未计税费、融资、补贴与残值。
- 倾斜面采用 Erbs + Liu-Jordan 各向同性天空模型，未采用 Perez 等更精细模型，未做阴影遮挡/跟踪支架建模；蒙特卡洛与稳健选型假设参数独立正态波动，未刻画相关性。
- 后续计划：多城市对比、Perez 天空模型、更多典型日/自适应聚类、Docker/Streamlit Cloud 部署与英文界面。
"""
    )

st.markdown(
    '<div class="footer">开源演示项目 · 光储容量配置与 NPV 测算平台 · '
    "数据：NASA POWER · 合成/实测负荷（OPSD CC BY 4.0）· 结果不构成投资建议</div>",
    unsafe_allow_html=True,
)
