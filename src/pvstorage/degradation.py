"""Year-by-year degradation simulation check for a chosen PV/battery design."""
from __future__ import annotations

from typing import Optional

from .finance import evaluate_finance
from .models import Scenario, YearByYearResult
from .simulate import pv_yield_profile, simulate


def evaluate_year_by_year(
    scenario: Scenario,
    pv_kw: float,
    battery_kwh: float,
    strategy: str = "tou",
    replacement_year: Optional[int] = None,
    replacement_cost: Optional[float] = None,
) -> YearByYearResult:
    """Re-simulate 8,760 hours for every project year with degradation.

    The main finance model applies ``(1 - pv_degradation)^(y-1)`` to the first
    year's savings.  This check instead runs the hourly dispatch for each year:

    - PV yield scales with ``(1 - pv_degradation)^(y-1)``;
    - battery capacity scales with ``(1 - battery_degradation)^(y-1)``;
    - after a battery replacement at year ``R``, capacity restarts from the new
      battery and degrades with ``(1 - battery_degradation)^(y-R-1)`` for y > R.

    It returns an independent NPV and annual cash-flow table, which is compared
    with the first-year approximation in the UI and report.
    """
    tech = scenario.tech
    finance = scenario.finance
    load = scenario.load_kw
    price = scenario.price_profile
    periods = scenario.period_profile
    feed_in = scenario.tariff.feed_in_price
    demand_rate = scenario.tariff.demand_charge_rate
    base_yield = pv_yield_profile(scenario.effective_irradiance, scenario.temp_c, tech)

    capex = pv_kw * tech.pv_unit_cost + battery_kwh * tech.battery_unit_cost
    year1_opex = tech.om_rate * capex

    if replacement_year is None or replacement_cost is None:
        base_dispatch = simulate(
            pv_kw, battery_kwh, base_yield, load, price, feed_in, periods, tech,
            strategy=strategy, demand_charge_rate=demand_rate, months=scenario.months,
        )
        base_fin = evaluate_finance(base_dispatch.summary, pv_kw, battery_kwh, tech, finance)
        replacement_year = base_fin.replacement_year
        replacement_cost = base_fin.replacement_cost

    n_years = finance.lifetime_years
    r = finance.discount_rate
    pv_deg = finance.pv_degradation
    batt_deg = finance.battery_degradation

    npv = -capex
    cumulative = -capex
    annual_savings: list[float] = []
    cashflows: list[dict[str, float]] = []

    for year in range(1, n_years + 1):
        pv_scale = (1.0 - pv_deg) ** (year - 1)
        if replacement_year and replacement_year > 0 and year > replacement_year:
            batt_years = year - replacement_year - 1
        else:
            batt_years = year - 1
        batt_kw = battery_kwh * (1.0 - batt_deg) ** batt_years

        dispatch = simulate(
            pv_kw=pv_kw,
            battery_kwh=batt_kw,
            pv_yield=base_yield * pv_scale,
            load_kw=load,
            price=price,
            feed_in_price=feed_in,
            periods=periods,
            tech=tech,
            strategy=strategy,
            demand_charge_rate=demand_rate,
            keep_series=False,
            months=scenario.months,
        )
        savings_y = (
            dispatch.summary.annual_savings
            * (1.0 + finance.price_escalation) ** (year - 1)
        )
        opex_y = year1_opex * (1.0 + finance.om_escalation) ** (year - 1)
        repl_y = (
            replacement_cost
            if (replacement_year and replacement_year > 0 and year == replacement_year)
            else 0.0
        )
        net_y = savings_y - opex_y - repl_y
        disc = 1.0 / (1.0 + r) ** year
        discounted = net_y * disc
        npv += discounted
        cumulative += net_y
        annual_savings.append(savings_y)
        cashflows.append(
            {
                "year": year,
                "savings": savings_y,
                "opex": opex_y,
                "replacement": repl_y,
                "net_cf": net_y,
                "cumulative_cf": cumulative,
                "discounted_cf": discounted,
                "cumulative_discounted_cf": 0.0,
            }
        )

    # Rebuild cumulative discounted cash flows cleanly.
    cum_disc = -capex
    for row in cashflows:
        cum_disc += row["discounted_cf"]
        row["cumulative_discounted_cf"] = cum_disc

    return YearByYearResult(
        npv=npv,
        annual_savings=annual_savings,
        cashflows=cashflows,
        replacement_year=int(replacement_year or 0),
        replacement_cost=float(replacement_cost or 0.0),
    )
