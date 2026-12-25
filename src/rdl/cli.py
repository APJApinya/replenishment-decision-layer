"""Command line entry point.

  rdl load      --raw data/raw --db data/rdl.sqlite
  rdl forecast  --db data/rdl.sqlite
  rdl backtest  --db data/rdl.sqlite --weeks 2 3 4 --engine
  rdl evaluate  --db data/rdl.sqlite          (all week 2 tests)
  rdl recommend --db data/rdl.sqlite --date 2016-05-16
"""
from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

import pandas as pd

from .backtest import evaluate_forecasts, run_backtest
from .data import build_database
from .engine import AllocationEngine
from .experiments import evaluate_engine
from .forecast import FORECASTERS
from .metrics import roll_up
from .policies import CoverWeeksPolicy
from .recommend import recommend

# M5's evaluation file ends on 2016-05-22. The backtest uses the last 20 weeks.
DEFAULT_START = "2016-01-04"
DEFAULT_END = "2016-05-22"


def main(argv=None) -> None:
    p = argparse.ArgumentParser(prog="rdl")
    sub = p.add_subparsers(dest="cmd", required=True)

    pl = sub.add_parser("load", help="Load M5 CSVs into SQLite")
    pl.add_argument("--raw", type=Path, default=Path("data/raw"))
    pl.add_argument("--db", type=Path, default=Path("data/rdl.sqlite"))
    pl.add_argument("--backtest-start", default=DEFAULT_START)

    for name in ("forecast", "backtest"):
        sp = sub.add_parser(name)
        sp.add_argument("--db", type=Path, default=Path("data/rdl.sqlite"))
        sp.add_argument("--start", default=DEFAULT_START)
        sp.add_argument("--end", default=DEFAULT_END)
        sp.add_argument("--out", type=Path, default=Path("reports"))
        if name == "backtest":
            sp.add_argument("--weeks", type=float, nargs="+", default=[2, 3, 4])
            sp.add_argument("--forecaster", choices=list(FORECASTERS), default="ma28")

            sp.add_argument("--engine", action="store_true", help="Also run the allocation engine")
            sp.add_argument("--capacity-weeks", type=float, default=None)

    pe = sub.add_parser("evaluate", help="Run every engine test and write reports/")
    pe.add_argument("--db", type=Path, default=Path("data/rdl.sqlite"))
    pe.add_argument("--start", default=DEFAULT_START)
    pe.add_argument("--end", default=DEFAULT_END)
    pe.add_argument("--out", type=Path, default=Path("reports"))
    pe.add_argument("--jobs", type=int, default=None, help="Stores to run at once")

    pr = sub.add_parser("recommend", help="Order proposals for the last review up to a date")
    pr.add_argument("--db", type=Path, default=Path("data/rdl.sqlite"))
    pr.add_argument("--date", required=True)
    pr.add_argument("--start", default=DEFAULT_START)
    pr.add_argument("--out", type=Path, default=Path("reports"))

    a = p.parse_args(argv)
    if a.cmd == "load":
        build_database(a.raw, a.db, a.backtest_start)
        print(f"Loaded M5 into {a.db}")
        return

    a.out.mkdir(parents=True, exist_ok=True)
    if a.cmd == "evaluate":
        for name, table in evaluate_engine(a.db, a.start, a.end, a.jobs).items():
            table.to_csv(a.out / f"week2_{name}.csv", index=False)
            print(f"\n== {name}\n{table.round(3).to_string(index=False)}")
        return
    if a.cmd == "recommend":
        with sqlite3.connect(a.db) as con:
            df = recommend(con, a.start, a.date)
        df.to_csv(a.out / f"recommendations_{a.date}.csv", index=False)
        print(f"{(df['qty'] > 0).sum()} order lines, {df['qty'].sum()} units, "
              f"{df['store_id'].nunique()} stores")
        return

    with sqlite3.connect(a.db) as con:
        if a.cmd == "forecast":
            df = evaluate_forecasts(con, a.start, a.end)
            df.to_csv(a.out / "forecast_wape.csv", index=False)
            print(df.groupby("forecaster")["wape"].mean().round(3).to_string())
            return
        policies = [CoverWeeksPolicy(w, FORECASTERS[a.forecaster]()) for w in a.weeks]
        if a.engine:
            policies.append(AllocationEngine(FORECASTERS[a.forecaster]()))
        rows = run_backtest(con, a.start, a.end, policies, a.capacity_weeks)

    rows.to_csv(a.out / "backtest_by_store.csv", index=False)
    by_region = roll_up(rows, ["policy", "region"])
    total = roll_up(rows, ["policy"])
    by_region.to_csv(a.out / "backtest_by_region.csv", index=False)
    total.to_csv(a.out / "backtest_total.csv", index=False)
    with pd.option_context("display.float_format", "{:,.3f}".format, "display.width", 140):
        print(total.to_string(index=False))
        print()
        print(by_region.to_string(index=False))


if __name__ == "__main__":
    main()
