"""Rainflow-based battery degradation and health assessment.

The core financial model uses a transparent equivalent-full-cycle heuristic
(``replacement_year = min(configured year, cycle_life / annual_cycles)``).
This module adds a physics-informed check on the simulated hourly SOC series:

* rainflow cycle counting (ASTM E1049 four-point algorithm) on SOC turning
  points;
* depth-of-discharge (DoD) dependent cycle life ``N(DoD) = N_full * (1/DoD)^k``
  (Wöhler power law, ``k = battery_cycle_life_exponent``);
* linear damage accumulation (Palmgren-Miner) and a separate calendar life;
* end-of-life year = first of cycle life or calendar life (80% SOH criterion).

All DoD values are expressed as a fraction of the usable SOC window
(``soc_max - soc_min``), so a full swing from ``soc_min`` to ``soc_max`` has
DoD = 1.0 and corresponds to one equivalent full cycle.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

import numpy as np

from .models import TechParams


@dataclass
class BatteryHealthResult:
    """Rainflow-based battery health metrics for one simulated year."""

    rainflow_cycles: float
    equivalent_full_cycles: float
    max_dod: float
    mean_dod: float
    annual_damage: float
    cycle_life_years: Optional[float]
    calendar_life_years: Optional[float]
    eol_years: Optional[float]
    eol_year: Optional[int]
    model_replacement_year: int
    dod_histogram: list[dict[str, float]]
    n_raw_cycles: int = 0


def _turning_points(values: np.ndarray) -> list[float]:
    """Extract alternating local extrema (turning points) from a series."""
    x = np.asarray(values, dtype=float).ravel()
    if x.size == 0:
        return []
    # Collapse consecutive duplicates.
    tp: list[float] = [float(x[0])]
    for v in x[1:]:
        fv = float(v)
        if fv != tp[-1]:
            tp.append(fv)
    if len(tp) <= 2:
        return tp
    # Keep only interior points where the monotonic direction reverses.
    pts: list[float] = [tp[0]]
    for i in range(1, len(tp) - 1):
        if (tp[i] - tp[i - 1]) * (tp[i + 1] - tp[i]) < 0.0:
            pts.append(tp[i])
    pts.append(tp[-1])
    return pts


def rainflow_count(values: np.ndarray) -> list[tuple[float, float]]:
    """Count cycles with the ASTM E1049 four-point rainflow algorithm.

    Parameters
    ----------
    values:
        One-dimensional series (e.g. hourly SOC or DoD).

    Returns
    -------
    list of ``(range, count)`` where ``count`` is 1.0 for a full cycle and
    0.5 for a residual half cycle.  ``range`` uses the same unit as ``values``.
    """
    pts = _turning_points(values)
    if len(pts) < 2:
        return []
    cycles: list[tuple[float, float]] = []
    stack: list[float] = []
    for p in pts:
        stack.append(p)
        while len(stack) >= 4:
            a, b, c, d = stack[-4], stack[-3], stack[-2], stack[-1]
            r_ab = abs(b - a)
            r_bc = abs(c - b)
            r_cd = abs(d - c)
            if r_bc <= r_ab and r_bc <= r_cd:
                cycles.append((r_bc, 1.0))
                # Remove the two inner points b and c.
                del stack[-3:-1]
            else:
                break
    # Remaining points form residual half cycles.
    for i in range(len(stack) - 1):
        r = abs(stack[i + 1] - stack[i])
        if r > 0.0:
            cycles.append((r, 0.5))
    return cycles


def assess_battery_health(
    soc_series: np.ndarray,
    tech: TechParams,
    equivalent_full_cycles: float = 0.0,
    model_replacement_year: int = 0,
    n_hist_bins: int = 10,
) -> BatteryHealthResult:
    """Assess cycle life and end-of-life year from an hourly SOC series.

    ``equivalent_full_cycles`` is the throughput-based cycle count already
    reported by the simulation (``battery_discharge / usable_capacity``); it is
    kept alongside the rainflow count for comparison.
    """
    soc = np.asarray(soc_series, dtype=float).ravel()
    usable_window = tech.soc_max - tech.soc_min
    if usable_window <= 0.0:
        raise ValueError("Require soc_max > soc_min")
    if n_hist_bins < 1:
        raise ValueError("n_hist_bins must be >= 1")

    raw = rainflow_count(soc)
    total_cycles = 0.0
    weighted_depth = 0.0
    max_depth = 0.0
    damage = 0.0
    hist = np.zeros(int(n_hist_bins), dtype=float)
    bin_width = 1.0 / float(n_hist_bins)

    for rng, cnt in raw:
        depth = min(1.0, max(0.0, float(rng) / usable_window))
        if depth <= 1e-12:
            continue
        total_cycles += cnt
        weighted_depth += cnt * depth
        if depth > max_depth:
            max_depth = depth
        bin_idx = min(int(depth / bin_width), int(n_hist_bins) - 1)
        hist[bin_idx] += cnt
        if tech.battery_cycle_life > 0:
            n_life = tech.battery_cycle_life * (1.0 / depth) ** tech.battery_cycle_life_exponent
            damage += cnt / n_life

    mean_depth = (weighted_depth / total_cycles) if total_cycles > 0 else 0.0
    cycle_life_years = (1.0 / damage) if damage > 1e-15 else None
    calendar_life_years = (
        float(tech.battery_calendar_life_years) if tech.battery_calendar_life_years > 0 else None
    )
    candidates = [v for v in (cycle_life_years, calendar_life_years) if v is not None]
    eol_years = min(candidates) if candidates else None
    eol_year = int(math.ceil(eol_years - 1e-9)) if eol_years is not None else None

    histogram = [
        {
            "dod_low": round(i * bin_width, 4),
            "dod_high": round((i + 1) * bin_width, 4),
            "cycles": round(float(hist[i]), 4),
        }
        for i in range(int(n_hist_bins))
    ]
    return BatteryHealthResult(
        rainflow_cycles=float(total_cycles),
        equivalent_full_cycles=float(equivalent_full_cycles),
        max_dod=float(max_depth),
        mean_dod=float(mean_depth),
        annual_damage=float(damage),
        cycle_life_years=cycle_life_years,
        calendar_life_years=calendar_life_years,
        eol_years=eol_years,
        eol_year=eol_year,
        model_replacement_year=int(model_replacement_year),
        dod_histogram=histogram,
        n_raw_cycles=len(raw),
    )
