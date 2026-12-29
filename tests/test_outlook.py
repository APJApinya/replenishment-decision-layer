import pandas as pd
import pytest

from alligator import outlook, planning, storage
from rdl import targets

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
    return outlook.add_targets(ahead, {}), plan


def _factors(weeks=27, sales=None, typed=None):
    done = outlook.past(storage.load("weekly_sales") if sales is None else sales, WEEK)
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
    done, (ahead, _) = outlook.past(weekly, WEEK), _ahead(9)
    t = outlook.by_week(done, ahead, ahead, "2027-02-15", "2027-04-19")
    assert len(t) == 10 and list(t["forecast"]) == [False] * 2 + [True] * 8
    lines = storage.load("lines")
    assert t["sales"].iloc[1] == lines["last_week_sales"].sum()
    assert t["closing"].iloc[1] == lines["stock_now"].sum() == t["opening"].iloc[2]
    assert t["last_year"].iloc[0] == weekly.loc[weekly["week"] == "2026-02-16", "sales"].sum()
    first = ahead[ahead["week"] == WEEK]
    assert t["dc_closing"].iloc[2] == first.drop_duplicates(["style", "color"])["dc_closing"].sum()
    assert t["so_far"].iloc[-1] == t["sales"].sum()
    # One store: its own sales, but the DC still serves both.
    a = ahead[ahead["key"] == TEE_A]
    one = outlook.by_week(done[done["key"] == TEE_A], a, ahead, WEEK, WEEK)
    both = first[(first["style"] == "Example tee") & (first["color"] == "Black")]
    assert one["sales"].iloc[0] == 240 and one["dc_closing"].iloc[0] == both["dc_closing"].iloc[0]


def test_a_week_without_data_is_empty_not_zero():
    weekly = storage.load("weekly_sales")
    done = outlook.past(weekly[weekly["week"] != "2027-02-15"], WEEK)
    ahead, _ = _ahead(2)
    t = outlook.by_week(done, ahead, ahead, "2027-02-08", WEEK)
    assert pd.isna(t["sales"].iloc[1]) and pd.isna(t["vs_last_week"].iloc[2])
    nothing = outlook.past(weekly.head(0), WEEK)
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
    t = outlook.by_week(outlook.past(storage.load("weekly_sales"), WEEK), ahead, ahead, WEEK, WEEK)
    assert "<b>x" not in outlook.grid(t.assign(campaigns="<b>x"))


def _page():
    from alligator.modules import sales_plan
    sales_plan.show()


def _open():
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest
    return AppTest.from_function(_page, default_timeout=30).run()


def test_page_opens_and_the_period_changes_the_situation():
    at = _open()
    assert not at.exception and at.title[0].value == "Weekly Sales Plan"
    assert at.button(key="button_out").label.endswith("**2**")     # products, not store lines
    # Only this week: the jeans still last.
    at.selectbox[1].select_index(0).run()
    at.selectbox[0].select_index(len(at.selectbox[0].options) - 1).run()
    assert not at.exception and at.button(key="button_out").label.endswith("**1**")
    at.button(key="button_out").click().run()
    assert not at.exception and "Example tee, Pink" in at.subheader[1].value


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
    at = _open()
    before = at.metric[0].value
    at.number_input[0].set_value(6000).run()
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
    at = _open()
    assert not any("How will you sell" in m.value for m in at.markdown)
    at.number_input[0].set_value(9000).run()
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
    at = _open()
    at.number_input[0].set_value(9000).run()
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
