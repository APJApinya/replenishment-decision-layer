# Worked example (all numbers invented)

Copy this folder, replace the numbers, then run:

```bash
rdl plan --inputs examples/weekly_plan --week 2027-03-01
rdl budget --total 8000 --weeks examples/weekly_plan/budget.csv
```

- `lines.csv`: one row per store, style and color.
  `sizes_in_stock` is the share of normal size demand you could serve last week
  (1 = every size). Fill in `sales_before_campaign` (a normal week just before) while a
  campaign is running: the plan then starts from it instead of last week.
  `target_growth` is this week's target against the week you start from, **without**
  campaigns: 0.20 means +20%. `price_factor` is 1 for no price change. Leave
  `buffer_override` empty to use the plan history. `warehouse_units` is the total
  for that color and is repeated on every store's row.
- `campaigns.csv` and `results.csv`: the *Campaigns* and *Results* tabs of the campaign
  sheet, downloaded as CSV. Dates are YYYY-MM-DD. `Week 1 impact` is a multiple of
  sales before the campaign: 2 doubles sales, 1.5 is +50%. Leave it empty to use similar
  past campaigns. The engine works out the actual impact from the sales in `results.csv`.
- `plan_history.csv`: past weekly plans and actual sales, for the buffer.
- `budget.csv`: last year's weekly sales, and the weeks with campaigns in either year.
