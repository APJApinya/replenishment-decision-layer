"""The Overview page's numbers: how the business did and will do per week, month, quarter or year, and the items that need
a decision, each with what happened, why, what happens if nothing changes, and what each choice brings.

Nothing here is a forecast of its own: past weeks are the weekly sales table, coming weeks are the Weekly Sales Plan.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from rdl.actions import NEW_COLOR
from rdl.targets import WEEK, holidays_by_week

from . import advice, items, rules, storage
from .advice import COLOR, day

DAY = pd.Timedelta(days=1)
HORIZON = 8                     # weeks in which the choices of an item are compared
AFTER = 4                       # weeks after that, to see a strong seller run out
AHEAD_OF_TARGET = 1.1
KINDS = {"Weekly": "W", "Monthly": "M", "Quarterly": "Q", "Yearly": "Y"}


def long_day(w) -> str:
    return f"{day(w)} {pd.Timestamp(w).year}"


def plural(n: int, word: str) -> str:
    return f"{n:,} {word}" + ("" if n == 1 else "s")


def baht(x) -> str:
    return "–" if x is None or pd.isna(x) else f"฿{round(x):,}".replace("฿-", "−฿")


# --- Periods -------------------------------------------------------------------

@dataclass(frozen=True)
class Period:
    first: pd.Timestamp
    last: pd.Timestamp
    name: str


def period_of(at, kind: str, week) -> Period:
    """The week, month, quarter or year that holds the day `at`. Weeks start on the weekday of the planned `week`."""
    at, week = pd.Timestamp(at), pd.Timestamp(week)
    if kind == "W":
        first = week + WEEK * ((at - week).days // 7)
        return Period(first, first + 6 * DAY, f"Week of {long_day(first)}")
    p = at.to_period(kind)
    name = {"M": f"{at:%b %Y}", "Q": f"Q{at.quarter} {at.year}", "Y": str(at.year)}[kind]
    return Period(p.start_time.normalize(), p.end_time.normalize(), name)


def periods(first, last, kind: str, week) -> list[Period]:
    """Every period that touches the days from first to last."""
    out = [period_of(first, kind, week)]
    while out[-1].last < pd.Timestamp(last):
        out.append(period_of(out[-1].last + DAY, kind, week))
    return out


def event(p: Period, holidays: pd.DataFrame, campaigns: pd.DataFrame) -> str:
    """The holidays and campaigns in a period."""
    dates = pd.to_datetime(holidays["date"])
    names = list(dict.fromkeys(holidays.loc[(dates >= p.first) & (dates <= p.last), "holiday"]))
    names += list(campaigns.loc[(campaigns["start"] <= p.last) & (campaigns["end"] >= p.first), "name"].dropna())
    return ", ".join(names)


# --- Money per day -------------------------------------------------------------

def by_day(done: pd.DataFrame, ahead: pd.DataFrame, daily: pd.DataFrame | None = None) -> pd.DataFrame:
    """One row per day, all items together. A week counts evenly over its 7 days, so a week that crosses a month
    is shared between the two months. Days without data are empty: they are not days without sales.
    `daily`: the targets per day of the Data page, a column per store. They come before the weekly ones."""
    fee = rules.fees({*done["store"], *ahead["store"]})
    past = done.assign(target_value=done["target"] * items.target_price(done, "sell_price"), forecast=False)
    # A week in which a line that sold has no target has no target as a whole: half of one would look like a good week.
    half = past["target"].isna() & (past["sales"] > 0)
    past.loc[past["week"].isin(past.loc[half, "week"]), ["target", "target_value"]] = np.nan
    coming = ahead.assign(target_value=(ahead["target"] * items.target_price(ahead, "plan_price")).where(ahead["value"].notna()),
                          forecast=True, lost_value=ahead["lost"] * ahead["sell_price"])
    both = pd.concat([past, coming], ignore_index=True)
    both["fee_value"] = both["value"] * both["store"].map(fee)
    both["target_full"] = both["target"] * both["full_price"]
    cols = ["sales", "value", "full_value", "cost_value", "fee_value", "target", "target_value", "target_full", "lost_value"]
    g = both.groupby("week")
    weeks = g[cols].sum(min_count=1)
    weeks["forecast"] = g["forecast"].any()
    full = pd.date_range(weeks.index.min(), weeks.index.max(), freq=WEEK)
    weeks = weeks.reindex(full)
    weeks["gp"] = weeks["value"] / (1 + vat()) - weeks["cost_value"]
    for c in ("value", "gp"):
        weeks[f"last_year_{c}"] = weeks[c].shift(52)
    numbers = weeks.columns.drop("forecast")
    out = weeks.loc[weeks.index.repeat(7)]
    out[numbers] = out[numbers].astype(float) / 7
    out.index = pd.date_range(full[0], periods=len(out), freq="D")
    if daily is not None and len(daily):
        own = daily.sum(axis=1).reindex(out.index).astype(float)
        # The discount in the target stays what the items say.
        out["target_full"] = out["target_full"].where(own.isna(), own * out["target_full"] / out["target_value"].where(out["target_value"] > 0))
        out["target_value"] = own.fillna(out["target_value"])
    return out


def vat() -> float:
    return rules.config()["money"]["vat_in_price"]


def total(days: pd.DataFrame, first, last) -> dict:
    """A period's money. Target and last year are None unless every day with sales has one."""
    g = days[(days.index >= pd.Timestamp(first)) & (days.index <= pd.Timestamp(last))]
    g = g[g["value"].notna()]
    all_of = lambda c: float(g[c].sum()) if len(g) and g[c].notna().all() else None
    out = {"days": len(g), "forecast": bool((g["forecast"] == True).any()), "actual": bool((g["forecast"] == False).any()),  # noqa: E712
           "sales": float(g["value"].sum()), "gp": float(g["gp"].sum()), "fees": float(g["fee_value"].sum()),
           "cost": float(g["cost_value"].sum()), "full": float(g["full_value"].sum()), "lost": float(g["lost_value"].sum()),
           "target": all_of("target_value"), "target_full": all_of("target_full"), "last_year": all_of("last_year_value"),
           "last_year_gp": all_of("last_year_gp")}
    net, goal = out["sales"] / (1 + vat()), rules.config()["overview"]["gp_target"]
    share = lambda a, b: a / b if a is not None and b else None
    out["gp_target"] = out["target"] / (1 + vat()) * goal if goal is not None and out["target"] is not None else None
    out |= {"net": net, "gp_share": share(out["gp"], net), "gp_share_target": goal, "discount": 1 - out["sales"] / out["full"] if out["full"] else None,
            "gp_after_fees": share(out["gp"] - out["fees"], net)}
    before = out["last_year"] / (1 + vat()) if out["last_year"] else None
    out["last_year_gp_share"] = share(out["last_year_gp"], before)
    # The discount in the target is only known where the target has a price of its own.
    own = rules.config()["overview"]["discount_target"]
    out["discount_target"] = own if own is not None else (
        1 - out["target"] / out["target_full"] if out["target"] is not None and out["target_full"] and not out["actual"] else None)
    return out


def change(now: float, then: float | None) -> float | None:
    return now / then - 1 if then else None


# --- Stock today ---------------------------------------------------------------

def stock_now(lines: pd.DataFrame, prices: pd.DataFrame, ahead: pd.DataFrame) -> pd.DataFrame:
    """One row per item: units in the stores, on the way and at the DC, their cost, and how many weeks they last at
    today's sales speed, which is what the plan expects in an ordinary week without campaigns."""
    df = items.with_items(lines, prices)
    first = ahead[ahead["week"] == ahead["week"].min()]
    speed = (first["normal"] * (1 + first["growth"]) * first["price"]).groupby(first["item"]).sum()
    g = df.assign(units=df["stock_now"] + df["on_order"]).groupby("item", sort=False)
    out = pd.DataFrame({"units": g["units"].sum() + g["warehouse_units"].first(), "cost": g["cost"].first()})
    out["speed"] = speed.reindex(out.index).fillna(0)
    out["value"] = out["units"] * out["cost"]
    out["weeks"] = np.where(out["units"] > 0, out["units"] / out["speed"].where(out["speed"] > 0), 0)
    out["weeks"] = out["weeks"].fillna(np.inf)
    out["slow"] = out["weeks"] > rules.config()["stock"]["too_much_weeks"]
    return out


def week_cost(done: pd.DataFrame, week) -> float | None:
    """What a week of sales costs, over the last 4 weeks: for Total Week Holding."""
    last = done[done["week"] >= pd.Timestamp(week) - 4 * WEEK].groupby("week")["cost_value"].sum(min_count=1).dropna()
    return float(last.mean()) if len(last) and last.mean() > 0 else None


def snapshot(stock: pd.DataFrame, cost: float | None) -> dict:
    value = float(stock["value"].sum())
    slow = stock[stock["slow"]]
    return {"stock": round(value, 2), "slow": round(float(slow["value"].sum()), 2), "holding": round(value / cost, 2) if cost else None,
            "items": sorted(slow.index)}


def recovered(done: pd.DataFrame, snapshots: dict, until) -> dict | None:
    """Cash from items that were slow-moving at the first stock count, sold since: after VAT and channel fees."""
    if not snapshots:
        return None
    start = min(snapshots)
    sold = done[(done["week"] >= pd.Timestamp(start)) & (done["week"] <= pd.Timestamp(until)) & done["item"].isin(snapshots[start]["items"])]
    fee = sold["store"].map(rules.fees(sold["store"].unique())).astype(float)
    return {"since": pd.Timestamp(start), "cash": float((sold["value"] * (1 / (1 + vat()) - fee)).sum()), "slow": snapshots[start]["slow"]}


# --- What a choice brings --------------------------------------------------------

@dataclass
class Item:
    """One item over the weeks compared."""
    name: str
    weeks: pd.DataFrame             # per week: demand, price, arrivals, free (its price can be changed)
    pool: float                     # units it can sell from: stores, on the way and DC
    cost: float
    full: float
    fee: float                      # share of the price the channels keep
    category: object
    effect: object

    def lift(self, price: float) -> float:
        return items.product_lift(self.effect, self.name, 1 - price / self.full, self.category)

    def sell(self, price: float | None = None) -> dict:
        """The weeks with another price where that is possible. All stores share the stock here, so this is an
        estimate: the plan itself keeps every store's own stock."""
        left, units, sales = self.pool, 0.0, 0.0
        for w in self.weeks.itertuples():
            use = price if price is not None and w.free else w.price
            want = w.demand * (self.lift(use) / self.lift(w.price) if use != w.price else 1)
            sold = min(want, left)
            left, units, sales = left - sold + w.arrivals, units + sold, sales + sold * use
        return self.result(units, sales, left)

    def result(self, units, sales, left, buy=0.0) -> dict:
        cash = sales * (1 / (1 + vat()) - self.fee)
        net = sales / (1 + vat())
        return {"units": round(units), "cash": cash - buy, "profit": cash - units * self.cost, "left": max(left, 0) * self.cost,
                "left_units": round(max(left, 0)), "margin": (cash - units * self.cost) / net if net else None}

    def margin(self, price: float) -> float:
        return 1 - (1 + vat()) * (self.fee + self.cost / price)

    def floor_price(self) -> float | None:
        """The lowest price that keeps the margin floor after VAT and fees, rounded up to a whole baht."""
        keep = (1 - rules.config()["overview"]["margin_floor"]) / (1 + vat()) - self.fee
        return float(np.ceil(self.cost / keep - 1e-9)) if keep > 0 else None


def build(g: pd.DataFrame, info, effect, busy: dict) -> Item:
    """`g`: every store's coming weeks of one item. `info`: its row of stock_now."""
    week, name = g["week"].min(), g["item"].iloc[0]
    typed = storage.revised("items")
    fee = g["store"].map(rules.fees(g["store"].unique())).astype(float)
    weight = g["plan"].clip(lower=0.001)
    w = g.assign(money=g["sell_price"] * weight, weight=weight,
                 busy=(g["campaign"] != 1) | (g["price"] != 1) | np.array([k in busy.get(d, ()) for k, d in zip(g["key"], g["week"])], dtype=bool))
    w = w.groupby("week").agg(demand=("plan", "sum"), money=("money", "sum"), weight=("weight", "sum"), busy=("busy", "any"),
                              arrivals=("dc_arrivals", "first"))
    w["price"] = w["money"] / w["weight"]
    w["free"] = ~w["busy"] & (w.index > week) & np.array(["factor" not in typed.get(f"{d:%Y-%m-%d}", {}).get(name, {}) for d in w.index])
    return Item(name, w, float(info["units"]), float(g["cost"].iloc[0]), float(g["full_price"].iloc[0]),
                float(np.average(fee, weights=weight)), g["category"].iloc[0], effect)


def offers(actions: list[dict], weeks) -> dict:
    """{week: lines with a campaign of the user's own}: their discount is in the campaign's impact."""
    mine = [a for a in actions if a["kind"] == "campaign"]
    return {w: {k for a in mine if pd.Timestamp(a["start"]) < w + WEEK and items.action_end(a) >= w for k in a["keys"]} for w in weeks}


def _choice(label: str, value, r: dict, kind: str = "") -> dict:
    return {"label": label, "value": value, "kind": kind, **r}


def off_text(price: float, full: float) -> str:
    off = 1 - price / full
    return f"{off:.0%} off, {baht(price)}" if off >= 0.005 else f"Full price, {baht(price)}"


def price_choices(x: Item, behind: bool) -> tuple[list[dict], int]:
    """Lower prices and what they bring, with the position of the suggestion: the one with the most cash. It keeps the
    margin floor, unless the item is behind target. Then the user decides (Apinya, January 2027)."""
    free = x.weeks[x.weeks["free"]]
    keep = _choice("Keep the price", None, x.sell(), "keep")
    if free.empty:
        return [keep], 0
    now, floor = free["price"].iloc[0], x.floor_price()
    levels = {float(round(x.full * (1 - d))): "" for d in x.effect.cfg["start"]}
    if floor and floor < x.full:
        levels[floor] = "floor"
    found = [_choice(off_text(p, x.full) + (", your margin floor" if k else ""), p, x.sell(p), k)
             for p, k in sorted(levels.items(), reverse=True) if 0 < p < now * 0.995]
    keep["label"] = f"Keep the price, {baht(now)}"
    for c in found:
        c["below"] = x.margin(c["value"]) < rules.config()["overview"]["margin_floor"] - 1e-6
        c["loss"] = x.margin(c["value"]) < 0
    allowed = [c for c in found if behind or not c["below"]]
    best = max([keep, *allowed], key=lambda c: round(c["cash"]))
    # Shown: keep, the suggestion, the floor and the next deeper one.
    at = found.index(best) if best in found else -1
    show = [keep, *(c for n, c in enumerate(found) if c is best or c["kind"] == "floor" or n == at + 1)]
    return show, show.index(best)


def own_price(x: Item, price: float) -> dict:
    limit = rules.config()["overview"]["margin_floor"]
    return _choice(f"Your own price, {baht(price)}", price, x.sell(price), "own") | {"below": x.margin(price) < limit - 1e-6, "loss": x.margin(price) < 0}


def unit_choice(x: Item, g: pd.DataFrame, n: float, kind: str, short: float) -> dict:
    """The plan as it is, with `n` more units to sell (or to cancel): every store's own stock counts here."""
    sales, units = (g["sales"] * g["sell_price"]).sum(), g["sales"].sum()
    last = g[g["week"] == g["week"].max()]
    left = last["closing"].sum() + last["dc_closing"].iloc[0]
    price = (g["lost"] * g["sell_price"]).sum() / g["lost"].sum() if g["lost"].sum() else g["sell_price"].mean()
    more = min(n, short) if kind != "cut" else 0
    left = left - n if kind in ("cut",) else left + (n if kind == "order" else 0) - more
    label = {"order": f"Order {n:,.0f}", "early": f"Get {n:,.0f} sooner", "move": f"Move {n:,.0f}", "send": f"Send {n:,.0f} more", "cut": f"Cancel {n:,.0f}"}[kind] if n else \
        {"order": "Order nothing", "early": "Wait for the delivery", "move": "Move nothing", "send": "Send nothing more", "cut": "Keep the order"}[kind]
    buy = n * x.cost if kind == "order" else -n * x.cost if kind == "cut" else 0
    return _choice(label, n or None, x.result(units + more, sales + more * price, left, buy), kind if n else "keep")


# --- Which items, and what to say ------------------------------------------------

def judge(done: pd.DataFrame, ahead: pd.DataFrame, stock: pd.DataFrame, lines: pd.DataFrame, week, holidays=None) -> list[dict]:
    """The items that need a decision, the biggest in baht first. Each is a plain dict, so it can be kept as it was
    when the user decided."""
    week, cfg = pd.Timestamp(week), rules.config()
    end, later = week + (HORIZON - 1) * WEEK, week + (HORIZON + AFTER - 1) * WEEK
    inside, effect, out = ahead[ahead["week"] <= end], items.price_effect(), []
    running = offers(storage.actions(), inside["week"].unique())
    n = cfg["overview"]["alert_weeks"]
    recent = done[(done["week"] >= week - n * WEEK) & (done["week"] < week)]
    against = {i: g.groupby("week")[["sales", "target"]].sum(min_count=1) for i, g in recent.groupby("item")}
    empty = set(recent.loc[recent["closing"].eq(0), "item"]) | set(
        items.item_of(lines)[lines["sizes_in_stock"] < 0.9])
    over = advice.too_much(ahead, end, cfg["stock"]["too_much_weeks"], COLOR)
    after = ahead[(ahead["week"] > end) & (ahead["week"] <= later)].groupby("item")["lost"].sum()
    costs = set(items.item_of(storage.load("items").dropna(subset=["cost"])))
    for name, g in inside[inside["color"] != NEW_COLOR].groupby("item", sort=False):
        found = _judge(name, g, ahead, stock.loc[name], effect, running, against.get(name), n, name in empty,
                       over[tuple(name.split(" | ", 1))], after.get(name, 0), week, end, later, cfg, holidays)
        if found:
            out.append(found | {"estimate": name not in costs and "choices" in found})
    return sorted(out, key=lambda i: -(i["value"] or 0))


def _judge(name, g, ahead, info, effect, busy, against, n, empty, extra, lost_after, week, end, later, cfg, holidays) -> dict | None:
    sold = list(against["sales"]) if against is not None else []
    goal = list(against["target"]) if against is not None else []
    known = len(sold) == n and all(pd.notna(t) and t > 0 for t in goal)
    behind = known and all(s < cfg["overview"]["alert_below"] * t for s, t in zip(sold, goal))
    strong = known and all(s >= AHEAD_OF_TARGET * t for s, t in zip(sold, goal))
    slow, lost = bool(info["slow"]) and info["units"] >= 1, g["lost"].sum()
    due, last = g.drop_duplicates("week")["dc_arrivals"].sum(), end + 6 * DAY
    priced = pd.notna(g["full_price"].iloc[0]) and g["full_price"].iloc[0] > 0 and g["sell_price"].notna().all()
    x = build(g, info, effect, busy) if priced else None
    title, short = name.replace(" | ", ", "), lambda v: f"{v:,.0f}"
    lasts = "has no sales now" if not np.isfinite(info["weeks"]) else f"lasts {info['weeks']:,.1f} weeks at today's sales speed"
    history = ("" if not known else f"Sold {' and '.join(short(s) for s in sold[-2:])} a week against a target of "
               f"{' and '.join(dict.fromkeys(short(t) for t in goal[-2:]))}. That is {sum(sold) / sum(goal):.0%} of target"
               + (f", {n} weeks in a row." if n > 1 else "."))
    item = {"item": name, "name": title, "until": f"{last:%Y-%m-%d}"}
    parts = advice.missing_units(ahead, g, lost, end) if lost >= 1 else None
    full = _full_price(x, info, last, lasts, cfg) if x and not slow and not behind else None
    if full:                                    # before a new order: a discount can be why it runs out
        return item | full | {"what": history or f"It sells about {short(info['speed'])} in an ordinary week, and the stock {lasts}."}

    if parts and not (slow and not parts["move"] and not parts["dc"]):
        by_week = g.groupby("week")["lost"].sum()
        # An order placed now only helps the weeks after it arrives. One that is already due helps if it comes sooner
        # and its units would otherwise be left at the end.
        arrives = week + cfg["stock"]["order_weeks"] * WEEK
        final = g[g["week"] == end]
        spare = final["closing"].sum() + final["dc_closing"].iloc[0] if parts["due"] else 0
        sooner = min(by_week[by_week.index <= parts["due_week"]].sum(), spare) if parts["due"] else 0
        later_lost = min(parts["order"], by_week[by_week.index >= arrives].sum())
        kind = "move" if not parts["order"] and parts["move"] else "send" if not parts["order"] else "early" if sooner >= max(later_lost, 1) else "order"
        served = {"order": later_lost, "early": sooner}.get(kind, parts.get(kind, 0))
        units = float(np.ceil(served / 10) * 10) if kind == "order" else float(np.floor(served))
        worth = (g["lost"] * g["sell_price"]).sum() if priced else None
        first = parts["first"]
        item |= {"side": "bad" if kind in ("order", "early") else "good", "kind": kind, "value": worth,
                 "tags": {"order": ["Running out"], "early": ["Running out"], "move": ["In the wrong store"], "send": ["Waiting at the DC"]}[kind],
                 "of": "sales at risk", "what": history or f"It sells about {short(info['speed'])} in an ordinary week, and the stock {lasts}.",
                 "why": {"order": f"The stock is less than people want to buy. The first store runs out in the week of {day(first)}.",
                         "early": f"The first store runs out in the week of {day(first)}, and the {short(parts['due'])} pieces due at the DC come too late.",
                         "move": f"{', '.join(parts['takers'])} runs out in the week of {day(first)}, while {', '.join(parts['givers'])} "
                                 f"keeps more than it can sell.",
                         "send": f"{', '.join(parts['takers'])} runs out in the week of {day(first)}, while the DC still holds stock."}[kind],
                 "nothing": f"{short(lost)} pieces{', ' + baht(worth) + ' of sales,' if priced else ''} can't be sold by {day(last)}.",
                 "action": {"order": f"Order {short(units)} now" if units else "Too late to reorder", "early": f"Get {short(units)} sooner", "move": f"Move {short(units)}", "send": f"Send {short(units)} more"}[kind],
                 "link": "allocation" if kind == "send" else "sales-plan",
                 "advice": {"order": f"Order {short(units)} now. It can sell from the week of {day(arrives)}; sales before that are lost." if units else
                            f"A new order can sell from the week of {day(arrives)}, which is too late for these weeks.",
                            "early": f"Ask the supplier for {short(units)} of the pieces due in the week of {day(parts['due_week'] or week)} to come before the week of {day(first)}. "
                                     "It costs nothing extra."}.get(kind) or advice._restock(ahead, g, lost, end)}
        item["tags"] += (["Behind target"] if behind else []) + (["Slow-moving"] if slow else [])
        if x:
            item["choices"] = [unit_choice(x, g, 0, kind, served), *([unit_choice(x, g, units, kind, served)] if units else [])]
            item["pick"] = len(item["choices"]) - 1
        item["short"] = float(served)
        return item

    if slow or behind:
        tags = (["Behind target"] if behind else []) + (["Slow-moving"] if slow else [])
        item |= {"side": "bad", "kind": "price", "value": float(info["value"]) if pd.notna(info["value"]) else None, "of": "stock at cost", "tags": tags,
                 "link": "sales-plan", "what": history or f"It sells about {short(info['speed'])} in an ordinary week.",
                 "why": ("Some sizes or stores were empty, so part of the gap is missing stock, not the price. " if behind and empty else
                         "No store was empty, so missing stock is not the cause. " if behind else "")
                 + f"{short(info['units'])} pieces are left, which {lasts}."}
        cut = f" Also cut or delay the {short(due)} pieces due at the DC." if due and slow else ""
        if not x:
            return item | {"action": "Hold new orders", "nothing": "The stock stays where it is.",
                           "advice": "Hold new orders. Add its price on the Data page to compare prices." + cut}
        choices, pick = price_choices(x, behind)
        if behind and empty and not slow:
            pick = 0
        best, now = choices[pick], choices[0]
        below = bool(best.get("below"))
        free = x.weeks.index[x.weeks["free"]]
        item |= {"choices": choices, "pick": pick, "below": below, "weeks": [f"{d:%Y-%m-%d}" for d in free],
                 "nothing": f"{short(now['left_units'])} pieces, {baht(now['left'])} at cost, are still unsold on {day(last)}."}
        if pick:
            off = f"{1 - best['value'] / x.full:.0%}"
            why = (f"It brings in the most cash, but {'sells below cost' if best['loss'] else 'leaves less than your ' + format(cfg['overview']['margin_floor'], '.0%') + ' margin floor'}. "
                   "It changes only if you accept." if below else
                   f"It brings in the most cash of the prices that keep your {cfg['overview']['margin_floor']:.0%} margin floor.")
            item |= {"off": off, "action": "Your call: go below the floor?" if below else f"Mark down {off}",
                     "advice": f"Mark down {off} to {baht(best['value'])} from {day(free[0])}. {why}{cut}"}
        elif behind and empty and not slow:
            item |= {"action": "Refill before a markdown", "advice": "Fill the empty sizes and stores first, then look again. A lower price can't sell what isn't there."}
        else:
            why = ("Every coming week has a campaign or your own sales factor, so its price is already set." if free.empty else
                   "No lower price brings in more cash" + ("" if behind else " and keeps your margin floor") + ".")
            item |= {"action": "Keep the price, hold orders", "advice": f"{why} Hold new orders until the stock is down.{cut}"}
        return item

    if not x:
        return None
    free = x.weeks[x.weeks["free"]]
    now = free["price"].iloc[0] if len(free) else None
    limit = cfg["overview"]["margin_floor"]
    what = history or f"It sells about {short(info['speed'])} in an ordinary week, and the stock {lasts}."
    if now and x.margin(now) < limit - 1e-6:
        floor = x.floor_price()
        keep = _choice(f"Keep the price, {baht(now)}", None, x.sell(), "keep")
        raised = [_choice(off_text(p, x.full) + (", your margin floor" if p == floor else ""), p, x.sell(p), "floor" if p == floor else "full")
                  for p in dict.fromkeys(p for p in (floor, x.full) if p and now * 1.005 < p <= x.full)]
        item |= {"side": "bad", "kind": "price", "tags": ["Margin below floor"], "link": "sales-plan", "what": f"{what} At {baht(now)} the margin after fees is {x.margin(now):.0%}.",
                 "why": f"Channel fees take {x.fee:.0%} of the price and the cost is {baht(x.cost)}. Your floor is {limit:.0%}.",
                 "value": max((min(floor or x.full, x.full) - now) * (1 / (1 + vat()) - x.fee) * keep["units"], 0), "of": "profit given away",
                 "nothing": f"It earns {baht(keep['profit'])} by {day(last)}.", "weeks": [f"{d:%Y-%m-%d}" for d in free.index], "choices": [keep, *raised]}
        pick = max(range(len(raised)), key=lambda i: raised[i]["profit"]) + 1 if raised else 0
        to = raised[pick - 1]["value"] if pick else None
        return item | {"pick": pick, "action": f"Raise the price to {baht(to)}" if pick else "Check its cost and fees",
                       "advice": f"Raise the price to {baht(to)}. Of the prices that keep your floor it earns the most." if pick and floor and floor <= x.full else
                       "Even the full price is below your margin floor. Check the cost, the full price and the channel fees."}
    if due and extra >= 1:
        units = float(min(due, extra))
        return item | {"side": "good", "kind": "cut", "tags": ["Order you can cut"], "link": "data", "what": what, "value": units * x.cost, "of": "cash kept",
                       "why": f"{short(due)} pieces are due at the DC, but {short(extra)} would be too many on {day(last)}.",
                       "nothing": f"You pay {baht(units * x.cost)} for pieces that don't sell in time.", "short": units,
                       "choices": [unit_choice(x, g, 0, "cut", 0), unit_choice(x, g, units, "cut", 0)], "pick": 1, "action": f"Cancel {short(units)}",
                       "advice": f"Cancel or delay {short(units)} of the {short(due)} pieces due at the DC, if the supplier agrees."}
    if lost_after >= 1 and not (known and sum(sold) < sum(goal)):
        g = ahead[(ahead["item"] == name) & (ahead["week"] <= later)]
        units, last = float(np.ceil(lost_after / 10) * 10), later + 6 * DAY
        worth = (g["lost"] * g["sell_price"]).sum()
        first = g.loc[g["lost"] > 0, "week"].min()
        return item | {"side": "good", "kind": "order", "tags": ["Strong seller" if strong else "Sells out next"], "link": "sales-plan", "what": what, "value": worth, "of": "sales to win",
                       "until": f"{last:%Y-%m-%d}", "why": f"The stock is enough until the week of {day(first)}. After that stores run out.",
                       "nothing": f"{short(lost_after)} pieces, {baht(worth)} of sales, can't be sold by {day(last)}.", "short": float(lost_after),
                       "choices": [unit_choice(x, g, 0, "order", lost_after), unit_choice(x, g, units, "order", lost_after)], "pick": 1, "action": f"Reorder {short(units)}",
                       "advice": f"Reorder {short(units)}, to reach the DC by the week of {day(first - WEEK)}."}
    if strong:
        more = (against["sales"] - against["target"]).sum() * g["sell_price"].mean()
        coming = ""
        if holidays is not None:
            names = [(w, h) for w, hs in holidays_by_week(holidays, list(x.weeks.index[1:])).items() for h in hs]
            coming = f" before {names[0][1]}, week of {day(names[0][0])}" if names else ""
        return item | {"side": "good", "kind": "note", "tags": ["Ahead of target"], "link": "sales-plan", "what": what, "value": more, "of": "above target",
                       "why": f"People want it at this price, and the stock {lasts}.", "nothing": "It keeps selling, without the extra push.", "action": "Promote it" + coming.split(",")[0],
                       "advice": f"Keep the price and give it more space or a campaign{coming}. See what a campaign adds on the Weekly Sales Plan page, under Reach the target."}
    return None


def _full_price(x: Item, info, last, lasts: str, cfg: dict) -> dict | None:
    """An item that is planned at a discount it doesn't need."""
    free = x.weeks[x.weeks["free"]]
    if free.empty or free["price"].iloc[0] >= x.full * 0.95:
        return None
    now = free["price"].iloc[0]
    keep, full = _choice(f"Keep the price, {baht(now)}", None, x.sell(), "keep"), _choice(off_text(x.full, x.full), x.full, x.sell(x.full), "full")
    if full["cash"] - keep["cash"] < 1 or full["left_units"] > cfg["stock"]["too_much_weeks"] * info["speed"]:
        return None
    return {"side": "good", "kind": "price", "tags": ["Room for full price"], "link": "sales-plan", "value": full["cash"] - keep["cash"], "of": "extra cash",
            "why": f"It is planned at {1 - now / x.full:.0%} off, but the stock {lasts}, so it doesn't need the discount.",
            "nothing": f"{keep['units']:,} pieces sell at about {baht(now)} by {day(last)}.", "weeks": [f"{d:%Y-%m-%d}" for d in free.index],
            "choices": [keep, full], "pick": 1, "action": "Return to full price",
            "advice": f"Go back to {baht(x.full)} from {day(free.index[0])}. It sells {'fewer' if full['units'] < keep['units'] else 'as many'} pieces and brings in more cash."}


# --- Deciding --------------------------------------------------------------------

def decide(week: str, item: dict, choice: dict | None, status: str) -> None:
    """Keep the decision. A new price goes into the Weekly Sales Plan; orders, moves and cancellations are for the user
    to carry out. `status`: accepted or kept."""
    undo(week, item["item"])
    kept = {**item, "status": status, "choice": choice}
    if item["kind"] == "price" and choice and choice["value"]:
        typed = storage.revised("items")
        kept["before"] = {w: typed.get(w, {}).get(item["item"], {}).get("price") for w in item["weeks"]}
        items.revise("price", {(w, item["item"]): choice["value"] for w in item["weeks"]}, week)
    storage.save_decided(week, {**storage.decided(week), item["item"]: kept})


def undo(week: str, name: str) -> None:
    """Take a decision back. A price the user changed again since then stays."""
    decided = storage.decided(week)
    old = decided.pop(name, None)
    if old is None:
        return
    typed = storage.revised("items")
    back = {(w, name): p for w, p in old.get("before", {}).items()
            if typed.get(w, {}).get(name, {}).get("price") == old["choice"]["value"]}
    if back:
        items.revise("price", back, week)
    storage.save_decided(week, decided)


def gain(item: dict, choice: dict | None) -> tuple[float, float]:
    """(cash, profit) against doing nothing."""
    if not choice or "choices" not in item:
        return 0.0, 0.0
    base = item["choices"][0]
    return choice["cash"] - base["cash"], choice["profit"] - base["profit"]
