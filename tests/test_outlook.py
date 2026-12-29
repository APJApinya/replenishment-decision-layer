import pandas as pd
import pytest

from alligator import outlook, planning, storage

WEEK = storage.EXAMPLE_WEEK
PINK_A, TEE_A, BAG = "Store A | Example tee | Pink", "Store A | Example tee | Black", "Store A | Example bag | Red"


@pytest.fixture(autouse=True)
def own_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("ALLIGATOR_DATA", str(tmp_path))
    return tmp_path


def _ahead(weeks=9, edits=None, lines=None, targets=None, arrivals=None):
    campaigns, log = storage.load_campaigns()
    lines = storage.load("lines") if lines is None else lines
    history = storage.load("plan_history")
    plan, _ = planning.apply_edits(planning.calculate(lines, campaigns, log, history, WEEK), edits or {})
    ahead = outlook.forecast(lines, plan, campaigns, log, history, WEEK, weeks,
                             storage.load("week_targets") if targets is None else targets,
                             storage.load("dc_arrivals") if arrivals is None else arrivals)
    return ahead, plan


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
    targets = pd.DataFrame({"week": ["2027-03-15"], "target_growth": [0.5]})
    bag = _line(_ahead(5, targets=targets)[0], BAG)
    # 90 a week before the campaign. C4 is x10, x5, x2.5, x2 from 22 February.
    assert list(bag["plan"]) == [450, 225, 270, 135, 135]
    # The tee's campaign ends after a week, so only the +20% target stays.
    assert list(_line(_ahead(3, targets=targets)[0], TEE_A)["plan"]) == [240, 120, 180]


def test_running_out_and_arrivals():
    nothing = storage.load("dc_arrivals").head(0)
    done = outlook.past(storage.load("weekly_sales"), WEEK)
    ahead, _ = _ahead(9, arrivals=nothing)
    state = outlook.situation(done, ahead, "2027-02-01", "2027-04-19").set_index("key")
    assert state.loc[PINK_A, "status"] == outlook.RUNNING_OUT
    assert state.loc[PINK_A, "runs_out"] == pd.Timestamp(WEEK)
    assert state.loc[TEE_A, "status"] == outlook.ENOUGH and state.loc[TEE_A, "lost"] == 0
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
    assert storage.load("dc_arrivals").empty and storage.load("week_targets").empty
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
    assert at.button(key="button_out").label.endswith("**4**")
    # Only this week: the jeans still last.
    at.selectbox[1].select_index(0).run()
    at.selectbox[0].select_index(len(at.selectbox[0].options) - 1).run()
    assert not at.exception and at.button(key="button_out").label.endswith("**2**")
    at.button(key="button_out").click().run()
    assert not at.exception and "2 lines" in at.subheader[1].value


def test_page_opens_with_other_items_and_no_history():
    lines = storage.load("lines")
    storage.save("lines", lines.assign(store="My " + lines["store"]))
    at = _open()
    assert not at.exception and "no sales for the week before" in at.warning[0].value
