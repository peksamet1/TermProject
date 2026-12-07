"""Central configuration for the microgrid simulation.

All tunable parameters live here so scenario changes never require touching
agent or model code. Unit conventions:
- Energy: kWh per simulation step
- Power:  kW (converted to kWh/step via ``step_hours``)
- SoC:    fraction in [0, 1]
- Prices: TL/kWh
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field


@dataclass
class BatteryConfig:
    capacity_kwh: float = 10.0
    max_charge_kw: float = 5.0
    max_discharge_kw: float = 5.0
    round_trip_efficiency: float = 0.90
    soc_min: float = 0.10
    soc_max: float = 0.95
    initial_soc: float = 0.50
    # Capacity fade per equivalent full cycle, as a fraction of the nominal
    # capacity (one full cycle = 2 x nominal capacity of throughput).
    # Assumption: ~20% fade after ~4,000 cycles, typical of home Li-ion (LFP)
    # storage warranties -> 0.2 / 4000 = 5e-5. 0 disables degradation.
    fade_per_cycle: float = 5e-5


@dataclass
class TariffConfig:
    """Turkish two-tier tariff: the feed-in rate paid for surplus sold to the
    macro-grid is far below the retail rate paid when buying from it. Any local
    P2P trade priced inside this band benefits both sides.

    Retail (Kalibrasyon Planı, Aşama 5): single-time residential tariff from
    4 April 2026 (EPDK decision 14461), taxes included, low tier (up to
    8 kWh a day, which the average home stays under): 3.24 TL/kWh, as given
    by retail-price sites; EPDK's own page was not found. The upper tier
    (~4.86) is not modelled. Feed-in: no 2026 source states what a home is
    paid for its surplus; 1.20 is the earlier assumption, kept, and the
    analysis also runs 0.494 (the low tier's active energy price, one
    source's reading). Netting is monthly for homes in Turkey; the model
    settles every step (a stated limit)."""

    feed_in_tl_per_kwh: float = 1.20
    retail_tl_per_kwh: float = 3.24


@dataclass
class SimulationConfig:
    steps_per_day: int = 96  # 15-minute resolution (smart meter standard)
    num_days: int = 3
    num_prosumers: int = 6
    num_consumers: int = 4
    pv_peak_kw: float = 5.0
    # Day of year the simulation starts on (172 = 21 June). Drives the
    # seasonal PV curve of the synthetic profiles.
    start_day_of_year: int = 172
    # Where household PV/load comes from:
    # "synthetic" = built-in generators; "csv" = file in the common format
    # (timestamp, household_id, pv_kw, load_kw), see microgrid.profiles.timeseries.
    profile_source: str = "synthetic"
    profile_csv_path: str | None = None
    profile_start: str | None = None  # e.g. "2024-01-15": skip earlier CSV rows
    # "cda" = Continuous Double Auction (default); "logging" = no-P2P baseline
    market_backend: str = "cda"
    battery: BatteryConfig = field(default_factory=BatteryConfig)
    tariff: TariffConfig = field(default_factory=TariffConfig)
    seed: int = 42
    # CommConfig is defined at the end of this module, hence the lambda.
    comm: CommConfig = field(default_factory=lambda: CommConfig())
    # Off by default (both shares 0): every household is "standard".
    behavior: BehaviorConfig = field(default_factory=lambda: BehaviorConfig())
    # How the synthetic homes differ from the measured mean curve.
    home_spread: HomeSpreadConfig = field(default_factory=lambda: HomeSpreadConfig())

    @property
    def step_hours(self) -> float:
        return 24.0 / self.steps_per_day

    @property
    def total_steps(self) -> int:
        return self.steps_per_day * self.num_days


# Appended at the end of the file on purpose: Phase 2 edits this module in
# parallel, and end-of-file additions keep merge conflicts to a minimum.
@dataclass
class CommConfig:
    """ZeroMQ communication layer settings (Phase 3, Architecture 4.3)."""

    # "tcp" (default) or "inproc"; inproc is the fallback when the OS file
    # descriptor limit is too small for a full tcp mesh. Only the address changes.
    transport: str = "tcp"
    bind_host: str = "127.0.0.1"  # local sockets only (Architecture 3)
    handshake_interval_ms: int = 10
    handshake_timeout_s: float = 5.0
    step_timeout_s: float = 2.0
    request_timeout_s: float = 1.0
    poll_interval_ms: int = 5
    # PUB silently drops messages once SNDHWM is reached (zmq default: 1000).
    # Large but finite: an unlimited HWM (0) lets queues grow without bound.
    sndhwm: int = 100_000
    rcvhwm: int = 100_000
    io_threads: int = 1
    # Raise RLIMIT_NOFILE before building the mesh; skipped with a warning on
    # platforms without the ``resource`` module (Windows).
    raise_fd_limit: bool = True


# --- Behavior diversity (Phase 2 extension) --------------------------------
# Every number below is an assumption, not a measured value; the README's
# assumptions table lists them. Appended at the end for the same reason as
# CommConfig above.

STANDARD = "standard"
CONSUMPTION_TYPES = (STANDARD, "night_shift", "home_office", "ev_owner", "low_usage")
TRADING_TYPES = (
    STANDARD, "opportunist", "cheap_seller", "eager_buyer", "bargain_buyer", "night_seller",
)  # fmt: skip
# Trading types a household can only take with PV (it must have something to
# sell) or with PV and a battery (it sells from storage). The rest fit anyone.
SELLER_TRADING_TYPES = ("opportunist", "cheap_seller")
BATTERY_TRADING_TYPES = ("night_seller",)


def in_window(hour: float, start: float, end: float) -> bool:
    """Whether ``hour`` falls in [start, end). ``start > end`` wraps past
    midnight; ``start == end`` is no window at all."""
    if start == end:
        return False
    if start < end:
        return start <= hour < end
    return hour >= start or hour < end


def _check_window(start: float, end: float, name: str) -> None:
    for hour in (start, end):
        if not math.isfinite(hour) or not 0 <= hour < 24:
            raise ValueError(f"{name}: window hours must lie in [0, 24)")


def _check_fraction(value: float, name: str) -> None:
    if not math.isfinite(value) or not 0 <= value <= 1:
        raise ValueError(f"{name} must lie in [0, 1]")


@dataclass
class ConsumptionBehavior:
    """How one consumption type reshapes the synthetic load curve.

    The defaults leave ``ConsumptionProfile`` unchanged. ``scale`` multiplies
    the per-home scale draw and ``shift_hours`` adds to the per-home shift
    instead of replacing them, so the draw order stays the same. A window
    with ``start > end`` wraps past midnight; ``start == end`` means no window.
    """

    scale: float = 1.0
    shift_hours: float = 0.0
    window_start_hour: float = 0.0
    window_end_hour: float = 0.0
    window_factor: float = 1.0
    extra_peak_kw: float = 0.0
    extra_peak_hour: float = 0.0
    extra_peak_sigma_hours: float = 1.0

    def validate(self, name: str) -> None:
        if not math.isfinite(self.scale) or self.scale <= 0:
            raise ValueError(f"{name}: scale must be positive")
        if not math.isfinite(self.shift_hours) or not -24 < self.shift_hours < 24:
            raise ValueError(f"{name}: shift_hours must lie in (-24, 24)")
        for label in ("window_factor", "extra_peak_kw"):
            value = getattr(self, label)
            if not math.isfinite(value) or value < 0:
                raise ValueError(f"{name}: {label} must be non-negative")
        _check_window(self.window_start_hour, self.window_end_hour, name)
        _check_window(self.extra_peak_hour, self.extra_peak_hour, name)
        if not math.isfinite(self.extra_peak_sigma_hours) or self.extra_peak_sigma_hours <= 0:
            raise ValueError(f"{name}: extra_peak_sigma_hours must be positive")


@dataclass
class TradingBehavior:
    """How one trading type prices its orders (``TradingStrategy``).

    ``soc_pricing`` False keeps the margin fixed whatever the battery holds.
    The window fields are read only by ``night_seller``: inside the window it
    sells from storage at ``window_sell_margin`` and keeps ``reserve_soc``.
    """

    sell_margin: float = 0.25
    buy_margin: float = 0.25
    soc_pricing: bool = True
    window_start_hour: float = 0.0
    window_end_hour: float = 0.0
    window_sell_margin: float = 0.25
    reserve_soc: float = 0.0

    def validate(self, name: str) -> None:
        _check_fraction(self.sell_margin, f"{name}: sell_margin")
        _check_fraction(self.buy_margin, f"{name}: buy_margin")
        _check_fraction(self.window_sell_margin, f"{name}: window_sell_margin")
        _check_fraction(self.reserve_soc, f"{name}: reserve_soc")
        _check_window(self.window_start_hour, self.window_end_hour, name)


def _default_consumption_types() -> dict[str, ConsumptionBehavior]:
    return {
        STANDARD: ConsumptionBehavior(),
        # Night shift worker: the standard day 9 hours later, asleep about
        # 08-16 instead of 23-07 (Kalibrasyon Planı, A4; an assumption).
        "night_shift": ConsumptionBehavior(shift_hours=9.0),
        # Works from home: higher load during office hours.
        "home_office": ConsumptionBehavior(
            window_start_hour=9.0, window_end_hour=17.0, window_factor=1.5
        ),
        # Electric car charged after coming home.
        "ev_owner": ConsumptionBehavior(
            extra_peak_kw=1.5, extra_peak_hour=21.5, extra_peak_sigma_hours=1.0
        ),
        # Single-person or elderly household: 0.65 of the average home, the
        # single-person to average household ratio in German and Dutch data
        # (0.64-0.66; Model Doğrulama Planı, Aşama 2). European, not Turkish.
        "low_usage": ConsumptionBehavior(scale=0.65),
    }


def _default_trading_types() -> dict[str, TradingBehavior]:
    # Band = retail - feed-in = 2.04 TL/kWh at the default tariff.
    return {
        STANDARD: TradingBehavior(),
        "opportunist": TradingBehavior(sell_margin=0.9, soc_pricing=False),  # asks ~3.04
        "cheap_seller": TradingBehavior(sell_margin=0.05, soc_pricing=False),  # asks ~1.30
        "eager_buyer": TradingBehavior(buy_margin=0.0, soc_pricing=False),  # bids 3.24
        "bargain_buyer": TradingBehavior(buy_margin=0.9, soc_pricing=False),  # bids ~1.40
        # Sells from storage 20:00-00:00, after the June sunset and around the
        # EPİAŞ evening peak (21:00 in summer), at ~2.63: below a consumer's
        # bid (2.73). The first choice, 18:00-23:00 at ~3.04, sold almost
        # nothing (README "Davranış çeşitliliği").
        "night_seller": TradingBehavior(
            window_start_hour=20.0, window_end_hour=0.0, window_sell_margin=0.7, reserve_soc=0.30
        ),
    }


def _equal_weights(types: tuple[str, ...]) -> dict[str, float]:
    return {name: 1.0 for name in types if name != STANDARD}


@dataclass
class BehaviorConfig:
    """Behavior diversity: a share of the households gets a non-standard
    consumption type (axis A) and, independently, a trading type (axis B).

    With both shares at 0 (the default) nothing is assigned and the run is
    identical to one without this config. ``*_weights`` say which non-standard
    type a selected home gets; a type the home cannot take is left out and the
    rest renormalized.
    """

    consumption_share: float = 0.0
    trading_share: float = 0.0
    consumption_weights: dict[str, float] = field(
        default_factory=lambda: _equal_weights(CONSUMPTION_TYPES)
    )
    trading_weights: dict[str, float] = field(
        default_factory=lambda: _equal_weights(TRADING_TYPES)
    )
    consumption_types: dict[str, ConsumptionBehavior] = field(
        default_factory=_default_consumption_types
    )
    trading_types: dict[str, TradingBehavior] = field(default_factory=_default_trading_types)

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        """Raise ValueError on a bad share, weight, type name or parameter.

        Also called by the model, so a config edited after construction is
        checked before it is used.
        """
        for axis, share, weights, params, known in (
            ("consumption", self.consumption_share, self.consumption_weights,
             self.consumption_types, CONSUMPTION_TYPES),
            ("trading", self.trading_share, self.trading_weights,
             self.trading_types, TRADING_TYPES),
        ):  # fmt: skip
            _check_fraction(share, f"{axis}_share")
            for name, weight in weights.items():
                if name not in known or name == STANDARD:
                    raise ValueError(f"unknown {axis} type {name!r} in {axis}_weights")
                if not math.isfinite(weight) or weight < 0:
                    raise ValueError(f"{axis}_weights[{name!r}] must be non-negative")
            if share > 0 and sum(weights.values()) <= 0:
                raise ValueError(f"{axis}_weights must have a positive total when {axis}_share > 0")
            if set(params) != set(known):
                raise ValueError(f"{axis}_types must define exactly {known}")
            for name, behavior in params.items():
                behavior.validate(name)


@dataclass
class HomeSpreadConfig:
    """Per-home variation around the measured mean load curve (Kalibrasyon
    Planı, Aşama 3). EPİAŞ gives the mean of millions of homes, whose
    highest hour is ~1.2x the day's mean hour; a single home is ~3x (OPSD).
    Each synthetic home draws a level and a shift once and has a few
    activities a day. The values are assumptions: the only per-home data at
    hand are five German homes (OPSD).

    The community mean stays on the measured curve: the level has mean 1,
    the shift is symmetric and activities fall in an hour with the curve's
    probability.
    """

    # Daily energy multiplier: lognormal, mean 1, this coefficient of variation.
    level_cv: float = 0.3
    # Whole-day shift: uniform over whole steps in [-shift_hours, +shift_hours].
    shift_hours: float = 1.0
    # Share of a day's energy in one-hour activities, and their number a day.
    # Fitted to the four OPSD homes without a heat pump (residential2, 3, 5,
    # 4 without heat pump and car; 2,474 days): their highest hour is on
    # average 2.99x the day's mean hour, 3.03x with these values (150 homes x
    # 4 days, noise on). OPSD also has near-flat days (10th percentile 1.88,
    # here 2.56): the activities never all miss a day.
    event_share: float = 0.3
    events_per_day: int = 4

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        if not math.isfinite(self.level_cv) or self.level_cv < 0:
            raise ValueError("home_spread.level_cv must be non-negative")
        if not math.isfinite(self.shift_hours) or not 0 <= self.shift_hours < 12:
            raise ValueError("home_spread.shift_hours must lie in [0, 12)")
        if not 0 <= self.event_share < 1:
            raise ValueError("home_spread.event_share must lie in [0, 1)")
        if self.events_per_day < 0 or (self.event_share > 0 and self.events_per_day == 0):
            raise ValueError("home_spread.events_per_day must be positive when event_share > 0")
