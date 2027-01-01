import io

import numpy as np
import pandas as pd
import pytest

from alligator import day_targets as dt, outlook, overview as ov, storage
from rdl import day_targets as rdt
from rdl.day_targets import change_days, change_months, learn, spread, suggest, weights
from test_overview import START, _load, own_folder  # noqa: F401

D = pd.Timestamp
WEEKDAY = np.array([0.8, 0.8, 0.8, 0.9, 1.1, 1.4, 1.2])


def _holidays():
    return storage.load("holidays")


def _daily(start="2025-10-01", end="2026-12-31", songkran=0.5, before=1.5, noise=0.05, growth=1.0, closed=()):
    """A shop with a known weekday, a busy December, a quiet Songkran and a busy week before it."""
    days = pd.date_range(start, end)
    event = rdt.events(_holidays(), days, ["Songkran", "New Year's Day", "Chinese New Year"])
    x = 10_000 * WEEKDAY[days.weekday] * np.where(days.month == 12, 1.5, 1.0) * growth ** ((days - days[0]).days / 365)
    x = x * event.map({"Songkran": songkran, "before Songkran": before}).fillna(1).astype(float).to_numpy()
    s = pd.Series(x * np.random.default_rng(0).normal(1, noise, len(days)), index=days)
    return s[~s.index.weekday.isin(closed)]


# --- What past sales say ---

def test_learns_weekday_month_and_holiday():
    p = learn(_daily(), None, _holidays())
    assert p.source == "days" and np.allclose(p.weekday, WEEKDAY, atol=0.04)
    others = np.mean([p.month[m] for m in range(1, 12)])
    assert p.month[12] / others == pytest.approx(1.5, abs=0.06)
    assert p.event["Songkran"] == pytest.approx(0.5, abs=0.06) and p.event["before Songkran"] == pytest.approx(1.5, abs=0.08)
    assert p.event["Mother's Day"] == 1                         # an ordinary day, whatever chance did to it
    w = weights(2027, p, _holidays())
    assert w.at[D("2027-04-13"), "event_x"] == pytest.approx(0.5, abs=0.06)
    assert w.at[D("2027-04-08"), "event"] == "before Songkran" and w.at[D("2027-04-08"), "event_x"] > 1.4


def test_growth_does_not_look_like_season():
    p = learn(_daily("2025-01-01", "2026-09-30", growth=1.5), None, _holidays())
    # October is from 2025, September from 2026. Without the correction October would be a third lower.
    assert p.month[10] / p.month[9] == pytest.approx(1, abs=0.15)


def test_a_weekday_the_shop_is_closed_gets_nothing_and_a_gap_is_not_zero_sales():
    s = _daily(closed=(6,))
    p = learn(s[(s.index < "2026-05-20") | (s.index > "2026-06-10")], None, _holidays())
    assert p.weekday[6] == 0 and p.month[5] == pytest.approx(p.month[7], rel=0.1)
    w = weights(2027, p, _holidays())
    assert (w.loc[w.index.weekday == 6, "weight"] == 0).all() and w["weight"].sum() > 0


def test_a_holiday_seen_on_a_weekday_is_not_multiplied_by_the_weekend():
    s = _daily()
    s[D("2026-05-01")] = 10_000 * 1.6                             # Labor Day on a Friday
    p = learn(s, None, _holidays())
    w = weights(2027, p, _holidays())                            # a Saturday in 2027
    assert w.at[D("2027-05-01"), "weekday"] * w.at[D("2027-05-01"), "event_x"] == pytest.approx(1.6, abs=0.1)


def test_weekly_sales_give_months_and_big_holidays_and_weekends_are_a_guess():
    weeks = pd.date_range("2026-01-05", "2026-12-28", freq="7D")
    weekly = pd.Series(1000.0, index=weeks)
    weekly[weeks.month == 7] = 2000
    weekly[D("2026-04-13")] = 1500
    p = learn(None, weekly, _holidays())
    assert p.source == "weeks" and p.event["Songkran"] == pytest.approx(1.5)
    assert p.weekday[5] > p.weekday[0] and p.month[7] > 1.6 * p.month[6]
    w = weights(2027, p, _holidays())
    assert (w.loc["2027-04-12":"2027-04-18", "event_x"] == 1.5).all()
    assert set(w.loc["2027-04-12":"2027-04-18", "event"]) == {"Songkran"}


def test_without_sales_a_holiday_is_like_a_sunday_and_typed_numbers_win():
    p = learn(None, None, _holidays())
    w = weights(2027, p, _holidays())
    sunday = w.at[D("2027-03-07"), "weight"]
    assert w.at[D("2027-08-12"), "weight"] == pytest.approx(sunday)       # Mother's Day, a Thursday
    w = weights(2027, p, _holidays(), {"weekday": {"Mon": 0}, "event": {"Mother's Day": 3}})
    assert w.at[D("2027-03-08"), "weight"] == 0 and w.at[D("2027-08-12"), "event_x"] == 3


# --- The split and changes by hand ---

@pytest.fixture
def year():
    w = weights(2027, learn(None, None, _holidays()), _holidays())["weight"]
    return w, suggest(12_000_001, w)


def _month(t, m):
    return t[t.index.month == m]["target"].sum()


def test_split_adds_up_exactly(year):
    w, t = year
    assert len(t) == 365 and t["target"].sum() == 12_000_001 and (t["target"] > 0).all()


def test_a_typed_day_keeps_the_month_or_changes_the_total(year):
    w, t = year
    day, before = D("2027-03-10"), _month(t, 3)
    kept = change_days(t, {day: 90_000}, w, True)
    assert kept.at[day, "target"] == 90_000 and _month(kept, 3) == before and kept["target"].sum() == 12_000_001
    assert (kept[kept.index.month != 3] == t[t.index.month != 3]).all(axis=None)
    again = change_days(kept, {D("2027-03-11"): 5}, w, True)
    assert again.at[day, "target"] == 90_000 and _month(again, 3) == before
    more = change_days(t, {day: 90_000}, w, False)
    assert more["target"].sum() == 12_000_001 + 90_000 - t.at[day, "target"]
    for changed, keep in ((kept, True), (more, False)):           # emptied: back to about the suggestion
        back = change_days(changed, {day: None}, w, keep)
        assert back.at[day, "typed"] == "" and back.at[day, "target"] == pytest.approx(t.at[day, "target"], abs=2)
    with pytest.raises(ValueError, match="already add up"):
        change_days(t, {day: before + 1}, w, True)


def test_typed_months_stay_when_another_month_or_the_year_changes(year):
    w, t = year
    t = change_months(t, {1: 2_000_000}, w, True)
    assert _month(t, 1) == 2_000_000 and t["target"].sum() == 12_000_001
    t = change_months(t, {2: 500_000}, w, True)
    assert _month(t, 1) == 2_000_000 and _month(t, 2) == 500_000 and t["target"].sum() == 12_000_001
    t = change_days(t, {D("2027-01-05"): 1}, w, True)
    assert _month(t, 1) == 2_000_000
    new = suggest(15_000_000, w, t)
    assert _month(new, 1) == 2_000_000 and new.at[D("2027-01-05"), "target"] == 1 and new["target"].sum() == 15_000_000
    assert suggest(15_000_000, w)["typed"].eq("").all()
    up = change_months(t, {3: 9_000_000}, w, False)
    assert _month(up, 4) == _month(t, 4) and _month(up, 3) == 9_000_000
    back = change_months(t, {1: None}, w, True)
    assert back["target"].sum() == 12_000_001 and not back.loc["2027-01", "typed"].eq("month").any()
    with pytest.raises(ValueError, match="already add up"):
        change_months(t, {3: 12_000_000}, w, True)
    with pytest.raises(ValueError, match="nowhere to go"):
        spread(10, w[:2], pd.Series([1, 2], index=w.index[:2]))


# --- Files ---

def _csv(text, name="a.csv", encoding="utf-8"):
    return storage.read_daily_targets(io.BytesIO(text.encode(encoding)), name)


def test_upload_reads_thai_dates_and_says_what_is_wrong():
    t = _csv("date,day,target\n2027-03-01,Mon,\"1,200\"\n2/3/2570,Tue,฿900.4\n3/3/2027,Wed,\n")
    assert list(t.index) == [D("2027-03-01"), D("2027-03-02")] and list(t["target"]) == [1200, 900]
    assert list(_csv("วันที่,เป้าหมาย\n2027-03-01,5\n", encoding="cp874")["target"]) == [5]
    book = io.BytesIO()
    pd.DataFrame({"Date": [D("2027-03-01"), D("2027-03-02")], "Target": [10, 20.0]}).to_excel(book, index=False)
    book.seek(0)
    assert list(storage.read_daily_targets(book, "b.xlsx")["target"]) == [10, 20]
    for text, said in (("date\n2027-03-01\n", "missing: target"), ("date,target\n2027-03-01,-5\n", "row 2"),
                       ("date,target\n2027-03-01,5\n13/25/2027,5\n", "row 3: can't read the date"),
                       ("date,target\n2027-03-01,abc\n", "can't read the target"), ("date,target\n2027-03-01,nan0\n", "row 2"),
                       ("date,target\n2027-03-01,5\n1/3/2027,6\n", "there twice"), ("date,target\n2027-03-01,\n", "no targets")):
        with pytest.raises(ValueError, match=said):
            _csv(text)


def test_an_upload_replaces_only_its_days_and_a_download_comes_back_the_same(year):
    w, t = year
    storage.save_daily_targets(t, 2027)
    storage.save_daily_targets(_csv("date,target\n2027-03-01,7\n2028-01-01,8\n"))
    got = storage.daily_targets()
    assert len(got) == 366 and got.at[START, "target"] == 7 and got.at[START, "typed"] == "file"
    table = weights(2027, learn(None, None, _holidays()), _holidays())
    again = storage.read_daily_targets(io.BytesIO(dt.csv(t, table)), "x.csv")
    assert (again["target"] == t["target"]).all()
    # A whole uploaded year can still be changed, and stays when the year is suggested again.
    day = change_days(again, {START: 1}, w, True)
    assert _month(day, 3) == _month(t, 3) and day.at[START, "target"] == 1
    assert change_months(again, {1: 5}, w, True)["target"].sum() == 12_000_001
    assert (suggest(12_000_001, w, again)["target"] == t["target"]).all()
    with pytest.raises(ValueError, match="nowhere to go"):
        suggest(13_000_000, w, again)
    storage.save_daily_targets(t.head(0), 2027)
    assert list(storage.daily_targets().index) == [D("2028-01-01")]
    storage.save_daily_targets(t.head(0), 2028)
    assert storage.daily_targets().empty


# --- The other pages ---

def test_overview_and_weekly_plan_compare_with_the_daily_targets(year):
    w, t = year
    storage.save_daily_targets(t, 2027)
    done, ahead, *_ = _load()
    fitted = outlook.fit_targets(ahead, t)
    assert (fitted["sales"] == ahead["sales"]).all() and (fitted["plan"] == ahead["plan"]).all()       # a goal moves no stock
    week = outlook.week_targets(t, [START])[START]
    table = outlook.by_week(done, fitted, fitted, START, START)
    assert table["target_value"].iloc[0] == pytest.approx(week) == t.loc["2027-03-01":"2027-03-07", "target"].sum()
    days = ov.by_day(done, fitted, t)
    assert ov.total(days, D("2027-04-01"), D("2027-04-30"))["target"] == _month(t, 4)
    assert ov.total(days, D("2027-03-01"), D("2027-03-07"))["target"] == week
    plain = ov.total(ov.by_day(done, ahead), D("2027-04-01"), D("2027-04-30"))["discount_target"]
    assert ov.total(days, D("2027-04-01"), D("2027-04-30"))["discount_target"] == pytest.approx(plain, abs=0.02)


def test_an_item_target_typed_in_the_weekly_plan_stays_and_half_a_week_is_left_alone(year):
    w, t = year
    key = _load()[1]["key"].iloc[0]
    storage.save_revised("targets", {f"{START:%Y-%m-%d}": {key: 777}})
    ahead = _load()[1]
    fitted = outlook.fit_targets(ahead, t.drop(D("2027-03-10")))
    first = fitted[fitted["week"] == START]
    assert first.loc[first["key"] == key, "target"].item() == 777 and first["fitted"].all()
    second = fitted["week"] == START + pd.Timedelta(weeks=1)
    assert not fitted.loc[second, "fitted"].any() and (fitted.loc[second, "target"] == ahead.loc[second, "target"]).all()
    none = outlook.fit_targets(ahead, storage.daily_targets())
    assert (none["target"] == ahead["target"]).all() and not none["fitted"].any()


# --- The page ---

def _page(name):
    from alligator.modules import replenishment
    getattr(replenishment, name)()


def test_page_suggests_a_year_and_the_other_pages_open():
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_function(_page, args=("data_page",), default_timeout=30).run()
    assert not at.exception
    next(n for n in at.number_input if n.label.startswith("Sales target for the year")).set_value(6_000_000).run()
    at.button(key="day_suggest").click().run()
    assert not at.exception and storage.daily_targets()["target"].sum() == 6_000_000
    for page in ("overview_page", "sales_plan"):
        other = AppTest.from_function(_page, args=(page,), default_timeout=30).run()
        assert not other.exception
    assert any("follow your daily targets" in c.value for c in other.caption)
