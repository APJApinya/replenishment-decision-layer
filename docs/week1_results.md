# Week 1 results: the "cover X weeks" baseline on M5

Backtest window 2016-01-04 to 2016-05-22 (20 weeks), 1,612 HOBBIES and
HOUSEHOLD items, 10 stores. Reproduce with `rdl load` then `rdl backtest --weeks 2 3 4`.
See [assumptions.md](assumptions.md) for what is simulated or synthetic.

## Whole network

| Rule | Lost sales | Sell-through | Avg stock (units) | Ending stock (units) |
|---|---|---|---|---|
| Cover 2 weeks | 23.4% | 93.6% | 127,143 | 101,163 |
| Cover 3 weeks | 10.8% | 90.6% | 213,463 | 179,504 |
| Cover 4 weeks | 6.2% | 86.8% | 308,658 | 276,397 |

## By region

| Rule | Region | Lost sales | Sell-through | Item-days out of stock | Ending weeks of cover |
|---|---|---|---|---|---|
| Cover 2 weeks | Bangkok (weekly, 3-day lead) | 7.5% | 91.9% | 15.7% | 1.6 |
| Cover 2 weeks | Upcountry (fortnightly, 7-day lead) | 36.2% | 95.7% | 35.8% | 0.6 |
| Cover 3 weeks | Bangkok | 4.9% | 87.6% | 11.5% | 2.6 |
| Cover 3 weeks | Upcountry | 15.7% | 93.5% | 21.3% | 1.2 |
| Cover 4 weeks | Bangkok | 4.5% | 83.6% | 10.8% | 3.6 |
| Cover 4 weeks | Upcountry | 7.6% | 89.7% | 15.4% | 2.1 |

## What this says

1. **One cover rule can't fit both store types.** Upcountry stores wait up to
   21 days between an order and the next delivery (14-day cycle plus 7-day
   lead), so "cover 2 weeks" runs them dry and they lose 36% of demand.
   Bangkok loses 7.5% under the same rule.
2. **Buying more cover is an expensive fix.** Going from 2 to 4 weeks cuts lost
   sales from 23% to 6%, but average stock goes up 2.4 times and sell-through
   falls 7 points. Bangkok gains almost nothing from week 3 to week 4
   (4.9% to 4.5% lost) while carrying 37% more stock.
3. **A floor of lost sales doesn't go away.** Even at 4 weeks, about 11% of
   Bangkok item-days are out of stock. Two likely causes, to test in week 2:
   stock-outs censor the rule's own history (it sees zeros and orders less),
   and the large case packs and MOQs on cheap items.

The target for week 2's decision layer: lost sales near the 4-week rule with
stock near the 3-week rule, by sizing each store's order to its own review
cycle and lead time and correcting censored history.

## Notes for week 2

- Capacity (8 weeks of sales) never bound in this window. Tighten it, or test
  a sensitivity case, so the constraint shows up in the story.
- Only 9 of 1,612 items launched in 2015 and none in the window, so cold start
  needs a held-out test: hide the history of some items and forecast them from
  department, category and price tier plus similar items.
- Baseline forecast WAPE (daily, item x store, 14-day horizon, weekly origins):
  28-day moving average with weekday profile 0.87, seasonal naive 1.05. High
  WAPE is normal for sparse daily item-store sales and is not the focus.
