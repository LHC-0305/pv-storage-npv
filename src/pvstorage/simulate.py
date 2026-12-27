"""Hourly PV + battery energy-balance simulation."""
from __future__ import annotations

from typing import Optional

import numpy as np

from .demand import monthly_peaks
from .models import (
    FLAT,
    PEAK,
    VALLEY,
    DispatchResult,
    Summary,
    TechParams,
)


def pv_yield_profile(
    ghi_w_m2: np.ndarray,
    temp_c: Optional[np.ndarray],
    tech: TechParams,
    irradiance_scale: float = 1.0,
) -> np.ndarray:
    """Return hourly PV output per kW installed (kWh/kW per hour).

    P = (GHI / 1000) * PR * (1 + gamma * (T_cell - 25))
    T_cell = T_amb + (NOCT - 20) / 800 * GHI
    """
    ghi = np.clip(np.asarray(ghi_w_m2, dtype=float) * float(irradiance_scale), 0.0, None)
    if temp_c is None:
        temp_factor = np.ones_like(ghi)
    else:
        tamb = np.asarray(temp_c, dtype=float)
        tcell = tamb + (tech.noct_c - 20.0) / 800.0 * ghi
        temp_factor = 1.0 + tech.temp_coeff_per_c * (tcell - 25.0)
        temp_factor = np.clip(temp_factor, 0.5, 1.2)
    yield_profile = (ghi / 1000.0) * tech.performance_ratio * temp_factor
    return np.clip(yield_profile, 0.0, 1.0)


def simulate(
    pv_kw: float,
    battery_kwh: float,
    pv_yield: np.ndarray,
    load_kw: np.ndarray,
    price: np.ndarray,
    feed_in_price: float,
    periods: Optional[np.ndarray],
    tech: TechParams,
    strategy: str = "tou",
    demand_charge_rate: float = 0.0,
    keep_series: bool = False,
    months: Optional[np.ndarray] = None,
) -> DispatchResult:
    """Run one year of hourly energy balance for a candidate design.

    Strategies
    ----------
    ``self_consumption``:
        PV serves load first; surplus charges the battery; remaining surplus is
        exported; any deficit is discharged from the battery, then imported.
    ``tou``:
        Same PV priority, plus grid charging during valley hours and battery
        discharge during peak hours.  Falls back to ``self_consumption`` when
        the tariff has no price spread between valley and peak.

    Demand charge
    -------------
    When ``demand_charge_rate > 0`` and a billing-month index ``months`` is
    supplied (``Scenario.months``), demand charge is computed from true monthly
    peak grid imports (not 12 x annual peak).  Under ``tou`` the battery also
    shaves non-peak deficits above a monthly target cap (85th percentile of
    net-load deficit), while valley charging still prepares for peak hours.

    The dispatch rule is a transparent heuristic, not a global optimum.
    """
    if pv_kw < 0 or battery_kwh < 0:
        raise ValueError("pv_kw and battery_kwh must be non-negative")
    if strategy not in ("tou", "self_consumption"):
        raise ValueError(f"Unknown strategy: {strategy}")

    y = np.asarray(pv_yield, dtype=float)
    loads = np.asarray(load_kw, dtype=float)
    prices = np.asarray(price, dtype=float)
    n = len(loads)
    if len(y) != n or len(prices) != n:
        raise ValueError("pv_yield, load_kw and price must have the same length")

    period_arr = (
        np.full(n, FLAT, dtype=int)
        if periods is None
        else np.asarray(periods, dtype=int)
    )
    if len(period_arr) != n:
        raise ValueError("periods must have the same length as load_kw")
    month_arr: Optional[np.ndarray] = None
    if months is not None:
        month_arr = np.asarray(months, dtype=int)
        if len(month_arr) != n:
            raise ValueError("months must have the same length as load_kw")

    use_tou = False
    if strategy == "tou" and periods is not None:
        peak_mask = period_arr == PEAK
        valley_mask = period_arr == VALLEY
        if peak_mask.any() and valley_mask.any():
            use_tou = bool(
                float(prices[valley_mask].min()) < float(prices[peak_mask].max()) - 1e-12
            )

    # Battery state: e is energy stored above the lower bound, in [0, usable].
    usable = battery_kwh * (tech.soc_max - tech.soc_min)
    max_power = battery_kwh * tech.max_c_rate
    eta_c = tech.charge_efficiency
    eta_d = tech.discharge_efficiency
    soc_min = tech.soc_min
    e = min(max(tech.initial_soc * usable, 0.0), usable)
    e_start = e

    feed_in = float(feed_in_price)
    use_monthly = demand_charge_rate != 0.0 and month_arr is not None
    n_months = int(month_arr.max()) + 1 if use_monthly else 0
    caps_list: list[float] = []
    month_list: list[int] = []
    load_peak_m = np.zeros(n_months, dtype=float)
    import_peak_m = np.zeros(n_months, dtype=float)
    reserve_energy = 0.25 * usable
    if use_monthly:
        # Demand-shaving target: shave the top 15% of each month's load peak.
        caps = np.zeros(n_months, dtype=float)
        for m_i in range(n_months):
            mask = month_arr == m_i
            if mask.any():
                load_peak_m[m_i] = float(np.max(loads[mask]))
                caps[m_i] = 0.85 * load_peak_m[m_i]
        caps_list = caps.tolist()
        month_list = month_arr.tolist()

    pv_to_load = 0.0
    pv_to_batt = 0.0
    pv_export = 0.0
    pv_curtail = 0.0
    grid_to_load = 0.0
    grid_to_batt = 0.0
    batt_to_load = 0.0
    grid_import = 0.0
    grid_export = 0.0
    pv_gen_total = 0.0
    load_total = 0.0
    baseline_cost = 0.0
    optimized_cost = 0.0
    peak_pv = 0.0
    peak_import = 0.0
    peak_load = 0.0

    keep = bool(keep_series)
    if keep:
        s_pv = [0.0] * n
        s_load = [0.0] * n
        s_pv_load = [0.0] * n
        s_pv_batt = [0.0] * n
        s_batt_load = [0.0] * n
        s_grid_load = [0.0] * n
        s_grid_batt = [0.0] * n
        s_export = [0.0] * n
        s_import = [0.0] * n
        s_soc = [0.0] * n
        s_price = [0.0] * n

    y_list = y.tolist()
    load_list = loads.tolist()
    price_list = prices.tolist()
    period_list = period_arr.tolist()

    for i in range(n):
        pv = pv_kw * y_list[i]
        ld = load_list[i]
        p_t = price_list[i]

        if pv >= ld:
            direct = ld
            surplus = pv - ld
            deficit = 0.0
        else:
            direct = pv
            surplus = 0.0
            deficit = ld - pv

        pv_to_load += direct

        charge_used = 0.0
        if surplus > 0.0 and max_power > 0.0 and e < usable:
            room = (usable - e) / eta_c
            ch = surplus
            if ch > room:
                ch = room
            if ch > max_power:
                ch = max_power
            if ch > 0.0:
                pv_to_batt += ch
                e += ch * eta_c
                surplus -= ch
                charge_used = ch

        dis_h = 0.0
        demand_cap = caps_list[month_list[i]] if use_monthly else 0.0
        demand_need = use_monthly and deficit > demand_cap + 1e-9
        if deficit > 0.0 and max_power > 0.0 and e > 0.0:
            if not use_tou:
                target_dis = deficit
            elif period_list[i] == PEAK:
                target_dis = deficit
            elif demand_need and e > reserve_energy:
                # Non-peak demand shaving keeps a 25% energy reserve for peak
                # hours so it does not crowd out TOU arbitrage.
                target_dis = min(
                    deficit - demand_cap, (e - reserve_energy) * eta_d
                )
            else:
                target_dis = 0.0
            if target_dis > 0.0:
                dis = target_dis
                limit = e * eta_d
                if dis > limit:
                    dis = limit
                if dis > max_power:
                    dis = max_power
                if dis > 0.0:
                    dis_h = dis
                    batt_to_load += dis
                    e -= dis / eta_d
                    deficit -= dis

        gch = 0.0
        if use_tou and period_list[i] == VALLEY and max_power > charge_used and e < usable:
            room = (usable - e) / eta_c
            gch = room
            if gch > max_power - charge_used:
                gch = max_power - charge_used
            if use_monthly:
                # Do not create a new monthly demand peak while charging.
                import_room = max(0.0, caps_list[month_list[i]] - deficit)
                if gch > import_room:
                    gch = import_room
            if gch > 0.0:
                grid_to_batt += gch
                e += gch * eta_c

        grid_to_load += deficit
        import_h = deficit + gch
        grid_import += import_h
        if use_monthly:
            m_i = month_list[i]
            if ld > load_peak_m[m_i]:
                load_peak_m[m_i] = ld
            if import_h > import_peak_m[m_i]:
                import_peak_m[m_i] = import_h

        export_h = 0.0
        if surplus > 0.0:
            if feed_in >= 0.0:
                export_h = surplus
                pv_export += surplus
                grid_export += surplus
            else:
                pv_curtail += surplus

        pv_gen_total += pv
        load_total += ld
        baseline_cost += ld * p_t
        optimized_cost += import_h * p_t - export_h * feed_in
        if pv > peak_pv:
            peak_pv = pv
        if import_h > peak_import:
            peak_import = import_h
        if ld > peak_load:
            peak_load = ld

        if keep:
            s_pv[i] = pv
            s_load[i] = ld
            s_pv_load[i] = direct
            s_pv_batt[i] = charge_used
            s_batt_load[i] = dis_h
            s_grid_load[i] = deficit
            s_grid_batt[i] = gch
            s_export[i] = export_h
            s_import[i] = import_h
            s_soc[i] = (soc_min + e / battery_kwh) if battery_kwh > 0 else 0.0
            s_price[i] = p_t

    base_demand_cost = 0.0
    optimized_demand_cost = 0.0
    if demand_charge_rate != 0.0:
        if use_monthly:
            base_demand_cost = float(load_peak_m.sum()) * demand_charge_rate
            optimized_demand_cost = float(import_peak_m.sum()) * demand_charge_rate
        else:
            # Legacy fallback for short horizons without calendar months.
            base_demand_cost = peak_load * demand_charge_rate * 12.0
            optimized_demand_cost = peak_import * demand_charge_rate * 12.0
        baseline_cost += base_demand_cost
        optimized_cost += optimized_demand_cost

    self_consumed = pv_gen_total - pv_export - pv_curtail
    summary = Summary(
        pv_generation_kwh=pv_gen_total,
        load_kwh=load_total,
        pv_to_load_kwh=pv_to_load,
        pv_to_battery_kwh=pv_to_batt,
        pv_export_kwh=pv_export,
        pv_curtail_kwh=pv_curtail,
        grid_to_load_kwh=grid_to_load,
        grid_to_battery_kwh=grid_to_batt,
        battery_to_load_kwh=batt_to_load,
        battery_charge_kwh=pv_to_batt + grid_to_batt,
        battery_discharge_kwh=batt_to_load,
        grid_import_kwh=grid_import,
        grid_export_kwh=grid_export,
        baseline_cost=baseline_cost,
        optimized_cost=optimized_cost,
        annual_savings=baseline_cost - optimized_cost,
        self_consumption_rate=(self_consumed / pv_gen_total) if pv_gen_total > 0 else 0.0,
        self_sufficiency_rate=(
            (pv_to_load + batt_to_load) / load_total if load_total > 0 else 0.0
        ),
        battery_cycles=(batt_to_load / usable) if usable > 0 else 0.0,
        peak_pv_kw=peak_pv,
        peak_grid_import_kw=peak_import,
        stored_energy_start_kwh=e_start,
        stored_energy_end_kwh=e,
        baseline_demand_cost=base_demand_cost,
        optimized_demand_cost=optimized_demand_cost,
    )

    series = None
    if keep:
        series = {
            "pv_kw": np.asarray(s_pv),
            "load_kw": np.asarray(s_load),
            "pv_to_load_kw": np.asarray(s_pv_load),
            "pv_to_battery_kw": np.asarray(s_pv_batt),
            "battery_to_load_kw": np.asarray(s_batt_load),
            "grid_to_load_kw": np.asarray(s_grid_load),
            "grid_to_battery_kw": np.asarray(s_grid_batt),
            "pv_export_kw": np.asarray(s_export),
            "grid_import_kw": np.asarray(s_import),
            "soc": np.asarray(s_soc),
            "price": np.asarray(s_price),
        }
    return DispatchResult(summary=summary, series=series)


def simulate_batch(
    pv_kw: np.ndarray,
    battery_kwh: np.ndarray,
    pv_yield: np.ndarray,
    load_kw: np.ndarray,
    price: np.ndarray,
    feed_in_price: float,
    periods: Optional[np.ndarray],
    tech: TechParams,
    strategy: str = "tou",
) -> dict[str, np.ndarray]:
    """Vectorised energy-only rule simulation across many candidate designs.

    Matches :func:`simulate` exactly when ``demand_charge_rate == 0`` (the
    demand-aware rule uses per-candidate monthly caps and stays in the scalar
    path).  Returns summary arrays with shape ``(n_candidates,)`` plus scalar
    ``baseline_cost`` and ``load_kwh``.
    """
    pv_arr = np.atleast_1d(np.asarray(pv_kw, dtype=float))
    bat_arr = np.atleast_1d(np.asarray(battery_kwh, dtype=float))
    if pv_arr.shape != bat_arr.shape:
        raise ValueError("pv_kw and battery_kwh must have the same shape")
    if (pv_arr < 0).any() or (bat_arr < 0).any():
        raise ValueError("pv_kw and battery_kwh must be non-negative")
    if strategy not in ("tou", "self_consumption"):
        raise ValueError(f"Unknown strategy: {strategy}")

    y = np.asarray(pv_yield, dtype=float)
    loads = np.asarray(load_kw, dtype=float)
    prices = np.asarray(price, dtype=float)
    n = len(loads)
    if len(y) != n or len(prices) != n:
        raise ValueError("pv_yield, load_kw and price must have the same length")
    period_arr = (
        np.full(n, FLAT, dtype=int)
        if periods is None
        else np.asarray(periods, dtype=int)
    )
    if len(period_arr) != n:
        raise ValueError("periods must have the same length as load_kw")

    use_tou = False
    if strategy == "tou" and periods is not None:
        peak_mask = period_arr == PEAK
        valley_mask = period_arr == VALLEY
        if peak_mask.any() and valley_mask.any():
            use_tou = bool(
                float(prices[valley_mask].min()) < float(prices[peak_mask].max()) - 1e-12
            )

    usable = bat_arr * (tech.soc_max - tech.soc_min)
    max_power = bat_arr * tech.max_c_rate
    eta_c = tech.charge_efficiency
    eta_d = tech.discharge_efficiency
    e = np.clip(tech.initial_soc * usable, 0.0, usable)
    e_start = e.copy()
    feed_in = float(feed_in_price)
    c = pv_arr.shape[0]

    def zeros() -> np.ndarray:
        return np.zeros(c, dtype=float)

    pv_to_load = zeros()
    pv_to_batt = zeros()
    pv_export = zeros()
    grid_to_load = zeros()
    grid_to_batt = zeros()
    batt_to_load = zeros()
    grid_import = zeros()
    grid_export = zeros()
    pv_gen_total = zeros()
    optimized_cost = zeros()
    peak_pv = zeros()
    peak_import = zeros()
    baseline_cost = float(np.sum(loads * prices))
    load_total = float(np.sum(loads))

    for i in range(n):
        pv = pv_arr * y[i]
        ld = loads[i]
        p_t = prices[i]
        direct = np.minimum(pv, ld)
        surplus = pv - direct
        deficit = ld - direct
        pv_to_load += direct

        active = (surplus > 0.0) & (max_power > 0.0) & (e < usable)
        room = np.where(active, (usable - e) / eta_c, 0.0)
        ch = np.where(active, np.minimum(np.minimum(surplus, room), max_power), 0.0)
        e += ch * eta_c
        surplus -= ch
        pv_to_batt += ch
        charge_used = ch

        can_dis = (period_arr[i] == PEAK) if use_tou else True
        cond = (deficit > 0.0) & (max_power > 0.0) & (e > 0.0) & can_dis
        dis = np.where(cond, np.minimum(np.minimum(deficit, e * eta_d), max_power), 0.0)
        batt_to_load += dis
        e -= dis / eta_d
        deficit -= dis

        gch = zeros()
        if use_tou and period_arr[i] == VALLEY:
            cond2 = (max_power > charge_used) & (e < usable)
            room2 = np.where(cond2, (usable - e) / eta_c, 0.0)
            gch = np.where(cond2, np.minimum(room2, max_power - charge_used), 0.0)
            e += gch * eta_c

        export_h = surplus
        import_h = deficit + gch
        grid_to_load += deficit
        grid_to_batt += gch
        pv_export += export_h
        grid_import += import_h
        grid_export += export_h
        pv_gen_total += pv
        optimized_cost += import_h * p_t - export_h * feed_in
        peak_pv = np.maximum(peak_pv, pv)
        peak_import = np.maximum(peak_import, import_h)

    annual_savings = baseline_cost - optimized_cost
    self_consumed = pv_gen_total - pv_export
    safe_pv = np.where(pv_gen_total > 0, pv_gen_total, 1.0)
    safe_load = load_total if load_total > 0 else 1.0
    safe_usable = np.where(usable > 0, usable, 1.0)
    return {
        "pv_generation_kwh": pv_gen_total,
        "load_kwh": load_total,
        "pv_to_load_kwh": pv_to_load,
        "pv_to_battery_kwh": pv_to_batt,
        "pv_export_kwh": pv_export,
        "pv_curtail_kwh": zeros(),
        "grid_to_load_kwh": grid_to_load,
        "grid_to_battery_kwh": grid_to_batt,
        "battery_to_load_kwh": batt_to_load,
        "battery_charge_kwh": pv_to_batt + grid_to_batt,
        "battery_discharge_kwh": batt_to_load,
        "grid_import_kwh": grid_import,
        "grid_export_kwh": grid_export,
        "baseline_cost": baseline_cost,
        "optimized_cost": optimized_cost,
        "annual_savings": annual_savings,
        "self_consumption_rate": np.where(pv_gen_total > 0, self_consumed / safe_pv, 0.0),
        "self_sufficiency_rate": (pv_to_load + batt_to_load) / safe_load,
        "battery_cycles": batt_to_load / safe_usable,
        "peak_pv_kw": peak_pv,
        "peak_grid_import_kw": peak_import,
        "stored_energy_start_kwh": e_start,
        "stored_energy_end_kwh": e,
        "baseline_demand_cost": zeros(),
        "optimized_demand_cost": zeros(),
    }
