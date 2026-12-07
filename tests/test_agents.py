"""Agent decision-flow tests with hand-written constant profiles.

Agents are attached to a real (empty) MicrogridModel so Mesa registration and
market submission work exactly as in production, but profiles are deterministic
stubs so assertions never depend on synthetic randomness.
"""

import math

import pandas as pd
import pytest

from microgrid.agents.battery import Battery
from microgrid.agents.strategy import TradingStrategy
from microgrid.agents.household import (
    ConsumerAgent,
    HouseholdAgent,
    HouseholdState,
    ProsumerAgent,
)
from microgrid.config import (
    SELLER_TRADING_TYPES,
    STANDARD,
    TRADING_TYPES,
    BehaviorConfig,
    SimulationConfig,
    TariffConfig,
)
from microgrid.comm.protocol import make_status_message
from microgrid.market.base import LoggingMarket, OrderSide
from microgrid.market.cda import CDAMarket
from microgrid.model import MicrogridModel, assign_behaviors
from microgrid.profiles.consumption import ConsumptionProfile
from microgrid.profiles.solar import SolarProfile

from .conftest import ConstantProfile

STEP_HOURS = 0.25


def empty_model() -> MicrogridModel:
    return MicrogridModel(num_prosumers=0, num_consumers=0, seed=0)


def make_battery(**overrides) -> Battery:
    params = dict(
        capacity_kwh=10.0,
        max_charge_kw=5.0,
        max_discharge_kw=5.0,
        round_trip_efficiency=1.0,  # lossless by default: simpler arithmetic
        soc_min=0.0,
        soc_max=1.0,
        initial_soc=0.5,
        step_hours=STEP_HOURS,
    )
    params.update(overrides)
    return Battery(**params)


def make_prosumer(model, strategy, *, generation_kwh, consumption_kwh, battery=None):
    return ProsumerAgent(
        model,
        solar_profile=ConstantProfile(generation_kwh),
        consumption_profile=ConstantProfile(consumption_kwh),
        strategy=strategy,
        battery=battery,
    )


def test_base_class_is_abstract(strategy):
    with pytest.raises(TypeError):
        HouseholdAgent(
            empty_model(),
            consumption_profile=ConstantProfile(1.0),
            strategy=strategy,
        )


def test_surplus_without_battery_creates_sell_order(strategy):
    model = empty_model()
    agent = make_prosumer(model, strategy, generation_kwh=2.0, consumption_kwh=0.5)
    agent.step()

    assert agent.state is HouseholdState.SELLING
    assert len(model.market.orders) == 1
    order = model.market.orders[0]
    assert order.side is OrderSide.SELL
    assert order.quantity_kwh == pytest.approx(1.5)


def test_deficit_creates_buy_order(strategy):
    model = empty_model()
    agent = ConsumerAgent(
        model, consumption_profile=ConstantProfile(1.0), strategy=strategy
    )
    agent.step()

    assert agent.state is HouseholdState.BUYING
    order = model.market.orders[0]
    assert order.side is OrderSide.BUY
    assert order.quantity_kwh == pytest.approx(1.0)


def test_balanced_agent_stays_idle(strategy):
    model = empty_model()
    agent = make_prosumer(model, strategy, generation_kwh=1.0, consumption_kwh=1.0)
    agent.step()

    assert agent.state is HouseholdState.IDLE
    assert model.market.orders == []


def test_battery_charged_before_selling(strategy):
    """Half-full battery keeps half the surplus. The 1.25 kWh power cap is above that share."""
    model = empty_model()
    battery = make_battery()  # s = 0.5, intake limit 1.25 kWh/step
    agent = make_prosumer(
        model, strategy, generation_kwh=2.5, consumption_kwh=0.5, battery=battery
    )
    agent.step()

    assert agent.battery_flow_kwh == pytest.approx(1.0)
    assert agent.residual_kwh == pytest.approx(1.0)
    # The agent only plans: SimPy applies the flow in the physical slot.
    assert battery.soc == pytest.approx(0.5)
    order = model.market.orders[0]
    assert order.side is OrderSide.SELL
    assert order.quantity_kwh == pytest.approx(1.0)


def test_battery_discharged_before_buying(strategy):
    """Half-full battery covers half a 2 kWh deficit; the rest is bought."""
    model = empty_model()
    battery = make_battery()  # s = 0.5, delivery limit 1.25 kWh/step
    agent = make_prosumer(
        model, strategy, generation_kwh=0.0, consumption_kwh=2.0, battery=battery
    )
    agent.step()

    assert agent.battery_flow_kwh == pytest.approx(-1.0)
    assert agent.residual_kwh == pytest.approx(-1.0)
    assert battery.soc == pytest.approx(0.5)  # planned, not applied yet
    order = model.market.orders[0]
    assert order.side is OrderSide.BUY
    assert order.quantity_kwh == pytest.approx(1.0)


def test_half_full_battery_shares_a_small_deficit(strategy):
    """A 1 kWh deficit at s = 0.5 is split: 0.5 from the battery, 0.5 from the market."""
    model = empty_model()
    battery = make_battery()
    agent = make_prosumer(
        model, strategy, generation_kwh=0.0, consumption_kwh=1.0, battery=battery
    )
    agent.step()

    assert agent.battery_flow_kwh == pytest.approx(-0.5)
    assert agent.state is HouseholdState.BUYING
    assert model.market.orders[0].quantity_kwh == pytest.approx(0.5)


def test_full_battery_deficit_covered_no_order(strategy):
    """A full battery covers a deficit that fits under the power limit, so the agent stays idle."""
    model = empty_model()
    battery = make_battery(initial_soc=1.0)
    agent = make_prosumer(
        model, strategy, generation_kwh=0.0, consumption_kwh=1.0, battery=battery
    )
    agent.step()

    assert agent.state is HouseholdState.IDLE
    assert model.market.orders == []
    assert agent.battery_flow_kwh == pytest.approx(-1.0)


def test_empty_battery_charges_the_surplus_up_to_the_power_cap(strategy):
    """s = 0 asks for the whole surplus; the 1.25 kWh power cap still clips it."""
    model = empty_model()
    battery = make_battery(initial_soc=0.0)
    agent = make_prosumer(
        model, strategy, generation_kwh=2.5, consumption_kwh=0.5, battery=battery
    )
    agent.step()

    assert agent.battery_flow_kwh == pytest.approx(1.25)
    assert model.market.orders[0].side is OrderSide.SELL
    assert model.market.orders[0].quantity_kwh == pytest.approx(0.75)


def test_full_battery_sells_the_whole_surplus(strategy):
    """s = 1 asks for no charge, so the surplus is sold."""
    model = empty_model()
    battery = make_battery(initial_soc=1.0)
    agent = make_prosumer(
        model, strategy, generation_kwh=2.5, consumption_kwh=0.5, battery=battery
    )
    agent.step()

    assert agent.battery_flow_kwh == pytest.approx(0.0)
    assert model.market.orders[0].side is OrderSide.SELL
    assert model.market.orders[0].quantity_kwh == pytest.approx(2.0)


def test_missing_fullness_offers_the_whole_net(strategy):
    assert strategy.battery_target(2.0, None) == pytest.approx(2.0)
    assert strategy.battery_target(-1.5, None) == pytest.approx(-1.5)


def test_consumer_has_no_generation_and_nan_soc(strategy):
    model = empty_model()
    agent = ConsumerAgent(
        model, consumption_profile=ConstantProfile(0.5), strategy=strategy
    )
    assert agent.generation(0) == 0.0
    assert math.isnan(agent.soc)


def test_order_prices_stay_inside_tariff_band(strategy):
    tariff = strategy.tariff
    sell = strategy.make_order(agent_id=1, residual_kwh=1.0, step=0)
    buy = strategy.make_order(agent_id=1, residual_kwh=-1.0, step=0)
    assert tariff.feed_in_tl_per_kwh < sell.price_tl_per_kwh < tariff.retail_tl_per_kwh
    assert tariff.feed_in_tl_per_kwh < buy.price_tl_per_kwh < tariff.retail_tl_per_kwh
    # A rational market needs bid > ask headroom inside the band
    assert buy.price_tl_per_kwh > sell.price_tl_per_kwh


def test_soc_moves_the_price_and_stays_inside_the_band(strategy):
    tariff = strategy.tariff
    band = tariff.retail_tl_per_kwh - tariff.feed_in_tl_per_kwh
    empty = dict(soc=0.10, soc_min=0.10, soc_max=0.95)
    full = dict(soc=0.95, soc_min=0.10, soc_max=0.95)
    empty_ask = strategy.make_order(agent_id=1, residual_kwh=1.0, step=0, **empty)
    full_ask = strategy.make_order(agent_id=1, residual_kwh=1.0, step=0, **full)
    empty_bid = strategy.make_order(agent_id=1, residual_kwh=-1.0, step=0, **empty)
    full_bid = strategy.make_order(agent_id=1, residual_kwh=-1.0, step=0, **full)
    assert empty_ask.price_tl_per_kwh == pytest.approx(
        tariff.feed_in_tl_per_kwh + strategy.sell_margin * band
    )
    assert full_ask.price_tl_per_kwh == pytest.approx(tariff.feed_in_tl_per_kwh)
    assert empty_bid.price_tl_per_kwh == pytest.approx(tariff.retail_tl_per_kwh)
    assert full_bid.price_tl_per_kwh == pytest.approx(
        tariff.retail_tl_per_kwh - strategy.buy_margin * band
    )
    assert full_ask.price_tl_per_kwh < empty_ask.price_tl_per_kwh
    assert empty_bid.price_tl_per_kwh > full_bid.price_tl_per_kwh
    # Default margins still leave every bid above every ask.
    assert empty_bid.price_tl_per_kwh > empty_ask.price_tl_per_kwh
    assert full_bid.price_tl_per_kwh > full_ask.price_tl_per_kwh


def test_prosumer_order_uses_its_start_of_step_soc(strategy):
    model = empty_model()
    low = make_prosumer(
        model, strategy, generation_kwh=3.0, consumption_kwh=0.0,
        battery=make_battery(initial_soc=0.10, soc_min=0.10, soc_max=0.95),
    )
    high = make_prosumer(
        model, strategy, generation_kwh=3.0, consumption_kwh=0.0,
        battery=make_battery(initial_soc=0.95, soc_min=0.10, soc_max=0.95),
    )
    low.step()
    high.step()
    assert model.market.orders[0].price_tl_per_kwh > model.market.orders[1].price_tl_per_kwh


def test_nan_soc_keeps_the_fixed_margin(strategy):
    fixed = strategy.make_order(agent_id=1, residual_kwh=1.0, step=0)
    nan_soc = strategy.make_order(
        agent_id=1, residual_kwh=1.0, step=0, soc=math.nan, soc_min=0.1, soc_max=0.95
    )
    assert nan_soc.price_tl_per_kwh == pytest.approx(fixed.price_tl_per_kwh)


class CountingProfile(ConstantProfile):
    def __init__(self, kwh: float) -> None:
        super().__init__(kwh)
        self.reads = 0

    def energy_at(self, step: int) -> float:
        self.reads += 1
        return super().energy_at(step)


def test_generation_scale_doubles_and_reads_the_profile_once(strategy):
    model = empty_model()
    solar = CountingProfile(1.5)
    load = CountingProfile(0.5)
    agent = ProsumerAgent(
        model,
        solar_profile=solar,
        consumption_profile=load,
        strategy=strategy,
        battery=make_battery(),
    )
    agent.generation_scale = 2
    agent.step()

    assert solar.reads == 1
    assert load.reads == 1
    assert agent.generation_kwh == pytest.approx(3.0)
    assert agent.consumption_kwh == pytest.approx(0.5)


def test_load_scale_doubles_and_reads_the_profile_once(strategy):
    model = empty_model()
    solar = CountingProfile(1.0)
    load = CountingProfile(0.5)
    agent = ProsumerAgent(
        model,
        solar_profile=solar,
        consumption_profile=load,
        strategy=strategy,
        battery=make_battery(),
    )
    agent.load_scale = 2
    agent.step()

    assert solar.reads == 1
    assert load.reads == 1
    assert agent.generation_kwh == pytest.approx(1.0)
    assert agent.consumption_kwh == pytest.approx(1.0)


def test_negative_scale_is_rejected(strategy):
    model = empty_model()
    agent = make_prosumer(model, strategy, generation_kwh=1.0, consumption_kwh=0.5)
    with pytest.raises(ValueError):
        agent.generation_scale = -1
    with pytest.raises(ValueError):
        agent.load_scale = math.nan


def test_tiny_residual_produces_no_order(strategy):
    assert strategy.make_order(agent_id=1, residual_kwh=0.001, step=0) is None
    assert strategy.make_order(agent_id=1, residual_kwh=-0.001, step=0) is None


# --- publish_status hook (Phase 3, step 6) --------------------------------


def _snapshot(agent) -> tuple:
    """What a STATUS would carry; NaN soc (no battery) as None so it compares."""
    soc = None if math.isnan(agent.soc) else agent.soc
    return (
        agent.state,
        agent.generation_kwh,
        agent.consumption_kwh,
        agent.residual_kwh,
        soc,
    )


class _RecordingCDA(CDAMarket):
    """CDA backend that records what every publish_status call saw."""

    def __init__(self) -> None:
        super().__init__()
        self.statuses: dict[tuple[int, int], list[tuple]] = {}

    def publish_status(self, agent) -> None:
        key = (agent.model.current_step, agent.unique_id)
        self.statuses.setdefault(key, []).append(_snapshot(agent))


class _RecordingLogging(LoggingMarket):
    def __init__(self) -> None:
        super().__init__()
        self.statuses: dict[tuple[int, int], list[tuple]] = {}

    publish_status = _RecordingCDA.publish_status


@pytest.mark.parametrize("market_cls", [_RecordingCDA, _RecordingLogging])
def test_every_agent_publishes_its_own_step_last_idle_included(market_cls, monkeypatch):
    # Called last in step(), so it reports this step's values. Called first,
    # it would report the previous step's state and residual: Phase 4's
    # barrier would then wait for an ORDER that never comes, or miss one.
    end_of_step: dict[tuple[int, int], tuple] = {}
    original_step = HouseholdAgent.step

    def recording_step(self):
        original_step(self)
        end_of_step[(self.model.current_step, self.unique_id)] = _snapshot(self)

    monkeypatch.setattr(HouseholdAgent, "step", recording_step)
    model = MicrogridModel(seed=42)
    model.market = market_cls()
    steps = model.config.steps_per_day  # one day: night, sunrise, noon surplus
    model.run(steps)

    ids = {agent.unique_id for agent in model.agents}
    assert set(model.market.statuses) == {(s, i) for s in range(steps) for i in ids}
    for key, reported in model.market.statuses.items():
        assert reported == [end_of_step[key]]  # exactly once, with this step's values
    for step in range(steps):
        # A non-IDLE STATUS commits its sender to an ORDER in the same step.
        committed = {
            i for i in ids if model.market.statuses[(step, i)][0][0] is not HouseholdState.IDLE
        }
        assert committed == {o.agent_id for o in model.market.orders_at(step)}
    states = {reported[0][0] for reported in model.market.statuses.values()}
    assert HouseholdState.IDLE in states  # IDLE agents report too


class _StatusBuildingCDA(CDAMarket):
    """Fills the hook the way Phase 4's ZmqMarket will: a STATUS built from
    the agent's cached fields only. The run must not change by one value."""

    def __init__(self) -> None:
        super().__init__()
        self.sent = 0

    def publish_status(self, agent) -> None:
        make_status_message(
            agent_id=agent.unique_id,
            step=agent.model.current_step,
            generation_kwh=agent.generation_kwh,
            consumption_kwh=agent.consumption_kwh,
            residual_kwh=agent.residual_kwh,
            state=agent.state.value,
            soc=agent.soc,
        )
        self.sent += 1


class _StatusBuildingLogging(LoggingMarket):
    def __init__(self) -> None:
        super().__init__()
        self.sent = 0

    publish_status = _StatusBuildingCDA.publish_status


@pytest.mark.parametrize(
    ("backend", "market_cls"),
    [("cda", _StatusBuildingCDA), ("logging", _StatusBuildingLogging)],
)
def test_status_hook_does_not_shift_the_shared_rng(backend, market_cls, monkeypatch):
    steps = 48

    def run(market=None):
        model = MicrogridModel(market_backend=backend, seed=123)
        if market is not None:
            model.market = market
        model.run(steps)
        dc = model.datacollector
        return model, dc.get_model_vars_dataframe(), dc.get_agent_vars_dataframe()

    _, plain_model_df, plain_agent_df = run()

    # A second read inside the hook would show up here before anywhere else.
    reads = {"solar": 0, "consumption": 0}
    for cls, key in ((SolarProfile, "solar"), (ConsumptionProfile, "consumption")):
        original = cls.energy_at

        def counting(self, step, _original=original, _key=key):
            reads[_key] += 1
            return _original(self, step)

        monkeypatch.setattr(cls, "energy_at", counting)

    hooked, hooked_model_df, hooked_agent_df = run(market_cls())
    assert hooked.market.sent == steps * len(hooked.agents)
    num_prosumers = len(hooked.agents_by_type[ProsumerAgent])
    assert reads == {
        "solar": steps * num_prosumers,
        "consumption": steps * len(hooked.agents),
    }
    pd.testing.assert_frame_equal(hooked_model_df, plain_model_df)
    pd.testing.assert_frame_equal(hooked_agent_df, plain_agent_df)


# --- Behavior eligibility ----------------------------------------------------

# (has PV, has battery): battery prosumer, prosumer without battery, consumer.
HOMES = [(True, True), (True, False), (False, False)] * 4


def _trading(weights: dict[str, float]) -> list[str]:
    behavior = BehaviorConfig(trading_share=1.0, trading_weights=weights)
    return [t for _, t in assign_behaviors(behavior, HOMES, seed=0)]


def test_behavior_eligibility():
    # night_seller needs PV and a battery: the other homes are not eligible.
    night = _trading({"night_seller": 1.0})
    assert night == [
        "night_seller" if home == (True, True) else STANDARD for home in HOMES
    ]
    # Seller price types need PV; a consumer has nothing to sell.
    sellers = _trading({"opportunist": 1.0, "cheap_seller": 1.0})
    for (has_pv, _), name in zip(HOMES, sellers):
        assert (name in SELLER_TRADING_TYPES) == has_pv
    # Buyer price types fit every home.
    assert _trading({"bargain_buyer": 1.0}) == ["bargain_buyer"] * len(HOMES)
    # Mixed weights: a consumer only ever draws a buyer type.
    mixed = _trading(BehaviorConfig().trading_weights)
    for (has_pv, _), name in zip(HOMES, mixed):
        if not has_pv:
            assert name in ("eager_buyer", "bargain_buyer")


def test_model_records_the_assigned_types():
    config = SimulationConfig(behavior=BehaviorConfig(trading_share=1.0))
    model = MicrogridModel(config=config, seed=5)
    model.step()
    agent_df = model.datacollector.get_agent_vars_dataframe()
    for agent in model.agents:
        row = agent_df.xs(agent.unique_id, level="AgentID").iloc[-1]
        assert row["TradingType"] == agent.trading_type != STANDARD
        assert row["ConsumptionType"] == agent.consumption_type == STANDARD
        if isinstance(agent, ConsumerAgent):
            assert agent.trading_type in ("eager_buyer", "bargain_buyer")


# --- Price behavior types ------------------------------------------------------

RETAIL, FEED_IN = TariffConfig().retail_tl_per_kwh, TariffConfig().feed_in_tl_per_kwh
BAND = RETAIL - FEED_IN
SOC_WINDOW = dict(soc_min=0.10, soc_max=0.95)


def type_strategy(name: str) -> TradingStrategy:
    """The strategy MicrogridModel builds for one trading type."""
    model = MicrogridModel(num_prosumers=0, num_consumers=0, seed=0)
    return model._make_strategy(name)


@pytest.mark.parametrize(
    "name, residual, price",
    [
        ("opportunist", 1.0, FEED_IN + 0.9 * BAND),  # ~3.04
        ("cheap_seller", 1.0, FEED_IN + 0.05 * BAND),  # ~1.30
        ("eager_buyer", -1.0, RETAIL),
        ("bargain_buyer", -1.0, RETAIL - 0.9 * BAND),  # ~1.40
    ],
)
@pytest.mark.parametrize("soc", [0.10, 0.525, 0.95])  # fullness 0, 0.5, 1
def test_price_types_quote_the_table_price_at_any_soc(name, residual, price, soc):
    order = type_strategy(name).make_order(
        agent_id=1, residual_kwh=residual, step=0, soc=soc, **SOC_WINDOW
    )
    assert order.price_tl_per_kwh == pytest.approx(price)
    assert FEED_IN <= order.price_tl_per_kwh <= RETAIL


def test_soc_pricing_off_ignores_the_battery_but_keeps_the_share():
    fixed = TradingStrategy(tariff=TariffConfig(), soc_pricing=False)
    for soc in (0.10, 0.525, 0.95):
        ask = fixed.make_order(agent_id=1, residual_kwh=1.0, step=0, soc=soc, **SOC_WINDOW)
        bid = fixed.make_order(agent_id=1, residual_kwh=-1.0, step=0, soc=soc, **SOC_WINDOW)
        assert ask.price_tl_per_kwh == pytest.approx(FEED_IN + 0.25 * BAND)
        assert bid.price_tl_per_kwh == pytest.approx(RETAIL - 0.25 * BAND)
    # Only the price changes: the battery share follows SoC as before.
    standard = TradingStrategy(tariff=TariffConfig())
    for fullness in (0.0, 0.5, 1.0):
        assert fixed.battery_target(2.0, fullness) == standard.battery_target(2.0, fullness)


def test_price_type_prosumer_stores_like_a_standard_one():
    model = empty_model()
    homes = [
        make_prosumer(
            model, type_strategy(name), generation_kwh=1.0, consumption_kwh=0.0,
            battery=make_battery(initial_soc=0.5),
        )
        for name in (STANDARD, "opportunist")
    ]
    for home in homes:
        home.step()
    assert homes[0].battery_flow_kwh == pytest.approx(homes[1].battery_flow_kwh)
    assert homes[0].residual_kwh == pytest.approx(homes[1].residual_kwh)


def test_each_home_gets_its_own_strategy():
    config = SimulationConfig(behavior=BehaviorConfig(trading_share=0.5))
    model = MicrogridModel(config=config, seed=2)
    strategies = [a.strategy for a in model.agents]
    assert len({id(s) for s in strategies}) == len(strategies)
    for agent in model.agents:
        behavior = config.behavior.trading_types[agent.trading_type]
        assert agent.strategy.sell_margin == behavior.sell_margin
        assert agent.strategy.buy_margin == behavior.buy_margin
        assert agent.strategy.soc_pricing == behavior.soc_pricing
    standard = next(a for a in model.agents if a.trading_type == STANDARD).strategy
    default = TradingStrategy(tariff=config.tariff)
    assert (standard.sell_margin, standard.buy_margin, standard.soc_pricing) == (
        default.sell_margin, default.buy_margin, default.soc_pricing,
    )


# --- Night seller ----------------------------------------------------------------

EVENING = 84  # 21:00, inside the 20:00-00:00 window
NIGHT = 12  # 03:00
NOON = 48


def night_home(model, *, generation_kwh, consumption_kwh, soc):
    return make_prosumer(
        model, type_strategy("night_seller"),
        generation_kwh=generation_kwh, consumption_kwh=consumption_kwh,
        battery=make_battery(initial_soc=soc),  # lossless, window [0, 1]
    )


def step_at(model, agent, step):
    model.current_step = step
    agent.step()
    return model.market.orders[-1] if model.market.orders else None


def test_night_seller_discharges_and_sells_high_in_the_window():
    model = empty_model()
    home = night_home(model, generation_kwh=0.2, consumption_kwh=0.0, soc=0.8)
    order = step_at(model, home, EVENING)
    # Power cap: 5 kW x 0.25 h = 1.25 kWh, well below (0.8 - 0.3) x 10.
    assert home.battery_flow_kwh == pytest.approx(-1.25)
    assert order.side is OrderSide.SELL
    assert order.quantity_kwh == pytest.approx(0.2 + 1.25)
    assert order.price_tl_per_kwh == pytest.approx(FEED_IN + 0.7 * BAND)


def test_night_seller_covers_its_own_deficit_first():
    model = empty_model()
    home = night_home(model, generation_kwh=0.0, consumption_kwh=0.5, soc=0.8)
    order = step_at(model, home, EVENING)
    assert home.battery_flow_kwh == pytest.approx(-1.25)
    assert order.side is OrderSide.SELL
    assert order.quantity_kwh == pytest.approx(1.25 - 0.5)


def test_night_seller_keeps_the_reserve_and_buys_below_it():
    model = empty_model()
    near = night_home(model, generation_kwh=0.0, consumption_kwh=0.5, soc=0.32)
    step_at(model, near, EVENING)
    # Only 0.02 x 10 kWh lies above the reserve: it covers part of the
    # deficit, the rest is bought.
    assert near.battery_flow_kwh == pytest.approx(-0.2)
    assert model.market.orders[-1].side is OrderSide.BUY
    assert model.market.orders[-1].quantity_kwh == pytest.approx(0.3)
    below = night_home(model, generation_kwh=0.0, consumption_kwh=0.5, soc=0.25)
    order = step_at(model, below, EVENING)
    assert below.battery_flow_kwh == 0.0
    assert order.side is OrderSide.BUY and order.quantity_kwh == pytest.approx(0.5)


def test_night_seller_stores_the_whole_surplus_outside_the_window():
    model = empty_model()
    home = night_home(model, generation_kwh=1.0, consumption_kwh=0.0, soc=0.5)
    assert step_at(model, home, NOON) is None
    assert home.battery_flow_kwh == pytest.approx(1.0)  # standard: 0.5 x 1.0
    # What does not fit is sold at the standard SoC price.
    big = night_home(model, generation_kwh=2.0, consumption_kwh=0.0, soc=0.5)
    order = step_at(model, big, NOON)
    assert big.battery_flow_kwh == pytest.approx(1.25)
    assert order.quantity_kwh == pytest.approx(0.75)
    assert order.price_tl_per_kwh == pytest.approx(type_strategy(STANDARD).sell_price(fullness=0.5))


def test_night_seller_follows_the_standard_rule_for_a_night_deficit():
    model = empty_model()
    night = night_home(model, generation_kwh=0.0, consumption_kwh=0.4, soc=0.6)
    standard = make_prosumer(
        model, type_strategy(STANDARD), generation_kwh=0.0, consumption_kwh=0.4,
        battery=make_battery(initial_soc=0.6),
    )
    step_at(model, night, NIGHT)
    night_order = model.market.orders[-1]
    step_at(model, standard, NIGHT)
    standard_order = model.market.orders[-1]
    assert night.battery_flow_kwh == pytest.approx(standard.battery_flow_kwh)
    assert night_order.price_tl_per_kwh == pytest.approx(standard_order.price_tl_per_kwh)


@pytest.mark.parametrize("name", [t for t in TRADING_TYPES if t != STANDARD])
def test_without_an_hour_every_type_keeps_its_hourless_rule(name):
    """hour=None (the default) is the pre-night-seller behavior: night_seller
    then acts exactly like a standard home."""
    strategy = type_strategy(name)
    reference = type_strategy(STANDARD if name == "night_seller" else name)
    for net in (-1.0, 1.0):
        for fullness in (0.0, 0.5, 1.0):
            assert strategy.battery_target(net, fullness) == reference.battery_target(net, fullness)
        kwargs = dict(agent_id=1, residual_kwh=net, step=0, soc=0.5, **SOC_WINDOW)
        assert (
            strategy.make_order(**kwargs).price_tl_per_kwh
            == reference.make_order(**kwargs).price_tl_per_kwh
        )
