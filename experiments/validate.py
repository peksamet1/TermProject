"""Validation of the synthetic profiles against real data (Model Doğrulama
Planı, Aşama 1).

The tests show that the model is consistent; they do not show that its
profiles look like real households. This script measures that, without
touching the model: it only reads ``microgrid`` and the raw data files.

- PV: the synthetic ``SolarProfile`` (Istanbul, one year, several seeds, so
  the cloud noise is what the model really produces) against PVGIS 5.3 for
  Istanbul, 1 kWp, every year the file holds (2005-2023 by default). Per
  month: mean daily yield, its lowest and highest yearly value, hours with
  output and the output-weighted mean hour. The main series is a panel
  tilted 30° to the south, as the project's PVGIS profile; a horizontal
  series, when given, shows how much of a gap the tilt explains. Many years
  keep one year's weather out of the comparison.
- Load: the noise-free synthetic ``ConsumptionProfile`` against the six
  homes of OPSD Household Data (Konstanz, Germany, 15 minutes). A home's
  consumption is grid import plus PV minus export; residential1 has PV but
  no export meter, so it is left out. Only complete days count. Compared:
  the hourly shares of a day (shape), peak hours, night share, daily kWh,
  and the spread between homes.

OPSD homes are German, so they test the shape of the load curve, not the
consumption level of a Turkish home; that needs a Turkish source (Aşama 2).
Two OPSD homes have a heat pump and one an electric car; residential4 is
also shown without them.

- Load, Turkey: EPİAŞ weighted profile coefficients for 2021, residential
  single-time group: the share of a month's energy in each hour, per
  distribution company. An aggregate of many homes, so it is smoother than
  one home; it is the curve to compare the community total with. With all
  twelve months, the Istanbul shares are also written as the constant the
  model's base load curve uses (``load_table.py.txt``, Kalibrasyon Planı).
- Community: a thousand standard homes built by ``MicrogridModel``; the
  mean of their noise-free days against the EPİAŞ curve the model starts
  from, and the spread between them (Kalibrasyon Planı, Aşama 3).
- What if: the same ``MicrogridModel`` with settings it already has, the PV
  peak power scaled to PVGIS and the 2026 tariff. It changes run settings
  only, never the model. (Until Kalibrasyon Planı, Aşama 3 it also fitted
  the standard home to the EPİAŞ shape; the model now uses that curve.)

Run from the repo root once the data is downloaded (see data/README.md):

    python -m experiments.validate

writes ``results/validation/``: ``pv_monthly.csv``, ``pv_years.csv``, ``load_shape.csv``,
``load_homes.csv``, ``epias_shape.csv``, ``whatif_runs.csv``, ``pv.png``, ``load.png``,
``epias.png``, ``community.csv``, ``summary.md`` and, with a full EPİAŞ year,
``load_table.py.txt``. Reading the twelve EPİAŞ workbooks takes about
a minute; ``--skip-whatif`` leaves out the model runs.
"""

from __future__ import annotations

import argparse
import statistics
import xml.etree.ElementTree as ET
import zipfile
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from microgrid.config import ConsumptionBehavior, HomeSpreadConfig, TariffConfig
from microgrid.metrics import reduction_pct, run_kpis
from microgrid.model import MicrogridModel
from microgrid.profiles.consumption import EPIAS_ISTANBUL_HOURLY_SHARE, profile_for
from microgrid.profiles.real_data import ISTANBUL_UTC_OFFSET, read_pvgis
from microgrid.profiles.solar import ISTANBUL_KWH_PER_KWP_DAY, SolarProfile, month_of_day

PVGIS_PATH = Path("data/raw/pvgis/istanbul_2005_2023_angle30.json")
PVGIS_HORIZONTAL_PATH = Path("data/raw/pvgis/istanbul_2005_2023_angle0.json")
OPSD_PATH = Path("data/raw/opsd/household_data_15min_singleindex.csv")
EPIAS_DIR = Path("data/raw/epias")
EPIAS_GLOB = "*_Agirliklandirilmis_Profil_Katsayilari.xlsx"
RESULTS_DIR = Path("results/validation")
SEEDS = (42, 43, 44, 45, 46)
STEPS_PER_DAY = 96
STEP_HOURS = 24 / STEPS_PER_DAY
SEASONS = {"summer": (6, 7, 8), "winter": (12, 1, 2)}
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
# First day of each month (non-leap): a profile started there uses that month.
_MONTH_START = (1, 32, 60, 91, 121, 152, 182, 213, 244, 274, 305, 335)
# A 15-minute reading above this (40 kW) is a meter glitch, not a load.
MAX_STEP_KWH = 10.0

# Meters of each OPSD home: (+1 or -1, meter). Consumption = the signed sum.
_IMPORT, _PV, _EXPORT = (1, "grid_import"), (1, "pv"), (-1, "grid_export")
OPSD_HOMES = {
    "residential2": (_IMPORT,),
    "residential3": (_IMPORT, _PV, _EXPORT),
    "residential4": (_IMPORT, _PV, _EXPORT),
    "residential5": (_IMPORT,),
    "residential6": (_IMPORT, _PV, _EXPORT),
    # Same home without its heat pump and electric car.
    "residential4_no_hp_ev": (_IMPORT, _PV, _EXPORT, (-1, "heat_pump"), (-1, "ev")),
}
HEAT_PUMP_HOMES = ("residential4",)


# --- PV ----------------------------------------------------------------------


def synthetic_pv(seeds=SEEDS) -> pd.DataFrame:
    """One year of the synthetic profile for 1 kWp, mean over ``seeds``:
    one row per 15-minute step (date = day of year, month 0-11, hour, kWh)."""
    steps = 365 * STEPS_PER_DAY
    energy = np.zeros(steps)
    for seed in seeds:
        profile = SolarProfile(
            peak_kw=1.0, step_hours=STEP_HOURS, steps_per_day=STEPS_PER_DAY,
            rng=np.random.default_rng(seed), start_day_of_year=1,
        )
        energy += [profile.energy_at(t) for t in range(steps)]
    t = np.arange(steps)
    day = t // STEPS_PER_DAY + 1
    return pd.DataFrame({
        "date": day,
        "month": [month_of_day(int(d)) for d in day],
        "hour": (t % STEPS_PER_DAY) * STEP_HOURS,
        "kwh": energy / len(seeds),
    })


def real_pv(path: Path) -> pd.DataFrame:
    """PVGIS for 1 kWp as hourly kWh in Istanbul local time, any number of
    years (date, year, month 0-11, hour, kWh). The hours that the UTC+3 shift
    pushes past the file's last year are dropped."""
    series = read_pvgis(path)
    last_year = (series.index[-1] - ISTANBUL_UTC_OFFSET).year
    series = series[series.index.year <= last_year]
    index = series.index
    return pd.DataFrame({
        "date": index.normalize(),
        "year": index.year,
        "month": index.month - 1,
        "hour": index.hour + index.minute / 60,
        "kwh": series.to_numpy(),  # kW over one hour
    })


def pv_years(real: pd.DataFrame) -> pd.DataFrame:
    """Mean daily yield of every month of every year (years x months)."""
    daily = real.groupby("date").agg(year=("year", "first"), month=("month", "first"), kwh=("kwh", "sum"))
    return daily.groupby(["year", "month"])["kwh"].mean().unstack("month")


def _per_month(frame: pd.DataFrame, step_hours: float) -> pd.DataFrame:
    daily = frame.groupby("date").agg(
        month=("month", "first"),
        kwh=("kwh", "sum"),
        lit=("kwh", lambda k: (k > 0).sum() * step_hours),
    )
    weighted = frame.groupby("month").apply(
        lambda g: float((g["hour"] * g["kwh"]).sum() / g["kwh"].sum()), include_groups=False,
    )
    out = daily.groupby("month").agg(daily_kwh=("kwh", "mean"), lit_hours=("lit", "mean"))
    out["mean_hour"] = weighted
    return out


def pv_monthly(synthetic: pd.DataFrame, real: pd.DataFrame,
               horizontal: pd.DataFrame | None = None) -> pd.DataFrame:
    """Month by month: the table the model targets, what it produces, PVGIS
    (mean over the years, and the lowest and highest yearly month), and the
    horizontal PVGIS series when given."""
    syn = _per_month(synthetic, STEP_HOURS)
    pvgis = _per_month(real, 1.0)
    years = pv_years(real)
    out = pd.DataFrame({
        "month": MONTHS,
        "table_kwh_per_kwp_day": ISTANBUL_KWH_PER_KWP_DAY,
        "synthetic_kwh_per_kwp_day": syn["daily_kwh"].to_numpy(),
        "pvgis_kwh_per_kwp_day": pvgis["daily_kwh"].to_numpy(),
        "pvgis_year_min": years.min().to_numpy(),
        "pvgis_year_max": years.max().to_numpy(),
        "synthetic_lit_hours": syn["lit_hours"].to_numpy(),
        "pvgis_lit_hours": pvgis["lit_hours"].to_numpy(),
        "synthetic_mean_hour": syn["mean_hour"].to_numpy(),
        "pvgis_mean_hour": pvgis["mean_hour"].to_numpy(),
    })
    out["diff_pct"] = 100 * (out["synthetic_kwh_per_kwp_day"] / out["pvgis_kwh_per_kwp_day"] - 1)
    if horizontal is not None:
        flat = _per_month(horizontal, 1.0)
        out["pvgis_horizontal_kwh_per_kwp_day"] = flat["daily_kwh"].to_numpy()
        out["diff_horizontal_pct"] = 100 * (out["synthetic_kwh_per_kwp_day"]
                                            / out["pvgis_horizontal_kwh_per_kwp_day"] - 1)
    return out


# --- Load --------------------------------------------------------------------


def read_opsd(path: Path, homes: dict = OPSD_HOMES) -> tuple[pd.DataFrame, dict]:
    """15-minute consumption (kWh) per home in local (German) time, complete
    days only, and per home the complete days kept and dropped and, with PV,
    the share of the PV output that was exported on those days.

    The meters are cumulative; a step is the difference of two readings. A
    step with a missing reading, a negative or a glitch value drops its day.
    The exported share shows how much the derived consumption leans on the
    PV meter: a home that exports little of a large output consumes a lot
    at midday, or has a load (or storage) the data does not name.
    """
    wanted = {f"DE_KN_{name.split('_no_')[0]}_{meter}" for name, meters in homes.items() for _, meter in meters}
    raw = pd.read_csv(path, usecols=lambda c: c == "utc_timestamp" or c in wanted)
    local = pd.to_datetime(raw["utc_timestamp"], utc=True).dt.tz_convert("Europe/Berlin").dt.tz_localize(None)
    out, counts = {}, {}
    for name, meters in homes.items():
        home = name.split("_no_")[0]
        steps = sum(sign * raw[f"DE_KN_{home}_{meter}"].diff() for sign, meter in meters)
        frame = pd.DataFrame({"time": local, "kwh": steps})
        frame["date"] = frame["time"].dt.date
        bad = frame["kwh"].isna() | (frame["kwh"] < 0) | (frame["kwh"] > MAX_STEP_KWH)
        seen = frame.loc[~frame["kwh"].isna()].groupby("date").size()
        bad_days = set(frame.loc[bad, "date"])
        full = [d for d, n in seen.items() if n == STEPS_PER_DAY and d not in bad_days]
        keep = frame["date"].isin(full)
        out[name] = frame[keep].set_index("time")["kwh"]
        counts[name] = {"days": len(full), "dropped_days": int(len(seen) - len(full)), "exported_pv": float("nan")}
        if {"pv", "grid_export"} <= {meter for _, meter in meters}:
            pv = raw[f"DE_KN_{home}_pv"].diff()[keep].sum()
            counts[name]["exported_pv"] = float(raw[f"DE_KN_{home}_grid_export"].diff()[keep].sum() / pv) if pv > 0 else float("nan")
    return pd.DataFrame(out), counts


def hourly_shares(load: pd.Series) -> pd.DataFrame:
    """Each complete day's energy per hour as a share of that day (0-23)."""
    frame = load.dropna().to_frame("kwh")
    frame["date"] = frame.index.date
    frame["hour"] = frame.index.hour
    by_hour = frame.groupby(["date", "hour"])["kwh"].sum().unstack("hour")
    return by_hour.div(by_hour.sum(axis=1), axis=0)


def synthetic_load_day(behavior: ConsumptionBehavior | None = None, month: int = 6) -> pd.Series:
    """A home's noise-free day in ``month`` (0-11), kWh per hour, with no
    per-home variation (scale 1, no shift, no activities). The behavior
    (standard when None) becomes a profile through ``profile_for``, as in
    ``MicrogridModel._make_consumption_profile``."""
    profile = profile_for(
        behavior or ConsumptionBehavior(), step_hours=STEP_HOURS, steps_per_day=STEPS_PER_DAY,
        rng=np.random.default_rng(0), start_day_of_year=_MONTH_START[month], noise_sigma_kw=0.0,
    )
    steps = pd.Series([profile.energy_at(t) for t in range(STEPS_PER_DAY)])
    return steps.groupby(steps.index // 4).sum()


def synthetic_shares(months) -> np.ndarray:
    """Mean hourly shares of the standard day over ``months`` (1-12)."""
    days = [synthetic_load_day(month=m - 1).to_numpy() for m in months]
    return np.mean([d / d.sum() for d in days], axis=0)


def _shape_stats(shares: np.ndarray, reference: np.ndarray) -> dict:
    return {
        "correlation": float(np.corrcoef(shares, reference)[0, 1]),
        "mean_abs_diff_pp": float(100 * np.abs(shares - reference).mean()),
        "morning_peak_hour": int(np.argmax(shares[4:12]) + 4),
        "evening_peak_hour": int(np.argmax(shares[15:24]) + 15),
        "night_share": float(shares[0:6].sum()),
    }


def load_comparison(load: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(shape table, per-home table). Shapes: the synthetic day and every
    home, for the whole year and each season, hours as columns 0-23."""
    seasons = {"all": tuple(range(1, 13)), **SEASONS}
    references = {season: synthetic_shares(months) for season, months in seasons.items()}
    shapes = [{"source": "synthetic", "season": season, **_shape_stats(ref, ref), **{str(h): ref[h] for h in range(24)}}
              for season, ref in references.items()]
    homes = []
    for name in load.columns:
        series = load[name].dropna()
        daily = series.groupby(series.index.date).sum()
        months = pd.to_datetime(pd.Series(daily.index)).dt.month.to_numpy()
        row = {"home": name, "days": len(daily), "daily_kwh": float(daily.mean())}
        for season, chosen in SEASONS.items():
            row[f"daily_kwh_{season}"] = float(daily[np.isin(months, chosen)].mean())
        homes.append(row)
        shares = hourly_shares(series)
        for season, chosen in seasons.items():
            picked = shares[pd.to_datetime(pd.Series(shares.index)).dt.month.isin(chosen).to_numpy()]
            if picked.empty:
                continue
            mean = picked.mean().reindex(range(24)).to_numpy()
            shapes.append({"source": name, "season": season, **_shape_stats(mean, references[season]),
                           **{str(h): mean[h] for h in range(24)}})
    return pd.DataFrame(shapes), pd.DataFrame(homes)


def home_spread(homes: pd.DataFrame) -> float:
    """Coefficient of variation of the homes' mean daily consumption (the
    heat-pump-free variant of residential4 is not a home of its own)."""
    values = homes.loc[~homes["home"].str.contains("_no_"), "daily_kwh"]
    return statistics.stdev(values) / statistics.mean(values)


# --- Load: Turkey (EPİAŞ profile coefficients) ------------------------------

EPIAS_GROUP, EPIAS_READING = "Mesken - AG", "Tek Zamanlı"
ISTANBUL_ORGS = ("BOĞAZİÇİ ELEKTRİK DAĞITIM A.Ş.", "İSTANBUL ANADOLU YAKASI ELEKTRİK DAĞITIM A.Ş.")
_XLSX = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def read_epias(path: Path, group: str = EPIAS_GROUP, reading: str = EPIAS_READING) -> pd.DataFrame:
    """One EPİAŞ "Ağırlıklandırılmış Profil Katsayıları" month: per
    distribution company and local hour, the share of that month's energy
    (single-time residential: the shares of a company sum to 1).

    The workbook is read as plain XML with the standard library; nothing in
    it runs. Columns: DONEM, ORG_ID, ORG_AD, PROFIL_ABONE_GRUP_ID,
    PROFIL_ABONE_GRUP, OKUMA_TIP_ID, OKUMA_TIP, SAAT (Excel date), CARPAN.
    """
    with zipfile.ZipFile(path) as book:
        strings = ["".join(t.text or "" for t in si.iter(f"{_XLSX}t"))
                   for si in ET.fromstring(book.read("xl/sharedStrings.xml")).iter(f"{_XLSX}si")]
        rows = []
        with book.open("xl/worksheets/sheet1.xml") as sheet:
            for _, el in ET.iterparse(sheet):
                if el.tag != f"{_XLSX}row":
                    continue
                cells = [strings[int(c.findtext(f"{_XLSX}v"))] if c.get("t") == "s" else c.findtext(f"{_XLSX}v")
                         for c in el.iter(f"{_XLSX}c")]
                el.clear()
                if len(cells) == 9 and cells[4] == group and cells[6] == reading:
                    rows.append((cells[2], float(cells[7]), float(cells[8])))
    frame = pd.DataFrame(rows, columns=["org", "excel_time", "coef"])
    frame["time"] = (pd.Timestamp("1899-12-30") + pd.to_timedelta(frame.pop("excel_time"), unit="D")).dt.round("h")
    return frame


def epias_shape(frame: pd.DataFrame, orgs=None) -> np.ndarray:
    """Hourly shares of a day (0-23), mean over the days of the month and
    over the companies (all, or ``orgs``)."""
    if orgs is not None:
        frame = frame[frame["org"].isin(orgs)]
    frame = frame.assign(date=frame["time"].dt.date, hour=frame["time"].dt.hour)
    shapes = []
    for _, org in frame.groupby("org"):
        day = org.groupby(["date", "hour"])["coef"].sum().unstack("hour")
        shapes.append(day.div(day.sum(axis=1), axis=0).mean().reindex(range(24)).to_numpy())
    return np.mean(shapes, axis=0)


def epias_comparison(paths: list[Path]) -> pd.DataFrame:
    """Per month: Turkey (all companies) and Istanbul against the synthetic
    day of the same month. Since Kalibrasyon Planı, Aşama 3 the model's curve
    is the Istanbul one, so that row checks the copy, the Turkey row the
    choice of region."""
    rows = []
    for path in sorted(paths):
        frame = read_epias(path)
        month = int(frame["time"].dt.month.mode()[0])
        reference = synthetic_shares([month])
        for region, orgs in (("turkey", None), ("istanbul", ISTANBUL_ORGS)):
            present = frame["org"].nunique() if orgs is None else int(frame["org"].isin(orgs).groupby(frame["org"]).any().sum())
            if present == 0:
                continue  # the workbook has no company of this region
            shape = epias_shape(frame, orgs)
            rows.append({"month": month, "region": region, "companies": present,
                         "midday_share": float(shape[11:16].sum()), **_shape_stats(shape, reference),
                         **{str(h): shape[h] for h in range(24)}})
    return pd.DataFrame(rows)


def load_table(epias: pd.DataFrame, region: str = "istanbul") -> np.ndarray:
    """12 x 24 hourly shares, one row per month (January first), for the
    model's base load curve (Kalibrasyon Planı, Aşama 1). All twelve months
    are needed: a missing one would leave a hole in the model's year."""
    rows = epias[epias["region"] == region].sort_values("month")
    if rows["month"].tolist() != list(range(1, 13)):
        raise ValueError(f"{region}: need all twelve months, got {rows['month'].tolist()}")
    return rows[[str(h) for h in range(24)]].to_numpy()


def load_table_source(table: np.ndarray, name: str = "EPIAS_ISTANBUL_HOURLY_SHARE") -> str:
    """``table`` as the Python constant pasted into ``profiles/consumption.py``:
    six decimals, three lines of eight hours per month."""
    lines = [f"{name} = ("]
    for month, row in zip(MONTHS, table):
        lines.append(f"    (  # {month}")
        lines += ["        " + " ".join(f"{v:.6f}," for v in row[start:start + 8]) for start in (0, 8, 16)]
        lines.append("    ),")
    return "\n".join(lines + [")"]) + "\n"


# --- Community: per-home variation keeps the mean on the measured curve -----

COMMUNITY_HOMES = 1000


def community_check(homes: int = COMMUNITY_HOMES, seed: int = SEEDS[0]) -> pd.DataFrame:
    """Per month: ``homes`` standard consumers built by ``MicrogridModel``
    itself (so with its own per-home draws), noise off, their first day.
    The mean of the homes against the EPİAŞ Istanbul curve the model starts
    from (Kalibrasyon Planı, Aşama 3: correlation >= 0.98, midday 11-15
    within 1 point), and the spread of the homes' daily energy (CV 0.3 ±
    0.05) and of their shape (mean correlation of one home with the table)."""
    rows = []
    for month in range(12):
        config_kwargs = dict(num_prosumers=0, num_consumers=homes, market_backend="logging",
                             seed=seed, start_day_of_year=_MONTH_START[month])
        with MicrogridModel(**config_kwargs) as model:
            days = []
            for agent in model.agents:
                profile = agent.consumption_profile
                profile.noise_sigma_kw = 0.0  # this run only; the model is not stepped
                steps = np.array([profile.energy_at(t) for t in range(STEPS_PER_DAY)])
                days.append(steps.reshape(24, -1).sum(axis=1))
        days = np.array(days)
        table = np.array(EPIAS_ISTANBUL_HOURLY_SHARE[month]) / sum(EPIAS_ISTANBUL_HOURLY_SHARE[month])
        mean = days.mean(axis=0) / days.mean(axis=0).sum()
        energy = days.sum(axis=1)
        rows.append({
            "month": MONTHS[month],
            "correlation": float(np.corrcoef(mean, table)[0, 1]),
            "midday_diff_pp": float(100 * (mean[11:16].sum() - table[11:16].sum())),
            "mean_abs_diff_pp": float(100 * np.abs(mean - table).mean()),
            "daily_kwh_mean": float(energy.mean()),
            "daily_kwh_cv": float(energy.std(ddof=1) / energy.mean()),
            "home_correlation_mean": float(np.mean([np.corrcoef(d, table)[0, 1] for d in days])),
            "home_peak_to_mean": float(np.mean(days.max(axis=1) / days.mean(axis=1))),
            "table_peak_to_mean": float(table.max() * 24),
        })
    return pd.DataFrame(rows)


def _community_lines(community: pd.DataFrame, homes: int, seed: int) -> list[str]:
    lines = [
        "## Community: the mean of the homes against the measured curve",
        "",
        f"{homes} standard consumers built by `MicrogridModel` (seed {seed}, first day of each month,",
        "noise off). The model starts from the EPİAŞ Istanbul curve; each home draws a level, a",
        f"shift and has daily activities (`HomeSpreadConfig`: {HomeSpreadConfig()}).",
        "Targets (Kalibrasyon Planı, Aşama 3): correlation of the mean >= 0.98, midday 11-15 within",
        "1 point, daily energy CV 0.3 ± 0.05. Peak/mean: highest hour over the day's mean hour.",
        "",
        "| Month | Correlation | Midday diff (pp) | Mean abs. diff (pp) | kWh/day | CV | One home vs table | Peak/mean homes | Peak/mean table |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in community.itertuples():
        lines.append(f"| {r.month} | {r.correlation:.3f} | {r.midday_diff_pp:+.2f} | {r.mean_abs_diff_pp:.3f} | "
                     f"{r.daily_kwh_mean:.2f} | {r.daily_kwh_cv:.3f} | {r.home_correlation_mean:.2f} | "
                     f"{r.home_peak_to_mean:.2f} | {r.table_peak_to_mean:.2f} |")
    return lines + [""]


# --- What if: the run with the PV and tariff the data point to --------------
# Not a change to the model: the same MicrogridModel with settings it already
# has. Before Kalibrasyon Planı, Aşama 3 it also fitted the standard home to
# the EPİAŞ shape (``load_tr``); the model now uses that curve itself.

WHATIF_SEASONS = {"summer": 172, "winter": 355}  # Phase 6 seasons (June 21, Dec 21)
WHATIF_AGENTS = 10
WHATIF_SCENARIOS = ("model", "pv_pvgis", "tariff_2026", "tariff_2026_low_feed_in")
# Model Doğrulama Planı, Aşama 3. Single-time residential tariff from 4 April
# 2026 (EPDK decision 14461, as reported by retail-price sites; not read from
# EPDK itself): 3.24 TL/kWh with taxes up to 8 kWh a day, which the standard
# home stays under. What a home is paid for its surplus is not settled by
# the sources: one names "the single-time active energy price", given as
# 0.494065 TL/kWh for the low tier. The model keeps 1.20.
TARIFF_2026_RETAIL = 3.24
TARIFF_2026_LOW_FEED_IN = 0.494065


def _whatif_run(season: str, scenario: str, seed: int, backend: str, days: int, pv_ratio: float) -> dict:
    # Imported here: perf_scale loads pyzmq, which the profile comparison does not need.
    from experiments.perf_scale import make_config

    config = make_config(WHATIF_AGENTS, backend, days, seed, start_day_of_year=WHATIF_SEASONS[season])
    if scenario == "pv_pvgis":
        config.pv_peak_kw = config.pv_peak_kw * pv_ratio
    if scenario.startswith("tariff_2026"):
        feed_in = TARIFF_2026_LOW_FEED_IN if scenario.endswith("low_feed_in") else config.tariff.feed_in_tl_per_kwh
        config.tariff = TariffConfig(feed_in_tl_per_kwh=feed_in, retail_tl_per_kwh=TARIFF_2026_RETAIL)
    with MicrogridModel(config=config) as model:
        model.run()
        return run_kpis(model)


def whatif(monthly: pd.DataFrame, seeds=SEEDS, days: int = 3) -> tuple[pd.DataFrame, dict]:
    """Each season x scenario x seed: logging and cda, the dependence
    reduction and the saving. PV: the peak power scaled by PVGIS / synthetic
    for the season's month (about 1 since the PV table is PVGIS's)."""
    rows, settings = [], {}
    for season, day in WHATIF_SEASONS.items():
        month = month_of_day(day)
        pv_ratio = float(monthly["pvgis_kwh_per_kwp_day"].iloc[month] / monthly["synthetic_kwh_per_kwp_day"].iloc[month])
        settings[season] = {"pv_ratio": pv_ratio, "month": MONTHS[month]}
        for scenario in WHATIF_SCENARIOS:
            for seed in seeds:
                base = _whatif_run(season, scenario, seed, "logging", days, pv_ratio)
                p2p = _whatif_run(season, scenario, seed, "cda", days, pv_ratio)
                rows.append({
                    "season": season, "scenario": scenario, "seed": seed,
                    "dependence_logging": base["grid_dependence"], "dependence_cda": p2p["grid_dependence"],
                    "reduction_pct": reduction_pct(p2p["grid_dependence"], base["grid_dependence"]),
                    "saving_tl": base["community_cost_tl"] - p2p["community_cost_tl"],
                    "local_kwh": p2p["local_traded_kwh"], "match_rate": p2p["match_rate"],
                })
    return pd.DataFrame(rows), settings


# --- Report ------------------------------------------------------------------


def plot_pv(monthly: pd.DataFrame, path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(10, 4.4), layout="constrained")
    x = np.arange(12)
    flat = "pvgis_horizontal_kwh_per_kwp_day" in monthly
    width = 0.27 if flat else 0.4
    tilted = monthly["pvgis_kwh_per_kwp_day"]
    ax.bar(x - width, tilted, width, color="#2a78d6", label="PVGIS 30° south, mean of years",
           yerr=[tilted - monthly["pvgis_year_min"], monthly["pvgis_year_max"] - tilted],
           capsize=3, error_kw={"linewidth": 1, "ecolor": "#52514e"})
    if flat:
        ax.bar(x, monthly["pvgis_horizontal_kwh_per_kwp_day"], width, color="#8aa0b8", label="PVGIS horizontal")
    ax.bar(x + (width if flat else 0), monthly["synthetic_kwh_per_kwp_day"], width,
           color="#e39b2b", label="Synthetic (model)")
    ax.plot(x + (width if flat else 0), monthly["table_kwh_per_kwp_day"], "k_", markersize=12,
            label="Table the model targets")
    ax.set_xticks(x, MONTHS)
    ax.set_ylabel("kWh per kWp per day")
    ax.set_title("PV yield by month, 1 kWp (whiskers: lowest and highest year)")
    ax.legend(frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    fig.savefig(path, dpi=150)
    plt.close(fig)


def plot_load(shapes: pd.DataFrame, path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    hours = [str(h) for h in range(24)]
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2), sharey=True, layout="constrained")
    synthetic = shapes[shapes["source"] == "synthetic"].iloc[0][hours].astype(float) * 100
    for ax, season in zip(axes, SEASONS):
        # One line per home; the heat-pump-free variant stays in the tables only.
        homes = shapes[(shapes["season"] == season) & (shapes["source"] != "synthetic")
                       & ~shapes["source"].str.contains("_no_")]
        for _, row in homes.iterrows():
            ax.plot(range(24), row[hours].astype(float) * 100, color="#8aa0b8", linewidth=1,
                    linestyle="--" if row["source"].startswith(HEAT_PUMP_HOMES) else "-")
        ax.plot(range(24), synthetic, color="#c4524a", linewidth=2.5, label="Synthetic (model)")
        ax.plot([], [], color="#8aa0b8", label="OPSD homes (dashed: heat pump)")
        ax.set_title(f"OPSD {season} vs synthetic")
        ax.set_xlabel("Hour of day")
        ax.spines[["top", "right"]].set_visible(False)
    axes[0].set_ylabel("Share of the day's energy (%)")
    axes[0].legend(frameon=False)
    fig.savefig(path, dpi=150)
    plt.close(fig)


_MONTH_DAYS = np.array([31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31])


def plot_epias(epias: pd.DataFrame, path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    hours = [str(h) for h in range(24)]
    months = [m for m in (month_of_day(d) + 1 for d in WHATIF_SEASONS.values()) if m in set(epias["month"])]
    months = months or sorted(epias["month"].unique())[:2]
    fig, axes = plt.subplots(1, len(months), figsize=(5.5 * len(months), 4.2), sharey=True,
                             layout="constrained", squeeze=False)
    for ax, month in zip(axes[0], months):
        for region, color in (("turkey", "#2a78d6"), ("istanbul", "#8aa0b8")):
            row = epias[(epias["month"] == month) & (epias["region"] == region)]
            if not row.empty:
                ax.plot(range(24), row.iloc[0][hours].astype(float) * 100, color=color, linewidth=2,
                        label=f"EPİAŞ {'Türkiye' if region == 'turkey' else 'İstanbul'}")
        ax.plot(range(24), synthetic_shares([month]) * 100, color="#c4524a", linewidth=2.5,
                linestyle="--", label="Synthetic standard day (model)")
        ax.set_title(f"Residential load, {MONTHS[month - 1]} 2021")
        ax.set_xlabel("Hour of day")
        ax.spines[["top", "right"]].set_visible(False)
    axes[0][0].set_ylabel("Share of the day's energy (%)")
    axes[0][0].legend(frameon=False)
    fig.savefig(path, dpi=150)
    plt.close(fig)


def _epias_lines(epias: pd.DataFrame) -> list[str]:
    reference = synthetic_shares([month_of_day(WHATIF_SEASONS["summer"]) + 1])
    lines = [
        "## Load: Turkey (EPİAŞ profile coefficients, 2021)",
        "",
        "EPİAŞ \"Ağırlıklandırılmış Profil Katsayıları\", group `Mesken - AG`, single-time reading:",
        "the share of a month's residential energy in each hour, per distribution company (aggregate",
        "of many homes, so smoother than a single home). Turkey = mean of all companies; Istanbul =",
        "Boğaziçi and Anadolu Yakası.",
        "",
        "Each month is compared with the synthetic standard day of that month (the model's curve",
        "is the Istanbul one since Kalibrasyon Planı, Aşama 3).",
        "",
        f"Synthetic standard day, {MONTHS[month_of_day(WHATIF_SEASONS['summer'])]}: midday (11-15) {100 * reference[11:16].sum():.1f}%, night (0-6) "
        f"{100 * reference[0:6].sum():.1f}%, evening peak {int(np.argmax(reference[15:24]) + 15)}:00.",
        "",
        "| Month | Region | Correlation | Mean abs. diff (pp) | Midday 11-15 | Night 0-6 | Evening peak |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in epias.sort_values(["month", "region"], ascending=[True, False]).itertuples():
        lines.append(f"| {MONTHS[row.month - 1]} | {row.region} | {row.correlation:.2f} | {row.mean_abs_diff_pp:.2f} | "
                     f"{100 * row.midday_share:.1f}% | {100 * row.night_share:.1f}% | {row.evening_peak_hour}:00 |")
    return lines + [""]


def _whatif_lines(runs: pd.DataFrame, settings: dict, seeds, days: int) -> list[str]:
    lines = [
        "## What if: the model with the PV and tariff the data point to",
        "",
        f"{WHATIF_AGENTS} agents, {days} days from day {WHATIF_SEASONS['summer']} (summer) and "
        f"{WHATIF_SEASONS['winter']} (winter), seeds {list(seeds)}, `logging` vs `cda`. Not a model change:",
        "`pv_pvgis` scales the PV peak power by PVGIS 30° (mean of years) / synthetic for that month.",
        "`model` is the Phase 6 setting.",
        f"`tariff_2026`: retail {TARIFF_2026_RETAIL} TL/kWh (single-time residential from 4 April 2026,",
        f"low tier, taxes included), feed-in kept at 1.20; `tariff_2026_low_feed_in`: feed-in {TARIFF_2026_LOW_FEED_IN}",
        "(the low-tier active energy price, one source's reading of the residential purchase price).",
        "Both keep the model's PV and load. Residential netting in Turkey is monthly, which the model",
        "does not represent (it settles every 15 minutes); see the plan, Aşama 3.",
        "",
    ]
    for season, setting in settings.items():
        lines.append(f"- {season} ({setting['month']}): PV ratio {setting['pv_ratio']:.3f}")
    lines += [
        "",
        "| Season | Scenario | Dependence logging | Dependence cda | Reduction | Saving (TL) | Local kWh | Match rate |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for (season, scenario), g in runs.groupby(["season", "scenario"], sort=False):
        sd = g["reduction_pct"].std(ddof=1) if len(g) > 1 else 0.0
        lines.append(
            f"| {season} | {scenario} | {100 * g['dependence_logging'].mean():.1f}% | {100 * g['dependence_cda'].mean():.1f}% | "
            f"{g['reduction_pct'].mean():.1f}% ± {sd:.1f} | {g['saving_tl'].mean():.1f} | {g['local_kwh'].mean():.1f} | "
            f"{g['match_rate'].mean():.3f} |")
    return lines + ["", "± is the sample standard deviation over the seeds.", ""]


def write_summary(monthly: pd.DataFrame, years: pd.DataFrame, shapes: pd.DataFrame, homes: pd.DataFrame,
                  counts: dict, seeds, path: Path, extra: list[str] | None = None) -> None:
    flat = "pvgis_horizontal_kwh_per_kwp_day" in monthly
    annual_syn = float((monthly["synthetic_kwh_per_kwp_day"] * _MONTH_DAYS).sum())
    annual_years = (years * _MONTH_DAYS).sum(axis=1)
    annual_pvgis = float(annual_years.mean())
    above = [r.month for r in monthly.itertuples() if r.synthetic_kwh_per_kwp_day > r.pvgis_year_max]
    below = [r.month for r in monthly.itertuples() if r.synthetic_kwh_per_kwp_day < r.pvgis_year_min]
    lines = [
        "# Profile validation (Model Doğrulama Planı, Aşama 1)",
        "",
        f"Synthetic PV: `SolarProfile`, 1 kWp, start day 1, 365 days, mean of seeds {list(seeds)}.",
        f"PVGIS: 5.3, SARAH3, Istanbul 41.01/28.98, {years.index.min()}-{years.index.max()} "
        f"({len(years)} years), 1 kWp, 14% loss, 30° south" + (", and horizontal" if flat else "")
        + ", local time UTC+3.",
        "Synthetic load: standard `ConsumptionProfile` of each month, no per-home variation, noise off.",
        "OPSD: Household Data 2020-04-15, Konstanz (DE), local time, complete days only.",
        "",
        "## PV",
        "",
        f"Annual yield: synthetic {annual_syn:.1f} kWh/kWp; PVGIS 30° mean {annual_pvgis:.1f} "
        f"(years {annual_years.min():.1f}-{annual_years.max():.1f}), synthetic "
        f"{100 * (annual_syn / annual_pvgis - 1):+.1f}%.",
        f"Synthetic above every year's value in: {', '.join(above) or 'no month'}; "
        f"below every year's value in: {', '.join(below) or 'no month'}.",
        "",
        "| Month | Table | Synthetic | PVGIS 30° mean | Years min-max | Diff | "
        + ("PVGIS 0° | Diff 0° | " if flat else "") + "Lit h syn / PVGIS | Mean hour syn / PVGIS |",
        "|---|---|---|---|---|---|" + ("---|---|" if flat else "") + "---|---|",
    ]
    for row in monthly.itertuples():
        horizontal = (f"{row.pvgis_horizontal_kwh_per_kwp_day:.2f} | {row.diff_horizontal_pct:+.1f}% | "
                      if flat else "")
        lines.append(
            f"| {row.month} | {row.table_kwh_per_kwp_day:.2f} | {row.synthetic_kwh_per_kwp_day:.2f} | "
            f"{row.pvgis_kwh_per_kwp_day:.2f} | {row.pvgis_year_min:.2f}-{row.pvgis_year_max:.2f} | "
            f"{row.diff_pct:+.1f}% | {horizontal}{row.synthetic_lit_hours:.1f} / "
            f"{row.pvgis_lit_hours:.1f} | {row.synthetic_mean_hour:.2f} / {row.pvgis_mean_hour:.2f} |"
        )
    lines += [
        "",
        "Years min-max: the lowest and highest mean daily yield of that month over the years (30°).",
        "Lit hours: PVGIS is hourly, so a day's count is whole hours. Mean hour: the output-weighted",
        "hour; the synthetic step is stamped at its start, PVGIS at the floored local hour, so",
        "differences under half an hour are within the time resolution.",
        "",
        "## Load",
        "",
        f"Synthetic standard home: {synthetic_load_day().sum():.2f} kWh/day.",
        "",
        "| Home | Days kept / dropped | kWh/day | Summer | Winter | PV exported |",
        "|---|---|---|---|---|---|",
    ]
    for row in homes.itertuples():
        kept = counts[row.home]
        exported = "no PV" if np.isnan(kept["exported_pv"]) else f"{100 * kept['exported_pv']:.0f}%"
        lines.append(f"| {row.home} | {kept['days']} / {kept['dropped_days']} | {row.daily_kwh:.2f} | "
                     f"{row.daily_kwh_summer:.2f} | {row.daily_kwh_winter:.2f} | {exported} |")
    lines += [
        "",
        f"Spread between homes (coefficient of variation of kWh/day): OPSD {home_spread(homes):.2f} "
        f"({len(homes[~homes['home'].str.contains('_no_')])} homes), synthetic {HomeSpreadConfig().level_cv:.2f} "
        "(the per-home level draw, before behavior types).",
        "",
        "Shape against the synthetic day of the same months (hourly shares of a day):",
        "",
        "| Home | Season | Correlation | Mean abs. diff (pp) | Morning peak | Evening peak | Night share 0-6 |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in shapes.itertuples():
        lines.append(f"| {row.source} | {row.season} | {row.correlation:.2f} | {row.mean_abs_diff_pp:.2f} | "
                     f"{row.morning_peak_hour}:00 | {row.evening_peak_hour}:00 | {100 * row.night_share:.1f}% |")
    lines += [
        "",
        "OPSD homes are German: they test the shape of the curve, not the level of a Turkish home.",
        "residential1 is left out (PV without an export meter). The consumption of a PV home is",
        "derived (import + PV - export) and leans on its PV meter; a low exported share means a",
        "large midday load or a load the data does not name, which this file cannot tell apart.",
        "Homes without PV (residential2 and 5) are read directly from the import meter.",
        "",
    ]
    path.write_text("\n".join(lines + (extra or [])) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--pvgis", type=Path, default=PVGIS_PATH, help="PVGIS hourly JSON, 30° south")
    parser.add_argument("--pvgis-horizontal", type=Path, default=PVGIS_HORIZONTAL_PATH,
                        help="PVGIS hourly JSON for a horizontal panel; skipped if the file is missing")
    parser.add_argument("--opsd", type=Path, default=OPSD_PATH)
    parser.add_argument("--epias-dir", type=Path, default=EPIAS_DIR,
                        help="folder of EPİAŞ monthly profile workbooks; skipped if it has none")
    parser.add_argument("--skip-whatif", action="store_true")
    parser.add_argument("--community-homes", type=int, default=COMMUNITY_HOMES)
    parser.add_argument("--whatif-days", type=int, default=3)
    parser.add_argument("--seeds", type=int, nargs="+", default=list(SEEDS))
    parser.add_argument("--out", type=Path, default=RESULTS_DIR)
    args = parser.parse_args(argv)
    for path in (args.pvgis, args.opsd):
        if not path.is_file():
            parser.error(f"{path} not found; download steps are in data/README.md")

    real = real_pv(args.pvgis)
    horizontal = real_pv(args.pvgis_horizontal) if args.pvgis_horizontal.is_file() else None
    monthly = pv_monthly(synthetic_pv(tuple(args.seeds)), real, horizontal)
    years = pv_years(real)
    load, counts = read_opsd(args.opsd)
    shapes, homes = load_comparison(load)
    epias_files = sorted(args.epias_dir.glob(EPIAS_GLOB)) if args.epias_dir.is_dir() else []
    epias = epias_comparison(epias_files) if epias_files else None
    community = community_check(args.community_homes, args.seeds[0])
    runs, settings = (None, {}) if args.skip_whatif else whatif(monthly, tuple(args.seeds), args.whatif_days)

    args.out.mkdir(parents=True, exist_ok=True)
    monthly.to_csv(args.out / "pv_monthly.csv", index=False)
    years.rename(columns=dict(enumerate(MONTHS))).to_csv(args.out / "pv_years.csv")
    shapes.to_csv(args.out / "load_shape.csv", index=False)
    homes.to_csv(args.out / "load_homes.csv", index=False)
    plot_pv(monthly, args.out / "pv.png")
    plot_load(shapes, args.out / "load.png")
    extra = []
    if epias is not None:
        epias.to_csv(args.out / "epias_shape.csv", index=False)
        plot_epias(epias, args.out / "epias.png")
        extra += _epias_lines(epias)
        if sorted(epias.loc[epias["region"] == "istanbul", "month"]) == list(range(1, 13)):
            (args.out / "load_table.py.txt").write_text(load_table_source(load_table(epias)), encoding="utf-8")
    community.to_csv(args.out / "community.csv", index=False)
    extra += _community_lines(community, args.community_homes, args.seeds[0])
    if runs is not None:
        runs.to_csv(args.out / "whatif_runs.csv", index=False)
        extra += _whatif_lines(runs, settings, args.seeds, args.whatif_days)
    write_summary(monthly, years, shapes, homes, counts, args.seeds, args.out / "summary.md", extra)
    print(f"Wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
