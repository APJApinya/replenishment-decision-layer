"""What the user sets per item (product and color) and week on the Weekly Sales Plan page:
selling price, campaign impact, sales factor and stock target, and the money that follows from them.

Kept in items.json: {week: {"style | color": {"price": x, "campaign": x, "factor": x, "stock": n}}}.
A typed discount raises expected sales by what similar discounts did before (rdl.price_effect).
That is where the sales factor starts, and a typed factor replaces it.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from rdl.actions import NEW_COLOR
from rdl.campaigns import impact_in_week
from rdl.outlook import campaign_list, running
from rdl.price_effect import PriceEffect, discount_weeks, learn
from rdl.targets import WEEK, split

from . import receipts, rules, storage
from .planning import line_key


def item_of(df: pd.DataFrame) -> pd.Series:
    return pd.Series([f"{s} | {c}" for s, c in zip(df["style"], df["color"])], index=df.index, dtype=object)


# --- Into the engine ---------------------------------------------------------

def decisions(typed: dict | None = None) -> list[dict]:
    """The user's actions, with each sales factor as an action of one week: the one typed, or
    else the effect of a typed discount."""
    typed = storage.revised("items") if typed is None else typed
    factors = [(w, item, v["factor"], keys_of(item)) for w, items in typed.items() for item, v in items.items()
               if "factor" in v]
    factors += [(w, item, lift, keys) for (w, item), (lift, keys) in price_factors(typed).items()]
    factors += last_week_discounts(typed)
    typed_campaigns = [{"kind": "campaign_typed", "name": item, "keys": keys_of(item), "start": w, "weeks": 1,
                        "impact": v["campaign"]}
                       for w, items in typed.items() for item, v in items.items() if "campaign" in v]
    return storage.actions() + typed_campaigns + [{"kind": "factor", "name": item, "keys": keys, "start": w, "weeks": 1, "impact": x}
                                for w, item, x, keys in factors if keys]


def keys_of(item: str) -> list[str]:
    lines = storage.load("lines")
    return [line_key(r) for r in lines[item_of(lines) == item].to_dict("records")]


def price_factors(typed: dict) -> dict:
    """{(week, item): (sales multiplier, lines it counts for)} for typed discounts.

    Lines on a campaign are left out: its impact already holds its discount. So are lines with
    their own price_factor on the Data page.
    """
    full = _full_prices()
    off = {(w, item): (1 - v["price"] / full[item][0], full[item][1]) for w, items in typed.items()
           for item, v in items.items() if "price" in v and "factor" not in v and item in full}
    off = {k: x for k, x in off.items() if _is_discount(x[0])}
    if not off:
        return {}
    effect, out = price_effect(), {}
    for (w, item), (discount, category) in off.items():
        keys = _without_campaign(pd.Timestamp(w), item, typed)
        if keys:
            out[(w, item)] = (product_lift(effect, item, discount, category), keys)
    return out


def last_week_discounts(typed: dict) -> list[tuple]:
    """(week, item, multiplier, [line]) per line that sold at a discount last week, from the weekly
    sales table, so that a discount week does not count as a normal week."""
    last, full = pd.Timestamp(storage.settings()["week"]) - WEEK, _full_prices()
    name = f"{last:%Y-%m-%d}"
    sold = storage.load("weekly_sales")
    sold = sold[(pd.to_datetime(sold["week"]) == last) & sold["price"].notna()]
    sold = sold.assign(item=item_of(sold), key=[line_key(r) for r in sold.to_dict("records")])
    off = [(r["item"], r["key"], 1 - r["price"] / full[r["item"]][0]) for r in sold.to_dict("records")
           if r["item"] in full and "factor" not in typed.get(name, {}).get(r["item"], {})]
    off = [(i, k, d) for i, k, d in off if _is_discount(d) and k in _without_campaign(last, i, typed)]
    if not off:
        return []
    effect = price_effect()
    return [(name, i, product_lift(effect, i, d, full[i][1]), [k]) for i, k, d in off]


def _is_discount(x: float) -> bool:
    return x >= rules.config()["price_effect"]["smallest_discount"] - 1e-9


def _full_prices() -> dict:
    """{item: (full price, category)} where the price is known."""
    return {f"{r['style']} | {r['color']}": (r["full_price"], r["category"])
            for r in storage.load("items").to_dict("records") if r["full_price"] > 0}


def _without_campaign(week: pd.Timestamp, item: str, typed: dict) -> list[str]:
    """The item's lines with no campaign, campaign action or price_factor of their own that week."""
    if typed.get(f"{week:%Y-%m-%d}", {}).get(item, {}).get("campaign", 1) != 1:
        return []
    lines, (campaigns, _) = storage.load("lines"), storage.load_campaigns()
    dates = campaigns.set_index("campaign_id")[["start", "end"]].to_dict("index")
    offers = {k for a in storage.actions() if a["kind"] == "campaign" and _share(a["start"], action_end(a), week) > 0
              for k in a["keys"]}
    return [line_key(r) for r in lines[(item_of(lines) == item) & (lines["price_factor"] == 1)].to_dict("records")
            if line_key(r) not in offers and pd.isna(running(campaign_list(
                r["campaign_id"], "" if pd.isna(r["later_campaigns"]) else r["later_campaigns"]), dates, week))]


def price_effect(before: bool = False) -> PriceEffect:
    """The starting effect of a discount, corrected by what discounts did since the user started
    (storage.learn_from): in the imported sales, the weekly sales table and the campaign sheet.
    before=True: the discounts before that day instead, for comparison. Invented examples never count."""
    campaigns, log = storage.load_campaigns()
    if storage.settings()["campaigns_from"] == "example":
        log = log.head(0)
    weeks = [receipts.discount_weeks()]
    if not storage.is_example("weekly_sales"):
        weeks.append(_table_discounts(campaigns, receipts.last_day()))
    cfg = rules.config()["price_effect"]
    all_seen = learn(weeks, log, dict(zip(campaigns["campaign_id"], campaigns["start"])), cfg).seen
    first = storage.learn_from()
    week = pd.to_datetime(all_seen["week"])
    mine = (week >= first) if first is not None else week.isna() & False
    return PriceEffect(all_seen[~mine if before else mine].reset_index(drop=True), cfg)


def product_lift(effect: PriceEffect, item: str, discount: float, category) -> float:
    """The overall effect for the category, or the product's own where the user typed one.

    Kept in product_effect.json: {style: {"0.2": 2.0}}. A typed level holds exactly. The product's other
    levels keep the same distance to the overall ones: x2 where the overall is x1.5 is a third more
    at every discount. Between two typed levels that distance changes in a straight line.
    """
    overall = effect.lift(discount, category)
    typed = storage.revised("product_effect").get(item.split(" | ")[0])
    if not typed or overall == 1 and discount < effect.cfg["smallest_discount"] - 1e-9:
        return overall
    levels = sorted((float(d), x) for d, x in typed.items())
    apart = np.interp(discount, [d for d, _ in levels], [x / effect.lift(d, category) for d, x in levels])
    return float(max(overall * apart, min(1, *(x for _, x in levels))))


def product_effects(products: list[str]) -> pd.DataFrame:
    """Products down, discount levels across: the multiplier in use."""
    effect, levels = price_effect(), list(price_start())
    info = storage.load("items").drop_duplicates("style").set_index("style")["category"].to_dict()
    return pd.DataFrame([[product_lift(effect, f"{p} | ", d, info.get(p)) for d in levels] for p in products],
                        index=products, columns=levels)


def price_start() -> dict:
    """{discount: multiplier} to start from: the settings, or what the user typed over them."""
    return rules.config()["price_effect"]["start"]


def _table_discounts(campaigns: pd.DataFrame, after) -> pd.DataFrame:
    """Discount weeks in the weekly sales table, after the last day of the imported past sales."""
    sold = storage.load("weekly_sales")
    sold = with_items(sold.assign(week=pd.to_datetime(sold["week"])), storage.load("items"))
    if after is not None:
        sold = sold[sold["week"] > after - 8 * WEEK]
    if sold.empty:
        return discount_weeks(sold.assign(sell_price=sold["price"]))
    sold = sold.assign(paid=sold["sales"] * sold["price"], units=sold["sales"].where(sold["price"].notna()))
    g = sold.groupby(["item", "week"], sort=False)
    weekly = g.agg(category=("category", "first"), full_price=("full_price", "first"), sales=("sales", "sum"),
                   paid=("paid", "sum"), units=("units", "sum")).reset_index()
    weekly["stock_end"] = g["stock_end"].min().to_numpy()               # one empty store hides sales too
    weekly["sell_price"] = weekly["paid"] / weekly["units"].where(weekly["units"] > 0)
    # Other reasons for extra sales: a campaign in the category or on the item, and the big holidays.
    lines = storage.load("lines")
    on = {}
    for item, a, b in zip(item_of(lines), lines["campaign_id"], lines["later_campaigns"]):
        on.setdefault(item, set()).update(campaign_list(a, "" if pd.isna(b) else b))
    weeks = sorted(weekly["week"].unique())
    busy = receipts.busy_weeks(storage.load("holidays"), weeks)
    runs = {w: campaigns[(campaigns["start"] < w + WEEK) & (campaigns["end"] >= w)] for w in weeks}
    low = lambda x: str(x).strip().lower()
    typed = storage.revised("items")
    skip = {(r["item"], r["week"]) for r in weekly.to_dict("records")
            if r["week"] in busy or typed.get(f"{r['week']:%Y-%m-%d}", {}).get(r["item"], {}).get("campaign", 1) != 1 or runs[r["week"]]["campaign_id"].isin(on.get(r["item"], ())).any()
            or (runs[r["week"]]["category"].map(low) == low(r["category"])).any()}
    out = discount_weeks(weekly, skip)
    return out if after is None else out[out["week"] > after]


def action_end(action: dict) -> pd.Timestamp:
    return pd.Timestamp(action["start"]) + pd.Timedelta(days=7 * action["weeks"] - 1)


def stock_targets(typed: dict) -> dict:
    """{(week, item): units} for rdl.outlook.project."""
    return {(pd.Timestamp(w), item): v["stock"]
            for w, items in typed.items() for item, v in items.items() if "stock" in v}


def claim_stock(week: str, plan: pd.DataFrame) -> None:
    """A stock target for the week being planned becomes an edit on the Allocation page,
    shared over the stores the way the engine would. After that the edit is what counts."""
    typed = storage.revised("items")
    due = {item: v["stock"] for item, v in typed.get(week, {}).items() if "stock" in v}
    if not due:
        return
    edits, items = storage.edits(week), item_of(plan)
    for item, units in due.items():
        mine = plan[items == item]
        if len(mine):
            for k, n in zip(mine["key"], split(units, mine["target_stock"])):
                edits.pop(k, None)              # last, and a typed ship QTY follows the new target
                edits[k] = {"target": int(n)}
        typed[week][item].pop("stock")
        if not typed[week][item]:
            del typed[week][item]
    storage.save_edits(week, edits)
    storage.save_revised("items", typed)


def revise(field: str, new: dict, week: str) -> None:
    """Save typed cells {(week, item): value}. None goes back to the suggestion."""
    typed, edits = storage.revised("items"), storage.edits(week)
    for (w, item), value in new.items():
        mine = typed.setdefault(w, {}).setdefault(item, {})
        had = mine.pop(field, None) is not None
        if value is not None:
            mine[field] = value
        elif field == "stock" and w == week and not had:
            for k in [k for k in edits if k.endswith(f" | {item}")]:
                edits[k].pop("target", None)
                if not edits[k]:
                    del edits[k]
        if not mine:
            del typed[w][item]
    storage.save_revised("items", typed)
    storage.save_edits(week, edits)


# --- Prices and margin -------------------------------------------------------

def add_prices(ahead: pd.DataFrame, items: pd.DataFrame, lines: pd.DataFrame, campaigns: pd.DataFrame,
               actions: list[dict], typed: dict) -> pd.DataFrame:
    """Selling price per line and week: the full price less the discount of the campaign that
    runs then (for its days in the week), or what the user typed for the item.
    `plan_price` is without what was typed, so that a price cut does not lower the target in baht."""
    out = with_items(ahead, items, actions)
    first = out["week"].min()
    info = campaigns.set_index("campaign_id")[["start", "end", "discount"]].to_dict("index")
    keys = [line_key(r) for r in lines.to_dict("records")]
    now = dict(zip(keys, [campaign_list(a) for a in lines["campaign_id"]]))
    later = dict(zip(keys, [campaign_list(a, b) for a, b in zip(lines["campaign_id"], lines["later_campaigns"].fillna(""))]))
    offers = [a for a in actions if a["kind"] == "campaign" and a.get("discount")]
    off = []
    for k, w in zip(out["key"], out["week"]):
        c = running(now.get(k, []) if w == first else later.get(k, []), info, w)
        found = [] if pd.isna(c) else [_share(info[c]["start"], info[c]["end"], w) * info[c]["discount"]]
        found += [_share(a["start"], action_end(a), w) * a["discount"]
                  for a in offers if k in a["keys"]]
        off.append(max(found, default=0.0))
    own = [typed.get(f"{w:%Y-%m-%d}", {}).get(i, {}).get("price") for w, i in zip(out["week"], out["item"])]
    own = pd.Series(own, index=out.index, dtype=float)
    before = out["full_price"] * (1 - np.array(off))
    return add_money(out.assign(plan_price=before, sell_price=own.fillna(before)))


def _share(start, end, week) -> float:
    """Share of the week's 7 days between start and end."""
    return impact_in_week(start, end, np.full(60, 2.0), week) - 1


def with_items(df: pd.DataFrame, items: pd.DataFrame, actions=()) -> pd.DataFrame:
    """Adds item, category, full_price and cost, estimated where only the price is known."""
    new = [{"style": a["name"], "color": NEW_COLOR, "category": a.get("category"), "full_price": a.get("price") or np.nan,
            "cost": a.get("cost") or np.nan} for a in actions if a["kind"] == "new"]
    known = {(r["style"], r["color"]): r for r in [*items.to_dict("records"), *new]}
    get = lambda f, dtype: pd.Series([known.get((s, c), {}).get(f) for s, c in zip(df["style"], df["color"])],
                                     index=df.index, dtype=dtype)
    full, cost = get("full_price", float), get("cost", float)
    return df.assign(item=item_of(df), category=get("category", object), full_price=full,
                     cost=cost.fillna(full * rules.config()["money"]["unknown_cost"]))


def add_money(df: pd.DataFrame) -> pd.DataFrame:
    """Sales value, the same at full price, and cost. Only where the price is known,
    so an item without a price is left out of every total instead of counting as free."""
    known = df[["sell_price", "full_price", "cost"]].notna().all(axis=1)
    sales = df["sales"].where(known)
    return df.assign(value=sales * df["sell_price"], full_value=sales * df["full_price"], cost_value=sales * df["cost"])


def target_price(df: pd.DataFrame, otherwise: str) -> pd.Series:
    """What a unit of the sales target should bring in: full price less the discount target. Without one, `otherwise`."""
    off = rules.config()["overview"]["discount_target"]
    return df[otherwise] if off is None else df["full_price"] * (1 - off)


def ratios(out: pd.DataFrame) -> pd.DataFrame:
    """Discount % and GP % from summed values. Prices hold VAT and costs do not, so VAT comes off first."""
    net = out["value"] / (1 + rules.config()["money"]["vat_in_price"])
    value, full = out["value"].where(out["value"] > 0), out["full_value"].where(out["full_value"] > 0)
    return out.assign(discount=1 - out["value"] / full, gp_value=net - out["cost_value"],
                      gp=(net - out["cost_value"]) / net.where(value > 0))


def matrix(ahead: pd.DataFrame, field: str, typed: dict) -> pd.DataFrame:
    """Items down, coming weeks across, for one thing the user can type."""
    g = ahead.groupby(["item", "week"], sort=False)
    if field == "factor":
        price = {k: lift for k, (lift, _) in price_factors(typed).items()}
        out = pd.Series({(i, w): typed.get(f"{w:%Y-%m-%d}", {}).get(i, {}).get(
            "factor", price.get((f"{w:%Y-%m-%d}", i), 1.0)) for i, w in g.groups})
        out.index.names = ["item", "week"]
    elif field == "price":
        out = average(ahead, g)
    elif field == "campaign":
        plain = ahead["base_plan"] / ahead["campaign"].where(ahead["campaign"] > 0)
        each = [ahead["item"], ahead["week"]]
        out = g["base_plan"].sum() / plain.groupby(each, sort=False).sum().where(lambda x: x > 0)
        own = pd.Series({(i, w): typed.get(f"{w:%Y-%m-%d}", {}).get(i, {}).get("campaign") for i, w in g.groups}, dtype=float)
        out = own.reindex(out.index).fillna(out).fillna(1.0)
    else:
        out = g[{"stock": "target_stock", "target": "target"}[field]].sum(min_count=1)
    return out.unstack("week").reindex(ahead["item"].unique())


def average(df: pd.DataFrame, g) -> pd.Series:
    """Selling price weighted by expected demand, because stores can be on different campaigns."""
    weight = df["plan"].clip(lower=0.001)
    keys = [df[k] for k in g.keys] if isinstance(g.keys, list) else df[g.keys]
    return (df["sell_price"] * weight).groupby(keys, sort=False).sum(min_count=1) / weight.groupby(keys, sort=False).sum()


def wrong_category(lines: pd.DataFrame, items: pd.DataFrame, campaigns: pd.DataFrame) -> list[str]:
    """Campaigns placed on an item of another category than the campaign sheet says."""
    category = {(r["style"], r["color"]): r["category"] for r in items.to_dict("records")}
    sheet = dict(zip(campaigns["campaign_id"], campaigns["category"]))
    low = lambda x: str(x).strip().lower()
    out = set()
    for r in lines.to_dict("records"):
        mine = category.get((r["style"], r["color"]))
        for c in campaign_list(r["campaign_id"], "" if pd.isna(r["later_campaigns"]) else r["later_campaigns"]):
            theirs = sheet.get(c)
            if pd.notna(mine) and pd.notna(theirs) and low(theirs) not in ("", low(mine)):
                out.add(f"{c} is for {theirs}, but it is on {r['style']} {r['color']} ({mine})")
    return sorted(out)
