import math

import numpy as np
import pytest

from microgrid.config import CONSUMPTION_TYPES, BehaviorConfig
from microgrid.profiles.consumption import (
    EPIAS_ISTANBUL_HOURLY_SHARE,
    EVENING_PEAK_KW,
    MORNING_PEAK_KW,
    ConsumptionProfile,
)
from microgrid.profiles.solar import SolarProfile

STEP_HOURS = 0.25
STEPS_PER_DAY = 96


def make_solar(rng, **overrides) -> SolarProfile:
    params = dict(
        peak_kw=5.0,
        step_hours=STEP_HOURS,
        steps_per_day=STEPS_PER_DAY,
        rng=rng,
        cloud_sigma=0.0,  # deterministic clear-sky unless a test opts in
    )
    params.update(overrides)
    return SolarProfile(**params)


def make_consumption(rng, **overrides) -> ConsumptionProfile:
    params = dict(
        step_hours=STEP_HOURS,
        steps_per_day=STEPS_PER_DAY,
        rng=rng,
        noise_sigma_kw=0.0,
    )
    params.update(overrides)
    return ConsumptionProfile(**params)


def test_solar_zero_at_night(rng):
    solar = make_solar(rng)
    midnight, three_am, ten_pm = 0, 12, 88
    for step in (midnight, three_am, ten_pm):
        assert solar.energy_at(step) == 0.0


def test_solar_positive_at_noon(rng):
    solar = make_solar(rng)
    noon = 48
    assert solar.energy_at(noon) > 0.0


def test_solar_peaks_at_solar_noon(rng):
    solar = make_solar(rng)
    energies = [solar.energy_at(step) for step in range(STEPS_PER_DAY)]
    # Sunrise 6h, sunset 20h -> solar noon at 13h = step 52
    assert energies.index(max(energies)) == 52
    # Clear-sky peak: 5 kW * 0.25 h = 1.25 kWh
    assert max(energies) == pytest.approx(5.0 * STEP_HOURS)


def test_solar_repeats_daily(rng):
    solar = make_solar(rng)
    for step in range(STEPS_PER_DAY):
        assert solar.energy_at(step) == pytest.approx(
            solar.energy_at(step + STEPS_PER_DAY)
        )


def test_solar_cloud_noise_reduces_output():
    rng = np.random.default_rng(1)
    cloudy = make_solar(rng, cloud_sigma=0.15)
    clear = make_solar(np.random.default_rng(1))
    noon = 48
    assert 0.0 < cloudy.energy_at(noon) <= clear.energy_at(noon)


def test_solar_same_seed_same_series():
    solar_a = make_solar(np.random.default_rng(7), cloud_sigma=0.2)
    solar_b = make_solar(np.random.default_rng(7), cloud_sigma=0.2)
    series_a = [solar_a.energy_at(s) for s in range(STEPS_PER_DAY)]
    series_b = [solar_b.energy_at(s) for s in range(STEPS_PER_DAY)]
    assert series_a == pytest.approx(series_b)


def test_consumption_always_positive(rng):
    profile = make_consumption(rng)
    for step in range(STEPS_PER_DAY):
        assert profile.energy_at(step) > 0.0


def test_consumption_daily_total_matches_turkish_average(rng):
    """Default household uses ~200 kWh/month, i.e. ~6.6 kWh per day."""
    profile = make_consumption(rng)
    daily_kwh = sum(profile.energy_at(s) for s in range(STEPS_PER_DAY))
    assert daily_kwh == pytest.approx(6.6, abs=0.3)


def test_consumption_evening_peak_dominates(rng):
    profile = make_consumption(rng)
    evening = profile.energy_at(80)  # 20:00
    night = profile.energy_at(12)  # 03:00
    assert evening > night


def test_consumption_scale(rng):
    small = make_consumption(rng, scale=0.7)
    large = make_consumption(rng, scale=1.3)
    step = 80
    assert large.energy_at(step) > small.energy_at(step)


def daily_kwh(profile, day: int) -> float:
    start = day * STEPS_PER_DAY
    return sum(profile.energy_at(s) for s in range(start, start + STEPS_PER_DAY))


def test_seasonal_solar_winter_below_summer(rng):
    summer = make_solar(rng, start_day_of_year=172)  # 21 June
    winter = make_solar(rng, start_day_of_year=355)  # 21 December
    assert daily_kwh(winter, 0) < 0.4 * daily_kwh(summer, 0)


def test_seasonal_solar_matches_monthly_table(rng):
    """Without clouds the daily yield follows the Istanbul table."""
    from microgrid.profiles.solar import ISTANBUL_KWH_PER_KWP_DAY

    july = make_solar(rng, peak_kw=1.0, start_day_of_year=196)
    assert daily_kwh(july, 0) == pytest.approx(ISTANBUL_KWH_PER_KWP_DAY[6], rel=0.02)


@pytest.mark.parametrize("sigma", [0.05, 0.15, 0.3])
def test_mean_cloud_factor_is_the_clipped_normal_mean(sigma):
    """The closed form matches a large sample of the factor the profile draws."""
    from microgrid.profiles.solar import mean_cloud_factor

    sample = np.clip(np.random.default_rng(0).normal(0.9, sigma, 2_000_000), 0.2, 1.0)
    assert mean_cloud_factor(sigma) == pytest.approx(sample.mean(), abs=5e-4)


def test_seasonal_solar_days_get_shorter_after_solstice(rng):
    solar = make_solar(rng, start_day_of_year=172)
    first_light = lambda day: next(
        s for s in range(day * STEPS_PER_DAY, (day + 1) * STEPS_PER_DAY)
        if solar.energy_at(s) > 0
    ) % STEPS_PER_DAY
    assert first_light(120) > first_light(0)  # October sunrise is later


def test_day_length_istanbul():
    from microgrid.profiles.solar import day_length_hours

    assert day_length_hours(172) == pytest.approx(15.0, abs=0.3)
    assert day_length_hours(355) == pytest.approx(9.1, abs=0.3)


def test_invalid_params_rejected(rng):
    with pytest.raises(ValueError):
        make_solar(rng, peak_kw=-1.0)
    with pytest.raises(ValueError):
        make_solar(rng, sunrise_hour=21.0, sunset_hour=6.0)
    with pytest.raises(ValueError):
        make_solar(rng, start_day_of_year=0)
    with pytest.raises(ValueError):
        make_consumption(rng, scale=0.0)


# --- Consumption behavior types -------------------------------------------


def typed_consumption(rng, name: str, **overrides) -> ConsumptionProfile:
    """Profile of one consumption type, mapped as MicrogridModel maps it."""
    b = BehaviorConfig().consumption_types[name]
    params = dict(
        scale=b.scale,
        morning_peak_kw=MORNING_PEAK_KW * b.morning_peak_factor,
        evening_peak_kw=EVENING_PEAK_KW * b.evening_peak_factor,
        window_start_hour=b.window_start_hour,
        window_end_hour=b.window_end_hour,
        window_factor=b.window_factor,
        extra_peak_kw=b.extra_peak_kw,
        extra_peak_hour=b.extra_peak_hour,
        extra_peak_sigma_hours=b.extra_peak_sigma_hours,
    )
    params.update(overrides)
    return make_consumption(rng, **params)


def series(profile) -> list[float]:
    return [profile.energy_at(s) for s in range(STEPS_PER_DAY)]


def hours() -> list[float]:
    return [s * STEP_HOURS for s in range(STEPS_PER_DAY)]


def window_sum(values, start: float, end: float) -> float:
    inside = (lambda h: h >= start or h < end) if start > end else (lambda h: start <= h < end)
    return sum(v for v, h in zip(values, hours()) if inside(h))


def test_standard_type_is_the_default_profile_bit_for_bit():
    """Noise on: the standard type also draws the same noise samples."""
    default = make_consumption(np.random.default_rng(5), noise_sigma_kw=0.02, scale=1.1)
    standard = typed_consumption(
        np.random.default_rng(5), "standard", noise_sigma_kw=0.02, scale=1.1
    )
    assert series(standard) == series(default)


def test_window_multiplies_the_load_and_wraps_past_midnight(rng):
    plain = series(make_consumption(rng, morning_peak_kw=0.0))
    night = series(
        make_consumption(
            rng, morning_peak_kw=0.0, window_start_hour=22.0, window_end_hour=6.0, window_factor=1.75
        )
    )
    for h, p, n in zip(hours(), plain, night):
        in_window = h >= 22.0 or h < 6.0
        assert n == pytest.approx(1.75 * p if in_window else p, rel=1e-12), h
    assert window_sum(night, 22, 6) == pytest.approx(1.75 * window_sum(plain, 22, 6))


def test_night_shift_loads_the_night_and_skips_the_morning_peak(rng):
    standard = series(make_consumption(rng))
    no_morning = series(make_consumption(rng, morning_peak_kw=0.0))
    night = series(typed_consumption(rng, "night_shift"))
    # Exactly 1.75x a home without the morning peak. Against the standard
    # home it is less (~1.57x): the 07:30 peak (sigma 1.5 h) still loads
    # 04:00-06:00, and the night shift worker drops it.
    assert window_sum(night, 22, 6) == pytest.approx(1.75 * window_sum(no_morning, 22, 6))
    assert window_sum(night, 22, 6) > 1.5 * window_sum(standard, 22, 6)
    assert night[30] < standard[30]  # 07:30, asleep


def test_home_office_raises_the_office_hours_load(rng):
    standard = series(make_consumption(rng))
    office = series(typed_consumption(rng, "home_office"))
    assert window_sum(office, 9, 17) == pytest.approx(1.5 * window_sum(standard, 9, 17))
    assert window_sum(office, 17, 9) == pytest.approx(window_sum(standard, 17, 9))


def test_ev_owner_adds_the_charging_peak(rng):
    standard = sum(series(make_consumption(rng)))
    ev = sum(series(typed_consumption(rng, "ev_owner")))
    # Integral of 1.5 kW x Gaussian(sigma 1 h) over the day: 1.5 x sqrt(2 pi).
    assert ev - standard == pytest.approx(1.5 * math.sqrt(2 * math.pi), rel=1e-3)
    assert series(typed_consumption(rng, "ev_owner"))[86] > series(make_consumption(rng))[86]


def test_low_usage_is_below_standard(rng):
    standard = sum(series(make_consumption(rng)))
    low = sum(series(typed_consumption(rng, "low_usage")))
    assert low < 0.6 * standard


class CountingRng:
    """Counts normal() draws; returns 0 so values stay deterministic."""

    def __init__(self) -> None:
        self.draws = 0

    def normal(self, loc, scale):
        self.draws += 1
        return 0.0


@pytest.mark.parametrize("name", CONSUMPTION_TYPES)
def test_every_type_draws_one_noise_sample_per_call(name):
    counter = CountingRng()
    profile = typed_consumption(counter, name, noise_sigma_kw=0.02)
    for step in range(2 * STEPS_PER_DAY):
        profile.energy_at(step)
    assert counter.draws == 2 * STEPS_PER_DAY


def test_invalid_behavior_params_rejected(rng):
    with pytest.raises(ValueError):
        make_consumption(rng, window_start_hour=24.0)
    with pytest.raises(ValueError):
        make_consumption(rng, extra_peak_hour=-1.0)
    with pytest.raises(ValueError):
        make_consumption(rng, window_factor=-0.5)
    with pytest.raises(ValueError):
        make_consumption(rng, extra_peak_kw=-1.0)
    with pytest.raises(ValueError):
        make_consumption(rng, extra_peak_sigma_hours=0.0)


def test_epias_table_has_a_day_of_shares_per_month():
    """Twelve months of 24 positive hourly shares, each month summing to 1
    up to the six-decimal rounding; flat, as an aggregate of many homes is."""
    table = np.array(EPIAS_ISTANBUL_HOURLY_SHARE)
    assert table.shape == (12, 24)
    assert (table > 0).all()
    assert np.abs(table.sum(axis=1) - 1).max() < 5e-6
    assert table.max() / table.min() < 2.5
