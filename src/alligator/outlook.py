"""Weekly sales plan (Hanbai Keikaku): what sold, what the engine expects, and the stock.

Past weeks come from the weekly sales table, coming weeks from rdl.outlook.
"""
from __future__ import annotations

import html

import numpy as np
import pandas as pd

from rdl.actions import NEW_COLOR, effect, new_items
from rdl.outlook import campaign_list, project, running
from rdl.targets import WEEK, YEAR, growth as change, split, suggest

from . import rules, storage
from .advice import too_much
from .items import average, item_of, ratios, stock_targets as typed_stock, target_price
from .planning import line_key, number
from .storage import LINE

RUNNING_OUT, LOW, TOO_MUCH, ENOUGH = "Running out", "Getting low", "Too much", "Enough"


def forecast(lines, plan, campaigns, log, history, week, weeks, growth, arrivals, cfg=None,
             actions=(), stock_targets=None) -> pd.DataFrame:
    """Coming weeks, starting from the Allocation page's plan with the planner's edits. The user's
    new items (rdl.actions) are extra rows."""
    known = lines["campaign_id"].isin(campaigns["campaign_id"])
    out = project(lines.assign(campaign_id=lines["campaign_id"].where(known)), plan, campaigns, log,
                  history, f"{pd.Timestamp(week):%Y-%m-%d}", weeks, growth, arrivals, cfg or rules.config(),
                  list(actions), stock_targets)
    out["dc_now"] = out.set_index(["style", "color"]).index.map(
        lines.groupby(["style", "color"])["warehouse_units"].first())
    new = new_items(actions, week, weeks)
    if len(new):
        out = pd.concat([out, new], ignore_index=True)
    out["key"] = keys(out)
    return out


def keys(df: pd.DataFrame) -> pd.Series:
    return pd.Series([line_key(r) for r in df[LINE].to_dict("records")], index=df.index, dtype="string")


def past(weekly_sales: pd.DataFrame, week) -> pd.DataFrame:
    """The weekly sales table before `week`, with the same column names as the forecast.
    A week start that is not the plan week's weekday counts in the week it falls in."""
    week = pd.Timestamp(week)
    df = weekly_sales.rename(columns={"received": "delivered", "stock_end": "closing", "plan": "target"})
    n = (pd.to_datetime(df["week"]) - week).dt.days // 7
    df = df.assign(week=week + pd.to_timedelta(7 * n, unit="D"))[n < 0]
    df = df.groupby(["week"] + LINE, as_index=False).agg(
        {"sales": "sum", "target": lambda x: x.sum(min_count=1), "delivered": lambda x: x.sum(min_count=1),
         "closing": "last", "price": "mean"}).rename(columns={"price": "sell_price"})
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
    basic = ["sales", "target", "opening", "delivered", "closing", "value", "full_value", "cost_value"]
    ahead = ahead.assign(plain=ahead["base_plan"] / ahead["campaign"].where(ahead["campaign"] > 0),
                         boosted=ahead["base_plan"] * ahead["boost"],
                         target_value=(ahead["target"] * target_price(ahead, "plan_price")).where(ahead["value"].notna()))
    out = pd.concat([total(done, basic), total(ahead, basic + ["plan", "base_plan", "lost", "target_stock", "plain",
                                                             "boosted", "target_value"])]).reindex(weeks)
    out = ratios(out)
    out["price"] = pd.concat([average(done.assign(plan=done["sales"]), done.groupby("week")),
                              average(ahead, ahead.groupby("week"))]).reindex(weeks)
    out["campaign"] = out["base_plan"] / out["plain"].where(out["plain"] > 0)
    out["factor"] = out["boosted"] / out["base_plan"].where(out["base_plan"] > 0)
    out["forecast"] = out.index >= first
    out["last_year"] = out["sales"].shift(52)
    out["last_year_value"], out["last_year_gp"] = out["value"].shift(52), out["gp_value"].shift(52)
    out["vs_target"] = out["sales"] / out["target"].where(out["target"] > 0) - 1
    out["vs_last_year"] = out["sales"] / out["last_year"].where(out["last_year"] > 0) - 1
    # What the next week should sell, so running out does not make the cover look long.
    ahead_of = out["plan"].where(out["forecast"], out["sales"]).shift(-1)
    out["cover"] = out["closing"] / ahead_of.where(ahead_of > 0)
    colors = ahead[["style", "color"]].drop_duplicates()
    stores = dc.merge(colors, on=["style", "color"])
    out = out.join(total(stores.drop_duplicates(["week", "style", "color"]), ["dc_arrivals", "dc_closing"]))
    everywhere = total(stores, ["closing", "plan"]).reindex(out.index)
    ahead_of = everywhere["plan"].shift(-1)
    out["total_cover"] = (everywhere["closing"] + out["dc_closing"]) / ahead_of.where(ahead_of > 0)
    out["typed"] = ahead.groupby("week")["typed_target"].any().reindex(out.index, fill_value=False)
    out = out[(out.index >= pd.Timestamp(start)) & (out.index <= pd.Timestamp(end))].copy()
    return out


VIEWS = {"Product": ["style"], "Product + color": ["style", "color"], "Store": LINE}


def situation(done: pd.DataFrame, ahead: pd.DataFrame, start, end, by=LINE, whole=None,
              weeks=None) -> pd.DataFrame:
    """One row per product, color or store line (`by`): will the stock last until `end`,
    and if not, when does it run out? `keys` holds the store lines behind the row.
    `whole`: the forecast of every store, where `ahead` has only some of them. `weeks`: more stock left at
    the end than sells in this many ordinary weeks is too much."""
    end = pd.Timestamp(end)
    inside = ahead[ahead["week"] <= end]
    over = too_much(ahead if whole is None or by == LINE else whole, end,
                    weeks or rules.config()["stock"]["too_much_weeks"], by)
    done = done[done["week"] >= pd.Timestamp(start)]
    sold = {k: g.groupby("week")["sales"].sum() for k, g in done.groupby(by)}
    next_plan = ahead[ahead["week"] == end + WEEK].groupby(by)["plan"].sum()
    split_by = {1: "color", 2: "store"}.get(len(by))
    rows = []
    for k, g in inside.groupby(by, sort=False):
        w = g.groupby("week")[["sales", "opening", "closing"]].sum()
        # The DC's stock is on every store's row, so it counts once per color.
        dc = g.drop_duplicates(["week", "style", "color"])
        dc_end = dc.loc[dc["week"] == w.index[-1], "dc_closing"].sum()
        short, first, name = g[g["lost"] > 0], g["week"].iloc[0], k if len(by) > 1 else k[0]
        # Below target stock because the DC is empty, not because the planner sent less.
        dc_empty = (g["unmet"] >= 1) & (g["dc_closing"] - g["dc_arrivals"] < g["unmet"])
        seen = sold.get(k, pd.Series(dtype=float))
        left = w["closing"].iloc[-1] + (dc_end if by != LINE else 0)
        after = next_plan.get(name, 0)
        rows.append({
            "key": " | ".join(k), "keys": list(g["key"].unique()), **dict(zip(by, k)),
            "status": RUNNING_OUT if len(short) else LOW if dc_empty.any() else TOO_MUCH if over[name] >= 1 else ENOUGH,
            "too_much": over[name],
            "short_in": ", ".join(sorted(short[split_by].unique())) if split_by else "",
            "trend": [*seen.astype(float), *w["sales"].astype(float)],
            "last_week": seen.get(first - WEEK, np.nan),
            "target": g["target"].sum(), "forecast_sales": g["sales"].sum(), "stock_now": w["opening"].iloc[0],
            "dc_now": dc.loc[dc["week"] == first, "dc_now"].sum(), "dc_arrivals": dc["dc_arrivals"].sum(),
            "runs_out": short["week"].min() if len(short) else pd.NaT, "lost": g["lost"].sum(),
            "closing": w["closing"].iloc[-1], "dc_closing": dc_end,
            "cover": left / after if after > 0 else np.nan})
    out = pd.DataFrame(rows)
    order = {RUNNING_OUT: 0, LOW: 1, TOO_MUCH: 2, ENOUGH: 3}
    return out.sort_values(["status", "runs_out", "lost"], key=lambda c: c.map(order) if c.name == "status"
                           else -c if c.name == "lost" else c, kind="stable").reset_index(drop=True)


def campaigns_by_week(lines: pd.DataFrame, campaigns: pd.DataFrame, weeks) -> dict:
    """{week: IDs of the campaigns running on these lines}."""
    ids = {c for a, b in zip(lines["campaign_id"], lines["later_campaigns"].fillna("")) for c in campaign_list(a, b)}
    used = campaigns[campaigns["campaign_id"].isin(ids)]
    return {w: ", ".join(used.loc[(used["start"] < w + WEEK) & (used["end"] >= w), "campaign_id"])
            for w in weeks}


# --- Weekly targets ----------------------------------------------------------

def without_campaigns(done: pd.DataFrame, lines: pd.DataFrame, campaigns: pd.DataFrame, actions=()) -> pd.DataFrame:
    """Past weeks in which no campaign, action or discount ran on the line, for the recent trend."""
    dates = campaigns.set_index("campaign_id")[["start", "end"]].to_dict("index")
    choices = dict(zip(keys(lines), [campaign_list(a, b) for a, b in
                                     zip(lines["campaign_id"], lines["later_campaigns"].fillna(""))]))
    free = [pd.isna(running(choices.get(k, []), dates, w)) for k, w in zip(done["key"], done["week"])]
    free = pd.Series(free, index=done.index, dtype=bool)
    for w, g in done.groupby("week") if actions else ():
        e = effect(actions, g["key"], w)
        free[g.index] &= (e["boost"].eq(1) & e["campaign"].fillna(1).eq(1)).to_numpy()
    if "full_price" in done:
        free &= ~(done["sell_price"] < done["full_price"] * 0.95)
    return done[free]


def factors(done, lines, campaigns, holidays, week, weeks, typed: dict, actions=()) -> pd.DataFrame:
    """The suggested trend and holiday multipliers, with what the user typed on top."""
    out = suggest(done, holidays, week, weeks, without_campaigns(done, lines, campaigns, actions),
                  rules.config()["targets"])
    for w, values in typed.items():
        for name, value in values.items():
            if pd.Timestamp(w) in out.index[1:]:
                out.loc[pd.Timestamp(w), name] = value
                out.loc[pd.Timestamp(w), f"{name}_source"] = "typed by you"
    return out


def add_targets(ahead: pd.DataFrame, typed: dict) -> pd.DataFrame:
    """Each line's weekly target: what was typed, or else what the engine expects to sell
    without the user's actions, so an action closes a gap and does not move the goal."""
    own = [typed.get(f"{w:%Y-%m-%d}", {}).get(k) for w, k in zip(ahead["week"], ahead["key"])]
    own = pd.Series(own, index=ahead.index, dtype=float)
    return ahead.assign(target=own.fillna(ahead["base_plan"]), typed_target=own.notna())


def fit_targets(ahead: pd.DataFrame, daily: pd.DataFrame) -> pd.DataFrame:
    """Scale the suggested targets so that a store's week brings in the baht of its daily targets on the Data page. Every
    item keeps its share of the store's week. Only in weeks with a target on all 7 days; what was typed here stays as typed.
    `daily`: a column per store (day_targets.complete). `ahead` needs prices. The column fitted says which rows follow."""
    week = week_targets(daily, ahead["week"].unique()).stack()
    value = (ahead["base_plan"] * target_price(ahead, "plan_price")).where(ahead["value"].notna())
    now = value.groupby([ahead["week"], ahead["store"]]).transform("sum")
    goal = pd.Series([week.get(k, np.nan) for k in zip(ahead["week"], ahead["store"])], index=ahead.index, dtype=float)
    scale = (goal / now.where(now > 0)).where(value.notna())
    return ahead.assign(target=ahead["target"].where(ahead["typed_target"] | scale.isna(), ahead["base_plan"] * scale),
                        fitted=scale.notna())


def week_targets(daily: pd.DataFrame, weeks) -> pd.DataFrame:
    """Baht per week and store, for the weeks in which every day has a target."""
    whole = {w: daily.reindex(pd.date_range(w, periods=7)) for w in pd.DatetimeIndex(weeks)}
    whole = {w: x.sum() for w, x in whole.items() if len(x.columns) and x.notna().all(axis=None)}
    return pd.DataFrame(whole, index=daily.columns, dtype=float).T


def expected(lines, plan, campaigns, log, history, week, weeks, factor, arrivals, actions, typed) -> pd.DataFrame:
    """The forecast with everything the user typed in it, and its targets. `typed`: what was typed per item."""
    out = forecast(lines, plan, campaigns, log, history, week, weeks, change(factor), arrivals, actions=actions,
                   stock_targets=typed_stock(typed))
    return add_targets(out, storage.revised("targets"))


def revise(typed: dict, ahead: pd.DataFrame, new: dict) -> dict:
    """Store new totals {week: units} for the lines in `ahead`, shared by their targets now."""
    out = {w: dict(v) for w, v in typed.items()}
    for w, units in new.items():
        g = ahead[ahead["week"] == pd.Timestamp(w)]
        out.setdefault(f"{pd.Timestamp(w):%Y-%m-%d}", {}).update(
            zip(g["key"], map(int, split(units, g["target"]))))
    return out


def split_total(typed: dict, ahead: pd.DataFrame, total: int) -> dict:
    """Share a total over weeks and lines the way the engine expects them to sell."""
    out = {w: dict(v) for w, v in typed.items()}
    for w, k, n in zip(ahead["week"], ahead["key"], split(total, ahead["base_plan"])):
        out.setdefault(f"{w:%Y-%m-%d}", {})[k] = int(n)
    return out


def forget(typed: dict, ahead: pd.DataFrame) -> dict:
    """Back to the suggestion for these lines and weeks."""
    mine = set(zip(ahead["week"].dt.strftime("%Y-%m-%d"), ahead["key"]))
    return {w: {k: n for k, n in v.items() if (w, k) not in mine} for w, v in typed.items()}


def target_table(ahead: pd.DataFrame, weekly: pd.DataFrame, factor: pd.DataFrame) -> pd.DataFrame:
    """One row per coming week: how the suggestion is built, the target, and what can be sold."""
    g = ahead.assign(plain=ahead["base_plan"] / ahead["campaign"].where(ahead["campaign"] > 0)).groupby("week")
    out = g[["base_plan", "plan", "target", "sales", "lost"]].sum()
    plain = g["plain"].sum()
    out["campaign"] = (out["base_plan"] / plain.where(plain > 0)).fillna(1)
    out["added"] = out["plan"] - out["base_plan"]
    out["typed"] = g["typed_target"].any()
    out = out.join(factor).join(weekly["campaigns"])
    out["gap"] = out["sales"] - out["target"]
    return out


def stock_available(ahead: pd.DataFrame, end) -> float:
    """Units that can be sold until `end`: in the stores, on the way, at the DC and arriving in time."""
    g = ahead[ahead["week"] <= pd.Timestamp(end)]
    dc = g.drop_duplicates(["week", "style", "color"])
    first, last = g["week"].min(), g["week"].max()
    # Everything that was there is now either sold or left. Arrivals of the last week come too late.
    left = g.loc[g["week"] == last, "closing"].sum() + dc.loc[dc["week"] == last, "dc_closing"].sum()
    return float(g["sales"].sum() + left - dc.loc[dc["week"] == last, "dc_arrivals"].sum()) if first <= last else 0.0


# --- The grid ----------------------------------------------------------------

# (field, label, what it means, format). None = a section heading. FOLD = one that is closed until clicked.
FOLD = "fold"
ROWS = [
    (None, "Sales", "", ""),
    ("target", "Sales target", "Past: the plan in your weekly sales table. Coming: the suggestion, or your own", "n"),
    ("sales", "Sales you can make", "Past: actual sales. Coming: expected demand, but never more than the stores hold", "n"),
    ("vs_target", "vs target", "", "%"),
    ("last_year", "Last year", "Same week, 52 weeks earlier", "n"),
    ("vs_last_year", "vs last year", "", "%"),
    ("holidays", "Thai holidays", "", "t"),
    ("campaigns", "Campaign", "Campaigns running on these lines that week", "t"),
    (None, "Price and margin", "", ""),
    ("value", "Sales value", "Sales × selling price, with VAT", "n"),
    ("discount", "Discount %", "How far the selling price is below full price, over everything sold", "p"),
    ("gp_value", "Gross profit", "Sales value without VAT − cost of what is sold", "n"),
    ("gp", "GP %", "Gross profit ÷ sales value without VAT. Red when you sell below cost", "p"),
    (None, "Stock", "", ""),
    ("closing", "Store stock at end", "Stock at start + delivered − sales", "n"),
    ("total_cover", "Weeks of stock, stores + DC", "(Stock at end in every store + DC stock at end) ÷ the next "
     "week's expected demand of every store. Red when it is low: see Settings", "1"),
    ("lost", "Lost sales", "Expected demand the stores can't sell because they have no stock", "n"),
    (FOLD, "Factors behind the forecast", "", ""),
    ("base_plan", "Suggested target", "Normal sales × trend × holiday × price × campaign, before your own actions", "n"),
    ("trend", "Trend ×", "Sales against this week without holidays or campaigns. Your own number counts for ALL products. "
     "The first week comes from the Allocation page", "2"),
    ("holiday", "Holiday ×", "What the holiday does to the week. Your own number counts for ALL products", "2"),
    ("campaign", "Campaign ×", "From the campaign sheet or typed per item, for the lines shown", "2"),
    ("factor", "Sales factor ×", "Discount effect or your own sales factor per item, and your actions, together", "2"),
    (FOLD, "Stock movement", "", ""),
    ("opening", "Store stock at start", "", "n"),
    ("delivered", "Delivered to stores", "Coming: ship QTY and what is on the way, then what the engine would send each week", "n"),
    ("cover", "Weeks of stock, stores only", "Store stock at end ÷ the next week's expected demand", "1"),
    ("dc_arrivals", "Arriving at DC", "Shared by all stores. From the Data page. Goes to stores from the week after", "n"),
    ("dc_closing", "DC stock at end", "Shared by all stores", "n"),
]
ITEM_ROWS = [
    ("sales", "Plan to sell", "Past: actual sales. Coming: expected demand, but never more than the stores hold", "n"),
    ("price", "Selling price", "Average over the stores", "m"),
    ("gp", "GP %", "Red when you sell below cost", "p"),
    ("closing", "Stock at end", "In the stores. Red in a week that loses sales", "n"),
]
# Shown when the item is opened.
ITEM_MORE = [
    ("target", "Sales target", "", "n"),
    ("discount", "Discount %", "", "p"),
    ("value", "Sales value", "", "n"),
    ("campaign", "Campaign ×", "From the campaign sheet, or your own number", "2"),
    ("factor", "Sales factor ×", "Discount effect or your own sales factor, and your actions, together", "2"),
    ("target_stock", "Stock target", "What the stores should start the week with, all stores shown", "n"),
    ("lost", "Lost sales", "", "n"),
]
TOTAL = ""                      # the name of the all-items rows in `edit`
BOLD = ("sales", "closing")


def text(value, kind: str) -> str:
    if kind == "t":
        return "" if pd.isna(value) else str(value)
    if pd.isna(value):
        return "–"
    if kind == "%":
        return f"{value:+.0%}" if abs(value) >= 0.005 else "0%"
    if kind == "p":
        return f"{value:.1%}".replace("-0.0%", "0.0%")
    return number(value, {"1": 1, "2": 2, "m": 2}.get(kind, 0))


# What can be typed in an item's rows: field in the grid -> name in items.json.
EDITABLE = {"target": "target", "price": "price", "discount": "discount", "campaign": "campaign", "factor": "factor",
            "target_stock": "stock", "trend": "trend", "holiday": "holiday"}


def grid(table: pd.DataFrame, items: dict | None = None, edit: dict | None = None, notes: dict | None = None) -> str:
    """Weeks across, sales and stock down. Coming weeks are shaded. `items`: {name: table}, below the total.

    `edit`: {name: {"id": n, "cells": {field: {week: value}}, "yours": {(field, week)}, "levels": {discount: x},
    "own": {discount}}}. Those cells carry what alligator.edit_grid needs to let the user type in them.
    Rows with data-in stay hidden until the heading with the same data-g is clicked. `notes`: {name: text} in the heading.
    """
    edit = edit or {}
    low = rules.config()["stock"]["low_weeks"]
    safe = html.escape
    box = lambda key, value, yours, label: (f'data-k="{key}" data-v="{"" if pd.isna(value) else f"{value:.6g}"}" '
                                            f'tabindex="0" role="button" aria-label="{safe(label)}"'
                                            + (' data-own="1"' if yours else ""))
    head = "".join(f'<th class="{"f" if f else "a"}">{w.day} {w:%b}<br><small>{"forecast" if f else "actual"}'
                   "</small></th>" for w, f in table["forecast"].items())
    heading = lambda label, cell, fold="": (
        f'<tr class="s{" i" if fold.startswith("item ") else ""}"><th>' + (f'<button type="button" class="g" data-g="{safe(fold)}" aria-expanded="false">{safe(label)}'
                             "</button>" if fold else safe(label)) + f'</th><td colspan="{len(table)}">{cell}</td></tr>')

    def line(name, t, field, label, tip, kind, fold=""):
        if field not in t:
            return ""
        mine, cells = edit.get(name, {}), []
        typed = mine.get("cells", {}).get(EDITABLE.get(field), {})
        for w, value, f, lost in zip(t.index, t[field], t["forecast"], t["lost"]):
            bad = f and ((field == "lost" and value > 0) or (field == "total_cover" and value < low)
                         or (field == "gp" and value < 0) or (field == "closing" and name and lost > 0))
            can = w in typed
            if can and field in ("campaign", "factor", "price"):            # what the user typed, without other actions
                value = typed[w]
            more = " " + box(f"{EDITABLE[field]}|{mine['id']}|{w:%Y-%m-%d}", typed[w], (EDITABLE[field], w) in mine["yours"],
                             f"{name or 'All items shown'}, {label}, week of {w.day} {w:%b}") if can else ""
            cells.append(f'<td class="{"f" if f else "a"}{" bad" if bad else ""}{" e" if can else ""}{" t" if kind == "t" else ""}"'
                         f"{more}>{safe(text(value, kind))}</td>")
        return (f'<tr class="{"b" if field in BOLD else ""}{" d" if fold else ""}"'
                + (f' data-in="{safe(fold)}"' if fold else "")
                + f'><th title="{safe(tip)}">{label}</th>{"".join(cells)}</tr>')

    body, fold = [], ""
    for field, label, tip, kind in ROWS:
        if field in (None, FOLD):
            fold = f"part {label}" if field else ""
            body.append(heading(label, "", fold))
        else:
            body.append(line(TOTAL, table, field, label, tip, kind, fold))
    for name, t in (items or {}).items():
        mine, fold = edit.get(name, {}), f"item {name}"
        levels = "".join(
            f'<span>{d:.0%} off <b class="e" {box(f"level|{mine['id']}|{d:g}", x, d in mine["own"], f"{name}, {d:.0%} off")}>'
            f"× {number(x, 2)}</b></span>" for d, x in mine.get("levels", {}).items())
        levels = levels and f'<div class="lv d" data-in="{safe(fold)}">Sales at a discount, every color: {levels}</div>'
        note = (notes or {}).get(name, "")
        body.append(heading(name, (f'<div class="nt">{safe(note)}</div>' if note else "") + levels, fold))
        body += [line(name, t, *r) for r in ITEM_ROWS] + [line(name, t, *r, fold) for r in ITEM_MORE]
    return (f'<div class="hk"><table><thead><tr><th>Week starting <button type="button" class="ga" data-all="1">Open all'
            f'</button></th>{head}</tr></thead><tbody>{"".join(body)}</tbody></table></div>')


def csv(table: pd.DataFrame, items: dict | None = None) -> bytes:
    """The grid the same way round, for Excel."""
    rows = [("All shown", label, table[f]) for f, label, *_ in ROWS if f in table]
    for name, t in (items or {}).items():
        rows += [(name, label, t[f]) for f, label, *_ in ITEM_ROWS + ITEM_MORE]
    out = pd.DataFrame([r[2].tolist() for r in rows], index=pd.MultiIndex.from_tuples(
        [r[:2] for r in rows], names=["Item", "Week starting"]),
        columns=[f"{w:%Y-%m-%d} {'forecast' if f else 'actual'}" for w, f in table["forecast"].items()])
    return out.to_csv(float_format="%.6g").encode("utf-8-sig")


def by_item(done: pd.DataFrame, ahead: pd.DataFrame, dc: pd.DataFrame, start, end) -> dict:
    """{"product, color": weekly table}, in the order of `ahead`."""
    past_of, coming_of = item_of(done), item_of(ahead)
    return {i.replace(" | ", ", "): by_week(done[past_of == i], ahead[coming_of == i], dc, start, end)
            for i in coming_of.unique()}


def working(ahead_line: pd.DataFrame, end) -> pd.DataFrame:
    """Every number behind one line's forecast, week by week."""
    g = ahead_line[ahead_line["week"] <= pd.Timestamp(end)]
    return pd.DataFrame({
        "Week starting": g["week"].dt.date, "Normal sales": g["normal"], "× week change": 1 + g["growth"],
        "× price": g["price"], "× your action": g["boost"], "× campaign": g["campaign"], "= expected demand": g["plan"],
        "Stock at start": g["opening"], "+ delivered": g["delivered"],
        "= can sell": g["opening"] + g["delivered"], "Sales you can make": g["sales"],
        "Lost sales": g["lost"], "Stock at end": g["closing"], "Target stock": g["target_stock"],
        "Not covered by DC": g["unmet"]})
