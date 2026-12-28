"""The weekly plan tests. `rdl evaluate-plan` runs them and writes one CSV each.

On M5 (real sales):
  base_weeks     last week, or more weeks, as the base for next week's plan
  budget_split   weekly targets from last year's shape against equal weeks
  policies       the weekly plan against the week 2 engine
On the simulated fashion season (fashion.py): season_plans, season_campaigns, season_sizes
"""
from __future__ import annotations

import sqlite3
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

from .backtest import load_store
from .budget import split_budget
from .config import load_yaml
from .data import load_chain_sales, load_events
from .engine import AllocationEngine
from .fashion import evaluate_season
from .metrics import roll_up, summarize
from .plan_engine import PlanEngine
from .seasonality import last_year_dates

CHOICE_WINDOW = ("2015-08-03", "2015-12-20")   # settings are chosen here


def evaluate_plan(db, start: str, end: str, jobs: int | None = None,
                  seeds: int = 20) -> dict[str, pd.DataFrame]:
    with sqlite3.connect(db) as con:
        stores = pd.read_sql_query("SELECT store_id FROM stores", con)["store_id"].tolist()
        chain, events = load_chain_sales(con), load_events(con)
    with ProcessPoolExecutor(jobs) as pool:
        parts = list(pool.map(_one_store, [(str(db), s, start, end) for s in stores]))
    runs = pd.concat([p[0] for p in parts])
    errors = pd.concat([p[1] for p in parts])
    dept = errors.groupby(["window", "base_weeks", "dept_key", "week"], as_index=False).sum(numeric_only=True)
    dept["abs_error"] = (dept["plan"] - dept["actual"]).abs()
    group = lambda d: d.groupby(["window", "base_weeks"])[["abs_error", "actual"]].sum()
    item, by_dept = group(errors), group(dept)
    base = pd.DataFrame({"item_error": item["abs_error"] / item["actual"],
                         "department_error": by_dept["abs_error"] / by_dept["actual"]})
    cols = ["policy", "lost_sales_pct", "sell_through_pct", "avg_stock_units"]
    return {"base_weeks": base.reset_index(),
            "budget_split": _budget_split(chain, events, start, end),
            "policies": roll_up(runs, ["policy"])[cols],
            **evaluate_season(seeds, jobs)}


def _one_store(args):
    db, store_id, start, end = args
    with sqlite3.connect(db) as con:
        data, chain, events = load_store(con, store_id), load_chain_sales(con), load_events(con)
    runs = [summarize(data.simulate(start, end, p), data.cfg.region) for p in (
        AllocationEngine(name="week 2 engine"),
        AllocationEngine(name="week 2 engine, 92% level", service_level=0.92),
        PlanEngine(chain, events),
        PlanEngine(name="weekly plan, no last-year shape"),
        PlanEngine(chain, events, name="weekly plan, no facing", facing=0),
    )]
    return pd.DataFrame(runs), pd.concat([
        _base_errors(data, *CHOICE_WINDOW, "Aug-Dec 2015"), _base_errors(data, start, end, "backtest")])


def _base_errors(data, start, end, window) -> pd.DataFrame:
    """Next week's sales against the average of the last n weeks, per item, summed by department."""
    x, dates = data.matrix.to_numpy(dtype=float), data.matrix.index
    rows = []
    for t in range(dates.searchsorted(pd.Timestamp(start)), dates.searchsorted(pd.Timestamp(end)) - 6, 7):
        actual = x[t:t + 7].sum(axis=0)
        for n in (1, 2, 4, 8):
            if t < 7 * n:
                continue
            plan = x[t - 7 * n:t].sum(axis=0) / n
            for d in np.unique(data.dept):
                i = data.dept == d
                rows.append({"window": window, "base_weeks": n, "week": t,
                             "dept_key": f"{data.cfg.store_id}/{d}", "plan": plan[i].sum(),
                             "actual": actual[i].sum(), "abs_error": np.abs(plan - actual)[i].sum()})
    return pd.DataFrame(rows)


def _budget_split(chain, events, start, end) -> pd.DataFrame:
    """Give each method the true total, and score only how it is spread over weeks."""
    anchors = load_yaml("plan.yaml")["moving_holidays"]
    rows = []
    for name, (a, b) in {"2015, full year": ("2015-01-03", "2016-01-01"), "Aug-Dec 2015": CHOICE_WINDOW,
                         "backtest": (start, end)}.items():
        d = pd.date_range(a, b)
        d = d[:len(d) // 7 * 7]
        week = lambda dates: chain.reindex(dates).to_numpy().reshape(-1, 7).sum(axis=1)
        actual = week(d)
        for method, shape in (
            ("equal weeks", np.ones(len(actual))),
            ("last year, same week", week(last_year_dates(d))),
            ("last year, moving holidays matched", week(last_year_dates(d, events, anchors))),
        ):
            if np.isnan(shape).any() or np.isnan(actual).any():
                continue
            target = split_budget(actual.sum(), shape)
            rows.append({"period": name, "method": method,
                         "weekly_error": np.abs(target - actual).sum() / actual.sum()})
    return pd.DataFrame(rows, columns=["period", "method", "weekly_error"])
