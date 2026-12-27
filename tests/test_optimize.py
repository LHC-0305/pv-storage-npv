import numpy as np
import pytest

from pvstorage import (
    build_grid,
    evaluate_candidate,
    load_scenario,
    optimize,
    pv_yield_profile,
    run_analysis,
    sensitivity_analysis,
)


def test_build_grid_includes_upper_bound():
    assert build_grid(10.0, 3.0) == [0.0, 3.0, 6.0, 9.0, 10.0]
    assert build_grid(1200.0, 300.0) == [0.0, 300.0, 600.0, 900.0, 1200.0]
    with pytest.raises(ValueError):
        build_grid(-1.0, 10.0)
    with pytest.raises(ValueError):
        build_grid(10.0, 0.0)


def test_optimize_returns_best_candidate_and_matrix():
    scenario = load_scenario()
    opt = optimize(
        scenario,
        max_pv_kw=400.0,
        pv_step=200.0,
        max_battery_kwh=600.0,
        battery_step=300.0,
        strategy="tou",
    )
    assert opt.pv_grid == [0.0, 200.0, 400.0]
    assert opt.battery_grid == [0.0, 300.0, 600.0]
    assert len(opt.candidates) == 9
    assert len(opt.npv_matrix) == 3 and all(len(row) == 3 for row in opt.npv_matrix)

    best_npv = max(c.npv for c in opt.candidates)
    assert opt.best.npv == pytest.approx(best_npv)
    assert opt.best.npv >= 0.0  # the (0, 0) design is always available
    assert any(c.pv_kw == opt.best.pv_kw and c.battery_kwh == opt.best.battery_kwh
               for c in opt.candidates)
    flat = [v for row in opt.npv_matrix for v in row]
    assert sorted(flat) == sorted(c.npv for c in opt.candidates)

    # Independent re-evaluation of the winning design must match.
    pv_yield = pv_yield_profile(scenario.ghi_w_m2, scenario.temp_c, scenario.tech)
    again = evaluate_candidate(
        pv_kw=opt.best.pv_kw,
        battery_kwh=opt.best.battery_kwh,
        pv_yield=pv_yield,
        load_kw=scenario.load_kw,
        price=scenario.price_profile,
        feed_in_price=scenario.tariff.feed_in_price,
        periods=scenario.period_profile,
        tech=scenario.tech,
        finance=scenario.finance,
        strategy="tou",
    )
    assert again.npv == pytest.approx(opt.best.npv)
    assert again.summary.annual_savings == pytest.approx(opt.best.summary.annual_savings)


def test_run_analysis_pipeline_and_sensitivity_directions():
    scenario = load_scenario()
    res = run_analysis(
        scenario,
        strategy="tou",
        max_pv_kw=400.0,
        pv_step=200.0,
        max_battery_kwh=600.0,
        battery_step=300.0,
    )
    assert res.finance.npv == pytest.approx(res.best.npv)
    assert res.dispatch.series is not None
    assert len(res.dispatch.series["pv_kw"]) == scenario.n_hours

    rows = {(r.parameter, round(r.change, 2)): r for r in res.sensitivity}
    assert len(rows) == 9
    base = rows[("基准情形", 0.0)]
    assert base.delta_npv == 0.0

    assert rows[("电价", 0.2)].npv > base.npv > rows[("电价", -0.2)].npv
    assert rows[("辐照", 0.2)].npv > base.npv > rows[("辐照", -0.2)].npv
    assert rows[("光伏单价", 0.2)].npv < base.npv < rows[("光伏单价", -0.2)].npv
    assert rows[("储能单价", 0.2)].npv < base.npv < rows[("储能单价", -0.2)].npv

    # Uniform price scaling changes cash flows, not physical LCOE.
    assert rows[("电价", 0.2)].lcoe == pytest.approx(base.lcoe)
    # Higher irradiance yields more energy, hence lower LCOE.
    assert rows[("辐照", 0.2)].lcoe < base.lcoe < rows[("辐照", -0.2)].lcoe


def test_sensitivity_rows_are_consistent():
    scenario = load_scenario()
    opt = optimize(scenario, 400.0, 200.0, 600.0, 300.0, strategy="self_consumption")
    rows = sensitivity_analysis(scenario, opt.best.pv_kw, opt.best.battery_kwh,
                                strategy="self_consumption")
    base = rows[0]
    assert base.npv == pytest.approx(opt.best.npv)
    assert {r.parameter for r in rows} == {"基准情形", "电价", "光伏单价", "储能单价", "辐照"}
    for row in rows[1:]:
        assert row.delta_npv == pytest.approx(row.npv - base.npv)
