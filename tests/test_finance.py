import pytest

from pvstorage import FinanceParams, Summary, TechParams
from pvstorage.finance import _npv_at_rate, evaluate_finance


def _summary(pv_gen=100000.0, savings=50000.0):
    return Summary(
        pv_generation_kwh=pv_gen,
        load_kwh=0.0,
        pv_to_load_kwh=0.0,
        pv_to_battery_kwh=0.0,
        pv_export_kwh=0.0,
        pv_curtail_kwh=0.0,
        grid_to_load_kwh=0.0,
        grid_to_battery_kwh=0.0,
        battery_to_load_kwh=0.0,
        battery_charge_kwh=0.0,
        battery_discharge_kwh=0.0,
        grid_import_kwh=0.0,
        grid_export_kwh=0.0,
        baseline_cost=0.0,
        optimized_cost=0.0,
        annual_savings=savings,
        self_consumption_rate=0.0,
        self_sufficiency_rate=0.0,
        battery_cycles=0.0,
        peak_pv_kw=0.0,
        peak_grid_import_kw=0.0,
        stored_energy_start_kwh=0.0,
        stored_energy_end_kwh=0.0,
    )


def _annuity(rate, years):
    return (1.0 - (1.0 + rate) ** (-years)) / rate


def test_npv_matches_manual_calculation():
    tech = TechParams(pv_unit_cost=3000.0, om_rate=0.01, battery_replacement_year=0)
    fin = FinanceParams(lifetime_years=10, discount_rate=0.05, pv_degradation=0.0,
                        price_escalation=0.0, om_escalation=0.0)
    res = evaluate_finance(_summary(savings=50000.0), pv_kw=100.0, battery_kwh=0.0,
                           tech=tech, finance=fin)
    assert res.capex == pytest.approx(300000.0)
    assert res.year1_opex == pytest.approx(3000.0)
    expected = -300000.0 + (50000.0 - 3000.0) * _annuity(0.05, 10)
    assert res.npv == pytest.approx(expected, rel=1e-10)
    assert res.discounted_cost == pytest.approx(300000.0 + 3000.0 * _annuity(0.05, 10))


def test_battery_replacement_cashflow():
    tech = TechParams(pv_unit_cost=3000.0, battery_unit_cost=1000.0, om_rate=0.01,
                      battery_replacement_year=5, battery_replacement_cost_ratio=0.5)
    fin = FinanceParams(lifetime_years=10, discount_rate=0.05, pv_degradation=0.0,
                        price_escalation=0.0, om_escalation=0.0)
    res = evaluate_finance(_summary(savings=30000.0), pv_kw=0.0, battery_kwh=100.0,
                           tech=tech, finance=fin)
    assert res.capex == pytest.approx(100000.0)
    assert res.cashflows[4]["year"] == 5
    assert res.cashflows[4]["replacement"] == pytest.approx(50000.0)
    assert res.cashflows[3]["replacement"] == 0.0
    expected = (
        -100000.0
        + (30000.0 - 1000.0) * _annuity(0.05, 10)
        - 50000.0 / 1.05 ** 5
    )
    assert res.npv == pytest.approx(expected, rel=1e-10)


def test_payback_simple_and_discounted():
    tech = TechParams(pv_unit_cost=1000.0, om_rate=0.0, battery_replacement_year=0)
    fin = FinanceParams(lifetime_years=10, discount_rate=0.0, pv_degradation=0.0,
                        price_escalation=0.0, om_escalation=0.0)
    res = evaluate_finance(_summary(savings=25000.0), pv_kw=100.0, battery_kwh=0.0,
                           tech=tech, finance=fin)
    assert res.payback_simple == pytest.approx(4.0)
    assert res.payback_discounted == pytest.approx(4.0)

    fin5 = FinanceParams(lifetime_years=10, discount_rate=0.05, pv_degradation=0.0,
                         price_escalation=0.0, om_escalation=0.0)
    res5 = evaluate_finance(_summary(savings=25000.0), pv_kw=100.0, battery_kwh=0.0,
                            tech=tech, finance=fin5)
    cum4 = 25000.0 * _annuity(0.05, 4)
    year5_disc = 25000.0 / 1.05 ** 5
    expected = 4.0 + (100000.0 - cum4) / year5_disc
    assert res5.payback_simple == pytest.approx(4.0)
    assert res5.payback_discounted == pytest.approx(expected, rel=1e-9)
    assert res5.payback_discounted > res5.payback_simple


def test_lcoe_matches_manual_calculation():
    tech = TechParams(pv_unit_cost=3000.0, om_rate=0.0, battery_replacement_year=0)
    fin = FinanceParams(lifetime_years=20, discount_rate=0.05, pv_degradation=0.0,
                        price_escalation=0.0, om_escalation=0.0)
    res = evaluate_finance(_summary(pv_gen=1500000.0, savings=0.0), pv_kw=1000.0,
                           battery_kwh=0.0, tech=tech, finance=fin)
    expected = 3000000.0 / (1500000.0 * _annuity(0.05, 20))
    assert res.lcoe == pytest.approx(expected, rel=1e-10)


def test_irr_solves_npv_zero():
    tech = TechParams(pv_unit_cost=1000.0, om_rate=0.0, battery_replacement_year=0)
    fin = FinanceParams(lifetime_years=5, discount_rate=0.05, pv_degradation=0.0,
                        price_escalation=0.0, om_escalation=0.0)
    res = evaluate_finance(_summary(savings=25000.0), pv_kw=100.0, battery_kwh=0.0,
                           tech=tech, finance=fin)
    assert res.irr is not None
    assert 0.07 < res.irr < 0.09
    cf = [-100000.0] + [25000.0] * 5
    assert _npv_at_rate(cf, res.irr) == pytest.approx(0.0, abs=1e-6)


def test_cycle_life_accelerates_battery_replacement():
    tech = TechParams(pv_unit_cost=0.0, battery_unit_cost=1000.0, om_rate=0.0,
                      battery_replacement_year=12, battery_replacement_cost_ratio=0.5,
                      battery_cycle_life=5000)
    fin = FinanceParams(lifetime_years=15, discount_rate=0.05, pv_degradation=0.0,
                        price_escalation=0.0, om_escalation=0.0)
    summary = _summary(savings=50000.0)
    summary.battery_cycles = 1000.0  # 5000 / 1000 = 5 years < configured 12
    res = evaluate_finance(summary, pv_kw=0.0, battery_kwh=100.0, tech=tech, finance=fin)
    assert res.replacement_year == 5
    assert res.replacement_cost == pytest.approx(50000.0)
    assert res.cashflows[4]["replacement"] == pytest.approx(50000.0)

    summary.battery_cycles = 100.0  # 50 years > configured 12 -> keep 12
    res2 = evaluate_finance(summary, pv_kw=0.0, battery_kwh=100.0, tech=tech, finance=fin)
    assert res2.replacement_year == 12

    summary.battery_cycles = 1000.0
    res3 = evaluate_finance(summary, pv_kw=0.0, battery_kwh=0.0, tech=tech, finance=fin)
    assert res3.replacement_year == 0
    assert res3.replacement_cost == 0.0


def test_zero_capacity_design_is_neutral():
    tech = TechParams()
    fin = FinanceParams()
    res = evaluate_finance(_summary(pv_gen=0.0, savings=0.0), pv_kw=0.0, battery_kwh=0.0,
                           tech=tech, finance=fin)
    assert res.npv == pytest.approx(0.0)
    assert res.irr is None
    assert res.lcoe is None
    assert res.payback_simple == 0.0
    assert res.payback_discounted == 0.0
