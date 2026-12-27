"""Solar geometry and tilted-plane irradiance transposition.

Converts horizontal global irradiance (GHI) to plane-of-array (POA) irradiance
for a tilted surface using the Erbs diffuse-fraction correlation and the
Liu-Jordan isotropic sky model.  Input timestamps are treated as local solar
time (as provided by NASA POWER with ``time-standard=LST``).
"""
from __future__ import annotations

from typing import Optional, Sequence

import numpy as np


def _time_arrays(timestamps: Optional[Sequence], n_hours: int):
    """Return (day_of_year 1..366, hour 0..23) arrays for the time series."""
    if timestamps is not None and len(timestamps) == n_hours:
        arr = np.asarray(timestamps)
        if np.issubdtype(arr.dtype, np.datetime64):
            ts = arr.astype("datetime64[h]")
        else:
            ts = np.array([str(t) for t in arr], dtype="datetime64[h]")
    else:
        ts = np.datetime64("2023-01-01T00", "h") + np.arange(n_hours, dtype="timedelta64[h]")
    day_start = ts.astype("datetime64[D]")
    year_start = ts.astype("datetime64[Y]").astype("datetime64[D]")
    doy = (day_start - year_start).astype(int) + 1
    hour = (ts - day_start).astype("timedelta64[h]").astype(int) % 24
    return doy, hour


def poa_irradiance(
    ghi_w_m2: np.ndarray,
    timestamps: Optional[Sequence],
    latitude_deg: float,
    tilt_deg: float = 0.0,
    azimuth_deg: float = 0.0,
    albedo: float = 0.2,
) -> np.ndarray:
    """Transpose horizontal GHI (W/m²) to a tilted surface (W/m²).

    Parameters
    ----------
    ghi_w_m2 : hourly horizontal global irradiance
    timestamps : hourly timestamps in local solar time (or None -> 2023 hourly)
    latitude_deg : site latitude, north positive
    tilt_deg : surface tilt from horizontal (0 = horizontal, 90 = vertical)
    azimuth_deg : surface azimuth, 0 = due south, positive = west
    albedo : ground reflectance

    Model: Erbs (1982) diffuse fraction + Liu-Jordan isotropic sky.
    At tilt = 0 the function returns GHI unchanged, so horizontal cases are
    bit-for-bit identical to the original GHI model.
    """
    ghi = np.clip(np.asarray(ghi_w_m2, dtype=float), 0.0, None)
    if tilt_deg == 0.0:
        return ghi.copy()
    if not 0.0 <= tilt_deg <= 90.0:
        raise ValueError("tilt_deg must be in [0, 90]")
    if not -90.0 <= latitude_deg <= 90.0:
        raise ValueError("latitude_deg must be in [-90, 90]")
    if not 0.0 <= albedo <= 1.0:
        raise ValueError("albedo must be in [0, 1]")

    n = len(ghi)
    doy, hour = _time_arrays(timestamps, n)
    decl = np.radians(23.45) * np.sin(2.0 * np.pi * (284.0 + doy) / 365.0)
    lat = np.radians(latitude_deg)
    omega = np.radians(15.0 * (hour + 0.5 - 12.0))
    cos_zenith = np.sin(decl) * np.sin(lat) + np.cos(decl) * np.cos(lat) * np.cos(omega)
    cos_zenith = np.clip(cos_zenith, 0.0, 1.0)
    daytime = cos_zenith > 0.01

    # Erbs diffuse fraction from clearness index kt
    i0 = 1367.0 * (1.0 + 0.033 * np.cos(2.0 * np.pi * doy / 365.0))
    kt = np.where(daytime, ghi / np.maximum(i0 * cos_zenith, 1e-6), 0.0)
    kt = np.clip(kt, 0.0, 1.0)
    kd = np.where(
        kt <= 0.22,
        1.0 - 0.09 * kt,
        np.where(
            kt <= 0.80,
            0.9511 - 0.1604 * kt + 4.388 * kt**2 - 16.638 * kt**3 + 12.336 * kt**4,
            0.165,
        ),
    )
    dhi = np.clip(kd * ghi, 0.0, None)
    bhi = np.clip(ghi - dhi, 0.0, None)

    beta = np.radians(tilt_deg)
    gamma = np.radians(azimuth_deg)
    cos_inc = (
        np.sin(decl) * np.sin(lat) * np.cos(beta)
        - np.sin(decl) * np.cos(lat) * np.sin(beta) * np.cos(gamma)
        + np.cos(decl) * np.cos(lat) * np.cos(beta) * np.cos(omega)
        + np.cos(decl) * np.sin(lat) * np.sin(beta) * np.cos(gamma) * np.cos(omega)
        + np.cos(decl) * np.sin(beta) * np.sin(gamma) * np.sin(omega)
    )
    cos_inc = np.clip(cos_inc, 0.0, 1.0)
    beam = bhi * np.where(daytime, cos_inc / np.maximum(cos_zenith, 0.01), 0.0)
    diffuse = dhi * (1.0 + np.cos(beta)) / 2.0
    ground = ghi * albedo * (1.0 - np.cos(beta)) / 2.0
    poa = np.clip(beam + diffuse + ground, 0.0, None)
    return np.where(cos_zenith > 0.0, poa, 0.0)


def optimal_tilt(
    ghi_w_m2: np.ndarray,
    timestamps: Optional[Sequence],
    latitude_deg: float,
    azimuth_deg: float = 0.0,
    albedo: float = 0.2,
    tilts: Optional[Sequence[float]] = None,
) -> dict:
    """Scan tilt angles and return the annual-POA-maximising tilt.

    Returns dict with keys: best_tilt_deg, annual_poa_kwh_m2,
    horizontal_kwh_m2, gain_pct, scan (list of {tilt_deg, poa_kwh_m2}).
    """
    if tilts is None:
        tilts = list(range(0, 61, 5))
    scan = []
    annual = {}
    for tilt in tilts:
        poa = poa_irradiance(ghi_w_m2, timestamps, latitude_deg, tilt, azimuth_deg, albedo)
        value = float(np.sum(poa) / 1000.0)
        annual[float(tilt)] = value
        scan.append({"tilt_deg": float(tilt), "poa_kwh_m2": round(value, 2)})
    best_tilt = max(annual, key=annual.get)
    horizontal = annual.get(0.0)
    if horizontal is None and 0.0 not in annual:
        horizontal = float(np.sum(np.clip(ghi_w_m2, 0, None)) / 1000.0)
    gain_pct = ((annual[best_tilt] / horizontal - 1.0) * 100.0) if horizontal > 0 else 0.0
    return {
        "best_tilt_deg": best_tilt,
        "annual_poa_kwh_m2": round(annual[best_tilt], 2),
        "horizontal_kwh_m2": round(horizontal or 0.0, 2),
        "gain_pct": round(gain_pct, 2),
        "scan": scan,
    }
