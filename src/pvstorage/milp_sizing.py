"""Discrete capacity sizing via typical-day clustering + MILP + full-year check.

Pipeline
--------
1. Cluster the 365 days into K representative days (k-means++ on normalised
   load/PV shapes plus daily energy levels).
2. Solve a small MILP on the K x 24 aggregated hours with integer capacity
   steps (PV multiple of ``pv_step_kw``, battery multiple of
   ``battery_step_kwh``), daily-cyclic battery SOC, perfect-foresight dispatch
   and the same NPV objective as the joint LP.
3. Evaluate the selected discrete capacities on the full 8,760-hour year with
   the rule-based dispatch + finance model, then check neighbouring discrete
   steps (local refinement) on the full year.

The typical-day MILP is an approximation used for screening; the reported
design is always verified on the full 8,760-hour year.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import coo_matrix, vstack

from .models import CandidateResult, Scenario
from .simulate import pv_yield_profile


@dataclass
class MILPSizingResult:
    pv_kw: float
    battery_kwh: float
    k_pv: int
    k_battery: int
    pv_step_kw: float
    battery_step_kwh: float
    n_clusters: int
    milp_status: int
    milp_message: str
    milp_candidate: CandidateResult
    refined: CandidateResult
    candidates: list[CandidateResult]
    representative_days: list[dict]


def cluster_typical_days(
    scenario: Scenario, n_clusters: int = 12, seed: int = 42
) -> list[dict]:
    """Cluster days with k-means++ and return representative-day metadata."""
    n_days = scenario.n_hours // 24
    if n_days * 24 != scenario.n_hours:
        raise ValueError("Hourly data length must be a multiple of 24")
    if not 1 <= n_clusters <= n_days:
        raise ValueError("n_clusters must be between 1 and the number of days")

    y = pv_yield_profile(scenario.effective_irradiance, scenario.temp_c, scenario.tech)
    load_days = scenario.load_kw.reshape(n_days, 24)
    pv_days = y.reshape(n_days, 24)
    load_level = load_days.mean(axis=1)
    pv_level = pv_days.mean(axis=1)
    load_shape = load_days / np.maximum(load_level[:, None], 1e-6)
    pv_shape = pv_days / np.maximum(pv_level[:, None], 1e-6)
    level_scale = np.array(
        [
            load_level / max(float(load_level.mean()), 1e-6),
            pv_level / max(float(pv_level.mean()), 1e-6),
        ]
    ).T
    features = np.hstack([load_shape, pv_shape, level_scale])

    rng = np.random.default_rng(seed)
    centers = [features[rng.integers(n_days)]]
    for _ in range(1, n_clusters):
        min_d2 = np.min(
            [np.sum((features - c) ** 2, axis=1) for c in centers], axis=0
        )
        total = float(min_d2.sum())
        probs = min_d2 / total if total > 0 else np.full(n_days, 1.0 / n_days)
        centers.append(features[rng.choice(n_days, p=probs)])
    centers = np.asarray(centers)

    labels = None
    for _ in range(100):
        dists = ((features[:, None, :] - centers[None, :, :]) ** 2).sum(axis=2)
        new_labels = dists.argmin(axis=1)
        if labels is not None and np.array_equal(new_labels, labels):
            break
        labels = new_labels
        for j in range(n_clusters):
            mask = labels == j
            if mask.any():
                centers[j] = features[mask].mean(axis=0)

    clusters: list[dict] = []
    for j in range(n_clusters):
        idx = np.where(labels == j)[0]
        if len(idx) == 0:
            continue
        d2 = np.sum((features[idx] - centers[j]) ** 2, axis=1)
        medoid = int(idx[int(np.argmin(d2))])
        clusters.append(
            {
                "representative_day": medoid,
                "weight": int(len(idx)),
                "indices": idx.tolist(),
            }
        )
    clusters.sort(key=lambda c: -c["weight"])
    return clusters


def optimize_milp_sizing(
    scenario: Scenario,
    max_pv_kw: float,
    pv_step: float,
    max_battery_kwh: float,
    battery_step: float,
    strategy: str = "tou",
    n_clusters: int = 12,
    time_limit: float = 60.0,
    local_radius: int = 2,
    seed: int = 42,
) -> MILPSizingResult:
    """Typical-day MILP discrete sizing followed by full-year verification."""
    if pv_step <= 0 or battery_step <= 0:
        raise ValueError("pv_step and battery_step must be positive")
    if max_pv_kw < 0 or max_battery_kwh < 0:
        raise ValueError("Capacity bounds must be non-negative")

    tech = scenario.tech
    finance = scenario.finance
    load = scenario.load_kw
    prices_all = scenario.price_profile
    n = len(load)
    y_all = pv_yield_profile(scenario.effective_irradiance, scenario.temp_c, tech)
    feed_in = float(scenario.tariff.feed_in_price)
    demand_rate = float(scenario.tariff.demand_charge_rate)

    n_pv_steps = int(np.floor(max_pv_kw / pv_step + 1e-9))
    n_bat_steps = int(np.floor(max_battery_kwh / battery_step + 1e-9))
    if n_pv_steps < 1 and n_bat_steps < 1:
        raise ValueError("No feasible capacity step within bounds")

    clusters = cluster_typical_days(scenario, n_clusters=n_clusters, seed=seed)
    k_days = len(clusters)
    h_count = 24 * k_days

    load_h = np.zeros(h_count)
    pv_h = np.zeros(h_count)
    price_h = np.zeros(h_count)
    weights = np.zeros(k_days)
    for ci, cl in enumerate(clusters):
        d = cl["representative_day"]
        sl = slice(d * 24, d * 24 + 24)
        agg = slice(ci * 24, (ci + 1) * 24)
        load_h[agg] = load[sl]
        pv_h[agg] = y_all[sl]
        price_h[agg] = prices_all[sl]
        weights[ci] = cl["weight"]
    w_hour = np.repeat(weights, 24)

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
    repl_year = tech.battery_replacement_year
    repl_coeff = (
        tech.battery_replacement_cost_ratio / (1.0 + r) ** repl_year
        if repl_year > 0
        else 0.0
    )

    usable_window = tech.soc_max - tech.soc_min
    eta_c = tech.charge_efficiency
    eta_d = tech.discharge_efficiency
    c_rate = tech.max_c_rate
    use_peak = demand_rate != 0.0

    idx_kpv = 0
    idx_kbat = 1
    o_direct = 2
    o_pvch = 2 + h_count
    o_gch = 2 + 2 * h_count
    o_dis = 2 + 3 * h_count
    o_gload = 2 + 4 * h_count
    o_exp = 2 + 5 * h_count
    o_curt = 2 + 6 * h_count
    o_e = 2 + 7 * h_count
    idx_peak = 2 + 8 * h_count
    total_vars = idx_peak + (1 if use_peak else 0)

    c = np.zeros(total_vars)
    c[idx_kpv] = b * tech.pv_unit_cost * pv_step
    c[idx_kbat] = (b + repl_coeff) * tech.battery_unit_cost * battery_step
    c[o_gload:o_gload + h_count] = a * price_h * w_hour
    c[o_gch:o_gch + h_count] = a * price_h * w_hour
    c[o_exp:o_exp + h_count] = -a * feed_in * w_hour
    if use_peak:
        c[idx_peak] = a * demand_rate * 12.0

    rows_eq: list[int] = []
    cols_eq: list[int] = []
    vals_eq: list[float] = []
    b_eq = np.zeros(3 * h_count)
    for h in range(h_count):
        ci, t = divmod(h, 24)
        # PV balance
        r0 = h
        rows_eq += [r0, r0, r0, r0, r0]
        cols_eq += [o_direct + h, o_pvch + h, o_exp + h, o_curt + h, idx_kpv]
        vals_eq += [1.0, 1.0, 1.0, 1.0, -float(pv_h[h]) * pv_step]
        # Load balance
        r1 = h_count + h
        rows_eq += [r1, r1, r1]
        cols_eq += [o_direct + h, o_dis + h, o_gload + h]
        vals_eq += [1.0, 1.0, 1.0]
        b_eq[r1] = float(load_h[h])
        # Battery dynamics (cyclic within each representative day)
        h_prev = ci * 24 + ((t - 1) % 24)
        r2 = 2 * h_count + h
        rows_eq += [r2, r2, r2, r2, r2]
        cols_eq += [o_e + h, o_e + h_prev, o_pvch + h, o_gch + h, o_dis + h]
        vals_eq += [1.0, -1.0, -eta_c, -eta_c, 1.0 / eta_d]

    a_eq = coo_matrix(
        (np.asarray(vals_eq), (np.asarray(rows_eq), np.asarray(cols_eq))),
        shape=(3 * h_count, total_vars),
    ).tocsc()

    rows_ub: list[int] = []
    cols_ub: list[int] = []
    vals_ub: list[float] = []
    b_ub: list[float] = []
    for h in range(h_count):
        # Charge power: pvch + gch - c_rate*battery_step*k_bat <= 0
        rr = len(b_ub)
        rows_ub += [rr, rr, rr]
        cols_ub += [o_pvch + h, o_gch + h, idx_kbat]
        vals_ub += [1.0, 1.0, -c_rate * battery_step]
        b_ub.append(0.0)
        # Discharge power
        rr = len(b_ub)
        rows_ub += [rr, rr]
        cols_ub += [o_dis + h, idx_kbat]
        vals_ub += [1.0, -c_rate * battery_step]
        b_ub.append(0.0)
        # SOC upper bound
        rr = len(b_ub)
        rows_ub += [rr, rr]
        cols_ub += [o_e + h, idx_kbat]
        vals_ub += [1.0, -usable_window * battery_step]
        b_ub.append(0.0)
        if use_peak:
            rr = len(b_ub)
            rows_ub += [rr, rr, rr]
            cols_ub += [o_gload + h, o_gch + h, idx_peak]
            vals_ub += [1.0, 1.0, -1.0]
            b_ub.append(0.0)

    a_ub = coo_matrix(
        (np.asarray(vals_ub), (np.asarray(rows_ub), np.asarray(cols_ub))),
        shape=(len(b_ub), total_vars),
    ).tocsc()
    constraint_matrix = vstack([a_eq, a_ub]).tocsc()
    lower = np.concatenate([b_eq, np.full(len(b_ub), -np.inf)])
    upper = np.concatenate([b_eq, np.asarray(b_ub, dtype=float)])

    pv_cap_limit = pv_step * n_pv_steps * pv_h
    bat_power_max = c_rate * battery_step * n_bat_steps
    bat_usable_max = usable_window * battery_step * n_bat_steps

    lb = np.zeros(total_vars)
    ub = np.full(total_vars, np.inf)
    ub[idx_kpv] = n_pv_steps
    ub[idx_kbat] = n_bat_steps
    ub[o_direct:o_direct + h_count] = np.minimum(pv_cap_limit, load_h)
    ub[o_pvch:o_pvch + h_count] = np.minimum(pv_cap_limit, bat_power_max)
    ub[o_gch:o_gch + h_count] = bat_power_max
    ub[o_dis:o_dis + h_count] = bat_power_max
    ub[o_gload:o_gload + h_count] = load_h
    ub[o_exp:o_exp + h_count] = pv_cap_limit if feed_in >= 0 else 0.0
    ub[o_curt:o_curt + h_count] = pv_cap_limit
    ub[o_e:o_e + h_count] = bat_usable_max
    if use_peak:
        ub[idx_peak] = float(np.max(load_h)) + bat_power_max

    integrality = np.zeros(total_vars)
    integrality[idx_kpv] = 1
    integrality[idx_kbat] = 1

    res = milp(
        c,
        integrality=integrality,
        bounds=Bounds(lb, ub),
        constraints=LinearConstraint(constraint_matrix, lower, upper),
        options={"time_limit": float(time_limit), "mip_rel_gap": 1e-4, "presolve": True},
    )
    if res.x is None:
        raise RuntimeError(f"MILP sizing failed: {res.message}")
    k_pv = int(np.clip(int(round(res.x[idx_kpv])), 0, n_pv_steps))
    k_bat = int(np.clip(int(round(res.x[idx_kbat])), 0, n_bat_steps))

    periods = scenario.period_profile

    def full_year(kp: int, kb: int) -> CandidateResult:
        from .optimize import evaluate_candidate

        return evaluate_candidate(
            pv_kw=float(kp * pv_step),
            battery_kwh=float(kb * battery_step),
            pv_yield=y_all,
            load_kw=load,
            price=prices_all,
            feed_in_price=feed_in,
            periods=periods,
            tech=tech,
            finance=finance,
            strategy=strategy,
            demand_charge_rate=demand_rate,
            months=scenario.months,
        )

    milp_candidate = full_year(k_pv, k_bat)

    seen: set[tuple[int, int]] = set()
    candidates: list[CandidateResult] = []
    for dk_pv in range(-local_radius, local_radius + 1):
        for dk_bat in range(-local_radius, local_radius + 1):
            kp = k_pv + dk_pv
            kb = k_bat + dk_bat
            if not (0 <= kp <= n_pv_steps and 0 <= kb <= n_bat_steps):
                continue
            if (kp, kb) in seen:
                continue
            seen.add((kp, kb))
            candidates.append(full_year(kp, kb))
    refined = max(candidates, key=lambda cand: (cand.npv, -cand.capex))

    return MILPSizingResult(
        pv_kw=float(k_pv * pv_step),
        battery_kwh=float(k_bat * battery_step),
        k_pv=k_pv,
        k_battery=k_bat,
        pv_step_kw=float(pv_step),
        battery_step_kwh=float(battery_step),
        n_clusters=k_days,
        milp_status=int(res.status),
        milp_message=str(res.message),
        milp_candidate=milp_candidate,
        refined=refined,
        candidates=candidates,
        representative_days=clusters,
    )
