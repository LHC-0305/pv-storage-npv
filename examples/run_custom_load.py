"""Example: run the analysis with a custom load CSV.

Usage:
    python examples/run_custom_load.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from pvstorage import (  # noqa: E402
    build_markdown_report,
    load_scenario,
    parse_load_csv_bytes,
    run_analysis,
)


def main() -> None:
    csv_path = Path(__file__).with_name("load_commercial_800kw.csv")
    load = parse_load_csv_bytes(csv_path.read_bytes())
    scenario = load_scenario(
        city="beijing",
        load_kind="commercial",
        load_kw=load,
        tariff=None,  # default TOU tariff
    )
    result = run_analysis(
        scenario,
        strategy="tou",
        max_pv_kw=1200.0,
        pv_step=200.0,
        max_battery_kwh=3000.0,
        battery_step=600.0,
    )
    best = result.best
    print(f"Loaded {len(load)} hours from {csv_path.name} (peak {load.max():.1f} kW)")
    print(f"Best design: {best.pv_kw:.0f} kW PV + {best.battery_kwh:.0f} kWh battery")
    print(f"NPV: {best.npv / 1e4:,.1f} 万元 | LCOE: {best.lcoe:.3f} 元/kWh | "
          f"Payback: {best.payback_simple:.2f} years")
    if result.lp_finance is not None:
        print(
            "LP optimal benchmark annual savings: "
            f"{result.lp_finance.annual_savings / 1e4:,.1f} 万元 vs rule-based "
            f"{best.annual_savings / 1e4:,.1f} 万元"
        )

    out = ROOT / "outputs" / "example_custom_load_report.md"
    out.write_text(build_markdown_report(result, scenario), encoding="utf-8")
    print(f"Report written to {out}")


if __name__ == "__main__":
    main()
