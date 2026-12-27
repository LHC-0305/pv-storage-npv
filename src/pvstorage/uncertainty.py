"""Monte Carlo uncertainty analysis for a fixed PV/battery design."""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Optional, Sequence

import numpy as np

from .finance import evaluate_finance
from .models import Scenario
from .simulate import pv_yield_profile, simulate


@dataclass
class MonteCarloResult:
    """Distribution summary of NPV / IRR / LCOE under parameter uncertainty."""

    n_samples: int
    base_npv: float
    npvs: np.ndarray
    irrs: np.ndarray
    lcoes: np.ndarray
    p5: float
    p50: float
    p95: float
    mean: float
    std: float
    prob_npv_positive: float
    price_sigma: float
    pv_cost_sigma: float
    battery_cost_sigma: float
    irradiance_sigma: float
    seed: int


def run_monte_carlo(
    scenario: Scenario,
    pv_kw: float,
    battery_kwh: float,
    strategy: str = "tou",
    n_samples: int = 300,
    price_sigma: float = 0.15,
    pv_cost_sigma: float = 0.10,
    battery_cost_sigma: float = 0.10,
    irradiance_sigma: float = 0.05,
    seed: int = 42,
) -> MonteCarloResult:
    """Sample electricity price, unit costs and irradiance; recompute NPV etc.

    Multiplicative factors are drawn from normal distributions clipped to
    [0.5, 1.5] (price, costs) and [0.7, 1.3] (irradiance).  Every draw re-runs
    the hourly dispatch and the full financial model for the fixed design.
    """
    if n_samples < 1:
        raise ValueError("n_samples must be >= 1")
    for name, sigma in (
        ("price_sigma", price_sigma),
        ("pv_cost_sigma", pv_cost_sigma),
        ("battery_cost_sigma", battery_cost_sigma),
        ("irradiance_sigma", irradiance_sigma),
    ):
        if sigma < 0:
            raise ValueError(f"{name} must be non-negative")

    tech = scenario.tech
    finance = scenario.finance
    load = scenario.load_kw
    base_price = scenario.price_profile
    periods = scenario.period_profile
    feed_in = scenario.tariff.feed_in_price
    demand_rate = scenario.tariff.demand_charge_rate
    base_yield = pv_yield_profile(scenario.effective_irradiance, scenario.temp_c, tech)

    base_dispatch = simulate(
        pv_kw, battery_kwh, base_yield, load, base_price, feed_in, periods, tech,
        strategy=strategy, demand_charge_rate=demand_rate, months=scenario.months,
    )
    base_finance = evaluate_finance(base_dispatch.summary, pv_kw, battery_kwh, tech, finance)

    rng = np.random.default_rng(seed)

    def draws(sigma: float, lo: float, hi: float) -> np.ndarray:
        return np.clip(1.0 + rng.normal(0.0, sigma, n_samples), lo, hi)

    price_factors = draws(price_sigma, 0.5, 1.5)
    pv_cost_factors = draws(pv_cost_sigma, 0.5, 1.5)
    batt_cost_factors = draws(battery_cost_sigma, 0.5, 1.5)
    irr_factors = draws(irradiance_sigma, 0.7, 1.3)

    npvs = np.empty(n_samples)
    irrs = np.full(n_samples, np.nan)
    lcoes = np.full(n_samples, np.nan)

    for i in range(n_samples):
        tech_i = replace(
            tech,
            pv_unit_cost=tech.pv_unit_cost * pv_cost_factors[i],
            battery_unit_cost=tech.battery_unit_cost * batt_cost_factors[i],
        )
        dispatch = simulate(
            pv_kw=pv_kw,
            battery_kwh=battery_kwh,
            pv_yield=base_yield * irr_factors[i],
            load_kw=load,
            price=base_price * price_factors[i],
            feed_in_price=feed_in * price_factors[i],
            periods=periods,
            tech=tech_i,
            strategy=strategy,
            demand_charge_rate=demand_rate,
            months=scenario.months,
        )
        fin = evaluate_finance(dispatch.summary, pv_kw, battery_kwh, tech_i, finance)
        npvs[i] = fin.npv
        if fin.irr is not None:
            irrs[i] = fin.irr
        if fin.lcoe is not None:
            lcoes[i] = fin.lcoe

    p5, p50, p95 = np.percentile(npvs, [5, 50, 95])
    return MonteCarloResult(
        n_samples=n_samples,
        base_npv=float(base_finance.npv),
        npvs=npvs,
        irrs=irrs,
        lcoes=lcoes,
        p5=float(p5),
        p50=float(p50),
        p95=float(p95),
        mean=float(np.mean(npvs)),
        std=float(np.std(npvs)),
        prob_npv_positive=float(np.mean(npvs > 0.0)),
        price_sigma=price_sigma,
        pv_cost_sigma=pv_cost_sigma,
        battery_cost_sigma=battery_cost_sigma,
        irradiance_sigma=irradiance_sigma,
        seed=seed,
    )
