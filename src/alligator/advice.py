"""What a manager needs first on the Weekly Sales Plan page: the money against target and last year,
the biggest problems with a suggested action, and what the last change did."""
from __future__ import annotations

import numpy as np
import pandas as pd

from rdl.actions import NEW_COLOR
from rdl.targets import WEEK

from . import items, rules, storage
from .storage import LINE

COLOR = ["style", "color"]
FIELDS = {"price": "selling price", "campaign": "campaign ×", "factor": "sales factor ×", "stock": "stock target"}


def day(w) -> str:
    return f"{pd.Timestamp(w).day} {pd.Timestamp(w):%b}"


# --- Too much stock -----------------------------------------------------------

def weekly_need(ahead: pd.DataFrame, end, by: list[str]) -> pd.Series:
    """Ordinary sales a week around the end of the period, without campaigns or actions."""
    last = ahead[(ahead["week"] <= pd.Timestamp(end) + WEEK) & (ahead["week"] > pd.Timestamp(end) - 3 * WEEK)]
    plain = last["normal"] * (1 + last["growth"]) * last["price"]
    return plain.groupby([last[c] for c in by]).sum() / last["week"].nunique()


def too_much(ahead: pd.DataFrame, end, weeks: float, by: list[str]) -> pd.Series:
    """Units left at the end of the period beyond what sells in `weeks` more weeks. The DC's stock
    counts, except for one store, because it belongs to all of them."""
    last = ahead[ahead["week"] == pd.Timestamp(end)]
    left = last.groupby(by)["closing"].sum()
    if by != LINE:
        left = left + last.drop_duplicates(COLOR).groupby(by)["dc_closing"].sum()
    return (left - weeks * weekly_need(ahead, end, by).reindex(left.index).fillna(0)).clip(lower=0).round()


# --- Money --------------------------------------------------------------------

def money(table: pd.DataFrame, gp_target: float | None) -> dict:
    """The coming weeks of outlook.by_week in total: {name: (now, target, last year)}, None where unknown."""
    t = table[table["forecast"]]
    net = 1 + rules.config()["money"]["vat_in_price"]
    full = lambda c: float(t[c].sum()) if t[c].notna().all() and t[c].sum() > 0 else None
    value, goal, gp = t["value"].sum(), t["target_value"].sum(), t["gp_value"].sum()
    before, gp_before = full("last_year_value"), None
    if before:
        gp_before = float(t["last_year_gp"].sum())
    known = value > 0
    return {
        "Sales value": (value if known else None, goal if known else None, before),
        "Gross profit": (gp if known else None, goal / net * gp_target if known and gp_target else None, gp_before),
        "GP %": (gp / (value / net) if known else None, gp_target, gp_before / (before / net) if before else None),
        "Units": (t["sales"].sum(), t["target"].sum(), full("last_year"))}


def totals(ahead: pd.DataFrame, end) -> dict:
    """Everything together until `end`, to compare before and after a change."""
    g = ahead[ahead["week"] <= pd.Timestamp(end)]
    last = g[g["week"] == g["week"].max()]
    sums = items.ratios(pd.DataFrame([g[["value", "full_value", "cost_value"]].sum()])).iloc[0]
    return {"Sales value": float(sums["value"]), "Gross profit": float(sums["gp_value"]), "GP %": float(sums["gp"]),
            "Units sold": float(g["sales"].sum()), "Lost sales": float(g["lost"].sum()),
            "Stock left": float(last["closing"].sum() + last.drop_duplicates(COLOR)["dc_closing"].sum()),
            "Sales target": float(g["target"].sum())}


def what_changed(old: dict, new: dict) -> str:
    """The difference between two storage.choices(), in words."""
    out = []
    a, b = old["items"], new["items"]
    for w, i in sorted({(w, i) for x in (a, b) for w, v in x.items() for i in v}):
        was, now = a.get(w, {}).get(i, {}), b.get(w, {}).get(i, {})
        for f in FIELDS:
            if was.get(f) != now.get(f):
                out.append((f"{i.replace(' | ', ', ')}: {FIELDS[f]}",
                            f"{now[f]:,g}" if f in now else "back to the suggestion", w))
    said = {}
    for what, to, w in out:                     # the same change in several weeks is one change
        said.setdefault((what, to), []).append(w)
    text = [f"{what} {to}, week of {day(ws[0])}" + (f" and {len(ws) - 1} more" if len(ws) > 1 else "")
            for (what, to), ws in said.items()]
    for name, label in {"targets": "sales target", "factors": "trend or holiday ×"}.items():
        ws = [w for w in sorted({*old[name], *new[name]}) if old[name].get(w, {}) != new[name].get(w, {})]
        if ws:
            text.append(f"{label}, week of {day(ws[0])}" + (f" and {len(ws) - 1} more" if len(ws) > 1 else ""))
    for name, label in {"product_effect": "what a discount does to a product", "actions": "your actions to sell more",
                        "price_start": "what a discount does to sales", "edits": "Allocation page"}.items():
        if old[name] != new[name]:
            text.append(label)
    return "; ".join(text[:3]) + (f"; and {len(text) - 3} more" if len(text) > 3 else "")


# --- Problems and what to do about them ----------------------------------------

def problems(ahead: pd.DataFrame, end, weeks: float) -> list[dict]:
    """The biggest first, in baht: {"kind", "item", "value", "units", "text", "action", "markdown"}.

    `ahead`: every store of the items, with prices, one week further than `end`. Lost sales count at the selling
    price, stock that is too much at its cost. Without a price the value is NaN and the problem comes last.
    """
    inside = ahead[ahead["week"] <= pd.Timestamp(end)]
    over = too_much(ahead, end, weeks, COLOR)
    out = []
    effect = None
    for (style, color), g in inside.groupby(COLOR, sort=False):
        item, name = f"{style} | {color}", f"{style}, {color}"
        lost = g["lost"].sum()
        if lost >= 1:
            first = g.loc[g["lost"] > 0, "week"].min()
            out.append({"kind": "out", "item": item, "units": lost,
                        "value": (g["lost"] * g["sell_price"]).sum(min_count=1), "week": first,
                        "text": f"{name} runs out in the week of {day(first)}",
                        "action": _restock(ahead, g, lost, end)})
        extra = over[(style, color)]
        if extra >= 1:
            effect = effect or items.price_effect()
            m = markdown(g, item, extra, effect)
            out.append({"kind": "over", "item": item, "units": extra, "value": extra * g["cost"].iloc[0],
                        "text": f"{name} has too much stock", "markdown": m, "action": _clear(g, m, extra)})
        net = g["value"] / (1 + rules.config()["money"]["vat_in_price"]) - g["cost_value"]
        if net[net < 0].sum() <= -1:
            first = g.loc[net < 0, "week"].min()
            out.append({"kind": "loss", "item": item, "units": g.loc[net < 0, "sales"].sum(), "value": -net[net < 0].sum(),
                        "text": f"{name} sells below cost from the week of {day(first)}",
                        "action": "Raise the price, or keep it only if clearing the stock matters more."})
    short = inside["target"].sum() - inside["plan"].sum()
    if short >= 1:
        gap = (inside["target"] - inside["plan"]) * inside["sell_price"]
        out.append({"kind": "target", "item": None, "units": short, "value": max(gap.sum(), 0),
                    "text": "The sales target is higher than expected demand",
                    "action": "More stock will not close this gap. Decide on a campaign, new items or the store layout."})
    return sorted(out, key=lambda p: -np.nan_to_num(p["value"]))


def missing_units(ahead, g, lost, end) -> dict:
    """Where the units that are missing can come from: {"dc", "move", "givers", "takers", "due", "due_week", "order", "first"}."""
    first, rest = g.loc[g["lost"] > 0, "week"].min(), lost
    dc = g[g["week"] == first].iloc[0]
    at_dc = min(max(dc["dc_closing"] - dc["dc_arrivals"], 0), rest)
    at_dc = at_dc if at_dc >= 1 else 0
    rest -= at_dc
    # A store can give what it won't need in the weeks after the period.
    mine = ahead[(ahead["style"] == g["style"].iloc[0]) & (ahead["color"] == g["color"].iloc[0])]
    need = weekly_need(mine, end, ["store"])
    by_store = g.groupby("store")["lost"].sum()
    left = g[g["week"] == pd.Timestamp(end)].groupby("store")["closing"].sum()
    spare = (left - rules.config()["stock"]["keep_weeks"] * need)[by_store == 0].clip(lower=0)
    move = min(spare.sum(), rest) if spare.sum() >= 1 and rest >= 1 and not rules.one_shop() else 0
    rest -= move
    due = g.drop_duplicates("week")
    due = due[(due["dc_arrivals"] > 0) & (due["week"] >= first)]
    return {"first": first, "dc": at_dc, "move": move, "givers": list(spare[spare >= 1].index),
            "takers": list(by_store[by_store > 0].index), "order": rest if rest >= 1 else 0,
            "due": due["dc_arrivals"].sum(), "due_week": due["week"].iloc[0] if len(due) else None}


def _restock(ahead, g, lost, end) -> str:
    """The DC first, then other stores, then a new order."""
    week, say, m = g["week"].min(), [], missing_units(ahead, g, lost, end)
    if m["dc"]:
        say.append(f"Send about {m['dc']:,.0f} more from the DC: raise "
                   + ("ship QTY on the Allocation page." if m["first"] == week else "its stock target."))
    if m["move"]:
        say.append(f"Move about {m['move']:,.0f} from {', '.join(m['givers'])} to {', '.join(m['takers'])}.")
    if m["order"]:
        if m["due"]:
            say.append(f"Ask for the {m['due']:,.0f} units due from the week of {day(m['due_week'])} to come earlier.")
        by = m["first"] - WEEK
        when = (f", to reach the DC by the week of {day(by)}." if by >= week else
                " now. They come too late for the first weeks, so some sales will still be lost.")
        say.append(f"{'Or reorder' if m['due'] else 'Reorder'} about {m['order']:,.0f} units{when}")
    return " ".join(say)


def markdown(g: pd.DataFrame, item: str, extra: float, effect) -> dict | None:
    """The smallest discount that sells the units that are too much, from next week to the end of the period,
    in weeks without another discount or campaign. An estimate: the plan runs again once it is tried."""
    full, cost = g["full_price"].iloc[0], g["cost"].iloc[0]
    if g["color"].iloc[0] == NEW_COLOR or not full > 0:
        return None
    w = g.groupby("week").agg(plan=("plan", "sum"), campaign=("campaign", "max"), low=("sell_price", "min"))
    w = w[(w.index > w.index.min()) & (w["campaign"] == 1) & (w["low"] >= full * 0.95) & (w["plan"] > 0)]
    typed = storage.revised("items")
    w = w[["factor" not in typed.get(f"{d:%Y-%m-%d}", {}).get(item, {}) for d in w.index]]
    if w.empty:
        return None
    net = 1 + rules.config()["money"]["vat_in_price"]
    plan, best = w["plan"].sum(), None
    last = g[g["week"] == g["week"].max()]
    left = last["closing"].sum() + last["dc_closing"].iloc[0]
    for off in effect.cfg["start"]:
        price = round(full * (1 - off))
        if price / net < cost:
            break
        lift = items.product_lift(effect, item, off, g["category"].iloc[0])
        sold = min(plan * (lift - 1), left)
        if best and sold <= best["units"]:
            continue
        best = {"discount": off, "price": float(price), "lift": lift, "units": sold, "weeks": list(w.index),
                "profit": (price / net - cost) * (plan + sold) - (full / net - cost) * plan}
        if sold >= extra:
            break
    return best if best and best["units"] >= 1 else None


def _clear(g: pd.DataFrame, m: dict | None, extra: float) -> str:
    say = []
    if m:
        ws = m["weeks"]
        when = f"the week of {day(ws[0])}" if len(ws) == 1 else f"{len(ws)} weeks from {day(ws[0])}"
        reach = "" if m["units"] >= extra else ", which is not enough to clear it"
        say.append(f"Try {m['discount']:.0%} off for {when}: it should sell about {m['units']:,.0f} more{reach}, and change gross profit by "
                   f"about ฿{m['profit']:+,.0f}.".replace("฿+", "+฿").replace("฿-", "−฿"))
    due = g.drop_duplicates("week")["dc_arrivals"].sum()
    if due:
        say.append(f"{'Also, ' if m else ''}{'cut' if m else 'Cut'} or delay the {due:,.0f} units due at the DC.")
    if not say:
        say.append("Hold new orders, and plan a campaign for it." if g["full_price"].iloc[0] > 0 else
                   "Hold new orders. Add its price on the Data page to see which discount would clear it.")
    return " ".join(say)
