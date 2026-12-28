# Replenishment decision layer

A constraint-aware store replenishment engine, built as a portfolio case study
for retail planning. The forecast is a swappable component; the work is in the
decisions around it:

- **Censored demand**: when a store sells out, zero sales are not zero demand.
- **Cold start**: new items have no history.
- **Constraints**: weekly review for "Bangkok" stores and fortnightly for
  "upcountry" stores, different lead times, case packs, MOQs and store capacity.
- **Trust**: every recommendation keeps the numbers behind it, and will carry a
  one-line reason a planner can check (week 3).

The proof is a backtest against the rule planners actually use, "reorder to
cover X weeks", reported as lost sales, sell-through and overstock.

**Result so far:** the engine loses about as few sales as "cover 4 weeks" (6.1%
against 6.2%) with 28% less stock. Against a planner who already sets cover by
store type, it holds the same stock and loses 6.1% instead of 7.6%. See
[week 2 results](docs/week2_results.md).

**The weekly plan** puts a store planner's own method at the center: last week's
sales x weekly target x campaign, plus buffer and facing, by color and size. See
[how it works](docs/weekly_plan.md) and [what it is worth](docs/week3_results.md),
including where it does not beat the week 2 engine.

**Alligator project** is the interface: the recommendations table, the calculation behind
every number, and a private link to the campaign Google Sheet. Run
`pip install -e ".[app]"`, then `alligator`. See [the interface](docs/alligator.md).

## Data

Public data only: the [M5 Forecasting](https://www.kaggle.com/competitions/m5-forecasting-accuracy/data)
dataset (Walmart, 10 stores in CA, TX and WI). We keep the HOBBIES and
HOUSEHOLD categories. M5 has no inventory, pack size or capacity data, so those
are simulated or synthetic, and [docs/assumptions.md](docs/assumptions.md)
lists every one. See [data/raw/README.md](data/raw/README.md) for the download.

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
# put the M5 CSVs in data/raw/, then:
rdl load        # M5 -> data/rdl.sqlite (a few minutes)
rdl forecast    # WAPE of the baseline forecasts
rdl backtest --weeks 2 3 4 --engine   # cover rules and the engine, writes reports/
rdl evaluate    # every week 2 test (about 80 seconds on 4 cores)
rdl recommend --date 2016-05-16   # order proposals, saved for review
rdl plan --inputs examples/weekly_plan --week 2027-03-01   # plan a week from a planner's own CSVs, no M5 needed
rdl evaluate-plan   # weekly plan tests (about a minute on 4 cores)
pytest
```

## Layout

| Path | What it does |
|---|---|
| `config/stores.yaml` | Review cycle, lead time and capacity per store |
| `config/items.yaml` | Case pack and MOQ by price tier, categories, date range |
| `src/rdl/data.py` | M5 loader and SQLite schema |
| `src/rdl/forecast.py` | Forecaster interface plus two baselines |
| `config/engine.yaml` | Engine settings: service level, display minimum, cold start |
| `src/rdl/constraints.py` | Pack, MOQ and capacity rounding |
| `src/rdl/policies.py` | Policy interface and the cover-X-weeks rule |
| `src/rdl/engine.py` | The allocation engine, which ties the next four together |
| `src/rdl/censoring.py` | Stock-out correction |
| `src/rdl/coldstart.py` | New items borrow from similar ones |
| `src/rdl/demand.py` | Demand range until the next delivery |
| `src/rdl/allocate.py` | Order quantity under pack, MOQ and capacity |
| `src/rdl/recommend.py` | Order proposals for one review |
| `src/rdl/experiments.py` | The tests behind the results |
| `config/plan.yaml` | Weekly plan settings: base weeks, buffer costs, facing, similarity |
| `src/rdl/weekly_plan.py` | The plan, buffer from past misses, target stock and reason |
| `src/rdl/budget.py`, `seasonality.py` | Budget into weekly targets, with moving holidays |
| `src/rdl/campaigns.py` | Campaign sheet, weekly fade and similar past campaigns |
| `src/rdl/facing.py`, `sizes.py` | Facing by week and color, sales by size |
| `src/rdl/plan_engine.py` | The weekly plan as a policy in the M5 backtest |
| `src/rdl/fashion.py` | **Simulated** fashion season with campaigns, colors and sizes |
| `src/rdl/plan_experiments.py` | The weekly plan tests |
| `src/rdl/simulate.py` | Day-by-day stock simulation per store |
| `src/rdl/metrics.py` | Lost sales, sell-through, overstock |
| `src/alligator/` | The interface, separate from the engine |
| `docs/` | Data model and assumptions for the case write-up |

## Roadmap (3-week time-box)

- **Week 1**: data, constraints, baseline forecasts, simulator, cover-X-weeks backtest.
- **Week 2**: allocation engine with stock-out correction, cold start, and order
  quantities under review cycle, lead time, pack, MOQ and capacity.
- **Week 3**: weekly plan built on a planner's method, one-line reasons, planner accept or edit, weekly exception summary,
  demo, 2-page case write-up.
