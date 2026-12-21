import sqlite3

import pandas as pd

from rdl.cli import main


def test_load_builds_tables(db_path):
    with sqlite3.connect(db_path) as con:
        items = pd.read_sql_query("SELECT * FROM items", con)
        stores = pd.read_sql_query("SELECT * FROM stores", con)
        n_sales = con.execute("SELECT COUNT(*) FROM sales_daily").fetchone()[0]
    assert set(items["category"]) == {"HOBBIES", "HOUSEHOLD"}  # FOODS filtered out
    assert len(stores) == 10 and (stores["capacity_units"] > 0).all()
    assert n_sales == 8 * 10 * pd.date_range("2015-06-01", "2016-05-22").size
    assert items.loc[items["item_id"] == "HOUSEHOLD_1_003", "launch_date"].item() == "2015-12-18"
    assert set(items["price_tier"]) == {"low", "mid", "high"}


def test_backtest_cli_writes_reports(db_path, tmp_path, capsys):
    main(["backtest", "--db", str(db_path), "--out", str(tmp_path), "--weeks", "2", "4"])
    total = pd.read_csv(tmp_path / "backtest_total.csv")
    by_store = pd.read_csv(tmp_path / "backtest_by_store.csv")
    assert set(total["policy"]) == {"cover_2w", "cover_4w"}
    assert len(by_store) == 20
    assert ((total["lost_sales_pct"] >= 0) & (total["lost_sales_pct"] <= 1)).all()
    # More cover should not lose more sales.
    t = total.set_index("policy")
    assert t.loc["cover_4w", "lost_sales_units"] <= t.loc["cover_2w", "lost_sales_units"]


def test_forecast_cli(db_path, tmp_path):
    main(["forecast", "--db", str(db_path), "--out", str(tmp_path)])
    df = pd.read_csv(tmp_path / "forecast_wape.csv")
    assert set(df["forecaster"]) == {"seasonal_naive", "ma28_weekday"}
