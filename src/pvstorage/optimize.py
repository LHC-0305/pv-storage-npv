"""Capacity grid search, sensitivity analysis and one-call analysis pipeline."""
from __future__ import annotations

from dataclasses import replace
from typing import Iterable, Optional, Sequence

import numpy as np

from .battery_health import assess_battery_health
from .degradation import evaluate_year_by_year
from .finance import evaluate_finance
from .joint_lp import optimize_joint_lp
from .lp_dispatch import simulate_lp
from .milp_sizing import optimize_milp_sizing
from .mpc_dispatch import simulate_mpc
from .robust_sizing import run_robust_sizing
from .models import (
    AnalysisResult,
    CandidateResult,
    FinanceParams,
    FinanceResult,
    OptimizationResult,
    Scenario,
    SensitivityRow,
    Summary,
    TechParams,
)
from .simulate import pv_yield_profile, simulate

SENSITIVITY_PARAMS = ("电价", "光伏单价", "储能单价", "辐照")


def build_grid(max_value: float, step: float) -> list[float]:
    if max_value < 0:
        raise ValueError("max_value must be non-negative")
    if step <= 0:
        raise ValueError("step must be positive")
    count = int(np.floor(max_value / step + 1e-9))
    values = [round(i * step, 10) for i in range(count + 1)]
    if values[-1] < max_value - 1e-9:
        values.append(round(float(max_value), 10))
    return values


def evaluate_candidate(
    pv_kw: float,
    battery_kwh: float,
    pv_yield: np.ndarray,
    load_kw: np.ndarray,
    price: np.ndarray,
    feed_in_price: float,
    periods: Optional[np.ndarray],
    tech: TechParams,
    finance: FinanceParams,
    strategy: str = "tou",
    demand_charge_rate: float = 0.0,
    months: Optional[np.ndarray] = None,
) -> CandidateResult:
    dispatch = simulate(
        pv_kw=pv_kw,
        battery_kwh=battery_kwh,
        pv_yield=pv_yield,
        load_kw=load_kw,
        price=price,
        feed_in_price=feed_in_price,
        periods=periods,
        tech=tech,
        strategy=strategy,
        demand_charge_rate=demand_charge_rate,
        keep_series=False,
        months=months,
    )
    fin = evaluate_finance(dispatch.summary, pv_kw, battery_kwh, tech, finance)
    s = dispatch.summary
    return CandidateResult(
        pv_kw=pv_kw,
        battery_kwh=battery_kwh,
        npv=fin.npv,
        irr=fin.irr,
        lcoe=fin.lcoe,
        payback_simple=fin.payback_simple,
        payback_discounted=fin.payback_discounted,
        capex=fin.capex,
        annual_savings=fin.annual_savings,
        self_consumption_rate=s.self_consumption_rate,
        self_sufficiency_rate=s.self_sufficiency_rate,
        battery_cycles=s.battery_cycles,
        summary=s,
    )


def optimize(
    scenario: Scenario,
    max_pv_kw: float,
    pv_step: float,
    max_battery_kwh: float,
    battery_step: float,
    strategy: str = "tou",
) -> OptimizationResult:
    """Exhaustive grid search over PV kW x battery kWh, maximizing NPV."""
    pv_yield = pv_yield_profile(scenario.effective_irradiance, scenario.temp_c, scenario.tech)
    price = scenario.price_profile
    periods = scenario.period_profile
    feed_in = scenario.tariff.feed_in_price

    pv_grid = build_grid(max_pv_kw, pv_step)
    battery_grid = build_grid(max_battery_kwh, battery_step)

    candidates: list[CandidateResult] = []
    npv_matrix: list[list[float]] = []

    for batt in battery_grid:
        row: list[float] = []
        for pv in pv_grid:
            cand = evaluate_candidate(
                pv_kw=pv,
                battery_kwh=batt,
                pv_yield=pv_yield,
                load_kw=scenario.load_kw,
                price=price,
                feed_in_price=feed_in,
                periods=periods,
                tech=scenario.tech,
                finance=scenario.finance,
                strategy=strategy,
                demand_charge_rate=scenario.tariff.demand_charge_rate,
                months=scenario.months,
            )
            candidates.append(cand)
            row.append(cand.npv)
        npv_matrix.append(row)

    best = max(candidates, key=lambda c: (c.npv, -c.capex))
    return OptimizationResult(
        best=best,
        candidates=candidates,
        pv_grid=pv_grid,
        battery_grid=battery_grid,
        npv_matrix=npv_matrix,
    )


def sensitivity_analysis(
    scenario: Scenario,
    pv_kw: float,
    battery_kwh: float,
    strategy: str = "tou",
    deltas: Sequence[float] = (-0.2, 0.2),
) -> list[SensitivityRow]:
    """Re-evaluate the chosen design under +/-20% parameter shocks.

    - 电价: retail price and feed-in tariff scale together; dispatch re-runs.
    - 光伏单价 / 储能单价: CAPEX, O&M and replacement cost follow unit cost.
    - 辐照: hourly irradiance scales; PV yield and dispatch re-run.
    """
    tech = scenario.tech
    finance = scenario.finance
    base_yield = pv_yield_profile(scenario.effective_irradiance, scenario.temp_c, tech)
    price = scenario.price_profile
    periods = scenario.period_profile
    feed_in = scenario.tariff.feed_in_price
    load = scenario.load_kw

    demand_rate = scenario.tariff.demand_charge_rate
    base_dispatch = simulate(
        pv_kw, battery_kwh, base_yield, load, price, feed_in, periods, tech, strategy,
        demand_charge_rate=demand_rate, months=scenario.months,
    )
    base_fin = evaluate_finance(base_dispatch.summary, pv_kw, battery_kwh, tech, finance)

    rows = [
        SensitivityRow(
            parameter="基准情形",
            change=0.0,
            npv=base_fin.npv,
            delta_npv=0.0,
            irr=base_fin.irr,
            lcoe=base_fin.lcoe,
            payback_simple=base_fin.payback_simple,
        )
    ]

    for param in SENSITIVITY_PARAMS:
        for delta in deltas:
            factor = 1.0 + delta
            if param == "电价":
                d = simulate(
                    pv_kw,
                    battery_kwh,
                    base_yield,
                    load,
                    price * factor,
                    feed_in * factor,
                    periods,
                    tech,
                    strategy,
                    demand_charge_rate=demand_rate,
                    months=scenario.months,
                )
                fin = evaluate_finance(d.summary, pv_kw, battery_kwh, tech, finance)
            elif param == "光伏单价":
                tech2 = replace(tech, pv_unit_cost=tech.pv_unit_cost * factor)
                fin = evaluate_finance(base_dispatch.summary, pv_kw, battery_kwh, tech2, finance)
            elif param == "储能单价":
                tech2 = replace(tech, battery_unit_cost=tech.battery_unit_cost * factor)
                fin = evaluate_finance(base_dispatch.summary, pv_kw, battery_kwh, tech2, finance)
            elif param == "辐照":
                y2 = pv_yield_profile(
                    scenario.effective_irradiance, scenario.temp_c, tech, irradiance_scale=factor
                )
                d = simulate(
                    pv_kw, battery_kwh, y2, load, price, feed_in, periods, tech, strategy,
                    demand_charge_rate=demand_rate, months=scenario.months,
                )
                fin = evaluate_finance(d.summary, pv_kw, battery_kwh, tech, finance)
            else:  # pragma: no cover - guarded by SENSITIVITY_PARAMS
                raise ValueError(param)

            rows.append(
                SensitivityRow(
                    parameter=param,
                    change=delta,
                    npv=fin.npv,
                    delta_npv=fin.npv - base_fin.npv,
                    irr=fin.irr,
                    lcoe=fin.lcoe,
                    payback_simple=fin.payback_simple,
                )
            )
    return rows


def run_analysis(
    scenario: Scenario,
    strategy: str = "tou",
    max_pv_kw: float = 1200.0,
    pv_step: float = 100.0,
    max_battery_kwh: float = 3000.0,
    battery_step: float = 300.0,
    deltas: Sequence[float] = (-0.2, 0.2),
    include_joint_lp: bool = False,
    include_milp_sizing: bool = False,
    include_full_year_milp: bool = False,
    milp_time_limit: float = 60.0,
    milp_rel_gap: float = 1e-4,
    include_robust_sizing: bool = False,
    robust_samples: int = 80,
    robust_top_k: int = 5,
    include_mpc: bool = True,
) -> AnalysisResult:
    """Full pipeline: capacity search -> detailed dispatch -> sensitivity.

    ``include_joint_lp`` optionally runs the continuous capacity + dispatch LP
    (about 20 s on a full 8,760-hour year with HiGHS IPM).
    ``include_full_year_milp`` solves the full-year MILP with discrete capacity
    steps and optimal hourly dispatch (about 40 s on the default 8,760 h case).
    ``include_robust_sizing`` evaluates the top-K deterministic candidates under
    price / cost / irradiance / load uncertainty (mean NPV and CVaR5).
    All three are off by default to keep interactive first-screen runs fast.
    """
    opt = optimize(
        scenario,
        max_pv_kw=max_pv_kw,
        pv_step=pv_step,
        max_battery_kwh=max_battery_kwh,
        battery_step=battery_step,
        strategy=strategy,
    )
    best = opt.best
    pv_yield = pv_yield_profile(scenario.effective_irradiance, scenario.temp_c, scenario.tech)
    price = scenario.price_profile
    dispatch = simulate(
        pv_kw=best.pv_kw,
        battery_kwh=best.battery_kwh,
        pv_yield=pv_yield,
        load_kw=scenario.load_kw,
        price=price,
        feed_in_price=scenario.tariff.feed_in_price,
        periods=scenario.period_profile,
        tech=scenario.tech,
        strategy=strategy,
        demand_charge_rate=scenario.tariff.demand_charge_rate,
        keep_series=True,
        months=scenario.months,
    )
    fin = evaluate_finance(
        dispatch.summary, best.pv_kw, best.battery_kwh, scenario.tech, scenario.finance
    )
    sens = sensitivity_analysis(
        scenario, best.pv_kw, best.battery_kwh, strategy=strategy, deltas=deltas
    )
    # Perfect-foresight LP dispatch for the chosen design: theoretical benchmark
    # for the rule-based heuristic (same design, same tariff).
    lp_dispatch = simulate_lp(
        pv_kw=best.pv_kw,
        battery_kwh=best.battery_kwh,
        pv_yield=pv_yield,
        load_kw=scenario.load_kw,
        price=price,
        feed_in_price=scenario.tariff.feed_in_price,
        periods=scenario.period_profile,
        tech=scenario.tech,
        keep_series=True,
        demand_charge_rate=scenario.tariff.demand_charge_rate,
        months=scenario.months,
    )
    lp_fin = evaluate_finance(
        lp_dispatch.summary, best.pv_kw, best.battery_kwh, scenario.tech, scenario.finance
    )
    # Continuous capacity + perfect-foresight dispatch LP (joint upper bound).
    joint = (
        optimize_joint_lp(scenario, max_pv_kw, max_battery_kwh, method="highs-ipm")
        if include_joint_lp
        else None
    )
    # Year-by-year degradation simulation check for the chosen design.
    yby = evaluate_year_by_year(
        scenario,
        best.pv_kw,
        best.battery_kwh,
        strategy=strategy,
        replacement_year=fin.replacement_year,
        replacement_cost=fin.replacement_cost,
    )
    mpc_dispatch = None
    mpc_fin = None
    if include_mpc and scenario.tariff.demand_charge_rate == 0.0:
        # MPC module is energy-only; skip when a monthly demand charge is active.
        mpc_dispatch = simulate_mpc(
            best.pv_kw, best.battery_kwh, pv_yield, scenario.load_kw, price,
            scenario.tariff.feed_in_price, scenario.period_profile, scenario.tech,
            keep_series=False,
        )
        mpc_fin = evaluate_finance(
            mpc_dispatch.summary, best.pv_kw, best.battery_kwh, scenario.tech, scenario.finance
        )
    # Rainflow battery health check on the simulated hourly SOC series.
    health = None
    if best.battery_kwh > 0 and dispatch.series is not None:
        health = assess_battery_health(
            dispatch.series["soc"],
            scenario.tech,
            equivalent_full_cycles=dispatch.summary.battery_cycles,
            model_replacement_year=fin.replacement_year,
        )
    milp_res = None
    if include_milp_sizing:
        n_days = scenario.n_hours // 24
        milp_res = optimize_milp_sizing(
            scenario,
            max_pv_kw=max_pv_kw,
            pv_step=pv_step,
            max_battery_kwh=max_battery_kwh,
            battery_step=battery_step,
            strategy=strategy,
            n_clusters=min(12, max(1, n_days)),
        )
    full_year_milp = None
    if include_full_year_milp:
        full_year_milp = optimize_joint_lp(
            scenario,
            max_pv_kw=max_pv_kw,
            max_battery_kwh=max_battery_kwh,
            method="highs-ipm",
            pv_step=pv_step,
            battery_step=battery_step,
            time_limit=milp_time_limit,
            mip_rel_gap=milp_rel_gap,
        )
    robust_res = None
    if include_robust_sizing:
        ranked = sorted(opt.candidates, key=lambda c: (c.npv, -c.capex), reverse=True)
        shortlist = ranked[: max(1, int(robust_top_k))]
        robust_res = run_robust_sizing(
            scenario,
            shortlist,
            strategy=strategy,
            n_samples=robust_samples,
            seed=42,
        )
    return AnalysisResult(
        best=best,
        finance=fin,
        dispatch=dispatch,
        optimization=opt,
        sensitivity=sens,
        strategy=strategy,
        pv_yield=pv_yield,
        price=price,
        lp_dispatch=lp_dispatch,
        lp_finance=lp_fin,
        joint_lp=joint,
        year_by_year=yby,
        milp_sizing=milp_res,
        full_year_milp=full_year_milp,
        battery_health=health,
        robust_sizing=robust_res,
        mpc_dispatch=mpc_dispatch,
        mpc_finance=mpc_fin,
    )
