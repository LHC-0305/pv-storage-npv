import numpy as np
import pytest

from pvstorage import Scenario, Tariff, TechParams, pv_yield_profile, simulate, simulate_lp


def _tech(**kwargs):
    defaults = dict(
        performance_ratio=0.82,
        charge_efficiency=0.95,
        discharge_efficiency=0.95,
        max_c_rate=0.5,
        soc_min=0.10,
        soc_max=0.95,
        initial_soc=0.50,
    )
    defaults.update(kwargs)
    return TechParams(**defaults)


def _two_day_case():
    n = 48
    load = np.zeros(n)
    load[19] = 100.0
    load[24 + 19] = 100.0
    tariff = Tariff(
        mode="tou",
        flat_price=0.65,
        peak_price=1.05,
        valley_price=0.30,
        feed_in_price=0.35,
        peak_hours=((18, 21),),
        valley_hours=((0, 7),),
    )
    return n, load, tariff


def test_lp_exact_tou_benchmark():
    n, load, tariff = _two_day_case()
    tech = _tech(
        charge_efficiency=1.0,
        discharge_efficiency=1.0,
        max_c_rate=1.0,
        soc_min=0.0,
        soc_max=1.0,
        initial_soc=0.0,
    )
    res = simulate_lp(
        pv_kw=0.0,
        battery_kwh=100.0,
        pv_yield=np.zeros(n),
        load_kw=load,
        price=tariff.price_profile(n),
        feed_in_price=tariff.feed_in_price,
        periods=tariff.period_profile(n),
        tech=tech,
        keep_series=True,
    )
    s = res.summary
    # Each day: charge 100 kWh at valley (30 CNY), discharge 100 kWh at peak
    # (avoids 105 CNY). Two days -> 2 * (105 - 30) = 150 CNY.
    assert s.annual_savings == pytest.approx(150.0, abs=1e-6)
    assert s.stored_energy_end_kwh >= s.stored_energy_start_kwh - 1e-6

    heuristic = simulate(
        pv_kw=0.0,
        battery_kwh=100.0,
        pv_yield=np.zeros(n),
        load_kw=load,
        price=tariff.price_profile(n),
        feed_in_price=tariff.feed_in_price,
        periods=tariff.period_profile(n),
        tech=tech,
        strategy="tou",
    )
    assert heuristic.summary.annual_savings == pytest.approx(150.0, abs=1e-6)
    assert s.load_kwh == pytest.approx(
        s.pv_to_load_kwh + s.battery_to_load_kwh + s.grid_to_load_kwh, rel=1e-6
    )
    assert res.series["soc"].min() >= -1e-6
    assert res.series["soc"].max() <= 1.0 + 1e-6


def _medium_case():
    n = 96
    day = np.array(
        [0, 0, 0, 0, 0, 0, 50, 200, 450, 700, 850, 900,
         850, 700, 450, 200, 50, 0, 0, 0, 0, 0, 0, 0], dtype=float
    )
    ghi = np.tile(day, 4)
    temp = np.full(n, 20.0)
    rng = np.random.default_rng(11)
    load = 80 + 60 * rng.random(n)
    tariff = Tariff()
    scenario = Scenario("lp-test", ghi, temp, load, tariff=tariff, tech=_tech())
    pv_yield = pv_yield_profile(ghi, temp, scenario.tech)
    return scenario, pv_yield


def test_lp_is_at_least_as_good_as_heuristics_and_conserves_energy():
    scenario, pv_yield = _medium_case()
    price = scenario.price_profile
    periods = scenario.period_profile
    lp = simulate_lp(
        pv_kw=80.0,
        battery_kwh=200.0,
        pv_yield=pv_yield,
        load_kw=scenario.load_kw,
        price=price,
        feed_in_price=scenario.tariff.feed_in_price,
        periods=periods,
        tech=scenario.tech,
        keep_series=True,
    )
    for strategy in ("tou", "self_consumption"):
        h = simulate(
            pv_kw=80.0,
            battery_kwh=200.0,
            pv_yield=pv_yield,
            load_kw=scenario.load_kw,
            price=price,
            feed_in_price=scenario.tariff.feed_in_price,
            periods=periods,
            tech=scenario.tech,
            strategy=strategy,
        )
        assert lp.summary.annual_savings >= h.summary.annual_savings - 1e-5

    s = lp.summary
    assert s.pv_generation_kwh == pytest.approx(
        s.pv_to_load_kwh + s.pv_to_battery_kwh + s.pv_export_kwh + s.pv_curtail_kwh,
        rel=1e-6,
    )
    assert s.load_kwh == pytest.approx(
        s.pv_to_load_kwh + s.battery_to_load_kwh + s.grid_to_load_kwh, rel=1e-6
    )
    assert s.grid_import_kwh == pytest.approx(
        s.grid_to_load_kwh + s.grid_to_battery_kwh, rel=1e-6
    )
    assert s.stored_energy_end_kwh >= s.stored_energy_start_kwh - 1e-5
    assert s.stored_energy_end_kwh <= 200.0 * (0.95 - 0.10) + 1e-5

    series = lp.series
    assert series["soc"].min() >= scenario.tech.soc_min - 1e-5
    assert series["soc"].max() <= scenario.tech.soc_max + 1e-5
    charge = series["pv_to_battery_kw"] + series["grid_to_battery_kw"]
    assert charge.max() <= 200.0 * scenario.tech.max_c_rate + 1e-4
    assert series["battery_to_load_kw"].max() <= 200.0 * scenario.tech.max_c_rate + 1e-4
    assert np.all(charge >= -1e-8)
    assert np.all(series["battery_to_load_kw"] >= -1e-8)


def test_lp_zero_battery_fast_path():
    n = 24
    pv_yield = np.full(n, 0.5)
    load = np.full(n, 10.0)
    price = np.full(n, 0.6)
    tech = _tech()
    res = simulate_lp(
        pv_kw=30.0,
        battery_kwh=0.0,
        pv_yield=pv_yield,
        load_kw=load,
        price=price,
        feed_in_price=0.3,
        periods=None,
        tech=tech,
        keep_series=True,
    )
    s = res.summary
    # PV = 15 kWh/h, load = 10 kWh/h -> direct 10, export 5.
    assert s.pv_generation_kwh == pytest.approx(360.0)
    assert s.pv_to_load_kwh == pytest.approx(240.0)
    assert s.pv_export_kwh == pytest.approx(120.0)
    assert s.grid_import_kwh == pytest.approx(0.0)
    assert s.annual_savings == pytest.approx(240 * 0.6 + 120 * 0.3)
    assert s.battery_cycles == 0.0


def test_lp_negative_feed_in_curtails_surplus():
    n = 24
    pv_yield = np.full(n, 1.0)
    load = np.full(n, 10.0)
    price = np.full(n, 0.6)
    tech = _tech()
    res = simulate_lp(
        pv_kw=20.0,
        battery_kwh=0.0,
        pv_yield=pv_yield,
        load_kw=load,
        price=price,
        feed_in_price=-0.1,
        periods=None,
        tech=tech,
    )
    s = res.summary
    assert s.pv_export_kwh == pytest.approx(0.0)
    assert s.pv_curtail_kwh == pytest.approx(240.0)
    assert s.annual_savings == pytest.approx(240 * 0.6)
