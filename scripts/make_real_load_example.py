"""Build the real measured household-load example from OPSD (CC BY 4.0).

Source: Open Power System Data — Household Data (2020-04-15),
``DE_KN_residential5_grid_import`` (CoSSMic project, Konstanz, Germany).
The source column is a cumulative meter reading (kWh); hourly consumption is
the first difference.  The derived file is written to
``examples/load_konstanz_household5_2017.csv``.

Usage:
    python scripts/make_real_load_example.py
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
URL = "https://data.open-power-system-data.org/household_data/2020-04-15/household_data_60min_singleindex.csv"
COLUMN = "DE_KN_residential5_grid_import"
YEAR = 2017


def main() -> None:
    print(f"Downloading {URL} ...")
    resp = requests.get(URL, timeout=180)
    resp.raise_for_status()
    df = pd.read_csv(io.BytesIO(resp.content))
    df["ts"] = pd.to_datetime(df["utc_timestamp"], utc=True)
    sub = df[df["ts"].dt.year == YEAR].reset_index(drop=True)
    if len(sub) != 8760:
        raise RuntimeError(f"Expected 8760 rows for {YEAR}, got {len(sub)}")
    meter = pd.to_numeric(sub[COLUMN], errors="coerce")
    if meter.isna().any():
        raise RuntimeError(f"Missing values in {COLUMN} for {YEAR}")
    load = meter.diff()
    load.iloc[0] = meter.iloc[1] - meter.iloc[0]
    load = load.clip(lower=0.0)

    # Align timestamps to NASA POWER local-solar-time strings (2017-01-01 00:00 ...).
    timestamps = [
        ts.strftime("%Y-%m-%d %H:%M")
        for ts in pd.date_range("2017-01-01 00:00", periods=8760, freq="h")
    ]
    out = pd.DataFrame({"timestamp": timestamps, "load_kw": load.round(4)})
    out_path = ROOT / "examples" / "load_konstanz_household5_2017.csv"
    out.to_csv(out_path, index=False, encoding="utf-8")
    annual = float(load.sum())
    print(
        f"Wrote {out_path}: {len(out)} rows, annual {annual:,.1f} kWh, "
        f"peak {load.max():.2f} kW, mean {load.mean():.3f} kW"
    )


if __name__ == "__main__":
    sys.exit(main())
