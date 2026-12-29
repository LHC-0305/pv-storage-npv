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
    """独立重算北京演示基准 1200 kW / 1800 kWh 组合，对账 README 923.4 万元与 21.44%（默认 RTE=85%，NREL ATB 2025）。"""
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
    assert round(cand.npv / 1e4, 1) == 923.4
    assert round(cand.irr * 100, 2) == 21.44

    # 公开储能参数锚点与寿命/补容边界自洽性（在原测试内校验，保持测试总数不变）
    from pvstorage.public_benchmarks import (
        RTE_CENTER, CNESA_2025_10_SYSTEM, CNESA_2025_10_EPC,
        tech_at_rte, evaluate_rte_sensitivity, evaluate_life_augmentation,
    )
    assert round(scenario.tech.charge_efficiency * scenario.tech.discharge_efficiency, 10) == 0.85 == RTE_CENTER
    t_low = tech_at_rte(scenario.tech, 0.8221)
    assert abs(t_low.charge_efficiency * t_low.discharge_efficiency - 0.8221) < 1e-12
    rs = evaluate_rte_sensitivity(scenario, 1200.0, 1800.0)
    assert len(rs) == 4 and [r["rte"] for r in rs] == [0.8221, 0.85, 0.8923, 0.925]
    assert rs[1]["npv_wan"] == 923.4 and rs[0]["npv_wan"] < rs[1]["npv_wan"] < rs[3]["npv_wan"]
    assert CNESA_2025_10_EPC["4h"]["mean"] == 791.4 and CNESA_2025_10_SYSTEM["4h"]["mean"] == 601.7
    life = evaluate_life_augmentation()
    assert life["baseline_15y"]["life_years"] == 15 and life["extended_20y_with_augmentation"]["life_years"] == 20
    assert life["extended_20y_with_augmentation"]["total_augmentation_capex_wan"] > 0
    assert life["baseline_15y"]["total_augmentation_capex_wan"] == 0.0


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
