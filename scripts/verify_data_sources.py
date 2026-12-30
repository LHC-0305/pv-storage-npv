"""数据来源表离线核验与 README 同源渲染脚本。

本文件完全自包含，仅依赖 Python 标准库，CI 离线环境可直接运行：
    python3 scripts/verify_data_sources.py --check            # 离线校验 schema、常量对账与 README 一致性
    python3 scripts/verify_data_sources.py --update-readme     # 幂等回写 README 来源表标记块
    python3 scripts/verify_data_sources.py --online           # 可选人工联网探测来源页 HTTP 状态（不写文件）
"""

from __future__ import annotations

import argparse
import json
import re
import urllib.request
from datetime import date as _date
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
DATA_PATH = ROOT / "docs" / "data_sources.json"
README_PATH = ROOT / "README.md"
BEGIN = "<!-- BEGIN:DATA_SOURCE_TABLE -->"
END = "<!-- END:DATA_SOURCE_TABLE -->"

REQUIRED_FIELDS = (
    "id",
    "name",
    "metric_or_scope",
    "value",
    "unit",
    "source_org",
    "url",
    "version_or_date",
    "license",
    "download_method",
    "verification_status",
    "used_in_model",
    "is_point_in_time",
    "evidence_note",
)
VALID_STATUS = {"已复核", "演示参数", "待核验"}
DATE_RE = re.compile(r"20\d{2}-\d{2}-\d{2}")


def load_data() -> dict:
    """读取本仓唯一来源表 JSON 文件。"""
    return json.loads(DATA_PATH.read_text(encoding="utf-8"))


def _escape_cell(text: object) -> str:
    """转义 Markdown 表格单元格中的竖线与换行，避免破列。"""
    s = str(text)
    return s.replace("|", "\\|").replace("\n", " ")


def render_full_block(data: dict) -> str:
    """根据来源 JSON 渲染 README 自动来源表标记块（保证表格数字与 JSON 唯一源一致）。"""
    lines = [
        BEGIN,
        "<!-- 本表由 scripts/verify_data_sources.py 根据 docs/data_sources.json 自动生成，请勿手改。 -->",
        f"> **数据口径与演示占比说明**：{data['demo_data_notice']}",
        (
            "> **核验状态说明**：`已复核` 表示于 "
            f"{data['verified_on']} 在线打开官方来源页核对过原文文号、数值或许可条款；"
            "`演示参数` 表示模型人为设定的演示假设（非外部实测事实）；"
            "`待核验` 表示外部线索尚未核到官方原页原文，强制不进入基准模型。"
        ),
        "",
        "| 名称 | 指标 / 口径与数值 | 版本 / 时点 | 许可与使用限制 | 核验状态 | 进基准模型 | 来源链接 | 下载方式 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for item in data["sources"]:
        if item["value"] is not None and str(item["value"]).strip():
            scope = f"{item['metric_or_scope']}｜{str(item['value']).strip()}"
        else:
            scope = item["metric_or_scope"]
        used = "是" if item["used_in_model"] else "否"
        link = f"[原页]({item['url']})"
        row = [
            item["name"],
            scope,
            item["version_or_date"],
            item["license"],
            item["verification_status"],
            used,
            link,
            item["download_method"],
        ]
        lines.append("| " + " | ".join(_escape_cell(c) for c in row) + " |")
    return "\n".join(lines) + "\n" + END


def validate_data(data: dict) -> tuple[int, int, int]:
    assert isinstance(data.get("slug"), str) and data["slug"].strip(), "slug 缺失"
    vo = str(data.get("verified_on", ""))
    assert DATE_RE.fullmatch(vo), f"verified_on 须为 YYYY-MM-DD 日期格式，实际为 {vo!r}"
    vo_date = _date.fromisoformat(vo)
    assert vo_date <= _date.today(), f"verified_on 不得晚于当前日期: {vo}"
    assert isinstance(data.get("sources"), list) and data["sources"], "sources 必须非空"
    ids = set()
    n_ver = n_demo = n_pend = 0
    for item in data["sources"]:
        assert isinstance(item, dict)
        for field in REQUIRED_FIELDS:
            assert field in item, f"来源 {item.get('id', '?')} 缺少字段 {field}"
        sid = item["id"]
        assert sid not in ids, f"重复的来源 id: {sid}"
        ids.add(sid)
        st = item["verification_status"]
        assert st in VALID_STATUS, f"非法核验状态 {st}"
        assert isinstance(item["used_in_model"], bool), (
            f"{sid} used_in_model 必须是布尔值"
        )
        assert isinstance(item["is_point_in_time"], bool), (
            f"{sid} is_point_in_time 必须是布尔值"
        )
        if st == "待核验":
            n_pend += 1
            assert item["used_in_model"] is False, f"待核验来源 {sid} 严禁进入基准模型"
        elif st == "演示参数":
            n_demo += 1
            blob = str(item["license"]) + str(item["evidence_note"])
            assert "演示" in blob, f"演示参数来源 {sid} 须明确标注演示字样"
        else:
            n_ver += 1
        if item["is_point_in_time"]:
            assert DATE_RE.search(str(item["version_or_date"])), (
                f"时点型指标 {sid} 必须在版本/时点字段精确标注 YYYY-MM-DD 日期"
            )
        url = str(item["url"])
        assert url.startswith(("https://", "http://")) and " " not in url, (
            f"URL 格式非法: {url}"
        )
        assert urlparse(url).path not in ("", "/"), (
            f"{sid} url 不得为裸域名首页，须指向具体页面/文件"
        )
        gh_root = f"https://github.com/LHC-0305/{data['slug']}"
        assert url.rstrip("/") != gh_root, (
            f"{sid} 内部链接不得只指仓库根目录，须指向具体文件"
        )
        if url.startswith(gh_root + "/blob/main/"):
            rel_target = url[len(gh_root + "/blob/main/") :].split("#")[0]
            assert rel_target and (ROOT / rel_target).is_file(), (
                f"{sid} 内部链接目标文件不存在: {rel_target}"
            )
        for field in (
            "name",
            "metric_or_scope",
            "license",
            "evidence_note",
            "version_or_date",
        ):
            assert str(item[field]).strip(), f"{sid} 的 {field} 不能为空"
        # 防外部报告提取残留的标记与分段编号（拼接写法避免脚本自匹配）
        blob = json.dumps(item, ensure_ascii=False)
        leak_tokens = [
            "<report" + " id=",
            "[span" + "_",
            "snip" + "pet=",
            "Mod" + "e 1 思考",
        ]
        for tok in leak_tokens:
            assert tok not in blob, f"{sid} 含外部提取残留标记: {tok}"
    return n_ver, n_demo, n_pend


def repo_extra_checks(data: dict) -> None:
    """本仓专属：代码内常量、缓存元数据与来源表数值对账。"""
    import sys

    sys.path.insert(0, str(ROOT / "src"))
    from pvstorage.profiles import load_scenario

    sc = load_scenario()
    mv = {s["id"]: s for s in data["sources"]}["demo_tariff_prices"]["model_values"]
    assert abs(sc.tariff.peak_price - mv["peak_price"]) < 1e-12
    assert abs(sc.tariff.flat_price - mv["flat_price"]) < 1e-12
    assert abs(sc.tariff.valley_price - mv["valley_price"]) < 1e-12
    assert abs(sc.tariff.feed_in_price - mv["feed_in_price"]) < 1e-12
    assert len(sc.load_kw) == 8760

    # BEGIN extra handcheck hook
    import sys as _sys

    if str(ROOT) not in _sys.path:
        _sys.path.insert(0, str(ROOT))
    import numpy as _np

    _sys.path.insert(0, str(ROOT / "src"))
    from pvstorage import evaluate_candidate as _eval_c
    from pvstorage import load_scenario as _ld
    from pvstorage import pv_yield_profile as _pv_y
    from pvstorage.finance import _npv_at_rate

    assert abs(_npv_at_rate([-100.0, 60.0, 60.0], 0.10) - 4.132231404958677) < 1e-12
    _sc = _ld(city="beijing", load_kind="commercial", peak_kw=800.0)
    _py = _pv_y(_sc.ghi_w_m2, _sc.temp_c, _sc.tech)
    _fp = _np.full(len(_sc.load_kw), 0.65)
    _kw = {
        "pv_kw": 1200.0,
        "pv_yield": _py,
        "load_kw": _sc.load_kw,
        "price": _fp,
        "feed_in_price": _sc.tariff.feed_in_price,
        "periods": _sc.period_profile,
        "tech": _sc.tech,
        "finance": _sc.finance,
        "strategy": "tou",
    }
    _r0 = _eval_c(battery_kwh=0.0, **_kw).npv
    _r1 = _eval_c(battery_kwh=1800.0, **_kw).npv
    _mv2 = {s["id"]: s for s in data["sources"]}["negative_result_zero_price_spread"][
        "model_values"
    ]
    assert (
        abs(_r0 - _mv2["npv_no_batt_yuan"]) < 0.01
        and abs(_r1 - _mv2["npv_with_batt_yuan"]) < 0.01
    )
    assert abs((_r1 - _r0) - _mv2["delta_npv_yuan"]) < 0.01 and (_r1 - _r0) < 0

    # --- Public BESS parameter anchors & default AC RTE=85% reconciliation ---
    import hashlib as _hl
    from pvstorage.models import TechParams as _TP
    from pvstorage import public_benchmarks as _pb

    _tp_def = _TP()
    _rt_rte = _tp_def.charge_efficiency * _tp_def.discharge_efficiency
    assert abs(_rt_rte - 0.85) < 1e-12, f"默认 TechParams 交流往返效率应为 0.85，实得 {_rt_rte}"
    assert abs(_tp_def.battery_calendar_life_years - 15.0) < 1e-12

    _byid = {s["id"]: s for s in data["sources"]}
    _mv_nrel = _byid["nrel_atb_2025_bess_rte_life"]["model_values"]
    assert abs(_mv_nrel["ac_rte"] - _pb.RTE_CENTER) < 1e-12 and _mv_nrel["life_years"] == _pb.LIFE_BASE_YEARS
    assert abs(_mv_nrel["fom_pct"] - _pb.NREL_FOM_PCT_OF_CAPEX) < 1e-12

    _mv_sys = _byid["cnesa_2025_10_bess_system_price"]["model_values"]
    assert abs(_mv_sys["system_4h_mean"] - _pb.CNESA_2025_10_SYSTEM["4h"]["mean"]) < 1e-9
    assert abs(_mv_sys["system_2h_mean"] - _pb.CNESA_2025_10_SYSTEM["2h"]["mean"]) < 1e-9
    _mv_epc = _byid["cnesa_2025_10_bess_epc_price"]["model_values"]
    assert abs(_mv_epc["epc_4h_mean"] - _pb.CNESA_2025_10_EPC["4h"]["mean"]) < 1e-9
    assert abs(_mv_epc["epc_2h_mean"] - _pb.CNESA_2025_10_EPC["2h"]["mean"]) < 1e-9

    _mv_bn = _byid["bnef_2026_turnkey_storage_cost"]["model_values"]
    assert abs(_mv_bn["china_turnkey_usd_kwh"] - _pb.BNEF_2026_TURNKEY["china"]) < 1e-9

    _sc_def = _ld()
    _py_def = _pv_y(_sc_def.ghi_w_m2, _sc_def.temp_c, _sc_def.tech)
    _kw_b = {
        "pv_kw": 1200.0, "pv_yield": _py_def, "load_kw": _sc_def.load_kw,
        "price": _sc_def.price_profile, "feed_in_price": _sc_def.tariff.feed_in_price,
        "periods": _sc_def.period_profile, "tech": _sc_def.tech, "finance": _sc_def.finance, "strategy": "tou",
    }
    _cand_b = _eval_c(battery_kwh=1800.0, **_kw_b)
    _mv_b = _byid["beijing_demo_case_npv"]["model_values"]
    assert abs(round(_cand_b.npv / 1e4, 1) - _mv_b["npv_wan_rounded"]) < 1e-9, "README/基准条目 NPV 与模型实时计算不一致"
    assert abs(round(_cand_b.irr * 100, 2) - _mv_b["irr_pct_rounded"]) < 1e-9, "README/基准条目 IRR 与模型实时计算不一致"
    _src_sha = _hl.sha256((ROOT / "src/pvstorage/public_benchmarks.py").read_bytes()).hexdigest()
    assert _mv_b.get("benchmarks_src_sha256") == _src_sha, "public_benchmarks.py 已变动，请同步核对 manifest model_values 与 SHA-256"

    # 政府公开文件与第三方统计锚点不得标注 CC 许可；待核验条目禁止 used_in_model=true
    for _s in data["sources"]:
        _lic = str(_s.get("license", ""))
        _non_cc_prefixes = ("nrel_", "cnesa_", "bnef_", "cec_", "sungrow_", "gb_t_", "ndrc_", "jiangsu_", "cesa_")
        if _s["id"].startswith(_non_cc_prefixes):
            assert "CC BY" not in _lic and "Creative Commons" not in _lic, f"{_s['id']} license 不应标 CC BY"
        if _s["verification_status"] == "待核验":
            assert _s["used_in_model"] is False, f"{_s['id']} 待核验不得 used_in_model=true"

    _readme_raw = (ROOT / "README.md").read_text(encoding="utf-8")
    assert _src_sha in _readme_raw, "README 手写锚点小节缺少 public_benchmarks.py 的 SHA-256 记录"
    # END extra handcheck hook

    # 本地 CSV 文件存在性、哈希、行数、字段、首尾时间戳与年用电对账
    import csv as _csv
    import hashlib as _hashlib

    for _sid, _item in {s["id"]: s for s in data["sources"]}.items():
        _mv = _item.get("model_values", {})
        if "local_csv_path" in _mv:
            _fp = ROOT / _mv["local_csv_path"]
            assert _fp.is_file(), f"{_sid} 本地 CSV 不存在: {_mv['local_csv_path']}"
            assert (
                _hashlib.sha256(_fp.read_bytes()).hexdigest() == _mv["local_csv_sha256"]
            ), f"{_sid} CSV SHA-256 不一致"
            with _fp.open(encoding="utf-8", newline="") as _f:
                _reader = list(_csv.reader(_f))
            _hdr, _rows = _reader[0], _reader[1:]
            assert (
                _hdr == _mv["local_csv_columns"] and len(_rows) == _mv["local_csv_rows"]
            ), f"{_sid} CSV 行数/字段不一致"
            if "start_ts" in _mv:
                assert (
                    _rows[0][0] == _mv["start_ts"] and _rows[-1][0] == _mv["end_ts"]
                ), f"{_sid} CSV 首尾时间戳不一致"
            if "annual_load_kwh_sum" in _mv:
                _s = sum(float(r[1]) for r in _rows)
                assert abs(_s - _mv["annual_load_kwh_sum"]) < 1e-6, (
                    f"{_sid} 年用电量对账失败"
                )

    # Model recomputation binding for Beijing demo NPV (manifest value <-> live model anti-drift)
    src_dir = str(ROOT / "src")
    if src_dir not in sys.path:
        sys.path.insert(0, src_dir)
    from pvstorage import evaluate_candidate, load_scenario, pv_yield_profile
    scen = load_scenario(city="beijing", load_kind="commercial", peak_kw=800.0)
    pv_yield = pv_yield_profile(scen.ghi_w_m2, scen.temp_c, scen.tech)
    cand = evaluate_candidate(
        pv_kw=1200.0, battery_kwh=1800.0, pv_yield=pv_yield, load_kw=scen.load_kw,
        price=scen.price_profile, feed_in_price=scen.tariff.feed_in_price,
        periods=scen.period_profile, tech=scen.tech, finance=scen.finance, strategy="tou",
    )
    model_npv_wan = round(cand.npv / 1e4, 4)
    bn = {s["id"]: s for s in data["sources"]}.get("beijing_demo_case_npv")
    assert bn is not None and abs(float(bn["value"]) - model_npv_wan) < 1e-4, f"beijing_demo_case_npv value={bn['value'] if bn else None} 与模型实算 {model_npv_wan} 不一致"
    assert "923.4" in str(bn["unit"])


def _replace_or_insert_block(readme_text: str, full_block: str, anchor_h2: str) -> str:
    """若 README 已有标记块则原地替换；否则插入指定 H2 小节末尾（幂等）。"""
    if BEGIN in readme_text and END in readme_text:
        i = readme_text.index(BEGIN)
        j = readme_text.index(END, i) + len(END)
        return readme_text[:i] + full_block + readme_text[j:]
    assert anchor_h2 in readme_text, f"README 找不到插入锚点标题: {anchor_h2}"
    h = readme_text.index(anchor_h2)
    nxt = readme_text.find("\n## ", h + len(anchor_h2))
    if nxt == -1:
        return readme_text.rstrip() + "\n\n" + full_block + "\n"
    return readme_text[:nxt].rstrip() + "\n\n" + full_block + "\n" + readme_text[nxt:]


def check_all() -> str:
    """执行离线全量校验，返回标准通过摘要字符串。"""
    data = load_data()
    n_ver, n_demo, n_pend = validate_data(data)
    repo_extra_checks(data)
    readme = README_PATH.read_text(encoding="utf-8")
    expected_block = render_full_block(data)
    assert BEGIN in readme and END in readme, "README 缺少 DATA_SOURCE_TABLE 标记块"
    i = readme.index(BEGIN)
    j = readme.index(END, i) + len(END)
    assert readme[i:j] == expected_block, (
        "README 来源表与 docs/data_sources.json 不一致，请运行 --update-readme"
    )
    # 禁止本机绝对路径泄露
    assert ("/" + "home/user/") not in json.dumps(data, ensure_ascii=False), (
        "来源表含本机绝对路径"
    )
    slug = data.get("slug", "repo")
    return (
        f"DATA_SOURCE_CHECK_PASS repo={slug} "
        f"sources={len(data['sources'])} verified={n_ver} demo={n_demo} pending={n_pend}"
    )


def online_probe() -> None:
    """人工可选联网探测：仅打印官方来源 URL 的 HTTP 可达状态，不修改仓库文件。"""
    data = load_data()
    for item in data["sources"]:
        if item["verification_status"] != "已复核":
            continue
        url = item["url"]
        req = urllib.request.Request(
            url, headers={"User-Agent": "Mozilla/5.0 (data-source-check)"}
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                print(f"[{resp.status}] {item['id']} {url}")
        except Exception as exc:  # noqa: BLE001 - 人工诊断脚本打印原因即可
            print(f"[UNREACHABLE] {item['id']} {url} -> {type(exc).__name__}: {exc}")


def main() -> None:
    """命令行入口：互斥选择离线检查、README 更新或在线探测。"""
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--check", action="store_true", help="离线校验 schema、常量与 README 同源"
    )
    group.add_argument(
        "--update-readme", action="store_true", help="根据 JSON 幂等回写 README 标记块"
    )
    group.add_argument(
        "--online", action="store_true", help="联网探测已复核官方链接可达性（不写文件）"
    )
    parser.add_argument(
        "--anchor-h2", default="", help="首次插入 README 来源表时的目标 H2 标题原文"
    )
    args = parser.parse_args()
    if args.update_readme:
        assert args.anchor_h2, "--update-readme 首次插入需指定 --anchor-h2"
        text = README_PATH.read_text(encoding="utf-8")
        new_text = _replace_or_insert_block(
            text, render_full_block(load_data()), args.anchor_h2
        )
        README_PATH.write_text(new_text, encoding="utf-8")
        print(check_all())
    elif args.online:
        online_probe()
    else:
        print(check_all())


if __name__ == "__main__":
    main()
