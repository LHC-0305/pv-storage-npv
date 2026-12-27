import numpy as np
import pytest

from pvstorage import DATA_DIR, Scenario, Tariff, load_scenario, load_solar_csv, synthesize_load


def test_nasa_power_csv_has_one_year_of_plausible_data():
    data = load_solar_csv(DATA_DIR / "beijing_2023_hourly.csv")
    assert len(data["ghi_w_m2"]) == 8760
    assert data["temp_c"] is not None and len(data["temp_c"]) == 8760
    assert np.all(data["ghi_w_m2"] >= 0)
    annual_ghi = data["ghi_w_m2"].sum() / 1000.0
    assert 1400.0 <= annual_ghi <= 1600.0
    assert -30.0 <= data["temp_c"].min() and data["temp_c"].max() <= 45.0
    # Night-time irradiance is zero and midday irradiance is positive.
    assert data["ghi_w_m2"][0] == 0.0
    assert data["ghi_w_m2"][12] > 0.0


def test_synthesize_load_is_deterministic_and_bounded():
    a = synthesize_load("commercial", n_hours=8760, peak_kw=800.0, seed=42)
    b = synthesize_load("commercial", n_hours=8760, peak_kw=800.0, seed=42)
    c = synthesize_load("residential", n_hours=8760, peak_kw=800.0, seed=42)
    assert len(a) == 8760
    assert a.max() == pytest.approx(800.0)
    assert a.min() >= 0.0
    assert np.allclose(a, b)
    assert not np.allclose(a, c)
    with pytest.raises(ValueError):
        synthesize_load("unknown")


def test_default_scenario_shapes_and_tariff_profile():
    scenario = load_scenario()
    assert scenario.n_hours == 8760
    assert len(scenario.timestamps) == 8760
    assert scenario.load_kw.max() == pytest.approx(800.0)

    price = scenario.price_profile
    periods = scenario.period_profile
    assert len(price) == 8760 and len(periods) == 8760
    day_price = price[:24]
    assert np.sum(day_price == 0.30) == 8   # 23:00-24:00 and 00:00-07:00
    assert np.sum(day_price == 1.05) == 5   # 10:00-12:00 and 18:00-21:00
    assert np.sum(day_price == 0.65) == 11
    assert day_price[11] == 1.05 and day_price[19] == 1.05
    assert day_price[2] == 0.30 and day_price[23] == 0.30
    assert day_price[8] == 0.65


def test_flat_tariff_profile():
    tariff = Tariff(mode="flat", flat_price=0.6)
    assert np.allclose(tariff.price_profile(48), 0.6)
    assert np.all(tariff.period_profile(48) == 1)


def test_tariff_validation():
    with pytest.raises(ValueError):
        Tariff(peak_hours=((9, 13), (12, 15))).validate()
    with pytest.raises(ValueError):
        Tariff(peak_hours=((20, 25),)).validate()
    with pytest.raises(ValueError):
        Tariff(mode="dynamic").validate()
    with pytest.raises(ValueError):
        Tariff(flat_price=-0.1).validate()


def test_scenario_length_validation():
    with pytest.raises(ValueError):
        Scenario("bad", np.zeros(24), None, np.zeros(48))
    scenario = load_scenario()
    with pytest.raises(ValueError):
        load_scenario(load_kw=np.zeros(24))
