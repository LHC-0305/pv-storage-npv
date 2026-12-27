"""Investment evaluation: NPV, IRR, LCOE and payback."""
from __future__ import annotations

import math
from typing import Optional, Sequence

from .models import FinanceParams, FinanceResult, Summary, TechParams


def _npv_at_rate(cashflows: Sequence[float], rate: float) -> float:
    return sum(cf / (1.0 + rate) ** t for t, cf in enumerate(cashflows))


def _irr(cashflows: Sequence[float]) -> Optional[float]:
    """Solve NPV(rate) = 0 by bisection.  Returns None when no root exists."""
    if not cashflows or cashflows[0] >= 0:
        return None
    if not any(cf > 0 for cf in cashflows[1:]):
        return None

    lo, hi = -0.99, 10.0
    f_lo = _npv_at_rate(cashflows, lo)
    f_hi = _npv_at_rate(cashflows, hi)
    while f_hi > 0 and hi < 1e6:
        hi *= 2.0
        f_hi = _npv_at_rate(cashflows, hi)
    if f_lo * f_hi > 0:
        return None

    for _ in range(200):
        mid = 0.5 * (lo + hi)
        f_mid = _npv_at_rate(cashflows, mid)
        if abs(f_mid) < 1e-9:
            return mid
        if f_lo * f_mid <= 0:
            hi = mid
            f_hi = f_mid
        else:
            lo = mid
            f_lo = f_mid
    return 0.5 * (lo + hi)


def evaluate_finance(
    summary: Summary,
    pv_kw: float,
    battery_kwh: float,
    tech: TechParams,
    finance: FinanceParams,
) -> FinanceResult:
    """Build the annual cash-flow table and compute investment metrics.

    Year 0 cash flow is -CAPEX.  Year y (1..N):
        savings_y = year1_savings * (1-deg)^(y-1) * (1+price_esc)^(y-1)
        opex_y    = om_rate * CAPEX * (1+om_esc)^(y-1)
        net_y     = savings_y - opex_y - replacement_y
    NPV = sum_y net_y / (1+r)^y  (including year 0).
    LCOE = discounted (CAPEX + O&M + replacement) / discounted PV generation.
    """
    capex = pv_kw * tech.pv_unit_cost + battery_kwh * tech.battery_unit_cost
    year1_opex = tech.om_rate * capex
    annual_savings = summary.annual_savings
    # Replacement year: the configured calendar year, accelerated if the
    # battery's annual throughput would exhaust its cycle life earlier.
    replacement_year = tech.battery_replacement_year
    if (
        replacement_year > 0
        and tech.battery_cycle_life > 0
        and summary.battery_cycles > 0
    ):
        cycle_year = max(1, int(math.ceil(tech.battery_cycle_life / summary.battery_cycles)))
        replacement_year = min(replacement_year, cycle_year)
    if battery_kwh <= 0:
        replacement_year = 0
    replacement_cost = (
        battery_kwh * tech.battery_unit_cost * tech.battery_replacement_cost_ratio
        if replacement_year > 0
        else 0.0
    )

    n = finance.lifetime_years
    r = finance.discount_rate
    deg = finance.pv_degradation

    cashflows: list[dict[str, float]] = []
    cf_values: list[float] = [-capex]
    discounted_cost = capex
    discounted_generation = 0.0

    cum_simple = -capex
    cum_disc = -capex
    payback_simple: Optional[float] = 0.0 if capex == 0 else None
    payback_discounted: Optional[float] = 0.0 if capex == 0 else None

    for y in range(1, n + 1):
        savings_y = (
            annual_savings
            * (1.0 - deg) ** (y - 1)
            * (1.0 + finance.price_escalation) ** (y - 1)
        )
        opex_y = year1_opex * (1.0 + finance.om_escalation) ** (y - 1)
        repl_y = replacement_cost if (replacement_year > 0 and y == replacement_year) else 0.0
        net_y = savings_y - opex_y - repl_y

        cf_values.append(net_y)
        disc_factor = 1.0 / (1.0 + r) ** y
        disc_net = net_y * disc_factor

        if payback_simple is None and cum_simple < 0 and cum_simple + net_y >= 0 and net_y > 0:
            payback_simple = (y - 1) + (-cum_simple) / net_y
        if (
            payback_discounted is None
            and cum_disc < 0
            and cum_disc + disc_net >= 0
            and disc_net > 0
        ):
            payback_discounted = (y - 1) + (-cum_disc) / disc_net

        cum_simple += net_y
        cum_disc += disc_net
        discounted_cost += (opex_y + repl_y) * disc_factor
        discounted_generation += summary.pv_generation_kwh * (1.0 - deg) ** (y - 1) * disc_factor

        cashflows.append(
            {
                "year": y,
                "savings": savings_y,
                "opex": opex_y,
                "replacement": repl_y,
                "net_cf": net_y,
                "cumulative_cf": cum_simple,
                "discounted_cf": disc_net,
                "cumulative_discounted_cf": cum_disc,
            }
        )

    npv = _npv_at_rate(cf_values, r)
    irr = _irr(cf_values)
    lcoe = (discounted_cost / discounted_generation) if discounted_generation > 0 else None

    return FinanceResult(
        capex=capex,
        annual_savings=annual_savings,
        year1_opex=year1_opex,
        npv=npv,
        irr=irr,
        lcoe=lcoe,
        payback_simple=payback_simple,
        payback_discounted=payback_discounted,
        discounted_cost=discounted_cost,
        discounted_generation=discounted_generation,
        cashflows=cashflows,
        replacement_year=replacement_year,
        replacement_cost=replacement_cost,
    )
