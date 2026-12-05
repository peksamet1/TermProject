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

import json
import math
import shutil
import subprocess
from pathlib import Path

import pytest

from microgrid.agents.household import ProsumerAgent
from microgrid.config import SimulationConfig
from microgrid.market.base import OrderSide
from microgrid.model import MicrogridModel

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js is not installed")

PAGE = Path(__file__).resolve().parent.parent / "web" / "index.html"
ENGINE_BEGIN = "/* ================= ENGINE BEGIN"
ENGINE_END = "/* ================= ENGINE END ================= */"
# Python's and V8's float math may round the last digit differently.
TOL = 1e-9

# Cuts the engine block out of the page and runs it: JSON in, JSON out.
RUNNER = r"""
const fs = require("fs");
const [page, begin, end] = process.argv.slice(2);
const html = fs.readFileSync(page, "utf8");
const block = html.slice(html.indexOf(begin), html.indexOf(end));
const engine = new Function(block + "\nreturn { simulate };")();
const input = JSON.parse(fs.readFileSync(0, "utf8"));
const run = engine.simulate(input.scenario, input.backend, null, input.trace);
process.stdout.write(JSON.stringify({
  maxBalErr: run.maxBalErr,
  violTotal: run.violTotal,
  steps: run.steps.map((st) => ({
    imp: st.imp, exp: st.exp, local: st.local, n: st.n,
    fbI: st.fbI, fbE: st.fbE, fade: st.fade, viol: st.viol,
    orders: st.orders.map((o) => [o.a, o.side, o.q, o.p]),
    trades: st.trades.map((tr) => [tr.b, tr.s, tr.q, tr.p]),
    agents: st.ag.map((r) => [r.cash, r.soc, r.res, r.flow, r.applied]),
  })),
}));
"""


def _scenario(config: SimulationConfig, agents: list) -> dict:
    """The page's scenario for the same community: households in the
    Python creation order, so index i is the i-th agent by unique_id. PV size
    and load scale matter only without a trace."""
    battery, tariff, strategy = config.battery, config.tariff, agents[0].strategy
    return {
        "config": {
            "days": config.num_days,
            "startDay": config.start_day_of_year,
            "seed": config.seed,
            "stepsPerDay": config.steps_per_day,
            "feedIn": tariff.feed_in_tl_per_kwh,
            "retail": tariff.retail_tl_per_kwh,
            "sellMargin": strategy.sell_margin,
            "buyMargin": strategy.buy_margin,
            "minOrder": strategy.min_order_kwh,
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


def _python_run(config: SimulationConfig) -> tuple[dict, dict, list[dict]]:
    """Run the model and record (scenario, trace, steps). Reads attributes
    only; the model is not changed."""
    with MicrogridModel(config=config) as model:
        agents = sorted(model.agents, key=lambda a: a.unique_id)
        index = {agent.unique_id: i for i, agent in enumerate(agents)}
        trace = {"gen": [[] for _ in agents], "load": [[] for _ in agents], "order": []}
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
        return _scenario(config, agents), trace, steps


def _web_run(scenario: dict, backend: str, trace: dict | None, tmp_path: Path) -> dict:
    runner = tmp_path / "runner.js"
    runner.write_text(RUNNER)
    done = subprocess.run(
        [NODE, str(runner), str(PAGE), ENGINE_BEGIN, ENGINE_END],
        input=json.dumps({"scenario": scenario, "backend": backend, "trace": trace}),
        capture_output=True, text=True, timeout=120, check=False,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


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
    scenario, trace, steps = _python_run(config)
    web = _web_run(scenario, config.market_backend, trace, tmp_path)
    for t, (python, page) in enumerate(zip(steps, web["steps"], strict=True)):
        _assert_same(python, page, f"step {t}")
    return steps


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
    scenario, _, _ = _python_run(SimulationConfig(num_days=1))
    for backend in ("cda", "logging"):
        run = _web_run(scenario, backend, None, tmp_path)
        assert len(run["steps"]) == 96
        assert run["maxBalErr"] < 1e-9
        assert run["violTotal"] == 0
