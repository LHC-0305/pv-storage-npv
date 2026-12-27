"""Export analysis results to Excel and Markdown report."""
from __future__ import annotations

from io import BytesIO
from typing import Optional, Sequence

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .models import AnalysisResult, Scenario

HEADER_FILL = PatternFill("solid", fgColor="0D9488")
HEADER_FONT = Font(color="FFFFFF", bold=True, size=11)
TITLE_FONT = Font(bold=True, size=14, color="0F172A")
NOTE_FONT = Font(italic=True, size=9, color="64748B")
THIN_BORDER = Border(bottom=Side(style="thin", color="CBD5E1"))


def _fmt(value: Optional[float], spec: str = ".2f") -> str:
    return "—" if value is None else format(value, spec)


def _write_table(
    ws,
    headers: Sequence[str],
    rows: Sequence[Sequence],
    widths: Sequence[float],
    number_formats: Optional[Sequence[Optional[str]]] = None,
    start_row: int = 1,
) -> None:
    for j, header in enumerate(headers, start=1):
        ws.cell(row=start_row, column=j, value=header)
    for i, row in enumerate(rows, start=start_row + 1):
        for j, value in enumerate(row, start=1):
            cell = ws.cell(row=i, column=j, value=value)
            if number_formats and number_formats[j - 1]:
                cell.number_format = number_formats[j - 1]
    for j in range(1, len(headers) + 1):
        cell = ws.cell(row=start_row, column=j)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = THIN_BORDER
    ws.row_dimensions[start_row].height = 22
    for j, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(j)].width = width
    ws.freeze_panes = ws.cell(row=start_row + 1, column=1)


def build_excel_bytes(result: AnalysisResult, scenario: Scenario) -> bytes:
    """Create a multi-sheet Excel workbook (bytes) for the full analysis."""
    best = result.best
    fin = result.finance
    s = best.summary
    opt = result.optimization
    wb = Workbook()

    # --- 摘要 ---
    ws = wb.active
    ws.title = "摘要"
    ws["A1"] = "光储容量配置与 NPV 测算结果"
    ws["A1"].font = TITLE_FONT
    ws["A2"] = (
        "数据来源：NASA POWER 逐时辐照/温度（公开数据）；负荷为合成演示数据、公开实测数据"
        "（OPSD，CC BY 4.0）或用户上传 CSV。结果不构成投资建议。"
    )
    ws["A2"].font = NOTE_FONT
    ws.merge_cells("A1:C1")
    ws.merge_cells("A2:C2")
    summary_rows = [
        ("场景", scenario.name, "城市 + 负荷类型"),
        ("储能策略", "峰谷套利" if result.strategy == "tou" else "自发自用优先", "规则型启发式"),
        (
            "搜索网格",
            f"光伏 0–{opt.pv_grid[-1]:g} kW（步长 {opt.pv_grid[1] - opt.pv_grid[0]:g} kW）；"
            f"储能 0–{opt.battery_grid[-1]:g} kWh（步长 {opt.battery_grid[1] - opt.battery_grid[0]:g} kWh）",
            f"共 {len(opt.candidates)} 个候选方案",
        ),
        ("最优光伏容量", best.pv_kw, "kW"),
        ("最优储能容量", best.battery_kwh, "kWh"),
        ("初始投资 CAPEX", round(best.capex, 2), "元"),
        ("首年节省电费", round(best.annual_savings, 2), "元"),
        ("NPV", round(best.npv, 2), "元"),
        ("IRR", None if best.irr is None else round(best.irr, 6), "小数（0.21 = 21%）"),
        ("LCOE", None if best.lcoe is None else round(best.lcoe, 6), "元/kWh"),
        ("静态回收期", None if best.payback_simple is None else round(best.payback_simple, 4), "年"),
        ("折现回收期", None if best.payback_discounted is None else round(best.payback_discounted, 4), "年"),
        ("光伏年发电量", round(s.pv_generation_kwh, 1), "kWh"),
        ("光伏上网电量", round(s.pv_export_kwh, 1), "kWh"),
        ("电网购电量", round(s.grid_import_kwh, 1), "kWh"),
        ("自发自用率", round(s.self_consumption_rate, 6), "小数"),
        ("自给率（光伏+储能供负荷）", round(s.self_sufficiency_rate, 6), "小数"),
        ("电池等效循环", round(s.battery_cycles, 2), "次/年"),
        ("电池更换年份（有效）", fin.replacement_year, "0 表示不更换"),
        ("电池更换成本", round(fin.replacement_cost, 2), "元"),
        ("折现率", scenario.finance.discount_rate, "小数"),
        ("运营期", scenario.finance.lifetime_years, "年"),
    ]
    _write_table(
        ws,
        ["指标", "数值", "单位 / 说明"],
        summary_rows,
        [30, 60, 28],
        [None, "#,##0.00", None],
        start_row=4,
    )

    # --- 调度对照 ---
    ws_lp = wb.create_sheet("调度对照")
    if result.lp_dispatch is not None and result.lp_finance is not None:
        lps = result.lp_dispatch.summary
        lpf = result.lp_finance
        lp_rows = [
            ("首年节省电费", best.annual_savings, lpf.annual_savings, lpf.annual_savings - best.annual_savings, "元"),
            ("NPV", best.npv, lpf.npv, lpf.npv - best.npv, "元"),
            ("电池等效循环", s.battery_cycles, lps.battery_cycles, lps.battery_cycles - s.battery_cycles, "次/年"),
            ("电网购电量", s.grid_import_kwh, lps.grid_import_kwh, lps.grid_import_kwh - s.grid_import_kwh, "kWh"),
            ("光伏上网电量", s.pv_export_kwh, lps.pv_export_kwh, lps.pv_export_kwh - s.pv_export_kwh, "kWh"),
            ("自发自用率", s.self_consumption_rate, lps.self_consumption_rate, lps.self_consumption_rate - s.self_consumption_rate, "小数"),
            ("自给率", s.self_sufficiency_rate, lps.self_sufficiency_rate, lps.self_sufficiency_rate - s.self_sufficiency_rate, "小数"),
        ]
        _write_table(
            ws_lp,
            ["指标", "规则策略（当前）", "线性规划最优", "差异（LP − 规则）", "单位"],
            lp_rows,
            [22, 22, 22, 24, 12],
            [None, "#,##0.0000", "#,##0.0000", "#,##0.0000", None],
        )
        ws_lp["A10"] = (
            "说明：线性规划为固定最优容量下的完美预见调度上界（期末储能 ≥ 期初储能），"
            "用于衡量规则启发式策略的改进空间，不代表可直接实现的收益。"
        )
        ws_lp["A10"].font = NOTE_FONT
        if result.mpc_dispatch is not None and result.mpc_finance is not None:
            mps = result.mpc_dispatch.summary
            mpf = result.mpc_finance
            mpc_rows = [
                ("首年节省电费", best.annual_savings, mpf.annual_savings, mpf.annual_savings - best.annual_savings, "元"),
                ("NPV", best.npv, mpf.npv, mpf.npv - best.npv, "元"),
                ("电池等效循环", s.battery_cycles, mps.battery_cycles, mps.battery_cycles - s.battery_cycles, "次/年"),
                ("电网购电量", s.grid_import_kwh, mps.grid_import_kwh, mps.grid_import_kwh - s.grid_import_kwh, "kWh"),
                ("光伏上网电量", s.pv_export_kwh, mps.pv_export_kwh, mps.pv_export_kwh - s.pv_export_kwh, "kWh"),
            ]
            _write_table(
                ws_lp,
                ["指标", "规则策略（当前）", "日前滚动 MPC", "差异（MPC − 规则）", "单位"],
                mpc_rows,
                [22, 22, 22, 24, 12],
                [None, "#,##0.0000", "#,##0.0000", "#,##0.0000", None],
                start_row=12,
            )
            ws_lp["A18"] = (
                "说明：日前滚动 MPC 每日用 24h 日前预测 LP 优化并滚动 SOC（日末储能 ≥ 日初），"
                "是可实现的预测调度基准，不同于全年完美预见 LP。"
            )
            ws_lp["A18"].font = NOTE_FONT
    else:
        ws_lp["A1"] = "未计算线性规划调度对照"

    # --- 联合优化 / 逐年校核 ---
    ws_joint = wb.create_sheet("联合优化")
    joint_rows = [
        (
            "网格搜索 + 规则策略（当前）", best.pv_kw, best.battery_kwh,
            round(best.annual_savings, 2), round(best.npv, 2), best.irr,
            None if best.lcoe is None else round(best.lcoe, 6), round(best.battery_cycles, 2),
        )
    ]
    if result.lp_finance is not None and result.lp_dispatch is not None:
        lps = result.lp_dispatch.summary
        joint_rows.append(
            (
                "同容量 + LP 最优调度", best.pv_kw, best.battery_kwh,
                round(result.lp_finance.annual_savings, 2), round(result.lp_finance.npv, 2),
                result.lp_finance.irr,
                None if result.lp_finance.lcoe is None else round(result.lp_finance.lcoe, 6),
                round(lps.battery_cycles, 2),
            )
        )
    if result.joint_lp is not None:
        jl = result.joint_lp
        joint_rows.append(
            (
                "联合 LP（连续容量 + 最优调度）", round(jl.pv_kw, 2), round(jl.battery_kwh, 2),
                round(jl.summary.annual_savings, 2), round(jl.finance.npv, 2), jl.finance.irr,
                None if jl.finance.lcoe is None else round(jl.finance.lcoe, 6),
                round(jl.summary.battery_cycles, 2),
            )
        )
    if result.milp_sizing is not None:
        ms = result.milp_sizing
        for label, cand in (
            ("典型日 MILP 选型（全年规则校核）", ms.milp_candidate),
            ("典型日 MILP + 全年邻域校核", ms.refined),
        ):
            joint_rows.append(
                (
                    label, cand.pv_kw, cand.battery_kwh,
                    round(cand.annual_savings, 2), round(cand.npv, 2), cand.irr,
                    None if cand.lcoe is None else round(cand.lcoe, 6),
                    round(cand.battery_cycles, 2),
                )
            )
    if result.full_year_milp is not None:
        fm = result.full_year_milp
        joint_rows.append(
            (
                "全年 MILP（离散容量 + 最优调度）", round(fm.pv_kw, 2), round(fm.battery_kwh, 2),
                round(fm.summary.annual_savings, 2), round(fm.finance.npv, 2), fm.finance.irr,
                None if fm.finance.lcoe is None else round(fm.finance.lcoe, 6),
                round(fm.summary.battery_cycles, 2),
            )
        )
    _write_table(
        ws_joint,
        ["方案", "光伏 (kW)", "储能 (kWh)", "首年节省电费 (元)", "NPV (元)",
         "IRR", "LCOE (元/kWh)", "电池循环 (次/年)"],
        joint_rows,
        [30, 12, 12, 18, 18, 10, 15, 16],
        [None, "#,##0.00", "#,##0.00", "#,##0.00", "#,##0.00", "0.0%", "0.000", "#,##0.0"],
    )
    row_cursor = len(joint_rows) + 3
    ws_joint.cell(row=row_cursor - 1, column=1, value="逐年退化仿真校核（最优方案）")
    ws_joint.cell(row=row_cursor - 1, column=1).font = TITLE_FONT
    if result.year_by_year is not None:
        yby = result.year_by_year
        _write_table(
            ws_joint,
            ["指标", "首年 × 衰减系数近似", "逐年 8760h 仿真", "差异（逐年 − 近似）"],
            [
                ("NPV (元)", round(fin.npv, 2), round(yby.npv, 2), round(yby.npv - fin.npv, 2)),
                ("首年节省电费 (元)", round(fin.annual_savings, 2),
                 round(yby.annual_savings[0] if yby.annual_savings else 0.0, 2), 0.0),
            ],
            [26, 22, 22, 24],
            [None, "#,##0.00", "#,##0.00", "#,##0.00"],
            start_row=row_cursor,
        )

    # --- 候选方案 ---
    ws_cand = wb.create_sheet("候选方案")
    candidates = sorted(opt.candidates, key=lambda c: c.npv, reverse=True)
    _write_table(
        ws_cand,
        ["排名", "光伏 (kW)", "储能 (kWh)", "NPV (元)", "IRR", "LCOE (元/kWh)",
         "静态回收期 (年)", "折现回收期 (年)", "初始投资 (元)", "首年节省电费 (元)",
         "自发自用率", "自给率", "电池循环 (次/年)"],
        [
            (
                i, c.pv_kw, c.battery_kwh, round(c.npv, 2), c.irr,
                None if c.lcoe is None else round(c.lcoe, 6),
                None if c.payback_simple is None else round(c.payback_simple, 4),
                None if c.payback_discounted is None else round(c.payback_discounted, 4),
                round(c.capex, 2), round(c.annual_savings, 2),
                round(c.self_consumption_rate, 6), round(c.self_sufficiency_rate, 6),
                round(c.battery_cycles, 2),
            )
            for i, c in enumerate(candidates, start=1)
        ],
        [8, 12, 12, 16, 10, 15, 15, 15, 16, 18, 12, 12, 15],
        [None, "#,##0", "#,##0", "#,##0.00", "0.0%", "0.000", "0.00", "0.00",
         "#,##0", "#,##0", "0.0%", "0.0%", "#,##0.0"],
    )

    # --- 电池健康（雨流计数）---
    if result.battery_health is not None:
        bh = result.battery_health
        ws_bh = wb.create_sheet("电池健康")
        ws_bh["A1"] = "电池退化校核（雨流计数 + DoD 循环寿命 + 日历寿命）"
        ws_bh["A1"].font = TITLE_FONT
        _write_table(
            ws_bh,
            ["指标", "数值", "说明"],
            [
                ("年雨流循环数", round(bh.rainflow_cycles, 2), "ASTM E1049 四点雨流计数（含半循环 0.5）"),
                ("等效满循环", round(bh.equivalent_full_cycles, 2), "年放电量 / 可用容量"),
                ("最大 DoD", round(bh.max_dod, 4), "占可用 SOC 窗口比例"),
                ("平均 DoD", round(bh.mean_dod, 4), "按循环次数加权"),
                ("年损伤", round(bh.annual_damage, 6), "Palmgren-Miner 线性累积"),
                ("循环寿命 (年)", None if bh.cycle_life_years is None else round(bh.cycle_life_years, 2), "N(DoD)=N_full×(1/DoD)^k"),
                ("日历寿命 (年)", None if bh.calendar_life_years is None else round(bh.calendar_life_years, 2), "到 80% SOH"),
                ("综合 EOL (年)", None if bh.eol_years is None else round(bh.eol_years, 2), "循环/日历较早者"),
                ("综合 EOL 年份", bh.eol_year, "向上取整"),
                ("主模型更换年份", bh.model_replacement_year, "等效满循环近似口径"),
            ],
            [22, 14, 42],
            [None, "#,##0.00", None],
            start_row=3,
        )
        hist_rows = [
            (f"{h['dod_low'] * 100:.0f}%–{h['dod_high'] * 100:.0f}%", round(h["cycles"], 2))
            for h in bh.dod_histogram
        ]
        _write_table(
            ws_bh,
            ["DoD 区间", "循环次数"],
            hist_rows,
            [16, 14],
            [None, "#,##0.00"],
            start_row=16,
        )

    # --- 稳健选型（CVaR）---
    if result.robust_sizing is not None:
        rs = result.robust_sizing
        ws_rob = wb.create_sheet("稳健选型")
        ws_rob["A1"] = (
            f"稳健容量选型（共同随机数，{rs.n_samples} 次抽样；"
            f"σ 电价 {rs.price_sigma * 100:.0f}% / 光伏 {rs.pv_cost_sigma * 100:.0f}% / "
            f"储能 {rs.battery_cost_sigma * 100:.0f}% / 辐照 {rs.irradiance_sigma * 100:.0f}% / "
            f"负荷 {rs.load_sigma * 100:.0f}%）"
        )
        ws_rob["A1"].font = TITLE_FONT
        def _tag(row) -> str:
            tags = []
            if row is rs.deterministic:
                tags.append("确定性最优")
            if row is rs.best_mean:
                tags.append("均值最优")
            if row is rs.best_cvar:
                tags.append("CVaR5 最优")
            return " / ".join(tags)
        _write_table(
            ws_rob,
            ["光伏 (kW)", "储能 (kWh)", "基准 NPV (元)", "均值 NPV (元)", "标准差 (元)",
             "P5 (元)", "P50 (元)", "P95 (元)", "CVaR5 (元)", "P(NPV>0)", "标记"],
            [
                (
                    r.pv_kw, r.battery_kwh, round(r.base_npv, 2), round(r.mean_npv, 2),
                    round(r.std_npv, 2), round(r.p5_npv, 2), round(r.p50_npv, 2),
                    round(r.p95_npv, 2), round(r.cvar5_npv, 2), round(r.prob_positive, 4),
                    _tag(r),
                )
                for r in rs.candidates
            ],
            [10, 11, 16, 16, 14, 14, 14, 14, 14, 11, 26],
            ["#,##0", "#,##0", "#,##0.00", "#,##0.00", "#,##0.00", "#,##0.00",
             "#,##0.00", "#,##0.00", "#,##0.00", "0.0%", None],
            start_row=3,
        )

    # --- 敏感性 ---
    ws_sens = wb.create_sheet("敏感性")
    _write_table(
        ws_sens,
        ["参数", "变动", "NPV (元)", "NPV 变化 (元)", "IRR", "LCOE (元/kWh)", "静态回收期 (年)"],
        [
            (
                r.parameter, r.change, round(r.npv, 2), round(r.delta_npv, 2), r.irr,
                None if r.lcoe is None else round(r.lcoe, 6),
                None if r.payback_simple is None else round(r.payback_simple, 4),
            )
            for r in result.sensitivity
        ],
        [14, 10, 18, 18, 10, 15, 15],
        [None, "0%", "#,##0.00", "#,##0.00", "0.0%", "0.000", "0.00"],
    )

    # --- 年度现金流 ---
    ws_cf = wb.create_sheet("年度现金流")
    _write_table(
        ws_cf,
        ["年份", "节省电费 (元)", "运维费 (元)", "电池更换 (元)", "净现金流 (元)",
         "累计净现金流 (元)", "折现净现金流 (元)", "累计折现现金流 (元)"],
        [
            (
                row["year"], round(row["savings"], 2), round(row["opex"], 2),
                round(row["replacement"], 2), round(row["net_cf"], 2),
                round(row["cumulative_cf"], 2), round(row["discounted_cf"], 2),
                round(row["cumulative_discounted_cf"], 2),
            )
            for row in fin.cashflows
        ],
        [8, 16, 14, 14, 16, 18, 18, 20],
        [None, "#,##0.00", "#,##0.00", "#,##0.00", "#,##0.00", "#,##0.00", "#,##0.00", "#,##0.00"],
    )

    # --- 逐时结果 ---
    ws_h = wb.create_sheet("逐时结果")
    series = result.dispatch.series or {}
    timestamps = scenario.timestamps
    if timestamps is None:
        timestamps = [f"hour_{i + 1}" for i in range(scenario.n_hours)]
    _write_table(
        ws_h,
        ["timestamp", "pv_kw", "load_kw", "pv_to_load_kw", "pv_to_battery_kw",
         "battery_to_load_kw", "grid_to_load_kw", "grid_to_battery_kw", "pv_export_kw",
         "grid_import_kw", "soc", "price"],
        [
            (
                str(timestamps[i]), round(float(series["pv_kw"][i]), 3),
                round(float(series["load_kw"][i]), 3),
                round(float(series["pv_to_load_kw"][i]), 3),
                round(float(series["pv_to_battery_kw"][i]), 3),
                round(float(series["battery_to_load_kw"][i]), 3),
                round(float(series["grid_to_load_kw"][i]), 3),
                round(float(series["grid_to_battery_kw"][i]), 3),
                round(float(series["pv_export_kw"][i]), 3),
                round(float(series["grid_import_kw"][i]), 3),
                round(float(series["soc"][i]), 6),
                round(float(series["price"][i]), 4),
            )
            for i in range(scenario.n_hours)
        ],
        [18, 11, 11, 14, 16, 18, 15, 17, 13, 15, 9, 9],
        [None, "#,##0.0", "#,##0.0", "#,##0.0", "#,##0.0", "#,##0.0", "#,##0.0",
         "#,##0.0", "#,##0.0", "#,##0.0", "0.0%", "0.000"],
    )

    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def build_markdown_report(result: AnalysisResult, scenario: Scenario) -> str:
    """Render a self-contained Markdown report for the current analysis."""
    best = result.best
    fin = result.finance
    s = best.summary
    opt = result.optimization
    strategy_label = "峰谷套利" if result.strategy == "tou" else "自发自用优先"
    lines = [
        "# 光储容量配置与 NPV 测算报告",
        "",
        "> 本报告由平台根据当前输入参数自动生成。辐照/温度为 NASA POWER 公开数据；"
        "负荷为合成演示数据、公开实测数据（OPSD，CC BY 4.0）或用户上传 CSV；结果不构成投资建议。",
        "",
        "## 一、场景与假设",
        "",
        f"- **场景**：{scenario.name}",
        f"- **储能策略**：{strategy_label}",
        f"- **电价机制**：{'峰谷分时' if scenario.tariff.mode == 'tou' else '平价'}；"
        f"峰价 {scenario.tariff.peak_price:.2f} / 平价 {scenario.tariff.flat_price:.2f} / "
        f"谷价 {scenario.tariff.valley_price:.2f} / 上网电价 {scenario.tariff.feed_in_price:.2f} 元/kWh",
        f"- **光伏单价**：{scenario.tech.pv_unit_cost:,.0f} 元/kW；**储能单价**：{scenario.tech.battery_unit_cost:,.0f} 元/kWh",
        f"- **财务假设**：运营期 {scenario.finance.lifetime_years} 年，折现率 {scenario.finance.discount_rate * 100:.1f}%，"
        f"光伏年衰减 {scenario.finance.pv_degradation * 100:.2f}%，运维费率 {scenario.tech.om_rate * 100:.2f}%",
        f"- **搜索网格**：光伏 0–{opt.pv_grid[-1]:g} kW（步长 {opt.pv_grid[1] - opt.pv_grid[0]:g} kW），"
        f"储能 0–{opt.battery_grid[-1]:g} kWh（步长 {opt.battery_grid[1] - opt.battery_grid[0]:g} kWh），"
        f"共 {len(opt.candidates)} 个候选方案",
        "",
        "## 二、推荐方案",
        "",
        "| 指标 | 数值 |",
        "| --- | ---: |",
        f"| 最优光伏容量 | {best.pv_kw:,.0f} kW |",
        f"| 最优储能容量 | {best.battery_kwh:,.0f} kWh |",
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
        f"| 电池更换年份（有效） | {fin.replacement_year if fin.replacement_year > 0 else '不更换'} |",
        "",
    ]
    if result.milp_sizing is not None:
        ms = result.milp_sizing
        lines += [
            "",
            f"- **典型日聚类 + 离散容量 MILP 校核**（{ms.n_clusters} 个典型日，步长 {ms.pv_step_kw:g} kW / "
            f"{ms.battery_step_kwh:g} kWh）：MILP 选型 {ms.pv_kw:g} kW + {ms.battery_kwh:g} kWh，"
            f"全年规则策略 NPV {ms.milp_candidate.npv / 1e4:,.1f} 万元；全年邻域校核最优 "
            f"{ms.refined.pv_kw:g} kW + {ms.refined.battery_kwh:g} kWh，NPV {ms.refined.npv / 1e4:,.1f} 万元。",
        ]
    if result.battery_health is not None:
        bh = result.battery_health
        lines += [
            "",
            f"- **雨流计数电池健康校核**：年雨流循环 {bh.rainflow_cycles:,.0f} 次（等效满循环 "
            f"{bh.equivalent_full_cycles:,.0f} 次），最大 DoD {bh.max_dod * 100:.0f}%、平均 DoD {bh.mean_dod * 100:.0f}%；"
            f"循环寿命 {('—' if bh.cycle_life_years is None else f'{bh.cycle_life_years:.1f} 年')}，"
            f"日历寿命 {('—' if bh.calendar_life_years is None else f'{bh.calendar_life_years:.0f} 年')}，"
            f"综合 EOL 约 {('—' if bh.eol_years is None else f'{bh.eol_years:.1f} 年')}；"
            f"主财务模型更换年份为第 {bh.model_replacement_year} 年。",
        ]
    if scenario.tariff.demand_charge_rate != 0.0 and s.baseline_demand_cost > 0:
        lines += [
            "",
            f"- **需量电费（月度峰值）**：基准需量电费 {s.baseline_demand_cost / 1e4:,.1f} 万元/年，"
            f"优化后 {s.optimized_demand_cost / 1e4:,.1f} 万元/年，需量节省 "
            f"{(s.baseline_demand_cost - s.optimized_demand_cost) / 1e4:,.1f} 万元/年"
            f"（{scenario.tariff.demand_charge_rate:g} 元/kW·月，按自然月峰值计费）。",
        ]
    lines += [
        "",
        "## 三、首年电量平衡",
        "",
        "| 项目 | 电量 (MWh) |",
        "| --- | ---: |",
        f"| 光伏发电 | {s.pv_generation_kwh / 1e3:,.1f} |",
        f"| 其中：直供负荷 | {s.pv_to_load_kwh / 1e3:,.1f} |",
        f"| 其中：充入储能 | {s.pv_to_battery_kwh / 1e3:,.1f} |",
        f"| 其中：上网 | {s.pv_export_kwh / 1e3:,.1f} |",
        f"| 负荷需求 | {s.load_kwh / 1e3:,.1f} |",
        f"| 其中：光伏直供 | {s.pv_to_load_kwh / 1e3:,.1f} |",
        f"| 其中：储能放电 | {s.battery_to_load_kwh / 1e3:,.1f} |",
        f"| 其中：电网购电 | {s.grid_to_load_kwh / 1e3:,.1f} |",
        "",
    ]

    if result.lp_dispatch is not None and result.lp_finance is not None:
        lps = result.lp_dispatch.summary
        lpf = result.lp_finance
        gap = lpf.annual_savings - best.annual_savings
        lines += [
            "## 四、调度策略对照（规则启发式 vs 线性规划最优）",
            "",
            "| 指标 | 规则策略（当前） | 线性规划最优 | 差异 |",
            "| --- | ---: | ---: | ---: |",
            f"| 首年节省电费 (万元) | {best.annual_savings / 1e4:,.1f} | {lpf.annual_savings / 1e4:,.1f} | {gap / 1e4:+,.1f} |",
            f"| NPV (万元) | {best.npv / 1e4:,.1f} | {lpf.npv / 1e4:,.1f} | {(lpf.npv - best.npv) / 1e4:+,.1f} |",
            f"| 电池等效循环 (次/年) | {best.battery_cycles:,.0f} | {lps.battery_cycles:,.0f} | {lps.battery_cycles - best.battery_cycles:+,.0f} |",
            f"| 电网购电量 (MWh) | {s.grid_import_kwh / 1e3:,.0f} | {lps.grid_import_kwh / 1e3:,.0f} | {(lps.grid_import_kwh - s.grid_import_kwh) / 1e3:+,.0f} |",
            "",
            "> 线性规划为固定最优容量下的完美预见调度上界（期末储能 ≥ 期初储能），"
            "用于衡量规则启发式策略的改进空间，不代表可直接实现的收益。",
            "",
        ]
        if result.mpc_dispatch is not None and result.mpc_finance is not None:
            mps = result.mpc_dispatch.summary
            mpf = result.mpc_finance
            lines += [
                f"- **日前滚动 MPC**：首年节省 **{mpf.annual_savings / 1e4:,.1f} 万元**"
                f"（较规则 {(mpf.annual_savings - best.annual_savings) / 1e4:+,.1f} 万元），"
                f"NPV **{mpf.npv / 1e4:,.1f} 万元**，循环 {mps.battery_cycles:,.0f} 次/年；"
                "每日 24h 日前预测 LP 滚动、日末储能 ≥ 日初，是可实现的预测调度基准。",
                "",
            ]

    if result.joint_lp is not None or result.full_year_milp is not None:
        lines += [
            "## 五、联合容量-调度 LP 优化（理论上界）",
            "",
            "| 方案 | 光伏 (kW) | 储能 (kWh) | 首年节省电费 (万元) | NPV (万元) | LCOE (元/kWh) | 电池循环 (次/年) |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
            f"| 网格搜索 + 规则策略（当前） | {best.pv_kw:,.0f} | {best.battery_kwh:,.0f} | "
            f"{best.annual_savings / 1e4:,.1f} | {best.npv / 1e4:,.1f} | {_fmt(best.lcoe, '.3f')} | {best.battery_cycles:,.1f} |",
        ]
        if result.joint_lp is not None:
            jl = result.joint_lp
            lines.append(
                f"| 联合 LP（连续容量 + 最优调度） | {jl.pv_kw:,.1f} | {jl.battery_kwh:,.1f} | "
                f"{jl.summary.annual_savings / 1e4:,.1f} | {jl.finance.npv / 1e4:,.1f} | "
                f"{_fmt(jl.finance.lcoe, '.3f')} | {jl.summary.battery_cycles:,.1f} |"
            )
        if result.full_year_milp is not None:
            fm = result.full_year_milp
            lines.append(
                f"| 全年 MILP（离散容量 + 最优调度） | {fm.pv_kw:,.0f} | {fm.battery_kwh:,.0f} | "
                f"{fm.summary.annual_savings / 1e4:,.1f} | {fm.finance.npv / 1e4:,.1f} | "
                f"{_fmt(fm.finance.lcoe, '.3f')} | {fm.summary.battery_cycles:,.1f} |"
            )
        lines += [
            "",
            "> 联合 LP 同时优化连续容量与逐时调度（完美预见），是理论上界；全年 MILP 在离散步长上"
            "联合优化容量与 8,760 小时调度，是离散容量下可实现的调度最优基准（仍假设完美预见）。",
            "",
        ]

    if result.year_by_year is not None:
        yby = result.year_by_year
        lines += [
            "## 六、逐年退化仿真校核（最优方案）",
            "",
            "| 指标 | 首年 × 衰减系数近似 | 逐年 8760h 仿真 | 差异（逐年 − 近似） |",
            "| --- | ---: | ---: | ---: |",
            f"| NPV (万元) | {fin.npv / 1e4:,.1f} | {yby.npv / 1e4:,.1f} | {(yby.npv - fin.npv) / 1e4:+,.1f} |",
            "",
            "> 逐年校核按光伏年衰减与电池容量年衰减逐年重跑 8760 小时仿真（电池更换后容量重启）；"
            "主财务模型仍采用首年结果 × 衰减系数的近似口径。",
            "",
        ]

    lines += [
        "## 七、敏感性分析（固定最优容量，参数 ±20%）",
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

    if result.robust_sizing is not None:
        rs = result.robust_sizing
        lines += [
            "",
            "### 稳健容量选型（价格/造价/辐照/负荷不确定性，共同随机数）",
            "",
            f"抽样 {rs.n_samples} 次；σ：电价 {rs.price_sigma * 100:.0f}%、光伏单价 {rs.pv_cost_sigma * 100:.0f}%、"
            f"储能单价 {rs.battery_cost_sigma * 100:.0f}%、辐照 {rs.irradiance_sigma * 100:.0f}%、负荷 {rs.load_sigma * 100:.0f}%。",
            "",
            "| 光伏 (kW) | 储能 (kWh) | 基准 NPV (万元) | 均值 (万元) | P5 (万元) | P50 (万元) | P95 (万元) | CVaR5 (万元) | P(NPV>0) |",
            "| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        for r in rs.candidates:
            lines.append(
                f"| {r.pv_kw:,.0f} | {r.battery_kwh:,.0f} | {r.base_npv / 1e4:,.1f} | {r.mean_npv / 1e4:,.1f} "
                f"| {r.p5_npv / 1e4:,.1f} | {r.p50_npv / 1e4:,.1f} | {r.p95_npv / 1e4:,.1f} "
                f"| {r.cvar5_npv / 1e4:,.1f} | {r.prob_positive * 100:.0f}% |"
            )
        lines += [
            "",
            f"> 确定性最优：{rs.deterministic.pv_kw:g} kW + {rs.deterministic.battery_kwh:g} kWh；"
            f"均值最优：{rs.best_mean.pv_kw:g} kW + {rs.best_mean.battery_kwh:g} kWh；"
            f"CVaR5 最优：{rs.best_cvar.pv_kw:g} kW + {rs.best_cvar.battery_kwh:g} kWh。",
            "",
        ]

    lines += [
        "",
        "## 八、候选方案 Top 10",
        "",
        "| 排名 | 光伏 (kW) | 储能 (kWh) | NPV (万元) | IRR (%) | LCOE (元/kWh) | 回收期 (年) | 自发自用率 (%) |",
        "| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for i, c in enumerate(sorted(opt.candidates, key=lambda x: x.npv, reverse=True)[:10], start=1):
        lines.append(
            f"| {i} | {c.pv_kw:,.0f} | {c.battery_kwh:,.0f} | {c.npv / 1e4:,.1f} "
            f"| {_fmt(None if c.irr is None else c.irr * 100, '.2f')} "
            f"| {_fmt(c.lcoe, '.3f')} | {_fmt(c.payback_simple, '.2f')} "
            f"| {c.self_consumption_rate * 100:.1f} |"
        )

    lines += [
        "",
        "## 九、方法与边界",
        "",
        "- 光伏出力：`P = C_pv × (GHI/1000) × PR × [1 + γ(T_cell − 25)]`，`T_cell = T_amb + (NOCT−20)/800 × GHI`。",
        "- 逐时能量平衡：光伏直供 → 富余充储 → 剩余上网；缺额由储能放电补足，仍不足则购电。",
        "- 财务：`NPV = −CAPEX + Σ CF_y/(1+r)^y`；`LCOE = 折现总成本 / 折现光伏发电量`；"
        "电池更换年份取“设定年份”与“循环寿命/年循环次数”的较早者。",
        "- 规则型储能策略不是全局最优；本报告附同容量 LP 调度对照、联合容量-调度 LP 理论上界、"
        "全年离散 MILP 与典型日聚类离散 MILP（全年校核）。未计税费、融资与补贴；需量电费为可选输入"
        "（默认 0；有日历时间戳时按自然月峰值计费，规则策略启用月度削峰，LP/联合 LP/全年 MILP 含月度峰值变量）。",
        "- 电池健康：雨流计数（ASTM E1049）+ DoD 循环寿命 `N(DoD)=N_full×(1/DoD)^k` + 线性损伤累积 + 日历寿命；"
        "主财务模型仍采用等效满循环近似口径。",
        "- 稳健选型：对候选方案使用共同随机数抽样（电价/造价/辐照/负荷），比较均值 NPV 与 CVaR5；结果用于风险决策参考。",
        (
            "- 负荷为公开实测数据（OPSD Household Data / CoSSMic，CC BY 4.0）；电价与造价为平台演示假设。"
            if "真实家庭" in scenario.name
            else "- 合成负荷仅用于演示，不能替代真实计量数据。"
        ),
        "",
    ]
    return "\n".join(lines)
