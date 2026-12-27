"""Data loading and sample load-profile generation."""
from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Optional

import numpy as np

from .models import FinanceParams, Scenario, Tariff, TechParams

DATA_DIR = Path(__file__).resolve().parents[2] / "data"

CITIES: dict[str, dict] = {
    "beijing": {
        "name": "北京",
        "lat": 39.90,
        "lon": 116.40,
        "file": "beijing_2023_hourly.csv",
        "year": 2023,
    },
    "shanghai": {
        "name": "上海",
        "lat": 31.23,
        "lon": 121.47,
        "file": "shanghai_2023_hourly.csv",
        "year": 2023,
    },
    "konstanz": {
        "name": "康斯坦茨",
        "lat": 47.66,
        "lon": 9.18,
        "file": "konstanz_2017_hourly.csv",
        "year": 2017,
    },
}

LOAD_KINDS = {
    "commercial": "商业楼宇（示例）",
    "residential": "居民家庭（示例）",
    "konstanz_real": "真实家庭负荷（OPSD 2017，CC BY 4.0）",
}

REAL_LOAD_FILES = {
    "konstanz_real": "load_konstanz_household5_2017.csv",
}

# 24-hour normalized shapes (index = hour of day)
_COMMERCIAL_WEEKDAY = np.array(
    [0.30, 0.28, 0.28, 0.28, 0.30, 0.32, 0.40, 0.55, 0.75, 0.88, 0.95, 0.97,
     0.92, 0.94, 0.96, 0.95, 0.90, 0.82, 0.72, 0.66, 0.62, 0.55, 0.42, 0.34]
)
_RESIDENTIAL_WEEKDAY = np.array(
    [0.12, 0.10, 0.09, 0.09, 0.10, 0.14, 0.30, 0.55, 0.50, 0.32, 0.25, 0.24,
     0.28, 0.25, 0.24, 0.26, 0.32, 0.55, 0.85, 1.00, 0.98, 0.85, 0.55, 0.28]
)
_RESIDENTIAL_WEEKEND = np.array(
    [0.14, 0.12, 0.11, 0.11, 0.12, 0.16, 0.30, 0.45, 0.60, 0.65, 0.60, 0.55,
     0.58, 0.55, 0.50, 0.50, 0.55, 0.70, 0.88, 1.00, 0.98, 0.86, 0.58, 0.30]
)


def load_solar_csv(path: str | Path) -> dict[str, np.ndarray]:
    """Read a NASA POWER hourly CSV (timestamp, ghi_w_m2, temp_c)."""
    path = Path(path)
    timestamps: list[str] = []
    ghi: list[float] = []
    temp: list[float] = []
    has_temp = True
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames is None:
            raise ValueError(f"Empty CSV: {path}")
        if "ghi_w_m2" not in reader.fieldnames:
            raise ValueError(f"Missing column 'ghi_w_m2' in {path}")
        has_temp = "temp_c" in reader.fieldnames
        for row in reader:
            timestamps.append(row["timestamp"])
            ghi.append(float(row["ghi_w_m2"]))
            if has_temp:
                temp.append(float(row["temp_c"]))
    if not ghi:
        raise ValueError(f"No data rows in {path}")
    return {
        "timestamps": np.array(timestamps),
        "ghi_w_m2": np.array(ghi, dtype=float),
        "temp_c": np.array(temp, dtype=float) if has_temp else None,
    }


def parse_load_csv_bytes(data: bytes, column: Optional[str] = None) -> np.ndarray:
    """Parse an uploaded load CSV (bytes) into a 1-D float array.

    Uses the ``load_kw`` column when present, otherwise the first column.
    Supports UTF-8 (with or without BOM) and GBK encodings.
    """
    text: Optional[str] = None
    for encoding in ("utf-8-sig", "gbk"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError("无法解码 CSV，请使用 UTF-8 或 GBK 编码")

    reader = csv.DictReader(io.StringIO(text))
    fields = reader.fieldnames or []
    if not fields:
        raise ValueError("CSV 为空")
    lower = {f.strip().lower(): f for f in fields}
    if column is None:
        col = lower.get("load_kw") or lower.get("load") or fields[0]
    else:
        col = lower.get(column.strip().lower(), column)
    if col not in fields:
        raise ValueError(f"CSV 中找不到列：{column or 'load_kw'}")

    values: list[float] = []
    for row in reader:
        raw = row.get(col)
        if raw is None or str(raw).strip() == "":
            continue
        try:
            values.append(float(raw))
        except ValueError as exc:
            raise ValueError(f"负荷列包含非数值：{raw!r}") from exc
    if not values:
        raise ValueError("CSV 中没有有效负荷数据")
    arr = np.asarray(values, dtype=float)
    if not np.all(np.isfinite(arr)) or np.any(arr < 0):
        raise ValueError("负荷数据必须是非负有限数值")
    return arr


def synthesize_load(
    kind: str = "commercial",
    n_hours: int = 8760,
    peak_kw: float = 800.0,
    seed: int = 42,
    start: str = "2023-01-01T00",
) -> np.ndarray:
    """Generate a deterministic, clearly synthetic hourly load profile.

    The profile combines a typical daily shape, weekday/weekend difference, a
    seasonal factor and small seeded noise.  It is a demo dataset, not metered
    data from any real building.
    """
    if kind not in ("commercial", "residential"):
        raise ValueError(f"Unknown load kind: {kind}")
    if n_hours < 24 or peak_kw <= 0:
        raise ValueError("n_hours must be >= 24 and peak_kw > 0")

    ts = np.arange(np.datetime64(start), np.datetime64(start) + np.timedelta64(n_hours, "h"),
                   dtype="datetime64[h]")
    hours = np.arange(n_hours) % 24
    days = ts.astype("datetime64[D]")
    start_day = np.datetime64(start).astype("datetime64[D]")
    doy = (days - start_day).astype(int)
    weekday = ((days.astype(int) + 3) % 7)  # Monday=0 ... Sunday=6
    is_weekend = weekday >= 5

    if kind == "commercial":
        weekday_shape = _COMMERCIAL_WEEKDAY[hours]
        shape = np.where(is_weekend, weekday_shape * 0.65, weekday_shape)
        seasonal = 1.0 + 0.12 * np.cos(2.0 * np.pi * (doy - 200) / 365.0)
    else:
        shape = np.where(
            is_weekend,
            _RESIDENTIAL_WEEKEND[hours],
            _RESIDENTIAL_WEEKDAY[hours],
        )
        seasonal = 1.0 + 0.10 * np.cos(2.0 * np.pi * (doy - 200) / 365.0)

    rng = np.random.default_rng(seed)
    noise = 1.0 + rng.uniform(-0.03, 0.03, n_hours)
    raw = shape * seasonal * noise
    raw = np.clip(raw, 0.0, None)
    load = raw / raw.max() * peak_kw
    return np.round(load, 2)


def load_scenario(
    city: str = "beijing",
    load_kind: str = "commercial",
    peak_kw: float = 800.0,
    load_kw: Optional[np.ndarray] = None,
    load_seed: int = 42,
    tariff: Optional[Tariff] = None,
    tech: Optional[TechParams] = None,
    finance: Optional[FinanceParams] = None,
    tilt_deg: float = 0.0,
    azimuth_deg: float = 0.0,
    albedo: float = 0.2,
) -> Scenario:
    """Build the default scenario from bundled NASA POWER data + sample load."""
    if city not in CITIES:
        raise ValueError(f"Unknown city: {city}. Available: {list(CITIES)}")
    meta = CITIES[city]
    solar = load_solar_csv(DATA_DIR / meta["file"])
    n = len(solar["ghi_w_m2"])

    if load_kw is None and load_kind in REAL_LOAD_FILES:
        real_path = DATA_DIR.parent / "examples" / REAL_LOAD_FILES[load_kind]
        load = parse_load_csv_bytes(real_path.read_bytes())
        if len(load) != n:
            raise ValueError(
                f"Real load length {len(load)} does not match weather data length {n}"
            )
    elif load_kw is None:
        load = synthesize_load(kind=load_kind, n_hours=n, peak_kw=peak_kw, seed=load_seed)
    else:
        load = np.asarray(load_kw, dtype=float)
        if len(load) != n:
            raise ValueError(
                f"Load profile length {len(load)} does not match weather data length {n}"
            )

    return Scenario(
        name=f"{meta['name']}-{LOAD_KINDS.get(load_kind, load_kind)}",
        ghi_w_m2=solar["ghi_w_m2"],
        temp_c=solar["temp_c"],
        load_kw=load,
        tariff=tariff or Tariff(),
        tech=tech or TechParams(),
        finance=finance or FinanceParams(),
        timestamps=solar["timestamps"],
        latitude_deg=float(meta["lat"]),
        tilt_deg=float(tilt_deg),
        azimuth_deg=float(azimuth_deg),
        albedo=float(albedo),
    )
