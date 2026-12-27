"""Fetch hourly NASA POWER irradiance + temperature data and save as CSV.

Usage:
    python scripts/fetch_nasa_power.py --lat 39.9 --lon 116.4 --year 2023 \
        --out data/beijing_2023_hourly.csv

Data source: NASA POWER (https://power.larc.nasa.gov/), community RE.
Parameters: ALLSKY_SFC_SW_DWN (hourly average W/m^2), T2M (deg C), LST time.
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime
from pathlib import Path

import requests

API_URL = "https://power.larc.nasa.gov/api/temporal/hourly/point"
FILL_VALUE = -999.0


def fetch_hourly(lat: float, lon: float, year: int, timeout: int = 120) -> list[dict]:
    params = {
        "parameters": "ALLSKY_SFC_SW_DWN,T2M",
        "community": "RE",
        "longitude": lon,
        "latitude": lat,
        "start": f"{year}0101",
        "end": f"{year}1231",
        "format": "JSON",
        "time-standard": "LST",
    }
    resp = requests.get(API_URL, params=params, timeout=timeout)
    resp.raise_for_status()
    payload = resp.json()
    ghi = payload["properties"]["parameter"]["ALLSKY_SFC_SW_DWN"]
    temp = payload["properties"]["parameter"]["T2M"]
    keys = sorted(ghi.keys())
    if len(keys) < 8760:
        raise RuntimeError(f"NASA POWER returned only {len(keys)} hours for {year}")

    rows = []
    for key in keys:
        ts = datetime.strptime(key, "%Y%m%d%H")
        g = ghi[key]
        t = temp[key]
        g = 0.0 if g in (None, FILL_VALUE) or g < 0 else float(g)
        t = 25.0 if t in (None, FILL_VALUE) else float(t)
        rows.append(
            {
                "timestamp": ts.strftime("%Y-%m-%d %H:%M"),
                "ghi_w_m2": round(g, 2),
                "temp_c": round(t, 2),
            }
        )
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lat", type=float, required=True)
    parser.add_argument("--lon", type=float, required=True)
    parser.add_argument("--year", type=int, default=2023)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    rows = fetch_hourly(args.lat, args.lon, args.year)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=["timestamp", "ghi_w_m2", "temp_c"])
        writer.writeheader()
        writer.writerows(rows)

    annual_ghi = sum(r["ghi_w_m2"] for r in rows) / 1000.0
    print(f"Wrote {len(rows)} rows to {args.out} (annual GHI ~ {annual_ghi:.0f} kWh/m2)")


if __name__ == "__main__":
    main()
