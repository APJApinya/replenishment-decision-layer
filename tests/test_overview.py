import json

import numpy as np
import pandas as pd
import pytest

from alligator import advice, items, outlook, overview as ov, planning, rules, storage
from rdl.targets import WEEK as STEP

WEEK = storage.EXAMPLE_WEEK
START = pd.Timestamp(WEEK)
BAG, PINK, JEANS, BLACK = "Example bag | Red", "Example tee | Pink", "Example jeans | Blue", "Example tee | Black"


@pytest.fixture(autouse=True)
def own_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("ALLIGATOR_DATA", str(tmp_path))
    return tmp_path


def _load(weeks=14):
    week = storage.settings()["week"]
    campaigns, log = storage.load_campaigns()
    lines, history, prices, typed = storage.load("lines"), storage.load("plan_history"), storage.load("items"), storage.revised("items")
    done = items.add_money(items.with_items(outlook.past(storage.load("weekly_sales"), week), prices))
    actions = items.decisions(typed)
    plan, _ = planning.apply_edits(planning.calculate(lines, campaigns, log, history, week, actions=actions), storage.edits(week))
    factor = outlook.factors(done, lines, campaigns, storage.load("holidays"), week, weeks, storage.revised("factors"), actions)
    ahead = outlook.expected(lines, plan, campaigns, log, history, week, weeks, factor, storage.load("dc_arrivals"), actions, typed)
    return done, items.add_prices(ahead, prices, lines, campaigns, storage.actions(), typed), lines, prices


def _judge():
    done, ahead, lines, prices = _load()
    stock = ov.stock_now(lines, prices, ahead)
    return {i["item"]: i for i in ov.judge(done, ahead, stock, lines, WEEK, storage.load("holidays"))}


def _shop(stock=100, sales=20, target=20, price=1000.0, sold_at=None, cost=400.0, dc=0, due=(), stores=("Shop",), weeks=8, **more):
    """One item of our own, in ordinary weeks without campaigns. `stock`, `sales` and `target` per store."""
    each = lambda x: x if isinstance(x, (list, tuple)) else [x] * len(stores)
    base = storage.load("lines").iloc[:1]
    row = {"style": "Shirt", "color": "White", "campaign_id": pd.NA, "later_campaigns": pd.NA, "sales_before_campaign": np.nan, "sizes_in_stock": 1.0, "target_growth": 0.0,
           "price_factor": 1.0, "buffer_override": 0.0, "full_facing": 0.0, "min_facing": 0.0, "warehouse_units": dc, "on_order": 0.0, **more}
    storage.save("lines", pd.concat([base.assign(store=s, stock_now=float(n), last_week_sales=float(q), **row)
                                     for s, n, q in zip(stores, each(stock), each(sales))], ignore_index=True))
    storage.save("items", pd.DataFrame([{"style": "Shirt", "color": "White", "category": "tops", "full_price": price, "cost": cost}]))
    storage.save("weekly_sales", pd.DataFrame([
        {"week": f"{START - n * STEP:%Y-%m-%d}", "store": s, "style": "Shirt", "color": "White", "sales": q, "plan": t, "received": 0, "stock_end": 50,
         "price": sold_at or price} for n in range(1, weeks + 1) for s, q, t in zip(stores, each(sales), each(target))]))
    storage.save("dc_arrivals", pd.DataFrame([{"week": w, "style": "Shirt", "color": "White", "units": u} for w, u in due],
                                             columns=["week", "style", "color", "units"]))
    return _judge().get("Shirt | White")


# --- Rules ---

def test_every_rule_reaches_the_settings_file_and_goes_back():
    start = rules.defaults()
    for r in rules.RULES.values():
        assert rules.value(r.id) == rules.value(r.id, start)
        new = r.low / r.scale if rules.value(r.id) != r.low / r.scale else r.high / r.scale
        rules.save(r.id, new)
        assert rules.value(r.id) == pytest.approx(new) and r.id in rules.typed()
        rules.save(r.id, None)
        assert rules.value(r.id) == rules.value(r.id, start) and r.id not in rules.typed()
    rules.save("floor", 5)                                    # 500%: kept inside its limits
    assert rules.value("floor") == 0.6
    rules.save("alert", 0.5), rules.save("off_0.2", 2.0), rules.save("slow", 20)
    rules.reset()
    assert rules.config() == start


def test_a_rule_is_the_same_on_every_page():
    rules.save("slow", 20), rules.save("off_0.2", 2.5), rules.save("gp_target", 0.55)
    s = storage.settings()
    assert s["too_much_weeks"] == 20 and s["price_start"] == {"0.2": 2.5} and s["gp_target"] == 0.55
    assert items.price_start()[0.2] == 2.5
    storage.save_settings(too_much_weeks=9)                   # typed on the Weekly Sales Plan page
    assert rules.value("slow") == 9


def test_rules_change_the_plan():
    before = _load()[1]["plan"].sum()
    rules.save("fade", 0.0)
    assert _load()[1]["plan"].sum() <= before
    campaigns, log = storage.load_campaigns()
    plan = lambda: planning.calculate(storage.load("lines"), campaigns, log, storage.load("plan_history"), WEEK)
    old = plan()["buffer"].sum()
    rules.save("cover", 0.5)
    assert plan()["buffer"].sum() < old


def test_a_shops_fee_follows_its_channel():
    assert rules.fees(["Store A", "My Shopee", "TikTok Shop"]) == {"Store A": 0.02, "My Shopee": 0.14, "TikTok Shop": 0.16}
    storage.save_settings(channels={"Store A": "shopee"})
    rules.save("fee_shopee", 0.2)
    assert rules.fees(["Store A"]) == {"Store A": 0.2}


# --- Money per period ---

def test_days_add_up_to_the_weeks():
    done, ahead, *_ = _load()
    days = ov.by_day(done, ahead)
    feb = ov.total(days, "2027-02-01", "2027-02-28")          # exactly four weeks of sales
    mine = done[(done["week"] >= "2027-02-01") & (done["week"] < "2027-03-01")]
    assert feb["sales"] == pytest.approx(mine["value"].sum()) and feb["gp"] == pytest.approx(mine["value"].sum() / 1.07 - mine["cost_value"].sum())
    assert feb["target"] == pytest.approx((mine["target"] * mine["sell_price"]).sum()) and feb["days"] == 28
    assert feb["fees"] == pytest.approx(mine["value"].sum() * 0.02)
    last = done[(done["week"] >= "2026-02-02") & (done["week"] < "2026-03-02")]
    assert feb["last_year"] == pytest.approx(last["value"].sum())
    week = ov.total(days, "2027-03-01", "2027-03-07")
    table = outlook.by_week(done, ahead, ahead, WEEK, WEEK).iloc[0]
    assert week["sales"] == pytest.approx(table["value"]) and week["target"] == pytest.approx(table["target_value"])
    # The months of a year add up to the year.
    months = [ov.total(days, p.first, p.last)["sales"] for p in ov.periods("2027-01-01", "2027-05-31", "M", WEEK)]
    assert sum(months) == pytest.approx(ov.total(days, "2027-01-01", "2027-05-31")["sales"])


def test_missing_weeks_and_targets_are_not_zero():
    done, ahead, *_ = _load()
    days = ov.by_day(done, ahead)
    year = ov.total(days, "2026-01-01", "2026-12-31")
    assert year["days"] < 365 and year["target"] is None and year["last_year"] is None
    assert ov.total(days, "2026-08-01", "2026-08-31")["days"] == 0
    one = (done["week"] == "2027-02-22") & (done["item"] == BAG)
    days = ov.by_day(done.assign(target=done["target"].mask(one)), ahead)
    assert ov.total(days, "2027-02-01", "2027-02-28")["target"] is None


def test_targets_for_gp_and_discount():
    done, ahead, *_ = _load()
    t = ov.total(ov.by_day(done, ahead), "2027-04-05", "2027-04-11")
    assert t["gp_target"] is None and t["gp_share_target"] is None
    rules.save("gp_target", 0.6), rules.save("discount_target", 0.1)
    t = ov.total(ov.by_day(done, ahead), "2027-04-05", "2027-04-11")
    week = ahead[ahead["week"] == "2027-04-05"]
    assert t["target"] == pytest.approx((week["target"] * week["full_price"]).sum() * 0.9) and t["discount_target"] == 0.1
    assert t["gp_target"] == pytest.approx(t["target"] / 1.07 * 0.6)
    assert outlook.by_week(done, ahead, ahead, "2027-04-05", "2027-04-05")["target_value"].iloc[0] == pytest.approx(t["target"])


def test_periods():
    name = lambda at, kind: ov.period_of(at, kind, WEEK).name
    assert [name("2027-02-28", k) for k in "WMQY"] == ["Week of 22 Feb 2027", "Feb 2027", "Q1 2027", "2027"]
    got = ov.periods("2026-12-15", "2027-02-01", "M", WEEK)
    assert [p.name for p in got] == ["Dec 2026", "Jan 2027", "Feb 2027"] and got[0].last == pd.Timestamp("2026-12-31")


# --- Stock ---

def test_stock_counts_the_dc_once():
    done, ahead, lines, prices = _load()
    s = ov.stock_now(lines, prices, ahead)
    assert s.loc[BLACK, "units"] == 150 + 45 + 2000 and s.loc[JEANS, "units"] == 70 + 40 + 20 + 900
    assert list(s.index[s["slow"]]) == [BAG]
    rules.save("slow", 40)
    assert not ov.stock_now(lines, prices, ahead)["slow"].any()


def test_cash_recovered_starts_at_the_first_stock_count():
    storage.save_snapshot(WEEK, {"stock": 1, "slow": 1, "items": []})
    assert not storage.snapshots()                             # the examples never count
    storage.save("lines", storage.load("lines"))
    storage.save_snapshot("2027-02-15", {"stock": 10, "slow": 5, "holding": None, "items": [BAG]})
    storage.save_snapshot("2027-02-08", {"stock": 99, "slow": 99, "holding": None, "items": []})      # back in time: not kept
    assert list(storage.snapshots()) == ["2027-02-15"]
    done = _load()[0]
    sold = done[(done["week"] >= "2027-02-15") & (done["item"] == BAG)]["value"].sum()
    got = ov.recovered(done, storage.snapshots(), "2027-02-28")
    assert got["cash"] == pytest.approx(sold * (1 / 1.07 - 0.02)) and sold > 0


# --- Which items, and the suggestion ---

def test_slow_stock_gets_the_price_with_most_cash_above_the_floor():
    i = _shop(stock=600)
    assert i["side"] == "bad" and i["tags"] == ["Slow-moving"] and i["value"] == 600 * 400 and not i["below"]
    best, allowed = i["choices"][i["pick"]], [c for c in i["choices"] if not c.get("below")]
    assert best["cash"] == max(c["cash"] for c in allowed) and best["value"] < 1000
    x = ov.Item("Shirt | White", pd.DataFrame(), 0, 400, 1000, 0.02, "tops", items.price_effect())
    floor = x.floor_price()
    assert x.margin(floor) >= 0.3 > x.margin(floor - 2)


def test_only_an_item_behind_target_may_go_below_the_floor():
    rules.save("floor", 0.5)
    assert not _shop(stock=600)["below"]
    i = _shop(stock=600, target=40)
    assert i["tags"] == ["Behind target", "Slow-moving"] and i["below"] and i["action"].startswith("Your call")
    assert i["choices"][i["pick"]]["cash"] >= max(c["cash"] for c in i["choices"]) - 1
    rules.save("alert", 0.4)                                   # 50% of target is no alert any more
    assert not _shop(stock=600, target=40)["below"]


def test_empty_sizes_come_before_a_markdown():
    i = _shop(stock=300, target=40, sizes_in_stock=0.7)
    assert i["tags"] == ["Behind target"] and i["pick"] == 0 and "sizes" in i["why"] and i["action"].startswith("Refill")


def test_running_out_orders_only_what_can_still_arrive():
    i = _shop(stock=70)
    assert i["kind"] == "order" and i["short"] == 8 * 20 - 70 and i["choices"][1]["value"] == 90
    rules.save("order", 6)
    i = _shop(stock=70)
    assert i["short"] == 40                                     # the last two of eight weeks
    rules.save("order", 20)
    assert _shop(stock=70)["pick"] == 0
    rules.save("order", 2)
    base, order = (_shop(stock=70)["choices"][n] for n in (0, 1))
    assert order["cash"] - base["cash"] == pytest.approx(90 * (1000 / 1.07 - 20) - 90 * 400) and order["units"] == 160


def test_a_late_delivery_is_asked_for_sooner_before_a_new_order():
    i = _shop(stock=70, due=[("2027-04-19", 500)])
    assert i["kind"] == "early" and "sooner" in i["action"] and i["choices"][1]["cash"] > i["choices"][0]["cash"]


def test_stock_in_the_wrong_store_is_an_opportunity():
    i = _shop(stock=[400, 20], stores=("North", "South"))
    assert i["kind"] == "move" and i["side"] == "good" and "South" in i["why"] and "from North to South" in i["advice"]
    storage.save_settings(one_shop=True)
    i = _judge()["Shirt | White"]
    assert i["kind"] != "move" and "from North" not in i["advice"]


def test_other_opportunities():
    cut = _shop(stock=230, due=[("2027-03-08", 500)])
    assert cut["kind"] == "cut" and cut["value"] == cut["choices"][1]["value"] * 400 and cut["choices"][1]["cash"] > cut["choices"][0]["cash"]
    strong = _shop(stock=190, target=15)
    assert strong["tags"] == ["Strong seller"] and strong["short"] == 12 * 20 - 190
    ahead = _shop(stock=216, target=15, sales=18)
    assert ahead["tags"] == ["Ahead of target"] and ahead["kind"] == "note"
    assert _shop(stock=240) is None                             # on target, enough stock: nothing to decide


def test_price_problems():
    low = _shop(stock=200, cost=700)
    assert low["tags"] == ["Margin below floor"] and low["pick"] == 0 and "full price" in low["advice"]
    _shop(stock=180)
    items.revise("price", {(f"{START + n * STEP:%Y-%m-%d}", "Shirt | White"): 850 for n in range(1, 13)}, WEEK)
    i = _judge()["Shirt | White"]
    assert i["tags"] == ["Room for full price"] and i["choices"][1]["value"] == 1000 and i["choices"][1]["units"] == pytest.approx(160, abs=4)


def test_an_item_without_a_price_still_shows():
    _shop(stock=600)
    storage.save("items", storage.load("items").assign(full_price=np.nan, cost=np.nan))
    i = _judge()["Shirt | White"]
    assert i["value"] is None and "Data page" in i["advice"] and "choices" not in i
    json.dumps(i, allow_nan=False)


def test_the_estimate_is_close_to_the_plan():
    i = _shop(stock=600)
    choice = i["choices"][i["pick"]]

    def sold():
        ahead = _load()[1]
        return ahead.loc[ahead["week"] < START + 8 * STEP, "sales"].sum()
    before = sold()
    ov.decide(WEEK, i, choice, "accepted")
    assert sold() - before == pytest.approx(choice["units"] - i["choices"][0]["units"], abs=8)


# --- Deciding ---

def test_a_decision_goes_into_the_plan_and_back():
    i = _judge()[BAG]
    week = i["weeks"][0]
    items.revise("price", {(week, BAG): 1200}, WEEK)
    choice = i["choices"][i["pick"]]
    ov.decide(WEEK, i, choice, "accepted")
    typed = storage.revised("items")
    assert {typed[w][BAG]["price"] for w in i["weeks"]} == {choice["value"]} and storage.decided(WEEK)[BAG]["choice"] == choice
    items.revise("price", {(i["weeks"][1], BAG): 999}, WEEK)    # changed again afterwards: that one stays
    ov.undo(WEEK, BAG)
    typed = storage.revised("items")
    assert typed == {week: {BAG: {"price": 1200}}, i["weeks"][1]: {BAG: {"price": 999}}} and not storage.decided(WEEK)
    ov.decide(WEEK, i, None, "kept")
    assert storage.revised("items") == typed and storage.decided(WEEK)[BAG]["status"] == "kept"


# --- The pages ---

def _page(name):
    import importlib
    importlib.import_module(f"alligator.modules.{name}").show()


def _open(name):
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_function(_page, args=(name,), default_timeout=30).run()
    assert not at.exception
    return at


def test_overview_accept_and_undo():
    at = _open("overview")
    assert at.title[0].value == "Overview" and not storage.snapshots()
    at.button(key=f"yes_{BAG}").click().run()
    assert not at.exception and storage.revised("items") and any("saved" in x.value for x in at.success)
    at.button(key=f"undo_{BAG}").click().run()
    assert not at.exception and not storage.revised("items")
    at.button(key=f"no_{BAG}").click().run()
    assert not at.exception and storage.decided(WEEK)[BAG]["status"] == "kept"


def test_own_price_and_own_number():
    at = _open("overview")
    for item, new in ((BAG, 900.0), (PINK, 50.0)):
        pick = next(r for r in at.radio if r.key.startswith(f"pick_{item}"))
        pick.set_value(len(pick.options) - 1).run()
        at.number_input(key=f"own_{item}").set_value(new).run()
        at.button(key=f"yes_{item}").click().run()
        assert not at.exception and storage.decided(WEEK)[item]["choice"]["value"] == new


@pytest.mark.parametrize("kind", ["Weekly", "Quarterly", "Yearly"])
def test_every_period_and_both_charts(kind):
    at = _open("overview")
    at.segmented_control(key="ov_chart").set_value("Bar chart").run()
    at.segmented_control(key="ov_kind").set_value(kind).run()
    assert not at.exception
    period = next(s for s in at.selectbox if s.label == "Period")
    period.select_index(len(period.options) - 1).run()
    at.segmented_control(key="ov_chart").set_value("Line chart").run()
    assert not at.exception
    end = next(s for s in at.selectbox if s.label == "To")
    end.select_index(len(end.options) - 1).run()
    assert not at.exception


def test_overview_opens_without_history():
    lines = storage.load("lines")
    storage.save("lines", lines.assign(store="My " + lines["store"]))
    assert not _open("overview").exception and storage.snapshots()


def test_settings_page_saves_and_resets():
    at = _open("settings")
    at.number_input(key="rule_floor_0").set_value(40).run()
    assert not at.exception and rules.value("floor") == 0.4
    at.button(key="back_floor").click().run()
    assert not at.exception and rules.value("floor") == 0.3
    at.number_input(key="rule_gp_target_1").set_value(58).run()
    assert rules.value("gp_target") == 0.58
    at.checkbox[0].check().run()
    assert not at.exception and rules.one_shop()


def test_one_shop_hides_the_allocation_page():
    from streamlit.testing.v1 import AppTest
    run = lambda: AppTest.from_file(str(storage.ROOT / "src/alligator/app.py"), default_timeout=30).run()
    at = run()
    assert not at.exception and at.title[0].value == "Overview" and "allocation" in at.session_state["pages"]
    storage.save_settings(one_shop=True)
    assert "allocation" not in run().session_state["pages"]
