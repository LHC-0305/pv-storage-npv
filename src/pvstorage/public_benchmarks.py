"""Publicly anchored BESS parameters (RTE, CAPEX layers, lifecycle) and benchmark scenarios.

All numbers cite public sources explicitly; third-party market research figures
(BNEF / CNESA / CESA) are cited by value with attribution only (original datasets are not redistributed).
"""
from __future__ import annotations

from dataclasses import replace
from typing import Dict, List

from .models import Scenario, TechParams

# NREL ATB 2025 utility-scale battery storage planning assumptions
# Source: https://atb.nrel.gov/electricity/2025/utility-scale_battery_storage
RTE_CENTER: float = 0.85
LIFE_BASE_YEARS: int = 15
NREL_FOM_PCT_OF_CAPEX: float = 0.04  # FOM includes battery augmentation costs per NREL ATB 2025 text

# GB/T 36558-2023 (recommended technical requirement, lower reference anchor)
RTE_GBT36558_LOWER_REF: float = 0.83

# RTE sensitivity band (center vs literature/statistical bounds)
RTE_SENSITIVITY_META: tuple[dict, ...] = (
    {"rte": 0.8221, "label": "中电联2025存量电网侧综合效率（转载层级，边界对照）", "basis_status": "转载未核中电联官网，仅作敏感性下沿对照，不进基准中心"},
    {"rte": 0.85, "label": "NREL ATB 2025 规划基准（默认中心）", "basis_status": "官方 ATB 原页已核，默认基准"},
    {"rte": 0.8923, "label": "中电联2025存量转换效率口径（转载层级，边界对照）", "basis_status": "转载未核中电联官网，仅作敏感性对照，不进基准中心"},
    {"rte": 0.925, "label": "阳光 PowerTitan 2.0 4h 白皮书峰值工况（厂商最优上沿）", "basis_status": "厂商白皮书已核；注 2023 早期发布口径 89.5% 冲突，仅作上沿对照"},
)

# CNESA 2025-10 monthly bidding averages (published 2025-11-07, CNY/kWh)
# Source: https://www.cnesa.org/information/detail/?column_id=2&id=7603
CNESA_2025_10_SYSTEM: dict[str, dict] = {
    "2h": {"mean": 576.7, "low": 499.75, "high": 710.2},
    "4h": {"mean": 601.7, "low": 411.8, "high": 830.0},
}
CNESA_2025_10_EPC: dict[str, dict] = {
    "2h": {"mean": 1061.9, "low": 512.1, "high": 1573.7},
    "4h": {"mean": 791.4, "low": 573.9, "high": 993.8},
}

# BNEF 2026 turnkey storage survey (published 2026-12-09, USD/kWh, equipment/turnkey delivery layer, NOT EPC)
BNEF_2026_TURNKEY: dict[str, float] = {
    "global_mean": 109.0, "global_2h": 110.0, "global_4h": 108.0, "china": 75.0, "china_2036_4h_forecast": 48.0,
}

# CESA 2024 EPC weighted averages (CNY/Wh, historical comparison layer)
CESA_2024_EPC_YUAN_PER_WH: dict[str, float] = {"weighted_all": 1.175, "4h": 1.023}

# Historical model RTE baseline before switching to NREL ATB 85% center
LEGACY_RTE_BASELINE: float = 0.9025  # old symmetric eta_c = eta_d = 0.95


def eta_sym_for_rte(rte: float) -> float:
    """Symmetric AC-to-DC / DC-to-AC efficiency giving exact AC round-trip efficiency `rte`."""
    return float(rte) ** 0.5


def tech_at_rte(tech: TechParams, rte: float) -> TechParams:
    """Return a copy of `tech` with symmetric efficiencies yielding AC RTE = `rte`."""
    eta = eta_sym_for_rte(rte)
    return replace(tech, charge_efficiency=eta, discharge_efficiency=eta)


def _scenario_at_rte_and_cost(scenario: Scenario, rte: float, battery_unit_cost: float) -> Scenario:
    t = replace(tech_at_rte(scenario.tech, rte), battery_unit_cost=float(battery_unit_cost))
    return replace(scenario, tech=t)


def evaluate_rte_sensitivity(
    scenario: Scenario,
    pv_kw: float,
    battery_kwh: float,
    strategy: str = "tou",
) -> List[dict]:
    """Evaluate a fixed PV/BESS size across the public RTE sensitivity band."""
    from .optimize import evaluate_candidate

    rows: List[dict] = []
    for item in RTE_SENSITIVITY_META:
        sc2 = _scenario_at_rte_and_cost(scenario, item["rte"], scenario.tech.battery_unit_cost)
        # Yield depends on PV tech (unchanged by efficiency)
        from . import pv_yield_profile

        py = pv_yield_profile(sc2.ghi_w_m2, sc2.temp_c, sc2.tech)
        cand = evaluate_candidate(
            pv_kw=pv_kw, battery_kwh=battery_kwh, pv_yield=py, load_kw=sc2.load_kw,
            price=sc2.price_profile, feed_in_price=sc2.tariff.feed_in_price,
            periods=sc2.period_profile, tech=sc2.tech, finance=sc2.finance, strategy=strategy,
        )
        rows.append({
            "rte": item["rte"], "label": item["label"], "basis_status": item["basis_status"],
            "npv_wan": round(cand.npv / 1e4, 2), "irr_pct": round(cand.irr * 100, 2) if cand.irr is not None else None,
            "annual_savings_wan": round(cand.annual_savings / 1e4, 2),
        })
    return rows


def evaluate_capex_anchors(
    scenario: Scenario,
    pv_kw: float,
    battery_kwh: float,
    strategy: str = "tou",
) -> List[dict]:
    """Compare initial battery CAPEX at public anchors (system vs EPC layers) with RTE=85% center.

    Note: CNESA 601.7 is the *battery system* bid average whereas 791.4 is the *EPC* bid average
    (delivery scope differs by ~32%). The warehouse default `battery_unit_cost` is the initial
    full-installation capex per kWh (operation & maintenance at `om_rate` and battery replacement
    at year `battery_replacement_year` are modeled separately).
    """
    from .optimize import evaluate_candidate
    from . import pv_yield_profile

    anchors = [
        ("仓内默认演示初始装机造价 1000（EPC/全安装口径演示假设）", 1000.0),
        ("CNESA 2025-10 4h EPC 均价 791.4（EPC 全口径）", 791.4),
        ("CNESA 2025-10 4h 系统均价 601.7（仅系统层，低于 EPC 交付范围）", 601.7),
        ("CNESA 2025-10 4h EPC 区间下沿 573.9", 573.9),
        ("CNESA 2025-10 4h EPC 区间上沿 993.8", 993.8),
    ]
    rows: List[dict] = []
    for label, cost in anchors:
        sc2 = _scenario_at_rte_and_cost(scenario, RTE_CENTER, cost)
        py = pv_yield_profile(sc2.ghi_w_m2, sc2.temp_c, sc2.tech)
        cand = evaluate_candidate(
            pv_kw=pv_kw, battery_kwh=battery_kwh, pv_yield=py, load_kw=sc2.load_kw,
            price=sc2.price_profile, feed_in_price=sc2.tariff.feed_in_price,
            periods=sc2.period_profile, tech=sc2.tech, finance=sc2.finance, strategy=strategy,
        )
        rows.append({"label": label, "battery_unit_cost": cost, "npv_wan": round(cand.npv / 1e4, 1), "irr_pct": round(cand.irr * 100, 2) if cand.irr is not None else None})
    return rows


def evaluate_life_augmentation(
    battery_kwh: float = 1800.0,
    unit_capex_yuan_per_kwh: float = 791.4,
    life_years: int = 20,
    base_life_years: int = 15,
    eta_rt: float = 0.85,
    annual_cycles: float = 299.0,
    spread_yuan_per_kwh: float = 0.75,
    capacity_fade_pct: float = 2.0,
    augmentation_cost_ratio: float = 0.5,
    discount_rate: float = 0.06,
) -> dict:
    """Compare 15-year baseline life vs 20-year extended-warranty life with capacity augmentation.

    Scope rules (mutually exclusive, never double-counted):
    - Capacity fade assumption (`capacity_fade_pct`, demo assumption; warranty throughput check uses
      annual_cycles * life_years against nominal cycle life) reduces usable discharge capacity each year.
    - Under the *15-year baseline* (`include_augmentation=False` equivalent), no mid-life capacity restoration
      is purchased and project life ends at `life_years`.
    - Under the *20-year extended life with augmentation* (`include_augmentation=True`), top-up capacity is
      purchased from year 2 onward to restore annual capacity loss (cost = annual_loss_kwh * unit_capex *
      augmentation_cost_ratio). Under this augmentation branch, NO separate O&M augmentation percentage or
      battery replacement capex is charged in addition. Tesla Megapack 15-year warranty extendable to 20 years
      is used ONLY as evidence that a 20-year operating horizon is plausible, not as a cost guarantee.
    """
    initial_capex = battery_kwh * unit_capex_yuan_per_kwh
    fade = float(capacity_fade_pct) / 100.0

    def run_case(years: int, augment: bool) -> dict:
        cfs = [-initial_capex]
        total_aug_capex = 0.0
        for y in range(1, years + 1):
            eff_cap = battery_kwh * ((1.0 - fade) ** (y - 1)) if not augment else battery_kwh
            # If augment=True, capacity restored via paid top-up each year starting year 2:
            aug_cost = 0.0
            if augment and y >= 2:
                prev_cap = battery_kwh * ((1.0 - fade) ** (y - 2))
                loss_kwh = prev_cap - battery_kwh * ((1.0 - fade) ** (y - 1))
                # 1/eta_rt-adjusted purchase energy capacity requirement approximated by DC nameplate ratio
                aug_kwh = loss_kwh / max(eta_rt, 1e-6)
                aug_cost = aug_kwh * unit_capex_yuan_per_kwh * augmentation_cost_ratio
                total_aug_capex += aug_cost
            # annual AC discharge (kWh) = effective capacity * cycles, net arbitrage margin after RTE loss
            # Spread is net AC discharge revenue per kWh minus charge cost; approximate net margin conservatively:
            net_margin_per_kwh_dis = spread_yuan_per_kwh - (1.0 - eta_rt) * 0.30
            rev_net = eff_cap * annual_cycles * net_margin_per_kwh_dis
            cfs.append(rev_net - aug_cost)
        npv = sum(cf / ((1.0 + discount_rate) ** t) for t, cf in enumerate(cfs))
        return {"life_years": years, "augmentation": augment, "npv_wan": round(npv / 1e4, 2), "total_augmentation_capex_wan": round(total_aug_capex / 1e4, 2), "end_year_discharge_ratio": round(cfs[-1] / (battery_kwh * annual_cycles * (spread_yuan_per_kwh - (1.0 - eta_rt) * 0.30)), 4) if cfs[-1] else 0.0}

    base_case = run_case(base_life_years, False)
    ext_case = run_case(life_years, True)
    return {"baseline_15y": base_case, "extended_20y_with_augmentation": ext_case, "note": "两套口径独立测算，补容费用仅计入20年延保情景，不叠加FOM补容项或换电池投资；年容量衰减2%为演示假设。"}
