# Worked example (all numbers invented)

Copy this folder, replace the numbers, then run:

```bash
rdl plan --inputs examples/weekly_plan
rdl budget --total 8000 --weeks examples/weekly_plan/budget.csv
```

- `lines.csv`: one row per store, style and color.
  `sizes_in_stock` is the share of normal size demand you could serve last week
  (1 = every size). `last_week_uplift` is 1 unless last week had a campaign.
  `target_growth` is this week's target against last week's, **without** campaigns:
  0.20 means +20%. `price_factor` is 1 for no price change. Leave
  `buffer_override` empty to use the plan history. `warehouse_units` is the total
  for that color and is repeated on every store's row.
- `campaigns.csv`: campaigns planned this week. `planned_uplift` is a multiplier:
  2.0 doubles sales, 1.5 is +50%. Leave it empty to use similar past campaigns.
- `campaign_log.csv`: past campaigns and what they did. `ran_out` is 1 if stock ran
  out, so the real effect was at least the number shown.
- `plan_history.csv`: past weekly plans and actual sales, for the buffer.
- `budget.csv`: last year's weekly sales, and the weeks with campaigns in either year.
