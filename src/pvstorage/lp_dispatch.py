"""Linear-programming optimal dispatch (benchmark for rule-based strategies).

For a fixed PV/battery design, solve the perfect-foresight dispatch problem:

    min  sum_t price[t] * (grid_to_load[t] + grid_to_battery[t])
         - feed_in * export[t]
    s.t. PV balance, load balance, battery dynamics, power limits, SOC bounds.

The LP is solved with scipy.optimize.linprog (HiGHS) on a sparse matrix.  It is
used as a theoretical upper bound on arbitrage value: the rule-based dispatch in
``simulate.py`` is transparent and fast for grid search, while this module tells
us how much value a perfect-foresight dispatch could add for the chosen design.
"""
from __future__ import annotations

from typing import Optional

import numpy as np
from scipy.optimize import linprog
from scipy.sparse import coo_matrix, vstack

from .demand import monthly_peaks
from .models import DispatchResult, Summary, TechParams


def _fast_path_no_battery(
    pv_kw: float,
    pv_yield: np.ndarray,
    load_kw: np.ndarray,
    price: np.ndarray,
    feed_in_price: float,
    tech: TechParams,
    keep_series: bool,
    demand_charge_rate: float = 0.0,
    months: Optional[np.ndarray] = None,
) -> DispatchResult:
    pv = pv_kw * pv_yield
    direct = np.minimum(pv, load_kw)
    surplus = pv - direct
    if feed_in_price >= 0:
        export = surplus.copy()
        curtail = np.zeros_like(surplus)
    else:
        export = np.zeros_like(surplus)
        curtail = surplus.copy()
    grid_to_load = load_kw - direct
    baseline = float(np.sum(load_kw * price))
    optimized = float(np.sum(grid_to_load * price) - np.sum(export * feed_in_price))
    base_demand_cost = 0.0
    optimized_demand_cost = 0.0
    if demand_charge_rate != 0.0:
        if months is not None and len(months) == len(load_kw):
            m_arr = np.asarray(months, dtype=int)
            base_demand_cost = float(monthly_peaks(load_kw, m_arr).sum()) * demand_charge_rate
            optimized_demand_cost = float(monthly_peaks(grid_to_load, m_arr).sum()) * demand_charge_rate
        else:
            base_demand_cost = float(np.max(load_kw)) * demand_charge_rate * 12.0
            optimized_demand_cost = float(np.max(grid_to_load)) * demand_charge_rate * 12.0
        baseline += base_demand_cost
        optimized += optimized_demand_cost
    pv_gen = float(np.sum(pv))
    load_total = float(np.sum(load_kw))
    self_consumed = pv_gen - float(np.sum(export)) - float(np.sum(curtail))
    summary = Summary(
        pv_generation_kwh=pv_gen,
        load_kwh=load_total,
        pv_to_load_kwh=float(np.sum(direct)),
        pv_to_battery_kwh=0.0,
        pv_export_kwh=float(np.sum(export)),
        pv_curtail_kwh=float(np.sum(curtail)),
        grid_to_load_kwh=float(np.sum(grid_to_load)),
        grid_to_battery_kwh=0.0,
        battery_to_load_kwh=0.0,
        battery_charge_kwh=0.0,
        battery_discharge_kwh=0.0,
        grid_import_kwh=float(np.sum(grid_to_load)),
        grid_export_kwh=float(np.sum(export)),
        baseline_cost=baseline,
        optimized_cost=optimized,
        annual_savings=baseline - optimized,
        self_consumption_rate=(self_consumed / pv_gen) if pv_gen > 0 else 0.0,
        self_sufficiency_rate=(float(np.sum(direct)) / load_total) if load_total > 0 else 0.0,
        battery_cycles=0.0,
        peak_pv_kw=float(np.max(pv)) if len(pv) else 0.0,
        peak_grid_import_kw=float(np.max(grid_to_load)) if len(grid_to_load) else 0.0,
        stored_energy_start_kwh=0.0,
        stored_energy_end_kwh=0.0,
        baseline_demand_cost=base_demand_cost,
        optimized_demand_cost=optimized_demand_cost,
    )
    series = None
    if keep_series:
        series = {
            "pv_kw": pv,
            "load_kw": load_kw,
            "pv_to_load_kw": direct,
            "pv_to_battery_kw": np.zeros_like(pv),
            "battery_to_load_kw": np.zeros_like(pv),
            "grid_to_load_kw": grid_to_load,
            "grid_to_battery_kw": np.zeros_like(pv),
            "pv_export_kw": export,
            "grid_import_kw": grid_to_load,
            "soc": np.zeros_like(pv),
            "price": price,
        }
    return DispatchResult(summary=summary, series=series)


def simulate_lp(
    pv_kw: float,
    battery_kwh: float,
    pv_yield: np.ndarray,
    load_kw: np.ndarray,
    price: np.ndarray,
    feed_in_price: float,
    periods: Optional[np.ndarray],
    tech: TechParams,
    keep_series: bool = False,
    demand_charge_rate: float = 0.0,
    months: Optional[np.ndarray] = None,
) -> DispatchResult:
    """Solve the perfect-foresight optimal dispatch for a fixed design.

    ``periods`` is accepted for API symmetry with :func:`simulate`; the LP uses
    the hourly ``price`` directly and therefore needs no period labels.

    Terminal condition: end-of-year stored energy must be at least the initial
    stored energy, so the initial battery stock is not counted as free energy.
    """
    if pv_kw < 0 or battery_kwh < 0:
        raise ValueError("pv_kw and battery_kwh must be non-negative")

    y = np.asarray(pv_yield, dtype=float)
    load = np.asarray(load_kw, dtype=float)
    prices = np.asarray(price, dtype=float)
    n = len(load)
    if len(y) != n or len(prices) != n:
        raise ValueError("pv_yield, load_kw and price must have the same length")
    if n == 0:
        raise ValueError("At least one hour is required")
    month_arr: Optional[np.ndarray] = None
    if months is not None:
        month_arr = np.asarray(months, dtype=int)
        if len(month_arr) != n:
            raise ValueError("months must have the same length as load_kw")

    pv = pv_kw * y

    if battery_kwh <= 0.0:
        return _fast_path_no_battery(
            pv_kw, y, load, prices, float(feed_in_price), tech, keep_series,
            demand_charge_rate=demand_charge_rate, months=month_arr,
        )

    usable = battery_kwh * (tech.soc_max - tech.soc_min)
    max_power = battery_kwh * tech.max_c_rate
    eta_c = tech.charge_efficiency
    eta_d = tech.discharge_efficiency
    e0 = min(max(tech.initial_soc * usable, 0.0), usable)
    feed_in = float(feed_in_price)

    # Variable layout: 7 blocks of length n + one energy block of length n+1
    o_direct = 0 * n   # PV -> load
    o_pvch = 1 * n     # PV -> battery
    o_gch = 2 * n      # grid -> battery
    o_dis = 3 * n      # battery -> load
    o_gload = 4 * n    # grid -> load
    o_exp = 5 * n      # PV -> grid
    o_curt = 6 * n     # PV curtailment
    o_e = 7 * n        # stored energy above SOC_min, t = 0..n
    use_monthly = demand_charge_rate != 0.0 and month_arr is not None
    n_months = int(month_arr.max()) + 1 if use_monthly else 0
    o_peak = 8 * n + 1
    total_vars = 8 * n + 1 + (n_months if use_monthly else 0)

    # Objective: minimize grid purchase cost - export revenue (+ demand charge)
    c = np.zeros(total_vars)
    c[o_gload:o_gload + n] = prices
    c[o_gch:o_gch + n] = prices
    c[o_exp:o_exp + n] = -feed_in
    if use_monthly:
        c[o_peak:o_peak + n_months] = demand_charge_rate

    # Equality constraints (3n rows): PV balance, load balance, battery dynamics
    rows: list[int] = []
    cols: list[int] = []
    vals: list[float] = []
    b_eq = np.zeros(3 * n)

    for t in range(n):
        # PV balance: direct + pvch + exp + curt = pv[t]
        r = t
        rows += [r, r, r, r]
        cols += [o_direct + t, o_pvch + t, o_exp + t, o_curt + t]
        vals += [1.0, 1.0, 1.0, 1.0]
        b_eq[r] = pv[t]

        # Load balance: direct + dis + gload = load[t]
        r = n + t
        rows += [r, r, r]
        cols += [o_direct + t, o_dis + t, o_gload + t]
        vals += [1.0, 1.0, 1.0]
        b_eq[r] = load[t]

        # Battery dynamics: e[t+1] - e[t] - eta_c*pvch - eta_c*gch + dis/eta_d = 0
        r = 2 * n + t
        rows += [r, r, r, r, r]
        cols += [o_e + t + 1, o_e + t, o_pvch + t, o_gch + t, o_dis + t]
        vals += [1.0, -1.0, -eta_c, -eta_c, 1.0 / eta_d]
        b_eq[r] = 0.0

    a_eq = coo_matrix(
        (np.asarray(vals), (np.asarray(rows), np.asarray(cols))),
        shape=(3 * n, total_vars),
    ).tocsc()

    # Inequality: charge power pvch + gch <= max_power
    ub_rows = np.repeat(np.arange(n), 2)
    ub_cols = np.empty(2 * n, dtype=int)
    ub_cols[0::2] = o_pvch + np.arange(n)
    ub_cols[1::2] = o_gch + np.arange(n)
    a_ub = coo_matrix(
        (np.ones(2 * n), (ub_rows, ub_cols)), shape=(n, total_vars)
    ).tocsc()
    b_ub = np.full(n, max_power)
    if use_monthly:
        # Monthly peak: gload[t] + gch[t] - peak[month[t]] <= 0
        p_rows = np.repeat(np.arange(n), 3)
        p_cols = np.empty(3 * n, dtype=int)
        p_cols[0::3] = o_gload + np.arange(n)
        p_cols[1::3] = o_gch + np.arange(n)
        p_cols[2::3] = o_peak + month_arr
        p_vals = np.empty(3 * n, dtype=float)
        p_vals[0::3] = 1.0
        p_vals[1::3] = 1.0
        p_vals[2::3] = -1.0
        a_peak = coo_matrix((p_vals, (p_rows, p_cols)), shape=(n, total_vars)).tocsc()
        a_ub = vstack([a_ub, a_peak]).tocsc()
        b_ub = np.concatenate([b_ub, np.zeros(n)])

    # Variable bounds
    lb = np.zeros(total_vars)
    ub = np.full(total_vars, np.inf)
    ub[o_direct:o_direct + n] = np.minimum(pv, load)
    ub[o_pvch:o_pvch + n] = np.minimum(pv, max_power)
    ub[o_gch:o_gch + n] = max_power
    ub[o_dis:o_dis + n] = max_power
    ub[o_gload:o_gload + n] = load
    ub[o_exp:o_exp + n] = pv if feed_in >= 0 else 0.0
    ub[o_curt:o_curt + n] = pv

    lb[o_e:o_e + n + 1] = 0.0
    ub[o_e:o_e + n + 1] = usable
    lb[o_e] = e0
    ub[o_e] = e0
    # Terminal stored energy >= initial stored energy.
    lb[o_e + n] = e0
    if use_monthly:
        lb[o_peak:o_peak + n_months] = 0.0
        ub[o_peak:o_peak + n_months] = float(np.max(load)) + max_power

    res = linprog(
        c,
        A_ub=a_ub,
        b_ub=b_ub,
        A_eq=a_eq,
        b_eq=b_eq,
        bounds=np.column_stack((lb, ub)),
        method="highs",
    )
    if not res.success:
        raise RuntimeError(f"LP dispatch failed: {res.message}")

    x = res.x
    direct = np.clip(x[o_direct:o_direct + n], 0.0, None)
    pvch = np.clip(x[o_pvch:o_pvch + n], 0.0, None)
    gch = np.clip(x[o_gch:o_gch + n], 0.0, None)
    dis = np.clip(x[o_dis:o_dis + n], 0.0, None)
    gload = np.clip(x[o_gload:o_gload + n], 0.0, None)
    exp = np.clip(x[o_exp:o_exp + n], 0.0, None)
    curt = np.clip(x[o_curt:o_curt + n], 0.0, None)
    e = np.clip(x[o_e:o_e + n + 1], 0.0, usable)

    grid_import = gload + gch
    baseline_cost = float(np.sum(load * prices))
    optimized_cost = float(np.sum(grid_import * prices) - np.sum(exp * feed_in))
    base_demand_cost = 0.0
    optimized_demand_cost = 0.0
    if demand_charge_rate != 0.0:
        if use_monthly:
            base_demand_cost = float(monthly_peaks(load, month_arr).sum()) * demand_charge_rate
            optimized_demand_cost = float(monthly_peaks(grid_import, month_arr).sum()) * demand_charge_rate
        else:
            base_demand_cost = float(np.max(load)) * demand_charge_rate * 12.0
            optimized_demand_cost = float(np.max(grid_import)) * demand_charge_rate * 12.0
        baseline_cost += base_demand_cost
        optimized_cost += optimized_demand_cost
    pv_gen = float(np.sum(pv))
    load_total = float(np.sum(load))
    pv_to_load = float(np.sum(direct))
    pv_to_batt = float(np.sum(pvch))
    pv_export = float(np.sum(exp))
    pv_curtail = float(np.sum(curt))
    batt_to_load = float(np.sum(dis))
    self_consumed = pv_gen - pv_export - pv_curtail

    summary = Summary(
        pv_generation_kwh=pv_gen,
        load_kwh=load_total,
        pv_to_load_kwh=pv_to_load,
        pv_to_battery_kwh=pv_to_batt,
        pv_export_kwh=pv_export,
        pv_curtail_kwh=pv_curtail,
        grid_to_load_kwh=float(np.sum(gload)),
        grid_to_battery_kwh=float(np.sum(gch)),
        battery_to_load_kwh=batt_to_load,
        battery_charge_kwh=pv_to_batt + float(np.sum(gch)),
        battery_discharge_kwh=batt_to_load,
        grid_import_kwh=float(np.sum(grid_import)),
        grid_export_kwh=pv_export,
        baseline_cost=baseline_cost,
        optimized_cost=optimized_cost,
        annual_savings=baseline_cost - optimized_cost,
        self_consumption_rate=(self_consumed / pv_gen) if pv_gen > 0 else 0.0,
        self_sufficiency_rate=(
            (pv_to_load + batt_to_load) / load_total if load_total > 0 else 0.0
        ),
        battery_cycles=(batt_to_load / usable) if usable > 0 else 0.0,
        peak_pv_kw=float(np.max(pv)),
        peak_grid_import_kw=float(np.max(grid_import)),
        stored_energy_start_kwh=float(e[0]),
        stored_energy_end_kwh=float(e[n]),
        baseline_demand_cost=base_demand_cost,
        optimized_demand_cost=optimized_demand_cost,
    )

    series = None
    if keep_series:
        series = {
            "pv_kw": pv,
            "load_kw": load,
            "pv_to_load_kw": direct,
            "pv_to_battery_kw": pvch,
            "battery_to_load_kw": dis,
            "grid_to_load_kw": gload,
            "grid_to_battery_kw": gch,
            "pv_export_kw": exp,
            "grid_import_kw": grid_import,
            "soc": tech.soc_min + e[1:] / battery_kwh,
            "price": prices,
        }
    return DispatchResult(summary=summary, series=series)
