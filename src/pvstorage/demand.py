"""Monthly demand-charge helpers (billing months and monthly peak power)."""
from __future__ import annotations

from typing import Optional

import numpy as np


def month_index(timestamps, n_hours: int) -> Optional[np.ndarray]:
    """Return a 0-based calendar-month index per hour, or ``None``.

    Resolution order:
    1. If ``timestamps`` has length ``n_hours`` and can be parsed as calendar
       dates (ISO strings such as ``"2023-01-01 00:00"`` or datetime objects),
       use the calendar month (0..11).
    2. Otherwise, if ``n_hours >= 24 * 300`` (roughly a full year), split the
       horizon into 12 contiguous blocks of almost equal length to approximate
       monthly billing periods.
    3. Otherwise return ``None``; callers fall back to the legacy
       ``12 x annual peak`` approximation (used by short synthetic tests).
    """
    if n_hours <= 0:
        return None
    if timestamps is not None:
        ts = np.asarray(timestamps)
        if ts.size == n_hours:
            months: list[int] = []
            ok = True
            for t in ts:
                month = None
                if hasattr(t, "month"):
                    try:
                        month = int(t.month)
                    except (TypeError, ValueError):
                        month = None
                if month is None:
                    s = str(t)
                    if len(s) >= 7 and s[4] == "-" and s[5:7].isdigit():
                        month = int(s[5:7])
                if month is None or not 1 <= month <= 12:
                    ok = False
                    break
                months.append(month - 1)
            if ok:
                return np.asarray(months, dtype=int)
    if n_hours >= 24 * 300:
        return np.minimum(11, (np.arange(n_hours) * 12) // n_hours).astype(int)
    return None


def monthly_peaks(values: np.ndarray, months: np.ndarray) -> np.ndarray:
    """Maximum of ``values`` for each month present in ``months``."""
    v = np.asarray(values, dtype=float)
    m = np.asarray(months, dtype=int)
    if v.size == 0 or m.size != v.size:
        return np.zeros(0, dtype=float)
    n_months = int(m.max()) + 1
    peaks = np.zeros(n_months, dtype=float)
    np.maximum.at(peaks, m, v)
    return peaks
