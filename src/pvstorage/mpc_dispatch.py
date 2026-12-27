"""Day-ahead rolling-horizon MPC dispatch benchmark.

Each day (24 h) solves a small LP using perfect day-ahead forecasts, carries
the battery SOC from the previous day, and enforces a daily cyclic terminal
constraint (end-of-day stored energy >= start-of-day stored energy).  The
resulting dispatch is implementable online (only day-ahead information) and
sits between the rule-based heuristic and the full-year perfect-foresight LP.
"""
from __future__ import annotations

from typing import Optional

import numpy as np
from scipy.optimize import linprog

from .models import DispatchResult, Summary, TechParams
from .simulate import simulate


def simulate_mpc(
    pv_kw: float,
    battery_kwh: float,
    pv_yield: np.ndarray,
    load_kw: np.ndarray,
    price: np.ndarray,
    feed_in_price: float,
    periods: Optional[np.ndarray],
    tech: TechParams,
    horizon: int = 24,
    keep_series: bool = False,
) -> DispatchResult:
    """Run day-ahead rolling-horizon MPC dispatch for a fixed design.

    ``periods`` is accepted for signature symmetry with :func:`simulate`; the
    MPC objective uses the hourly energy price and feed-in tariff directly.
    """
    if pv_kw < 0 or battery_kwh < 0:
        raise ValueError("pv_kw and battery_kwh must be non-negative")
    if horizon < 1:
        raise ValueError("horizon must be >= 1")
    y = np.asarray(pv_yield, dtype=float)
    loads = np.asarray(load_kw, dtype=float)
    prices = np.asarray(price, dtype=float)
    n = len(loads)
    if len(y) != n or len(prices) != n:
        raise ValueError("pv_yield, load_kw and price must have the same length")
    if battery_kwh <= 0.0:
        return simulate(
            pv_kw, 0.0, y, loads, prices, feed_in_price, periods, tech,
            strategy="self_consumption", keep_series=keep_series,
        )

    eta_c = tech.charge_efficiency
    eta_d = tech.discharge_efficiency
    usable = battery_kwh * (tech.soc_max - tech.soc_min)
    max_power = battery_kwh * tech.max_c_rate
    e0 = min(max(tech.initial_soc * usable, 0.0), usable)
    e_start = e0
    feed_in = float(feed_in_price)
    pv_all = pv_kw * y

    pv_to_load = np.zeros(n, dtype=float)
    pv_to_batt = np.zeros(n, dtype=float)
    batt_to_load = np.zeros(n, dtype=float)
    grid_to_load = np.zeros(n, dtype=float)
    grid_to_batt = np.zeros(n, dtype=float)
    pv_export = np.zeros(n, dtype=float)
    e_series = np.zeros(n, dtype=float)

    H = int(horizon)
    for start in range(0, n, H):
        end = min(start + H, n)
        m = end - start
        pv_d = pv_all[start:end]
        load_d = loads[start:end]
        price_d = prices[start:end]

        # Variable layout: direct, pvch, dis, gload, gch, exp (each m), e (m+1)
        o_direct = 0
        o_pvch = m
        o_dis = 2 * m
        o_gload = 3 * m
        o_gch = 4 * m
        o_exp = 5 * m
        o_e = 6 * m
        nvar = 7 * m + 1

        c = np.zeros(nvar)
        c[o_gload:o_gload + m] = price_d
        c[o_gch:o_gch + m] = price_d
        c[o_exp:o_exp + m] = -feed_in

        a_eq = np.zeros((3 * m + 1, nvar))
        b_eq = np.zeros(3 * m + 1)
        for t in range(m):
            # PV balance: direct + pvch + exp = pv
            a_eq[t, o_direct + t] = 1.0
            a_eq[t, o_pvch + t] = 1.0
            a_eq[t, o_exp + t] = 1.0
            b_eq[t] = pv_d[t]
            # Load balance: direct + dis + gload = load
            a_eq[m + t, o_direct + t] = 1.0
            a_eq[m + t, o_dis + t] = 1.0
            a_eq[m + t, o_gload + t] = 1.0
            b_eq[m + t] = load_d[t]
            # Battery dynamics
            a_eq[2 * m + t, o_e + t + 1] = 1.0
            a_eq[2 * m + t, o_e + t] = -1.0
            a_eq[2 * m + t, o_pvch + t] = -eta_c
            a_eq[2 * m + t, o_gch + t] = -eta_c
            a_eq[2 * m + t, o_dis + t] = 1.0 / eta_d
            b_eq[2 * m + t] = 0.0
        a_eq[3 * m, o_e] = 1.0
        b_eq[3 * m] = e0

        a_ub = np.zeros((2 * m, nvar))
        b_ub = np.zeros(2 * m)
        for t in range(m):
            a_ub[t, o_pvch + t] = 1.0
            a_ub[t, o_gch + t] = 1.0
            b_ub[t] = max_power
            a_ub[m + t, o_dis + t] = 1.0
            b_ub[m + t] = max_power

        lb = np.zeros(nvar)
        ub = np.full(nvar, np.inf)
        ub[o_direct:o_direct + m] = load_d
        ub[o_pvch:o_pvch + m] = max_power
        ub[o_dis:o_dis + m] = max_power
        ub[o_gload:o_gload + m] = load_d
        ub[o_gch:o_gch + m] = max_power
        ub[o_exp:o_exp + m] = pv_d
        ub[o_e:o_e + m + 1] = usable
        lb[o_e] = e0
        ub[o_e] = e0
        # Daily cyclic terminal constraint: end-of-day stored energy >= start.
        lb[o_e + m] = e0

        res = linprog(
            c, A_ub=a_ub, b_ub=b_ub, A_eq=a_eq, b_eq=b_eq,
            bounds=np.column_stack((lb, ub)), method="highs",
        )
        if not res.success or res.x is None:
            raise RuntimeError(f"MPC LP failed on day starting at hour {start}: {res.message}")
        x = res.x
        sl = slice(start, end)
        pv_to_load[sl] = x[o_direct:o_direct + m]
        pv_to_batt[sl] = x[o_pvch:o_pvch + m]
        batt_to_load[sl] = x[o_dis:o_dis + m]
        grid_to_load[sl] = x[o_gload:o_gload + m]
        grid_to_batt[sl] = x[o_gch:o_gch + m]
        pv_export[sl] = x[o_exp:o_exp + m]
        e_series[sl] = x[o_e:o_e + m]
        e0 = float(x[o_e + m])

    grid_import = grid_to_load + grid_to_batt
    pv_gen_total = float(np.sum(pv_all))
    load_total = float(np.sum(loads))
    baseline_cost = float(np.sum(loads * prices))
    optimized_cost = float(np.sum(grid_import * prices) - np.sum(pv_export * feed_in))
    self_consumed = pv_gen_total - float(np.sum(pv_export))
    summary = Summary(
        pv_generation_kwh=pv_gen_total,
        load_kwh=load_total,
        pv_to_load_kwh=float(np.sum(pv_to_load)),
        pv_to_battery_kwh=float(np.sum(pv_to_batt)),
        pv_export_kwh=float(np.sum(pv_export)),
        pv_curtail_kwh=0.0,
        grid_to_load_kwh=float(np.sum(grid_to_load)),
        grid_to_battery_kwh=float(np.sum(grid_to_batt)),
        battery_to_load_kwh=float(np.sum(batt_to_load)),
        battery_charge_kwh=float(np.sum(pv_to_batt + grid_to_batt)),
        battery_discharge_kwh=float(np.sum(batt_to_load)),
        grid_import_kwh=float(np.sum(grid_import)),
        grid_export_kwh=float(np.sum(pv_export)),
        baseline_cost=baseline_cost,
        optimized_cost=optimized_cost,
        annual_savings=baseline_cost - optimized_cost,
        self_consumption_rate=(self_consumed / pv_gen_total) if pv_gen_total > 0 else 0.0,
        self_sufficiency_rate=(
            (float(np.sum(pv_to_load)) + float(np.sum(batt_to_load))) / load_total
            if load_total > 0 else 0.0
        ),
        battery_cycles=(float(np.sum(batt_to_load)) / usable) if usable > 0 else 0.0,
        peak_pv_kw=float(np.max(pv_all)),
        peak_grid_import_kw=float(np.max(grid_import)),
        stored_energy_start_kwh=e_start,
        stored_energy_end_kwh=e0,
    )

    series = None
    if keep_series:
        soc = np.where(battery_kwh > 0, tech.soc_min + e_series / battery_kwh, 0.0)
        series = {
            "pv_kw": pv_all,
            "load_kw": loads,
            "pv_to_load_kw": pv_to_load,
            "pv_to_battery_kw": pv_to_batt,
            "battery_to_load_kw": batt_to_load,
            "grid_to_load_kw": grid_to_load,
            "grid_to_battery_kw": grid_to_batt,
            "pv_export_kw": pv_export,
            "grid_import_kw": grid_import,
            "soc": soc,
            "price": prices,
        }
    return DispatchResult(summary=summary, series=series)
