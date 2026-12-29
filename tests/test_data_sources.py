"""数据来源核验、北京定版 NPV 复算对账与口径边界测试。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from pvstorage import evaluate_candidate, load_scenario, pv_yield_profile

ROOT = Path(__file__).resolve().parents[1]


def test_verify_data_sources_offline_check() -> None:
    """来源表核验脚本离线检查通过，README 标记块与 JSON 唯一源一致。"""
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "verify_data_sources.py"), "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_beijing_demo_npv_recalculation_matches_readme() -> None:
    """独立重算北京演示基准 1200 kW / 1800 kWh 组合，对账 README 944.3 万元与 21.76%。"""
    scenario = load_scenario(city="beijing", load_kind="commercial", peak_kw=800.0)
    pv_yield = pv_yield_profile(scenario.ghi_w_m2, scenario.temp_c, scenario.tech)
    cand = evaluate_candidate(
        pv_kw=1200.0,
        battery_kwh=1800.0,
        pv_yield=pv_yield,
        load_kw=scenario.load_kw,
        price=scenario.price_profile,
        feed_in_price=scenario.tariff.feed_in_price,
        periods=scenario.period_profile,
        tech=scenario.tech,
        finance=scenario.finance,
        strategy="tou",
    )
    assert round(cand.npv / 1e4, 1) == 944.3
    assert round(cand.irr * 100, 2) == 21.76


def test_beijing_vs_shenyang_scope_and_demo_share_documented() -> None:
    """README 与来源表清晰区分演示占比及北京/沈阳两口径不混原则。"""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "数据口径定版与占比声明" in readme
    assert "不可混用或相互推导" in readme
    manifest = json.loads(
        (ROOT / "docs" / "data_sources.json").read_text(encoding="utf-8")
    )
    by_id = {s["id"]: s for s in manifest["sources"]}
    assert by_id["ndrc_1093_bg_pvsto"]["verification_status"] == "已复核"
