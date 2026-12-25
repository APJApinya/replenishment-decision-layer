"""The week 2 tests. `rdl evaluate` runs them all and writes one CSV each.

  policies      engine against the cover rules, including the best mix by region
  ablation      the engine with one part switched off at a time
  capacity      the same comparison in smaller stores
  stockouts     how much hidden demand the correction recovers
  launches      first-28-day forecasts for items that really launched in M5
  new_items     a full simulation with 10% of items stripped of their history
"""
from __future__ import annotations

import sqlite3
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

from .backtest import load_store
from .censoring import correct_stockouts
from .coldstart import similar_item_prior
from .engine import AllocationEngine
from .forecast import MovingAverageWeekday, SeasonalNaive
from .metrics import roll_up, summarize
from .policies import CoverWeeksPolicy

# Best pair of cover rules (one per region, half-week steps) at the engine's
# stock level, chosen on Aug to Dec 2015 like the engine's service level.
MIX = {"bangkok": 2, "upcountry": 4}
MIX_NAME = "cover_2w_bangkok_4w_upcountry"
CAPACITY_WEEKS = [8, 3, 2, 1.5]  # first one is the configured capacity
HIDDEN_SHARE = 0.10
LAUNCH_SPLIT = "2014-08-01"  # settings were chosen on launches before this date


def evaluate_engine(db, start: str, end: str, jobs: int | None = None) -> dict[str, pd.DataFrame]:
    with sqlite3.connect(db) as con:
        stores = pd.read_sql_query("SELECT store_id FROM stores", con)["store_id"].tolist()
    args = [(str(db), s, start, end) for s in stores]
    if jobs == 1:
        parts = [_one_store(a) for a in args]
    else:
        with ProcessPoolExecutor(jobs) as pool:
            parts = list(pool.map(_one_store, args))
    raw = {k: pd.concat([p[k] for p in parts], ignore_index=True) for k in parts[0]}
    cols = ["lost_sales_pct", "sell_through_pct", "avg_stock_units", "ending_stock_units"]

    runs = raw["runs"]
    main = _with_mix(runs[(runs["test"] == "policies")])
    out = {
        "policies": roll_up(main, ["policy"])[["policy"] + cols],
        "policies_by_region": roll_up(main, ["policy", "region"])[["policy", "region"] + cols],
        "ablation": roll_up(runs[runs["test"] == "ablation"], ["policy"])[["policy"] + cols],
    }
    cap = pd.concat([_with_mix(g).assign(capacity_weeks=w) for w, g in
                     runs[runs["test"] == "capacity"].groupby("capacity_weeks")])
    out["capacity"] = roll_up(cap, ["capacity_weeks", "policy"])[["capacity_weeks", "policy"] + cols]
    out["capacity"]["orders_cut"] = cap.groupby(["capacity_weeks", "policy"])[
        "capacity_bound_orders"].sum().to_numpy()

    st = raw["stockouts"].groupby("region").sum(numeric_only=True)
    st.loc["all"] = st.sum()
    st["hidden_demand_recovered"] = (st["corrected"] - st["recorded"]) / (st["true"] - st["recorded"])
    out["stockouts"] = st.reset_index()

    la = raw["launches"]
    la["period"] = np.where(la["launch"] < LAUNCH_SPLIT, "used to set k and factor", "held out")
    out["launches"] = pd.DataFrame([
        {"period": p, "method": m, "launches": len(g), "actual_per_day": g["actual"].mean(),
         "forecast_per_day": g[m].mean(),
         "wape": (g["actual"] - g[m]).abs().sum() / g["actual"].sum()}
        for p, g in la.groupby("period") for m in ("dept_average", "similar_items", "engine")])

    n = raw["new_items"].groupby("policy").sum(numeric_only=True)
    n["lost_sales_pct"] = 1 - n["sales"] / n["demand"]
    out["new_items"] = n.reset_index()
    return out


def _with_mix(rows: pd.DataFrame) -> pd.DataFrame:
    """Add the by-region mix: each region's rows from its own cover rule."""
    mix = pd.concat([rows[(rows["region"] == r) & (rows["policy"] == f"cover_{w}w")]
                     for r, w in MIX.items()])
    return pd.concat([rows, mix.assign(policy=MIX_NAME)])


def _one_store(args) -> dict[str, pd.DataFrame]:
    db, store_id, start, end = args
    with sqlite3.connect(db) as con:
        data = load_store(con, store_id)
    base_capacity = data.capacity
    config_weeks = CAPACITY_WEEKS[0]
    runs = []

    def run(test, policy, **extra):
        r = data.simulate(start, end, policy)
        runs.append({"test": test, **summarize(r, data.cfg.region), **extra})
        return r

    covers = {w: run("policies", CoverWeeksPolicy(w)) for w in (2, 3, 4)}
    run("policies", AllocationEngine())
    for engine in (
        AllocationEngine(name="no stock-out correction", correct_stockouts=False),
        AllocationEngine(name="no display minimum", display_minimum=0),
        AllocationEngine(SeasonalNaive(), name="weaker forecast (seasonal naive)"),
        AllocationEngine(MovingAverageWeekday(56), name="slower forecast (56-day average)"),
    ):
        run("ablation", engine)
    # The full engine and the configured capacity are already in the first test.
    done = {r["policy"]: r for r in runs}
    runs.append({**done["engine"], "test": "ablation"})
    runs += [{**done[p], "test": "capacity", "capacity_weeks": config_weeks}
             for p in ("cover_2w", "cover_4w", "engine")]
    for weeks in CAPACITY_WEEKS[1:]:
        data.capacity = int(base_capacity * weeks / config_weeks)
        for policy in (CoverWeeksPolicy(2), CoverWeeksPolicy(4), AllocationEngine(),
                       AllocationEngine(name="engine, equal cuts", capacity_rule="proportional")):
            run("capacity", policy, capacity_weeks=weeks)
    data.capacity = base_capacity

    return {"runs": pd.DataFrame(runs), "stockouts": _stockout_recovery(data, covers[2]),
            "launches": _launches(data), "new_items": _new_items(data, start, end)}


def _stockout_recovery(data, result) -> pd.DataFrame:
    """Last 28 days of the leanest rule, where true demand is known to us only."""
    window = slice(-91, None)
    sold_out = result.on_hand_end[window] <= 0
    weekday = np.asarray(result.dates[window].dayofweek)
    listed = np.ones_like(sold_out)
    fixed = correct_stockouts(result.sales[window], sold_out, listed, weekday)
    return pd.DataFrame([{"region": data.cfg.region, "true": result.demand[-28:].sum(),
                          "recorded": result.sales[-28:].sum(), "corrected": fixed[-28:].sum()}])


def _launches(data, horizon: int = 28) -> pd.DataFrame:
    """Forecast each real launch from the day before it, with no own history."""
    engine = AllocationEngine()
    x, listed = data.matrix.to_numpy(dtype=float), data.listed
    first = listed.argmax(axis=0)
    real = listed.any(axis=0) & (first >= 91) & (first + horizon <= len(x))
    rows = []
    for i in np.flatnonzero(real):
        t = first[i]
        established = listed[t - 56:t].all(axis=0)
        rate = x[t - 28:t].mean(axis=0)
        a, b = similar_item_prior(rate, established, data.dept, data.price,
                                  engine.similar_items, wanted=np.arange(len(rate)) == i)
        rows.append({"launch": data.matrix.index[t], "actual": x[t:t + horizon, i].mean(),
                     "dept_average": rate[established & (data.dept == data.dept[i])].mean(),
                     "similar_items": a[i] / b[i],
                     "engine": engine.launch_factor * a[i] / b[i]})
    return pd.DataFrame(rows, columns=["launch", "actual", "dept_average", "similar_items", "engine"])


class _CoverWithDeptAverage(CoverWeeksPolicy):
    """What a planner does with a new item: use the department average for 4 weeks."""

    def decide(self, ctx):
        days_known = ctx.listed.sum(axis=0)
        new = ctx.listed_now & (days_known < 28)
        if new.any():
            h = ctx.history.copy()
            for d in np.unique(ctx.dept[new]):
                peers = (ctx.dept == d) & (days_known >= 28)
                h[-28:, new & (ctx.dept == d)] = h[-28:, peers].mean()
            ctx.history = h
        return super().decide(ctx)


def _new_items(data, start, end) -> pd.DataFrame:
    # These are established items made to look new, so they already sell at
    # full rate: the launch factor doesn't apply.
    pick = np.random.default_rng(2016).random(len(data.matrix.columns)) < HIDDEN_SHARE
    engine = AllocationEngine(launch_factor=1.0)
    weeks = MIX[data.cfg.region]
    rows = []
    for name, policy, known in (
        ("cover rule, no history", CoverWeeksPolicy(weeks), ~pick),
        ("cover rule, department average", _CoverWithDeptAverage(weeks), ~pick),
        ("engine, similar items", engine, ~pick),
        ("engine, full history", engine, None),
    ):
        r = data.simulate(start, end, policy, known_history=known)
        rows.append({"policy": name, "items": pick.sum(), "demand": r.demand[:, pick].sum(),
                     "sales": r.sales[:, pick].sum(),
                     "avg_stock_units": r.on_hand_end[:, pick].sum(axis=1).mean()})
    return pd.DataFrame(rows)
