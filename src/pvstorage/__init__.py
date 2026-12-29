"""PV + storage capacity sizing and NPV evaluation platform."""
from .battery_health import BatteryHealthResult, assess_battery_health, rainflow_count
from .degradation import evaluate_year_by_year
from .export import build_excel_bytes, build_markdown_report
from .finance import evaluate_finance
from .joint_lp import optimize_joint_lp
from .lp_dispatch import simulate_lp
from .milp_sizing import MILPSizingResult, cluster_typical_days, optimize_milp_sizing
from .mpc_dispatch import simulate_mpc
from .models import (
    AnalysisResult,
    CandidateResult,
    DispatchResult,
    FinanceParams,
    FinanceResult,
    JointLPResult,
    OptimizationResult,
    Scenario,
    SensitivityRow,
    Summary,
    Tariff,
    TechParams,
    YearByYearResult,
    parse_hour_ranges,
)
from .optimize import (
    build_grid,
    evaluate_candidate,
    optimize,
    run_analysis,
    sensitivity_analysis,
)
from .robust_sizing import (
    RobustCandidate,
    RobustSizingResult,
    run_full_grid_robust_sizing,
    run_robust_sizing,
)
from .profiles import (
    CITIES,
    DATA_DIR,
    LOAD_KINDS,
    load_scenario,
    load_solar_csv,
    parse_load_csv_bytes,
    synthesize_load,
)
from .simulate import pv_yield_profile, simulate
from .solar import optimal_tilt, poa_irradiance
from .uncertainty import MonteCarloResult, run_monte_carlo

__version__ = "0.1.0"

__all__ = [
    "AnalysisResult",
    "BatteryHealthResult",
    "CITIES",
    "CandidateResult",
    "DATA_DIR",
    "DispatchResult",
    "FinanceParams",
    "FinanceResult",
    "JointLPResult",
    "LOAD_KINDS",
    "MILPSizingResult",
    "MonteCarloResult",
    "OptimizationResult",
    "RobustCandidate",
    "RobustSizingResult",
    "Scenario",
    "SensitivityRow",
    "Summary",
    "Tariff",
    "TechParams",
    "assess_battery_health",
    "build_excel_bytes",
    "build_grid",
    "build_markdown_report",
    "cluster_typical_days",
    "YearByYearResult",
    "evaluate_candidate",
    "evaluate_finance",
    "evaluate_year_by_year",
    "load_scenario",
    "load_solar_csv",
    "optimal_tilt",
    "optimize",
    "optimize_joint_lp",
    "optimize_milp_sizing",
    "parse_hour_ranges",
    "parse_load_csv_bytes",
    "poa_irradiance",
    "pv_yield_profile",
    "rainflow_count",
    "run_analysis",
    "run_full_grid_robust_sizing",
    "run_monte_carlo",
    "run_robust_sizing",
    "sensitivity_analysis",
    "simulate",
    "simulate_lp",
    "simulate_mpc",
    "synthesize_load",
]

from .public_benchmarks import (  # noqa: E402,F401
    RTE_CENTER,
    tech_at_rte,
    evaluate_rte_sensitivity,
    evaluate_capex_anchors,
    evaluate_life_augmentation,
)
