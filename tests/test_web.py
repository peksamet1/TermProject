"""web/index.html engine against the Python model.

The page re-implements the rules in JavaScript (Architecture 7, ``web/``
exception) and draws its own random numbers, so the same seed gives other
numbers there by design. These tests take the randomness out instead: a
Python run is recorded as a trace (each home's generation and consumption per
step, and the order in which the homes sent their orders), the page's engine
replays that trace in Node, and every step must agree: orders, trades, cash,
SoC, grid volumes, battery fallback, fade and violations.

The Python model is the reference. A difference is fixed in the page, never
in ``microgrid/``. Skipped without Node, so a Python-only setup still runs
the suite.
"""

from __future__ import annotations

import dataclasses
import json
import math
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from microgrid.agents.household import ProsumerAgent
from microgrid.config import (
    BATTERY_TRADING_TYPES,
    CONSUMPTION_TYPES,
    SELLER_TRADING_TYPES,
    STANDARD,
    TRADING_TYPES,
    BehaviorConfig,
    SimulationConfig,
    TariffConfig,
    in_window,
)
from microgrid.market.base import Order, OrderSide
from microgrid.metrics import compatible_kwh, run_kpis
from microgrid.model import MicrogridModel

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js is not installed")

PAGE = Path(__file__).resolve().parent.parent / "web" / "index.html"
ENGINE_BEGIN = "/* ================= ENGINE BEGIN"
ENGINE_END = "/* ================= ENGINE END ================= */"
# Python's and V8's float math may round the last digit differently.
TOL = 1e-9

# Cuts the engine block out of the page and runs one function body against
# it, with ``engine`` (the block's names) and ``input`` in scope. JSON in,
# JSON out; a thrown error comes back as {"error": message}.
ENGINE_NAMES = (
    "simulate", "assignBehaviors", "CONSUMPTION_TYPES", "TRADING_TYPES",
    "SELLER_TRADING_TYPES", "BATTERY_TRADING_TYPES", "BEHAVIOR_WEIGHTS", "loadSeries",
    "kpis", "compatibleKwh", "EPIAS_ISTANBUL_HOURLY_SHARE", "DAILY_KWH", "DEFAULT_MONTH",
    "HOME_SPREAD", "homeDraws", "solarSeries", "KWH_PER_KWP", "MEAN_CLOUD",
)
RUNNER = r"""
const fs = require("fs");
const [page, begin, end, names] = process.argv.slice(2);
const html = fs.readFileSync(page, "utf8");
const block = html.slice(html.indexOf(begin), html.indexOf(end));
const engine = new Function(block + "\nreturn {" + names + "};")();
const { body, input } = JSON.parse(fs.readFileSync(0, "utf8"));
let out;
try { out = { value: new Function("engine", "input", body)(engine, input) }; }
catch (e) { out = { error: String(e.message) }; }
process.stdout.write(JSON.stringify(out));
"""
SIMULATE = """
const run = engine.simulate(input.scenario, input.backend, null, input.trace);
return {
  kpis: engine.kpis(run),
  maxBalErr: run.maxBalErr,
  violTotal: run.violTotal,
  types: run.agents.map((a) => [a.consumptionType, a.tradingType]),
  steps: run.steps.map((st) => ({
    imp: st.imp, exp: st.exp, local: st.local, n: st.n,
    fbI: st.fbI, fbE: st.fbE, fade: st.fade, viol: st.viol, compat: st.compat,
    orders: st.orders.map((o) => [o.a, o.side, o.q, o.p]),
    trades: st.trades.map((tr) => [tr.b, tr.s, tr.q, tr.p]),
    agents: st.ag.map((r) => [r.cash, r.soc, r.res, r.flow, r.applied]),
  })),
};
"""


def _scenario(config: SimulationConfig, agents: list) -> dict:
    """The page's scenario for the same community: households in the
    Python creation order, so index i is the i-th agent by unique_id. PV size
    and load scale matter only without a trace."""
    battery, tariff = config.battery, config.tariff
    # The standard type's margins are the page's community margins.
    standard = config.behavior.trading_types[STANDARD]
    return {
        "config": {
            "days": config.num_days,
            "startDay": config.start_day_of_year,
            "seed": config.seed,
            "stepsPerDay": config.steps_per_day,
            "feedIn": tariff.feed_in_tl_per_kwh,
            "retail": tariff.retail_tl_per_kwh,
            "sellMargin": standard.sell_margin,
            "buyMargin": standard.buy_margin,
            "minOrder": agents[0].strategy.min_order_kwh,
            "batt": {
                "maxChargeKw": battery.max_charge_kw,
                "maxDischargeKw": battery.max_discharge_kw,
                "rte": battery.round_trip_efficiency,
                "socMin": battery.soc_min,
                "socMax": battery.soc_max,
                "initSoc": battery.initial_soc,
                "fade": battery.fade_per_cycle,
            },
        },
        "households": [
            {
                "id": f"H{agent.unique_id}",
                "name": agent.label,
                "type": "prosumer" if isinstance(agent, ProsumerAgent) else "consumer",
                "pvKwp": config.pv_peak_kw if isinstance(agent, ProsumerAgent) else 0,
                "loadScale": 1,
                "battKwh": battery.capacity_kwh if agent.battery is not None else 0,
                "joinDay": 1,
            }
            for agent in agents
        ],
    }


def _python_run(config: SimulationConfig) -> tuple[dict, dict, list[dict], dict]:
    """Run the model and record (scenario, trace, steps, run_kpis). Reads
    attributes only; the model is not changed."""
    with MicrogridModel(config=config) as model:
        agents = sorted(model.agents, key=lambda a: a.unique_id)
        index = {agent.unique_id: i for i, agent in enumerate(agents)}
        trace = {
            "gen": [[] for _ in agents],
            "load": [[] for _ in agents],
            "order": [],
            "types": [[a.consumption_type, a.trading_type] for a in agents],
        }
        steps = []
        for t in range(config.total_steps):
            model.step()
            orders = model.market.orders_at(t)
            trace["order"].append([index[o.agent_id] for o in orders])
            for i, agent in enumerate(agents):
                trace["gen"][i].append(agent.generation_kwh)
                trace["load"][i].append(agent.consumption_kwh)
            steps.append({
                "imp": model.grid_import_kwh,
                "exp": model.grid_export_kwh,
                "local": model.local_traded_kwh,
                "n": model.local_trade_count,
                "fbI": model.fallback_import_kwh,
                "fbE": model.fallback_export_kwh,
                "fade": model.battery_fade_loss_kwh,
                "viol": model.constraint_violations,
                "compat": model.compatible_kwh,
                "orders": [
                    [index[o.agent_id], "buy" if o.side is OrderSide.BUY else "sell",
                     o.quantity_kwh, o.price_tl_per_kwh]
                    for o in orders
                ],
                "trades": [
                    [index[tr.buyer_id], index[tr.seller_id], tr.quantity_kwh, tr.price_tl_per_kwh]
                    for tr in model.market.trades_at(t)
                ],
                "agents": [
                    [a.cash_tl, None if math.isnan(a.soc) else a.soc, a.residual_kwh,
                     a.battery_flow_kwh, a.battery_applied_kwh]
                    for a in agents
                ],
            })
        return _scenario(config, agents), trace, steps, run_kpis(model)


def _engine(body: str, tmp_path: Path, **inputs) -> dict:
    """{"value": ...} or {"error": message} of ``body`` run on the engine."""
    runner = tmp_path / "runner.js"
    runner.write_text(RUNNER)
    done = subprocess.run(
        [NODE, str(runner), str(PAGE), ENGINE_BEGIN, ENGINE_END, ",".join(ENGINE_NAMES)],
        input=json.dumps({"body": body, "input": inputs}),
        capture_output=True, text=True, timeout=120, check=False,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def _web_run(scenario: dict, backend: str, trace: dict | None, tmp_path: Path) -> dict:
    out = _engine(SIMULATE, tmp_path, scenario=scenario, backend=backend, trace=trace)
    assert "error" not in out, out.get("error")
    return out["value"]


def _assert_same(python, web, where: str = "") -> None:
    """Recursive comparison; floats within TOL. Names the first difference."""
    if isinstance(python, dict):
        for key in python:
            _assert_same(python[key], web[key], f"{where}.{key}")
    elif isinstance(python, list):
        assert len(python) == len(web), f"{where}: {len(python)} items in Python, {len(web)} on the page"
        for i, (p, w) in enumerate(zip(python, web)):
            _assert_same(p, w, f"{where}[{i}]")
    elif isinstance(python, float) and web is not None:
        assert abs(python - web) <= TOL, f"{where}: Python {python!r}, page {web!r}"
    else:
        assert python == web, f"{where}: Python {python!r}, page {web!r}"


def _assert_replays(config: SimulationConfig, tmp_path: Path) -> list[dict]:
    scenario, trace, steps, kpis = _python_run(config)
    web = _web_run(scenario, config.market_backend, trace, tmp_path)
    assert web["types"] == trace["types"]
    for t, (python, page) in enumerate(zip(steps, web["steps"], strict=True)):
        _assert_same(python, page, f"step {t}")
    _assert_same_kpis(kpis, web["kpis"])
    return steps


# run_kpis name -> the page's kpis() field.
KPI_FIELDS = {
    "generation_kwh": "gen", "consumption_kwh": "cons",
    "grid_import_kwh": "imp", "grid_export_kwh": "exp",
    "local_traded_kwh": "local", "trades": "n",
    "buy_volume_kwh": "buy", "sell_volume_kwh": "sell",
    "grid_dependence": "dep", "trade_success_rate": "success",
    "demand_fill_rate": "fill", "community_cost_tl": "cost",
    "violations": "violations", "fallback_import_kwh": "fbImp",
    "fallback_export_kwh": "fbExp", "fade_loss_kwh": "fadeLoss",
    "balance_error_kwh": "balErr", "match_rate": "matchRate",
    "min_step_match_rate": "minStepMatchRate",
}


def _assert_same_kpis(python: dict, page: dict) -> None:
    """Every run_kpis value the page has (the comm KPIs are cda_zmq's only).
    A Python nan is a null on the page (JSON has no NaN)."""
    for name, field in KPI_FIELDS.items():
        value = python[name]
        if isinstance(value, float) and math.isnan(value):
            assert page[field] is None, f"{name}: Python nan, page {page[field]!r}"
        else:
            _assert_same(value, page[field], name)
    for axis, types in (("consumption", CONSUMPTION_TYPES), ("trading", TRADING_TYPES)):
        for name in types:
            value = python[f"bill_{axis}_{name}_tl"]
            shown = page["bills"][axis].get(name)
            if math.isnan(value):
                assert shown is None, f"bill {axis} {name}: no such home in Python, page {shown!r}"
            else:
                _assert_same(value, shown, f"bill {axis} {name}")


@pytest.mark.parametrize(
    ("backend", "seed", "start_day"),
    [("cda", 42, 172), ("cda", 43, 355), ("logging", 42, 172)],
)
def test_page_engine_replays_a_python_run(backend, seed, start_day, tmp_path):
    config = SimulationConfig(
        market_backend=backend, seed=seed, start_day_of_year=start_day, num_days=2
    )
    steps = _assert_replays(config, tmp_path)
    if backend == "cda":
        assert sum(step["n"] for step in steps) > 0  # the book did match


def test_page_engine_replays_the_battery_fallback(tmp_path):
    """Heavy fade inside the slot leaves plans short (the setup of
    test_physics' fallback test); the page pays the same grid fallback."""
    config = SimulationConfig(market_backend="cda", num_days=1)
    config.battery.fade_per_cycle = 0.02
    config.battery.soc_min = 0.50
    config.battery.soc_max = 0.55
    config.battery.initial_soc = 0.52
    steps = _assert_replays(config, tmp_path)
    assert sum(step["fbI"] + step["fbE"] for step in steps) > 0  # the case is exercised


def test_page_engine_runs_on_its_own_generators(tmp_path):
    """Without a trace (what the page does in the browser) the books still
    close and no battery leaves its window."""
    scenario, *_ = _python_run(SimulationConfig(num_days=1))
    for backend in ("cda", "logging"):
        run = _web_run(scenario, backend, None, tmp_path)
        assert len(run["steps"]) == 96
        assert run["maxBalErr"] < 1e-9
        assert run["violTotal"] == 0


# --- Behavior types: tables and assignment ---------------------------------


def _homes(*, manual: dict | None = None) -> list[dict]:
    """Six prosumers (the last two without a battery) and four consumers;
    ``manual`` maps a name to its hand-picked (consumption, trading) fields."""
    homes = [
        {"id": f"H{i}", "name": f"Prosumer-{i}", "type": "prosumer", "battKwh": 10 if i <= 4 else 0}
        for i in range(1, 7)
    ] + [{"id": f"C{i}", "name": f"Consumer-{i}", "type": "consumer", "battKwh": 0} for i in range(1, 5)]
    for home in homes:
        home.update((manual or {}).get(home["name"], {}))
    return homes


ASSIGN = """
return engine.assignBehaviors(input.homes, input.behavior, input.seed, new Set(input.csv || []));
"""


def _assign(tmp_path: Path, homes: list[dict], seed: int = 42, csv=(), **shares) -> dict:
    behavior = {"consumptionShare": shares.get("consumption", 0), "tradingShare": shares.get("trading", 0)}
    return _engine(ASSIGN, tmp_path, homes=homes, behavior=behavior, seed=seed, csv=list(csv))


def test_type_tables_match_config_py(tmp_path):
    """The page's tables are copies; any edit to config.py must reach them."""
    tables = _engine(
        "return { consumption: engine.CONSUMPTION_TYPES, trading: engine.TRADING_TYPES,"
        " seller: engine.SELLER_TRADING_TYPES, battery: engine.BATTERY_TRADING_TYPES,"
        " weights: engine.BEHAVIOR_WEIGHTS };",
        tmp_path,
    )["value"]
    default = BehaviorConfig()
    assert list(tables["consumption"]) == list(CONSUMPTION_TYPES)
    assert list(tables["trading"]) == list(TRADING_TYPES)
    assert tables["consumption"] == {
        name: dataclasses.asdict(b) for name, b in default.consumption_types.items()
    }
    assert tables["trading"] == {name: dataclasses.asdict(b) for name, b in default.trading_types.items()}
    assert tables["seller"] == list(SELLER_TRADING_TYPES)
    assert tables["battery"] == list(BATTERY_TRADING_TYPES)
    assert tables["weights"] == {
        "consumption": default.consumption_weights, "trading": default.trading_weights,
    }


def test_pv_constants_match_python(tmp_path):
    """The monthly PV table and the cloud mean are copies of solar.py."""
    from microgrid.profiles.solar import ISTANBUL_KWH_PER_KWP_DAY, mean_cloud_factor

    page = _engine("return { table: engine.KWH_PER_KWP, cloud: engine.MEAN_CLOUD };", tmp_path)["value"]
    assert page["table"] == list(ISTANBUL_KWH_PER_KWP_DAY)
    assert page["cloud"] == mean_cloud_factor(0.15)


class _CenterRng:
    """normal() returns its mean: the cloud factor is 0.9 on both sides."""

    def normal(self, loc, scale):
        return loc


@pytest.mark.parametrize("start_day", [172, 365])
def test_pv_curve_matches_python(start_day, tmp_path):
    """Two days (from 31 December the month changes), cloud factor fixed at
    its centre: the page's PV series against SolarProfile, 1e-12."""
    from microgrid.profiles.solar import SolarProfile

    profile = SolarProfile(peak_kw=5.0, step_hours=0.25, steps_per_day=96, rng=_CenterRng(),
                           start_day_of_year=start_day)
    python = [profile.energy_at(t) for t in range(192)]
    page = _engine(
        "const rng = { normal: (m) => m };"
        "return Array.from(engine.solarSeries(5, { stepsPerDay: 96, startDay: input.day }, rng, 192));",
        tmp_path, day=start_day,
    )["value"]
    assert page == pytest.approx(python, abs=1e-12, rel=1e-12)


def test_default_tariff_matches_config_py():
    """The page's default scenario and its input fields use TariffConfig."""
    tariff = TariffConfig()
    html = PAGE.read_text(encoding="utf-8")
    assert f"feedIn: {tariff.feed_in_tl_per_kwh:g}, retail: {tariff.retail_tl_per_kwh:g}," in html
    assert f'id="c-retail" type="number" step="0.01" min="0" value="{tariff.retail_tl_per_kwh:.2f}"' in html
    assert f'id="c-feed" type="number" step="0.05" min="0" value="{tariff.feed_in_tl_per_kwh:.2f}"' in html


def test_load_constants_match_python(tmp_path):
    """The EPİAŞ table, the daily energy, the month without a date and the
    per-home spread are copies of consumption.py and HomeSpreadConfig."""
    from microgrid.config import HomeSpreadConfig
    from microgrid.profiles.consumption import DAILY_KWH, DEFAULT_MONTH, EPIAS_ISTANBUL_HOURLY_SHARE

    page = _engine(
        "return { table: engine.EPIAS_ISTANBUL_HOURLY_SHARE, daily: engine.DAILY_KWH,"
        " month: engine.DEFAULT_MONTH, spread: engine.HOME_SPREAD };",
        tmp_path,
    )["value"]
    assert page["table"] == [list(row) for row in EPIAS_ISTANBUL_HOURLY_SHARE]
    assert page["daily"] == DAILY_KWH and page["month"] == DEFAULT_MONTH
    spread = HomeSpreadConfig()
    assert page["spread"] == {
        "levelCv": spread.level_cv, "shiftHours": spread.shift_hours,
        "eventShare": spread.event_share, "eventsPerDay": spread.events_per_day,
    }


def test_shares_pick_round_half_up_of_the_eligible_homes(tmp_path):
    homes = _homes()
    seen = set()
    for seed in range(20):
        out = _assign(tmp_path, homes, seed=seed, consumption=0.5, trading=0.5)["value"]
        # All ten homes can take a consumption type and a trading type
        # (a consumer can still be an eager or a bargain buyer): 5 of 10.
        assert sum(t != STANDARD for t in out["consumption"]) == 5
        assert sum(t != STANDARD for t in out["trading"]) == 5
        for home, trading in zip(homes, out["trading"]):
            if home["type"] == "consumer":
                assert trading not in SELLER_TRADING_TYPES + BATTERY_TRADING_TYPES
            if home["battKwh"] == 0:
                assert trading not in BATTERY_TRADING_TYPES
        seen.update(out["trading"])
    assert seen == set(TRADING_TYPES)  # every type does occur
    # 0.25 x 10 = 2.5 rounds half up to 3, as in model._assign_axis.
    out = _assign(tmp_path, homes, consumption=0.25)["value"]
    assert sum(t != STANDARD for t in out["consumption"]) == 3


def test_assignment_is_seeded_and_axes_are_independent(tmp_path):
    homes = _homes()
    first = _assign(tmp_path, homes, consumption=0.5, trading=0.3)["value"]
    assert _assign(tmp_path, homes, consumption=0.5, trading=0.3)["value"] == first
    # Changing one share never moves the other axis (own streams).
    other = _assign(tmp_path, homes, consumption=0.5, trading=0.8)["value"]
    assert other["consumption"] == first["consumption"]
    off = _assign(tmp_path, homes)["value"]
    assert set(off["consumption"]) == set(off["trading"]) == {STANDARD}


def test_hand_picked_types_are_kept_and_left_out_of_the_share(tmp_path):
    manual = {
        "Prosumer-1": {"tradingType": "night_seller", "consumptionType": "standard"},
        "Consumer-1": {"consumptionType": "home_office", "tradingType": "auto"},
    }
    out = _assign(tmp_path, _homes(manual=manual), consumption=0.5, trading=0.5)["value"]
    assert out["trading"][0] == "night_seller"
    assert out["consumption"][0] == STANDARD  # picked by hand, so not drawn
    assert out["consumption"][6] == "home_office"
    # Consumption: two homes picked by hand, round(0.5 x 8) = 4 drawn.
    # Trading: "auto" is not a pick, so round(0.5 x 9) = 5 drawn.
    assert sum(t != STANDARD for i, t in enumerate(out["consumption"]) if i not in (0, 6)) == 4
    assert sum(t != STANDARD for i, t in enumerate(out["trading"]) if i != 0) == 5


@pytest.mark.parametrize(
    ("name", "fields", "message"),
    [
        ("Consumer-1", {"tradingType": "cheap_seller"}, "needs PV"),
        ("Prosumer-5", {"tradingType": "night_seller"}, "needs PV and a battery"),
        ("Prosumer-1", {"tradingType": "hoarder"}, "unknown trading type"),
        ("Prosumer-1", {"consumptionType": "gamer"}, "unknown consumption type"),
        ("Prosumer-1", {"tradingType": "constructor"}, "unknown trading type"),  # not a table key
    ],
)
def test_a_hand_picked_type_the_home_cannot_take_is_an_error(name, fields, message, tmp_path):
    out = _assign(tmp_path, _homes(manual={name: fields}))
    assert message in out["error"] and name in out["error"]


def test_csv_homes_stay_standard_on_the_consumption_axis(tmp_path):
    manual = {"Prosumer-2": {"consumptionType": "ev_owner"}}
    out = _assign(tmp_path, _homes(manual=manual), consumption=1.0, csv=("H1", "H2"))["value"]
    assert out["consumption"][:2] == [STANDARD, STANDARD]
    assert all(t != STANDARD for t in out["consumption"][2:])  # share 1: every other home
    assert any("ev_owner not applied" in w for w in out["warnings"])
    # H2 was picked by hand, so only H1 counts as a CSV home left to the share.
    assert any("1 home(s) with a CSV profile" in w for w in out["warnings"])


# --- Consumption types: the load curve -------------------------------------

LOAD = """
const cfg = { stepsPerDay: 96, startDay: input.startDay };
const b = engine.CONSUMPTION_TYPES[input.type];
const home = input.events ? engine.homeDraws("H01", 42) : { shiftHours: input.shift || 0 };
return Array.from(engine.loadSeries(input.scale, cfg, input.counting ? counter : null, input.T, b, input.noise, home));
"""
# A stand-in generator that counts the noise draws and returns no noise.
COUNTER = "const draws = { n: 0 }; const counter = { normal: () => { draws.n += 1; return 0; } };"


@pytest.mark.parametrize("consumption_type", CONSUMPTION_TYPES)
def test_load_curve_of_each_consumption_type_matches_python(consumption_type, tmp_path):
    """Noise and activities off, two days from 31 December (the month
    changes): the page's curve against the profile the model itself builds
    for that type (model._make_consumption_profile), with its level and
    shift. Activities draw from each side's own generator, so they are
    compared by their rules below, not value by value."""
    config = SimulationConfig(num_prosumers=0, num_consumers=1, seed=7, start_day_of_year=365)
    with MicrogridModel(config=config) as model:
        profile = model._make_consumption_profile(0, consumption_type)
    # This profile only; the model is not used again.
    profile.noise_sigma_kw = 0.0
    profile.event_share = 0.0
    behavior = config.behavior.consumption_types[consumption_type]
    steps = 2 * config.steps_per_day
    python = [profile.energy_at(t) for t in range(steps)]
    page = _engine(
        LOAD, tmp_path, type=consumption_type, scale=profile.scale / behavior.scale,
        shift=profile.shift_hours - behavior.shift_hours, startDay=365,
        T=steps, noise=0, counting=False,
    )["value"]
    assert page == pytest.approx(python, abs=1e-12, rel=1e-12)


def test_page_activities_keep_each_day_and_the_curve(tmp_path):
    """The page's activities, as Python's: each day keeps its energy, at most
    eventsPerDay hours carry one, and over many days the mean is the curve."""
    from microgrid.config import HomeSpreadConfig
    from microgrid.profiles.consumption import DAILY_KWH

    days = 2000
    page = np.array(_engine(LOAD, tmp_path, type=STANDARD, scale=1.0, startDay=172, T=96 * days,
                            noise=0, counting=False, events=True)["value"]).reshape(days, 24, 4).sum(axis=2)
    assert page.sum(axis=1) == pytest.approx(DAILY_KWH, rel=1e-9)
    # The same home without activities: its curve, day by day (months change).
    shift = _engine('return engine.homeDraws("H01", 42).shiftHours;', tmp_path)["value"]
    curve = np.array(_engine(LOAD, tmp_path, type=STANDARD, scale=1.0, startDay=172, T=96 * days, shift=shift,
                             noise=0, counting=False)["value"]).reshape(days, 24, 4).sum(axis=2)
    share = HomeSpreadConfig().event_share
    lifted = page - (1 - share) * curve  # the activities alone
    assert ((lifted > 1e-9).sum(axis=1) <= HomeSpreadConfig().events_per_day).all()
    assert page.mean(axis=0).max() / (DAILY_KWH / 24) < 1.4  # the mean stays near the flat curve
    assert page.max(axis=1).mean() / (DAILY_KWH / 24) > 2.5  # one day is peaky


@pytest.mark.parametrize("consumption_type", CONSUMPTION_TYPES)
def test_load_curve_draws_one_noise_sample_per_step(consumption_type, tmp_path):
    """As energy_at: one draw per step for every type, activities or not, so
    a type never shifts the household's later random numbers."""
    body = COUNTER + LOAD.replace("return Array.from(", "Array.from(") + "return draws.n;"
    for events in (False, True):
        out = _engine(body, tmp_path, type=consumption_type, scale=1.0, startDay=172, T=96,
                      noise=0.02, counting=True, events=events)
        assert out["value"] == 96


# --- Trading types: per-home strategy and the night seller ----------------


def _typed(backend: str = "cda", seed: int = 42, **behavior) -> SimulationConfig:
    return SimulationConfig(
        market_backend=backend, seed=seed, num_days=2, behavior=BehaviorConfig(**behavior)
    )


@pytest.mark.parametrize(
    ("backend", "seed"), [("cda", 41), ("cda", 42), ("cda", 44), ("logging", 42)],
)
def test_page_engine_replays_a_run_with_behavior_types(backend, seed, tmp_path):
    config = _typed(backend, seed, consumption_share=0.5, trading_share=0.5)
    scenario, trace, *_ = _python_run(config)
    assert {t for _, t in trace["types"]} - {STANDARD}  # types are on
    steps = _assert_replays(config, tmp_path)
    if backend == "cda":
        # The CDA matched less than the books allowed: match rate below 1,
        # so the rate and its worst step are compared on a real case.
        assert sum(step["local"] for step in steps) < sum(step["compat"] for step in steps)


def test_page_engine_replays_night_sellers(tmp_path):
    """Every prosumer a night seller: inside the window (20-00) they sell
    from storage at the fixed window ask, outside it they store their whole
    surplus."""
    config = _typed(trading_share=1.0, trading_weights={"night_seller": 1.0})
    steps = _assert_replays(config, tmp_path)
    window = config.behavior.trading_types["night_seller"]
    tariff = config.tariff
    ask = tariff.feed_in_tl_per_kwh + window.window_sell_margin * (
        tariff.retail_tl_per_kwh - tariff.feed_in_tl_per_kwh
    )
    window_asks = [
        o for t, step in enumerate(steps) for o in step["orders"]
        if o[1] == "sell"
        and in_window((t % 96) / 4, window.window_start_hour, window.window_end_hour)
    ]
    assert window_asks and all(o[3] == pytest.approx(ask) for o in window_asks)


def test_page_engine_replays_price_types_that_miss_each_other(tmp_path):
    """Opportunists, cheap sellers and bargain buyers: some books hold bids
    and asks that do not cross, so price priority decides the outcome."""
    config = _typed(
        trading_share=1.0,
        trading_weights={"opportunist": 1.0, "cheap_seller": 1.0, "bargain_buyer": 1.0},
    )
    steps = _assert_replays(config, tmp_path)
    missed = [
        step for step in steps
        if {o[1] for o in step["orders"]} == {"buy", "sell"}
        and step["local"] < min(
            sum(o[2] for o in step["orders"] if o[1] == side) for side in ("buy", "sell")
        ) - 1e-9
    ]
    assert missed  # the price did bind somewhere


def test_page_engine_replays_a_wider_standard_margin(tmp_path):
    """The margin axis of the analysis: the standard type at 0.75. On the
    page that is the community margin of the scenario."""
    config = _typed()
    standard = config.behavior.trading_types[STANDARD]
    config.behavior.trading_types[STANDARD] = dataclasses.replace(
        standard, sell_margin=0.75, buy_margin=0.75
    )
    scenario, *_ = _python_run(config)
    assert scenario["config"]["sellMargin"] == 0.75
    _assert_replays(config, tmp_path)


# --- Measurements -----------------------------------------------------------


def _books() -> list[list[tuple[str, float, float]]]:
    """(side, kWh, TL/kWh) books: the metrics docstring example, edge cases
    and random books with tied prices."""
    import numpy as np

    books = [
        [("buy", 1, 3.0), ("buy", 1, 1.5), ("sell", 1, 1.0), ("sell", 1, 2.0)],  # 2, not 1
        [("buy", 2, 1.0), ("sell", 1, 2.0)],  # nothing crosses
        [("buy", 1, 2.0), ("sell", 1, 2.0)],  # equal prices cross
        [("sell", 1, 1.5)],
        [],
    ]
    rng = np.random.default_rng(7)
    for _ in range(40):
        books.append([
            (str(rng.choice(["buy", "sell"])), float(rng.uniform(0.01, 2)), float(rng.choice([1.3, 2.0, 2.5, 3.2])))
            for _ in range(int(rng.integers(1, 12)))
        ])
    return books


def test_compatible_volume_matches_python(tmp_path):
    books = _books()
    page = _engine(
        "return input.books.map((b) => engine.compatibleKwh(b.map(([side, q, p]) => ({ side, q, p }))));",
        tmp_path, books=books,
    )["value"]
    python = [
        compatible_kwh([
            Order(agent_id=i, side=OrderSide.BUY if side == "buy" else OrderSide.SELL,
                  quantity_kwh=q, price_tl_per_kwh=p, step=0)
            for i, (side, q, p) in enumerate(book)
        ])
        for book in books
    ]
    assert python[0] == 2.0  # the docstring example
    assert page == pytest.approx(python, abs=1e-12)


# --- The page: a smoke test of the interface ------------------------------

# Runs the page's whole script in Node with a stand-in DOM: every element,
# property and method exists and does nothing, but ``innerHTML`` and
# ``textContent`` keep what the page writes, so the test can read it back.
# It finds render code that throws or shows the wrong thing; how the page
# looks is checked in a browser.
PAGE_RUNNER = r"""
const fs = require("fs");
const [page] = process.argv.slice(2);
const html = fs.readFileSync(page, "utf8");
const script = html.slice(html.indexOf("<script>") + "<script>".length, html.lastIndexOf("</script>"));
function stub(name) {
  const target = function () {};
  return new Proxy(target, {
    get(t, p) {
      if (p === Symbol.iterator) return function* () {};
      if (p === Symbol.toPrimitive) return () => "";
      if (p === "then") return undefined;
      if (!Object.hasOwn(t, p)) t[p] = stub(name + "." + String(p));
      return t[p];
    },
    set(t, p, v) { t[p] = v; return true; },
    apply() { return stub(name + "()"); },
  });
}
const els = {};
const document = {
  querySelector: (s) => (els[s] ||= stub(s)),
  querySelectorAll: () => [],
  createElement: (tag) => stub(tag),
  createElementNS: (ns, tag) => stub(tag),
  addEventListener() {},
  body: stub("body"),
};
const window = { addEventListener() {} };
const exported = "S, loadScenario, recompute, seek, selectHouse, setBackend, renderResults, importScenario, PRESETS, TYPE_LABELS, CONSUMPTION_TYPES, TRADING_TYPES, AUTO";
const app = new Function("document", "window", "location", "localStorage", "navigator", "requestAnimationFrame",
  script + "\nreturn {" + exported + "};")(document, window, { hash: "" }, stub("localStorage"), stub("navigator"), () => 0);
const text = (s) => { const v = els[s] && els[s].innerHTML; return typeof v === "string" ? v : ""; };
const said = (s) => { const v = els[s] && els[s].textContent; return typeof v === "string" ? v : ""; };
const out = {};
try {
  out.body = new Function("app", "text", "said", fs.readFileSync(0, "utf8"))(app, text, said);
} catch (e) { out.error = String(e.stack || e); }
process.stdout.write(JSON.stringify(out));
process.exit(0);
"""

SMOKE = r"""
const sc = JSON.parse(JSON.stringify(app.PRESETS[0]));
sc.config.behavior = { consumptionShare: 0.5, tradingShare: 0.5 };
sc.households[0].consumptionType = "ev_owner";
sc.households[0].tradingType = "night_seller";
sc.households[6].tradingType = "cheap_seller";  // a consumer cannot sell
app.loadScenario(sc);
const r = {};
r.fixed = app.S.sc.households[6].tradingType;
r.fixToast = said("#toast");
r.note = said("#m-note");
r.labels = Object.keys(app.TYPE_LABELS);
r.types = [...Object.keys(app.CONSUMPTION_TYPES), ...Object.keys(app.TRADING_TYPES).filter((n) => n !== "standard")];
app.seek(80);  // day 1, 20:00: inside the night seller's window
r.now = text("#detail");
app.selectHouse(0);
r.detail = text("#detail");
r.kpis = text("#kpis");
r.bills = text("#bills");
r.typeBills = text("#type-bills");
r.houses = text("#hh");
app.setBackend("logging");
r.loggingDetail = text("#detail");
// A run that throws keeps the last good one and says why.
const before = app.S.runs.cda;
app.S.sc.households[0].battKwh = 0;  // the hand-picked night seller loses its battery
app.recompute(true);
r.keptRun = app.S.runs.cda === before;
r.errorToast = said("#toast");
// Import: unknown types fall back to auto, shares are clipped.
app.importScenario(JSON.stringify({ name: "x", config: { behavior: { consumptionShare: 3, tradingShare: -1 } },
  households: [{ id: "H1", type: "prosumer", pvKwp: 5, battKwh: 10, tradingType: "constructor" }] }));
r.imported = [app.S.sc.config.behavior, app.S.sc.households[0].tradingType];
return r;
"""


def test_page_renders_behavior_types(tmp_path):
    runner = tmp_path / "page.js"
    runner.write_text(PAGE_RUNNER)
    done = subprocess.run(
        [NODE, str(runner), str(PAGE)], input=SMOKE,
        capture_output=True, text=True, timeout=120, check=False,
    )
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    assert "error" not in out, out.get("error")
    r = out["body"]
    assert sorted(r["labels"]) == sorted(r["types"])  # every type has a label
    # The consumer's cheap seller went back to auto, and the page said so.
    assert r["fixed"] == "auto" and "otomatiğe alındı" in r["fixToast"]
    assert "1 evin tipi elle seçildi" in r["note"]
    assert "Bu adımda eşleşen / uyumlu" in r["now"] and "Şimdiye kadar bağımlılık" in r["now"]
    for shown in ("Elektrikli araç", "Gece satıcısı", "Satış penceresi", "20:00–00:00", "ask marjı 0,70", "şu an içinde"):
        assert shown in r["detail"], shown
    assert "Gece satıcısı" in r["loggingDetail"]
    for shown in ("CDA eşleşme oranı", "kriter 3 eşiği 0,5", "İşlem başarısı", "Kural ihlali"):
        assert shown in r["kpis"], shown
    assert "Ticaret tipi" in r["bills"] and "Gece satıcısı" in r["bills"]
    assert "Gece satıcısı" in r["typeBills"] and "Elektrikli araç" in r["typeBills"]
    assert "Tüketim tipi" in r["houses"]
    assert r["keptRun"] and "Simülasyon çalışmadı" in r["errorToast"]
    assert r["imported"] == [{"consumptionShare": 1, "tradingShare": 0}, "auto"]
