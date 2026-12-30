import numpy as np
import pandas as pd
import pytest

from alligator import advice, items, outlook, planning, receipts, storage
from rdl import price_effect, targets

WEEK = storage.EXAMPLE_WEEK
PINK_A, TEE_A, BAG = "Store A | Example tee | Pink", "Store A | Example tee | Black", "Store A | Example bag | Red"


@pytest.fixture(autouse=True)
def own_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("ALLIGATOR_DATA", str(tmp_path))
    return tmp_path


def _ahead(weeks=9, edits=None, lines=None, growth=None, arrivals=None):
    campaigns, log = storage.load_campaigns()
    lines = storage.load("lines") if lines is None else lines
    history = storage.load("plan_history")
    plan, _ = planning.apply_edits(planning.calculate(lines, campaigns, log, history, WEEK), edits or {})
    ahead = outlook.forecast(lines, plan, campaigns, log, history, WEEK, weeks,
                             targets.growth(_factors()) if growth is None else growth,
                             storage.load("dc_arrivals") if arrivals is None else arrivals)
    return _priced(outlook.add_targets(ahead, {}), lines), plan


def _priced(ahead, lines, typed=None, actions=()):
    return items.add_prices(ahead, storage.load("items"), lines, storage.load_campaigns()[0], list(actions), typed or {})


def _done(weekly=None):
    done = outlook.past(storage.load("weekly_sales") if weekly is None else weekly, WEEK)
    return items.add_money(items.with_items(done, storage.load("items")))


def _factors(weeks=27, sales=None, typed=None):
    done = _done(sales)
    return outlook.factors(done, storage.load("lines"), storage.load_campaigns()[0], storage.load("holidays"),
                           WEEK, weeks, typed or {})


def _line(ahead, key):
    return ahead[ahead["key"] == key].reset_index(drop=True)


def test_stock_adds_up_every_week():
    ahead, _ = _ahead(26)
    assert (ahead["opening"] + ahead["delivered"] - ahead["sales"] == ahead["closing"]).all()
    assert (ahead["closing"] >= 0).all() and (ahead["dc_closing"] >= 0).all()
    assert (ahead["sales"] + ahead["lost"] == ahead["plan"]).all()
    for _, g in ahead.groupby("key"):
        assert (g["opening"].iloc[1:].values == g["closing"].iloc[:-1].values).all()
    lines = storage.load("lines")
    for (s, c), g in ahead.groupby(["style", "color"]):
        mine = lines[(lines["style"] == s) & (lines["color"] == c)]
        start = mine["stock_now"].sum() + mine["on_order"].sum() + mine["warehouse_units"].iloc[0]
        came = g.drop_duplicates("week")["dc_arrivals"].sum()
        end = g[g["week"] == g["week"].max()]
        assert start + came - g["sales"].sum() == end["closing"].sum() + end["dc_closing"].iloc[0]


def test_first_week_is_the_allocation_page_with_its_edits():
    ahead, plan = _ahead(2, {TEE_A: {"ship": 60}})
    first = ahead[ahead["week"] == WEEK].set_index("key")
    plan = plan.set_index("key")
    assert (first["plan"] == plan["plan"]).all()
    assert (first["delivered"] == plan["ship"] + plan["on_order"]).all()
    assert first.loc[TEE_A, "sales"] == 210 and first.loc[TEE_A, "lost"] == 30        # 150 + 60, plan 240


def test_later_weeks_follow_the_campaign_sheet_and_the_targets():
    growth = {"2027-03-15": 0.5}
    bag = _line(_ahead(5, growth=growth)[0], BAG)
    # 90 a week before the campaign. C4 is x10, x5, x2.5, x2 from 22 February.
    assert list(bag["plan"]) == [450, 225, 270, 135, 135]
    # The tee's campaign ends after a week, so only the +20% target stays.
    assert list(_line(_ahead(3, growth=growth)[0], TEE_A)["plan"]) == [240, 120, 180]


def test_running_out_and_arrivals():
    nothing = storage.load("dc_arrivals").head(0)
    done = outlook.past(storage.load("weekly_sales"), WEEK)
    ahead, _ = _ahead(9, arrivals=nothing)
    state = outlook.situation(done, ahead, "2027-02-01", "2027-04-19").set_index("key")
    assert state.loc[PINK_A, "status"] == outlook.RUNNING_OUT
    assert state.loc[PINK_A, "runs_out"] == pd.Timestamp(WEEK)
    assert state.loc[BAG, "status"] == outlook.ENOUGH and state.loc[BAG, "lost"] == 0
    assert _line(ahead, PINK_A)["sales"].iloc[1:].sum() == 0
    # 400 pink reach the DC in the week of 15 March and can sell from 22 March.
    pink = _line(_ahead(9)[0], PINK_A).set_index("week")
    assert pink.loc["2027-03-15", "sales"] == 0 and pink.loc["2027-03-22", "lost"] == 0


def test_low_means_the_dc_is_empty_not_that_the_planner_sent_less():
    done = outlook.past(storage.load("weekly_sales"), WEEK)
    end = pd.Timestamp(WEEK)
    lines = storage.load("lines")
    lines.loc[lines["color"] == "Black", ["stock_now", "warehouse_units"]] = [250, 40]
    state = outlook.situation(done, _ahead(2, lines=lines)[0], WEEK, end).set_index("key")
    assert state.loc[TEE_A, "status"] == outlook.LOW
    sent_less = _ahead(2, {TEE_A: {"ship": 100}})[0]
    assert outlook.situation(done, sent_less, WEEK, end).set_index("key").loc[TEE_A, "status"] == outlook.ENOUGH


def test_weeks_table_matches_the_data():
    weekly = storage.load("weekly_sales")
    done, (ahead, _) = _done(weekly), _ahead(9)
    t = outlook.by_week(done, ahead, ahead, "2027-02-15", "2027-04-19")
    assert len(t) == 10 and list(t["forecast"]) == [False] * 2 + [True] * 8
    lines = storage.load("lines")
    assert t["sales"].iloc[1] == lines["last_week_sales"].sum()
    assert t["closing"].iloc[1] == lines["stock_now"].sum() == t["opening"].iloc[2]
    assert t["last_year"].iloc[0] == weekly.loc[weekly["week"] == "2026-02-16", "sales"].sum()
    first = ahead[ahead["week"] == WEEK]
    assert t["dc_closing"].iloc[2] == first.drop_duplicates(["style", "color"])["dc_closing"].sum()
    # One store: its own sales, but the DC still serves both.
    a = ahead[ahead["key"] == TEE_A]
    one = outlook.by_week(done[done["key"] == TEE_A], a, ahead, WEEK, WEEK)
    both = first[(first["style"] == "Example tee") & (first["color"] == "Black")]
    assert one["sales"].iloc[0] == 240 and one["dc_closing"].iloc[0] == both["dc_closing"].iloc[0]


def test_a_week_without_data_is_empty_not_zero():
    weekly = storage.load("weekly_sales")
    done = _done(weekly[weekly["week"] != "2027-02-15"])
    ahead, _ = _ahead(2)
    t = outlook.by_week(done, ahead, ahead, "2027-02-08", WEEK)
    assert pd.isna(t["sales"].iloc[1])
    nothing = _done(weekly.head(0))
    assert len(outlook.by_week(nothing, ahead, ahead, WEEK, WEEK)) == 1
    assert len(outlook.situation(nothing, ahead, WEEK, WEEK)) == 7


def test_weekly_tables_are_checked_and_examples_stay_with_the_example_lines():
    weekly = storage.load("weekly_sales")
    day_first = weekly.head(2).assign(week="22/2/2027")
    storage.save("weekly_sales", day_first)
    assert set(storage.load("weekly_sales")["week"]) == {"2027-02-22"}
    for change, says in [(dict(sales=None), "check sales"), (dict(stock_end=-1), "check stock_end"),
                         (dict(week="soon"), "can't read the date"), (dict(store="S", color="c", style="s"), "twice")]:
        with pytest.raises(ValueError, match=says):
            storage.save("weekly_sales", day_first.assign(**change))
    lines = storage.load("lines")
    storage.save("lines", lines.assign(stock_now=99))
    assert len(storage.load("dc_arrivals")) == 3                    # still the example items
    storage.save("lines", lines.assign(store="My " + lines["store"]))
    assert storage.load("dc_arrivals").empty
    assert not storage.is_example("dc_arrivals")


def test_grid_escapes_names():
    ahead, _ = _ahead(2)
    t = outlook.by_week(_done(), ahead, ahead, WEEK, WEEK)
    assert "<b>x" not in outlook.grid(t.assign(campaigns="<b>x"))


def _page():
    from alligator.modules import sales_plan
    sales_plan.show()


def _open(panel=None):
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_function(_page, default_timeout=30)
    if panel:
        at.session_state["panel"] = panel
    return at.run()


def _total(at):
    return next(n for n in at.number_input if n.label == "Total target for these weeks")


def test_page_opens_and_the_period_changes_the_situation():
    at = _open()
    assert not at.exception and at.title[0].value == "Weekly Sales Plan"
    assert at.button(key="button_out").label.endswith("**2**")     # products, not store lines
    # Only this week: the jeans still last.
    at.selectbox[1].select_index(0).run()
    at.selectbox[0].select_index(len(at.selectbox[0].options) - 1).run()
    assert not at.exception and at.button(key="button_out").label.endswith("**1**")
    at.button(key="button_out").click().run()
    assert not at.exception and any("Example tee, Pink" in h.value for h in at.subheader)


def test_page_opens_with_other_items_and_no_history():
    lines = storage.load("lines")
    storage.save("lines", lines.assign(store="My " + lines["store"]))
    at = _open()
    assert not at.exception and "no sales for the week before" in at.warning[0].value


# --- Weekly targets ---

def test_product_rows_add_up_to_the_store_rows():
    done, (ahead, _) = outlook.past(storage.load("weekly_sales"), WEEK), _ahead(9)
    views = {name: outlook.situation(done, ahead, WEEK, "2027-04-19", by) for name, by in outlook.VIEWS.items()}
    assert [len(v) for v in views.values()] == [3, 4, 7]
    for field in ("forecast_sales", "lost", "stock_now", "closing", "target", "last_week"):
        assert len({v[field].sum() for v in views.values()}) == 1
    dc = storage.load("lines").drop_duplicates(["style", "color"])["warehouse_units"].sum()
    assert views["Product"]["dc_now"].sum() == views["Product + color"]["dc_now"].sum() == dc
    tee = views["Product"].set_index("style").loc["Example tee"]
    assert tee["status"] == outlook.RUNNING_OUT and tee["short_in"] == "Pink"


def test_songkran_is_measured_from_last_year_and_moves_with_the_calendar():
    f = _factors()
    # Example: +35% the week before Songkran last year, +20% in it.
    assert f.loc["2027-04-05", "holiday"] == pytest.approx(1.35, abs=0.07)
    assert f.loc["2027-04-12", "holiday"] == pytest.approx(1.2, abs=0.07)
    assert "Week before Songkran" in f.loc["2027-04-05", "holidays"]
    assert (f.loc[["2027-03-08", "2027-04-19", "2027-04-26"], "holiday"] == 1).all()
    # The holiday weeks do not leak into the trend.
    assert f["trend"].between(0.95, 1.15).all() and f["trend"].iloc[0] == 1


def test_without_last_year_the_recent_trend_is_used_and_holidays_need_a_number():
    weekly = storage.load("weekly_sales")
    f = _factors(9, weekly[weekly["week"] >= "2026-06-01"])
    assert (f["holiday"] == 1).all() and "no last-year sales" in f.loc["2027-04-12", "holiday_source"]
    assert (f["trend_source"] == "recent weeks").all() and 1 < f["trend"].iloc[-1] < 1.25
    empty = _factors(9, weekly.head(0))
    assert (empty["trend"] == 1).all() and (empty["trend_source"] == "no trend found").all()


def test_typed_factors_win_except_in_the_first_week():
    f = _factors(9, typed={"2027-04-12": {"holiday": 1.5}, "2027-03-15": {"trend": 2.0}, WEEK: {"holiday": 3}})
    assert f.loc["2027-04-12", "holiday"] == 1.5 and f.loc["2027-03-15", "trend"] == 2
    assert f["holiday"].iloc[0] == 1
    level = f["trend"] * f["holiday"]
    normal = _line(_ahead(9, growth=targets.growth(f))[0], BAG).set_index("week")
    grown = normal["normal"] * (1 + normal["growth"])
    pd.testing.assert_series_equal(grown / 90, level, check_names=False, check_freq=False)


def test_a_total_splits_over_the_weeks_and_a_week_can_be_revised():
    ahead, _ = _ahead(8)
    plain = ahead.groupby("week")["target"].sum()
    assert (ahead["target"] == ahead["plan"]).all()
    typed = outlook.split_total({}, ahead, 6000)
    split = outlook.add_targets(ahead, typed)
    assert split["target"].sum() == 6000 and split["typed_target"].all()
    by_week = split.groupby("week")["target"].sum()
    assert (by_week / plain).between(6000 / plain.sum() - 0.01, 6000 / plain.sum() + 0.01).all()
    # A new number for one week and one product leaves everything else alone.
    pink = split[split["color"] == "Pink"]
    again = outlook.add_targets(ahead, outlook.revise(typed, pink, {pd.Timestamp("2027-03-15"): 77}))
    changed = again["target"] != split["target"]
    assert set(again.loc[changed, "color"]) <= {"Pink"} and set(again.loc[changed, "week"]) <= {pd.Timestamp("2027-03-15")}
    assert again.loc[(again["color"] == "Pink") & (again["week"] == "2027-03-15"), "target"].sum() == 77
    back = outlook.add_targets(ahead, outlook.forget(typed, ahead))
    assert (back["target"] == back["plan"]).all()


def test_a_target_changes_the_gap_but_not_demand_or_deliveries():
    ahead, _ = _ahead(8)
    high = outlook.add_targets(ahead, outlook.split_total({}, ahead, 9000))
    assert high[["plan", "sales", "delivered"]].equals(ahead[["plan", "sales", "delivered"]])
    from alligator.modules.sales_plan import verdict
    demand, sales, lost = high["plan"].sum(), high["sales"].sum(), high["lost"].sum()
    text = verdict(9000, demand, sales, lost)
    assert f"{9000 - sales:,.0f} short" in text and f"{lost:,.0f}**" in text and f"{9000 - demand:,.0f}**" in text
    assert "can be reached" in verdict(sales, demand, sales, lost)


def test_stock_you_can_sell_from():
    ahead, _ = _ahead(9)
    lines = storage.load("lines")
    now = lines["stock_now"].sum() + lines["on_order"].sum() + lines.drop_duplicates(
        ["style", "color"])["warehouse_units"].sum()
    assert outlook.stock_available(ahead, WEEK) == now
    assert outlook.stock_available(ahead, "2027-04-19") == now + 400 + 1000       # 600 arrive in the last week


def test_a_later_campaign_lifts_its_own_weeks():
    campaigns, _ = storage.load_campaigns()
    lines = storage.load("lines").assign(later_campaigns=pd.NA)
    lines.loc[lines["style"] == "Example tee", ["campaign_id", "later_campaigns"]] = [pd.NA, "C9, C2"]
    ahead, _ = _ahead(4, lines=lines, growth={})
    tee = _line(ahead, TEE_A)
    assert list(tee["campaign"] > 1) == [False, True, False, False]          # C2 also runs in week 2
    assert tee["normal"].iloc[1:].nunique() == 1                             # and does not change normal sales
    storage.save("lines", lines)
    assert storage.load("lines")["later_campaigns"].iloc[0] == "C9, C2"
    running = outlook.campaigns_by_week(lines[lines["color"] == "Black"], campaigns, tee["week"])
    assert list(running.values()) == ["C2", "C2", "", ""]


def test_the_holiday_list():
    h = storage.load("holidays")
    assert list(h.loc[h["holiday"] == "Songkran", "date"].str[:4].unique()) == ["2025", "2026", "2027"]
    storage.save("holidays", pd.DataFrame({"date": ["14/2/2027"], "holiday": ["Valentine's Day"]}))
    assert list(storage.load("holidays")["date"]) == ["2027-02-14"]
    with pytest.raises(ValueError, match="a holiday needs"):
        storage.save("holidays", pd.DataFrame({"date": ["2027-02-14"], "holiday": [""]}))


def test_targets_on_the_page():
    at = _open("Reach the target")
    before = at.metric[0].value
    _total(at).set_value(6000).run()
    next(b for b in at.button if b.label == "Split over the weeks").click().run()
    assert not at.exception and at.metric[0].value == "6,000" != before
    assert any("short of the target" in m.value for m in at.markdown)
    next(b for b in at.button if b.label == "Use suggestion").click().run()
    assert at.metric[0].value == before and not storage.revised("targets")


# --- Actions to reach the target ---

def _with(actions, weeks=9, week=WEEK, lines=None):
    campaigns, log = storage.load_campaigns()
    lines = storage.load("lines") if lines is None else lines
    history = storage.load("plan_history")
    plan, _ = planning.apply_edits(planning.calculate(lines, campaigns, log, history, week, actions=actions), {})
    ahead = outlook.forecast(lines, plan, campaigns, log, history, week, weeks, {}, storage.load("dc_arrivals"),
                             actions=actions)
    return outlook.add_targets(ahead, {}), plan, campaigns, log


LAYOUT = {"kind": "layout", "name": "Store layout", "keys": [BAG], "start": "2027-03-08", "weeks": 2,
          "impact": 1.0, "facing": 1.5}
CAMPAIGN = {"kind": "campaign", "name": "KOL", "keys": [TEE_A], "start": "2027-03-08", "weeks": 2,
            "impact": 2.0, "fade": 0.5}
NEW = {"kind": "new", "name": "New cap", "start": "2027-03-15", "weeks": 4, "sales": 50, "units": 120}


def test_more_shelf_stock_alone_does_not_sell_more():
    plain, layout = _with([])[0], _with([LAYOUT])[0]
    assert layout["plan"].equals(plain["plan"]) and layout["sales"].equals(plain["sales"])
    a, b = _line(plain, BAG), _line(layout, BAG)
    assert (b["target_stock"] - a["target_stock"]).tolist()[:4] == [0, 20, 20, 0]       # facing 40 -> 60
    assert b["delivered"].iloc[1] == a["delivered"].iloc[1] + 20
    more = _line(_with([{**LAYOUT, "impact": 1.2}])[0], BAG)
    assert more["plan"].iloc[1] == round(a["plan"].iloc[1] * 1.2)


def test_a_campaign_lifts_demand_and_deliveries_but_not_the_target():
    plain, ahead = _line(_with([])[0], TEE_A), _line(_with([CAMPAIGN])[0], TEE_A)
    assert list(ahead["plan"] / plain["plan"])[:4] == [1, 2, 1.5, 1]
    assert ahead["target"].equals(plain["target"]) and ahead["normal"].equals(plain["normal"])
    assert ahead["delivered"].iloc[1] > plain["delivered"].iloc[1]
    others = lambda df: df[df["key"].str.contains("jeans")].reset_index(drop=True)
    pd.testing.assert_frame_equal(others(_with([])[0]), others(_with([CAMPAIGN])[0]))


@pytest.mark.parametrize("before", [float("nan"), 100])
def test_the_allocation_page_carries_the_action_and_takes_it_out_again(before):
    lines = storage.load("lines").assign(campaign_id=pd.NA, sales_before_campaign=before)
    for week, boost, last in [("2027-03-08", 2, 1), ("2027-03-15", 1.5, 2), ("2027-03-22", 1, 1.5)]:
        plan, campaigns, log = _with([CAMPAIGN], 1, week, lines)[1:]
        r = plan.set_index("key", drop=False).loc[TEE_A].to_dict()
        base = 100 / last if pd.isna(before) else 100
        assert r["plan"] == round(base * 1.2 * boost)
        steps = {s["Step"]: s["Result"] for s in planning.explain(r, campaigns, log, week)}
        assert steps["× campaign"] == pytest.approx(r["plan"], abs=0.501)
        assert ("× your action" in steps) == (boost != 1)
        assert next(iter(steps.values())) == 100                         # shown as entered


def test_a_new_item_sells_only_what_was_bought():
    ahead = _with([NEW])[0]
    cap = ahead[ahead["style"] == "New cap"].set_index("week")
    assert list(cap["sales"])[:7] == [0, 0, 50, 50, 20, 0, 0] and cap["lost"].sum() == 80
    assert cap.loc["2027-03-08", "dc_arrivals"] == 120 and cap["target"].sum() == 0
    old = ahead[ahead["style"] != "New cap"]
    assert old["sales"].sum() == _with([])[0]["sales"].sum()
    done = outlook.past(storage.load("weekly_sales"), WEEK)
    row = outlook.situation(done, ahead, WEEK, "2027-04-19", ["style"]).set_index("style").loc["New cap"]
    assert row["status"] == outlook.RUNNING_OUT and row["lost"] == 80
    later = _with([NEW], 3, "2027-03-22")[0]                              # a week after it started
    assert list(later.loc[later["style"] == "New cap", "sales"]) == [50, 20, 0]


def test_the_page_asks_what_to_do_about_a_high_target():
    at = _open("Reach the target")
    assert not any("How will you sell" in m.value for m in at.markdown)
    _total(at).set_value(9000).run()
    button = lambda label: next(b for b in at.button if b.label == label)
    button("Split over the weeks").click().run()
    assert any("How will you sell the extra" in m.value for m in at.markdown)
    made = int(at.metric[1].value.replace(",", ""))
    # The suggested impact comes from similar campaigns.
    button("Add to the plan").click().run()
    assert not at.exception and len(storage.actions()) == 1 and storage.actions()[0]["impact"] > 1
    assert int(at.metric[1].value.replace(",", "")) > made and at.metric[0].value == "9,000"
    button("Remove").click().run()
    assert not at.exception and not storage.actions()
    assert int(at.metric[1].value.replace(",", "")) == made


@pytest.mark.parametrize("kind", ["New items", "Store layout"])
def test_the_other_choices_open(kind):
    at = _open("Reach the target")
    _total(at).set_value(9000).run()
    next(b for b in at.button if b.label == "Split over the weeks").click().run()
    next(x for x in at.get("button_group") if x.label == "What will you do?").set_value(kind).run()
    assert not at.exception
    add = next(b for b in at.button if b.label == "Add to the plan")
    assert add.disabled == (kind == "New items")                          # nothing typed yet
    if kind == "New items":
        at.text_input[0].set_value("Cap <b>x")
        for label, value in [("Extra sales a week, all stores", 100), ("Units you will buy", 900)]:
            next(n for n in at.number_input if n.label == label).set_value(value)
        at.run()
        next(b for b in at.button if b.label == "Add to the plan").click().run()
        assert not at.exception and storage.actions()[0]["units"] == 900


def test_the_pages_work_when_no_line_has_a_campaign():
    lines = storage.load("lines").assign(campaign_id=pd.NA)
    storage.save("lines", lines)
    plan = _with([], 3, lines=storage.load("lines"))[1]
    assert (plan["uplift_source"] == "").all() and (plan["campaign_uplift"] == 1).all()
    assert not _open().exception
    from streamlit.testing.v1 import AppTest
    app = AppTest.from_file(str(storage.ROOT / "src/alligator/app.py"), default_timeout=30).run()
    assert not app.exception


# --- Item by item: price, factor, stock target ---

TEE_BLACK, JEANS, BAG_RED = "Example tee | Black", "Example jeans | Blue", "Example bag | Red"


def _items(typed, weeks=9, lines=None):
    """The page's own steps, with what the user typed per item."""
    campaigns, log = storage.load_campaigns()
    lines, history = storage.load("lines") if lines is None else lines, storage.load("plan_history")
    actions = items.decisions(typed)
    plan, _ = planning.apply_edits(planning.calculate(lines, campaigns, log, history, WEEK, actions=actions), {})
    ahead = outlook.forecast(lines, plan, campaigns, log, history, WEEK, weeks, {}, storage.load("dc_arrivals"),
                             actions=actions, stock_targets=items.stock_targets(typed))
    return _priced(outlook.add_targets(ahead, {}), lines, typed), plan


def test_the_price_follows_the_campaign_until_it_is_typed():
    ahead, _ = _items({"2027-03-08": {BAG_RED: {"price": 1000}}})
    bag = _line(ahead, BAG)
    # C4 is 30% off until 21 March. The tee's C1 is 10% off for the first week only.
    assert bag["sell_price"].tolist()[:4] == pytest.approx([903, 1000, 903, 1290])
    assert _line(ahead, TEE_A)["sell_price"].tolist()[:2] == pytest.approx([351, 390])


def test_a_typed_discount_changes_money_and_raises_sales():
    plain, _ = _items({})
    typed = {"2027-03-22": {TEE_BLACK: {"price": 195}}}
    cheap, _ = _items(typed)
    lift = items.price_effect().lift(0.5, "tops")
    a, b = _line(plain, TEE_A), _line(cheap, TEE_A)
    assert lift > 1.5 and b["plan"].iloc[3] == round(a["plan"].iloc[3] * lift, 0)
    assert b["plan"].drop(3).equals(a["plan"].drop(3)) and b["target"].equals(a["target"])
    t = outlook.by_week(_done(), cheap[cheap["item"] == TEE_BLACK], cheap, "2027-03-15", "2027-03-22")
    assert t["discount"].tolist() == pytest.approx([0, 0.5])
    assert t["gp"].tolist() == pytest.approx([1 - 145 * 1.07 / 390, 1 - 145 * 1.07 / 195])
    assert t["value"].iloc[1] == t["sales"].iloc[1] * 195
    # The user's own factor replaces it.
    typed["2027-03-22"][TEE_BLACK]["factor"] = 1.0
    assert _items(typed)[0]["plan"].equals(plain["plan"])


def test_the_total_margin_is_weighted_by_what_sells():
    ahead, _ = _items({})
    t = outlook.by_week(_done(), ahead, ahead, "2027-02-22", WEEK)
    first = ahead[ahead["week"] == WEEK]
    value, cost = (first["sales"] * first["sell_price"]).sum(), (first["sales"] * first["cost"]).sum()
    assert t["gp"].iloc[1] == pytest.approx(1 - 1.07 * cost / value)
    t["campaigns"] = ""
    each = outlook.by_item(_done(), ahead, ahead, "2027-02-22", WEEK)
    assert len(each) == 4 and sum(x["value"].iloc[0] for x in each.values()) == pytest.approx(t["value"].iloc[0])
    assert each["Example bag, Red"]["discount"].iloc[0] == pytest.approx(0.3)        # last week, from the sales table
    assert "Example bag, Red" in outlook.grid(t, each) and b"Example bag, Red" in outlook.csv(t, each)


def test_an_item_without_a_price_is_left_out_of_the_margin():
    storage.save("items", storage.load("items").query("style != 'Example bag'"))
    ahead, _ = _items({})
    t = outlook.by_week(_done(), ahead, ahead, WEEK, WEEK)
    known = ahead[(ahead["week"] == WEEK) & (ahead["item"] != BAG_RED)]
    assert t["value"].iloc[0] == pytest.approx((known["sales"] * known["sell_price"]).sum())
    at = _open()
    assert not at.exception and any("No full price for Example bag Red" in w.value for w in at.warning)
    # A price without a cost: the cost is estimated, and the page says so.
    prices = storage.load("items")
    storage.save("items", prices.assign(cost=prices["cost"].where(prices["style"] != "Example jeans")))
    jeans = _items({})[0].query("style == 'Example jeans'")
    assert (jeans["cost_value"] == jeans["sales"] * 990 * 0.375).all()
    assert any("Estimated cost, 37.5% of full price, for Example jeans Blue" in w.value for w in _open().caption)


def test_a_sales_factor_moves_one_item_in_one_week():
    plain, first = _items({})
    ahead, plan = _items({WEEK: {JEANS: {"factor": 1.5}}, "2027-03-15": {TEE_BLACK: {"factor": 0.5}}})
    ratio = (ahead["plan"] / plain["plan"]).round(2)
    moved = ahead.loc[ratio != 1, ["week", "item"]].drop_duplicates()
    assert set(zip(moved["week"].astype(str).str[:10], moved["item"])) == {(WEEK, JEANS), ("2027-03-15", TEE_BLACK)}
    jeans = plan["style"] == "Example jeans"                      # and the Allocation page ships for it
    assert (plan.loc[jeans, "plan"] > first.loc[jeans, "plan"]).all()
    assert ahead["target"].equals(plain["target"])


def test_a_stock_target_is_what_the_dc_ships_up_to():
    plain, _ = _items({})
    ahead, _ = _items({"2027-03-15": {BAG_RED: {"stock": 500}, TEE_BLACK: {"stock": 333}}})
    bag = _line(ahead, BAG)
    assert bag["target_stock"].iloc[2] == 500 == bag["opening"].iloc[2] + bag["delivered"].iloc[2]
    tee = ahead[(ahead["item"] == TEE_BLACK) & (ahead["week"] == "2027-03-15")]
    assert tee["target_stock"].sum() == 333 and (tee["target_stock"] > 0).all()
    # The DC still limits it, and nothing goes below zero.
    much, _ = _items({"2027-03-15": {JEANS: {"stock": 5000}}})
    assert (much["dc_closing"] >= 0).all()
    assert (much["opening"] + much["delivered"] - much["sales"] == much["closing"]).all()
    assert plain[plain["week"] < "2027-03-15"].equals(ahead[ahead["week"] < "2027-03-15"])


def test_this_weeks_stock_target_becomes_an_allocation_edit():
    items.revise("stock", {(WEEK, TEE_BLACK): 700, ("2027-03-08", TEE_BLACK): 400}, WEEK)
    _, plan = _items({})
    items.claim_stock(WEEK, plan)
    edits = storage.edits(WEEK)
    assert sum(e["target"] for e in edits.values()) == 700 and len(edits) == 2
    assert storage.revised("items") == {"2027-03-08": {TEE_BLACK: {"stock": 400}}}
    items.revise("stock", {(WEEK, TEE_BLACK): None}, WEEK)
    assert not storage.edits(WEEK)


def test_a_discount_does_not_count_twice_on_a_campaign():
    # Store B's jeans are on C2 in the first two weeks, store A's are not any more.
    typed = {"2027-03-08": {JEANS: {"price": 693}}, WEEK: {BAG_RED: {"price": 645}}}
    found = items.price_factors(typed)
    assert found[("2027-03-08", JEANS)][1] == ["Store A | Example jeans | Blue"] and (WEEK, BAG_RED) not in found


def test_a_discount_last_week_is_not_a_normal_week():
    weekly = storage.load("weekly_sales")
    storage.save("lines", storage.load("lines").assign(campaign_id=pd.NA))
    last = (weekly["week"] == "2027-02-22") & (weekly["style"] == "Example tee") & (weekly["color"] == "Black")
    weekly.loc[last, "price"] = 312
    storage.save("weekly_sales", weekly)
    plan = _items({}, 1, storage.load("lines"))[1].set_index("key")
    lift = items.price_effect().lift(0.2, "tops")
    assert plan.loc[TEE_A, "last_boost"] == pytest.approx(lift)
    assert plan.loc[TEE_A, "plan"] == round(100 / lift * 1.2)


def test_a_campaign_on_the_wrong_category_is_named():
    lines, campaigns = storage.load("lines"), storage.load_campaigns()[0]
    assert not items.wrong_category(lines, storage.load("items"), campaigns)
    lines["campaign_id"] = "C4"
    assert len(items.wrong_category(lines, storage.load("items"), campaigns)) == 3


def test_items_and_old_sales_files_are_checked():
    prices = storage.load("items")
    for change, says in [(dict(full_price=-1), "check full_price"), (dict(cost="x"), "check cost"),
                         (dict(style="a", color="b"), "twice"), (dict(color=""), "color is empty")]:
        with pytest.raises(ValueError, match=says):
            storage.save("items", prices.assign(**change))
    storage.save("weekly_sales", storage.load("weekly_sales").drop(columns="price"))
    assert storage.load("weekly_sales")["price"].isna().all() and not _open().exception


@pytest.mark.parametrize("field", ["Campaign ×", "Sales factor ×", "Stock target", "Sales target"])
def test_every_item_table_opens(field):
    at = _open("Change many cells")
    next(x for x in at.get("button_group") if x.label == "Type here to change").set_value(field).run()
    assert not at.exception


def test_a_campaign_action_can_cover_one_category():
    at = _open("Reach the target")
    _total(at).set_value(9000).run()
    next(b for b in at.button if b.label == "Split over the weeks").click().run()
    next(m for m in at.multiselect if m.label == "Product categories it covers").set_value(["bottoms"]).run()
    next(b for b in at.button if b.label == "Add to the plan").click().run()
    assert not at.exception and storage.actions()[0]["label"] == "bottoms"
    assert all("jeans" in k for k in storage.actions()[0]["keys"])


# --- What a discount does ---

def _history(discounts, base=100, category="tops"):
    """20 weeks of one item. discounts: {week number: (discount, sales)}."""
    weeks = pd.date_range("2026-06-01", periods=20, freq="7D")
    return pd.DataFrame([{"item": "x", "category": category, "week": w, "full_price": 100.0, "stock_end": 50,
                          "sell_price": 100.0 * (1 - discounts.get(n, (0, 0))[0]),
                          "sales": discounts[n][1] if n in discounts else base} for n, w in enumerate(weeks)])


def _learn(history, **kw):
    log = storage.load_campaigns()[1]
    return price_effect.learn([price_effect.discount_weeks(history, **kw)], log.head(0), {})


def _own_data(since="2026-01-01"):
    """The example weekly sales and campaigns as if they were the user's own."""
    storage.save("weekly_sales", storage.load("weekly_sales"))
    storage.save_settings(learn_from=since)


def test_the_effect_starts_at_the_users_levels_and_follows_the_discount():
    e = items.price_effect()
    assert e.seen.empty                             # invented examples teach nothing
    assert [e.lift(d, "tops") for d in (0.04, 0.1, 0.2, 0.35, 0.5)] == pytest.approx([1, 1.25, 1.5, 2.25, 3])
    assert e.lift(0.6, "tops") > 3 and e.lift(0.9, "tops") == e.lift(0.8, "tops")
    storage.save_settings(price_start={"0.2": 1.8})
    assert items.price_effect().lift(0.2, "tops") == 1.8


def test_a_product_can_react_more_or_less_than_the_rest():
    storage.save_revised("product_effect", {"Example tee": {"0.2": 2.0}, "Example jeans": {"0.2": 1.25}})
    typed = {"2027-04-05": {TEE_BLACK: {"price": 312}, JEANS: {"price": 792}, BAG_RED: {"price": 1032}}}
    got = {i: x for (_, i), (x, _) in items.price_factors(typed).items()}
    assert got == pytest.approx({TEE_BLACK: 2, JEANS: 1.25, BAG_RED: 1.5})
    t = items.product_effects(["Example tee", "Example jeans", "Example bag"])
    assert t[0.5].tolist() == pytest.approx([4, 2.5, 3]) and t.loc["Example jeans", 0.1] == pytest.approx(1.25 / 1.2)
    # The expected sales follow, and a factor for one week still comes first.
    plain, own = _items({})[0], _items(typed)[0]
    assert _line(own, TEE_A)["plan"].iloc[5] == pytest.approx(2 * _line(plain, TEE_A)["plan"].iloc[5], abs=1)
    typed["2027-04-05"][TEE_BLACK]["factor"] = 1.1
    assert ("2027-04-05", TEE_BLACK) not in items.price_factors(typed)
    # Two typed levels hold, and the overall numbers can move without moving them.
    storage.save_revised("product_effect", {"Example tee": {"0.2": 2.0, "0.5": 2.4}})
    storage.save_settings(price_start={"0.2": 1.8})
    t = items.product_effects(["Example tee"]).iloc[0]
    assert t[0.2] == pytest.approx(2) and t[0.5] == pytest.approx(2.4) and 2 < t[0.3] < 2.4
    assert items.product_lift(items.price_effect(), TEE_BLACK, 0.03, "tops") == 1
    at = _open("What a discount does")
    assert not at.exception


def test_own_results_move_the_effect():
    one = _learn(_history({5: (0.2, 120)}))
    many = _learn(_history({n: (0.2, 120) for n in (2, 5, 8, 11, 14, 17)}))
    assert 1.5 > one.lift(0.2, "tops") > many.lift(0.2, "tops") == pytest.approx((1.5 + 1.2) / 2)
    # What 20% off did says a little about 30% off, and nothing about 50% off.
    assert many.lift(0.3, "tops") == pytest.approx(2 * 0.9) and many.lift(0.5, "tops") == 3


def test_a_deeper_discount_never_sells_less():
    _own_data()
    e = items.price_effect()
    assert len(e.seen) == 4
    for c in ("tops", "bottoms", "accessories", "new"):
        lifts = [e.lift(d, c) for d in np.unique(e.seen["discount"].round(2))]
        assert lifts == sorted(lifts) and e.lift(0.08, c) <= lifts[0] and e.lift(0.7, c) >= lifts[-1]


def test_sales_before_the_start_are_only_for_comparison():
    _own_data(since="2027-01-15")
    now, old = items.price_effect(), items.price_effect(before=True)
    assert len(now.seen) == 2 and len(old.seen) == 2 and old.seen["week"].max() < pd.Timestamp("2027-01-15")
    # Without a date it is the plan week or today, whichever is first, and it stays there.
    storage.save_settings(learn_from="", week="2026-01-05")
    assert storage.learn_from() == pd.Timestamp("2026-01-05")
    storage.save_settings(week=WEEK)
    assert storage.learn_from() == pd.Timestamp("2026-01-05")


def test_another_category_counts_less():
    e = _learn(_history({n: (0.2, 120) for n in (2, 5, 8, 11)}))
    assert e.lift(0.2, "tops") < e.lift(0.2, "bottoms") < 1.5


def test_sold_out_and_skipped_weeks_teach_nothing():
    h = _history({5: (0.2, 110), 8: (0.2, 500)})
    h.loc[5, "stock_end"] = 0
    assert _learn(h, skip={("x", h["week"][8])}).seen.empty


def test_a_new_week_of_sales_updates_what_the_engine_knows():
    _own_data()
    before = items.price_effect()
    assert before.seen["source"].value_counts().to_dict() == {"sales history": 4}
    weekly = storage.load("weekly_sales")
    mine = (weekly["week"] == "2027-02-15") & (weekly["style"] == "Example tee") & (weekly["color"] == "Black")
    weekly.loc[mine, "price"], weekly.loc[mine, "sales"] = 312, weekly.loc[mine, "sales"] * 4
    storage.save("weekly_sales", weekly)
    after = items.price_effect()
    assert len(after.seen) == len(before.seen) + 1 and after.lift(0.2, "tops") > before.lift(0.2, "tops")
    o = after.overview()
    assert o["weeks"].sum() == len(after.seen) and all(x >= 0 for x in after.miss())


def test_the_page_shows_the_effect_of_a_typed_discount():
    items.revise("price", {("2027-04-05", TEE_BLACK): 300}, WEEK)
    at = _open("What a discount does")
    assert not at.exception and any("Your discounts raise expected sales: Example tee Black 5 Apr" in x.value for x in at.info)
    assert any(c.value.startswith("0 of your own discounts") for c in at.caption)


def test_small_sellers_count_less_and_tiny_ones_not():
    deal = {n: (0.2, 5) for n in (2, 5, 8, 11)}
    assert _learn(_history(deal, base=2)).seen.empty
    small = _learn(_history(deal, base=5)).lift(0.2, "tops")
    big = _learn(_history({n: (0.2, 100) for n in deal}, base=100)).lift(0.2, "tops")
    assert big < small < 1.5


# --- Past sales from the shop system ---

def _receipts(rows):
    """rows: day, receipt, item, color, class, qty, base price, paid."""
    names = ["Date", "Internal reference", "Item description", "Color", "Class", "Qty", "Base price", "Tax incl. total"]
    df = pd.DataFrame(rows, columns=names)
    return df.assign(**{"Store": "S1", "Item Code": df["Item description"], "Receipt canceled": "-",
                        "Line discount type": None, "Customer": "SECRET", "Last name": "SECRET"})


def _deals():
    """40 weeks of a tee at 10 a week, and 30 a week when it is 50% off."""
    rows = []
    for n, w in enumerate(pd.date_range("2026-01-05", periods=30, freq="7D")):
        off = n in (20, 27)
        rows += [[w + pd.Timedelta(days=d % 7), f"R{n}-{d}", "TEE - RED", "RED", "10 T.SHIRT", 1, 1000, 500 if off else 1000]
                 for d in range(30 if off else 10)]
    return _receipts(rows)


def test_receipts_teach_the_engine_and_leave_customers_out(tmp_path):
    path = tmp_path / "sales.xlsx"
    pytest.importorskip("openpyxl")
    _deals().to_excel(path, index=False)
    raw = receipts.read(path, path.name)
    assert "SECRET" not in raw.to_string()
    receipts.add(receipts.tidy(raw))
    # The invented examples no longer count.
    storage.save_settings(learn_from="2026-01-01")
    e = items.price_effect()
    assert set(e.seen["source"]) == {"past sales"} and len(e.seen) == 2
    assert e.seen["lift"].tolist() == pytest.approx([3, 3]) and set(e.seen["category"]) == {"tops"}
    assert e.lift(0.5, "tops") == pytest.approx(3)
    at = _open("What a discount does")
    assert not at.exception and any(x.value.startswith("2 of your own discounts") for x in at.caption)


def test_what_is_not_a_sale_is_left_out():
    day = pd.Timestamp("2026-05-05")
    raw = _receipts([[day, "A", "SHOPPING BAG", "", "BAG", 1, 10, 10], [day, "B", "TEE", "", "TEE", -1, 100, -100],
                     [day, "C", "STAFF TEE", "", "TEE", 1, 100, 50], [day, "D", "WATER GUN", "", "TOY", 1, 90, 0],
                     [day, "E", "TEE", "", "TEE", 1, 100, 100], [day, "E", "TEE", "", "TEE", 1, 100, 0],
                     [day, "F", "TEE", "", "TEE", 1, 100, 90], [day, "G", "VOID TEE", "", "TEE", 1, 100, 100]])
    raw.loc[2, "Line discount type"], raw.loc[7, "Receipt canceled"] = "Staff Discount 50%", "X"
    lines = pd.DataFrame({k: raw.get(names[0], "") for k, names in receipts.COLUMNS.items()})
    lines["receipt"], lines["brand"] = raw["Internal reference"], ""
    out = receipts.tidy(lines).sort_values("discount")
    # Buy 1 get 1 free is 2 units at 50% off.
    assert out[["item", "units", "discount"]].values.tolist() == [["TEE", 1, 0.1], ["TEE", 2, 0.5]]


def test_a_new_file_replaces_the_same_days():
    day = lambda n, u: pd.DataFrame([[pd.Timestamp("2026-05-01") + pd.Timedelta(days=n), "S1", "TEE", "tops", u, 0.0, 100.0]],
                                    columns=receipts.KEPT)
    receipts.add(pd.concat([day(0, 5), day(1, 5)]))
    receipts.add(pd.concat([day(1, 7), day(2, 7)]))
    assert receipts.load()["units"].tolist() == [5, 7, 7]


def test_the_item_master_fills_only_what_is_empty(tmp_path):
    pytest.importorskip("openpyxl")
    path = tmp_path / "master.xlsx"
    rows = [[None] * 7, ["Brand", "SKU", "Product Name", "Class", "Color", "RTP (THB)", "Cost"],
            ["X", "J1", "example JEANS", "02.JEANS", "Blue", 1090, 300], ["X", "T1", "Example tee", "TEE", "Pink", 500, 0]]
    pd.DataFrame(rows).to_excel(path, index=False, header=False)
    receipts.save_master(receipts.read_master(path))
    storage.save("items", storage.load("items").query("style != 'Example jeans' and color != 'Pink'"))
    new, found = receipts.fill_items(storage.load("items"), storage.load("lines"), receipts.load_master())
    new = new.set_index(["style", "color"])
    assert found == 2 and new.loc[("Example jeans", "Blue"), ["category", "full_price", "cost"]].tolist() == ["bottoms", 1090, 300]
    assert new.loc[("Example tee", "Pink"), "full_price"] == 500 and pd.isna(new.loc[("Example tee", "Pink"), "cost"])
    assert new.loc[("Example tee", "Black"), "cost"] == 145
    storage.save("items", new.reset_index())


# --- Typing in the grid ---

def test_a_typed_campaign_impact_replaces_the_sheets_for_that_week():
    plain, first = _items({})
    own, plan = _items({WEEK: {TEE_BLACK: {"campaign": 3}}, "2027-03-15": {JEANS: {"campaign": 2}}})
    a, b = _line(plain, TEE_A), _line(own, TEE_A)
    assert a["campaign"].iloc[0] == 2 and b["campaign"].iloc[0] == 3 and b["plan"].iloc[0] == a["plan"].iloc[0] * 1.5
    assert b["campaign"].iloc[1:].equals(a["campaign"].iloc[1:])
    # It is part of the suggested target, and the Allocation page ships for it.
    assert (b["target"].iloc[0] == b["plan"].iloc[0]) and (b["target_stock"].iloc[0] > a["target_stock"].iloc[0])
    line = plan[plan["key"] == TEE_A].iloc[0].to_dict()
    steps = planning.explain(line, *storage.load_campaigns(), WEEK)
    assert any("Your own number" in x["Where it comes from"] for x in steps)
    t = items.matrix(own[own["color"] != "New item"], "campaign", {"2027-03-15": {JEANS: {"campaign": 2}}})
    assert t.loc[JEANS, pd.Timestamp("2027-03-15")] == 2 and t.loc[TEE_BLACK, pd.Timestamp(WEEK)] == 3
    # The campaign holds its discount, so a price that week does not add to it.
    typed = {"2027-03-22": {JEANS: {"campaign": 2, "price": 500}}}
    assert not items.price_factors(typed)


def test_last_weeks_typed_campaign_is_taken_out_of_the_base():
    storage.save("lines", storage.load("lines").assign(campaign_id=pd.NA))
    lines = storage.load("lines")
    plan = _items({"2027-02-22": {TEE_BLACK: {"campaign": 2}}}, 1, lines)[1].set_index("key")
    assert plan.loc[TEE_A, "plan"] == 60 and plan.loc[TEE_A, "normal"] == 50
    assert np.isfinite(_items({"2027-02-22": {TEE_BLACK: {"campaign": 0, "factor": 0}}}, 1, lines)[1]["plan"]).all()


def _grid_parts(typed, store=None):
    from alligator.modules import sales_plan
    ahead, _ = _items(typed)
    coming = ahead if store is None else ahead[ahead["store"] == store]
    kinds = list(coming["item"].unique())
    return sales_plan, coming, ahead, kinds, sales_plan.editable(coming, ahead, typed, kinds)


def test_the_grid_marks_what_can_be_typed():
    typed = {"2027-03-15": {TEE_BLACK: {"price": 312}}}
    _, coming, ahead, kinds, edit = _grid_parts(typed)
    each = outlook.by_item(_done(), ahead, ahead, "2027-02-22", "2027-03-15")
    page = outlook.grid(outlook.by_week(_done(), ahead, ahead, "2027-02-22", "2027-03-15"), each, edit)
    n = kinds.index(TEE_BLACK)
    for f in ("price", "discount", "campaign", "factor", "stock", "target"):
        assert f'data-k="{f}|{n}|2027-03-15"' in page and f'data-k="{f}|{n}|2027-02-22"' not in page
    assert f'data-k="price|{n}|2027-03-15" data-v="312" ' in page and f'data-k="discount|{n}|2027-03-15" data-v="20" ' in page
    assert f'data-k="factor|{n}|2027-03-15" data-v="1.5" ' in page
    assert f'data-k="level|{n}|0.2" data-v="1.5" ' in page
    mine = edit["Example tee, Black"]["yours"]
    assert mine == {("price", pd.Timestamp("2027-03-15")), ("discount", pd.Timestamp("2027-03-15"))}
    # A stock target is for all stores, so not while only one is shown.
    shown = _grid_parts({}, "Store A")[4]
    assert "stock" not in shown["Example tee, Black"]["cells"] and "stock" in shown["Example bag, Red"]["cells"]


def test_changes_in_the_grid_are_saved():
    page, coming, ahead, kinds, _ = _grid_parts({})
    n, w = kinds.index(JEANS), "2027-04-05"
    send = lambda *cells: page.grid_changed([{"id": i, "key": k, "value": v} for i, (k, v) in enumerate(cells)],
                                            kinds, coming, ahead, WEEK)
    send((f"discount|{n}|{w}", 20), (f"campaign|{n}|{w}", 1.4), (f"factor|{n}|{w}", 1.1), (f"stock|{n}|{w}", 300.4),
         (f"target|{n}|{w}", 250), (f"level|{n}|0.2", 2))
    assert storage.revised("items") == {w: {JEANS: {"price": 792.0, "campaign": 1.4, "factor": 1.1, "stock": 300}}}
    assert sum(storage.revised("targets")[w].values()) == 250
    assert storage.revised("product_effect") == {"Example jeans": {"0.2": 2.0}}
    assert not _open().exception
    send(*[(f"{f}|{n}|{w}", None) for f in ("discount", "campaign", "factor", "stock", "target")], (f"level|{n}|0.2", None))
    assert not storage.revised("items").get(w) and not storage.revised("targets").get(w)
    assert not storage.revised("product_effect")


# --- What a manager sees first ---

END = pd.Timestamp("2027-04-19")


def _problems(typed=None, ahead=None, weeks=12):
    ahead = _items(typed or {})[0] if ahead is None else ahead
    return {(p["kind"], p["item"]): p for p in advice.problems(ahead, END, weeks)}


def test_the_biggest_problem_in_baht_comes_first():
    ahead = _items({})[0]
    found = advice.problems(ahead, END, 12)
    assert [p["value"] for p in found] == sorted((p["value"] for p in found), reverse=True)
    pink = _problems()[("out", "Example tee | Pink")]
    mine = ahead[(ahead["color"] == "Pink") & (ahead["week"] <= END)]
    assert pink["units"] == mine["lost"].sum() and pink["value"] == (mine["lost"] * mine["sell_price"]).sum()
    assert "eorder" in pink["action"]
    # Without a price it still shows, last.
    found = advice.problems(ahead.assign(sell_price=np.nan, full_price=np.nan, cost=np.nan, value=np.nan, cost_value=np.nan), END, 12)
    assert len(found) >= 2 and all(pd.isna(p["value"]) for p in found) and not any(p.get("markdown") for p in found)


def test_too_much_stock_is_what_is_left_after_the_weeks_allowed():
    ahead = _items({})[0]
    over = advice.too_much(ahead, END, 12, ["style", "color"])
    last = ahead[(ahead["week"] == END) & (ahead["style"] == "Example bag")]
    left = last["closing"].sum() + last["dc_closing"].iloc[0]
    need = advice.weekly_need(ahead, END, ["style", "color"])[("Example bag", "Red")]
    assert over[("Example bag", "Red")] == round(left - 12 * need) > 0 == over[("Example tee", "Pink")]
    assert advice.too_much(ahead, END, 52, ["style", "color"]).sum() == 0
    # The same item in the stock situation, also when only some stores are shown.
    state = outlook.situation(_done(), ahead, WEEK, END, ["style", "color"], ahead, 12).set_index("key")
    assert state.loc[BAG_RED, "status"] == outlook.TOO_MUCH and state.loc[BAG_RED, "too_much"] == over[("Example bag", "Red")]


def test_the_suggested_markdown_does_what_it_says():
    p = _problems()[("over", BAG_RED)]
    m = p["markdown"]
    assert m["units"] >= p["units"] and m["price"] == round(1290 * (1 - m["discount"]))
    typed = {f"{w:%Y-%m-%d}": {BAG_RED: {"price": m["price"]}} for w in m["weeks"]}
    before, after = advice.totals(_items({})[0], END), advice.totals(_items(typed)[0], END)
    assert after["Units sold"] - before["Units sold"] == pytest.approx(m["units"], abs=10)
    assert after["Gross profit"] - before["Gross profit"] == pytest.approx(m["profit"], abs=3000)
    assert ("over", BAG_RED) not in _problems(typed)


def test_missing_units_come_from_other_stores_before_a_new_order():
    lines = storage.load("lines")
    jeans = lines["style"] == "Example jeans"
    lines.loc[jeans, ["stock_now", "warehouse_units", "on_order"]] = [[5000.0, 0.0, 0.0], [10.0, 0.0, 0.0]]
    storage.save("lines", lines)
    p = _problems(ahead=_items({}, lines=lines)[0])[("out", JEANS)]
    assert "from Store A to Store B" in p["action"] and "rder" not in p["action"]


def test_a_price_below_cost_and_a_high_target_are_problems():
    found = _problems({"2027-04-05": {TEE_BLACK: {"price": 100}}})
    assert found[("loss", TEE_BLACK)]["value"] > 0
    ahead = _items({})[0]
    high = _problems(ahead=ahead.assign(target=ahead["plan"] * 2))
    assert ("target", None) in high and ("target", None) not in _problems()


def test_the_money_compares_with_target_and_last_year():
    def money(ahead, gp=None, weekly=None):
        return advice.money(outlook.by_week(_done(weekly), ahead, ahead, WEEK, END), gp)
    ahead = _items({})[0]
    m = money(ahead, 0.58)
    assert m["GP %"][1] == 0.58 and m["Gross profit"][1] == pytest.approx(m["Sales value"][1] / 1.07 * 0.58)
    assert m["Units"][2] > 0 and m["Sales value"][2] > 0 and money(ahead)["Gross profit"][1] is None
    # A price cut does not lower the goal in baht, and last year needs a price in every week.
    cut = _items({"2027-04-05": {TEE_BLACK: {"price": 200}}})[0]
    assert money(cut)["Sales value"][1] == m["Sales value"][1]
    assert money(ahead, weekly=storage.load("weekly_sales").assign(price=np.nan))["Sales value"][2] is None


def test_try_a_markdown_then_undo_it():
    at = _open()
    assert not at.exception and not [b for b in at.button if b.key == "undo"]
    next(b for b in at.button if b.label.startswith("Try ")).click().run()
    assert not at.exception and any("Example bag, Red: selling price" in m.value for m in at.markdown)
    assert storage.revised("items")
    at.button(key="undo").click().run()
    assert not at.exception and not storage.revised("items") and not [b for b in at.button if b.key == "undo"]
    # Another period is not a change of the plan.
    at.selectbox[1].select_index(3).run()
    assert not at.exception and not [b for b in at.button if b.key == "undo"]


def test_the_total_rows_can_be_typed_in():
    page, coming, ahead, kinds, _ = _grid_parts({})
    send = lambda *cells: page.grid_changed([{"id": i, "key": k, "value": v} for i, (k, v) in enumerate(cells)],
                                            kinds, coming, ahead, WEEK)
    send(("target|all|2027-03-15", 900), ("trend|all|2027-03-15", 1.3), ("holiday|all|2027-04-12", 1.6))
    assert sum(storage.revised("targets")["2027-03-15"].values()) == 900
    assert storage.revised("factors") == {"2027-03-15": {"trend": 1.3}, "2027-04-12": {"holiday": 1.6}}
    table = outlook.by_week(_done(), outlook.add_targets(ahead, storage.revised("targets")), ahead, "2027-02-22", END).join(_factors(9))
    total = page.editable_total(table)
    grid = outlook.grid(table, {}, {outlook.TOTAL: total})
    assert 'data-k="target|all|2027-03-15" data-v="900"' in grid and ("target", pd.Timestamp("2027-03-15")) in total["yours"]
    assert 'data-k="trend|all|2027-03-01"' not in grid and 'data-k="trend|all|2027-03-08"' in grid
    send(("target|all|2027-03-15", None), ("trend|all|2027-03-15", None), ("holiday|all|2027-04-12", None))
    assert not storage.revised("targets") and not storage.revised("factors")


@pytest.mark.parametrize("panel", ["Sales trend", "Reach the target", "What a discount does", "Change many cells",
                                   "How it is calculated"])
def test_every_panel_opens(panel):
    assert not _open(panel).exception


def test_show_in_table_keeps_the_item_in_a_long_list(monkeypatch):
    from alligator.modules import sales_plan
    seen = []
    monkeypatch.setattr(sales_plan, "MAX_ITEMS", 2)
    monkeypatch.setattr(sales_plan.edit_grid, "show", lambda html, version, key, on_edit, go=None: seen.append((html, go)))
    at = _open()
    assert "item Example bag, Red" not in seen[-1][0]
    at.button(key="show_0").click().run()                 # the bag is the biggest problem
    assert not at.exception and "item Example bag, Red" in seen[-1][0] and seen[-1][1]["fold"] == "item Example bag, Red"
    at.run()
    assert "item Example bag, Red" in seen[-1][0] and seen[-1][1] is None
