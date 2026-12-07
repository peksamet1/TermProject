"""Model-level integration tests: full-day runs, invariants, reproducibility.

The energy-conservation invariant is the main regression guard for Phases 4-5:
whatever changes in the market or the co-simulation, per-step energy balance
must keep holding.
"""

import math
import warnings

import pandas as pd
import pytest

from microgrid.agents.household import ConsumerAgent, ProsumerAgent
from microgrid.config import (
    CONSUMPTION_TYPES,
    STANDARD,
    BehaviorConfig,
    SimulationConfig,
    TradingBehavior,
    in_window,
)
from microgrid.model import MicrogridModel, assign_behaviors

from .conftest import market_grid_net


def test_full_day_runs_without_errors(config):
    model = MicrogridModel(config=config)
    model.run(config.steps_per_day)
    df = model.datacollector.get_model_vars_dataframe()
    assert len(df) == config.steps_per_day


def test_agent_counts_and_types(config):
    model = MicrogridModel(config=config)
    assert len(model.agents_by_type[ProsumerAgent]) == config.num_prosumers
    assert len(model.agents_by_type[ConsumerAgent]) == config.num_consumers


@pytest.mark.parametrize("consumption_share, trading_share", [(0.0, 0.0), (1.0, 0.0), (0.0, 1.0)])
def test_energy_conservation_each_step(config, consumption_share, trading_share):
    """Submitted order net equals grid export - import (local trades cancel).

    Residuals below TradingStrategy.min_order never enter the book, so the
    agent-level residual sum may differ from the market net by at most dust.
    Must hold with every home on a behavior type too.
    """
    from microgrid.market.base import OrderSide

    config.behavior = BehaviorConfig(
        consumption_share=consumption_share, trading_share=trading_share
    )
    model = MicrogridModel(config=config)
    for _ in range(config.steps_per_day):
        model.step()
        step = model.current_step - 1
        orders = model.market.orders_at(step)
        order_net = sum(
            o.quantity_kwh if o.side is OrderSide.SELL else -o.quantity_kwh
            for o in orders
        )
        assert order_net == pytest.approx(
            market_grid_net(model), abs=1e-9
        )
        residual_sum = sum(
            a.generation_kwh - a.consumption_kwh - a.battery_flow_kwh
            for a in model.agents
        )
        # Dust: residuals too small to become orders (|r| < min_order).
        assert residual_sum == pytest.approx(order_net, abs=0.01 * len(model.agents) + 1e-9)


def test_soc_stays_within_bounds(config):
    model = MicrogridModel(config=config)
    model.run(config.steps_per_day)
    agent_df = model.datacollector.get_agent_vars_dataframe()
    socs = agent_df["SoC"].dropna()
    assert (socs >= config.battery.soc_min - 1e-9).all()
    assert (socs <= config.battery.soc_max + 1e-9).all()


def test_daytime_sells_evening_buys(config):
    """Sanity check on emergent behavior: sell orders happen around noon,
    buy orders dominate the evening peak."""
    model = MicrogridModel(config=config)
    model.run(config.steps_per_day)
    df = model.datacollector.get_model_vars_dataframe()

    noon_window = df.iloc[44:56]  # 11:00 - 14:00
    evening_window = df.iloc[76:88]  # 19:00 - 22:00
    assert noon_window["SellOrders"].sum() > 0
    assert evening_window["BuyOrders"].sum() > 0
    assert evening_window["BuyOrders"].sum() > evening_window["SellOrders"].sum()


@pytest.mark.parametrize("share", [0.0, 0.5])
def test_same_seed_reproducible(share):
    def run_once() -> list[float]:
        config = SimulationConfig(
            behavior=BehaviorConfig(consumption_share=share, trading_share=share)
        )
        model = MicrogridModel(config=config, seed=123)
        model.run(48)
        return model.datacollector.get_model_vars_dataframe()["TotalGeneration"].tolist()

    assert run_once() == pytest.approx(run_once())


def test_datacollector_reports_all_measures(config):
    model = MicrogridModel(config=config)
    model.run(4)
    df = model.datacollector.get_model_vars_dataframe()
    for column in (
        "TotalGeneration",
        "TotalConsumption",
        "GridImport",
        "GridExport",
        "LocalTradedKwh",
        "LocalTradeCount",
        "AvgTradePrice",
        "BuyOrders",
        "SellOrders",
        "AvgProsumerSoC",
    ):
        assert column in df.columns


def test_keyword_overrides_win_over_config():
    model = MicrogridModel(num_prosumers=2, num_consumers=1, seed=1)
    assert len(model.agents_by_type[ProsumerAgent]) == 2
    assert len(model.agents_by_type[ConsumerAgent]) == 1


# --- Behavior diversity ----------------------------------------------------

# Seed 42, summer (day 172), 6 prosumers + 4 consumers, one day. With both
# shares at 0 the run must produce exactly these values. First recorded on
# main df443f8, before BehaviorConfig existed; re-recorded on purpose for each
# calibration stage (Kalibrasyon Planı). Aşama 2, PV table: generation fell by
# 5.10 / 6.4 * 0.9 / 0.877 = 0.8175 exactly, consumption did not move, so the
# random stream is the same. Aşama 3, EPİAŞ load curve with per-home level,
# shift and activities: every number moves (the level draw is lognormal now).
# Aşama 5, retail 3.24: only the money moved (cost and CashTL); every energy
# value and the trade count stayed the same.
GOLDEN_KPIS = {
    "cda": {
        "generation_kwh": 153.53567668859557, "consumption_kwh": 65.86366432496314,
        "grid_import_kwh": 15.445109769770262, "grid_export_kwh": 82.73025896013876,
        "local_traded_kwh": 17.212127409305456, "trades": 271,
        "buy_volume_kwh": 32.65723717907572, "sell_volume_kwh": 99.94238636944421,
        "grid_dependence": 0.23450122200255985, "trade_success_rate": 0.25961050188060775,
        "demand_fill_rate": 0.5270539977072427, "community_cost_tl": -47.97192270446826,
        "violations": 0, "fallback_import_kwh": 0.0,
        "fallback_export_kwh": 0.0, "fade_loss_kwh": 0.0,
    },
    "logging": {
        "generation_kwh": 153.53567668859557, "consumption_kwh": 65.86366432496314,
        "grid_import_kwh": 32.65723717907572, "grid_export_kwh": 99.9423863694442,
        "local_traded_kwh": 0.0, "trades": 0,
        "buy_volume_kwh": 32.65723717907572, "sell_volume_kwh": 99.94238636944421,
        "grid_dependence": 0.49583085778448294, "trade_success_rate": 0.0,
        "demand_fill_rate": 0.0, "community_cost_tl": -12.859182789485107,
        "violations": 0, "fallback_import_kwh": 0.0,
        "fallback_export_kwh": 0.0, "fade_loss_kwh": 0.0,
    },
}  # fmt: skip
# Per agent and column: (sum over the day, step 48 at 12:00, step 80 at 20:00).
# Backend independent except CashTL.
GOLDEN_AGENTS = {
    "Prosumer-1": {
        "Generation": (27.839593292491166, 0.7852377091781659, 0.0715136037540122),
        "Consumption": (4.705174052398316, 0.12683031806134773, 0.03658351342128963),
        "Residual": (19.14239979301004, 0.5284014779450622, 0.033744425610085414),
        "SoC": (68.16958212157044, 0.7944969574191408, 0.921260141229248),
    },
    "Prosumer-3": {
        "Generation": (21.33855842174753, 0.6253856421552406, 0.05399175011821045),
        "Consumption": (4.488437553507591, 0.035055452575293286, 0.03608614417288819),
        "Residual": (13.958351959602814, 0.4414609998555975, 0.01674998736903992),
        "SoC": (66.12995500705065, 0.7497707395712817, 0.8952510735284244),
    },
    "Consumer-7": {
        "Generation": (0.0, 0.0, 0.0),
        "Consumption": (6.692974604535446, 0.05773856345258041, 0.043571158959289966),
        "Residual": (-6.692974604535446, -0.05773856345258041, -0.043571158959289966),
        "SoC": (math.nan, math.nan, math.nan),
    },
}
GOLDEN_CASH = {
    "cda": {
        "Prosumer-1": (949.8882194265088, 7.344546983123484, 25.075609238734682),
        "Prosumer-3": (697.4560300271394, 5.518103604968817, 17.532615021262043),
        "Consumer-7": (-860.6210121251256, -9.64742948573935, -14.06384852753472),
    },
    "logging": {
        "Prosumer-1": (789.6578779164425, 5.531531501182215, 21.508343363143414),
        "Prosumer-3": (633.7727407034565, 4.568848078808311, 16.32127323551192),
        "Consumer-7": (-1074.7461409704968, -11.74520260896728, -18.94727885889936),
    },
}
GOLDEN_STEPS = (48, 80)
# Tight enough to catch any shift of the random stream, loose enough for
# last-bit differences of another platform's libm.
GOLDEN_REL = 1e-12


def _golden_config(backend: str, **behavior) -> SimulationConfig:
    return SimulationConfig(
        num_days=1,
        num_prosumers=6,
        num_consumers=4,
        start_day_of_year=172,
        seed=42,
        market_backend=backend,
        behavior=BehaviorConfig(**behavior),
    )


def _series_summary(agent_df, label: str, column: str) -> tuple[float, ...]:
    values = agent_df[agent_df["Label"] == label][column].to_numpy()
    return (float(values.sum()), *(float(values[i]) for i in GOLDEN_STEPS))


@pytest.mark.parametrize("backend", ["cda", "logging"])
def test_behavior_off_matches_golden(backend):
    from microgrid.metrics import run_kpis

    with MicrogridModel(config=_golden_config(backend)) as model:
        model.run()
        kpis = run_kpis(model)
        agent_df = model.datacollector.get_agent_vars_dataframe()

    for name, expected in GOLDEN_KPIS[backend].items():
        assert kpis[name] == pytest.approx(expected, rel=GOLDEN_REL, abs=1e-12), name
    assert kpis["balance_error_kwh"] <= 1e-9
    assert set(agent_df["ConsumptionType"]) == {STANDARD}
    assert set(agent_df["TradingType"]) == {STANDARD}
    for label, columns in GOLDEN_AGENTS.items():
        for column, expected in columns.items():
            got = _series_summary(agent_df, label, column)
            assert got == pytest.approx(expected, rel=GOLDEN_REL, nan_ok=True), (label, column)
        got = _series_summary(agent_df, label, "CashTL")
        assert got == pytest.approx(GOLDEN_CASH[backend][label], rel=GOLDEN_REL), label


def _types(model) -> list[tuple[str, str]]:
    agents = sorted(model.agents, key=lambda a: a.unique_id)
    return [(a.consumption_type, a.trading_type) for a in agents]


def test_behavior_assignment_reproducible():
    def build() -> list[tuple[str, str]]:
        config = SimulationConfig(
            behavior=BehaviorConfig(consumption_share=0.5, trading_share=0.5)
        )
        return _types(MicrogridModel(config=config, seed=7))

    first = build()
    assert first == build()
    # 10 homes x 0.5 -> 5 per axis.
    assert sum(c != STANDARD for c, _ in first) == 5
    assert sum(t != STANDARD for _, t in first) == 5


def test_behavior_axes_use_independent_streams():
    homes = [(True, True)] * 6 + [(False, False)] * 4
    trading_only = assign_behaviors(BehaviorConfig(trading_share=0.5), homes, seed=3)
    both = assign_behaviors(
        BehaviorConfig(consumption_share=0.5, trading_share=0.5), homes, seed=3
    )
    assert [t for _, t in trading_only] == [t for _, t in both]


def test_behavior_does_not_touch_model_rng():
    """Assigning types draws nothing from model.rng: every standard home
    reads the same profile values as in a run without behavior types."""

    def run(**behavior):
        config = _golden_config("cda", **behavior)
        with MicrogridModel(config=config) as model:
            model.run()
            return _types(model), model.datacollector.get_agent_vars_dataframe()

    _, off = run()
    types, on = run(consumption_share=0.5, trading_share=0.5)
    assert any(c != STANDARD for c, _ in types)
    standard_ids = [i + 1 for i, (c, _) in enumerate(types) if c == STANDARD]
    assert standard_ids
    for agent_id in standard_ids:
        for column in ("Generation", "Consumption"):
            got = on.xs(agent_id, level="AgentID")[column].tolist()
            assert got == off.xs(agent_id, level="AgentID")[column].tolist()


@pytest.mark.parametrize(
    "kwargs",
    [
        {"consumption_share": -0.1},
        {"trading_share": 1.5},
        {"trading_share": math.nan},
        {"trading_weights": {"opportunist": -1.0}},
        {"trading_weights": {"no_such_type": 1.0}},
        {"consumption_weights": {STANDARD: 1.0}},
        {"trading_share": 0.2, "trading_weights": {"opportunist": 0.0}},
        {"trading_types": {STANDARD: TradingBehavior()}},
    ],
)
def test_behavior_config_validation(kwargs):
    with pytest.raises(ValueError):
        BehaviorConfig(**kwargs)


@pytest.mark.parametrize(
    "field, value",
    [
        ("window_start_hour", 24.0),
        ("window_end_hour", -1.0),
        ("sell_margin", 1.2),
        ("buy_margin", -0.1),
        ("reserve_soc", 1.5),
    ],
)
def test_behavior_type_parameters_are_validated(field, value):
    behavior = BehaviorConfig()
    setattr(behavior.trading_types["night_seller"], field, value)
    with pytest.raises(ValueError):
        behavior.validate()


def test_model_rejects_a_behavior_config_edited_after_construction():
    config = SimulationConfig()
    config.behavior.trading_share = 2.0
    with pytest.raises(ValueError):
        MicrogridModel(config=config)


def test_behavior_share_too_small_warns_and_assigns_nothing():
    homes = [(True, True)] * 6 + [(False, False)] * 4
    with pytest.warns(UserWarning, match="selects no household"):
        result = assign_behaviors(BehaviorConfig(trading_share=0.04), homes, seed=1)
    assert result == [(STANDARD, STANDARD)] * 10


def test_consumption_types_are_skipped_with_csv_profiles():
    homes = [(True, True)] * 6 + [(False, False)] * 4
    with pytest.warns(UserWarning, match="synthetic profiles only"):
        result = assign_behaviors(
            BehaviorConfig(consumption_share=1.0), homes, seed=1, synthetic_profiles=False
        )
    assert result == [(STANDARD, STANDARD)] * 10


def test_behavior_off_assigns_without_warnings():
    homes = [(True, True)] * 6 + [(False, False)] * 4
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        result = assign_behaviors(BehaviorConfig(), homes, seed=None)
    assert result == [(STANDARD, STANDARD)] * 10


@pytest.mark.parametrize("name", [t for t in CONSUMPTION_TYPES if t != STANDARD])
def test_consumption_type_sets_the_profile_parameters(name):
    config = SimulationConfig(
        behavior=BehaviorConfig(consumption_share=1.0, consumption_weights={name: 1.0})
    )
    model = MicrogridModel(config=config)
    behavior = config.behavior.consumption_types[name]
    for agent in model.agents:
        profile = agent.consumption_profile
        assert agent.consumption_type == name
        assert profile.scale > 0
        own_shift = profile.shift_hours - behavior.shift_hours
        assert abs(own_shift) <= config.home_spread.shift_hours
        assert own_shift / config.step_hours == round(own_shift / config.step_hours)
        assert profile.event_share == config.home_spread.event_share
        assert profile.events_per_day == config.home_spread.events_per_day
        assert profile.window_start_hour == behavior.window_start_hour
        assert profile.window_end_hour == behavior.window_end_hour
        assert profile.window_factor == behavior.window_factor
        assert profile.extra_peak_kw == behavior.extra_peak_kw
        assert profile.extra_peak_hour == behavior.extra_peak_hour
        assert profile.extra_peak_sigma_hours == behavior.extra_peak_sigma_hours


def test_consumption_types_keep_the_per_home_draws():
    """A typed home draws the same level, shift and activities as in a run
    without types; only the type's factor multiplies the level (low_usage:
    x0.65) and its shift adds to the home's (night_shift: +9 h)."""
    off = MicrogridModel(config=_golden_config("cda"))
    on = MicrogridModel(
        config=_golden_config(
            "cda", consumption_share=1.0, consumption_weights={"low_usage": 1.0}
        )
    )
    for a, b in zip(
        sorted(off.agents, key=lambda x: x.unique_id), sorted(on.agents, key=lambda x: x.unique_id)
    ):
        assert b.consumption_profile.scale == a.consumption_profile.scale * 0.65
        assert b.consumption_profile.shift_hours == a.consumption_profile.shift_hours
        assert b.consumption_profile.event_entropy == a.consumption_profile.event_entropy
    night = MicrogridModel(
        config=_golden_config(
            "cda", consumption_share=1.0, consumption_weights={"night_shift": 1.0}
        )
    )
    for a, b in zip(
        sorted(off.agents, key=lambda x: x.unique_id), sorted(night.agents, key=lambda x: x.unique_id)
    ):
        assert b.consumption_profile.shift_hours == a.consumption_profile.shift_hours + 9.0


def test_home_spread_draws_move_no_other_number():
    """Shift and activities come from a stream of their own and the level is
    one draw per home whatever its spread: changing them leaves the PV and
    the trading types where they were."""
    from microgrid.config import HomeSpreadConfig

    def build(spread):
        config = _golden_config("cda", trading_share=0.5)
        config.home_spread = spread
        return MicrogridModel(config=config)

    base = build(HomeSpreadConfig())
    other = build(HomeSpreadConfig(level_cv=0.0, shift_hours=3.0, event_share=0.0))
    for a, b in zip(
        sorted(base.agents, key=lambda x: x.unique_id), sorted(other.agents, key=lambda x: x.unique_id)
    ):
        assert a.trading_type == b.trading_type
        if isinstance(a, ProsumerAgent):
            assert a.solar_profile.peak_kw == b.solar_profile.peak_kw
        assert b.consumption_profile.scale == 1.0
    with pytest.raises(ValueError):
        HomeSpreadConfig(event_share=0.3, events_per_day=0)
    with pytest.raises(ValueError):
        HomeSpreadConfig(shift_hours=12.0)



@pytest.mark.parametrize("backend", ["cda", "logging"])
def test_night_seller_never_sells_into_its_reserve(backend):
    """Inside 20:00-00:00 a night seller's SoC never ends a step below
    reserve_soc (or soc_min), and it does discharge there."""
    config = _golden_config(
        backend, trading_share=1.0, trading_weights={"night_seller": 1.0}
    )
    behavior = config.behavior.trading_types["night_seller"]
    with MicrogridModel(config=config) as model:
        model.run()
        agent_df = model.datacollector.get_agent_vars_dataframe()
        model_df = model.datacollector.get_model_vars_dataframe()
    sellers = agent_df[agent_df["TradingType"] == "night_seller"]
    assert len(sellers) > 0
    assert model_df["ConstraintViolations"].sum() == 0
    assert (sellers["SoC"] >= config.battery.soc_min - 1e-9).all()
    # Agent rows are keyed by Mesa time: row t holds step t - 1 (hour of its start).
    hour = (sellers.index.get_level_values("Step") - 1) % config.steps_per_day * config.step_hours
    inside = [in_window(h, behavior.window_start_hour, behavior.window_end_hour) for h in hour]
    window = sellers[inside]
    assert (window["SoC"] >= behavior.reserve_soc - 1e-9).all()
    assert (window["BatteryFlow"] < 0).any()


# --- Development panel (app.py) --------------------------------------------


@pytest.fixture
def panel(monkeypatch):
    """app.py, imported without a server. Solara's usage statistics are
    switched off anyway: the project sends no traffic beyond 127.0.0.1."""
    monkeypatch.setenv("SOLARA_TELEMETRY_MIXPANEL_ENABLE", "False")
    import app

    return app


def test_panel_model_at_zero_shares_is_the_standard_run(panel):
    kwargs = dict(num_prosumers=6, num_consumers=4, seed=42, market_backend="cda")
    with panel.PanelModel(consumption_share=0.0, trading_share=0.0, **kwargs) as shown:
        shown.run(96)
        got = shown.datacollector.get_model_vars_dataframe()
    with MicrogridModel(**kwargs) as plain:
        plain.run(96)
        expected = plain.datacollector.get_model_vars_dataframe()
    pd.testing.assert_frame_equal(got, expected)


def test_panel_model_assigns_the_same_types_as_the_config(panel):
    shown = panel.PanelModel(consumption_share=0.5, trading_share=0.5, seed=42)
    behavior = BehaviorConfig(consumption_share=0.5, trading_share=0.5)
    direct = MicrogridModel(config=SimulationConfig(seed=42, behavior=behavior))
    assert _types(shown) == _types(direct)
    assert any(pair != (STANDARD, STANDARD) for pair in _types(shown))


def test_panel_sliders_are_model_keywords(panel):
    from mesa.visualization.solara_viz import _check_model_params

    _check_model_params(panel.PanelModel(), panel.model_params)  # raises on a bad name
    for name in ("consumption_share", "trading_share"):
        assert panel.model_params[name]["value"] == 0.0
    assert set(panel.model_params["market_backend"]["values"]) == {"cda", "logging"}


def test_panel_labels_only_non_standard_homes(panel):
    assert panel.types_text(STANDARD, STANDARD) == ""
    text = panel.types_text("home_office", "night_seller")
    assert "home office" in text and "night seller" in text


def test_saved_analysis_shows_the_behavior_plots(panel, monkeypatch, tmp_path):
    shown = []
    monkeypatch.setattr(panel.solara, "Image", lambda path: shown.append(path.name))
    monkeypatch.setattr(panel.solara, "Markdown", lambda text: shown.append(text))
    for name in ("sensitivity_trading_share.png", "sensitivity_margin.png", "behavior_bills.png"):
        (tmp_path / name).touch()

    panel._sensitivity_images(tmp_path)

    assert shown == [
        "**Sensitivity**",
        "Share with a trading type",
        "sensitivity_trading_share.png",
        "Standard trader margin",
        "sensitivity_margin.png",
        "**Bill per behavior type**",
        "behavior_bills.png",
    ]


def test_saved_analysis_lists_every_sweep_plot(panel):
    from experiments.analyze import SWEEPS

    assert {name for name, _ in panel._SENSITIVITY} == {f"sensitivity_{sweep}.png" for sweep in SWEEPS}


# --- Edge cases with a known real-world answer (Model Doğrulama Planı, Aşama 4)


def _edge_run(backend: str, **settings) -> dict:
    from microgrid.metrics import run_kpis

    config = SimulationConfig(num_days=1, start_day_of_year=172, seed=42, market_backend=backend)
    for name, value in settings.items():
        setattr(config, name, value)
    with MicrogridModel(config=config) as model:
        model.run()
        return run_kpis(model)


def test_without_sun_there_is_nothing_to_trade():
    """PV 0: no seller, so no local trade, and P2P leaves the dependence
    exactly where the baseline has it."""
    baseline, p2p = _edge_run("logging", pv_peak_kw=0.0), _edge_run("cda", pv_peak_kw=0.0)
    assert p2p["generation_kwh"] == 0.0
    assert p2p["local_traded_kwh"] == 0.0 and p2p["trades"] == 0
    assert p2p["grid_dependence"] == pytest.approx(baseline["grid_dependence"])
    assert p2p["community_cost_tl"] == pytest.approx(baseline["community_cost_tl"])


def test_a_zero_band_moves_energy_but_no_money():
    """Retail = feed-in: every order is priced at 1.20, the books still cross,
    so the energy is what it is at the default tariff, but nobody saves."""
    from microgrid.config import TariffConfig

    flat = TariffConfig(feed_in_tl_per_kwh=1.20, retail_tl_per_kwh=1.20)
    baseline, p2p = _edge_run("logging", tariff=flat), _edge_run("cda", tariff=flat)
    default = _edge_run("cda")
    assert p2p["local_traded_kwh"] > 0
    assert p2p["local_traded_kwh"] == pytest.approx(default["local_traded_kwh"], rel=1e-9)
    assert p2p["grid_dependence"] == pytest.approx(default["grid_dependence"], rel=1e-9)
    assert baseline["community_cost_tl"] - p2p["community_cost_tl"] == pytest.approx(0.0, abs=1e-9)


def test_a_community_of_consumers_cannot_trade():
    """No prosumer: no seller, no trade, every kWh comes from the grid."""
    p2p = _edge_run("cda", num_prosumers=0, num_consumers=10)
    assert p2p["local_traded_kwh"] == 0.0 and p2p["trades"] == 0
    assert p2p["grid_dependence"] == pytest.approx(1.0)


def test_a_prosumer_cannot_have_a_zero_battery():
    """Every prosumer gets a battery; 0 kWh is refused when the model is
    built, so "no battery" is not a scenario of the Python model."""
    from microgrid.config import BatteryConfig

    with pytest.raises(ValueError, match="capacity_kwh must be positive"):
        MicrogridModel(config=SimulationConfig(battery=BatteryConfig(capacity_kwh=0.0)))
