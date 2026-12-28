from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from rdl.budget import growth, split_budget
from rdl.campaigns import estimate_uplift, measure_uplift
from rdl.cli import main
from rdl.facing import facing_for_week, split_facing
from rdl.fashion import FULL, make_season, run_season
from rdl.plan_engine import PlanEngine
from rdl.seasonality import last_year_dates
from rdl.sizes import demand_with_all_sizes, expected_sales, project, split_sizes
from rdl.weekly_plan import PlanHistory, plan_lines, service_level, share_warehouse, weekly_plan

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "weekly_plan"
CURVE = np.array([0.1, 0.25, 0.3, 0.22, 0.13])


def _example():
    return [pd.read_csv(EXAMPLE / f"{n}.csv")
            for n in ("lines", "campaigns", "campaign_log", "plan_history")]


def test_the_planners_own_example():
    r = plan_lines(*_example()).iloc[0]
    assert (r["plan"], r["buffer"], r["facing"], r["target_stock"]) == (240, 40, 100, 380)
    assert r["send"] == 380 - 150
    assert "plan 240 + buffer 40 + facing 100 = 380" in r["reason"]


def test_plan_steps():
    assert weekly_plan(100, 1.2) == pytest.approx(120)
    assert weekly_plan(100, 1.2, campaign=2) == pytest.approx(240)
    # Last week's campaign must not be counted again this week.
    assert weekly_plan(200, 1.0, last_lift=2) == pytest.approx(100)
    # 80 sold with 80% of sizes means 100 with all of them; the add-back is capped.
    assert weekly_plan(80, 1.0, in_stock_share=0.8) == pytest.approx(100)
    assert weekly_plan(10, 1.0, in_stock_share=0.01) == pytest.approx(20)


def test_short_warehouse_is_shared_and_never_oversent():
    out = plan_lines(*_example())
    for _, g in out.groupby(["style", "color"]):
        assert g["send"].sum() <= g["warehouse_units"].iloc[0]
    pink = out[out["color"] == "Pink"]
    assert pink["send"].sum() == 90 and (pink["send"] > 0).all()
    assert share_warehouse(np.array([30, 10]), 20).tolist() == [15, 5]


def test_bad_inputs_are_named():
    lines, campaigns, log, history = _example()
    with pytest.raises(ValueError, match="C1"):
        plan_lines(lines, campaigns[campaigns["campaign_id"] != "C1"], log, history)
    with pytest.raises(ValueError, match="core, seasonal"):
        plan_lines(lines.assign(item_type="basic"), campaigns, log, history)


def test_buffer_covers_nine_in_ten_similar_weeks():
    rng = np.random.default_rng(0)
    plan = np.full(4000, 100.0)
    actual = plan + rng.normal(0, 30, 4000)
    h = PlanHistory(plan[:2000], actual[:2000])
    b90, b75 = h.buffer(np.array([100.0]), 0.90)[0], h.buffer(np.array([100.0]), 0.75)[0]
    assert b75 < b90
    assert (actual[2000:] <= 100 + b90).mean() == pytest.approx(0.90, abs=0.02)
    assert PlanHistory([], []).buffer(np.array([100.0]), 0.9)[0] > 0   # no history yet


def test_service_level_follows_from_costs():
    assert service_level(0.45, 0.05) == pytest.approx(0.90)
    assert service_level(0.45, 0.15) == pytest.approx(0.75)


def test_budget_adds_up_and_moves_with_campaigns():
    ly = np.array([100, 150, 100, 100.0])       # week 2 had a x1.5 campaign
    t = split_budget(900, ly, [1, 1.5, 1, 1], [1, 1, 1, 1.5])
    assert t.sum() == pytest.approx(900)
    assert t == pytest.approx([200, 200, 200, 300])
    assert growth(t)[1:] == pytest.approx([1, 1, 1.5])


def test_moving_holiday_is_matched_to_the_holiday():
    events = pd.DataFrame({"date": ["2015-04-05", "2016-03-27"], "event": "Easter"})
    d = pd.DatetimeIndex(["2016-03-27", "2016-03-26", "2016-02-01", "2016-04-03"])
    got = last_year_dates(d, events, {"Easter": [7, 1]})
    assert got[0] == pd.Timestamp("2015-04-05") and got[1] == pd.Timestamp("2015-04-04")
    assert got[2] == pd.Timestamp("2015-02-02")
    # A normal week is not compared with last year's Easter week.
    assert not pd.Timestamp("2015-03-29") <= got[3] <= pd.Timestamp("2015-04-06")
    assert got[3].weekday() == d[3].weekday()


def test_uplift_is_measured_against_lines_without_the_campaign():
    assert measure_uplift(100, 240, 50, 60) == pytest.approx(2.0)


def test_similar_campaigns():
    _, campaigns, log, _ = _example()
    plan = campaigns.to_dict("records")[1]
    e = estimate_uplift(plan, log)
    assert e.source == "similar campaigns"
    assert e.matches.iloc[0]["campaign_id"] == "P03"        # same type, category, depth
    assert set(e.matches["type"]) == {"price promotion"}
    assert "P06" not in set(e.matches["campaign_id"])       # ran out, below the others
    assert e.low <= e.uplift <= e.high
    assert estimate_uplift({**plan, "planned_uplift": 3}, log).uplift == 3
    assert estimate_uplift({**plan, "type": "pop-up"}, log).source == "none"


def test_facing_shrinks_with_the_warehouse():
    f = facing_for_week(100, 50, np.array([1000, 200, 0]), 100)
    assert f.tolist() == [100, 75, 50]


def test_facing_by_color():
    f = split_facing(100, [60, 30, 10], 5)
    assert f.sum() == 100 and f[0] > f[1] > f[2] >= 5
    assert split_facing(10, [60, 30, 10], 5).tolist() == [5, 5, 0]   # slowest color comes off
    assert split_facing(3, [60, 30, 10], 5).tolist() == [0, 0, 0]


def test_sales_slow_as_sizes_run_out_and_never_exceed_stock():
    plan = np.full(4, 100.0)
    stock = np.array([300, 120, 50, 0])[:, None] * CURVE
    s = expected_sales(plan, stock, CURVE)
    assert s[0] > 95 and (np.diff(s) < 0).all() and s[3] == 0
    assert (s <= stock.sum(axis=1) + 1e-9).all()
    # Same total stock, but the middle sizes are gone.
    broken = np.array([[60, 0, 0, 0, 60.0]])
    assert expected_sales(plan[:1], broken, CURVE)[0] < 0.3 * s[1]


def test_projection_runs_stock_down():
    sales, left = project(np.full((4, 1), 40.0), 100 * CURVE[None], CURVE)
    assert (np.diff(sales[:, 0]) < 0).all()
    assert sales.sum() + left[-1, 0] == pytest.approx(100)


def test_missing_sizes_are_added_back():
    sold = np.array([[10, 25, 0, 22, 13.0]])       # size M was never there
    out = sold == 0
    assert demand_with_all_sizes(sold, out, CURVE)[0] == pytest.approx(100, abs=1)
    assert demand_with_all_sizes(sold, np.zeros_like(out), CURVE)[0] == 70


def test_sizes_sent_add_up_and_fill_the_gaps():
    stock = np.array([[10, 0, 0, 10, 10]])
    q = split_sizes(np.array([60]), stock, CURVE, np.array([30]))
    assert q.sum() == 30 and q[0, 1] > 0 and q[0, 2] > q[0, 1] - 1 and q[0, 0] == 0


def test_season_never_sells_more_than_it_has():
    s = make_season(1)
    r = run_season(s, FULL)
    assert (r["weekly"]["sales"] <= r["weekly"]["stock"]).all()
    # Nothing appears or disappears.
    assert r["sales"] + r["left_in_stores"] + r["left_in_warehouse"] == np.floor(s.warehouse).sum()


def test_plan_engine_uses_only_the_past():
    dates = pd.date_range("2014-01-01", "2016-06-01")
    rng = np.random.default_rng(0)
    chain = pd.Series(rng.uniform(80, 120, len(dates)), dates)
    changed = chain.copy()
    changed[dates >= "2016-01-04"] *= 9
    day = pd.Timestamp("2016-01-04")
    assert PlanEngine(chain).growth(day, 10) == PlanEngine(changed).growth(day, 10) != 1


def test_commands(db_path, tmp_path):
    main(["plan", "--inputs", str(EXAMPLE), "--out", str(tmp_path)])
    assert len(pd.read_csv(tmp_path / "weekly_plan.csv")) == 6
    main(["budget", "--total", "8000", "--weeks", str(EXAMPLE / "budget.csv"), "--out", str(tmp_path)])
    assert pd.read_csv(tmp_path / "weekly_targets.csv")["target"].sum() == pytest.approx(8000, abs=3)
    main(["evaluate-plan", "--db", str(db_path), "--out", str(tmp_path), "--jobs", "2", "--seeds", "1"])
    assert {p.stem for p in tmp_path.glob("week3_*.csv")} == {"week3_" + n for n in (
        "base_weeks", "budget_split", "policies", "season_plans", "season_campaigns", "season_sizes")}
