import numpy as np
import pytest

from pvstorage import (
    FinanceParams,
    Scenario,
    Tariff,
    TechParams,
    evaluate_finance,
    evaluate_year_by_year,
    optimize,
    optimize_joint_lp,
    parse_hour_ranges,
    pv_yield_profile,
    simulate,
)


def _medium_scenario(demand_rate=0.0, **tech_kwargs):
    n = 96
    day = np.array(
        [0, 0, 0, 0, 0, 0, 50, 200, 450, 700, 850, 900,
         850, 700, 450, 200, 50, 0, 0, 0, 0, 0, 0, 0], dtype=float
    )
    ghi = np.tile(day, 4)
    temp = np.full(n, 20.0)
    rng = np.random.default_rng(11)
    load = 80 + 60 * rng.random(n)
    tech_defaults = dict(
        charge_efficiency=0.95,
        discharge_efficiency=0.95,
        max_c_rate=0.5,
        soc_min=0.10,
        soc_max=0.95,
        initial_soc=0.50,
        battery_replacement_year=0,
        battery_cycle_life=0,
    )
    tech_defaults.update(tech_kwargs)
    tariff = Tariff(demand_charge_rate=demand_rate)
    return Scenario(
        "advanced-test", ghi, temp, load, tariff=tariff, tech=TechParams(**tech_defaults)
    )


def test_parse_hour_ranges_normalises_and_validates():
    assert parse_hour_ranges("10-12, 18-21") == ((10, 12), (18, 21))
    assert parse_hour_ranges("10–12，18-21；0-7") == ((10, 12), (18, 21), (0, 7))
    assert parse_hour_ranges("") == ()
    assert parse_hour_ranges("  ") == ()
    with pytest.raises(ValueError):
        parse_hour_ranges("10")
    with pytest.raises(ValueError):
        parse_hour_ranges("12-10")
    with pytest.raises(ValueError):
        parse_hour_ranges("0-25")
    with pytest.raises(ValueError):
        parse_hour_ranges("abc-def")


def test_demand_charge_reduces_optimized_cost_and_validates():
    n = 24
    load = np.zeros(n)
    load[19] = 100.0
    tech = TechParams(
        charge_efficiency=1.0, discharge_efficiency=1.0, max_c_rate=1.0,
        soc_min=0.0, soc_max=1.0, initial_soc=1.0,
        battery_replacement_year=0, battery_cycle_life=0,
    )
    price = np.full(n, 0.6)

    def run(rate):
        tariff = Tariff(
            mode="tou", flat_price=0.6, peak_price=1.05, valley_price=0.30,
            peak_hours=((18, 21),), valley_hours=((0, 7),),
            demand_charge_rate=rate,
        )
        return simulate(
            pv_kw=0.0, battery_kwh=100.0, pv_yield=np.zeros(n), load_kw=load,
            price=tariff.price_profile(n), feed_in_price=0.35,
            periods=tariff.period_profile(n), tech=tech, strategy="tou",
            demand_charge_rate=rate,
        ).summary

    base = run(0.0)
    with_demand = run(50.0)
    # Battery discharges at the single peak hour -> optimized peak grid import = 0.
    # Baseline demand charge = 100 kW * 50 CNY/kW/month * 12 = 60,000 CNY.
    assert with_demand.annual_savings - base.annual_savings == pytest.approx(60000.0)
    assert with_demand.baseline_cost - base.baseline_cost == pytest.approx(60000.0)
    with pytest.raises(ValueError):
        Tariff(demand_charge_rate=-1.0).validate()


def test_joint_lp_dominates_grid_search_and_conserves_energy():
    scenario = _medium_scenario()
    opt = optimize(
        scenario, max_pv_kw=80.0, pv_step=40.0,
        max_battery_kwh=200.0, battery_step=100.0, strategy="tou",
    )
    joint = optimize_joint_lp(scenario, max_pv_kw=80.0, max_battery_kwh=200.0,
                              method="highs-ipm")
    assert joint.finance.npv >= opt.best.npv - 1e-4
    assert 0.0 <= joint.pv_kw <= 80.0 + 1e-6
    assert 0.0 <= joint.battery_kwh <= 200.0 + 1e-6

    s = joint.summary
    assert s.pv_generation_kwh == pytest.approx(
        s.pv_to_load_kwh + s.pv_to_battery_kwh + s.pv_export_kwh + s.pv_curtail_kwh,
        rel=1e-5,
    )
    assert s.load_kwh == pytest.approx(
        s.pv_to_load_kwh + s.battery_to_load_kwh + s.grid_to_load_kwh, rel=1e-5
    )
    assert s.grid_import_kwh == pytest.approx(
        s.grid_to_load_kwh + s.grid_to_battery_kwh, rel=1e-5
    )
    series = joint.dispatch.series
    assert len(series["pv_kw"]) == scenario.n_hours
    if joint.battery_kwh > 1e-6:
        assert series["soc"].min() >= scenario.tech.soc_min - 1e-4
        assert series["soc"].max() <= scenario.tech.soc_max + 1e-4
        assert series["battery_to_load_kw"].max() <= (
            joint.battery_kwh * scenario.tech.max_c_rate + 1e-3
        )
        assert s.stored_energy_end_kwh >= s.stored_energy_start_kwh - 1e-3


def test_joint_lp_handles_demand_charge():
    scenario = _medium_scenario(demand_rate=30.0)
    opt = optimize(
        scenario, max_pv_kw=80.0, pv_step=40.0,
        max_battery_kwh=200.0, battery_step=100.0, strategy="tou",
    )
    joint = optimize_joint_lp(scenario, max_pv_kw=80.0, max_battery_kwh=200.0,
                              method="highs-ipm")
    assert joint.finance.npv >= opt.best.npv - 1e-4
    assert joint.summary.baseline_cost > 0


def test_year_by_year_matches_approximation_without_degradation():
    scenario = _medium_scenario()
    scenario = Scenario(
        "yby-test", scenario.ghi_w_m2, scenario.temp_c, scenario.load_kw,
        tariff=scenario.tariff, tech=scenario.tech,
        finance=FinanceParams(
            lifetime_years=5, discount_rate=0.05, pv_degradation=0.0,
            battery_degradation=0.0, price_escalation=0.0, om_escalation=0.0,
        ),
    )
    pv_kw, batt = 40.0, 100.0
    y = pv_yield_profile(scenario.ghi_w_m2, scenario.temp_c, scenario.tech)
    d = simulate(
        pv_kw, batt, y, scenario.load_kw, scenario.price_profile,
        scenario.tariff.feed_in_price, scenario.period_profile, scenario.tech,
        strategy="tou",
    )
    fin = evaluate_finance(d.summary, pv_kw, batt, scenario.tech, scenario.finance)
    yby = evaluate_year_by_year(
        scenario, pv_kw, batt, strategy="tou",
        replacement_year=fin.replacement_year, replacement_cost=fin.replacement_cost,
    )
    assert yby.npv == pytest.approx(fin.npv, rel=1e-6)
    assert len(yby.annual_savings) == 5
    assert yby.annual_savings == pytest.approx([d.summary.annual_savings] * 5, rel=1e-9)
    assert yby.cashflows[-1]["cumulative_discounted_cf"] == pytest.approx(yby.npv, rel=1e-9)


def test_year_by_year_detects_degradation_and_replacement():
    scenario = _medium_scenario()
    scenario = Scenario(
        "yby-deg", scenario.ghi_w_m2, scenario.temp_c, scenario.load_kw,
        tariff=scenario.tariff, tech=scenario.tech,
        finance=FinanceParams(
            lifetime_years=6, discount_rate=0.06, pv_degradation=0.02,
            battery_degradation=0.05, price_escalation=0.0, om_escalation=0.02,
        ),
    )
    pv_kw, batt = 40.0, 100.0
    y = pv_yield_profile(scenario.ghi_w_m2, scenario.temp_c, scenario.tech)
    d = simulate(
        pv_kw, batt, y, scenario.load_kw, scenario.price_profile,
        scenario.tariff.feed_in_price, scenario.period_profile, scenario.tech,
        strategy="tou",
    )
    fin = evaluate_finance(d.summary, pv_kw, batt, scenario.tech, scenario.finance)
    yby = evaluate_year_by_year(
        scenario, pv_kw, batt, strategy="tou",
        replacement_year=fin.replacement_year, replacement_cost=fin.replacement_cost,
    )
    assert len(yby.cashflows) == 6
    assert yby.npv != pytest.approx(fin.npv)
    # A battery replacement cash flow appears in the replacement year.
    if 0 < fin.replacement_year <= 6:
        assert yby.cashflows[fin.replacement_year - 1]["replacement"] == pytest.approx(
            fin.replacement_cost
        )
