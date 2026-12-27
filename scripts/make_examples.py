"""Generate the bundled example load CSV files (synthetic demo data)."""
from __future__ import annotations

import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from pvstorage import synthesize_load  # noqa: E402


def write_load_csv(path: Path, load, timestamps) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["timestamp", "load_kw"])
        for ts, value in zip(timestamps, load):
            writer.writerow([ts, f"{value:.2f}"])


def main() -> None:
    import numpy as np

    examples = ROOT / "examples"
    ts = np.arange(
        np.datetime64("2023-01-01T00"), np.datetime64("2024-01-01T00"), dtype="datetime64[h]"
    )
    timestamps = [str(t).replace("T", " ") for t in ts]

    commercial = synthesize_load("commercial", n_hours=8760, peak_kw=800.0, seed=42)
    residential = synthesize_load("residential", n_hours=8760, peak_kw=5.0, seed=42)
    write_load_csv(examples / "load_commercial_800kw.csv", commercial, timestamps)
    write_load_csv(examples / "load_residential_5kw.csv", residential, timestamps)

    print(
        f"Wrote {examples / 'load_commercial_800kw.csv'} "
        f"(peak {commercial.max():.1f} kW, mean {commercial.mean():.1f} kW)"
    )
    print(
        f"Wrote {examples / 'load_residential_5kw.csv'} "
        f"(peak {residential.max():.1f} kW, mean {residential.mean():.2f} kW)"
    )


if __name__ == "__main__":
    main()
