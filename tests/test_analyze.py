"""Phase 6 analysis: summaries, season windows, and a one-seed smoke run."""

import statistics
from pathlib import Path

import pandas as pd
import pytest

from experiments.analyze import (
    SWEEPS,
    ZMQ_CHECK,
    main,
    plot_sensitivity,
    season_windows,
    sensitivity_specs,
    summarize,
)
from experiments.perf_scale import BILL_SAVINGS, make_config, run_one
from microgrid.config import STANDARD
from microgrid.metrics import BILL_KPIS
from microgrid.model import MicrogridModel


def _row(seed, backend, dependence, reduction, sweep="season", value="summer", season="summer"):
    return {
        "error": "",
        "sweep": sweep,
        "sweep_value": value,
        "season": season,
        "backend": backend,
        "seed": seed,
        "violations": 0,
        "balance_error_kwh": 1e-16,
        "grid_dependence": dependence,
        "dependence_reduction_pct": reduction,
        "trade_success_rate": 0.1,
        "demand_fill_rate": 0.3,
        "community_cost_tl": -10.0,
        "cost_saving_tl": 2.0 if backend == "cda" else 0.0,
        "local_traded_kwh": 1.0,
    }


def test_default_mix_is_unchanged_and_share_overrides_it():
    default = make_config(10, "cda")
    assert (default.num_prosumers, default.num_consumers) == (6, 4)
    assert default.battery.capacity_kwh == 10.0
    skewed = make_config(10, "cda", prosumer_share=0.2, battery_capacity_kwh=2.0,
                         pv_peak_kw=8.0, retail_tl_per_kwh=5.0, start_day_of_year=355)
    assert (skewed.num_prosumers, skewed.num_consumers) == (2, 8)
    assert skewed.battery.capacity_kwh == 2.0
    assert skewed.pv_peak_kw == 8.0
    assert skewed.tariff.retail_tl_per_kwh == 5.0
    assert skewed.tariff.feed_in_tl_per_kwh == 1.2
    assert skewed.start_day_of_year == 355
    with pytest.raises(ValueError):
        make_config(10, "cda", battery_capacity_kwh=0)
    with pytest.raises(ValueError):
        make_config(10, "cda", retail_tl_per_kwh=1.2)


def test_tariff_and_home_spread_overrides():
    low = make_config(10, "cda", feed_in_tl_per_kwh=0.494065)
    assert low.tariff.feed_in_tl_per_kwh == 0.494065
    assert low.tariff.retail_tl_per_kwh == make_config(10, "cda").tariff.retail_tl_per_kwh
    with pytest.raises(ValueError):
        make_config(10, "cda", feed_in_tl_per_kwh=3.5)
    flat = make_config(10, "cda", level_cv=0.17, event_share=0.0)
    assert (flat.home_spread.level_cv, flat.home_spread.event_share) == (0.17, 0.0)
    assert flat.home_spread.events_per_day == make_config(10, "cda").home_spread.events_per_day
    with pytest.raises(ValueError):
        make_config(10, "cda", event_share=1.0)


def test_summarize_reports_mean_and_sample_std_and_skips_zmq():
    rows = [
        _row(1, "logging", 0.40, 0.0),
        _row(2, "logging", 0.60, 0.0),
        _row(1, "cda", 0.20, 50.0),
        _row(2, "cda", 0.40, 30.0),
        _row(1, "cda_zmq", 0.99, 1.0),
    ]
    summary = summarize(rows)
    assert {row["backend"] for row in summary} == {"logging", "cda"}
    cda = next(row for row in summary if row["backend"] == "cda")
    assert cda["n_seeds"] == 2
    assert cda["grid_dependence_mean"] == pytest.approx(0.30)
    assert cda["grid_dependence_std"] == pytest.approx(statistics.stdev([0.20, 0.40]))
    assert cda["dependence_reduction_pct_mean"] == pytest.approx(40.0)
    assert cda["violations_max"] == 0


def test_non_finite_kpi_is_left_out_of_the_mean():
    row = _row(1, "cda", 0.2, 40.0)
    other = _row(2, "cda", 0.4, 20.0)
    row["demand_fill_rate"] = float("nan")
    other["demand_fill_rate"] = 0.5
    summary = summarize([row, other, _row(1, "logging", 0.5, 0.0), _row(2, "logging", 0.5, 0.0)])
    cda = next(item for item in summary if item["backend"] == "cda")
    assert cda["demand_fill_rate_mean"] == pytest.approx(0.5)
    assert cda["demand_fill_rate_std"] == 0.0


def test_one_seed_has_zero_sample_std():
    summary = summarize([_row(1, "cda", 0.25, 30.0), _row(1, "logging", 0.40, 0.0)])
    cda = next(row for row in summary if row["backend"] == "cda")
    assert cda["n_seeds"] == 1
    assert cda["grid_dependence_std"] == 0.0


def test_sensitivity_plot_writes_two_panels_for_the_tariff(tmp_path):
    rows = []
    for retail, reduction, saving in ((2.0, 10.0, 5.0), (3.5, 30.0, 20.0)):
        for backend in ("logging", "cda"):
            rows.append(_row(1, backend, 0.3, reduction if backend == "cda" else 0.0,
                             sweep="retail_tl", value=retail))
            rows[-1]["cost_saving_tl"] = saving if backend == "cda" else 0.0
    summary = summarize(rows)
    path = tmp_path / "tariff.png"
    plot_sensitivity(summary, "retail_tl", path)
    assert path.stat().st_size > 0


def test_season_windows_follow_day_of_year(tmp_path):
    stamps = pd.date_range("2013-01-01", periods=96 * 400, freq="15min")
    path = tmp_path / "profiles.csv"
    pd.DataFrame({"timestamp": stamps, "household_id": "H01", "pv_kw": 0.0, "load_kw": 0.2}).to_csv(
        path, index=False
    )
    windows = season_windows(str(path), days=3, summer_start=None, winter_start=None)
    summer = pd.Timestamp(windows["summer"])
    winter = pd.Timestamp(windows["winter"])
    assert abs(summer.day_of_year - 172) <= 1
    assert abs(winter.day_of_year - 355) <= 1
    assert season_windows(None, 3, None, None) == {"summer": None, "winter": None}


def test_main_one_seed_writes_the_season_bundle(tmp_path):
    code = main([
        "--seeds", "42",
        "--days", "1",
        "--skip-sensitivity",
        "--skip-zmq",
        "--out", str(tmp_path),
    ])
    assert code == 0
    assert (tmp_path / "runs.csv").is_file()
    assert (tmp_path / "summary.csv").is_file()
    assert (tmp_path / "seasons.png").stat().st_size > 0
    text = (tmp_path / "evidence.md").read_text(encoding="utf-8")
    assert "PSD 9.1" in text
    assert "tests/test_physics.py" in text
    summary = pd.read_csv(tmp_path / "summary.csv")
    summer = summary[(summary.sweep == "season") & (summary.sweep_value == "summer")
                     & (summary.backend == "cda")].iloc[0]
    assert summer.dependence_reduction_pct_mean > 0
    assert summer.violations_max == 0
    assert not Path(tmp_path / "sensitivity_pv_kw.png").exists()


# --- Behavior and margin sweeps --------------------------------------------

BEHAVIOR_SWEEPS = ("trading_share", "consumption_share", "margin")
# Every KPI of a run except wall-clock timing and the environment.
_TIMING = ("_ms", "setup_s", "wall_s")


def _economy(row: dict) -> dict:
    return {key: value for key, value in row.items()
            if not key.endswith(_TIMING) and key not in ("platform", "python", "pyzmq", "libzmq")}


def test_make_config_sets_the_behavior_knobs():
    default = make_config(10, "cda")
    assert default.behavior.consumption_share == default.behavior.trading_share == 0.0
    config = make_config(10, "cda", consumption_share=0.3, trading_share=0.2, margin=0.75)
    assert (config.behavior.consumption_share, config.behavior.trading_share) == (0.3, 0.2)
    standard = config.behavior.trading_types[STANDARD]
    assert (standard.sell_margin, standard.buy_margin) == (0.75, 0.75)
    assert config.behavior.trading_types["opportunist"].sell_margin == 0.9  # its own
    # The default config's types are not edited in place.
    assert make_config(10, "cda").behavior.trading_types[STANDARD].sell_margin == 0.25
    with pytest.raises(ValueError):
        make_config(10, "cda", margin=1.5)
    with pytest.raises(ValueError):
        make_config(10, "cda", trading_share=-0.1)


def test_zero_shares_and_default_margin_match_the_default_point():
    default = run_one(10, "cda", days=1, seed=42)
    zero = run_one(10, "cda", days=1, seed=42, consumption_share=0.0, trading_share=0.0, margin=0.25)
    assert not default["error"] and not zero["error"]
    left, right = _economy(default), _economy(zero)
    assert left.keys() == right.keys()
    for key in left:
        a, b = left[key], right[key]
        same = a == b or (isinstance(a, float) and isinstance(b, float) and a != a and b != b)
        assert same, key


def test_unknown_scenario_knob_raises_type_error():
    with pytest.raises(TypeError):
        run_one(10, "cda", days=1, trading_shares=0.2)


def test_baseline_gets_the_same_types_as_the_p2p_run():
    def types(backend):
        config = make_config(10, backend, days=1, consumption_share=0.5, trading_share=0.5)
        with MicrogridModel(config=config) as model:
            return [(a.consumption_type, a.trading_type)
                    for a in sorted(model.agents, key=lambda a: a.unique_id)]

    assert types("logging") == types("cda")
    assert any(pair != (STANDARD, STANDARD) for pair in types("cda"))


def test_behavior_sweeps_add_one_zmq_check_and_a_winter_point():
    specs = sensitivity_specs((42, 43), include_zmq=True)
    zmq = [(sweep, value, seed) for backend, seed, sweep, value, _ in specs if backend == "cda_zmq"]
    assert sorted(zmq) == sorted((sweep, ZMQ_CHECK[sweep], 42) for sweep in BEHAVIOR_SWEEPS)
    winter = [(backend, seed, sweep, value) for backend, seed, sweep, value, extra in specs
              if extra["season"] == "winter"]
    assert sorted(winter) == sorted(
        (backend, seed, "trading_share", 0.2) for backend in ("logging", "cda") for seed in (42, 43)
    )
    assert all(extra["start_day_of_year"] == 355 for *_, extra in specs if extra["season"] == "winter")
    # The Phase 6 sweeps are unchanged: summer only, no cda_zmq.
    old = sensitivity_specs((42,), include_zmq=True, sweeps=("battery_kwh", "pv_kw"))
    assert len(old) == 2 * (len(SWEEPS["battery_kwh"][1]) + len(SWEEPS["pv_kw"][1]))
    assert {extra["season"] for *_, extra in old} == {"summer"}


def test_main_one_seed_runs_the_behavior_sweeps(tmp_path):
    code = main([
        "--seeds", "42",
        "--sensitivity-seeds", "42",
        "--days", "1",
        "--skip-zmq",
        "--sweeps", *BEHAVIOR_SWEEPS,
        "--out", str(tmp_path),
    ])
    assert code == 0
    for sweep in BEHAVIOR_SWEEPS:
        assert (tmp_path / f"sensitivity_{sweep}.png").stat().st_size > 0
    assert (tmp_path / "behavior_bills.png").stat().st_size > 0
    assert not (tmp_path / "sensitivity_pv_kw.png").exists()

    runs = pd.read_csv(tmp_path / "runs.csv")
    assert set(runs.backend) == {"logging", "cda"}
    assert {"match_rate", "min_step_match_rate", *BILL_KPIS, *BILL_SAVINGS} <= set(runs.columns)
    assert (runs.violations == 0).all()
    summary = pd.read_csv(tmp_path / "summary.csv")
    winter = summary[(summary.sweep == "trading_share") & (summary.season == "winter")]
    assert set(winter.backend) == {"logging", "cda"}
    cda = summary[(summary.sweep == "season") & (summary.sweep_value == "summer")
                  & (summary.backend == "cda")].iloc[0]
    assert cda.match_rate_mean == pytest.approx(1.0)  # types off: everything that can match does
    assert cda[f"bill_saving_trading_{STANDARD}_tl_mean"] > 0
    text = (tmp_path / "evidence.md").read_text(encoding="utf-8")
    assert "Eşleşme oranı" in text and "koşulmadı" not in text


# --- Profile validation (experiments/validate.py) --------------------------
# Small made-up PVGIS and OPSD files with known answers; the real files are
# downloaded separately (data/README.md) and are not needed here.

import json  # noqa: E402
import zipfile  # noqa: E402

import numpy as np  # noqa: E402

from experiments import validate  # noqa: E402
from microgrid.profiles.solar import ISTANBUL_KWH_PER_KWP_DAY  # noqa: E402


def _fake_pvgis(path: Path, watts: dict | None = None) -> Path:
    """``watts[year]`` W (default 500 in 2019) from 09:00 to 14:59 Istanbul
    time (UTC+3) every day; timestamps are UTC as in a PVGIS file."""
    watts = watts or {2019: 500.0}
    hours = pd.date_range(f"{min(watts)}-01-01", f"{max(watts)}-12-31 23:00", freq="h")
    rows = [{"time": t.strftime("%Y%m%d:%H10"), "P": watts[t.year] if 9 <= (t.hour + 3) % 24 <= 14 else 0.0}
            for t in hours]
    path.write_text(json.dumps({"outputs": {"hourly": rows}}))
    return path


def _fake_opsd(path: Path) -> Path:
    """Three complete winter days (no clock change) plus one reading before.

    Per 15 minutes: residential2 imports 0.1 kWh, except a meter reset on the
    third day; residential3 imports 0.05, makes 0.2 and exports 0.15 (uses
    0.1); the other homes import 0.1. residential1 must be left out.
    """
    times = pd.date_range("2016-01-09 22:45", periods=1 + 3 * 96, freq="15min", tz="UTC")
    n = np.arange(len(times), dtype=float)
    columns = {"utc_timestamp": times.strftime("%Y-%m-%dT%H:%M:%SZ")}
    for home in ("residential1", "residential4", "residential5", "residential6"):
        columns[f"DE_KN_{home}_grid_import"] = 0.1 * n
        columns[f"DE_KN_{home}_pv"] = 0 * n
        columns[f"DE_KN_{home}_grid_export"] = 0 * n
    columns["DE_KN_residential4_heat_pump"] = 0 * n
    columns["DE_KN_residential4_ev"] = 0 * n
    reset = 0.1 * n
    reset[1 + 2 * 96 + 10:] -= 5.0  # third local day
    columns["DE_KN_residential2_grid_import"] = reset
    columns["DE_KN_residential3_grid_import"] = 0.05 * n
    columns["DE_KN_residential3_pv"] = 0.2 * n
    columns["DE_KN_residential3_grid_export"] = 0.15 * n
    pd.DataFrame(columns).to_csv(path, index=False)
    return path


def test_pvgis_months_are_read_in_istanbul_time(tmp_path):
    months = validate._per_month(validate.real_pv(_fake_pvgis(tmp_path / "pv.json")), 1.0)
    assert months["daily_kwh"].to_numpy() == pytest.approx([3.0] * 12)  # 6 h x 0.5 kW
    assert months["lit_hours"].to_numpy() == pytest.approx([6.0] * 12)
    assert months["mean_hour"].to_numpy() == pytest.approx([11.5] * 12)  # hours 9..14


def test_pvgis_years_give_the_mean_and_the_spread(tmp_path):
    """Two years, 500 W and 1000 W: months are averaged over both years, the
    yearly table keeps them apart, and the hours that UTC+3 pushes into the
    year after the file are dropped."""
    real = validate.real_pv(_fake_pvgis(tmp_path / "pv.json", {2018: 500.0, 2019: 1000.0}))
    assert real["year"].max() == 2019
    years = validate.pv_years(real)
    assert years.loc[2018].to_numpy() == pytest.approx([3.0] * 12)
    assert years.loc[2019].to_numpy() == pytest.approx([6.0] * 12)
    synthetic = validate.synthetic_pv(seeds=(42,))
    monthly = validate.pv_monthly(synthetic, real, horizontal=real)
    assert monthly["pvgis_kwh_per_kwp_day"].to_numpy() == pytest.approx([4.5] * 12)
    assert monthly["pvgis_year_min"].to_numpy() == pytest.approx([3.0] * 12)
    assert monthly["pvgis_year_max"].to_numpy() == pytest.approx([6.0] * 12)
    assert monthly["pvgis_horizontal_kwh_per_kwp_day"].to_numpy() == pytest.approx([4.5] * 12)


def test_synthetic_pv_lands_on_the_table_it_targets():
    """The peak is divided by the clipped cloud mean, so a year of the
    profile meets the monthly table; only the noise of one seed is left."""
    months = validate._per_month(validate.synthetic_pv(seeds=(42,)), validate.STEP_HOURS)
    ratio = months["daily_kwh"].to_numpy() / np.array(ISTANBUL_KWH_PER_KWP_DAY)
    assert np.abs(ratio - 1).max() < 0.02


def test_opsd_consumption_from_cumulative_meters(tmp_path):
    homes = {name: validate.OPSD_HOMES[name] for name in ("residential2", "residential3")}
    load, counts = validate.read_opsd(_fake_opsd(tmp_path / "opsd.csv"), homes)
    assert list(load.columns) == ["residential2", "residential3"]
    home2 = load["residential2"].dropna()
    daily = home2.groupby(home2.index.date).sum()
    assert daily.to_numpy() == pytest.approx([9.6, 9.6])  # the reset day is dropped
    assert counts["residential2"] == {"days": 2, "dropped_days": 1, "exported_pv": pytest.approx(float("nan"), nan_ok=True)}
    assert load["residential3"].dropna().to_numpy() == pytest.approx(0.1)  # import + PV - export
    assert counts["residential3"]["days"] == 3
    assert counts["residential3"]["exported_pv"] == pytest.approx(0.75)
    shares = validate.hourly_shares(load["residential3"])
    assert shares.to_numpy() == pytest.approx(1 / 24)


def test_synthetic_day_is_the_standard_home():
    """The standard day of a month is the EPİAŞ Istanbul curve of that month
    times the average daily energy (Kalibrasyon Planı, Aşama 3)."""
    from microgrid.profiles.consumption import DAILY_KWH, EPIAS_ISTANBUL_HOURLY_SHARE

    for month in (0, 6):
        day = validate.synthetic_load_day(month=month)
        assert len(day) == 24
        assert day.sum() == pytest.approx(DAILY_KWH)
        row = np.array(EPIAS_ISTANBUL_HOURLY_SHARE[month])
        assert day.to_numpy() == pytest.approx(DAILY_KWH * row / row.sum())
    assert validate.synthetic_shares([1, 7]) == pytest.approx(
        (validate.synthetic_load_day(month=0) / DAILY_KWH + validate.synthetic_load_day(month=6) / DAILY_KWH) / 2)


def test_community_mean_stays_on_the_curve_and_homes_spread():
    """The model's homes, averaged, give back the EPİAŞ curve; one home is
    far peakier than the curve; the daily energy spreads as configured."""
    # 300 homes, one day each, keep the test fast; the mean is still noisy
    # (correlation ~0.95; 1000 homes, the script's default, give ~0.99).
    community = validate.community_check(homes=300)
    assert list(community["month"]) == list(validate.MONTHS)
    assert (community["correlation"] > 0.9).all()
    assert (community["midday_diff_pp"].abs() < 1.0).all()
    assert (community["home_peak_to_mean"] > 2 * community["table_peak_to_mean"]).all()
    assert community["daily_kwh_cv"].iloc[0] == pytest.approx(0.3, abs=0.06)


def _epias_dir(tmp_path: Path) -> Path:
    folder = tmp_path / "epias"
    folder.mkdir()
    evening = np.r_[np.full(18, 0.5 / 18), np.full(6, 0.5 / 6)]  # not flat: a flat day has no correlation
    _fake_epias(folder / "07-2021_Agirliklandirilmis_Profil_Katsayilari.xlsx", {"A DAĞITIM": evening})
    return folder


def test_validate_main_writes_the_bundle(tmp_path):
    out = tmp_path / "out"
    code = validate.main([
        "--pvgis", str(_fake_pvgis(tmp_path / "pv.json")),
        "--pvgis-horizontal", str(tmp_path / "no_horizontal.json"),  # missing: skipped
        "--opsd", str(_fake_opsd(tmp_path / "opsd.csv")),
        "--epias-dir", str(_epias_dir(tmp_path)), "--whatif-days", "1", "--community-homes", "20",
        "--seeds", "42", "--out", str(out),
    ])
    assert code == 0
    for name in ("pv_monthly.csv", "pv_years.csv", "load_shape.csv", "load_homes.csv", "pv.png", "load.png",
                 "epias_shape.csv", "epias.png", "whatif_runs.csv", "community.csv", "summary.md"):
        assert (out / name).is_file(), name
    monthly = pd.read_csv(out / "pv_monthly.csv")
    assert monthly["pvgis_kwh_per_kwp_day"].to_numpy() == pytest.approx([3.0] * 12)
    assert "pvgis_horizontal_kwh_per_kwp_day" not in monthly
    homes = pd.read_csv(out / "load_homes.csv")["home"].tolist()
    assert "residential1" not in homes and "residential2" in homes


def test_validate_main_says_where_the_data_comes_from(tmp_path, capsys):
    with pytest.raises(SystemExit):
        validate.main(["--pvgis", str(tmp_path / "missing.json"), "--out", str(tmp_path)])
    assert "data/README.md" in capsys.readouterr().err


def _fake_epias(path: Path, shares: dict) -> Path:
    """A two-day EPİAŞ workbook: ``shares[org]`` is the 24-hour shape of
    every day for the single-time residential group. A three-time row and an
    industrial row must be skipped."""
    strings = ["DONEM", "ORG_ID", "ORG_AD", "PROFIL_ABONE_GRUP_ID", "PROFIL_ABONE_GRUP", "OKUMA_TIP_ID",
               "OKUMA_TIP", "SAAT", "CARPAN", "Mesken - AG", "Tek Zamanlı", "Üç Zamanlı", "Sanayi-AG", *shares]
    idx = {s: i for i, s in enumerate(strings)}

    def cell(ref, value, text=False):
        return f'<c r="{ref}" t="s"><v>{idx[value]}</v></c>' if text else f'<c r="{ref}"><v>{value}</v></c>'

    rows = ["<row>" + "".join(cell(f"{c}1", h, True) for c, h in zip("ABCDEFGHI", strings[:9])) + "</row>"]
    start = 44378.0  # 2021-07-01 as an Excel date
    for org, shape in shares.items():
        for day in range(2):
            for hour in range(24):
                for group, reading, value in (("Mesken - AG", "Tek Zamanlı", shape[hour] / 2),
                                              ("Mesken - AG", "Üç Zamanlı", 1.0), ("Sanayi-AG", "Tek Zamanlı", 1.0)):
                    rows.append("<row>" + "".join([
                        cell("A", start), cell("B", 1), cell("C", org, True), cell("D", 1), cell("E", group, True),
                        cell("F", 1), cell("G", reading, True), cell("H", start + day + hour / 24), cell("I", value),
                    ]) + "</row>")
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    with zipfile.ZipFile(path, "w") as book:
        book.writestr("xl/sharedStrings.xml", f"<sst {ns}>" + "".join(f"<si><t>{s}</t></si>" for s in strings) + "</sst>")
        book.writestr("xl/worksheets/sheet1.xml", f"<worksheet {ns}><sheetData>{''.join(rows)}</sheetData></worksheet>")
    return path


def test_epias_reads_the_single_time_residential_shares(tmp_path):
    flat = np.full(24, 1 / 24)
    evening = np.r_[np.full(18, 0.5 / 18), np.full(6, 0.5 / 6)]
    path = _fake_epias(tmp_path / "07-2021_Agirliklandirilmis_Profil_Katsayilari.xlsx",
                       {"A DAĞITIM": flat, validate.ISTANBUL_ORGS[0]: evening})
    frame = validate.read_epias(path)
    assert set(frame["org"]) == {"A DAĞITIM", validate.ISTANBUL_ORGS[0]}
    assert len(frame) == 2 * 2 * 24  # three-time and industrial rows skipped
    assert frame.groupby("org")["coef"].sum().to_numpy() == pytest.approx([1.0, 1.0])
    assert frame["time"].min() == pd.Timestamp("2021-07-01 00:00") and frame["time"].dt.minute.eq(0).all()
    assert validate.epias_shape(frame) == pytest.approx((flat + evening) / 2)
    assert validate.epias_shape(frame, validate.ISTANBUL_ORGS) == pytest.approx(evening)
    table = validate.epias_comparison([path])
    assert list(table["region"]) == ["turkey", "istanbul"] and set(table["month"]) == {7}


def test_whatif_scales_pv_and_reproduces_the_model_run():
    """The model scenario is a plain Phase 6 run, so it repeats exactly."""
    monthly = pd.DataFrame({"pvgis_kwh_per_kwp_day": [1.0] * 12, "synthetic_kwh_per_kwp_day": [2.0] * 12})
    runs, settings = validate.whatif(monthly, seeds=(42,), days=1)
    assert set(runs["scenario"]) == {"model", "pv_pvgis", "low_feed_in"}
    assert settings["summer"]["pv_ratio"] == pytest.approx(0.5)
    again, _ = validate.whatif(monthly, seeds=(42,), days=1)
    assert runs.equals(again)
    summer = runs[runs["season"] == "summer"].set_index("scenario")
    # Half the PV: less local trade in summer.
    assert summer.loc["pv_pvgis", "local_kwh"] < summer.loc["model", "local_kwh"]
    # A tariff moves the money only: the same energy, the saving scales with the band.
    tariff = validate.TariffConfig()
    assert summer.loc["low_feed_in", "reduction_pct"] == pytest.approx(summer.loc["model", "reduction_pct"])
    band = (tariff.retail_tl_per_kwh - validate.LOW_FEED_IN) / (tariff.retail_tl_per_kwh - tariff.feed_in_tl_per_kwh)
    assert summer.loc["low_feed_in", "saving_tl"] == pytest.approx(band * summer.loc["model", "saving_tl"])


def test_load_table_is_the_model_constant_format():
    """``load_table`` takes the twelve Istanbul months in order; the source it
    prints is the constant ``profiles/consumption.py`` holds, so the model's
    table can be checked against a fresh run of the script."""
    from microgrid.profiles.consumption import EPIAS_ISTANBUL_HOURLY_SHARE

    model = np.array(EPIAS_ISTANBUL_HOURLY_SHARE)
    epias = pd.DataFrame([{"month": m + 1, "region": region, **{str(h): model[m, h] for h in range(24)}}
                          for m in reversed(range(12)) for region in ("istanbul", "turkey")])
    table = validate.load_table(epias)
    assert table == pytest.approx(model)
    namespace = {}
    exec(validate.load_table_source(table), namespace)
    assert namespace["EPIAS_ISTANBUL_HOURLY_SHARE"] == EPIAS_ISTANBUL_HOURLY_SHARE
    with pytest.raises(ValueError, match="twelve months"):
        validate.load_table(epias[epias["month"] != 6])
