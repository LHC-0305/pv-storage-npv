from io import BytesIO

import numpy as np
import pytest
from openpyxl import load_workbook

from pvstorage import (
    Scenario,
    Tariff,
    TechParams,
    build_excel_bytes,
    build_markdown_report,
    run_analysis,
    run_full_grid_robust_sizing,
    simulate,
    simulate_lp,
    simulate_mpc,
)
from pvstorage.simulate import pv_yield_profile, simulate_batch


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
        "v8-test", ghi, np.full(n, 20.0), load, tariff=tariff, tech=tech,
        timestamps=timestamps,
    )


def test_simulate_batch_matches_simulate():
    sc = _scenario()
    y = pv_yield_profile(sc.effective_irradiance, sc.temp_c, sc.tech)
    pv = np.array([0.0, 40.0, 80.0, 40.0])
    bat = np.array([0.0, 100.0, 200.0, 100.0])
    for strategy in ("tou", "self_consumption"):
        batch = simulate_batch(
            pv, bat, y, sc.load_kw, sc.price_profile, sc.tariff.feed_in_price,
            sc.period_profile, sc.tech, strategy,
        )
        for j, (p, b) in enumerate(zip(pv, bat)):
            s = simulate(
                p, b, y, sc.load_kw, sc.price_profile, sc.tariff.feed_in_price,
                sc.period_profile, sc.tech, strategy,
            ).summary
            assert batch["annual_savings"][j] == pytest.approx(s.annual_savings, abs=1e-6)
            assert batch["battery_cycles"][j] == pytest.approx(s.battery_cycles, abs=1e-6)
            assert batch["grid_import_kwh"][j] == pytest.approx(s.grid_import_kwh, abs=1e-6)
            assert batch["self_consumption_rate"][j] == pytest.approx(s.self_consumption_rate, abs=1e-6)
            assert batch["self_sufficiency_rate"][j] == pytest.approx(s.self_sufficiency_rate, abs=1e-6)
    with pytest.raises(ValueError):
        simulate_batch(pv, bat[:-1], y, sc.load_kw, sc.price_profile, 0.35,
                       sc.period_profile, sc.tech, "tou")


def test_full_grid_robust_sizing():
    sc = _scenario()
    rs = run_full_grid_robust_sizing(
        sc, [0.0, 40.0, 80.0], [0.0, 100.0, 200.0], n_samples=6, seed=1,
    )
    assert rs.full_grid is True
    assert len(rs.candidates) == 9
    assert rs.deterministic in rs.candidates
    assert rs.best_mean in rs.candidates
    assert rs.best_cvar in rs.candidates
    for r in rs.candidates:
        assert r.cvar5_npv <= r.p5_npv + 1e-6
        assert r.p5_npv <= r.p50_npv + 1e-6
        assert r.p50_npv <= r.p95_npv + 1e-6
        assert 0.0 <= r.prob_positive <= 1.0

    zero = run_full_grid_robust_sizing(
        sc, [0.0, 40.0], [0.0, 100.0], n_samples=4, seed=2,
        price_sigma=0.0, pv_cost_sigma=0.0, battery_cost_sigma=0.0,
        irradiance_sigma=0.0, load_sigma=0.0,
    )
    for r in zero.candidates:
        assert r.std_npv == pytest.approx(0.0, abs=1e-6)
        assert r.mean_npv == pytest.approx(r.base_npv, rel=1e-9)

    sc_dem = _scenario()
    sc_dem.tariff = Tariff(
        mode="tou", flat_price=0.62, peak_price=1.05, valley_price=0.30,
        peak_hours=((10, 12), (18, 21)), valley_hours=((23, 24), (0, 7)),
        feed_in_price=0.35, demand_charge_rate=40.0,
    )
    with pytest.raises(ValueError):
        run_full_grid_robust_sizing(sc_dem, [0.0, 40.0], [0.0, 100.0], n_samples=2)


def test_mpc_dispatch_energy_balance_and_bounds():
    sc = _scenario()
    y = pv_yield_profile(sc.effective_irradiance, sc.temp_c, sc.tech)
    mpc = simulate_mpc(
        80.0, 100.0, y, sc.load_kw, sc.price_profile, sc.tariff.feed_in_price,
        sc.period_profile, sc.tech, keep_series=True,
    )
    s = mpc.summary
    assert s.pv_to_load_kwh + s.pv_to_battery_kwh + s.pv_export_kwh == pytest.approx(
        s.pv_generation_kwh, abs=1e-6
    )
    assert s.pv_to_load_kwh + s.battery_to_load_kwh + s.grid_to_load_kwh == pytest.approx(
        s.load_kwh, abs=1e-6
    )
    soc = mpc.series["soc"]
    assert soc.min() >= sc.tech.soc_min - 1e-6
    assert soc.max() <= sc.tech.soc_max + 1e-6
    assert s.stored_energy_end_kwh >= s.stored_energy_start_kwh - 1e-6

    rule = simulate(
        80.0, 100.0, y, sc.load_kw, sc.price_profile, sc.tariff.feed_in_price,
        sc.period_profile, sc.tech, strategy="tou",
    ).summary
    lp = simulate_lp(
        80.0, 100.0, y, sc.load_kw, sc.price_profile, sc.tariff.feed_in_price,
        sc.period_profile, sc.tech, keep_series=False,
    ).summary
    assert s.annual_savings >= rule.annual_savings - 1e-4
    assert s.annual_savings <= lp.annual_savings + 1e-4

    no_batt = simulate_mpc(
        80.0, 0.0, y, sc.load_kw, sc.price_profile, sc.tariff.feed_in_price,
        sc.period_profile, sc.tech,
    ).summary
    sc_ref = simulate(
        80.0, 0.0, y, sc.load_kw, sc.price_profile, sc.tariff.feed_in_price,
        sc.period_profile, sc.tech, strategy="self_consumption",
    ).summary
    assert no_batt.annual_savings == pytest.approx(sc_ref.annual_savings)


def test_run_analysis_includes_mpc_and_exports():
    sc = _scenario()
    res = run_analysis(
        sc, strategy="tou",
        max_pv_kw=80.0, pv_step=40.0,
        max_battery_kwh=200.0, battery_step=100.0,
    )
    assert res.mpc_dispatch is not None
    assert res.mpc_finance is not None
    assert np.isfinite(res.mpc_finance.npv)
    assert res.mpc_dispatch.summary.annual_savings <= (
        res.lp_dispatch.summary.annual_savings + 1e-4
    )
    report = build_markdown_report(res, sc)
    assert "日前滚动 MPC" in report
    data = build_excel_bytes(res, sc)
    wb = load_workbook(BytesIO(data), read_only=True)
    rows = list(wb["调度对照"].iter_rows(values_only=True))
    assert any("日前滚动 MPC" in str(c) for r in rows if r for c in r if c is not None)
    wb.close()
