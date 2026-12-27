"""Risk-aware (stochastic) capacity selection using common random numbers.

Deterministic sizing maximises base-case NPV.  Real projects also care about
downside risk, so this module evaluates a shortlist of candidate designs under
correlated-by-sample uncertainty in electricity price, PV/battery unit cost,
irradiance and load, then compares:

* deterministic optimum (base NPV),
* mean-NPV optimum (expected value),
* CVaR5 optimum (mean of the worst 5% NPV outcomes, a coherent risk measure).

The same random draws are applied to every candidate (common random numbers),
which makes the ranking comparison much less noisy than independent sampling.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Sequence, Union

import numpy as np

from .finance import evaluate_finance
from .models import CandidateResult, Scenario, Summary
from .simulate import pv_yield_profile, simulate, simulate_batch

CandidateLike = Union[CandidateResult, tuple[float, float], list[float]]


@dataclass
class RobustCandidate:
    """NPV distribution summary for one candidate design."""

    pv_kw: float
    battery_kwh: float
    base_npv: float
    mean_npv: float
    std_npv: float
    p5_npv: float
    p50_npv: float
    p95_npv: float
    cvar5_npv: float
    prob_positive: float


@dataclass
class RobustSizingResult:
    """Risk-aware comparison of candidate designs."""

    candidates: list[RobustCandidate]
    n_samples: int
    seed: int
    price_sigma: float
    pv_cost_sigma: float
    battery_cost_sigma: float
    irradiance_sigma: float
    load_sigma: float
    deterministic: RobustCandidate
    best_mean: RobustCandidate
    best_cvar: RobustCandidate
    full_grid: bool = False


def _cvar_lower(values: np.ndarray, alpha: float = 0.05) -> float:
    """Mean of the worst ``alpha`` fraction of outcomes (lower CVaR)."""
    arr = np.sort(np.asarray(values, dtype=float))
    k = max(1, int(math.ceil(alpha * arr.size)))
    return float(np.mean(arr[:k]))


def run_robust_sizing(
    scenario: Scenario,
    candidates: Sequence[CandidateLike],
    strategy: str = "tou",
    n_samples: int = 80,
    seed: int = 42,
    price_sigma: float = 0.15,
    pv_cost_sigma: float = 0.10,
    battery_cost_sigma: float = 0.10,
    irradiance_sigma: float = 0.05,
    load_sigma: float = 0.05,
) -> RobustSizingResult:
    """Evaluate candidate capacities under uncertainty and rank by mean / CVaR5."""
    if n_samples < 1:
        raise ValueError("n_samples must be >= 1")
    for name, sigma in (
        ("price_sigma", price_sigma),
        ("pv_cost_sigma", pv_cost_sigma),
        ("battery_cost_sigma", battery_cost_sigma),
        ("irradiance_sigma", irradiance_sigma),
        ("load_sigma", load_sigma),
    ):
        if sigma < 0:
            raise ValueError(f"{name} must be non-negative")
    pairs: list[tuple[float, float]] = []
    for c in candidates:
        if isinstance(c, CandidateResult):
            pairs.append((float(c.pv_kw), float(c.battery_kwh)))
        else:
            pv_kw, battery_kwh = float(c[0]), float(c[1])
            pairs.append((pv_kw, battery_kwh))
    if not pairs:
        raise ValueError("At least one candidate is required")
    if any(pv < 0 or batt < 0 for pv, batt in pairs):
        raise ValueError("Capacities must be non-negative")

    tech = scenario.tech
    finance = scenario.finance
    load = scenario.load_kw
    base_price = scenario.price_profile
    periods = scenario.period_profile
    feed_in = scenario.tariff.feed_in_price
    demand_rate = scenario.tariff.demand_charge_rate
    base_yield = pv_yield_profile(scenario.effective_irradiance, scenario.temp_c, tech)

    # Deterministic base NPV for each candidate.
    base_npvs: list[float] = []
    for pv_kw, batt in pairs:
        d = simulate(
            pv_kw, batt, base_yield, load, base_price, feed_in, periods, tech,
            strategy=strategy, demand_charge_rate=demand_rate, months=scenario.months,
        )
        base_npvs.append(float(evaluate_finance(d.summary, pv_kw, batt, tech, finance).npv))

    rng = np.random.default_rng(seed)

    def draws(sigma: float, lo: float, hi: float) -> np.ndarray:
        return np.clip(1.0 + rng.normal(0.0, sigma, n_samples), lo, hi)

    price_factors = draws(price_sigma, 0.5, 1.5)
    pv_cost_factors = draws(pv_cost_sigma, 0.5, 1.5)
    batt_cost_factors = draws(battery_cost_sigma, 0.5, 1.5)
    irr_factors = draws(irradiance_sigma, 0.7, 1.3)
    load_factors = draws(load_sigma, 0.8, 1.2)

    npv_matrix = np.empty((n_samples, len(pairs)), dtype=float)
    for i in range(n_samples):
        tech_i = replace(
            tech,
            pv_unit_cost=tech.pv_unit_cost * pv_cost_factors[i],
            battery_unit_cost=tech.battery_unit_cost * batt_cost_factors[i],
        )
        y_i = base_yield * irr_factors[i]
        load_i = load * load_factors[i]
        price_i = base_price * price_factors[i]
        feed_in_i = feed_in * price_factors[i]
        for j, (pv_kw, batt) in enumerate(pairs):
            d = simulate(
                pv_kw, batt, y_i, load_i, price_i, feed_in_i, periods, tech_i,
                strategy=strategy, demand_charge_rate=demand_rate, months=scenario.months,
            )
            fin = evaluate_finance(d.summary, pv_kw, batt, tech_i, finance)
            npv_matrix[i, j] = fin.npv

    rows: list[RobustCandidate] = []
    for j, (pv_kw, batt) in enumerate(pairs):
        vals = npv_matrix[:, j]
        p5, p50, p95 = np.percentile(vals, [5, 50, 95])
        rows.append(
            RobustCandidate(
                pv_kw=pv_kw,
                battery_kwh=batt,
                base_npv=base_npvs[j],
                mean_npv=float(np.mean(vals)),
                std_npv=float(np.std(vals)),
                p5_npv=float(p5),
                p50_npv=float(p50),
                p95_npv=float(p95),
                cvar5_npv=_cvar_lower(vals, 0.05),
                prob_positive=float(np.mean(vals > 0.0)),
            )
        )

    deterministic = max(rows, key=lambda r: (r.base_npv, -r.pv_kw - r.battery_kwh))
    best_mean = max(rows, key=lambda r: (r.mean_npv, -r.pv_kw - r.battery_kwh))
    best_cvar = max(rows, key=lambda r: (r.cvar5_npv, -r.pv_kw - r.battery_kwh))
    return RobustSizingResult(
        candidates=rows,
        n_samples=int(n_samples),
        seed=int(seed),
        price_sigma=float(price_sigma),
        pv_cost_sigma=float(pv_cost_sigma),
        battery_cost_sigma=float(battery_cost_sigma),
        irradiance_sigma=float(irradiance_sigma),
        load_sigma=float(load_sigma),
        deterministic=deterministic,
        best_mean=best_mean,
        best_cvar=best_cvar,
        full_grid=False,
    )


def _batch_summary(batch: dict, j: int) -> Summary:
    """Build one Summary object from the vectorised batch output."""
    return Summary(
        pv_generation_kwh=float(batch["pv_generation_kwh"][j]),
        load_kwh=float(batch["load_kwh"]),
        pv_to_load_kwh=float(batch["pv_to_load_kwh"][j]),
        pv_to_battery_kwh=float(batch["pv_to_battery_kwh"][j]),
        pv_export_kwh=float(batch["pv_export_kwh"][j]),
        pv_curtail_kwh=float(batch["pv_curtail_kwh"][j]),
        grid_to_load_kwh=float(batch["grid_to_load_kwh"][j]),
        grid_to_battery_kwh=float(batch["grid_to_battery_kwh"][j]),
        battery_to_load_kwh=float(batch["battery_to_load_kwh"][j]),
        battery_charge_kwh=float(batch["battery_charge_kwh"][j]),
        battery_discharge_kwh=float(batch["battery_discharge_kwh"][j]),
        grid_import_kwh=float(batch["grid_import_kwh"][j]),
        grid_export_kwh=float(batch["grid_export_kwh"][j]),
        baseline_cost=float(batch["baseline_cost"]),
        optimized_cost=float(batch["optimized_cost"][j]),
        annual_savings=float(batch["annual_savings"][j]),
        self_consumption_rate=float(batch["self_consumption_rate"][j]),
        self_sufficiency_rate=float(batch["self_sufficiency_rate"][j]),
        battery_cycles=float(batch["battery_cycles"][j]),
        peak_pv_kw=float(batch["peak_pv_kw"][j]),
        peak_grid_import_kw=float(batch["peak_grid_import_kw"][j]),
        stored_energy_start_kwh=float(batch["stored_energy_start_kwh"][j]),
        stored_energy_end_kwh=float(batch["stored_energy_end_kwh"][j]),
    )


def run_full_grid_robust_sizing(
    scenario: Scenario,
    pv_grid: Sequence[float],
    battery_grid: Sequence[float],
    strategy: str = "tou",
    n_samples: int = 40,
    seed: int = 42,
    price_sigma: float = 0.15,
    pv_cost_sigma: float = 0.10,
    battery_cost_sigma: float = 0.10,
    irradiance_sigma: float = 0.05,
    load_sigma: float = 0.05,
) -> RobustSizingResult:
    """Full-grid stochastic sizing via vectorised batch simulation.

    Evaluates *every* PV x battery grid candidate under common-random-number
    scenarios (sample-average approximation) and compares deterministic,
    mean-NPV and CVaR5 optima.  Currently requires ``demand_charge_rate == 0``
    because the vectorised kernel is energy-only.
    """
    if scenario.tariff.demand_charge_rate != 0.0:
        raise ValueError("full-grid robust sizing requires demand_charge_rate == 0")
    if n_samples < 1:
        raise ValueError("n_samples must be >= 1")
    for name, sigma in (
        ("price_sigma", price_sigma), ("pv_cost_sigma", pv_cost_sigma),
        ("battery_cost_sigma", battery_cost_sigma),
        ("irradiance_sigma", irradiance_sigma), ("load_sigma", load_sigma),
    ):
        if sigma < 0:
            raise ValueError(f"{name} must be non-negative")
    pv_arr = np.asarray(sorted(float(v) for v in pv_grid), dtype=float)
    bat_arr = np.asarray(sorted(float(v) for v in battery_grid), dtype=float)
    if pv_arr.size == 0 or bat_arr.size == 0:
        raise ValueError("pv_grid and battery_grid must be non-empty")
    if (pv_arr < 0).any() or (bat_arr < 0).any():
        raise ValueError("capacities must be non-negative")
    pairs = [(float(pv), float(batt)) for pv in pv_arr for batt in bat_arr]
    c_pv = np.asarray([p[0] for p in pairs], dtype=float)
    c_bat = np.asarray([p[1] for p in pairs], dtype=float)

    tech = scenario.tech
    finance = scenario.finance
    load = scenario.load_kw
    base_price = scenario.price_profile
    periods = scenario.period_profile
    feed_in = scenario.tariff.feed_in_price
    base_yield = pv_yield_profile(scenario.effective_irradiance, scenario.temp_c, tech)

    base_batch = simulate_batch(
        c_pv, c_bat, base_yield, load, base_price, feed_in, periods, tech, strategy
    )
    base_npvs = np.empty(len(pairs), dtype=float)
    for j in range(len(pairs)):
        base_npvs[j] = float(
            evaluate_finance(_batch_summary(base_batch, j), c_pv[j], c_bat[j], tech, finance).npv
        )

    rng = np.random.default_rng(seed)

    def draws(sigma: float, lo: float, hi: float) -> np.ndarray:
        return np.clip(1.0 + rng.normal(0.0, sigma, n_samples), lo, hi)

    price_factors = draws(price_sigma, 0.5, 1.5)
    pv_cost_factors = draws(pv_cost_sigma, 0.5, 1.5)
    batt_cost_factors = draws(battery_cost_sigma, 0.5, 1.5)
    irr_factors = draws(irradiance_sigma, 0.7, 1.3)
    load_factors = draws(load_sigma, 0.8, 1.2)

    npv_matrix = np.empty((n_samples, len(pairs)), dtype=float)
    for i in range(n_samples):
        tech_i = replace(
            tech,
            pv_unit_cost=tech.pv_unit_cost * pv_cost_factors[i],
            battery_unit_cost=tech.battery_unit_cost * batt_cost_factors[i],
        )
        batch = simulate_batch(
            c_pv, c_bat, base_yield * irr_factors[i], load * load_factors[i],
            base_price * price_factors[i], feed_in * price_factors[i], periods,
            tech_i, strategy,
        )
        for j in range(len(pairs)):
            npv_matrix[i, j] = float(
                evaluate_finance(_batch_summary(batch, j), c_pv[j], c_bat[j], tech_i, finance).npv
            )

    rows: list[RobustCandidate] = []
    for j, (pv_kw, batt) in enumerate(pairs):
        vals = npv_matrix[:, j]
        p5, p50, p95 = np.percentile(vals, [5, 50, 95])
        rows.append(
            RobustCandidate(
                pv_kw=pv_kw, battery_kwh=batt, base_npv=float(base_npvs[j]),
                mean_npv=float(np.mean(vals)), std_npv=float(np.std(vals)),
                p5_npv=float(p5), p50_npv=float(p50), p95_npv=float(p95),
                cvar5_npv=_cvar_lower(vals, 0.05), prob_positive=float(np.mean(vals > 0.0)),
            )
        )
    deterministic = max(rows, key=lambda r: (r.base_npv, -r.pv_kw - r.battery_kwh))
    best_mean = max(rows, key=lambda r: (r.mean_npv, -r.pv_kw - r.battery_kwh))
    best_cvar = max(rows, key=lambda r: (r.cvar5_npv, -r.pv_kw - r.battery_kwh))
    return RobustSizingResult(
        candidates=rows, n_samples=int(n_samples), seed=int(seed),
        price_sigma=float(price_sigma), pv_cost_sigma=float(pv_cost_sigma),
        battery_cost_sigma=float(battery_cost_sigma),
        irradiance_sigma=float(irradiance_sigma), load_sigma=float(load_sigma),
        deterministic=deterministic, best_mean=best_mean, best_cvar=best_cvar,
        full_grid=True,
    )
