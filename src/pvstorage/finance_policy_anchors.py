"""折现率与融资政策锚点、机制字段与概念护栏模块（只登记不改默认折现率）。"""

from __future__ import annotations

from datetime import date

FINANCE_NEGATIVE_IC_TEXT = (
    "截至 2026-12-30 公开可核渠道，2025—2026 年无全国统一商业新能源财务基准收益率常数，"
    "现行及新发布行业标准正文中的折现率参数未公开披露。仓内折现率假设仅区分官方时点锚、"
    "国际敏感性带与自设演示情景三类来源层级，不以政策利率、社会折现率或单一国际参考冒充官方常数。"
)

CONCEPT_TAXONOMY_6 = {
    "ic": {
        "label": "财务基准收益率（项目财务评价折现率 ic）",
        "field_names": ("ic", "discount_rate"),
        "allowed_in_financial_denominator": True,
    },
    "is": {
        "label": "社会折现率（is，仅限国民经济评价 ENPV 语境）",
        "field_names": ("social_discount_rate_enpv",),
        "allowed_in_financial_denominator": False,
    },
    "lpr": {
        "label": "贷款市场报价利率（LPR，债务定价基准非折现率本身）",
        "field_names": ("lpr_1y", "lpr_5y_plus"),
        "allowed_in_financial_denominator": False,
    },
    "policy_rate": {
        "label": "央行政策利率与结构性工具利率（逆回购、再贷款等）",
        "field_names": ("policy_rate", "relending_rate"),
        "allowed_in_financial_denominator": False,
    },
    "rf": {
        "label": "无风险利率（Rf，国债收益率时点点位，CAPM 需官方原表核验）",
        "field_names": ("rf", "risk_free_rate"),
        "allowed_in_financial_denominator": False,
    },
    "wacc": {
        "label": "加权平均资本成本（WACC，权益成本与税后债务成本加权）",
        "field_names": ("wacc", "wacc_rate"),
        "allowed_in_financial_denominator": True,
    },
}

SOCIAL_DISCOUNT_RATE_ENPV = 0.08
SOCIAL_DISCOUNT_RATE_CONTEXT = "ENPV"

# 禁止填入财务 WACC/ic 字段的来源概念
_FORBIDDEN_WACC_SOURCE_CONCEPTS = frozenset({"is", "social_discount_rate", "lpr", "policy_rate", "relending"})
_FORBIDDEN_POLICY_NUMERIC_VALUES = (0.03, 0.035, 0.0125, 3.0, 3.5, 1.25)
_WACC_IC_FIELD_KINDS = frozenset({"wacc", "wacc_rate", "ic"})


def validate_time_point_as_of(as_of: object) -> str:
    """校验时点锚 as_of 为非空合法 YYYY-MM-DD 日期字符串，否则抛出 ValueError。"""
    if not isinstance(as_of, str) or not as_of.strip():
        raise ValueError("时点值缺少非空 as_of 日期，拒绝作为有效时点锚")
    try:
        parsed = date.fromisoformat(as_of.strip())
    except ValueError as exc:
        raise ValueError(f"时点值 as_of 非合法 YYYY-MM-DD 日期: {as_of!r}") from exc
    if as_of.strip() != parsed.isoformat():
        raise ValueError(f"时点值 as_of 格式须为 YYYY-MM-DD: {as_of!r}")
    return as_of.strip()


def validate_discount_field(
    field_kind: str,
    value: float | None,
    *,
    source_concept: str,
    as_of: str | None = None,
    is_time_point: bool = False,
) -> None:
    """校验财务折现率字段概念边界：拦截社会折现率、LPR/政策利率混入及缺失 as_of。"""
    if is_time_point or as_of is not None:
        validate_time_point_as_of(as_of)
    fk = str(field_kind).strip().lower()
    sc = str(source_concept).strip().lower()
    if fk in _WACC_IC_FIELD_KINDS:
        if sc in _FORBIDDEN_WACC_SOURCE_CONCEPTS:
            raise ValueError(f"来源概念 {sc!r}（社会折现率/LPR/政策利率）严禁填入财务 {fk} 字段")
        if value is not None and isinstance(value, (int, float)):
            fv = float(value)
            if abs(fv - 0.08) < 1e-12 and sc != "market_wacc_point_curve_verified":
                raise ValueError("8% 为法定社会折现率参考值（ENPV 专用），不得直接填入财务 WACC/ic 字段")
            for pv in _FORBIDDEN_POLICY_NUMERIC_VALUES:
                if abs(fv - pv) < 1e-12 and sc != "market_wacc_point_curve_verified":
                    raise ValueError(f"{fv} 为政策利率/LPR 数值，不得填入财务 {fk} 字段")


def iter_numeric_leaves(obj: object, prefix: str = ""):
    """递归产出 (键路径, 数值) 对，供守卫函数扫描 model_values 中的折现字段。"""
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = f"{prefix}.{k}" if prefix else str(k)
            yield from iter_numeric_leaves(v, p)
    elif isinstance(obj, list | tuple):
        for idx, v in enumerate(obj):
            yield from iter_numeric_leaves(v, f"{prefix}[{idx}]")
    elif isinstance(obj, (int, float)) and not isinstance(obj, bool):
        yield prefix, float(obj)


def validate_manifest_finance_entries(by_id: dict, expected_ids: tuple[str, ...]) -> None:
    """核验 manifest 中折现条目均满足待核验隔离、时点 as_of 与概念护栏要求。"""
    for sid in expected_ids:
        assert sid in by_id, f"折现锚点条目缺失: {sid}"
    for sid, item in by_id.items():
        if not (sid.startswith(("fin_", "std_fin_"))):
            continue
        st = item.get("verification_status")
        uim = item.get("used_in_model")
        if st == "待核验":
            assert uim is False, f"折现待核验条目 {sid} 必须 used_in_model=False"
        mv = item.get("model_values") or {}
        if mv.get("is_time_point_anchor") is True:
            as_of = validate_time_point_as_of(mv.get("as_of"))
            assert as_of in str(item.get("version_or_date", "")), f"{sid} 的 as_of 未同步到 version_or_date"
        # 禁止出现 IEA 8%–9% 作为储能 WACC 的数值区间结构
        for path, val in iter_numeric_leaves(mv):
            key = path.split(".")[-1].lower()
            if key in ("wacc", "wacc_value", "ic"):
                validate_discount_field(
                    key,
                    val,
                    source_concept=str(mv.get("source_concept", "external_report_band")),
                    as_of=mv.get("as_of") if mv.get("is_time_point_anchor") else None,
                    is_time_point=bool(mv.get("is_time_point_anchor")),
                )


FINANCE_TIME_ANCHORS = {
    "fin_lpr_1y_300": {
        "values": {"lpr_1y": 0.03},
        "as_of": "2026-12-21",
        "validity_note": "月度报价时点值，自 2025-05-20 下调后连续 19 个月不变，有效期至下一次月度 LPR 发布前",
        "as_of_meaning": "LPR 报价发布日",
        "name": "LPR 1 年期报价 3.00%（时点锚）",
        "metric_or_scope": "LPR 1 年期报价利率（项目债务利率定价基准 = LPR ± 加减点，非 WACC）",
        "value": "3.00%（时点值、非长期常数，as_of 2026-12-21）",
        "unit": "年利率（小数 0.03）",
        "source_org": "全国银行间同业拆借中心（授权发布）/ 中国银行官网历史报价表",
        "url": "https://www.bankofchina.com/fimarkets/lilv/fd32/201310/t20131031_2591219.html",
        "version_or_date": "as_of 2026-12-21 报价",
        "license": "公开金融报价页面在线查阅（版权归原发布机构）",
        "download_method": "网页在线浏览报价历史表，无需登录",
        "verification_status": "已复核",
        "is_point_in_time": True,
        "evidence_note": "3.00% 与 as_of 2026-12-21 经官方报价转载核对；仅作债务利率时点锚登记，不进模型折现率",
        "boundary": "仅作项目贷款定价基准时点参考，不得当作 WACC/ic，也不改默认折现率",
    },
    "fin_lpr_5y_plus_350": {
        "values": {"lpr_5y_plus": 0.035},
        "as_of": "2026-12-21",
        "validity_note": "月度报价时点值，自 2025-05-20 下调后连续 19 个月不变，有效期至下一次月度 LPR 发布前",
        "as_of_meaning": "LPR 报价发布日",
        "name": "LPR 5 年期以上报价 3.50%（时点锚）",
        "metric_or_scope": "LPR 5 年期以上报价利率（长期项目贷款定价参考 = LPR ± 加减点，非 WACC）",
        "value": "3.50%（时点值、非长期常数，as_of 2026-12-21）",
        "unit": "年利率（小数 0.035）",
        "source_org": "全国银行间同业拆借中心（授权发布）/ 中国银行官网历史报价表",
        "url": "https://www.bankofchina.com/fimarkets/lilv/fd32/201310/t20131031_2591219.html",
        "version_or_date": "as_of 2026-12-21 报价",
        "license": "公开金融报价页面在线查阅（版权归原发布机构）",
        "download_method": "网页在线浏览报价历史表，无需登录",
        "verification_status": "已复核",
        "is_point_in_time": True,
        "evidence_note": "3.50% 与 as_of 2026-12-21 核对；长期项目债务利率基准时点参考，不进模型折现率",
        "boundary": "仅作长期贷款定价基准时点参考，不得当作 WACC/ic，也不改默认折现率",
    },
    "fin_overnight_reverse_repo_125": {
        "values": {"overnight_reverse_repo_rate": 0.0125},
        "as_of": "2026-11-02",
        "validity_note": "自 2026-11-02 起执行的政策利率时点值（2026-10-30 公告换锚），至下次央行政策利率调整公告前有效",
        "as_of_meaning": "换锚执行起始日",
        "name": "隔夜逆回购主要政策利率 1.25%（换锚时点锚）",
        "metric_or_scope": "隔夜逆回购操作利率（2026-11-02 起主要政策利率，由 7 天期逆回购换锚，换锚非降息）",
        "value": "1.25%（时点值、非长期常数，as_of 2026-11-02 起）",
        "unit": "年利率（小数 0.0125）",
        "source_org": "中国人民银行（政策利率）/ 财经媒体公开报道转载",
        "url": "https://www.thepaper.cn/newsDetail_forward_34748605",
        "version_or_date": "as_of 2026-11-02 执行（公告日 2026-10-30）",
        "license": "媒体公开报道网页浏览（版权归原媒体）",
        "download_method": "网页在线浏览报道；央行原公告官网深链待补采",
        "verification_status": "待核验",
        "is_point_in_time": True,
        "evidence_note": "1.25% 换锚（由 7 天期 1.40% 换锚至隔夜 1.25%，属换锚非降息）经多源报道一致，央行原公告官网原文链接未直接获取，标待核验且仅登记",
        "boundary": "政策利率时点锚仅登记，严禁填入 WACC/ic 或项目折现率字段",
    },
    "fin_carbon_reduction_facility": {
        "values": {
            "facility_rate": 0.0125,
            "principal_support_ratio": 0.60,
            "annual_quota_cap_yi_yuan": 8000,
        },
        "as_of": "2026-01-19",
        "quota_as_of": "2026-01-27",
        "validity_note": "利率 1.25% 自 2026-01-19 起执行（银发〔2026〕9 号，延续实施至 2027 年末）；额度上限依据银发〔2026〕25 号",
        "as_of_meaning": "利率下调生效日（额度文件时点另记）",
        "name": "碳减排支持工具利率、本金比例与额度锚（只登记不接现金流）",
        "metric_or_scope": "碳减排支持工具结构性货币政策融资参数（利率 + 本金支持比例 + 年度操作量上限）",
        "value": "利率 1.25% + 按贷款本金 60% 支持 + 全年操作量 ≤8,000 亿元（实施至 2027 年末）",
        "unit": "% / % / 亿元",
        "source_org": "中国人民银行 / 国家金融监督管理总局相关发布（广东省金融局官网转载）",
        "url": "https://www.gdjr.gov.cn/gdjr/jrzx/jryw/content/mpost_48653.html",
        "version_or_date": "as_of 2026-01-19（额度文号时点 2026-01-27）",
        "license": "政府网站公开信息转载浏览（版权归原发布机构）",
        "download_method": "网页在线浏览政策发布/转载全文",
        "verification_status": "已复核",
        "is_point_in_time": True,
        "evidence_note": "1.25% 利率与 60% 本金比例（2021 创设央行明示、2026 扩围沿用）按审核边界可用登记；银发〔2026〕25 号原文未取到，入模型前须回原文确认；仅登记不接现金流",
        "boundary": "结构性政策融资工具参数，不是财务折现率；used_in_model=false，不接现金流",
    },
    "fin_min_equity_ratio_pv_wind_20": {
        "values": {"min_equity_ratio_pv_wind": 0.20, "storage_min_equity_ratio_official": None},
        "as_of": "2026-12-30",
        "validity_note": "按国发〔2019〕26 号现行制度核对时点登记；独立储能法定最低资本金比例单列待核，储能比例仅作情景假设",
        "as_of_meaning": "现行制度核对登记时点（非利率报价日）",
        "name": "光伏/风电项目最低资本金比例 ≥20%（制度时点锚）",
        "metric_or_scope": "固定资产投资项目资本金制度比例（光伏/风电 ≥20%；独立储能单列待核）",
        "value": "光伏/风电资本金比例 ≥20%（制度时点核对值，非长期不变常数）",
        "unit": "比例（小数 0.20）",
        "source_org": "国务院（财政部官网公开文件库）",
        "url": "http://m.mof.gov.cn/czxw/201912/t20191202_3433384.htm",
        "version_or_date": "国发〔2019〕26 号，as_of 2026-12-30 制度核对",
        "license": "财政部官网公开政策文本在线查阅",
        "download_method": "网页在线浏览政策通知全文",
        "verification_status": "已复核",
        "is_point_in_time": True,
        "evidence_note": "国发〔2009〕27 号、国发〔2019〕26 号及 2026 年募集说明书援引口径支持光伏/风电最低资本金 20%；独立储能是否单列比例待核，储能比例只作非官方情景假设",
        "boundary": "资本金杠杆结构参数，不是折现率；储能最低比例无官方单列值，模型默认不改",
    },
    "fin_western_development_cit_15": {
        "values": {"western_development_cit_rate": 0.15, "encouraged_revenue_share_min": 0.60},
        "as_of": "2021-01-01",
        "validity_note": "执行有效期 2021-01-01 至 2030-12-31（财政部 税务总局 国家发展改革委公告 2020 年第 23 号），到期后衔接政策待核",
        "as_of_meaning": "政策执行期起始日（精确成文印发日未截全，起算日 2021-01-01 明确）",
        "name": "西部大开发鼓励类企业所得税优惠税率 15%（2021–2030）",
        "metric_or_scope": "企业所得税优惠税率（仅适用于鼓励类主营业务收入占比 ≥60% 的符合条件企业）",
        "value": "优惠税率 15%（对比一般法定税率 25%；要求鼓励类主营收入 ≥60%）",
        "unit": "%（小数 0.15 / 0.60）",
        "source_org": "财政部、国家税务总局、国家发展改革委（广东省税务局官网法规库）",
        "url": "https://guangdong.chinatax.gov.cn/gdsw/zjfg/2020-05/06/content_e2c9885e2c2e48ccade87a7e41277f52.shtml",
        "version_or_date": "公告 2020 年第 23 号，as_of 2021-01-01 至 2030-12-31",
        "license": "税务机关官网法规库公开文本在线查阅",
        "download_method": "网页在线浏览法规库原文",
        "verification_status": "已复核",
        "is_point_in_time": True,
        "evidence_note": "15% 优惠税率与 2021–2030 执行期、鼓励类主营 ≥60% 条件经税务局官网核对；只作税盾与现金流机制参数登记，不进模型折现率",
        "boundary": "企业所得税税率参数，仅用于税盾与税后现金流口径讨论，不得作折现率",
    },
    "fin_wind_vat_rebate_policy_10": {
        "values": {
            "onshore_vat_rebate_cancelled": True,
            "offshore_vat_rebate_ratio": 0.50,
            "offshore_rebate_end_date": "2027-12-31",
        },
        "as_of": "2025-11-01",
        "validity_note": "陆上风电增值税即征即退自 2025-11-01 起取消；海上风电 50% 退税延续至 2027-12-31（后续延续政策待核）",
        "as_of_meaning": "税收政策执行起始日（公告印发日 2025-10-17）",
        "name": "风电增值税即征即退政策调整（公告 2025 年第 10 号）",
        "metric_or_scope": "陆上风电即征即退取消与海上风电即征即退比例及截止日",
        "value": "陆上风电取消 50% 即征即退（2025-11-01 起）；海上风电延续 50% 至 2027-12-31",
        "unit": "退税比例（小数）与生效日期",
        "source_org": "财政部、海关总署、国家税务总局（广东省税务局官网法规库）",
        "url": "https://guangdong.chinatax.gov.cn/gdsw/zjfg/2025-10/22/content_8f861f2ae2f548838cdbfe135ef2cab8.shtml",
        "version_or_date": "公告 2025 年第 10 号，as_of 2025-11-01 起执行",
        "license": "税务机关官网法规库公开文本在线查阅",
        "download_method": "网页在线浏览法规库原文",
        "verification_status": "已复核",
        "is_point_in_time": True,
        "evidence_note": "官方原文核对：2025-11-01 起废止财税〔2015〕74 号、取消陆上 50% 即征即退，海上延续 50% 至 2027-12-31；「2026 年第 10 号衔接」公告红头原件待核，标待核验不作仅作登记独立依据",
        "boundary": "税收政策机制参数，作用于增值税现金流而非折现率；2026 衔接文号仅留待核线索",
    },
}

FINANCE_MECHANISMS = {
    "fin_mechanism_doc_136": {
        "model_values": {
            "doc_no": "发改价格〔2025〕136号",
            "written_date_note": "2025 年 1 月印发（精确日待核）",
            "cutoff_date": "2025-06-01",
            "stock_mechanism_price_rule": "存量项目机制电价按现行价格政策执行且不高于当地燃煤基准价",
            "increment_price_rule": "2025-06-01 起投产增量项目机制电价由各地市场化竞价确定",
            "storage_prerequisite_forbidden": True,
            "separate_evaluation_new_vs_voluntary_storage": True,
            "scenario_switch_enabled": False,
            "national_uniform_price_value": None,
            "used_in_model": False,
        },
        "name": "发改价格〔2025〕136号机制字段与情景开关",
        "metric_or_scope": "新能源上网电价市场化机制（存量/增量划断、增量竞价、配储非前置、本体与自愿配储拆分评价）",
        "value": "划断日 2025-06-01；存量机制电价 ≤ 当地煤电基准价；增量竞价；配储不得作核准并网前置条件",
        "unit": "机制字段（日期/规则布尔值）",
        "source_org": "国家发展改革委、国家能源局（国家发展改革委政府信息公开页）",
        "url": "https://zfxxgk.ndrc.gov.cn/web/iteminfo.jsp?id=20482",
        "version_or_date": "2025 年 1 月印发（精确日待核）；划断执行日 2025-06-01",
        "license": "政府信息公开网页在线查阅",
        "download_method": "网页在线浏览公开通知全文",
        "verification_status": "已复核",
        "is_point_in_time": False,
        "evidence_note": "官方公开页与多源核对 136 号文号、2025-06-01 划断节点与机制规则；按指令仅标 2025 年 1 月印发（精确日待核）；只建机制字段与默认关闭的情景开关",
        "boundary": "只建机制字段与情景开关，不填全国统一价格；情景开关默认 False，不接入基准模型",
    },
    "fin_mechanism_doc_114": {
        "model_values": {
            "doc_no": "发改价格〔2026〕114号",
            "written_date": "2026-01-27",
            "published_date": "2026-01-30",
            "scope": "电网侧独立新型储能、未参与配储、纳入清单制管理",
            "local_discretionary_grant": True,
            "conversion_ratio_formula": "满功率连续放电时长 ÷ 全年最长净负荷高峰持续时长",
            "conversion_ratio_cap": 1.0,
            "fee_inclusion_channel": "纳入系统运行费用",
            "affordability_assessment_required": True,
            "uniform_capacity_price_amount": None,
            "provincial_capacity_price_status": "各省标准与考核细则待核",
            "scenario_switch_enabled": False,
            "used_in_model": False,
        },
        "name": "发改价格〔2026〕114号独立储能容量电价机制字段与开关",
        "metric_or_scope": "电网侧独立新型储能容量电价机制（成文日/发布日分开、折算上限 ≤1、默认开关关闭、不填统一金额）",
        "value": "成文 2026-01-27 / 网站发布 2026-01-30；折算比例 ≤1；全国统一容量电价金额留空（None）",
        "unit": "机制字段（日期/比例上限/开关）",
        "source_org": "国家发展改革委、国家能源局（国家发展改革委官网）",
        "url": "https://www.ndrc.gov.cn/xxgk/zcfb/tz/202601/t20260130_1403524.html",
        "version_or_date": "成文 2026-01-27 / 发布 2026-01-30",
        "license": "政府官网公开政策文本在线查阅",
        "download_method": "网页在线浏览官方通知全文及解读",
        "verification_status": "已复核",
        "is_point_in_time": False,
        "evidence_note": "国家发改委官网原文核对成文日 2026-01-27 与发布日 2026-01-30（分开标注）；只建机制字段与情景开关，不填全国统一金额，各省标准待核",
        "boundary": "仅电网侧独立储能且未参与配储、清单制；未开展用户经济承受能力评估不得给予；默认情景开关 False",
    },
}

IEA_WACC_BANDS = {
    "pv_onshore_wind_wacc": (0.04, 0.07),
    "offshore_wind_wacc": (0.05, 0.08),
}
IRENA_2024_GLOBAL_WACC_BAND = (0.038, 0.12)
IRENA_2016_CHINA_HISTORICAL_WACC = 0.075


def active_wacc_sensitivity_bands() -> dict[str, tuple[float, float]]:
    """返回可用于折现率敏感性分析的国际 WACC 区间（明确排除历史对照与禁入区间）。"""
    return {
        "IEA 光伏/陆上风电（GEC 框架口径）": IEA_WACC_BANDS["pv_onshore_wind_wacc"],
        "IEA 海上风电（GEC 框架口径）": IEA_WACC_BANDS["offshore_wind_wacc"],
        "IRENA 2024 全球区域假设区间（欧洲下限至非洲上限）": IRENA_2024_GLOBAL_WACC_BAND,
    }


STANDARD_METADATA_REGISTRY = [
    {
        "standard_no": "NB/T 11894-2025",
        "title": "光伏发电项目经济评价规范",
        "publish_date": "2025-09-28",
        "effective_date": "2026-03-28",
        "standard_type": "能源行业推荐性标准（现行）",
        "url": "https://hbba.sacinfo.org.cn/stdList",
        "publish_date_note": "行业标准备案信息公布发布日期 2025-09-28（精确公告文号截断处未补全）",
    },
    {
        "standard_no": "GB/T 48106-2026",
        "title": "光伏发电项目后评价导则",
        "publish_date": "2026-08-28",
        "effective_date": "2026-12-01",
        "standard_type": "推荐性国家标准（现行）",
        "url": "https://openstd.samr.gov.cn/bzgk/gb/index",
        "publish_date_note": "全国标准信息公共服务平台登记发布日期 2026-08-28",
    },
    {
        "standard_no": "NB/T 31085-2016",
        "title": "风电场项目经济评价规范",
        "publish_date": "待核验（2016 年版，精确发布日未查获）",
        "effective_date": "待核验（精确实施日未查获）",
        "standard_type": "能源行业标准（修订替代关系待核）",
        "url": "https://hbba.sacinfo.org.cn/stdList",
        "publish_date_note": "截至 2025 年末仍有上市公司公告援引，具体印发/实施日期与最新替代状态待核",
    },
    {
        "standard_no": "DL/T 2919-2025",
        "title": "电化学储能电站经济评价导则",
        "publish_date": "2025-06-30",
        "effective_date": "2025-12-30",
        "standard_type": "电力行业推荐性标准（现行）",
        "url": "https://hbba.sacinfo.org.cn/stdList",
        "publish_date_note": "电力行业标准目录及国家能源局公开文件引用核对发布与实施日期",
    },
    {
        "standard_no": "T/CEC 1106-2025",
        "title": "风电场改造升级项目经济评价导则",
        "publish_date": "待核验（2025 年发布，精确日期未查获）",
        "effective_date": "待核验（精确实施日期未查获）",
        "standard_type": "中国电力企业联合会团体标准（不替代 NB/T 31085-2016）",
        "url": "https://www.ttbz.org.cn/Home/Standard",
        "publish_date_note": "团体标准元数据线索待核原件扉页，不替代现行行业标准 NB/T 31085-2016",
    },
]

CHINA_POINT_WACC_PENDING = (
    {
        "id": "fin_iea_china_point_wacc_pending",
        "label": "IEA 报告中国分技术（光伏/陆上风电/海上风电/储能）单点 WACC",
        "url": "https://www.iea.org/reports/global-energy-and-climate-model/techno-economic-inputs",
        "version_or_date": "IEA GEC Model Documentation 2026",
    },
    {
        "id": "fin_irena_china_point_wacc_pending",
        "label": "IRENA RPGC 中国可再生能源 WACC 单点数值（报告附表点位）",
        "url": "https://www.irena.org/-/media/Files/IRENA/Agency/Publication/2025/Jul/IRENA_TEC_RPGC_in_2024_2025.pdf",
        "version_or_date": "IRENA Renewable Power Generation Costs in 2024（2025-07 发布）",
    },
)

RF_10Y_TREASURY_REPORTED = {
    "rate": 0.0154,
    "as_of": "2026-12-29",
    "url": "https://www.chinamoney.com.cn/chinese/bkcurvclosedy/",
}
