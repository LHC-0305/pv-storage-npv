"""LFP 衰减条件化锚点与演示假设标注模块（纯增量，不改变默认模型参数）。"""

from __future__ import annotations

import math

LFP_NEGATIVE_CONCLUSION_TEXT = (
    "截至 2026-12-30 公开可核渠道，无公开有来源的固定年衰减率（%/年）可直接作为磷酸铁锂（LFP）"
    "统一常数入库；DOE/OSTI 等公开检索亦未给出固定磷酸铁锂专属年率区间。Frontiers 2026 与 "
    "RWTH Aachen 相关文本关键数值部分截断未闭合，截断部分不作取值。"
)

DEMO_DEGRADATION_ASSUMPTION_LABEL = "演示假设（非有来源年率）"

SANDIA_EFC_LOW = 2500
SANDIA_EFC_HIGH = 9000
SANDIA_EOL_SOH = 0.80
SANDIA_DERIVED_PCT_PER_1000_EFC_LOW = 2.22
SANDIA_DERIVED_PCT_PER_1000_EFC_HIGH = 8.0

PNNL_CALENDAR_LIFE_YEARS = 16
PNNL_EOL_SOH_DEFINITION_EXAMPLE = 0.60
PNNL_EFC_AT_80_DOD = 2400
PNNL_EFC_AT_60_DOD_APPROX = 8000
PNNL_MAIN_DOD = 0.80

ATB_SYSTEM_LIFE_YEARS = 15
ATB_DAILY_CYCLE_ASSUMPTION = 1

BLAST_PACK_REDUCTION_LOW = 0.20
BLAST_PACK_REDUCTION_HIGH = 0.30
BLAST_LIFETIME_CAVEATS = (
    "expected≠warranty（预期寿命不等于质保承诺寿命）",
    "1–3 年数据外推（经验法则源于 1–3 年短期数据外推，非全寿命现场实证）",
    "整包数据优先（有整包实测数据时优先采用整包实测，折减规则仅作电芯升维兜底）",
)

KEIL_SOC_STEP_THRESHOLD_PCT = 70
TENER_CLAIM_FIRST_YEARS = 5
TENER_CLAIM_USED_IN_MODEL = False
SUNGROW_FRAMEWORK_YEARS = 20
TESLA_FRAMEWORK_YEARS = 25

NAUMANN_DATASETS = {
    "naumann_calendar_2018": {
        "doi": "10.17632/kxh42bfgtj.1",
        "citation": (
            "Naumann et al., Analysis and modeling of calendar aging of a commercial "
            "LiFePO4/graphite cell, J. Energy Storage 17:153–169 (2018), Mendeley Data v1 (2021-06-06)"
        ),
        "download_url": "https://data.mendeley.com/datasets/kxh42bfgtj/1",
        "license_note": "论文 Elsevier 版权保留；Mendeley Data 公开下载，具体许可协议原文待核",
        "download_guide": (
            "经 Mendeley Data 页面手动下载数据集压缩包并核页面许可条款；不随仓镜像、不拟合入基准参数"
        ),
        "used_in_model": False,
    },
    "naumann_cycle_2020": {
        "doi": "10.17632/6hgyr25h8d.1",
        "citation": (
            "Naumann et al., Analysis and modeling of cycle aging of a commercial "
            "LiFePO4/graphite cell, J. Power Sources (2020), Mendeley Data v1"
        ),
        "download_url": "https://data.mendeley.com/datasets/6hgyr25h8d/1",
        "license_note": "Mendeley Data 公开下载页，具体许可协议原文待核",
        "download_guide": (
            "经 Mendeley Data 页面手动下载数据集压缩包并核页面许可条款；不随仓镜像、不拟合入基准参数"
        ),
        "used_in_model": False,
    },
}


def build_lfp_sensitivity_cases() -> list[dict]:
    """构造由锚点端点导出的衰减敏感性档位（不使用任何无来源博客年率）。"""
    cases = [
        {
            "case_id": "sandia_efc_low_endpoint",
            "kind": "cycle_life_efc",
            "source_label": "Sandia Preger et al. 2020 循环寿命区间下端 2,500 EFC",
            "endpoint_value": SANDIA_EFC_LOW,
            "unit": "EFC",
            "equivalent_years_at_1efc_day_derived": round(SANDIA_EFC_LOW / 365.0, 2),
            "condition": (
                "商用 18650 LFP 电芯区间下端（多数未达阈值含线性外推）；"
                "按每日 1 EFC 折算约 6.85 年仅作 derived 对照假设"
            ),
            "used_in_model": False,
        },
        {
            "case_id": "sandia_efc_high_endpoint",
            "kind": "cycle_life_efc",
            "source_label": "Sandia Preger et al. 2020 循环寿命区间上端 9,000 EFC",
            "endpoint_value": SANDIA_EFC_HIGH,
            "unit": "EFC",
            "equivalent_years_at_1efc_day_derived": round(SANDIA_EFC_HIGH / 365.0, 2),
            "condition": (
                "商用 18650 LFP 电芯区间上端（浅 DOD 窗口条件对应）；"
                "按每日 1 EFC 折算约 24.66 年仅作 derived 对照假设"
            ),
            "used_in_model": False,
        },
        {
            "case_id": "pnnl_calendar_life_16y_endpoint",
            "kind": "calendar_life_years",
            "source_label": "PNNL-33283（2022）日历寿命规划端点 16 年",
            "endpoint_value": PNNL_CALENDAR_LIFE_YEARS,
            "unit": "年",
            "equivalent_years_at_1efc_day_derived": PNNL_CALENDAR_LIFE_YEARS,
            "condition": "PNNL 基准评价日历寿命规划假设（非实测年衰减率），未给固定 EOL 保持率阈值",
            "used_in_model": False,
        },
        {
            "case_id": "atb_system_life_15y_endpoint",
            "kind": "system_life_years",
            "source_label": "NREL/NLR 2025 ATB 系统寿命端点 15 年",
            "endpoint_value": ATB_SYSTEM_LIFE_YEARS,
            "unit": "年",
            "equivalent_years_at_1efc_day_derived": ATB_SYSTEM_LIFE_YEARS,
            "condition": "ATB 系统寿命规划口径（约每日 1 次循环并经增容维持额定容量，明确不含年衰减百分比）",
            "used_in_model": False,
        },
        {
            "case_id": "blast_pack_life_derate_20pct_endpoint",
            "kind": "pack_life_derate_years_derived",
            "source_label": "BLAST-Lite 电芯至整包寿命折减下端 20%（以 PNNL 16 年电芯日历寿命为参照基准折算）",
            "endpoint_value": round(PNNL_CALENDAR_LIFE_YEARS * (1 - BLAST_PACK_REDUCTION_LOW), 2),
            "unit": "年（derived 整包等效寿命）",
            "equivalent_years_at_1efc_day_derived": round(
                PNNL_CALENDAR_LIFE_YEARS * (1 - BLAST_PACK_REDUCTION_LOW), 2
            ),
            "condition": (
                "derived：16×(1−0.20)=12.8 年整包等效寿命情景，非原文直接发布年数；"
                "caveats：" + "；".join(BLAST_LIFETIME_CAVEATS)
            ),
            "used_in_model": False,
        },
        {
            "case_id": "blast_pack_life_derate_30pct_endpoint",
            "kind": "pack_life_derate_years_derived",
            "source_label": "BLAST-Lite 电芯至整包寿命折减上端 30%（以 PNNL 16 年电芯日历寿命为参照基准折算）",
            "endpoint_value": round(PNNL_CALENDAR_LIFE_YEARS * (1 - BLAST_PACK_REDUCTION_HIGH), 2),
            "unit": "年（derived 整包等效寿命）",
            "equivalent_years_at_1efc_day_derived": round(
                PNNL_CALENDAR_LIFE_YEARS * (1 - BLAST_PACK_REDUCTION_HIGH), 2
            ),
            "condition": (
                "derived：16×(1−0.30)=11.2 年整包等效寿命情景，非原文直接发布年数；"
                "caveats：" + "；".join(BLAST_LIFETIME_CAVEATS)
            ),
            "used_in_model": False,
        },
    ]
    return cases


def demo_lfp_anchor_comparison(
    default_annual_rate: float,
    default_cycle_life_efc: int,
    horizon_years: int = 16,
) -> dict:
    """计算本仓演示衰减值与公开锚点的条件化对照（纯解析 derived 量，不改默认参数）。"""
    r = float(default_annual_rate)
    if not (0 < r < 1):
        raise ValueError("default_annual_rate 须在 (0, 1) 内")
    years_to_80 = math.log(SANDIA_EOL_SOH) / math.log(1.0 - r)
    derived_efc_at_1_per_day = years_to_80 * 365.0
    sandia_span = SANDIA_EFC_HIGH - SANDIA_EFC_LOW
    return {
        "assumption_label": DEMO_DEGRADATION_ASSUMPTION_LABEL,
        "demo_annual_rate": round(r, 4),
        "demo_cycle_life_efc_setting": int(default_cycle_life_efc),
        "years_to_80pct_soh_derived": round(years_to_80, 2),
        "derived_efc_at_1efc_per_day": round(derived_efc_at_1_per_day, 0),
        "derived_efc_sandia_position_pct": round(
            (derived_efc_at_1_per_day - SANDIA_EFC_LOW) / sandia_span * 100.0, 2
        ),
        "setting_cycle_life_sandia_position_pct": round(
            (int(default_cycle_life_efc) - SANDIA_EFC_LOW) / sandia_span * 100.0, 2
        ),
        "setting_cycle_life_within_sandia_range": (
            SANDIA_EFC_LOW <= int(default_cycle_life_efc) <= SANDIA_EFC_HIGH
        ),
        "soh_at_atb_15y_pct_derived": round((1.0 - r) ** ATB_SYSTEM_LIFE_YEARS * 100.0, 2),
        "soh_at_pnnl_16y_pct_derived": round(
            (1.0 - r) ** min(horizon_years, PNNL_CALENDAR_LIFE_YEARS) * 100.0, 2
        ),
        "soh_at_15y_with_capacity_augmentation_note": (
            "演示几何衰减不含增容，ATB 15 年含增容维持额定容量口径不可直接等同比较"
        ),
    }
