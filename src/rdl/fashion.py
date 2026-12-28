"""SIMULATED fashion season: campaigns, colors, sizes, facing and a finite warehouse.

M5 has none of these, so this module invents them. It shows that the parts of
the weekly plan work together and what each one is worth *in this invented
world*. It is not evidence about any real retailer.

One season: 24 weeks, 6 stores, 6 styles x 3 colors x 5 sizes, a delivery at the
start of every week. All plans face the same shoppers. No plan is told the
true demand or the true campaign effects.
"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace

import numpy as np
import pandas as pd

from .budget import growth, split_budget
from .campaigns import estimate_uplift, weekly_impacts
from .config import load_yaml
from .facing import facing_for_week, split_facing
from .sizes import demand_with_all_sizes, expected_sales, split_sizes
from .weekly_plan import PlanHistory, normal_sales, service_levels, share_warehouse

WEEKS, STORES, STYLES, COLORS = 24, 6, 6, 3
CURVE = np.array([0.10, 0.25, 0.30, 0.22, 0.13])   # XS to XL
CATEGORIES = ["tops", "bottoms"]
FIRST_MONTH = 3
# True average effect: type multiplier, plus extra per point of discount.
TRUE_EFFECT = {"price promotion": (1.1, 3.0), "KOL": (1.7, 1.0), "member day": (1.4, 2.0),
               "big event": (5.0, 5.0)}
STARTS = (3, 8, 13, 18)       # weeks a campaign begins; each runs 1 week or 4


@dataclass(frozen=True)
class Season:
    base: np.ndarray          # lines: first week's normal demand
    style: np.ndarray
    color: np.ndarray
    store: np.ndarray
    campaigns: list[dict]     # each has a week and a style category
    lift: np.ndarray          # weeks x lines, true effect
    demand: np.ndarray        # weeks x lines x sizes, drawn once for every plan
    log: pd.DataFrame         # past campaigns the planner can look up
    last_year: np.ndarray     # weekly totals last year
    last_year_lift: np.ndarray
    budget: float
    warehouse: np.ndarray     # style-colors


def _campaign(rng, i, noise=0.12) -> tuple[dict, float]:
    kind = str(rng.choice(list(TRUE_EFFECT)))
    c = {"campaign_id": f"SIM{i:02d}", "type": kind, "category": str(rng.choice(CATEGORIES)),
         "discount": float(rng.choice([0, 0.1, 0.2, 0.3])), "month": int(rng.integers(1, 13)),
         "days": int(rng.choice([7, 28]))}
    a, b = TRUE_EFFECT[kind]
    lift = (a + b * c["discount"]) * (1.15 if c["category"] == "tops" else 1.0)
    return c, float(lift * np.exp(rng.normal(0, noise)))


def make_season(seed: int) -> Season:
    rng = np.random.default_rng(seed)
    store, style, color = (a.ravel() for a in np.meshgrid(
        np.arange(STORES), np.arange(STYLES), np.arange(COLORS), indexing="ij"))
    size_of_store = rng.uniform(0.6, 1.5, STORES)
    pull = rng.lognormal(np.log(45), 0.35, STYLES)
    mix = rng.dirichlet([6, 4, 2.5], STYLES)
    base = size_of_store[store] * pull[style] * mix[style, color]

    log = []
    for i in range(24):
        c, lift = _campaign(rng, i)
        ran_out = bool(rng.random() < 0.2)
        log.append({**c, "uplift": round(lift * (0.75 if ran_out else 1), 2), "ran_out": ran_out})

    t = np.arange(WEEKS)
    shape = np.interp(t, [0, 3, 8, 16, 23], [0.8, 1.15, 1.1, 0.8, 0.45])
    shape[6] *= 1.25                                   # a holiday week
    lift = np.ones((WEEKS, len(base)))
    campaigns = []
    for i, w in enumerate(STARTS):
        c, x = _campaign(rng, 90 + i)
        c.update(week=w, month=FIRST_MONTH + w * 12 // 52)
        # How fast each one really fades differs, and the planner is not told.
        real = weekly_impacts(x, c["days"] // 7, rng.uniform(0.3, 0.7))
        for n, v in enumerate(real):
            lift[w + n, np.array(CATEGORIES)[style % 2] == c["category"]] = v
        campaigns.append(c)

    mean = base * shape[:, None] * lift * rng.lognormal(-0.02, 0.2, lift.shape)
    demand = rng.poisson(mean[:, :, None] * CURVE)
    ly_lift = np.ones(WEEKS)
    ly_lift[[5, 11, 18]] = 1.5
    last_year = 0.9 * base.sum() * shape * ly_lift * rng.lognormal(0, 0.05, WEEKS)
    expected = (base * shape[:, None] * lift).sum()
    bought = np.bincount(style * COLORS + color, (base * shape[:, None] * lift).sum(axis=0))
    return Season(base, style, color, store, campaigns, lift, demand, pd.DataFrame(log), last_year,
                  ly_lift, expected * rng.normal(1, 0.05), bought * rng.uniform(0.95, 1.25, len(bought)))


@dataclass(frozen=True)
class Plan:
    """Which parts of the method are switched on."""

    name: str = "Full weekly plan"
    use_growth: bool = True
    use_campaigns: bool = True
    fade: bool = True                   # off: week 1's effect for the whole campaign
    base_before: bool = True            # off: divide the lift out of campaign weeks
    correct_sizes: bool = True
    change_facing: bool = True
    base_weeks: int | None = None
    cover_weeks: float | None = None    # set: ignore everything and cover X weeks


def run_season(s: Season, plan: Plan, level: float | None = None) -> dict:
    cfg = load_yaml("plan.yaml")
    n_base = plan.base_weeks or int(cfg["base_weeks"])
    level = level or service_levels(cfg["service"])["seasonal"]
    n = len(s.base)
    sc = s.style * COLORS + s.color
    category = np.array(CATEGORIES)[s.style % 2]

    # Before the season: weekly targets without campaigns, and campaign estimates.
    index = split_budget(s.budget, s.last_year, s.last_year_lift)
    change = growth(index) if plan.use_growth else np.ones(WEEKS)
    guess = np.ones((WEEKS, n))
    if plan.use_campaigns:
        for c in s.campaigns:
            first = estimate_uplift(c, s.log, cfg["campaigns"]).uplift
            fade = cfg["campaigns"]["fade"] if plan.fade else 1.0
            for k, v in enumerate(weekly_impacts(first, c["days"] // 7, fade)):
                guess[c["week"] + k, category == c["category"]] = v

    # Shelf at launch: about one normal week of sales per style (as in the planner's
    # example), shared by color. Late season: one of each size.
    full = np.empty(n)
    for st in range(STORES):
        for y in range(STYLES):
            i = (s.store == st) & (s.style == y)
            full[i] = split_facing(round(s.base[i].sum()), s.base[i], len(CURVE))
    minimum = np.full(n, len(CURVE), dtype=float)

    warehouse = np.floor(s.warehouse).copy()
    stock = np.zeros((n, len(CURVE)))
    sales, normal = np.zeros((WEEKS, n)), np.zeros((WEEKS, n))
    plans, projected = np.zeros((WEEKS, n)), np.zeros((WEEKS, n))
    held, open_stock = [], np.zeros((WEEKS, n))
    for w in range(WEEKS):
        if w == 0:
            base = s.base * 0.8            # a launch estimate, the same for every plan
        elif plan.cover_weeks:
            base = sales[max(0, w - 4):w].mean(axis=0)
        else:
            # Bring each recent week to this week's level, then average. Campaign
            # weeks are skipped, so the base is sales from before the campaign.
            level_now = np.array([normal[b] * np.prod(change[b + 1:w + 1]) for b in range(w)])
            use = guess[:w] == 1 if plan.base_before else np.ones((w, n), dtype=bool)
            use &= np.cumsum(use[::-1], axis=0)[::-1] <= n_base
            base = (level_now * use).sum(axis=0) / np.maximum(use.sum(axis=0), 1)
        plans[w] = base * guess[w]

        if plan.cover_weeks:
            target = np.maximum(base * plan.cover_weeks, full)
        else:
            facing = (facing_for_week(full, minimum, warehouse[sc], np.bincount(sc, plans[w])[sc],
                                      cfg["facing"]["full_cover_weeks"])
                      if plan.change_facing else full)
            past = PlanHistory(plans[1:w], sales[1:w], cfg["min_similar_weeks"], cfg["fallback_spread"])
            target = plans[w] + past.buffer(plans[w], level) + facing
        need = np.maximum(np.round(target - stock.sum(axis=1)), 0)
        send = np.zeros(n)
        for k in np.unique(sc):
            i = sc == k
            send[i] = share_warehouse(need[i], warehouse[k])
        warehouse -= np.bincount(sc, send)
        stock += split_sizes(target, stock, CURVE, send)

        open_stock[w] = stock.sum(axis=1)
        projected[w] = expected_sales(plans[w], stock, CURVE)
        sold = np.minimum(stock, s.demand[w])
        stock -= sold
        sales[w] = sold.sum(axis=1)
        full_range = (demand_with_all_sizes(sold, stock <= 0, CURVE) if plan.correct_sizes
                      else sales[w])
        share = np.divide(sales[w], full_range, out=np.ones(n), where=full_range > 0)
        normal[w] = normal_sales(sales[w], share, guess[w], cfg["max_inventory_factor"])
        held.append(stock.sum())
    demand = s.demand.sum(axis=2)
    promo = s.lift > 1
    lost = demand - sales
    return {"plan": plan.name, "demand": demand.sum(), "sales": sales.sum(),
            "campaign_demand": demand[promo].sum(), "campaign_lost": lost[promo].sum(),
            "avg_store_stock": np.mean(held), "left_in_stores": stock.sum(),
            "left_in_warehouse": warehouse.sum(),
            "plan_miss": np.abs(plans[1:] - demand[1:]).sum(), "plan_base": demand[1:].sum(),
            "weekly": pd.DataFrame({"week": np.repeat(np.arange(WEEKS), n),
                                    "plan": plans.ravel(), "projected": projected.ravel(),
                                    "sales": sales.ravel(), "stock": open_stock.ravel()})}


FULL = Plan()
PLANS = [
    FULL,
    replace(FULL, name="Without campaign plan", use_campaigns=False),
    replace(FULL, name="Campaign effect never fades", fade=False),
    replace(FULL, name="Campaign weeks kept in the base", base_before=False),
    replace(FULL, name="Without weekly targets", use_growth=False),
    replace(FULL, name="Without adding back missing sizes", correct_sizes=False),
    replace(FULL, name="Facing fixed at launch level", change_facing=False),
    replace(FULL, name="Last week only as base", base_weeks=1),
    replace(FULL, name="Last 2 weeks as base", base_weeks=2),
    Plan(name="Rule: cover 2 weeks", cover_weeks=2),
    Plan(name="Rule: cover 3 weeks", cover_weeks=3),
]


def _one_season(seed: int):
    s = make_season(seed)
    settings = load_yaml("plan.yaml")["campaigns"]
    rows, weekly, uplift = [], None, []
    for p in PLANS:
        r = run_season(s, p)
        wk = r.pop("weekly")
        rows.append(r)
        if p is FULL:
            weekly = wk
    category = np.array(CATEGORIES)[s.style % 2]
    typical = np.exp(np.log(s.log["uplift"]).mean())
    for c in s.campaigns:
        uplift.append({"true": s.lift[c["week"], category == c["category"]][0],
                       "similar campaigns": estimate_uplift(c, s.log, settings).uplift,
                       "average of all campaigns": typical, "no campaign effect": 1.0})
    return rows, weekly, uplift


def evaluate_season(seeds: int = 20, jobs: int | None = None) -> dict[str, pd.DataFrame]:
    if jobs == 1:
        parts = [_one_season(i) for i in range(seeds)]
    else:
        with ProcessPoolExecutor(jobs) as pool:
            parts = list(pool.map(_one_season, range(seeds)))
    rows = [r for p in parts for r in p[0]]
    weekly = [p[1] for p in parts]
    uplift = [u for p in parts for u in p[2]]
    g = pd.DataFrame(rows).groupby("plan", sort=False).sum()
    plans = pd.DataFrame({
        "lost_sales_pct": 1 - g["sales"] / g["demand"],
        "campaign_lost_pct": g["campaign_lost"] / g["campaign_demand"],
        "avg_store_stock": g["avg_store_stock"] / seeds,
        "left_in_stores": g["left_in_stores"] / seeds,
        "left_in_warehouse": g["left_in_warehouse"] / seeds,
        "plan_error": g["plan_miss"] / g["plan_base"]}).reset_index()
    u = pd.DataFrame(uplift)
    camp = pd.DataFrame([{"method": m, "campaigns": len(u),
                          "avg_error": (u[m] / u["true"] - 1).abs().mean()}
                         for m in u.columns if m != "true"])
    k = pd.concat(weekly)
    k = k[k["week"] > 0]
    k["stock_against_plan"] = pd.cut(k["stock"] / k["plan"].clip(lower=1e-9), [-1, 0.5, 1, 1.5, 2, np.inf],
                                     labels=["under 0.5x", "0.5-1x", "1-1.5x", "1.5-2x", "over 2x"])
    size = k.groupby("stock_against_plan", observed=True)[["plan", "projected", "sales", "stock"]].sum()
    return {"season_plans": plans, "season_campaigns": camp, "season_sizes": size.reset_index()}
