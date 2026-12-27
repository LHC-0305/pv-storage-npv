from io import BytesIO

import numpy as np
import pytest
from openpyxl import load_workbook

from pvstorage import (
    FinanceParams,
    Scenario,
    Tariff,
    TechParams,
    assess_battery_health,
    build_excel_bytes,
    build_markdown_report,
    optimize_joint_lp,
    rainflow_count,
    run_analysis,
    run_robust_sizing,
)


def _solar_day():
    return np.array(
        [0, 0, 0, 0, 0, 0, 50, 200, 450, 700, 850, 900,
         850, 700, 450, 200, 50, 0, 0, 0, 0, 0, 0, 0], dtype=float
    )


def _scenario(n_days=4):
    n = 24 * n_days
    ghi = np.tile(_solar_day(), n_days)
    load = np.full(n, 80.0)
    timestamps = np.array(
        [f"2023-01-{d + 1:02d} {h:02d}:00" for d in range(n_days) for h in range(24)]
    )
    tariff = Tariff(
        mode="tou", flat_price=0.62, peak_price=1.05, valley_price=0.30,
        peak_hours=((10, 12), (18, 21)), valley_hours=((23, 24), (0, 7)),
        feed_in_price=0.35,
    )
    tech = TechParams(
        pv_unit_cost=1.0, battery_unit_cost=1.0,
        charge_efficiency=0.95, discharge_efficiency=0.95, max_c_rate=0.5,
        soc_min=0.10, soc_max=0.95, initial_soc=0.50,
        battery_replacement_year=0, battery_cycle_life=0,
    )
    return Scenario(
        "v6-test", ghi, np.full(n, 20.0), load, tariff=tariff, tech=tech,
        timestamps=timestamps,
    )


def test_rainflow_count_known_sequences():
    assert rainflow_count(np.full(10, 0.5)) == []
    one = rainflow_count(np.array([0.0, 1.0, 0.0]))
    assert pytest.approx(sum(c for _, c in one)) == 1.0
    assert pytest.approx(one[0][0]) == 1.0
    two = rainflow_count(np.array([0.0, 1.0, 0.0, 1.0, 0.0]))
    assert pytest.approx(sum(c for _, c in two)) == 2.0
    assert all(pytest.approx(r) == 1.0 for r, _ in two)


def test_battery_health_deep_cycles_shorten_life():
    tech = TechParams(
        soc_min=0.10, soc_max=0.95, battery_cycle_life=6000,
        battery_cycle_life_exponent=1.5, battery_calendar_life_years=0,
    )
    deep = assess_battery_health(np.array([0.10, 0.95, 0.10, 0.95, 0.10]), tech)
    assert deep.rainflow_cycles == pytest.approx(2.0)
    assert deep.max_dod == pytest.approx(1.0)
    assert deep.mean_dod == pytest.approx(1.0)
    assert deep.cycle_life_years == pytest.approx(3000.0)
    assert deep.calendar_life_years is None
    assert deep.eol_years == pytest.approx(3000.0)

    shallow = assess_battery_health(np.array([0.10, 0.525, 0.10, 0.525, 0.10]), tech)
    assert shallow.max_dod == pytest.approx(0.5)
    assert shallow.cycle_life_years is not None and shallow.cycle_life_years > deep.cycle_life_years
    assert sum(h["cycles"] for h in shallow.dod_histogram) == pytest.approx(2.0)


def test_battery_health_calendar_and_idle():
    tech = TechParams(
        soc_min=0.10, soc_max=0.95, battery_cycle_life=6000,
        battery_calendar_life_years=15.0,
    )
    idle = assess_battery_health(np.full(24, 0.5), tech)
    assert idle.rainflow_cycles == 0.0
    assert idle.cycle_life_years is None
    assert idle.calendar_life_years == pytest.approx(15.0)
    assert idle.eol_years == pytest.approx(15.0)
    assert idle.eol_year == 15
    # Calendar life caps the deep-cycle design at 15 years.
    deep = assess_battery_health(np.array([0.10, 0.95, 0.10, 0.95, 0.10]), tech)
    assert deep.cycle_life_years == pytest.approx(3000.0)
    assert deep.eol_years == pytest.approx(15.0)
    with pytest.raises(ValueError):
        TechParams(battery_cycle_life_exponent=0.0).validate()
    with pytest.raises(ValueError):
        TechParams(battery_calendar_life_years=-1.0).validate()


def test_discrete_full_year_milp_respects_steps_and_bounds():
    scenario = _scenario()
    lp = optimize_joint_lp(scenario, 80.0, 200.0, method="highs-ipm")
    milp_res = optimize_joint_lp(
        scenario, 80.0, 200.0, method="highs-ipm",
        pv_step=20.0, battery_step=50.0, time_limit=30.0, mip_rel_gap=1e-4,
    )
    assert milp_res.solver == "milp"
    assert milp_res.pv_step_kw == 20.0 and milp_res.battery_step_kwh == 50.0
    assert milp_res.pv_kw % 20.0 == 0.0
    assert milp_res.battery_kwh % 50.0 == 0.0
    assert 0.0 <= milp_res.pv_kw <= 80.0
    assert 0.0 <= milp_res.battery_kwh <= 200.0
    assert milp_res.solve_seconds >= 0.0
    assert milp_res.status == "0"
    # Discrete capacities are a subset of continuous ones.
    assert milp_res.finance.npv <= lp.finance.npv + 1e-3


def test_run_analysis_includes_full_year_milp_and_health():
    scenario = _scenario()
    res = run_analysis(
        scenario, strategy="tou",
        max_pv_kw=80.0, pv_step=40.0,
        max_battery_kwh=200.0, battery_step=100.0,
        include_full_year_milp=True, milp_time_limit=30.0,
    )
    assert res.full_year_milp is not None
    fm = res.full_year_milp
    assert fm.solver == "milp"
    assert fm.pv_kw % 40.0 == 0.0 and fm.battery_kwh % 100.0 == 0.0
    if res.best.battery_kwh > 0:
        assert res.battery_health is not None
        assert res.battery_health.rainflow_cycles >= 0.0


def test_robust_sizing_zero_sigma_matches_base_and_ordering():
    scenario = _scenario()
    cands = [(40.0, 100.0), (80.0, 100.0), (80.0, 200.0)]
    zero = run_robust_sizing(
        scenario, cands, strategy="tou", n_samples=10, seed=1,
        price_sigma=0.0, pv_cost_sigma=0.0, battery_cost_sigma=0.0,
        irradiance_sigma=0.0, load_sigma=0.0,
    )
    for r in zero.candidates:
        assert r.std_npv == pytest.approx(0.0, abs=1e-6)
        assert r.mean_npv == pytest.approx(r.base_npv, rel=1e-9)
        assert r.p5_npv == pytest.approx(r.base_npv, rel=1e-9)
        assert r.cvar5_npv == pytest.approx(r.base_npv, rel=1e-9)
    assert zero.deterministic in zero.candidates
    assert zero.best_mean in zero.candidates
    assert zero.best_cvar in zero.candidates

    rob = run_robust_sizing(scenario, cands, strategy="tou", n_samples=16, seed=7)
    for r in rob.candidates:
        assert r.cvar5_npv <= r.p5_npv + 1e-6
        assert r.p5_npv <= r.p50_npv + 1e-6
        assert r.p50_npv <= r.p95_npv + 1e-6
        assert 0.0 <= r.prob_positive <= 1.0
        assert r.std_npv >= 0.0
    again = run_robust_sizing(scenario, cands, strategy="tou", n_samples=16, seed=7)
    assert [round(r.mean_npv, 6) for r in rob.candidates] == [
        round(r.mean_npv, 6) for r in again.candidates
    ]


def test_export_includes_battery_health_and_robust_sheets():
    scenario = _scenario()
    res = run_analysis(
        scenario, strategy="tou",
        max_pv_kw=80.0, pv_step=40.0,
        max_battery_kwh=200.0, battery_step=100.0,
        include_full_year_milp=True, milp_time_limit=30.0,
        include_robust_sizing=True, robust_samples=8, robust_top_k=3,
    )
    assert res.battery_health is not None
    assert res.robust_sizing is not None
    data = build_excel_bytes(res, scenario)
    wb = load_workbook(BytesIO(data), read_only=True)
    assert "电池健康" in wb.sheetnames
    assert "稳健选型" in wb.sheetnames
    joint_rows = list(wb["联合优化"].iter_rows(values_only=True))
    assert any("全年 MILP" in str(r[0]) for r in joint_rows if r and r[0])
    wb.close()
    report = build_markdown_report(res, scenario)
    assert "雨流计数电池健康校核" in report
    assert "全年 MILP（离散容量 + 最优调度）" in report
    assert "稳健容量选型" in report
