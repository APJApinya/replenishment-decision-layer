"""Weekly sales plan (Hanbai Keikaku): what sold, what the engine expects, and the stock.

Past weeks come from the weekly sales table, coming weeks from rdl.outlook.
"""
from __future__ import annotations

import html

import numpy as np
import pandas as pd

from rdl.config import load_yaml
from rdl.outlook import project

from .planning import line_key, number
from .storage import LINE

WEEK = pd.Timedelta(weeks=1)
YEAR = 52 * WEEK
RUNNING_OUT, LOW, ENOUGH = "Running out", "Getting low", "Enough"


def forecast(lines, plan, campaigns, log, history, week, weeks, targets, arrivals, cfg=None) -> pd.DataFrame:
    """Coming weeks, starting from the Allocation page's plan with the planner's edits."""
    known = lines["campaign_id"].isin(campaigns["campaign_id"])
    out = project(lines.assign(campaign_id=lines["campaign_id"].where(known)), plan, campaigns, log,
                  history, f"{pd.Timestamp(week):%Y-%m-%d}", weeks, dict(zip(targets["week"], targets["target_growth"])),
                  arrivals, cfg or load_yaml("plan.yaml"))
    out["key"] = keys(out)
    out["dc_now"] = out.set_index(["style", "color"]).index.map(
        lines.groupby(["style", "color"])["warehouse_units"].first())
    return out


def keys(df: pd.DataFrame) -> pd.Series:
    return pd.Series([line_key(r) for r in df[LINE].to_dict("records")], index=df.index, dtype="string")


def past(weekly_sales: pd.DataFrame, week) -> pd.DataFrame:
    """The weekly sales table before `week`, with the same column names as the forecast.
    A week start that is not the plan week's weekday counts in the week it falls in."""
    week = pd.Timestamp(week)
    df = weekly_sales.rename(columns={"received": "delivered", "stock_end": "closing"})
    n = (pd.to_datetime(df["week"]) - week).dt.days // 7
    df = df.assign(week=week + pd.to_timedelta(7 * n, unit="D"))[n < 0]
    df = df.groupby(["week"] + LINE, as_index=False).agg(
        {"sales": "sum", "plan": lambda x: x.sum(min_count=1), "delivered": lambda x: x.sum(min_count=1),
         "closing": "last"})
    df["key"] = keys(df)
    before = df.set_index(["week", "key"])["closing"]
    df["opening"] = [before.get((w - WEEK, k), np.nan) for w, k in zip(df["week"], df["key"])]
    return df


def by_week(done: pd.DataFrame, ahead: pd.DataFrame, dc: pd.DataFrame, start, end) -> pd.DataFrame:
    """One row per week from start to end, all lines given added up.

    `dc`: the forecast of every store, because the stores share the DC's stock.
    A past week without data stays empty: it is not a week without sales.
    """
    total = lambda df, cols: df.groupby("week")[cols].sum(min_count=1)
    first = ahead["week"].min()
    weeks = pd.date_range(min(done["week"].min() if len(done) else first, first - YEAR),
                          ahead["week"].max(), freq=WEEK)
    basic = ["sales", "plan", "opening", "delivered", "closing"]
    out = pd.concat([total(done, basic), total(ahead, basic + ["lost", "target_stock"])]).reindex(weeks)
    out["forecast"] = out.index >= first
    out["last_year"] = out["sales"].shift(52)
    out["vs_plan"] = out["sales"] / out["plan"].where(out["plan"] > 0) - 1
    out["vs_last_year"] = out["sales"] / out["last_year"].where(out["last_year"] > 0) - 1
    out["vs_last_week"] = out["sales"] / out["sales"].shift(1).where(lambda x: x > 0) - 1
    # What the next week should sell, so running out does not make the cover look long.
    ahead_of = out["plan"].where(out["forecast"], out["sales"]).shift(-1)
    out["cover"] = out["closing"] / ahead_of.where(ahead_of > 0)
    colors = ahead[["style", "color"]].drop_duplicates()
    stores = dc.merge(colors, on=["style", "color"])
    out = out.join(total(stores.drop_duplicates(["week", "style", "color"]), ["dc_arrivals", "dc_closing"]))
    everywhere = total(stores, ["closing", "plan"]).reindex(out.index)
    ahead_of = everywhere["plan"].shift(-1)
    out["total_cover"] = (everywhere["closing"] + out["dc_closing"]) / ahead_of.where(ahead_of > 0)
    out = out[(out.index >= pd.Timestamp(start)) & (out.index <= pd.Timestamp(end))].copy()
    out["so_far"] = out["sales"].cumsum()
    return out


def situation(done: pd.DataFrame, ahead: pd.DataFrame, start, end) -> pd.DataFrame:
    """One row per line: will the stock last until `end`, and if not, when does it run out?"""
    end = pd.Timestamp(end)
    inside = ahead[ahead["week"] <= end]
    after = ahead[ahead["week"] == end + WEEK].set_index("key")["plan"]
    sold = {k: g.set_index("week")["sales"] for k, g in done[done["week"] >= pd.Timestamp(start)].groupby("key")}
    rows = []
    for k, g in inside.groupby("key", sort=False):
        short, last = g[g["lost"] > 0], g.iloc[-1]
        # Below target stock because the DC is empty, not because the planner sent less.
        dc_empty = (g["unmet"] >= 1) & (g["dc_closing"] - g["dc_arrivals"] < g["unmet"])
        seen = sold.get(k, pd.Series(dtype=float))
        rows.append({
            "key": k, **g.iloc[0][LINE].to_dict(),
            "status": RUNNING_OUT if len(short) else LOW if dc_empty.any() else ENOUGH,
            "trend": [*seen.astype(float), *g["sales"].astype(float)],
            "last_week": seen.get(g["week"].iloc[0] - WEEK, np.nan),
            "forecast_sales": g["sales"].sum(), "stock_now": g["opening"].iloc[0],
            "dc_now": last["dc_now"], "dc_arrivals": g["dc_arrivals"].sum(),
            "runs_out": short["week"].iloc[0] if len(short) else pd.NaT, "lost": g["lost"].sum(),
            "closing": last["closing"], "dc_closing": last["dc_closing"],
            "cover": last["closing"] / after[k] if after[k] > 0 else np.nan})
    out = pd.DataFrame(rows)
    order = {RUNNING_OUT: 0, LOW: 1, ENOUGH: 2}
    return out.sort_values(["status", "runs_out", "lost"], key=lambda c: c.map(order) if c.name == "status"
                           else -c if c.name == "lost" else c, kind="stable").reset_index(drop=True)


def campaigns_by_week(lines: pd.DataFrame, campaigns: pd.DataFrame, weeks) -> dict:
    """{week: IDs of the campaigns running on these lines}."""
    used = campaigns[campaigns["campaign_id"].isin(lines["campaign_id"].dropna())]
    return {w: ", ".join(used.loc[(used["start"] < w + WEEK) & (used["end"] >= w), "campaign_id"])
            for w in weeks}


# --- The grid ----------------------------------------------------------------

# (field, label, what it means, format). None = a section heading.
ROWS = [
    (None, "Sales", "", ""),
    ("plan", "Sales plan", "Past: your plan in the weekly sales table. Coming: the engine's plan if stock never runs out", "n"),
    ("sales", "Sales, actual then forecast", "Forecast sales stop when the store has nothing left", "n"),
    ("vs_plan", "vs plan", "Sales ÷ sales plan", "%"),
    ("vs_last_week", "vs week before", "", "%"),
    ("last_year", "Last year", "Same week, 52 weeks earlier", "n"),
    ("vs_last_year", "vs last year", "", "%"),
    ("so_far", "Total since first week", "Adds up the sales in the period you picked", "n"),
    ("campaigns", "Campaign", "Campaigns running on these lines that week", "t"),
    (None, "Store stock", "", ""),
    ("opening", "Stock at start", "", "n"),
    ("delivered", "Delivered to stores", "Coming: ship QTY and what is on the way, then what the engine would send each week", "n"),
    ("closing", "Stock at end", "Stock at start + delivered − sales", "n"),
    ("cover", "Week cover", "Stock at end ÷ the next week's sales plan", "1"),
    ("lost", "Lost sales", "Sales plan the stores can't sell because they have no stock", "n"),
    (None, "DC stock (shared by all stores)", "", ""),
    ("dc_arrivals", "Arriving at DC", "From the Data page. Goes to stores from the week after", "n"),
    ("dc_closing", "DC stock at end", "", "n"),
    ("total_cover", "Week cover, all stores + DC", "(Stock at end in every store + DC stock at end) ÷ the next "
     "week's sales plan of every store. Red below 4 weeks", "1"),
]
LOW_COVER = 4


def text(value, kind: str) -> str:
    if kind == "t":
        return value or ""
    if pd.isna(value):
        return "–"
    if kind == "%":
        return f"{value:+.0%}" if abs(value) >= 0.005 else "0%"
    return number(value, 1 if kind == "1" else 0)


def grid(table: pd.DataFrame) -> str:
    """Weeks across, sales and stock down. Coming weeks are shaded."""
    head = "".join(f'<th class="{"f" if f else "a"}">{w.day} {w:%b}<br><small>{"forecast" if f else "actual"}'
                   "</small></th>" for w, f in table["forecast"].items())
    body = []
    for field, label, tip, kind in ROWS:
        if field is None:
            body.append(f'<tr class="s"><th>{label}</th><td colspan="{len(table)}"></td></tr>')
            continue
        cells = []
        for value, f in zip(table[field], table["forecast"]):
            bad = f and ((field == "lost" and value > 0) or (field == "total_cover" and value < LOW_COVER))
            cells.append(f'<td class="{"f" if f else "a"}{" bad" if bad else ""}">'
                         f"{html.escape(text(value, kind))}</td>")
        body.append(f'<tr class="{"b" if field in ("sales", "closing") else ""}">'
                    f'<th title="{html.escape(tip)}">{label}</th>{"".join(cells)}</tr>')
    return (f'<div class="hk"><table><thead><tr><th>Week starting</th>{head}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>')


def csv(table: pd.DataFrame) -> bytes:
    """The grid the same way round, for Excel."""
    rows = [(field, label) for field, label, *_ in ROWS if field]
    out = pd.DataFrame([table[f].tolist() for f, _ in rows], index=[label for _, label in rows],
                       columns=[f"{w:%Y-%m-%d} {'forecast' if f else 'actual'}"
                                for w, f in table["forecast"].items()])
    return out.to_csv(index_label="Week starting", float_format="%.4g").encode("utf-8-sig")


def working(ahead_line: pd.DataFrame, end) -> pd.DataFrame:
    """Every number behind one line's forecast, week by week."""
    g = ahead_line[ahead_line["week"] <= pd.Timestamp(end)]
    return pd.DataFrame({
        "Week starting": g["week"].dt.date, "Normal sales": g["normal"], "× target": 1 + g["growth"],
        "× price": g["price"], "× campaign": g["campaign"], "= sales plan": g["plan"],
        "Stock at start": g["opening"], "+ delivered": g["delivered"],
        "= can sell": g["opening"] + g["delivered"], "Forecast sales": g["sales"],
        "Lost sales": g["lost"], "Stock at end": g["closing"], "Target stock": g["target_stock"],
        "Not covered by DC": g["unmet"]})
