import numpy as np
import pytest

from pvstorage import (
    Scenario,
    Tariff,
    TechParams,
    load_scenario,
    pv_yield_profile,
    run_monte_carlo,
)
from pvstorage.solar import optimal_tilt, poa_irradiance


def test_poa_identity_at_zero_tilt_and_night_zero():
    data = load_scenario()
    ghi = data.ghi_w_m2
    poa0 = poa_irradiance(ghi, data.timestamps, 39.9, tilt_deg=0.0)
    assert np.array_equal(poa0, ghi)
    poa30 = poa_irradiance(ghi, data.timestamps, 39.9, tilt_deg=30.0)
    assert len(poa30) == len(ghi)
    assert np.all(poa30 >= 0)
    night = ghi <= 0
    assert np.allclose(poa30[night], 0.0)


def test_optimal_tilt_increases_annual_poa_for_beijing():
    data = load_scenario()
    result = optimal_tilt(data.ghi_w_m2, data.timestamps, data.latitude_deg)
    assert 20.0 <= result["best_tilt_deg"] <= 50.0
    assert result["gain_pct"] > 5.0
    assert result["annual_poa_kwh_m2"] >= result["horizontal_kwh_m2"]
    scan = result["scan"]
    assert len(scan) == 13
    best_from_scan = max(scan, key=lambda r: r["poa_kwh_m2"])
    assert best_from_scan["tilt_deg"] == result["best_tilt_deg"]


def test_tilted_scenario_increases_pv_yield():
    base = load_scenario()
    tilted = load_scenario(tilt_deg=30.0)
    y0 = pv_yield_profile(base.effective_irradiance, base.temp_c, base.tech)
    y30 = pv_yield_profile(tilted.effective_irradiance, tilted.temp_c, tilted.tech)
    assert y30.sum() > y0.sum() * 1.05
    with pytest.raises(ValueError):
        Scenario("bad", base.ghi_w_m2[:24], None, base.load_kw[:24], tilt_deg=95.0)


def _small_scenario():
    n = 48
    ghi = np.tile(
        np.array([0, 0, 0, 0, 0, 0, 50, 200, 450, 700, 850, 900,
                  850, 700, 450, 200, 50, 0, 0, 0, 0, 0, 0, 0], dtype=float), 2)
    load = np.full(n, 80.0)
    return Scenario("mc-test", ghi, np.full(n, 20.0), load, tariff=Tariff(),
                    tech=TechParams(battery_replacement_year=0, battery_cycle_life=0))


def test_monte_carlo_deterministic_and_zero_sigma_matches_base():
    scenario = _small_scenario()
    zero = run_monte_carlo(
        scenario, 40.0, 100.0, n_samples=10,
        price_sigma=0.0, pv_cost_sigma=0.0, battery_cost_sigma=0.0,
        irradiance_sigma=0.0, seed=7,
    )
    assert zero.n_samples == 10
    assert np.allclose(zero.npvs, zero.base_npv)
    assert zero.p5 == pytest.approx(zero.base_npv)
    assert zero.prob_npv_positive == (1.0 if zero.base_npv > 0 else 0.0)

    a = run_monte_carlo(scenario, 40.0, 100.0, n_samples=20, seed=11)
    b = run_monte_carlo(scenario, 40.0, 100.0, n_samples=20, seed=11)
    c = run_monte_carlo(scenario, 40.0, 100.0, n_samples=20, seed=12)
    assert np.allclose(a.npvs, b.npvs)
    assert not np.allclose(a.npvs, c.npvs)
    assert a.p5 <= a.p50 <= a.p95
    assert 0.0 <= a.prob_npv_positive <= 1.0
    assert a.mean == pytest.approx(float(np.mean(a.npvs)))
    assert a.std == pytest.approx(float(np.std(a.npvs)))


def test_monte_carlo_validation():
    scenario = _small_scenario()
    with pytest.raises(ValueError):
        run_monte_carlo(scenario, 40.0, 100.0, n_samples=0)
    with pytest.raises(ValueError):
        run_monte_carlo(scenario, 40.0, 100.0, n_samples=5, price_sigma=-0.1)
