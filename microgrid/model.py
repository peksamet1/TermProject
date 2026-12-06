"""MicrogridModel: wires agents, profiles, battery and market together.

Notes:
- Constructor is keyword-only (SolaraViz re-instantiates from model_params).
- ``shuffle_do("step")`` supplies CDA time priority.
- Default market is ``CDAMarket``. Use ``market_backend="logging"`` for the
  no-P2P baseline. Wire JSON for orders/trades is in ``microgrid.comm.protocol``.
- Behavior types (``BehaviorConfig``) are assigned once, before the agents
  exist, from their own seeded generator: drawing them from ``model.rng``
  would shift every later profile draw and change the results of a run that
  uses no behavior types at all.
"""

from __future__ import annotations

import math
import threading
import warnings
from collections.abc import Sequence

import numpy as np
from mesa import DataCollector, Model

from microgrid.agents.battery import Battery
from microgrid.agents.household import ConsumerAgent, HouseholdAgent, ProsumerAgent
from microgrid.agents.strategy import TradingStrategy
from microgrid.config import (
    BATTERY_TRADING_TYPES,
    SELLER_TRADING_TYPES,
    STANDARD,
    BehaviorConfig,
    SimulationConfig,
)
from microgrid.market.base import LoggingMarket, MarketInterface, OrderSide
from microgrid.market.cda import CDAMarket
from microgrid.metrics import compatible_kwh
from microgrid.physics import PhysicalSimulator, SyncError
from microgrid.profiles.base import EnergyProfile
from microgrid.profiles.consumption import profile_for
from microgrid.profiles.solar import SolarProfile
from microgrid.profiles.timeseries import ProfileTable


MARKET_BACKENDS = ("cda", "cda_zmq", "logging")
# Second entropy word of the behavior generator: same seed, separate stream,
# so assigning types never draws from the shared model.rng.
BEHAVIOR_STREAM = 0xBE4A
# Same idea for each home's shift and activities around the measured load
# curve: a stream of their own, so adding them moved no other draw.
HOME_STREAM = 0x40E5


def _trading_type_fits(name: str, has_pv: bool, has_battery: bool) -> bool:
    if name in BATTERY_TRADING_TYPES:
        return has_pv and has_battery
    if name in SELLER_TRADING_TYPES:
        return has_pv
    return True


def _assign_axis(
    rng: np.random.Generator,
    axis: str,
    share: float,
    weights: dict[str, float],
    allowed: list[list[str]],
) -> list[str]:
    """Pick round(share x eligible) homes and give each a weighted type.

    ``allowed[i]`` lists the non-standard types home i can take; a home with
    none is not eligible. Rounding is half up, as in ``household_mix``.
    """
    types = [STANDARD] * len(allowed)
    if share <= 0:
        return types
    eligible = [
        i for i, names in enumerate(allowed) if any(weights.get(n, 0.0) > 0 for n in names)
    ]
    k = math.floor(share * len(eligible) + 0.5)
    if k == 0:
        warnings.warn(
            f"{axis}_share={share} selects no household out of {len(eligible)} eligible",
            stacklevel=3,
        )
        return types
    chosen = sorted(int(i) for i in rng.choice(eligible, size=k, replace=False))
    for i in chosen:
        names = [n for n in allowed[i] if weights.get(n, 0.0) > 0]
        p = np.array([weights[n] for n in names], dtype=float)
        types[i] = names[int(rng.choice(len(names), p=p / p.sum()))]
    return types


def assign_behaviors(
    behavior: BehaviorConfig,
    households: Sequence[tuple[bool, bool]],
    *,
    seed: int | None,
    synthetic_profiles: bool = True,
) -> list[tuple[str, str]]:
    """(consumption type, trading type) of each household, in creation order.

    ``households`` holds (has PV, has battery) per home. Each axis gets its
    own child stream, so changing one share never moves the other axis.
    Consumption types reshape the synthetic load curve only: with CSV
    profiles a positive ``consumption_share`` is skipped with a warning.
    """
    behavior.validate()
    n = len(households)
    consumption = [STANDARD] * n
    trading = [STANDARD] * n
    if behavior.consumption_share <= 0 and behavior.trading_share <= 0:
        return list(zip(consumption, trading))

    entropy = None if seed is None else [seed, BEHAVIOR_STREAM]
    consumption_rng, trading_rng = (
        np.random.default_rng(child) for child in np.random.SeedSequence(entropy).spawn(2)
    )
    if behavior.consumption_share > 0 and not synthetic_profiles:
        warnings.warn(
            "consumption types apply to synthetic profiles only; "
            "consumption_share is ignored with CSV profiles",
            stacklevel=2,
        )
    elif behavior.consumption_share > 0:
        names = [t for t in behavior.consumption_types if t != STANDARD]
        consumption = _assign_axis(
            consumption_rng,
            "consumption",
            behavior.consumption_share,
            behavior.consumption_weights,
            [names] * n,
        )
    if behavior.trading_share > 0:
        names = [t for t in behavior.trading_types if t != STANDARD]
        trading = _assign_axis(
            trading_rng,
            "trading",
            behavior.trading_share,
            behavior.trading_weights,
            [[t for t in names if _trading_type_fits(t, *home)] for home in households],
        )
    return list(zip(consumption, trading))


def _build_market(backend: str, agent_ids: list[int], config: SimulationConfig) -> MarketInterface:
    if backend == "cda":
        return CDAMarket()
    if backend == "logging":
        return LoggingMarket()
    if backend == "cda_zmq":
        # Imported here so the in-process backends never load pyzmq.
        from microgrid.market.zmq_market import ZmqMarket

        return ZmqMarket(agent_ids, config.comm)
    raise ValueError(f"unknown market_backend {backend!r}; use one of {MARKET_BACKENDS}")


class MicrogridModel(Model):
    def __init__(
        self,
        *,
        num_prosumers: int | None = None,
        num_consumers: int | None = None,
        pv_peak_kw: float | None = None,
        battery_capacity_kwh: float | None = None,
        market_backend: str | None = None,
        seed: int | None = None,
        start_day_of_year: int | None = None,
        config: SimulationConfig | None = None,
    ) -> None:
        self.config = config or SimulationConfig()
        num_prosumers = num_prosumers if num_prosumers is not None else self.config.num_prosumers
        num_consumers = num_consumers if num_consumers is not None else self.config.num_consumers
        pv_peak_kw = pv_peak_kw if pv_peak_kw is not None else self.config.pv_peak_kw
        if battery_capacity_kwh is not None:
            self.config.battery.capacity_kwh = battery_capacity_kwh
        if start_day_of_year is not None:
            self.config.start_day_of_year = start_day_of_year
        backend = market_backend if market_backend is not None else self.config.market_backend
        seed = seed if seed is not None else self.config.seed

        super().__init__(rng=seed)

        self.current_step = 0
        if backend not in MARKET_BACKENDS:
            raise ValueError(f"unknown market_backend {backend!r}; use one of {MARKET_BACKENDS}")
        step_hours = self.config.step_hours

        self._pv_peak_kw = pv_peak_kw
        self._profile_table = self._load_profile_table()
        self.config.home_spread.validate()
        self._home_rng = np.random.default_rng(None if seed is None else [seed, HOME_STREAM])

        # Every prosumer gets a battery below; consumers have neither.
        behaviors = assign_behaviors(
            self.config.behavior,
            [(True, True)] * num_prosumers + [(False, False)] * num_consumers,
            seed=seed,
            synthetic_profiles=self._profile_table is None,
        )

        # Household index i (prosumers first, then consumers) selects row
        # group i mod k of the profile CSV in csv mode. In csv mode the file
        # already holds each home's PV power, so pv_peak_kw is not used.
        for i in range(num_prosumers):
            consumption_type, trading_type = behaviors[i]
            ProsumerAgent(
                self,
                solar_profile=self._make_solar_profile(i),
                consumption_profile=self._make_consumption_profile(i, consumption_type),
                strategy=self._make_strategy(trading_type),
                battery=Battery.from_config(self.config.battery, step_hours),
                consumption_type=consumption_type,
                trading_type=trading_type,
            )
        for j in range(num_consumers):
            consumption_type, trading_type = behaviors[num_prosumers + j]
            ConsumerAgent(
                self,
                consumption_profile=self._make_consumption_profile(
                    num_prosumers + j, consumption_type
                ),
                strategy=self._make_strategy(trading_type),
                consumption_type=consumption_type,
                trading_type=trading_type,
            )

        # Built after the agents: cda_zmq needs one network node per agent id.
        self.market = _build_market(
            backend, [agent.unique_id for agent in self.agents], self.config
        )

        self.physics = PhysicalSimulator(step_hours=step_hours)
        self.battery_shortfall_kwh = 0.0
        self.battery_fade_loss_kwh = 0.0
        self.constraint_violations = 0

        self.total_generation_kwh = 0.0
        self.total_consumption_kwh = 0.0
        # Grid totals = market settlement + battery fallback (stage 3).
        self.grid_import_kwh = 0.0
        self.grid_export_kwh = 0.0
        self.fallback_import_kwh = 0.0
        self.fallback_export_kwh = 0.0
        self.local_traded_kwh = 0.0
        self.local_trade_count = 0
        self.avg_trade_price = math.nan
        self.buy_orders = 0
        self.sell_orders = 0
        self.compatible_kwh = 0.0

        # The panel reads history while Play steps on another thread.
        # collect() and those copies share this lock so a chart never sees
        # a row that was only half written.
        self._history_lock = threading.Lock()

        self.datacollector = DataCollector(
            model_reporters={
                "TotalGeneration": "total_generation_kwh",
                "TotalConsumption": "total_consumption_kwh",
                "GridImport": "grid_import_kwh",
                "GridExport": "grid_export_kwh",
                "FallbackImport": "fallback_import_kwh",
                "FallbackExport": "fallback_export_kwh",
                "LocalTradedKwh": "local_traded_kwh",
                "LocalTradeCount": "local_trade_count",
                "AvgTradePrice": "avg_trade_price",
                "BuyOrders": "buy_orders",
                "SellOrders": "sell_orders",
                "CompatibleKwh": "compatible_kwh",
                "AvgProsumerSoC": self._avg_prosumer_soc,
                "BatteryShortfall": "battery_shortfall_kwh",
                "BatteryFadeLoss": "battery_fade_loss_kwh",
                "ConstraintViolations": "constraint_violations",
            },
            agent_reporters={
                "Generation": "generation_kwh",
                "Consumption": "consumption_kwh",
                "BatteryFlow": "battery_flow_kwh",
                "BatteryApplied": "battery_applied_kwh",
                "Residual": "residual_kwh",
                "BuyOrder": lambda a: max(0.0, -a.residual_kwh),
                "SellOrder": lambda a: max(0.0, a.residual_kwh),
                "SoC": "soc",
                "CashTL": "cash_tl",
                "State": lambda a: a.state.value,
                "Label": "label",
                "ConsumptionType": "consumption_type",
                "TradingType": "trading_type",
            },
        )

    def _load_profile_table(self) -> ProfileTable | None:
        source = self.config.profile_source
        if source == "synthetic":
            return None
        if source == "csv":
            if not self.config.profile_csv_path:
                raise ValueError("profile_source='csv' needs profile_csv_path")
            return ProfileTable.from_csv(
                self.config.profile_csv_path,
                step_hours=self.config.step_hours,
                steps_per_day=self.config.steps_per_day,
                start=self.config.profile_start,
            )
        raise ValueError(f"unknown profile_source {source!r}; use 'synthetic' or 'csv'")

    def _make_solar_profile(self, index: int) -> EnergyProfile:
        if self._profile_table is not None:
            return self._profile_table.solar_profile(index)
        return SolarProfile(
            peak_kw=self._pv_peak_kw * float(self.rng.uniform(0.8, 1.2)),
            step_hours=self.config.step_hours,
            steps_per_day=self.config.steps_per_day,
            rng=self.rng,
            start_day_of_year=self.config.start_day_of_year,
        )

    def _make_consumption_profile(
        self, index: int, consumption_type: str = STANDARD
    ) -> EnergyProfile:
        if self._profile_table is not None:
            return self._profile_table.consumption_profile(index)
        behavior = self.config.behavior.consumption_types[consumption_type]
        spread = self.config.home_spread
        # Level: one draw per home on the shared rng whatever its type, so the
        # rng order holds; lognormal with mean 1 and coefficient of variation
        # level_cv. The shift and the seed of the home's activities come from
        # the home stream.
        sigma = math.sqrt(math.log1p(spread.level_cv**2))
        level = float(self.rng.lognormal(-(sigma**2) / 2, sigma))
        steps = round(spread.shift_hours / self.config.step_hours)
        shift_hours = int(self._home_rng.integers(-steps, steps + 1)) * self.config.step_hours
        event_entropy = int(self._home_rng.integers(2**63))
        return profile_for(
            behavior,
            step_hours=self.config.step_hours,
            steps_per_day=self.config.steps_per_day,
            rng=self.rng,
            scale=level,
            shift_hours=shift_hours,
            event_share=spread.event_share,
            events_per_day=spread.events_per_day,
            event_entropy=event_entropy,
            start_day_of_year=self.config.start_day_of_year,
        )

    def _make_strategy(self, trading_type: str) -> TradingStrategy:
        """A strategy object of the home's own: types differ in margins and
        SoC pricing. "standard" keeps today's parameters."""
        behavior = self.config.behavior.trading_types[trading_type]
        return TradingStrategy(
            tariff=self.config.tariff,
            sell_margin=behavior.sell_margin,
            buy_margin=behavior.buy_margin,
            soc_pricing=behavior.soc_pricing,
            window_start_hour=behavior.window_start_hour,
            window_end_hour=behavior.window_end_hour,
            window_sell_margin=behavior.window_sell_margin,
            reserve_soc=behavior.reserve_soc,
        )

    @staticmethod
    def _avg_prosumer_soc(model: "MicrogridModel") -> float:
        socs = [
            agent.soc
            for agent in model.agents_by_type.get(ProsumerAgent, [])
            if not math.isnan(agent.soc)
        ]
        return sum(socs) / len(socs) if socs else math.nan

    def _agent_by_id(self, agent_id: int) -> HouseholdAgent | None:
        for agent in self.agents:
            if agent.unique_id == agent_id:
                return agent
        return None

    def _apply_settlement_cash(self, settlement_step: int) -> None:
        tariff = self.config.tariff
        matched_buy: dict[int, float] = {}
        matched_sell: dict[int, float] = {}
        # Same path for every backend: only confirmed trades are paid locally.
        for trade in self.market.trades_at(settlement_step):
            cost = trade.quantity_kwh * trade.price_tl_per_kwh
            buyer = self._agent_by_id(trade.buyer_id)
            seller = self._agent_by_id(trade.seller_id)
            if buyer is not None:
                buyer.cash_tl -= cost
            if seller is not None:
                seller.cash_tl += cost
            matched_buy[trade.buyer_id] = (
                matched_buy.get(trade.buyer_id, 0.0) + trade.quantity_kwh
            )
            matched_sell[trade.seller_id] = (
                matched_sell.get(trade.seller_id, 0.0) + trade.quantity_kwh
            )

        for agent in self.agents:
            buy_qty = max(0.0, -agent.residual_kwh)
            sell_qty = max(0.0, agent.residual_kwh)
            unmatched_buy = max(0.0, buy_qty - matched_buy.get(agent.unique_id, 0.0))
            unmatched_sell = max(0.0, sell_qty - matched_sell.get(agent.unique_id, 0.0))
            agent.cash_tl -= unmatched_buy * tariff.retail_tl_per_kwh
            agent.cash_tl += unmatched_sell * tariff.feed_in_tl_per_kwh

    # ------------------------------------------------------------------
    # One simulation step = four stages, always in this order.
    # Each later project phase writes only into its own stage:
    #   Phase 2 -> _agents_step, Phase 4 -> _market_settle,
    #   Phase 5 -> _physics_slot, Phase 5/6 -> _collect.
    # This keeps parallel work by different team members conflict-free.
    # ------------------------------------------------------------------

    def step(self) -> None:
        self._agents_step()
        self._market_settle()
        self._physics_slot()
        self._collect()
        self.current_step += 1

    def _agents_step(self) -> None:
        """Stage 1/4: every agent reads its profile, plans its battery and
        submits an order. Random order gives CDA time priority."""
        self.agents.shuffle_do("step")
        self.total_generation_kwh = sum(a.generation_kwh for a in self.agents)
        self.total_consumption_kwh = sum(a.consumption_kwh for a in self.agents)

    def _market_settle(self) -> None:
        """Stage 2/4: close the market for this step, send unmatched volume
        to the macro grid and update every agent's cash."""
        settlement = self.market.settle_step(self.current_step, self.config.tariff)
        self.grid_import_kwh = settlement.grid_import_kwh
        self.grid_export_kwh = settlement.grid_export_kwh
        self.local_traded_kwh = settlement.local_traded_kwh
        self.local_trade_count = settlement.trade_count
        self.avg_trade_price = (
            settlement.avg_trade_price
            if settlement.avg_trade_price is not None
            else math.nan
        )

        self._apply_settlement_cash(self.current_step)

        step_orders = self.market.orders_at(self.current_step)
        self.buy_orders = sum(1 for o in step_orders if o.side is OrderSide.BUY)
        self.sell_orders = sum(1 for o in step_orders if o.side is OrderSide.SELL)

    def _physics_slot(self) -> None:
        """Stage 3/4: SimPy applies every battery plan of this step minute
        by minute (all backends, the no-P2P baseline included)."""
        with_battery = sorted(
            (a for a in self.agents if a.battery is not None), key=lambda a: a.unique_id
        )
        report = self.physics.run_slot(self.current_step, with_battery)
        # Two independent clocks: Mesa advances ``time`` at the start of
        # step(), so after slot t both must sit at (t + 1) slots.
        if self.physics.env.now != self.time * self.physics.slot_minutes:
            raise SyncError(
                f"SimPy at minute {self.physics.env.now}, Mesa time {self.time}"
            )
        results = {r.agent_id: r for r in report.batteries}
        for agent in with_battery:
            agent.battery_applied_kwh = results[agent.unique_id].applied_kwh
            agent.battery_shortfall_kwh = results[agent.unique_id].shortfall_kwh
        for agent in self.agents:
            if agent.battery is None:
                agent.battery_applied_kwh = agent.battery_shortfall_kwh = 0.0
        self.battery_shortfall_kwh = report.shortfall_kwh
        self.battery_fade_loss_kwh = report.fade_loss_kwh
        self.constraint_violations = report.violations
        self._apply_battery_fallback(with_battery)

    def _apply_battery_fallback(self, with_battery: list[HouseholdAgent]) -> None:
        """Second cash pass (PSD 6.4): a battery plan SimPy could not apply
        falls back to the macro-grid. The agent traded as if it were applied:

        - charge shortfall: surplus the battery did not take -> exported at
          the feed-in tariff;
        - discharge shortfall: deficit the battery did not cover -> imported
          at the retail tariff.
        """
        tariff = self.config.tariff
        self.fallback_import_kwh = self.fallback_export_kwh = 0.0
        for agent in with_battery:
            shortfall = agent.battery_shortfall_kwh
            if shortfall <= 0:
                continue
            if agent.battery_flow_kwh > 0:
                self.fallback_export_kwh += shortfall
                agent.cash_tl += shortfall * tariff.feed_in_tl_per_kwh
            else:
                self.fallback_import_kwh += shortfall
                agent.cash_tl -= shortfall * tariff.retail_tl_per_kwh
        self.grid_import_kwh += self.fallback_import_kwh
        self.grid_export_kwh += self.fallback_export_kwh

    def _collect(self) -> None:
        """Stage 4/4: record this step's data.

        ``compatible_kwh`` is computed here from the step's orders, not in the
        market stage: it measures the market and must not change it.
        """
        self.compatible_kwh = compatible_kwh(self.market.orders_at(self.current_step))
        with self._history_lock:
            self.datacollector.collect(self)

    def copy_model_vars(self) -> dict[str, list]:
        """A consistent copy of the community history. Safe while Play is stepping."""
        with self._history_lock:
            return {name: list(values) for name, values in self.datacollector.model_vars.items()}

    def copy_agent_records(self) -> tuple[list[tuple], list[str]]:
        """Agent rows and reporter names from the same completed steps."""
        with self._history_lock:
            records = [
                row
                for rows in self.datacollector._agent_records.values()
                for row in rows
            ]
            names = list(self.datacollector.agent_reporters)
        return records, names

    def close(self) -> None:
        """Release market resources (the ZeroMQ sockets of cda_zmq)."""
        self.market.close()

    def __enter__(self) -> "MicrogridModel":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    def run(self, num_steps: int | None = None) -> None:
        num_steps = num_steps if num_steps is not None else self.config.total_steps
        for _ in range(num_steps):
            self.step()
