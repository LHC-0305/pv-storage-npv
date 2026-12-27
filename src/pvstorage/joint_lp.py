"""Joint capacity + dispatch linear programming (continuous sizing upper bound).

Unlike the grid search (rule-based dispatch, discrete capacities), this module
co-optimises PV capacity, battery capacity and hourly dispatch in one LP:

    maximise NPV = A * S1 - B * CAPEX - replacement_term * C_bat

Because project NPV is linear in capacities and hourly flows, the problem is a
pure LP (no binary variables): PV output scales with C_pv, battery power and
energy scale with C_bat.  The solution is a theoretical upper bound that assumes
perfect foresight and continuous capacities; it is used to gauge how far the
grid search + rule-based dispatch is from the joint optimum.
"""
from __future__ import annotations

import time
from typing import Optional

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, linprog, milp
from scipy.sparse import coo_matrix, vstack

from .demand import monthly_peaks
from .finance import evaluate_finance
from .models import (
    DispatchResult,
    JointLPResult,
    Scenario,
    Summary,
)
from .simulate import pv_yield_profile


def optimize_joint_lp(
    scenario: Scenario,
    max_pv_kw: float,
    max_battery_kwh: float,
    method: str = "highs",
    pv_step: Optional[float] = None,
    battery_step: Optional[float] = None,
    time_limit: float = 60.0,
    mip_rel_gap: float = 1e-4,
) -> JointLPResult:
    """Co-optimise PV/battery capacities and dispatch with a perfect-foresight model.

    Without ``pv_step`` / ``battery_step`` this is a pure LP with continuous
    capacities.  When either step is given, the corresponding capacity becomes
    an integer number of steps and the problem is solved as a full-year MILP
    (8,760 hourly dispatch + discrete capacity sizing) with HiGHS.
    """
    if max_pv_kw < 0 or max_battery_kwh < 0:
        raise ValueError("Capacity bounds must be non-negative")
    if pv_step is not None and pv_step <= 0:
        raise ValueError("pv_step must be positive")
    if battery_step is not None and battery_step <= 0:
        raise ValueError("battery_step must be positive")

    t_start = time.perf_counter()
    pv_unit = float(pv_step) if pv_step is not None else 1.0
    bat_unit = float(battery_step) if battery_step is not None else 1.0
    n_pv_steps = int(np.floor(max_pv_kw / pv_unit + 1e-9))
    n_bat_steps = int(np.floor(max_battery_kwh / bat_unit + 1e-9))
    if n_pv_steps < 1 and n_bat_steps < 1:
        raise ValueError("No feasible capacity step within bounds")
    discrete = pv_step is not None or battery_step is not None
    pv_cap_max = n_pv_steps * pv_unit
    bat_cap_max = n_bat_steps * bat_unit

    tech = scenario.tech
    finance = scenario.finance
    load = scenario.load_kw
    prices = scenario.price_profile
    n = len(load)
    y_unit = pv_yield_profile(scenario.effective_irradiance, scenario.temp_c, tech)
    feed_in = float(scenario.tariff.feed_in_price)
    demand_rate = float(scenario.tariff.demand_charge_rate)
    month_arr = scenario.months

    usable_window = tech.soc_max - tech.soc_min
    eta_c = tech.charge_efficiency
    eta_d = tech.discharge_efficiency
    c_rate = tech.max_c_rate
    init_frac = tech.initial_soc
    max_power = bat_cap_max * c_rate
    max_usable = bat_cap_max * usable_window
    max_peak = float(np.max(load)) + max_power

    # NPV = A*S1 - B*CAPEX - repl_coeff*C_bat
    n_years = finance.lifetime_years
    r = finance.discount_rate
    a = 0.0
    om_sum = 0.0
    for year in range(1, n_years + 1):
        disc = 1.0 / (1.0 + r) ** year
        a += (
            (1.0 - finance.pv_degradation) ** (year - 1)
            * (1.0 + finance.price_escalation) ** (year - 1)
            * disc
        )
        om_sum += (1.0 + finance.om_escalation) ** (year - 1) * disc
    b = 1.0 + tech.om_rate * om_sum

    replacement_year = tech.battery_replacement_year
    joint: Optional[JointLPResult] = None

    # Iterate at most 3 times so the LP replacement year matches the finance
    # model's effective replacement year (cycle-life constraint).
    for _ in range(3):
        repl_coeff = (
            tech.battery_replacement_cost_ratio / (1.0 + r) ** replacement_year
            if replacement_year > 0
            else 0.0
        )
        use_peak = demand_rate != 0.0
        use_monthly = use_peak and month_arr is not None
        n_months = int(month_arr.max()) + 1 if use_monthly else 0

        # Variable layout
        idx_cpv = 0
        idx_cbat = 1
        o_direct = 2
        o_pvch = 2 + n
        o_gch = 2 + 2 * n
        o_dis = 2 + 3 * n
        o_gload = 2 + 4 * n
        o_exp = 2 + 5 * n
        o_curt = 2 + 6 * n
        o_e = 2 + 7 * n  # length n+1
        idx_peak = 2 + 8 * n + 1
        total_vars = idx_peak + (n_months if use_monthly else (1 if use_peak else 0))

        c = np.zeros(total_vars)
        c[idx_cpv] = b * tech.pv_unit_cost * pv_unit
        c[idx_cbat] = (b + repl_coeff) * tech.battery_unit_cost * bat_unit
        c[o_gload:o_gload + n] = a * prices
        c[o_gch:o_gch + n] = a * prices
        c[o_exp:o_exp + n] = -a * feed_in
        if use_monthly:
            c[idx_peak:idx_peak + n_months] = a * demand_rate
        elif use_peak:
            c[idx_peak] = a * demand_rate * 12.0

        # Equality constraints: PV balance, load balance, battery dynamics, e0
        rows: list[int] = []
        cols: list[int] = []
        vals: list[float] = []
        n_eq = 3 * n + 1
        b_eq = np.zeros(n_eq)
        for t in range(n):
            # PV balance: direct + pvch + exp + curt - y[t]*C_pv = 0
            r0 = t
            rows += [r0, r0, r0, r0, r0]
            cols += [o_direct + t, o_pvch + t, o_exp + t, o_curt + t, idx_cpv]
            vals += [1.0, 1.0, 1.0, 1.0, -float(y_unit[t]) * pv_unit]
            b_eq[r0] = 0.0

            # Load balance: direct + dis + gload = load[t]
            r1 = n + t
            rows += [r1, r1, r1]
            cols += [o_direct + t, o_dis + t, o_gload + t]
            vals += [1.0, 1.0, 1.0]
            b_eq[r1] = float(load[t])

            # Battery dynamics
            r2 = 2 * n + t
            rows += [r2, r2, r2, r2, r2]
            cols += [o_e + t + 1, o_e + t, o_pvch + t, o_gch + t, o_dis + t]
            vals += [1.0, -1.0, -eta_c, -eta_c, 1.0 / eta_d]
            b_eq[r2] = 0.0

        # Initial stored energy: e[0] - init_frac*usable_window*C_bat = 0
        r0 = 3 * n
        rows += [r0, r0]
        cols += [o_e, idx_cbat]
        vals += [1.0, -init_frac * usable_window * bat_unit]
        b_eq[r0] = 0.0

        a_eq = coo_matrix(
            (np.asarray(vals), (np.asarray(rows), np.asarray(cols))),
            shape=(n_eq, total_vars),
        ).tocsc()

        # Inequality constraints
        ub_rows: list[int] = []
        ub_cols: list[int] = []
        ub_vals: list[float] = []
        b_ub: list[float] = []

        # Charge power: pvch + gch - c_rate*C_bat <= 0
        for t in range(n):
            rr = len(b_ub)
            ub_rows += [rr, rr, rr]
            ub_cols += [o_pvch + t, o_gch + t, idx_cbat]
            ub_vals += [1.0, 1.0, -c_rate * bat_unit]
            b_ub.append(0.0)

        # Discharge power: dis - c_rate*C_bat <= 0
        for t in range(n):
            rr = len(b_ub)
            ub_rows += [rr, rr]
            ub_cols += [o_dis + t, idx_cbat]
            ub_vals += [1.0, -c_rate * bat_unit]
            b_ub.append(0.0)

        # SOC upper bound: e[t] - usable_window*C_bat <= 0, t = 1..n
        for t in range(1, n + 1):
            rr = len(b_ub)
            ub_rows += [rr, rr]
            ub_cols += [o_e + t, idx_cbat]
            ub_vals += [1.0, -usable_window * bat_unit]
            b_ub.append(0.0)

        # Terminal stored energy >= initial: e[0] - e[n] <= 0
        rr = len(b_ub)
        ub_rows += [rr, rr]
        ub_cols += [o_e, o_e + n]
        ub_vals += [1.0, -1.0]
        b_ub.append(0.0)

        if use_monthly:
            # Monthly peak grid import: gload + gch - peak[month[t]] <= 0
            for t in range(n):
                rr = len(b_ub)
                ub_rows += [rr, rr, rr]
                ub_cols += [o_gload + t, o_gch + t, idx_peak + int(month_arr[t])]
                ub_vals += [1.0, 1.0, -1.0]
                b_ub.append(0.0)
        elif use_peak:
            # Legacy single annual peak (12 x annual peak fallback).
            for t in range(n):
                rr = len(b_ub)
                ub_rows += [rr, rr, rr]
                ub_cols += [o_gload + t, o_gch + t, idx_peak]
                ub_vals += [1.0, 1.0, -1.0]
                b_ub.append(0.0)

        a_ub = coo_matrix(
            (np.asarray(ub_vals), (np.asarray(ub_rows), np.asarray(ub_cols))),
            shape=(len(b_ub), total_vars),
        ).tocsc()
        b_ub_arr = np.asarray(b_ub, dtype=float)

        lb = np.zeros(total_vars)
        ub = np.full(total_vars, np.inf)
        ub[idx_cpv] = float(n_pv_steps)
        ub[idx_cbat] = float(n_bat_steps)
        pv_cap_limit = pv_cap_max * y_unit
        ub[o_direct:o_direct + n] = np.minimum(pv_cap_limit, load)
        ub[o_pvch:o_pvch + n] = np.minimum(pv_cap_limit, max_power)
        ub[o_gch:o_gch + n] = max_power
        ub[o_dis:o_dis + n] = max_power
        ub[o_gload:o_gload + n] = load
        ub[o_exp:o_exp + n] = pv_cap_limit if feed_in >= 0 else 0.0
        ub[o_curt:o_curt + n] = pv_cap_limit
        ub[o_e:o_e + n + 1] = max_usable
        if use_monthly:
            ub[idx_peak:idx_peak + n_months] = max_peak
        elif use_peak:
            ub[idx_peak] = max_peak

        if discrete:
            integrality = np.zeros(total_vars)
            if pv_step is not None:
                integrality[idx_cpv] = 1
            if battery_step is not None:
                integrality[idx_cbat] = 1
            a_all = vstack([a_eq, a_ub]).tocsc()
            lower = np.concatenate([b_eq, np.full(len(b_ub), -np.inf)])
            upper = np.concatenate([b_eq, b_ub_arr])
            res = milp(
                c,
                integrality=integrality,
                bounds=Bounds(lb, ub),
                constraints=LinearConstraint(a_all, lower, upper),
                options={
                    "time_limit": float(time_limit),
                    "mip_rel_gap": float(mip_rel_gap),
                    "presolve": True,
                },
            )
            if res.x is None:
                raise RuntimeError(f"Joint MILP failed: {res.message}")
        else:
            res = linprog(
                c,
                A_ub=a_ub,
                b_ub=b_ub_arr,
                A_eq=a_eq,
                b_eq=b_eq,
                bounds=np.column_stack((lb, ub)),
                method=method,
            )
            if not res.success:
                raise RuntimeError(f"Joint LP failed: {res.message}")

        x = res.x
        if pv_step is not None:
            k_pv = float(np.clip(round(float(x[idx_cpv])), 0, n_pv_steps))
            pv_kw = max(0.0, k_pv * pv_unit)
        else:
            pv_kw = max(0.0, float(x[idx_cpv]))
        if battery_step is not None:
            k_bat = float(np.clip(round(float(x[idx_cbat])), 0, n_bat_steps))
            battery_kwh = max(0.0, k_bat * bat_unit)
        else:
            battery_kwh = max(0.0, float(x[idx_cbat]))
        direct = np.clip(x[o_direct:o_direct + n], 0.0, None)
        pvch = np.clip(x[o_pvch:o_pvch + n], 0.0, None)
        gch = np.clip(x[o_gch:o_gch + n], 0.0, None)
        dis = np.clip(x[o_dis:o_dis + n], 0.0, None)
        gload = np.clip(x[o_gload:o_gload + n], 0.0, None)
        exp = np.clip(x[o_exp:o_exp + n], 0.0, None)
        curt = np.clip(x[o_curt:o_curt + n], 0.0, None)
        e = np.clip(x[o_e:o_e + n + 1], 0.0, max_usable)

        pv = pv_kw * y_unit
        grid_import = gload + gch
        baseline_cost = float(np.sum(load * prices))
        optimized_cost = float(np.sum(grid_import * prices) - np.sum(exp * feed_in))
        base_demand_cost = 0.0
        optimized_demand_cost = 0.0
        if use_peak:
            if use_monthly:
                base_demand_cost = float(monthly_peaks(load, month_arr).sum()) * demand_rate
                optimized_demand_cost = float(monthly_peaks(grid_import, month_arr).sum()) * demand_rate
            else:
                base_demand_cost = float(np.max(load)) * demand_rate * 12.0
                optimized_demand_cost = float(np.max(grid_import)) * demand_rate * 12.0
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
            battery_cycles=(
                batt_to_load / (battery_kwh * usable_window)
                if battery_kwh > 1e-9
                else 0.0
            ),
            peak_pv_kw=float(np.max(pv)) if n else 0.0,
            peak_grid_import_kw=float(np.max(grid_import)),
            stored_energy_start_kwh=float(e[0]),
            stored_energy_end_kwh=float(e[n]),
            baseline_demand_cost=base_demand_cost,
            optimized_demand_cost=optimized_demand_cost,
        )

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
            "soc": (
                tech.soc_min + e[1:] / battery_kwh if battery_kwh > 1e-9 else np.zeros(n)
            ),
            "price": prices,
        }
        dispatch = DispatchResult(summary=summary, series=series)
        fin = evaluate_finance(summary, pv_kw, battery_kwh, tech, finance)
        joint = JointLPResult(
            pv_kw=pv_kw,
            battery_kwh=battery_kwh,
            summary=summary,
            finance=fin,
            dispatch=dispatch,
            status=str(res.status),
            solver="milp" if discrete else "lp",
            pv_step_kw=pv_step,
            battery_step_kwh=battery_step,
            solve_seconds=time.perf_counter() - t_start,
        )

        # Re-solve only if cycle-life triggers an earlier replacement year than
        # the one used in the LP objective.
        if battery_kwh <= 1e-9 or fin.replacement_year == replacement_year:
            break
        replacement_year = fin.replacement_year

    assert joint is not None
    return joint
