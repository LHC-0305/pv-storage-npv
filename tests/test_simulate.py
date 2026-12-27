import numpy as np
import pytest

from pvstorage import Scenario, Tariff, TechParams, pv_yield_profile, simulate


def _base_tech(**kwargs):
    defaults = dict(
        pv_unit_cost=3200.0,
        battery_unit_cost=1000.0,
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


def test_pv_yield_temperature_derating():
    ghi = np.array([0.0, 1000.0])
    temp = np.array([25.0, 25.0])
    tech = _base_tech()
    y = pv_yield_profile(ghi, temp, tech)
    assert y[0] == 0.0
    tcell = 25.0 + (tech.noct_c - 20.0) / 800.0 * 1000.0
    expected = tech.performance_ratio * (1 + tech.temp_coeff_per_c * (tcell - 25.0))
    assert y[1] == pytest.approx(expected, rel=1e-9)
    # Without temperature data no temperature derating is applied.
    y_no_temp = pv_yield_profile(ghi, None, tech)
    assert y_no_temp[1] == pytest.approx(tech.performance_ratio)


def test_energy_conservation_and_bounds():
    n = 48
    rng = np.random.default_rng(7)
    ghi = np.tile(np.array([0, 0, 0, 0, 0, 0, 50, 200, 450, 700, 850, 900,
                            850, 700, 450, 200, 50, 0, 0, 0, 0, 0, 0, 0]), 2).astype(float)
    temp = np.full(n, 20.0)
    load = 100 + 60 * rng.random(n)
    tariff = Tariff()
    scenario = Scenario(
        name="test",
        ghi_w_m2=ghi,
        temp_c=temp,
        load_kw=load,
        tariff=tariff,
        tech=_base_tech(),
    )
    pv_yield = pv_yield_profile(ghi, temp, scenario.tech)
    for strategy in ("self_consumption", "tou"):
        res = simulate(
            pv_kw=80.0,
            battery_kwh=200.0,
            pv_yield=pv_yield,
            load_kw=load,
            price=scenario.price_profile,
            feed_in_price=tariff.feed_in_price,
            periods=scenario.period_profile,
            tech=scenario.tech,
            strategy=strategy,
            keep_series=True,
        )
        s = res.summary
        assert s.pv_generation_kwh == pytest.approx(
            s.pv_to_load_kwh + s.pv_to_battery_kwh + s.pv_export_kwh + s.pv_curtail_kwh,
            rel=1e-9,
        )
        assert s.load_kwh == pytest.approx(
            s.pv_to_load_kwh + s.battery_to_load_kwh + s.grid_to_load_kwh, rel=1e-9
        )
        assert s.grid_import_kwh == pytest.approx(
            s.grid_to_load_kwh + s.grid_to_battery_kwh, rel=1e-9
        )
        assert s.battery_charge_kwh == pytest.approx(
            s.pv_to_battery_kwh + s.grid_to_battery_kwh, rel=1e-9
        )
        assert s.stored_energy_end_kwh - s.stored_energy_start_kwh == pytest.approx(
            s.battery_charge_kwh * scenario.tech.charge_efficiency
            - s.battery_discharge_kwh / scenario.tech.discharge_efficiency,
            rel=1e-9,
        )
        assert s.annual_savings == pytest.approx(s.baseline_cost - s.optimized_cost, rel=1e-9)
        assert 0.0 <= s.self_consumption_rate <= 1.0
        assert 0.0 <= s.self_sufficiency_rate <= 1.0

        series = res.series
        assert series is not None
        usable = 200.0 * (scenario.tech.soc_max - scenario.tech.soc_min)
        max_power = 200.0 * scenario.tech.max_c_rate
        assert series["soc"].min() >= scenario.tech.soc_min - 1e-9
        assert series["soc"].max() <= scenario.tech.soc_max + 1e-9
        charge = series["pv_to_battery_kw"] + series["grid_to_battery_kw"]
        discharge = series["battery_to_load_kw"]
        assert charge.max() <= max_power + 1e-9
        assert discharge.max() <= max_power + 1e-9
        assert np.all(charge >= -1e-12) and np.all(discharge >= -1e-12)
        # No simultaneous charging and discharging in the same hour.
        assert np.all((charge <= 1e-12) | (discharge <= 1e-12))
        assert s.battery_to_load_kwh <= usable * len(load) + 1e-9


def test_pv_matches_load_exactly():
    n = 24
    pv_yield = np.ones(n)  # 1 kWh per kW per hour
    load = np.full(n, 10.0)
    price = np.full(n, 0.6)
    tech = _base_tech()
    res = simulate(
        pv_kw=10.0,
        battery_kwh=0.0,
        pv_yield=pv_yield,
        load_kw=load,
        price=price,
        feed_in_price=0.3,
        periods=None,
        tech=tech,
        strategy="self_consumption",
    )
    s = res.summary
    assert s.pv_generation_kwh == pytest.approx(240.0)
    assert s.pv_to_load_kwh == pytest.approx(240.0)
    assert s.grid_import_kwh == pytest.approx(0.0)
    assert s.pv_export_kwh == pytest.approx(0.0)
    assert s.annual_savings == pytest.approx(240.0 * 0.6)
    assert s.self_consumption_rate == pytest.approx(1.0)
    assert s.self_sufficiency_rate == pytest.approx(1.0)


def _tou_48h_data():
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


def test_tou_arbitrage_exact():
    n, load, tariff = _tou_48h_data()
    tech = _base_tech(
        charge_efficiency=1.0,
        discharge_efficiency=1.0,
        max_c_rate=1.0,
        soc_min=0.0,
        soc_max=1.0,
        initial_soc=1.0,
    )
    res = simulate(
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
    s = res.summary
    # Day 1: battery starts full, discharges 100 kWh at peak -> avoids 105 CNY.
    # Day 2: charges 100 kWh at valley (30 CNY), discharges 100 kWh at peak (105 CNY).
    assert s.battery_to_load_kwh == pytest.approx(200.0)
    assert s.grid_to_battery_kwh == pytest.approx(100.0)
    assert s.grid_to_load_kwh == pytest.approx(0.0)
    assert s.annual_savings == pytest.approx(180.0)
    assert s.battery_cycles == pytest.approx(2.0)
    assert s.self_sufficiency_rate == pytest.approx(1.0)


def test_self_consumption_strategy_never_grid_charges():
    n, load, tariff = _tou_48h_data()
    tech = _base_tech(
        charge_efficiency=1.0,
        discharge_efficiency=1.0,
        max_c_rate=1.0,
        soc_min=0.0,
        soc_max=1.0,
        initial_soc=1.0,
    )
    res = simulate(
        pv_kw=0.0,
        battery_kwh=100.0,
        pv_yield=np.zeros(n),
        load_kw=load,
        price=tariff.price_profile(n),
        feed_in_price=tariff.feed_in_price,
        periods=tariff.period_profile(n),
        tech=tech,
        strategy="self_consumption",
    )
    s = res.summary
    assert s.grid_to_battery_kwh == pytest.approx(0.0)
    assert s.battery_to_load_kwh == pytest.approx(100.0)
    assert s.annual_savings == pytest.approx(105.0)


def test_tou_falls_back_to_self_consumption_on_flat_tariff():
    n = 24
    load = np.zeros(n)
    load[19] = 100.0
    tariff = Tariff(mode="flat", flat_price=0.6)
    tech = _base_tech(
        charge_efficiency=1.0,
        discharge_efficiency=1.0,
        max_c_rate=1.0,
        soc_min=0.0,
        soc_max=1.0,
        initial_soc=1.0,
    )
    res = simulate(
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
    assert res.summary.grid_to_battery_kwh == pytest.approx(0.0)
    assert res.summary.battery_to_load_kwh == pytest.approx(100.0)


def test_power_and_capacity_limits_bind():
    n = 24
    load = np.full(n, 100.0)
    pv_yield = np.full(n, 1.0)  # 1000 kWh/kW over the day
    tech = _base_tech(max_c_rate=0.5, soc_min=0.0, soc_max=1.0, initial_soc=0.0)
    res = simulate(
        pv_kw=500.0,
        battery_kwh=200.0,
        pv_yield=pv_yield,
        load_kw=load,
        price=np.full(n, 0.6),
        feed_in_price=0.3,
        periods=None,
        tech=tech,
        strategy="self_consumption",
        keep_series=True,
    )
    series = res.series
    assert series["pv_to_battery_kw"].max() == pytest.approx(100.0)  # 0.5C x 200 kWh
    assert series["soc"].max() == pytest.approx(1.0)
    assert res.summary.pv_export_kwh > 0


def test_invalid_arguments():
    tech = _base_tech()
    with pytest.raises(ValueError):
        simulate(-1.0, 0.0, np.zeros(24), np.zeros(24), np.ones(24), 0.3, None, tech)
    with pytest.raises(ValueError):
        simulate(1.0, 0.0, np.zeros(24), np.zeros(24), np.ones(24), 0.3, None, tech, "bad")
