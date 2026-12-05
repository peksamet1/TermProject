"""KPIs and step timing in microgrid.metrics (Phase 5, step 5)."""

import math

import pandas as pd
import pytest

from microgrid.config import STANDARD, BehaviorConfig, SimulationConfig
from microgrid.market.base import Order, OrderSide
from microgrid.metrics import (
    BILL_KPIS,
    COMM_KPIS,
    STAGES,
    StageTimer,
    balance_error_kwh,
    bills_by_type,
    comm_kpis,
    community_cost_tl,
    compatible_kwh,
    demand_fill_rate,
    grid_dependence,
    match_rate,
    min_step_match_rate,
    order_volumes,
    reduction_pct,
    run_kpis,
    trade_success_rate,
)
from microgrid.model import MicrogridModel


def _frames():
    """Two steps, two agents; agent 2 is IDLE with a dust residual in step 1."""
    model_df = pd.DataFrame({
        "TotalConsumption": [2.0, 2.0],
        "GridImport": [1.0, 0.0],
        "GridExport": [0.0, 1.0],
        "LocalTradedKwh": [0.5, 0.5],
    })
    index = pd.MultiIndex.from_tuples([(1, 1), (1, 2), (2, 1), (2, 2)], names=["Step", "AgentID"])
    agent_df = pd.DataFrame({
        "Generation": [0.0, 0.0, 3.0, 0.0],
        "Consumption": [1.5, 0.005, 0.5, 0.5],
        "BatteryApplied": [0.0, 0.0, 0.0, 0.0],
        "Residual": [-1.5, -0.005, 2.5, -0.5],
        "State": ["BUYING", "IDLE", "SELLING", "BUYING"],
        "BuyOrder": [1.5, 0.005, 0.0, 0.5],
        "SellOrder": [0.0, 0.0, 2.5, 0.0],
        "CashTL": [-4.0, -0.02, 3.0, -1.5],
    }, index=index)
    return model_df, agent_df


def test_order_volumes_skip_idle_dust():
    _, agent_df = _frames()
    assert order_volumes(agent_df) == pytest.approx((2.0, 2.5))


def test_kpis_on_known_frames():
    model_df, agent_df = _frames()
    assert grid_dependence(model_df) == pytest.approx(0.25)
    assert trade_success_rate(model_df, agent_df) == pytest.approx(2 * 1.0 / 4.5)
    assert demand_fill_rate(model_df, agent_df) == pytest.approx(0.5)
    assert community_cost_tl(agent_df) == pytest.approx(-1.5)  # last step only
    assert reduction_pct(0.25, 0.5) == pytest.approx(50.0)
    assert math.isnan(reduction_pct(0.25, 0.0))


def test_kpis_are_nan_without_volume():
    model_df, agent_df = _frames()
    model_df["TotalConsumption"] = 0.0
    agent_df["State"] = "IDLE"
    assert math.isnan(grid_dependence(model_df))
    assert math.isnan(trade_success_rate(model_df, agent_df))
    assert math.isnan(demand_fill_rate(model_df, agent_df))


def test_balance_error_counts_dust_and_catches_a_gap():
    # Step 1: flow -1.5 (agent 2's -0.005 is dust) vs grid -1.0 -> 0.5 off.
    # Step 2: flow 2.5 - 0.5 = 2.0 vs grid 1.0 -> 1.0 off.
    model_df, agent_df = _frames()
    assert balance_error_kwh(model_df, agent_df) == pytest.approx(1.0)
    model_df["GridImport"] = [1.5, 0.0]
    model_df["GridExport"] = [0.0, 2.0]
    assert balance_error_kwh(model_df, agent_df) == pytest.approx(0.0, abs=1e-12)


@pytest.fixture(scope="module")
def day_runs():
    """One day per in-process backend, KPIs plus the final cash of every agent."""
    out = {}
    for backend in ("logging", "cda"):
        config = SimulationConfig(market_backend=backend, num_days=1)
        with MicrogridModel(config=config) as model:
            model.run()
            out[backend] = (run_kpis(model), sum(a.cash_tl for a in model.agents))
    return out


def test_model_run_balances_and_costs(day_runs):
    for kpis, cash in day_runs.values():
        assert kpis["balance_error_kwh"] < 1e-9
        assert kpis["violations"] == 0
        assert kpis["community_cost_tl"] == pytest.approx(-cash, abs=1e-9)
        assert kpis["sell_volume_kwh"] > 0 and kpis["buy_volume_kwh"] > 0


def test_p2p_beats_the_baseline(day_runs):
    base, _ = day_runs["logging"]
    p2p, _ = day_runs["cda"]
    assert base["trades"] == 0 and base["trade_success_rate"] == 0
    assert p2p["trades"] > 0 and 0 < p2p["trade_success_rate"] <= 1
    assert p2p["grid_dependence"] < base["grid_dependence"]
    assert p2p["community_cost_tl"] < base["community_cost_tl"]
    # Same physics, same profiles: only the market differs.
    assert p2p["generation_kwh"] == base["generation_kwh"]
    assert p2p["consumption_kwh"] == base["consumption_kwh"]


def test_comm_kpis_only_for_zmq(day_runs):
    kpis, _ = day_runs["cda"]
    assert all(kpis[name] is None for name in COMM_KPIS)
    config = SimulationConfig(market_backend="cda_zmq", num_days=1)
    with MicrogridModel(config=config) as model:
        model.run(8)
        comm = comm_kpis(model.market)
    assert comm["status_loss"] == 0 and comm["order_loss"] == 0
    assert comm["trades_confirmed"] == comm["trades_proposed"]
    assert comm["barrier_p50_ms"] is not None


def test_stage_timer_times_every_stage_without_changing_results():
    config = SimulationConfig(num_days=1)
    with MicrogridModel(config=config) as plain:
        plain.run(16)
        expected = plain.datacollector.get_model_vars_dataframe()
    timer = StageTimer()
    with MicrogridModel(config=config) as timed:
        timer.attach(timed)
        timer.run(timed, 16)
        got = timed.datacollector.get_model_vars_dataframe()

    pd.testing.assert_frame_equal(got, expected)
    assert len(timer.step_ms) == 16
    for stage in STAGES:
        assert len(timer.stage_ms[stage]) == 16
    for i, step in enumerate(timer.step_ms):
        assert sum(timer.stage_ms[s][i] for s in STAGES) <= step
    summary = timer.summary()
    assert summary["step_p50_ms"] > 0 and summary["physics_p95_ms"] > 0


@pytest.mark.parametrize("backend", ["logging", "cda"])
def test_costs_and_balance_hold_with_trading_types(backend):
    behavior = BehaviorConfig(trading_share=0.5, consumption_share=0.5)
    config = SimulationConfig(market_backend=backend, num_days=1, behavior=behavior)
    with MicrogridModel(config=config) as model:
        model.run()
        kpis = run_kpis(model)
        cash = sum(a.cash_tl for a in model.agents)
    assert kpis["balance_error_kwh"] < 1e-9
    assert kpis["violations"] == 0
    assert kpis["community_cost_tl"] == pytest.approx(-cash, abs=1e-9)


# --- Match rate and per-type bills -----------------------------------------


def _book(*orders: tuple[str, float, float]) -> list[Order]:
    """(side, kWh, price) tuples as orders of one step."""
    return [
        Order(agent_id=i, side=OrderSide(side), quantity_kwh=qty, price_tl_per_kwh=price, step=0)
        for i, (side, qty, price) in enumerate(orders)
    ]


@pytest.mark.parametrize(
    "orders, expected",
    [
        # Every bid above every ask: the smaller side.
        ((("BUY", 1.0, 3.0), ("BUY", 0.5, 2.9), ("SELL", 2.0, 1.5)), 1.5),
        # No bid reaches any ask.
        ((("BUY", 1.0, 1.4), ("SELL", 1.0, 3.27)), 0.0),
        # Partly: only the 3.0 bid reaches the 2.0 ask, the 1.0 bid nothing.
        ((("BUY", 0.4, 3.0), ("BUY", 1.0, 1.0), ("SELL", 1.0, 2.0)), 0.4),
        # One side empty.
        ((("BUY", 1.0, 3.0),), 0.0),
        ((), 0.0),
    ],
)
def test_compatible_volume_on_small_books(orders, expected):
    assert compatible_kwh(_book(*orders)) == pytest.approx(expected)


def test_compatible_volume_is_the_maximum_not_a_one_price_clearing():
    # High-to-low against low-to-high stops after 3.0-1.0 (1.5 < 2.0), but
    # 3.0-2.0 and 1.5-1.0 both cross: 2 kWh can be matched.
    book = _book(("BUY", 1.0, 3.0), ("BUY", 1.0, 1.5), ("SELL", 1.0, 1.0), ("SELL", 1.0, 2.0))
    assert compatible_kwh(book) == pytest.approx(2.0)


def test_match_rates_on_known_frames():
    model_df = pd.DataFrame({
        "LocalTradedKwh": [1.0, 0.5, 0.0],
        "CompatibleKwh": [1.0, 1.0, 0.0],  # step 3 has nothing to match
    })
    assert match_rate(model_df) == pytest.approx(0.75)
    assert min_step_match_rate(model_df) == pytest.approx(0.5)
    model_df["CompatibleKwh"] = 0.0
    assert math.isnan(match_rate(model_df))
    assert math.isnan(min_step_match_rate(model_df))


def test_match_rate_is_nan_in_a_run_without_asks():
    config = SimulationConfig(num_days=1, num_prosumers=0, num_consumers=3)
    with MicrogridModel(config=config) as model:
        model.run()
        kpis = run_kpis(model)
    assert kpis["buy_volume_kwh"] > 0 and kpis["sell_volume_kwh"] == 0
    assert math.isnan(kpis["match_rate"])
    assert math.isnan(kpis["min_step_match_rate"])


@pytest.mark.parametrize("backend", ["cda", "cda_zmq"])
def test_match_rate_is_one_with_the_types_off(backend):
    """Plan 1.2: every bid is above every ask, so the CDA matches all it can
    in every step and the order of arrival changes nothing."""
    config = SimulationConfig(num_days=1, market_backend=backend)
    with MicrogridModel(config=config) as model:
        model.run()
        kpis = run_kpis(model)
        model_df = model.datacollector.get_model_vars_dataframe()
    assert kpis["local_traded_kwh"] > 0
    assert kpis["match_rate"] == pytest.approx(1.0, abs=1e-12)
    assert kpis["min_step_match_rate"] == pytest.approx(1.0, abs=1e-12)
    buy = model_df["BuyOrders"]  # every step with both sides traded
    assert ((model_df["CompatibleKwh"] > 0) == ((buy > 0) & (model_df["SellOrders"] > 0))).all()


def test_cda_never_matches_more_than_the_compatible_volume():
    behavior = BehaviorConfig(trading_share=0.5)
    with MicrogridModel(config=SimulationConfig(num_days=1, behavior=behavior)) as model:
        model.run()
        kpis = run_kpis(model)
        model_df = model.datacollector.get_model_vars_dataframe()
    assert (model_df["LocalTradedKwh"] <= model_df["CompatibleKwh"] + 1e-9).all()
    assert 0 < kpis["min_step_match_rate"] <= kpis["match_rate"] <= 1.0 + 1e-12


def test_logging_matches_nothing_of_the_compatible_volume():
    with MicrogridModel(config=SimulationConfig(num_days=1, market_backend="logging")) as model:
        model.run()
        kpis = run_kpis(model)
        model_df = model.datacollector.get_model_vars_dataframe()
    assert model_df["CompatibleKwh"].sum() > 0
    assert kpis["match_rate"] == 0.0


@pytest.mark.parametrize("backend", ["logging", "cda"])
def test_bills_by_type_add_up_to_the_community_cost(backend):
    behavior = BehaviorConfig(consumption_share=0.5, trading_share=0.5)
    config = SimulationConfig(market_backend=backend, num_days=1, behavior=behavior)
    with MicrogridModel(config=config) as model:
        model.run()
        kpis = run_kpis(model)
        agent_df = model.datacollector.get_agent_vars_dataframe()
    final = agent_df.xs(agent_df.index.get_level_values("Step").max(), level="Step")
    bills = bills_by_type(agent_df)
    for axis, column in (("consumption", "ConsumptionType"), ("trading", "TradingType")):
        counts = final[column].value_counts()
        assert len(counts) > 1, axis  # the test needs more than one type
        weighted = sum(counts[name] * bill for name, bill in bills[axis].items())
        assert weighted == pytest.approx(kpis["community_cost_tl"], abs=1e-9), axis
        for name, bill in bills[axis].items():
            assert kpis[f"bill_{axis}_{name}_tl"] == pytest.approx(bill)


def test_bill_columns_are_fixed_and_nan_for_absent_types():
    with MicrogridModel(config=SimulationConfig(num_days=1)) as model:
        model.run()
        kpis = run_kpis(model)
    assert set(BILL_KPIS) <= set(kpis)
    for name in BILL_KPIS:
        standard = name in (f"bill_consumption_{STANDARD}_tl", f"bill_trading_{STANDARD}_tl")
        assert math.isnan(kpis[name]) != standard, name
    # Every household is standard: its mean bill times the count is the total.
    assert 10 * kpis[f"bill_trading_{STANDARD}_tl"] == pytest.approx(kpis["community_cost_tl"])
