"""Synthetic household consumption profile.

Double-peaked daily load curve typical for residential users: a constant
baseline plus Gaussian-shaped morning and evening peaks, with per-step noise.
A per-household ``scale`` factor differentiates small and large households.

Defaults are calibrated to an average Turkish home: ~200 kWh/month, i.e.
~6.6 kWh/day (base 2.9 + morning 1.1 + evening 2.6 kWh).

Behavior types (``ConsumptionBehavior`` in ``microgrid.config``) reshape this
curve with two optional, deterministic terms, both off by default:

- a window that multiplies the household load between two hours (it may
  wrap past midnight, e.g. 22-06 for a night shift worker);
- an extra Gaussian peak added on top, not scaled with the household (an
  electric car charger draws the same power in a small or a large home).
  Its distance to the peak hour wraps around midnight.

``energy_at`` draws exactly one noise sample per call, whatever the type: the
profiles share ``model.rng``, so an extra or a missing draw would shift every
later household's values and break same-seed reproducibility.
"""

from __future__ import annotations

import math

import numpy as np


MORNING_PEAK_KW = 0.3
EVENING_PEAK_KW = 0.52


def _gaussian(hour: float, mean_hour: float, sigma_hours: float) -> float:
    return math.exp(-((hour - mean_hour) ** 2) / (2 * sigma_hours**2))


def _in_window(hour: float, start: float, end: float) -> bool:
    if start == end:
        return False
    if start < end:
        return start <= hour < end
    return hour >= start or hour < end  # wraps past midnight


class ConsumptionProfile:
    def __init__(
        self,
        *,
        step_hours: float,
        steps_per_day: int,
        rng: np.random.Generator,
        base_kw: float = 0.12,
        morning_peak_kw: float = MORNING_PEAK_KW,
        morning_peak_hour: float = 7.5,
        evening_peak_kw: float = EVENING_PEAK_KW,
        evening_peak_hour: float = 20.0,
        scale: float = 1.0,
        noise_sigma_kw: float = 0.02,
        window_start_hour: float = 0.0,
        window_end_hour: float = 0.0,
        window_factor: float = 1.0,
        extra_peak_kw: float = 0.0,
        extra_peak_hour: float = 0.0,
        extra_peak_sigma_hours: float = 1.0,
    ) -> None:
        if scale <= 0:
            raise ValueError("scale must be positive")
        for hour in (window_start_hour, window_end_hour, extra_peak_hour):
            if not 0 <= hour < 24:
                raise ValueError("window and peak hours must lie in [0, 24)")
        if window_factor < 0 or extra_peak_kw < 0:
            raise ValueError("window_factor and extra_peak_kw must be non-negative")
        if extra_peak_sigma_hours <= 0:
            raise ValueError("extra_peak_sigma_hours must be positive")

        self.step_hours = step_hours
        self.steps_per_day = steps_per_day
        self.base_kw = base_kw
        self.morning_peak_kw = morning_peak_kw
        self.morning_peak_hour = morning_peak_hour
        self.evening_peak_kw = evening_peak_kw
        self.evening_peak_hour = evening_peak_hour
        self.scale = scale
        self.noise_sigma_kw = noise_sigma_kw
        self.window_start_hour = window_start_hour
        self.window_end_hour = window_end_hour
        self.window_factor = window_factor
        self.extra_peak_kw = extra_peak_kw
        self.extra_peak_hour = extra_peak_hour
        self.extra_peak_sigma_hours = extra_peak_sigma_hours
        self._rng = rng

    def energy_at(self, step: int) -> float:
        """Household energy demand (kWh) during the given simulation step."""
        hour = (step % self.steps_per_day) * self.step_hours
        load_kw = (
            self.base_kw
            + self.morning_peak_kw * _gaussian(hour, self.morning_peak_hour, 1.5)
            + self.evening_peak_kw * _gaussian(hour, self.evening_peak_hour, 2.0)
        ) * self.scale
        if _in_window(hour, self.window_start_hour, self.window_end_hour):
            load_kw *= self.window_factor
        if self.extra_peak_kw > 0:
            distance = abs(hour - self.extra_peak_hour)
            distance = min(distance, 24.0 - distance)
            load_kw += self.extra_peak_kw * _gaussian(distance, 0.0, self.extra_peak_sigma_hours)
        if self.noise_sigma_kw > 0:
            load_kw = max(0.0, load_kw + float(self._rng.normal(0, self.noise_sigma_kw)))
        return load_kw * self.step_hours
