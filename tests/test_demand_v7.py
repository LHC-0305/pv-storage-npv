from dataclasses import replace

import numpy as np
import pytest

from pvstorage import (
    Scenario,
    Tariff,
    TechParams,
    load_scenario,
    simulate,
    simulate_lp,
)
from pvstorage.demand import month_index, monthly_peaks
from pvstorage.joint_lp import optimize_joint_lp


def _two_month_scenario():
    """48 h across Jan/Feb 2023: flat load 50, monthly peaks at noon."""
    n = 48
    ghi = np.zeros(n)
    load = np.full(n, 50.0)
    load[12] = 100.0   # Jan noon (flat period)
    load[24 + 12] = 80.0  # Feb noon (flat period)
    timestamps = np.array(
        [f"2023-01-01 {h:02d}:00" for h in range(24)]
        + [f"2023-02-01 {h:02d}:00" for h in range(24)]
    )
    tariff = Tariff(
        mode="tou", flat_price=0.6, peak_price=1.0, valley_price=0.3,
        peak_hours=((18, 19),), valley_hours=((0, 1),),
        feed_in_price=0.0, demand_charge_rate=50.0,
    )
    tech = TechParams(
        charge_efficiency=1.0, discharge_efficiency=1.0, max_c_rate=1.0,
        soc_min=0.0, soc_max=1.0, initial_soc=1.0,
        battery_replacement_year=0, battery_cycle_life=0,
    )
    return Scenario(
        "demand-test", ghi, np.full(n, 20.0), load,
        tariff=tariff, tech=tech, timestamps=timestamps,
    )


def test_month_index_and_monthly_peaks():
    sc = load_scenario()
    assert sc.months is not None
    assert set(np.unique(sc.months).tolist()) == set(range(12))
    assert len(sc.months) == sc.n_hours

    assert month_index(None, 24) is None
    fallback = month_index(None, 8760)
    assert fallback is not None and set(np.unique(fallback).tolist()) == set(range(12))

    peaks = monthly_peaks(np.array([1.0, 5.0, 3.0, 2.0]), np.array([0, 0, 1, 1]))
    assert peaks.tolist() == [5.0, 3.0]


def test_true_monthly_demand_charge_and_fallback():
    sc = _two_month_scenario()
    common = dict(
        pv_kw=0.0, battery_kwh=300.0, pv_yield=np.zeros(sc.n_hours),
        load_kw=sc.load_kw, price=sc.price_profile, feed_in_price=0.0,
        periods=sc.period_profile, tech=sc.tech, strategy="tou",
    )
    base = simulate(**common, demand_charge_rate=0.0, months=sc.months).summary
    monthly = simulate(**common, demand_charge_rate=50.0, months=sc.months).summary
    legacy = simulate(**common, demand_charge_rate=50.0, months=None).summary

    # Baseline monthly peaks: Jan 100 kW, Feb 80 kW -> 180 * 50 = 9,000 CNY.
    assert monthly.baseline_demand_cost == pytest.approx(9000.0)
    # Demand-aware rule shaves the top 15%: Jan to 85 kW, Feb to 68 kW.
    assert monthly.optimized_demand_cost == pytest.approx((85.0 + 68.0) * 50.0)
    # Demand saving is exactly (180 - 153) kW * 50 = 1,350 CNY; the rest is
    # extra energy saving from noon shaving (+16.2 CNY) and valley charging.
    demand_saving = monthly.baseline_demand_cost - monthly.optimized_demand_cost
    assert demand_saving == pytest.approx(1350.0)
    extra = monthly.annual_savings - base.annual_savings
    assert extra >= 1350.0 + 16.2 - 1e-6
    assert extra <= 1350.0 + 40.0

    # Without a calendar index the legacy 12 x annual-peak approximation applies.
    assert legacy.baseline_demand_cost == pytest.approx(12.0 * 100.0 * 50.0)
    assert legacy.optimized_demand_cost == pytest.approx(12.0 * 100.0 * 50.0)


def test_default_demand_zero_ignores_months():
    sc = _two_month_scenario()
    a = simulate(
        0.0, 300.0, np.zeros(sc.n_hours), sc.load_kw, sc.price_profile, 0.0,
        sc.period_profile, sc.tech, strategy="tou", demand_charge_rate=0.0,
        months=sc.months,
    ).summary
    b = simulate(
        0.0, 300.0, np.zeros(sc.n_hours), sc.load_kw, sc.price_profile, 0.0,
        sc.period_profile, sc.tech, strategy="tou", demand_charge_rate=0.0,
        months=None,
    ).summary
    assert a.annual_savings == pytest.approx(b.annual_savings)
    assert a.baseline_demand_cost == 0.0 and a.optimized_demand_cost == 0.0


def test_lp_monthly_demand_charge_beats_rule_peak():
    sc = _two_month_scenario()
    rule = simulate(
        0.0, 300.0, np.zeros(sc.n_hours), sc.load_kw, sc.price_profile, 0.0,
        sc.period_profile, sc.tech, strategy="tou", demand_charge_rate=50.0,
        months=sc.months,
    ).summary
    lp = simulate_lp(
        0.0, 300.0, np.zeros(sc.n_hours), sc.load_kw, sc.price_profile, 0.0,
        sc.period_profile, sc.tech, keep_series=True, demand_charge_rate=50.0,
        months=sc.months,
    ).summary
    assert lp.baseline_demand_cost == pytest.approx(9000.0)
    assert lp.optimized_demand_cost <= rule.optimized_demand_cost + 1e-6
    assert lp.annual_savings >= rule.annual_savings - 1e-6


def test_joint_lp_monthly_demand_increases_value():
    sc = _two_month_scenario()
    sc_nodem = _two_month_scenario()
    sc_nodem.tariff = replace(sc_nodem.tariff, demand_charge_rate=0.0)
    jl_dem = optimize_joint_lp(
        sc, max_pv_kw=0.0, max_battery_kwh=300.0, method="highs-ipm",
        battery_step=50.0, time_limit=30.0,
    )
    jl_nodem = optimize_joint_lp(
        sc_nodem, max_pv_kw=0.0, max_battery_kwh=300.0, method="highs-ipm",
        battery_step=50.0, time_limit=30.0,
    )
    assert jl_dem.summary.baseline_demand_cost == pytest.approx(9000.0)
    assert jl_dem.summary.optimized_demand_cost <= jl_dem.summary.baseline_demand_cost
    assert jl_dem.finance.npv >= jl_nodem.finance.npv - 1e-6
    assert jl_dem.pv_kw == 0.0
    assert jl_dem.battery_kwh % 50.0 == 0.0
