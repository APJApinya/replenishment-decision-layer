# Week 2 results: the allocation engine

Same backtest as [week 1](week1_results.md): 2016-01-04 to 2016-05-22 (20 weeks),
1,612 items, 10 stores. Reproduce with `rdl load`, then `rdl evaluate`.
See [assumptions.md](assumptions.md) for what is simulated or synthetic.

## Headline

**The engine loses about as few sales as "cover 4 weeks" while holding 28% less stock.**

| Policy | Lost sales | Sell-through | Avg stock (units) |
|---|---|---|---|
| Cover 2 weeks everywhere | 23.4% | 93.6% | 127,143 |
| Cover 3 weeks everywhere | 10.8% | 90.6% | 213,463 |
| Cover 4 weeks everywhere | 6.2% | 86.8% | 308,658 |
| Cover 2 weeks Bangkok, 4 weeks upcountry | 7.6% | 90.7% | 220,202 |
| **Allocation engine** | **6.1%** | **90.8%** | **221,853** |

The fourth row is the fair fight. Most of the gain over a single rule comes
from giving each store type its own cover, which a careful planner can do in a
spreadsheet. Against that planner the engine holds the same stock and loses 1.5
points fewer sales (6.1% against 7.6%), about a fifth of what they lose.

| Policy | Region | Lost sales | Avg stock (units) |
|---|---|---|---|
| Cover 2 weeks | Bangkok | 7.5% | 72,008 |
| Engine | Bangkok | 6.1% | 69,125 |
| Cover 4 weeks | Upcountry | 7.6% | 148,194 |
| Engine | Upcountry | 6.1% | 152,729 |

## What each part is worth

The engine with one part changed at a time:

| Version | Lost sales | Avg stock (units) |
|---|---|---|
| Full engine | 6.1% | 221,853 |
| No stock-out correction | 7.5% | 211,352 |
| No display minimum | 6.8% | 215,024 |
| 56-day average forecast | 6.4% | 215,150 |
| Seasonal naive forecast (weaker) | 6.4% | 260,760 |

A weaker forecast costs 18% more stock, not a collapse in service. The decision
rules hold up when the forecast is swapped.

## Stock-out correction

Under the leanest rule (cover 2 weeks), stores recorded 285,937 units in the
last 28 days against true demand of 399,276. The correction estimates 368,769,
so it recovers 73% of the hidden demand: 82% upcountry, where shelves are often
empty, and 25% in Bangkok, where gaps are short and mostly one-off spikes.

## Smaller stores

At the configured capacity (8 weeks of sales) no order is ever cut. In smaller
stores the engine gives space first to the packs that save the most lost sales.
"Equal cuts" is the same engine trimming every line by the same share.

| Store capacity | Cover 2w/4w by region | Engine, equal cuts | Engine |
|---|---|---|---|
| 3 weeks of sales | 27.2% lost | 27.8% lost | **17.4% lost** |
| 2 weeks | 41.7% lost | 46.8% lost | **30.5% lost** |
| 1.5 weeks | 54.2% lost | 59.3% lost | **41.3% lost** |

Part of the gap is that equal cuts push lines below a pack or MOQ, and those
lines are dropped, so space goes unused. Upcountry stores need 3 weeks of stock
to reach their next delivery, so the last two rows are stress cases.

## New items

**Forecast test, real launches.** 1,384 item-store launches happen inside the
data. The number of similar items (50) and the launch factor (0.66: new items
first sell about two thirds of what similar established ones do) were set on
the 621 before August 2014, then checked on the 763 after.

| First 28 days, 763 later launches | Error (WAPE) | Forecast / actual units a day |
|---|---|---|
| Department average | 104% | 0.85 / 0.56 |
| Similar items by price | 83% | 0.73 / 0.56 |
| Similar items with launch factor (engine) | 66% | 0.48 / 0.56 |

It is still a rough forecast, and it runs 14% low on the later launches.

**Allocation test, hidden history.** Almost nothing launches inside the backtest
window, so about 10% of items had their history hidden and were treated as new.

| Policy, hidden items only | Lost sales | Avg stock (units) |
|---|---|---|
| Cover rule with department average for 4 weeks | 12.1% | 24,545 |
| Engine with similar items | 4.3% | 28,856 |
| Engine, had it known the history | 4.9% | 22,718 |

The engine buys 27% more stock for an unknown item than for a known one. That
is the price of not knowing. These are established items made to look new, so
this test runs without the launch factor.

## How settings were chosen

The service level (0.90) and the 2-week / 4-week mix were picked on 2015-08-03
to 2015-12-20, before the backtest window. There, 0.90 came closest to the
4-week rule (4.6% lost against 4.4%), and that mix was the best pair of cover
rules at the engine's stock level, in half-week steps.

## Limits

- One 20-week window of one retailer, with stock, packs and MOQs that are
  synthetic or simulated. The percentages compare policies. They are not a
  forecast of savings.
- Each store orders from unlimited warehouse supply. Sharing scarce stock
  between stores is not modelled.
- Each item's median price, used for price tiers and similar items, is taken
  over the whole dataset.
- About 6% of demand is still lost. Slow items carry the highest loss rates.
