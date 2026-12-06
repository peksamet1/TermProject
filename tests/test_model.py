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
# random stream is the same.
GOLDEN_KPIS = {
    "cda": {
        "generation_kwh": 153.53567668859557, "consumption_kwh": 70.75239465742645,
        "grid_import_kwh": 19.562731788256052, "grid_export_kwh": 86.83925003435529,
        "local_traded_kwh": 12.19269075547373, "trades": 258,
        "buy_volume_kwh": 31.755422543729786, "sell_volume_kwh": 99.03194078982901,
        "grid_dependence": 0.276495684463772, "trade_success_rate": 0.186450593462575,
        "demand_fill_rate": 0.3839561806706684, "community_cost_tl": -35.45363464104883,
        "violations": 0, "fallback_import_kwh": 0.0,
        "fallback_export_kwh": 0.0, "fade_loss_kwh": 0.0,
    },
    "logging": {
        "generation_kwh": 153.53567668859557, "consumption_kwh": 70.75239465742645,
        "grid_import_kwh": 31.75542254372978, "grid_export_kwh": 99.03194078982901,
        "local_traded_kwh": 0.0, "trades": 0,
        "buy_volume_kwh": 31.755422543729786, "sell_volume_kwh": 99.03194078982901,
        "grid_dependence": 0.4488247033543564, "trade_success_rate": 0.0,
        "demand_fill_rate": 0.0, "community_cost_tl": -7.41044590345928,
        "violations": 0, "fallback_import_kwh": 0.0,
        "fallback_export_kwh": 0.0, "fade_loss_kwh": 0.0,
    },
}  # fmt: skip
# Per agent and column: (sum over the day, step 48 at 12:00, step 80 at 20:00).
# Backend independent except CashTL.
GOLDEN_AGENTS = {
    "Prosumer-1": {
        "Generation": (27.839593292491166, 0.7852377091781659, 0.0715136037540122),
        "Consumption": (6.1483646958836715, 0.025399206282214898, 0.1483863102302556),
        "Residual": (18.690872728603082, 0.6097341813764885, -0.003400843145227178),
        "SoC": (67.55126337909155, 0.7963250407880736, 0.904651523870147),
    },
    "Prosumer-3": {
        "Generation": (21.33855842174753, 0.6253856421552406, 0.05399175011821045),
        "Consumption": (8.400147856931419, 0.038069239782496656, 0.2043867049082985),
        "Residual": (10.896991817172824, 0.4055670751892431, -0.018409884140679317),
        "SoC": (62.40695931158864, 0.7042040124791094, 0.8320389493018134),
    },
    "Consumer-7": {
        "Generation": (0.0, 0.0, 0.0),
        "Consumption": (7.075865599970061, 0.03647833613486134, 0.16155669088504343),
        "Residual": (-7.075865599970061, -0.03647833613486134, -0.16155669088504343),
        "SoC": (math.nan, math.nan, math.nan),
    },
}
GOLDEN_CASH = {
    "cda": {
        "Prosumer-1": (977.613724487551, 8.110267857894616, 24.096753527981893),
        "Prosumer-3": (444.98970496203145, 2.5913944197864414, 12.923973146616563),
        "Consumer-7": (-782.9461858980806, -7.968154905865565, -14.219809481495393),
    },
    "logging": {
        "Prosumer-1": (854.2197122668831, 6.364266687707169, 21.709584928520812),
        "Prosumer-3": (399.29264293402275, 1.9401600033157975, 11.978519564667305),
        "Consumer-7": (-970.9541921545982, -9.874558435061074, -18.577730829959226),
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
    from microgrid.profiles.consumption import EVENING_PEAK_KW, MORNING_PEAK_KW

    config = SimulationConfig(
        behavior=BehaviorConfig(consumption_share=1.0, consumption_weights={name: 1.0})
    )
    model = MicrogridModel(config=config)
    behavior = config.behavior.consumption_types[name]
    for agent in model.agents:
        profile = agent.consumption_profile
        assert agent.consumption_type == name
        assert 0.7 * behavior.scale <= profile.scale <= 1.3 * behavior.scale
        assert profile.morning_peak_kw == MORNING_PEAK_KW * behavior.morning_peak_factor
        assert profile.evening_peak_kw == EVENING_PEAK_KW * behavior.evening_peak_factor
        assert profile.window_start_hour == behavior.window_start_hour
        assert profile.window_end_hour == behavior.window_end_hour
        assert profile.window_factor == behavior.window_factor
        assert profile.extra_peak_kw == behavior.extra_peak_kw
        assert profile.extra_peak_hour == behavior.extra_peak_hour
        assert profile.extra_peak_sigma_hours == behavior.extra_peak_sigma_hours


def test_consumption_types_keep_the_per_home_scale_draw():
    """A typed home draws the same 0.7-1.3 scale as in a run without types;
    only the type factor multiplies it (low_usage: x0.6)."""
    off = MicrogridModel(config=_golden_config("cda"))
    on = MicrogridModel(
        config=_golden_config(
            "cda", consumption_share=1.0, consumption_weights={"low_usage": 1.0}
        )
    )
    for a, b in zip(
        sorted(off.agents, key=lambda x: x.unique_id), sorted(on.agents, key=lambda x: x.unique_id)
    ):
        assert b.consumption_profile.scale == a.consumption_profile.scale * 0.6



@pytest.mark.parametrize("backend", ["cda", "logging"])
def test_night_seller_never_sells_into_its_reserve(backend):
    """Inside 18:00-23:00 a night seller's SoC never ends a step below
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
    window = sellers[(hour >= behavior.window_start_hour) & (hour < behavior.window_end_hour)]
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
