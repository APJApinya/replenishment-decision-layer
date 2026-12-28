# Data model

SQLite, one file (`data/rdl.sqlite`).

| Table | Columns | Notes |
|---|---|---|
| `stores` | store_id, region, review_period_days, lead_time_days, review_weekday, capacity_units | From `config/stores.yaml`; capacity measured before the backtest window |
| `items` | item_id, dept, category, median_price, price_tier, case_pack, moq, launch_date | Pack and MOQ synthetic by price tier; launch = first sale in any store |
| `sales_daily` | store_id, item_id, date, units, price | M5 daily units and weekly shelf price |
| `events` | date, event | Holidays from the M5 calendar, for last year's shape. Run `rdl load` again if your database predates it |
| `recommendations` | run_id, store_id, item_id, as_of_date, qty, reason, rule_trace, status, override_qty, override_reason | Filled by `rdl recommend`. `rule_trace` is JSON with the numbers behind the quantity; `reason` is added in week 3. `status` is proposed, accepted, edited or rejected |

Simulated stock (on hand, on order, receipts, lost sales) lives in memory
during a backtest and is reported in `reports/`, rather than stored, because
it depends on the policy being tested.

`reason` and `rule_trace` exist from the start so explanations are part of the
design, not added at the end.

The tests write one CSV each to `reports/` (`week2_*.csv`).
