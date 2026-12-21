# Replenishment decision layer

A constraint-aware store replenishment engine, built as a portfolio case study
for retail planning. The forecast is a swappable component; the work is in the
decisions around it:

- **Censored demand**: when a store sells out, zero sales are not zero demand.
- **Cold start**: new items have no history.
- **Constraints**: weekly review for "Bangkok" stores and fortnightly for
  "upcountry" stores, different lead times, case packs, MOQs and store capacity.
- **Trust**: every recommendation carries a one-line reason a planner can check.

The proof is a backtest against the rule planners actually use, "reorder to
cover X weeks", reported as lost sales, sell-through and overstock.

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
rdl backtest --weeks 2 3 4   # cover-X-weeks baseline, writes reports/
pytest
```

## Layout

| Path | What it does |
|---|---|
| `config/stores.yaml` | Review cycle, lead time and capacity per store |
| `config/items.yaml` | Case pack and MOQ by price tier, categories, date range |
| `src/rdl/data.py` | M5 loader and SQLite schema |
| `src/rdl/forecast.py` | Forecaster interface plus two baselines |
| `src/rdl/constraints.py` | Pack, MOQ and capacity rounding |
| `src/rdl/policies.py` | Replenishment policies (week 1: cover X weeks) |
| `src/rdl/simulate.py` | Day-by-day stock simulation per store |
| `src/rdl/metrics.py` | Lost sales, sell-through, overstock |
| `docs/` | Data model and assumptions for the case write-up |

## Roadmap (3-week time-box)

- **Week 1**: data, constraints, baseline forecasts, simulator, cover-X-weeks backtest.
- **Week 2**: order-up-to engine with safety stock, stock-out correction,
  cold-start method, one-line reasons, accept or edit in Streamlit.
- **Week 3**: weekly exception summary, final backtest comparison, 2-page case write-up.
