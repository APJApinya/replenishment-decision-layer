"""Between the engine and the screen: run it, apply the planner's edits, show the working.

No calculation of a plan happens here. The engine (rdl) does that, and the
steps shown to the user are checked against its answer in the tests.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from rdl.actions import effect, with_effect
from rdl.campaigns import estimate_uplift, weekly_impacts
from rdl.config import load_yaml
from rdl.weekly_plan import PlanHistory, normal_sales, plan_lines, service_levels

from .storage import LINE


def line_key(row) -> str:
    return " | ".join(str(row[c]) for c in LINE)


def calculate(lines, campaigns, log, history, week, cfg=None, actions=()) -> pd.DataFrame:
    """The engine's plan. A line whose campaign is not in the sheet is planned
    without it and marked in `missing_campaign`, so one typo can't stop the week.
    `actions`: the user's decisions to sell more (rdl.actions)."""
    cfg = cfg or load_yaml("plan.yaml")
    known = lines["campaign_id"].isin(campaigns["campaign_id"])
    names = [line_key(r) for r in lines.to_dict("records")]
    now = effect(actions, names, week)
    before = effect(actions, names, pd.Timestamp(week) - pd.Timedelta(days=7))
    campaign_before, before = before["campaign"].to_numpy(), before["boost"].to_numpy()
    # × 0 says nothing about a normal week, so last week's sales stay as they are.
    campaign_before, before = np.where(campaign_before == 0, 1, campaign_before), np.where(before == 0, 1, before)
    out = plan_lines(with_effect(lines, now).assign(
        campaign_id=lines["campaign_id"].where(known), last_week_sales=lines["last_week_sales"] / before,
        campaign_typed_before=campaign_before),
        campaigns, log, history, week, cfg)
    # Show what the user entered. The effect has its own columns.
    typed = lines["sales_before_campaign"].notna()
    out["base_sales"] = lines["sales_before_campaign"].fillna(lines["last_week_sales"])
    out["last_week_sales"], out["price_factor"] = lines["last_week_sales"], lines["price_factor"]
    out["boost"], out["facing_boost"] = now["boost"].to_numpy(), now["facing"].to_numpy()
    out["last_boost"] = np.where(typed, 1.0, before)
    out["missing_campaign"] = lines["campaign_id"].where(~known)
    out["buffer_typed"] = lines["buffer_override"].notna()
    past = PlanHistory(history["plan"], history["actual"], cfg["min_similar_weeks"],
                       cfg["fallback_spread"])
    out["similar_weeks"] = past.similar_weeks(out["plan"])
    out["key"] = [line_key(r) for r in out.to_dict("records")]
    return out


def apply_edits(plan: pd.DataFrame, edits: dict) -> tuple[pd.DataFrame, list[str]]:
    """Put the planner's target stock and ship QTY on top of the engine's.

    Other stores keep their quantity. An edited line gets at most what the DC
    has left after them, oldest edit first. Returns the lines and any warnings.
    """
    df = plan.copy()
    df["system_target"], df["system_ship"] = df["target_stock"], df["send"]
    df["ship"] = df["send"].astype(int)
    df["edited"] = df["key"].isin(edits)
    warnings = []
    at = {k: i for i, k in df["key"].items()}
    done = ~df["edited"]
    for key, edit in edits.items():
        if key not in at:
            continue
        i = at[key]
        r = df.loc[i]
        if edit.get("target") is not None:
            df.loc[i, "target_stock"] = edit["target"]
            df.loc[i, "need"] = max(edit["target"] - r["stock_now"] - r["on_order"], 0)
        want = edit["ship"] if edit.get("ship") is not None else int(np.ceil(df.loc[i, "need"]))
        others = (df["style"] == r["style"]) & (df["color"] == r["color"]) & done
        left = max(int(r["warehouse_units"] - df.loc[others, "ship"].sum()), 0)
        df.loc[i, "ship"] = min(want, left)
        done[i] = True
        if want > left:
            warnings.append(
                f"{r['store']}, {r['style']} {r['color']}: you asked for {want:,}, but the DC has "
                f"{left:,} left after the other stores, so ship QTY is {left:,}. "
                "Lower another store first to free up stock.")
    df["unmet"] = (df["need"] - df["ship"]).clip(lower=0)
    df["dc_left"] = df["warehouse_units"] - df.groupby(["style", "color"])["ship"].transform("sum")
    return add_cover(df), warnings


def add_cover(df: pd.DataFrame) -> pd.DataFrame:
    """Weeks of cover at this week's planned sales."""
    plan = df["plan"].where(df["plan"] > 0)
    df["stock"] = df["stock_now"] + df["on_order"]
    df["cover_before"] = df["stock"] / plan
    df["cover_after"] = (df["stock"] + df["ship"]) / plan
    return df


def group(df: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    """Add the lines up, like the Rows area of a pivot table."""
    totals = ["stock_now", "on_order", "last_week_sales", "plan", "buffer", "facing",
              "target_stock", "need", "ship", "unmet"]
    out = df.assign(campaign_id=df["campaign_id"].fillna("No campaign"), lines=1)
    return add_cover(out.groupby(by, as_index=False)[["lines"] + totals].sum())


def campaign_weeks(campaign: dict, log: pd.DataFrame, cfg=None):
    """(estimate, impact of each week) as the engine works them out in plan_lines."""
    cfg = cfg or load_yaml("plan.yaml")
    e = estimate_uplift(campaign, log[log["campaign_id"] != campaign["campaign_id"]], cfg["campaigns"])
    fade = cfg["campaigns"]["fade"] if pd.isna(campaign["fade"]) else campaign["fade"]
    return e, weekly_impacts(e.uplift, -(-campaign["days"] // 7), fade, [np.nan] + campaign["own"])


def number(x, digits: int = 1) -> str:
    text = f"{x:,.{digits}f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def explain(r: dict, campaigns: pd.DataFrame, log: pd.DataFrame, week, cfg=None) -> list[dict]:
    """The working for one line: step, sum, result and where the number comes from."""
    cfg = cfg or load_yaml("plan.yaml")
    steps = []

    def add(step, how, result, source):
        steps.append({"Step": step, "Calculation": how, "Result": result, "Where it comes from": source})

    before = pd.notna(r["sales_before_campaign"])
    base = r["base_sales"]
    if before:
        add("Sales before the campaign", "", base, "Data page: sales_before_campaign. Used instead of "
            f"last week's {number(r['last_week_sales'])}, which includes the campaign")
        normal = float(base)
    else:
        add("Last week's sales", "", base, "Data page: last_week_sales")
        normal = float(normal_sales(base, r["sizes_in_stock"], 1.0, cfg["max_inventory_factor"]))
        if r["sizes_in_stock"] < 1:
            add("Add sales missed on empty sizes", f"{number(base)} × {number(normal / base if base else 1, 2)}",
                normal, f"Only {r['sizes_in_stock']:.0%} of sizes were in stock last week (1 ÷ "
                f"{number(r['sizes_in_stock'], 2)}, at most × {number(cfg['max_inventory_factor'])})")
        if r["last_week_uplift"] != 1:
            lifted, normal = normal, normal / r["last_week_uplift"]
            add("Take out last week's campaign", f"{number(lifted)} ÷ {number(r['last_week_uplift'], 2)}",
                normal, "Campaign sheet, or your own number: the impact in last week's dates")
    if r["last_boost"] != 1:
        boosted, normal = normal, normal / r["last_boost"]
        add("Take out last week's action", f"{number(boosted)} ÷ {number(r['last_boost'], 2)}", normal,
            "Weekly Sales Plan page: your actions, sales factor or discount last week")
    value = normal * (1 + r["target_growth"])
    add("× weekly target", f"{number(normal)} × {number(1 + r['target_growth'], 2)}", value,
        f"Data page: target_growth is {r['target_growth']:+.0%}")
    if r["price_factor"] != 1:
        add("× price", f"{number(value)} × {number(r['price_factor'], 2)}", value * r["price_factor"],
            "Data page: price_factor")
        value *= r["price_factor"]
    if r["boost"] != 1:
        add("× your action", f"{number(value)} × {number(r['boost'], 2)}", value * r["boost"],
            "Weekly Sales Plan page: your actions, sales factor or discount this week")
        value *= r["boost"]
    add("× campaign", f"{number(value)} × {number(r['campaign_uplift'], 2)}", value * r["campaign_uplift"],
        _campaign_source(r, campaigns, log, week, cfg))
    add("= sales plan this week", "rounded", r["plan"], "")

    if r["buffer_typed"]:
        source = "Data page: typed in buffer_override"
    else:
        level = service_levels(cfg["service"])[r["item_type"]]
        source = f"Extra stock that covers {level:.0%} of weeks for {r['item_type']} items, "
        source += (f"from how far sales went over plan in {r['similar_weeks']:.0f} similar past weeks"
                   if r["similar_weeks"] >= cfg["min_similar_weeks"] else
                   f"from a formula: only {r['similar_weeks']:.0f} similar past weeks, "
                   f"{cfg['min_similar_weeks']} needed")
    add("+ buffer", "", r["buffer"], source)
    source = f"Full facing {number(r['full_facing'])}, minimum {number(r['min_facing'])}"
    if r["facing_boost"] != 1:
        source += f". × {number(r['facing_boost'], 2)} from your store layout action is in these"
    if r["facing"] < r["full_facing"]:
        source += (f". Reduced because the DC holds less than {cfg['facing']['full_cover_weeks']} "
                   "weeks of this color's plan")
    add("+ facing", "", r["facing"], source)
    add("= target stock", f"{number(r['plan'])} + {number(r['buffer'])} + {number(r['facing'])}",
        r["system_target"], "")
    if r["target_stock"] != r["system_target"]:
        add("Your target stock", "", r["target_stock"], "Typed in the table")
    add("− current stock", "", r["stock_now"], "Data page: stock_now")
    if r["on_order"]:
        add("− on the way", "", r["on_order"], "Data page: on_order")
    add("= need", f"{number(r['target_stock'])} − {number(r['stock_now'] + r['on_order'])}", r["need"],
        "" if r["need"] else "The store already has enough, so never below 0")
    if r["system_ship"] < r["need"]:
        source = (f"The DC has {number(r['warehouse_units'])} for all stores, less than they need "
                  "together, so each gets the same share of its need")
    else:
        source = "The DC can cover it"
    if not r["edited"]:
        add("= ship QTY", "", r["ship"], source)
    else:
        add("System's ship QTY", "", r["system_ship"], "Before your edit")
        add("= ship QTY after your edit", "", r["ship"], "Typed in the table, at most what the DC has left")
    return steps


def _campaign_source(r, campaigns, log, week, cfg) -> str:
    if pd.notna(r["campaign_typed"]):
        return "Your own number from the Weekly Sales Plan page, instead of the campaign sheet"
    if pd.notna(r["missing_campaign"]):
        return f"{r['missing_campaign']} is not in the campaign sheet, so it is not counted"
    if pd.isna(r["campaign_id"]):
        return "No campaign on this line"
    c = campaigns.set_index("campaign_id", drop=False).loc[r["campaign_id"]].to_dict()
    e, impacts = campaign_weeks(c, log, cfg)
    name = f"Campaign sheet: {r['campaign_id']}, {c['start'].day} {c['start']:%b} to {c['end'].day} {c['end']:%b %Y}"
    if e.source == "none":
        return name + ". No impact entered and no similar past campaign, so × 1. Enter a Week 1 impact"
    days = pd.date_range(week, periods=7)
    on = int(((days >= c["start"]) & (days <= c["end"])).sum())
    if not on:
        return name + ". Not running this week"
    name += ". " + ("Week 1 impact typed in the sheet" if e.source == "planner" else
                    "Week 1 impact from similar campaigns: " + ", ".join(
                        f"{m['campaign_id']} × {number(m['uplift'], 2)}" for m in e.matches.to_dict("records")))
    if len(impacts) > 1:
        name += ". By week: " + ", ".join(f"× {number(x, 2)}" for x in impacts)
    if on < 7:
        name += f". Runs {on} of this week's 7 days, the others count as × 1"
    return name
