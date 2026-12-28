# Assumptions and what is synthetic

For the case write-up. Everything here is stated openly so a reader can judge
the results.

**Real (from M5)**
- Daily unit sales per item per store, 10 stores, HOBBIES and HOUSEHOLD.
- Weekly shelf prices, item hierarchy (category, department).

**Mapped**
- California stores play "Bangkok": weekly review on Monday, 3-day lead time.
- Texas and Wisconsin stores play "upcountry": fortnightly review on Wednesday,
  7-day lead time.

**Synthetic**
- Case pack and MOQ by price tier (tertiles of median price): low 12 with MOQ 24,
  mid 6 with MOQ 6, high 1 with MOQ 1.
- Store capacity: 8 weeks of the store's average weekly sales before the
  backtest window, counting on hand plus on order.

**Simulated**
- Stock. M5 has none, so the backtest treats M5 sales as true demand and
  simulates stock day by day. The policy only sees the sales it achieved, so
  its own stock-outs censor its history, as in a real store.
- Each policy starts the window holding its own target stock.

**Engine (week 2)**
- A day that ends with no stock counts as a possible stock-out; demand that day
  is at least what sold. Stock-outs before the backtest window are unknown.
- An item is in a store's range from the first week it has a shelf price there.
- Being one unit short costs nine times as much as one unit left over (service
  level 0.90), the same for every item. M5 has no margins to refine this.
- At least one unit of every item that still sells is kept on display.
- New items sell 0.66 of what similar established items sell at first.

**Weekly plan (week 3)**
- Campaigns, colors, sizes, facing and warehouse stock are **simulated** in
  `src/rdl/fashion.py`, with invented campaign effects. M5 has none of them.
- Every number in `examples/weekly_plan/` is invented.
- Cost of goods (35-40%) and clearance discounts (50% basics, 80% seasonal) are the
  planner's rough figures. The 90% cap for basics is a judgement.
- Campaign effects fade by half each week unless the planner enters other numbers.
- On M5 the plan keeps one unit of facing per item on top of the forecast.

**Known limitations**
- M5 sales are themselves censored by Walmart's real stock-outs, so "true
  demand" is understated on days Walmart ran out. This affects all policies
  equally.
- No size curves: M5 is not apparel. In a fashion setting a size split would
  follow the store-level quantity; the write-up describes how.
- Lead times are fixed, with no supplier delays.

**Backtest window**: 2016-01-04 to 2016-05-22 (20 weeks, the end of M5).
