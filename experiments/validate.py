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

Run from the repo root once the data is downloaded (see data/README.md):

    python -m experiments.validate

writes ``results/validation/``: ``pv_monthly.csv``, ``pv_years.csv``, ``load_shape.csv``,
``load_homes.csv``, ``pv.png``, ``load.png`` and ``summary.md``.
"""

from __future__ import annotations

import argparse
import statistics
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from microgrid.profiles.consumption import ConsumptionProfile
from microgrid.profiles.real_data import ISTANBUL_UTC_OFFSET, read_pvgis
from microgrid.profiles.solar import ISTANBUL_KWH_PER_KWP_DAY, SolarProfile, month_of_day

PVGIS_PATH = Path("data/raw/pvgis/istanbul_2005_2023_angle30.json")
PVGIS_HORIZONTAL_PATH = Path("data/raw/pvgis/istanbul_2005_2023_angle0.json")
OPSD_PATH = Path("data/raw/opsd/household_data_15min_singleindex.csv")
RESULTS_DIR = Path("results/validation")
SEEDS = (42, 43, 44, 45, 46)
STEPS_PER_DAY = 96
STEP_HOURS = 24 / STEPS_PER_DAY
SEASONS = {"summer": (6, 7, 8), "winter": (12, 1, 2)}
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
# The per-home load scale is uniform(0.7, 1.3): its coefficient of variation.
SYNTHETIC_HOME_CV = (0.6 / 12**0.5) / 1.0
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


def synthetic_load_day() -> pd.Series:
    """The standard home's noise-free day, kWh per hour (scale 1)."""
    profile = ConsumptionProfile(
        step_hours=STEP_HOURS, steps_per_day=STEPS_PER_DAY, rng=np.random.default_rng(0),
        noise_sigma_kw=0.0,
    )
    steps = pd.Series([profile.energy_at(t) for t in range(STEPS_PER_DAY)])
    return steps.groupby(steps.index // 4).sum()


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
    synthetic = synthetic_load_day()
    reference = (synthetic / synthetic.sum()).to_numpy()
    shapes = [{"source": "synthetic", "season": "all", **_shape_stats(reference, reference),
               **{str(h): reference[h] for h in range(24)}}]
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
        for season, chosen in {"all": tuple(range(1, 13)), **SEASONS}.items():
            picked = shares[pd.to_datetime(pd.Series(shares.index)).dt.month.isin(chosen).to_numpy()]
            if picked.empty:
                continue
            mean = picked.mean().reindex(range(24)).to_numpy()
            shapes.append({"source": name, "season": season, **_shape_stats(mean, reference),
                           **{str(h): mean[h] for h in range(24)}})
    return pd.DataFrame(shapes), pd.DataFrame(homes)


def home_spread(homes: pd.DataFrame) -> float:
    """Coefficient of variation of the homes' mean daily consumption (the
    heat-pump-free variant of residential4 is not a home of its own)."""
    values = homes.loc[~homes["home"].str.contains("_no_"), "daily_kwh"]
    return statistics.stdev(values) / statistics.mean(values)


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


def write_summary(monthly: pd.DataFrame, years: pd.DataFrame, shapes: pd.DataFrame, homes: pd.DataFrame,
                  counts: dict, seeds, path: Path) -> None:
    synthetic = synthetic_load_day()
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
        "Synthetic load: standard `ConsumptionProfile`, scale 1, noise off.",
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
        f"Synthetic standard home: {synthetic.sum():.2f} kWh/day.",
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
        f"({len(homes[~homes['home'].str.contains('_no_')])} homes), synthetic {SYNTHETIC_HOME_CV:.2f} "
        "(uniform 0.7-1.3 scale, before behavior types).",
        "",
        "Shape against the synthetic day (hourly shares of a day):",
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
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--pvgis", type=Path, default=PVGIS_PATH, help="PVGIS hourly JSON, 30° south")
    parser.add_argument("--pvgis-horizontal", type=Path, default=PVGIS_HORIZONTAL_PATH,
                        help="PVGIS hourly JSON for a horizontal panel; skipped if the file is missing")
    parser.add_argument("--opsd", type=Path, default=OPSD_PATH)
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

    args.out.mkdir(parents=True, exist_ok=True)
    monthly.to_csv(args.out / "pv_monthly.csv", index=False)
    years.rename(columns=dict(enumerate(MONTHS))).to_csv(args.out / "pv_years.csv")
    shapes.to_csv(args.out / "load_shape.csv", index=False)
    homes.to_csv(args.out / "load_homes.csv", index=False)
    plot_pv(monthly, args.out / "pv.png")
    plot_load(shapes, args.out / "load.png")
    write_summary(monthly, years, shapes, homes, counts, args.seeds, args.out / "summary.md")
    print(f"Wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
