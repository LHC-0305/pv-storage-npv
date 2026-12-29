"""Data models and parameter validation for the PV + storage sizing platform."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Optional, Sequence, Tuple

import numpy as np

from .demand import month_index
from .solar import poa_irradiance

if TYPE_CHECKING:  # pragma: no cover
    from .battery_health import BatteryHealthResult
    from .milp_sizing import MILPSizingResult
    from .robust_sizing import RobustSizingResult

# Period codes used by the TOU dispatch rule
VALLEY, FLAT, PEAK = 0, 1, 2


@dataclass(frozen=True)
class Tariff:
    """Electricity tariff.

    ``mode="tou"``: valley / flat / peak prices by hour of day (local time).
    ``mode="flat"``: one retail price for all hours.

    ``peak_hours`` / ``valley_hours`` are half-open intervals [start, end) in
    hours (0-24), e.g. ((10, 12), (18, 21)).  All other hours are flat.
    """

    mode: str = "tou"
    flat_price: float = 0.65
    peak_price: float = 1.05
    valley_price: float = 0.30
    feed_in_price: float = 0.35
    demand_charge_rate: float = 0.0  # CNY per kW per month, applied to monthly peak
    peak_hours: Tuple[Tuple[int, int], ...] = ((10, 12), (18, 21))
    valley_hours: Tuple[Tuple[int, int], ...] = ((23, 24), (0, 7))

    def validate(self) -> None:
        if self.mode not in ("flat", "tou"):
            raise ValueError(f"Unsupported tariff mode: {self.mode}")
        for name, value in (
            ("flat_price", self.flat_price),
            ("peak_price", self.peak_price),
            ("valley_price", self.valley_price),
            ("feed_in_price", self.feed_in_price),
            ("demand_charge_rate", self.demand_charge_rate),
        ):
            if not np.isfinite(value) or value < 0:
                raise ValueError(f"{name} must be a non-negative number")
        if self.mode == "tou":
            used = [False] * 24
            for label, intervals in (("peak", self.peak_hours), ("valley", self.valley_hours)):
                for start, end in intervals:
                    if not (0 <= start < end <= 24):
                        raise ValueError(f"Invalid {label} interval: ({start}, {end})")
                    for h in range(start, end):
                        if used[h]:
                            raise ValueError(f"Overlapping tariff interval at hour {h}")
                        used[h] = True

    def hour_prices(self) -> np.ndarray:
        """Retail price for each hour of day (length 24)."""
        prices = np.full(24, float(self.flat_price))
        if self.mode == "tou":
            for start, end in self.valley_hours:
                prices[start:end] = self.valley_price
            for start, end in self.peak_hours:
                prices[start:end] = self.peak_price
        return prices

    def hour_periods(self) -> np.ndarray:
        """Period code for each hour of day (length 24)."""
        periods = np.full(24, FLAT, dtype=int)
        if self.mode == "tou":
            for start, end in self.valley_hours:
                periods[start:end] = VALLEY
            for start, end in self.peak_hours:
                periods[start:end] = PEAK
        return periods

    def price_profile(self, n_hours: int, start_hour: int = 0) -> np.ndarray:
        hourly = self.hour_prices()
        idx = (np.arange(n_hours) + start_hour) % 24
        return hourly[idx].astype(float)

    def period_profile(self, n_hours: int, start_hour: int = 0) -> np.ndarray:
        hourly = self.hour_periods()
        idx = (np.arange(n_hours) + start_hour) % 24
        return hourly[idx].astype(int)


@dataclass(frozen=True)
class TechParams:
    """PV and battery technical / cost parameters (currency: CNY)."""

    pv_unit_cost: float = 3200.0          # CNY per kW installed
    battery_unit_cost: float = 1000.0     # CNY per kWh initial installed capex (EPC/full-installation demo assumption, NOT cell/pack equipment price)
    performance_ratio: float = 0.82       # system losses excluding temperature effect
    temp_coeff_per_c: float = -0.004      # PV power temperature coefficient, 1/degC
    noct_c: float = 45.0                  # nominal operating cell temperature, degC
    charge_efficiency: float = 0.9219544457292887   # AC-to-battery efficiency; eta_c*eta_d = 0.85 AC round-trip efficiency (NREL ATB 2025)
    discharge_efficiency: float = 0.9219544457292887  # battery-to-AC efficiency; sqrt(0.85) symmetric split of RTE=85%
    max_c_rate: float = 0.5               # charge/discharge power limit / nominal kWh
    soc_min: float = 0.10                 # lower SOC bound (fraction of nominal capacity)
    soc_max: float = 0.95                 # upper SOC bound
    initial_soc: float = 0.50             # SOC at the start of the year
    battery_replacement_year: int = 12    # year of battery replacement, 0 = never
    battery_replacement_cost_ratio: float = 0.50  # replacement cost / initial battery capex
    battery_cycle_life: int = 6000        # equivalent full cycles to end of life, 0 = ignore
    battery_cycle_life_exponent: float = 1.5  # Wöhler exponent in N(DoD) = N_full * (1/DoD)^k
    battery_calendar_life_years: float = 15.0  # calendar life to 80% SOH, 0 = ignore
    om_rate: float = 0.015                # annual O&M as a fraction of initial capex

    def validate(self) -> None:
        non_negative = {
            "pv_unit_cost": self.pv_unit_cost,
            "battery_unit_cost": self.battery_unit_cost,
            "om_rate": self.om_rate,
            "battery_replacement_cost_ratio": self.battery_replacement_cost_ratio,
        }
        for name, value in non_negative.items():
            if not np.isfinite(value) or value < 0:
                raise ValueError(f"{name} must be a non-negative number")
        if not 0 < self.performance_ratio <= 1.2:
            raise ValueError("performance_ratio must be in (0, 1.2]")
        if not 0 < self.charge_efficiency <= 1:
            raise ValueError("charge_efficiency must be in (0, 1]")
        if not 0 < self.discharge_efficiency <= 1:
            raise ValueError("discharge_efficiency must be in (0, 1]")
        if not self.max_c_rate > 0:
            raise ValueError("max_c_rate must be positive")
        if not 0 <= self.soc_min < self.soc_max <= 1:
            raise ValueError("Require 0 <= soc_min < soc_max <= 1")
        if not 0 <= self.initial_soc <= 1:
            raise ValueError("initial_soc must be in [0, 1]")
        if self.battery_replacement_year < 0:
            raise ValueError("battery_replacement_year must be >= 0")
        if self.battery_cycle_life < 0:
            raise ValueError("battery_cycle_life must be >= 0")
        if not self.battery_cycle_life_exponent > 0:
            raise ValueError("battery_cycle_life_exponent must be positive")
        if self.battery_calendar_life_years < 0:
            raise ValueError("battery_calendar_life_years must be >= 0")


@dataclass(frozen=True)
class FinanceParams:
    """Financial assumptions."""

    lifetime_years: int = 25
    discount_rate: float = 0.06
    pv_degradation: float = 0.005       # annual PV output degradation
    battery_degradation: float = 0.02   # annual battery capacity fade (year-by-year check)
    price_escalation: float = 0.0       # annual retail price escalation
    om_escalation: float = 0.02         # annual O&M cost escalation

    def validate(self) -> None:
        if self.lifetime_years < 1:
            raise ValueError("lifetime_years must be >= 1")
        if self.discount_rate <= -1:
            raise ValueError("discount_rate must be > -1")
        if not 0 <= self.pv_degradation < 1:
            raise ValueError("pv_degradation must be in [0, 1)")
        if not 0 <= self.battery_degradation < 1:
            raise ValueError("battery_degradation must be in [0, 1)")
        if self.price_escalation <= -1 or self.om_escalation <= -1:
            raise ValueError("escalation rates must be > -1")


@dataclass
class Scenario:
    """Complete hourly scenario: weather, load, tariff and assumptions."""

    name: str
    ghi_w_m2: np.ndarray
    temp_c: Optional[np.ndarray]
    load_kw: np.ndarray
    tariff: Tariff = field(default_factory=Tariff)
    tech: TechParams = field(default_factory=TechParams)
    finance: FinanceParams = field(default_factory=FinanceParams)
    timestamps: Optional[np.ndarray] = None
    latitude_deg: float = 39.9
    tilt_deg: float = 0.0
    azimuth_deg: float = 0.0
    albedo: float = 0.2
    months: Optional[np.ndarray] = field(init=False, default=None)

    def __post_init__(self) -> None:
        self.ghi_w_m2 = np.asarray(self.ghi_w_m2, dtype=float)
        self.load_kw = np.asarray(self.load_kw, dtype=float)
        if self.temp_c is not None:
            self.temp_c = np.asarray(self.temp_c, dtype=float)
            if len(self.temp_c) != len(self.ghi_w_m2):
                raise ValueError("temp_c length must match ghi_w_m2")
        if len(self.ghi_w_m2) != len(self.load_kw):
            raise ValueError("ghi_w_m2 and load_kw must have the same length")
        if len(self.ghi_w_m2) == 0:
            raise ValueError("Scenario must contain at least one hour")
        if np.any(self.ghi_w_m2 < 0) or np.any(self.load_kw < 0):
            raise ValueError("Irradiance and load must be non-negative")
        if not 0.0 <= self.tilt_deg <= 90.0:
            raise ValueError("tilt_deg must be in [0, 90]")
        if not -180.0 <= self.azimuth_deg <= 180.0:
            raise ValueError("azimuth_deg must be in [-180, 180]")
        if not 0.0 <= self.albedo <= 1.0:
            raise ValueError("albedo must be in [0, 1]")
        self.months = month_index(self.timestamps, len(self.load_kw))
        self.tariff.validate()
        self.tech.validate()
        self.finance.validate()

    @property
    def n_hours(self) -> int:
        return len(self.load_kw)

    @property
    def effective_irradiance(self) -> np.ndarray:
        """Plane-of-array irradiance; equals GHI when tilt_deg == 0."""
        if self.tilt_deg == 0.0:
            return self.ghi_w_m2
        return poa_irradiance(
            self.ghi_w_m2,
            self.timestamps,
            self.latitude_deg,
            self.tilt_deg,
            self.azimuth_deg,
            self.albedo,
        )

    @property
    def price_profile(self) -> np.ndarray:
        return self.tariff.price_profile(self.n_hours)

    @property
    def period_profile(self) -> np.ndarray:
        return self.tariff.period_profile(self.n_hours)


@dataclass
class Summary:
    """Annual energy-balance and cost summary for one candidate design."""

    pv_generation_kwh: float
    load_kwh: float
    pv_to_load_kwh: float
    pv_to_battery_kwh: float
    pv_export_kwh: float
    pv_curtail_kwh: float
    grid_to_load_kwh: float
    grid_to_battery_kwh: float
    battery_to_load_kwh: float
    battery_charge_kwh: float
    battery_discharge_kwh: float
    grid_import_kwh: float
    grid_export_kwh: float
    baseline_cost: float
    optimized_cost: float
    annual_savings: float
    self_consumption_rate: float
    self_sufficiency_rate: float
    battery_cycles: float
    peak_pv_kw: float
    peak_grid_import_kw: float
    stored_energy_start_kwh: float
    stored_energy_end_kwh: float
    baseline_demand_cost: float = 0.0
    optimized_demand_cost: float = 0.0


@dataclass
class DispatchResult:
    summary: Summary
    series: Optional[dict[str, np.ndarray]] = None


@dataclass
class FinanceResult:
    capex: float
    annual_savings: float
    year1_opex: float
    npv: float
    irr: Optional[float]
    lcoe: Optional[float]
    payback_simple: Optional[float]
    payback_discounted: Optional[float]
    discounted_cost: float
    discounted_generation: float
    cashflows: list[dict[str, float]] = field(default_factory=list)
    replacement_year: int = 0
    replacement_cost: float = 0.0


@dataclass
class CandidateResult:
    pv_kw: float
    battery_kwh: float
    npv: float
    irr: Optional[float]
    lcoe: Optional[float]
    payback_simple: Optional[float]
    payback_discounted: Optional[float]
    capex: float
    annual_savings: float
    self_consumption_rate: float
    self_sufficiency_rate: float
    battery_cycles: float
    summary: Summary


@dataclass
class OptimizationResult:
    best: CandidateResult
    candidates: list[CandidateResult]
    pv_grid: list[float]
    battery_grid: list[float]
    npv_matrix: list[list[float]]  # [battery_index][pv_index]


@dataclass
class SensitivityRow:
    parameter: str
    change: float
    npv: float
    delta_npv: float
    irr: Optional[float]
    lcoe: Optional[float]
    payback_simple: Optional[float]


@dataclass
class JointLPResult:
    """Continuous capacity + perfect-foresight dispatch LP (upper bound)."""

    pv_kw: float
    battery_kwh: float
    summary: Summary
    finance: FinanceResult
    dispatch: DispatchResult
    status: str = "optimal"
    solver: str = "lp"
    pv_step_kw: Optional[float] = None
    battery_step_kwh: Optional[float] = None
    solve_seconds: float = 0.0


@dataclass
class YearByYearResult:
    """Year-by-year degradation simulation check for a chosen design."""

    npv: float
    annual_savings: list[float]
    cashflows: list[dict[str, float]]
    replacement_year: int
    replacement_cost: float


@dataclass
class AnalysisResult:
    best: CandidateResult
    finance: FinanceResult
    dispatch: DispatchResult
    optimization: OptimizationResult
    sensitivity: list[SensitivityRow]
    strategy: str
    pv_yield: np.ndarray
    price: np.ndarray
    lp_dispatch: Optional[DispatchResult] = None
    lp_finance: Optional[FinanceResult] = None
    joint_lp: Optional[JointLPResult] = None
    year_by_year: Optional[YearByYearResult] = None
    milp_sizing: Optional["MILPSizingResult"] = None
    full_year_milp: Optional[JointLPResult] = None
    battery_health: Optional["BatteryHealthResult"] = None
    robust_sizing: Optional["RobustSizingResult"] = None
    mpc_dispatch: Optional[DispatchResult] = None
    mpc_finance: Optional[FinanceResult] = None


def parse_hour_ranges(text: str) -> Tuple[Tuple[int, int], ...]:
    """Parse hour ranges such as ``'10-12, 18-21'`` into ``((10, 12), (18, 21))``.

    Empty input returns an empty tuple.  Full-width commas, Chinese semicolons
    and dash variants (``– — ~ ～ 至``) are normalised.
    """
    if text is None:
        return ()
    normalized = text.strip()
    if not normalized:
        return ()
    for comma in ("，", ";", "；"):
        normalized = normalized.replace(comma, ",")
    for dash in ("–", "—", "~", "～", "至"):
        normalized = normalized.replace(dash, "-")
    ranges: list[Tuple[int, int]] = []
    for part in normalized.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" not in part:
            raise ValueError(f"无效时段 {part!r}，应为 起-止 形式，如 10-12")
        start_text, end_text = part.split("-", 1)
        try:
            start, end = int(start_text.strip()), int(end_text.strip())
        except ValueError as exc:
            raise ValueError(f"无效时段 {part!r}，起止应为整数") from exc
        if not (0 <= start < end <= 24):
            raise ValueError(f"无效时段 {part!r}，需满足 0 <= 起 < 止 <= 24")
        ranges.append((start, end))
    return tuple(ranges)
