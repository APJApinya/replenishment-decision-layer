"""The business rules, in one place: what the engine starts from (config/plan.yaml) and what the user typed over it.

Every page asks `config()` for its rules, so a change on the Settings page counts everywhere. What was typed is kept in
settings.json. The fine technical settings stay in config/plan.yaml.
"""
from __future__ import annotations

from dataclasses import dataclass

from rdl.config import load_yaml

from . import storage


@dataclass(frozen=True)
class Rule:
    id: str
    label: str
    unit: str
    paths: tuple                    # where it goes in config/plan.yaml. More than one: the same number is used twice
    low: float
    high: float
    help: str = ""
    step: float = 1.0

    @property
    def scale(self) -> int:
        """Shares are typed as %."""
        return 100 if self.unit.startswith("%") else 1


def _rule(id, label, unit, path, low, high, help="", step=1.0) -> Rule:
    return Rule(id, label, unit, tuple(tuple(p.split(".")) for p in path.split(" ")), low, high, help, step)


LEVELS = (0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8)
# (name, color, what it is for, rules)
GROUPS = [
    ("Alerts and margin", "#fee2e2", "When the Overview warns you, and how low a suggested price may go.", [
        _rule("alert", "Behind-target alert: sales below", "% of target", "overview.alert_below", 10, 100,
              "An item this far behind may get a suggestion below the margin floor. You still decide."),
        _rule("alert_weeks", "For this many weeks in a row", "weeks", "overview.alert_weeks", 1, 8, "A longer wait gives fewer alerts."),
        _rule("floor", "Margin floor, after channel fees", "%", "overview.margin_floor", 0, 60,
              "Without an alert, no price is suggested below this.")]),
    ("Targets", "#dbeafe", "What Sales planned and GP planned are compared with. The sales target itself is on the Data page, per day, or in the Weekly Sales Plan, per item.", [
        _rule("gp_target", "GP % target", "%", "overview.gp_target", 1, 100, "Before channel fees. Empty = no GP target."),
        _rule("discount_target", "Discount % target", "%", "overview.discount_target", 0, 90,
              "Gives the sales target its value in baht. Empty = the campaign prices you planned.")]),
    ("Stock", "#fef0c3", "What counts as too much or too little.", [
        _rule("slow", "Slow-moving: stock lasts more than", "weeks", "stock.too_much_weeks", 1, 52,
              "At today's sales speed, without campaigns. The same rule as Too much stock in the Weekly Sales Plan."),
        _rule("holding", "Target for Total Week Holding", "weeks", "overview.holding_weeks", 1, 52, "The Overview compares your stock with this."),
        _rule("low", "Low stock: lasts less than", "weeks", "stock.low_weeks", 0, 12, "Marked red in the Weekly Sales Plan."),
        _rule("order", "A new order reaches the stores in", "weeks", "stock.order_weeks", 0, 26, "A guess. Type what your suppliers need."),
        _rule("keep", "A store keeps, when stock is moved", "weeks", "stock.keep_weeks", 0, 12, "Only the stock above this may go to another store."),
        _rule("facing", "Full facing needs DC stock for", "weeks", "facing.full_cover_weeks", 1, 12, "With less in the DC, stores get a smaller facing.")]),
    ("What a discount does to sales", "#fbdcea", "Your starting point. The engine adjusts it as your own discounts bring results.", [
        *[_rule(f"off_{d:g}", f"{d:.0%} off", "× sales", f"price_effect.start.{round(d * 100)}", 1, 10, step=0.05) for d in LEVELS],
        _rule("trust", "The starting point counts as", "weeks", "price_effect.start_counts_as", 0.5, 52,
              "Discount weeks of your own needed before your results weigh as much.")]),
    ("Fees, VAT and cost", "#d5f5df", "Used for every gross profit and margin.", [
        _rule("fee_own", "Fee: your own stores", "% of price", "money.fees.own", 0, 40, "Example rate. Type your own."),
        _rule("fee_shopee", "Fee: Shopee", "% of price", "money.fees.shopee", 0, 40, "Example rate. Type your own."),
        _rule("fee_tiktok", "Fee: TikTok Shop", "% of price", "money.fees.tiktok", 0, 40, "Example rate. Type your own."),
        _rule("vat", "VAT inside the selling price", "%", "money.vat_in_price", 0, 20, "Costs do not include VAT."),
        _rule("cost", "Cost, when an item has none", "% of price", "money.unknown_cost service.cost_of_goods", 5, 90,
              "The safety stock uses it too, as the cost of an average item.", 0.5)]),
    ("Sales forecast", "#dbeafe", "How Sales planned and the suggested target are made.", [
        _rule("follow", "Follow last year's ups and downs", "%", "targets.follow_last_year", 0, 100, "100% copies last year's movement. 0% ignores it."),
        _rule("trend", "Largest trend, without last year", "% a week", "targets.max_weekly_trend", 0, 20,
              "Keeps a short jump from growing into a wild forecast."),
        _rule("missed", "Add back sales missed when sizes were gone, up to", "× sales", "max_inventory_factor", 1, 5,
              "A limit, so one bad week can't inflate the forecast.", 0.1)]),
    ("Campaigns", "#ede9fe", "How a campaign's effect is estimated from past ones.", [
        _rule("fade", "Extra sales left after each week", "%", "campaigns.fade", 0, 100, "At 50%, a ×10 campaign goes ×10, ×5.5, ×3.25."),
        _rule("similar", "A past campaign must be this similar", "%", "campaigns.min_similarity", 0, 100,
              "By type, discount, category, month and length."),
        _rule("matches", "Compare with at most", "campaigns", "campaigns.max_matches", 1, 20, "The most similar ones count first.")]),
    ("Safety stock", "#e2e2e2", "How much extra stock the allocation keeps for strong weeks.", [
        _rule("basic", "Clearance discount: basics", "%", "service.clearance_discount.core", 0, 90,
              "What you take off a leftover. Sold below cost, it means less extra stock."),
        _rule("seasonal", "Clearance discount: seasonal", "%", "service.clearance_discount.seasonal", 0, 90,
              "Sold this low, seasonal items lose money, so they get less extra stock."),
        _rule("cover", "Cover at most", "% of weeks", "service.max_level", 50, 99, "Extra stock is never set to cover more weeks than this.")]),
]
RULES = {r.id: r for *_, rules in GROUPS for r in rules}
OWN_PLACE = {"gp_target": "gp_target", "slow": "too_much_weeks"}          # also typed on the Weekly Sales Plan page
CHANNELS = {"own": "Own store", "shopee": "Shopee", "tiktok": "TikTok Shop"}


def defaults() -> dict:
    cfg = load_yaml("plan.yaml")
    cfg["overview"] |= {"gp_target": None, "discount_target": None}
    return cfg


def _typed(s: dict) -> dict:
    """{rule: value as the engine uses it}, from the places it is kept."""
    out = {k: v for k, v in s["rules"].items() if k in RULES}
    out |= {k: s[place] for k, place in OWN_PLACE.items() if s[place] is not None}
    return out | {f"off_{d}": x for d, x in s["price_start"].items() if f"off_{d}" in RULES}


def typed() -> dict:
    return _typed(storage.settings())


def _spot(cfg: dict, path: tuple) -> tuple[dict, object]:
    for step in path[:-1]:
        cfg = cfg[step]
    last = path[-1]
    return cfg, int(last) / 100 if last.isdigit() else last               # the discount levels are numbers


def config() -> dict:
    """config/plan.yaml with the user's own rules in it."""
    cfg = defaults()
    for id, value in typed().items():
        for path in RULES[id].paths:
            place, last = _spot(cfg, path)
            place[last] = value
    return cfg


def value(id: str, cfg: dict | None = None):
    place, last = _spot(cfg or config(), RULES[id].paths[0])
    return place[last]


def save(id: str, new: float | None) -> None:
    """Keep a rule, as the engine uses it. None, or the default itself, goes back to the default."""
    r, s = RULES[id], storage.settings()
    if new is not None:
        new = round(min(max(new, r.low / r.scale), r.high / r.scale), 6)
        if r.unit in ("weeks", "campaigns") and id != "trust":
            new = int(round(new))
        if new == value(id, defaults()):
            new = None
    if id in OWN_PLACE:
        storage.save_settings(**{OWN_PLACE[id]: new})
        return
    name, key = ("price_start", id.removeprefix("off_")) if id.startswith("off_") else ("rules", id)
    mine = {k: v for k, v in s[name].items() if k != key}
    storage.save_settings(**{name: mine if new is None else {**mine, key: new}})


def reset() -> None:
    storage.save_settings(rules={}, price_start={}, **{place: None for place in OWN_PLACE.values()})


# --- Shops ---------------------------------------------------------------------

def channel(store: str) -> str:
    """Where a store of the stock table sells: what the user picked, or else a guess from its name."""
    mine = storage.settings()["channels"].get(store)
    low = store.lower()
    return mine or ("shopee" if "shopee" in low else "tiktok" if "tiktok" in low or "tik tok" in low else "own")


def fees(stores) -> dict:
    """{store: share of the selling price its channel keeps}."""
    share = config()["money"]["fees"]
    return {s: share[channel(s)] for s in stores}


def one_shop() -> bool:
    return bool(storage.settings()["one_shop"])
