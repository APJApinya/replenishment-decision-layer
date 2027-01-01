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


# --- Stores ---

def _receipts(names=("Siam", "Mall"), size=(3, 1), start="2025-10-01", end="2026-12-31", late=None):
    """Receipts of two stores: Siam is busy on weekends, Mall is the same every day."""
    days = pd.date_range(start, end)
    rows = []
    for s, n in zip(names, size):
        open_ = days[days >= late] if late and s == names[1] else days
        x = np.full(len(open_), 20 * n) if s == names[1] else 20 * n * WEEKDAY[open_.weekday]
        rows.append(pd.DataFrame({"day": open_, "store": s, "item": "Tee", "category": "tops", "units": x, "discount": 0.0, "full_price": 100.0}))
    pd.concat(rows).to_csv(storage.folder() / "past_sales.csv", index=False, date_format="%Y-%m-%d")


def _stock(*names):
    lines = storage.load("lines").iloc[:1]
    storage.save("lines", pd.concat([lines.assign(store=s, style="Tee", campaign_id=pd.NA, last_week_sales=10.0) for s in names]))


def _stores(total=4_000_000):
    k = dt.learned()
    w = {s: dt.day_weights(2027, k, s) for s in k.stores}
    return k, w, dt.suggest_all(total, w, k.share, {}, [])


def test_each_store_gets_its_share_and_follows_its_own_week():
    _stock("siam ", "Mall")                                       # another spelling of the same store
    _receipts()
    k, w, t = _stores()
    assert set(k.stores) == {"siam", "Mall"} and k.whole.source == "days" and all(k.own.values())
    assert k.share["siam"] == pytest.approx(0.75, abs=0.01)
    total = dt.totals(t)
    assert total.sum() == 4_000_000 and total["siam"] == pytest.approx(3_000_000, rel=0.02)
    day = lambda s, d: t[s].at[D(d), "target"]
    assert day("siam", "2027-03-06") > 1.6 * day("siam", "2027-03-01")          # Saturday against Monday
    assert day("Mall", "2027-03-06") == pytest.approx(day("Mall", "2027-03-01"), rel=0.05)
    assert k.year[dt.ALL] == pytest.approx(k.year["siam"] + k.year["Mall"])


def test_a_new_store_counts_in_full_and_borrows_the_months():
    _stock("Siam", "Mall")
    _receipts(late="2026-09-01")
    k, *_ = _stores()
    assert k.share["Siam"] == pytest.approx(0.75, abs=0.01)                      # not a third of that for four months
    assert k.each["Mall"].month == k.whole.month and k.year["Mall"] is None
    assert k.each["Mall"].weekday[5] == pytest.approx(1, abs=0.05)


def test_a_store_without_past_sales_follows_all_stores():
    _stock("Siam", "Pop-up")
    _receipts()
    k, w, t = _stores()
    assert not k.own["Pop-up"] and k.each["Pop-up"] == k.whole
    assert list(k.share) == [0.5, 0.5]                                            # last week in the stock table


def test_a_number_for_all_stores_is_shared_and_keeps_each_store():
    _stock("Siam", "Mall")
    _receipts()
    k, w, t = _stores()
    day, before = D("2027-03-10"), dt.totals(t)
    new = dt.change_all(t, w, {day: 40_000}, True, False)
    assert sum(x.at[day, "target"] for x in new.values()) == 40_000 and (dt.totals(new) == before).all()
    ratio = t["Siam"].at[day, "target"] / t["Mall"].at[day, "target"]
    assert new["Siam"].at[day, "target"] / new["Mall"].at[day, "target"] == pytest.approx(ratio, rel=0.01)
    new = dt.change_all(new, w, {5: 900_000}, True, True)
    both = dt.together(new)
    assert _month(both, 5) == 900_000 and both["target"].sum() == 4_000_000 and both.at[day, "typed"] == "day"
    more = dt.change_all(t, w, {5: 900_000}, False, True)
    assert dt.totals(more).sum() > 4_000_000
    back = dt.change_all(new, w, {5: None, }, True, True)
    assert _month(dt.together(back), 5) == pytest.approx(_month(dt.together(t), 5), rel=0.03)
    with pytest.raises(ValueError, match="Siam|Mall"):
        dt.change_all(t, w, {day: 10**9}, True, False)


def test_a_typed_store_total_stays_and_the_others_share():
    share = pd.Series({"A": 0.5, "B": 0.3, "C": 0.2})
    now = pd.Series({"A": 500, "B": 300, "C": 200})
    a, own = rdt.change_stores(now, {"A": 600}, [], share, True)
    assert list(a) == [600, 240, 160] and own == ["A"]
    b, own = rdt.change_stores(a, {"B": 300}, own, share, True)
    assert list(b) == [600, 300, 100] and own == ["A", "B"]
    c, own = rdt.change_stores(b, {"A": None}, own, share, True)
    assert c.sum() == 1000 and c["B"] == 300 and c["A"] / c["C"] == pytest.approx(2.5, rel=0.02) and own == ["B"]
    assert list(rdt.change_stores(now, {"A": 600}, [], share, False)[0]) == [600, 300, 200]
    assert list(rdt.change_stores(now, {"A": None}, ["A"], share, False)[0]) == [500, 300, 200]
    with pytest.raises(ValueError):
        rdt.change_stores(now, {"A": 1001}, [], share, True)


def test_resize_keeps_typed_days_and_suggesting_again_keeps_typed_stores():
    _stock("Siam", "Mall")
    _receipts()
    k, w, t = _stores()
    day = D("2027-03-10")
    t["Mall"] = change_days(t["Mall"], {day: 7}, w["Mall"]["weight"], True)
    new = dt.resize(t, w, pd.Series({"Siam": 2_000_000, "Mall": 2_000_000}))
    assert list(dt.totals(new)) == [2_000_000, 2_000_000] and new["Mall"].at[day, "target"] == 7
    again = dt.suggest_all(6_000_000, w, k.share, new, ["Mall"])
    assert dt.totals(again)["Mall"] == 2_000_000 and dt.totals(again)["Siam"] == 4_000_000 and again["Mall"].at[day, "target"] == 7


def test_a_store_can_have_its_own_weekday():
    _stock("Siam", "Mall")
    dt.keep_typed("weekday", "Mon", 0.5)
    dt.keep_typed("weekday", "Mon", 0.0, "Mall")
    k = dt.learned()
    at = lambda s: dt.day_weights(2027, k, s).at[D("2027-03-08"), "weekday"]
    assert at("Siam") == 0.5 and at("Mall") == 0 and at(dt.ALL) == 0.5
    dt.keep_typed("weekday", "Mon", None, "Mall")
    assert at("Mall") == 0.5


# --- Files ---

def _csv(text, name="a.csv", encoding="utf-8", stores=("Siam", "Mall")):
    return storage.read_daily_targets(io.BytesIO(text.encode(encoding)), name, list(stores))[0]


def test_upload_reads_thai_dates_and_says_what_is_wrong():
    t = _csv("date,day,target\n2027-03-01,Mon,\"1,200\"\n2/3/2570,Tue,฿900.4\n3/3/2027,Wed,\n")[None]
    assert list(t.index) == [D("2027-03-01"), D("2027-03-02")] and list(t["target"]) == [1200, 900]
    assert list(_csv("วันที่,เป้าหมาย\n2027-03-01,5\n", encoding="cp874")[None]["target"]) == [5]
    book = io.BytesIO()
    pd.DataFrame({"Date": [D("2027-03-01"), D("2027-03-02")], "Target": [10, 20.0]}).to_excel(book, index=False)
    book.seek(0)
    assert list(storage.read_daily_targets(book, "b.xlsx", ["Siam"])[0][None]["target"]) == [10, 20]
    for text, said in (("date\n2027-03-01\n", "missing: target"), ("target\n5\n", "missing: date"), ("date,target\n2027-03-01,-5\n", "row 2"),
                       ("date,target\n2027-03-01,5\n13/25/2027,5\n", "row 3: can't read the date"),
                       ("date,target\n2027-03-01,abc\n", "can't read the target"), ("date,target\n2027-03-01,nan0\n", "row 2"),
                       ("date,target\n2027-03-01,5\n1/3/2027,6\n", "there twice"), ("date,target\n2027-03-01,\n", "no targets"),
                       ("date,store,target\n2027-03-01,Siem,5\n", "row 2: there is no store 'Siem'")):
        with pytest.raises(ValueError, match=said):
            _csv(text)


def test_upload_with_stores_as_rows_or_columns():
    rows = _csv("date,สาขา,target\n2027-03-01,siam,5\n2027-03-01,Mall,6\n")
    assert rows["Siam"]["target"].item() == 5 and rows["Mall"]["target"].item() == 6
    new, unused = storage.read_daily_targets(io.BytesIO(b"date,day,MALL,Siam,Siem\n2027-03-01,Mon,6,5,1\n2027-03-02,Tue,7,,\n"), "a.csv", ["Siam", "Mall"])
    assert list(new["Mall"]["target"]) == [6, 7] and list(new["Siam"]["target"]) == [5] and unused == ["day", "Siem"]


def test_an_upload_replaces_only_its_days_and_a_download_comes_back_the_same():
    _stock("Siam", "Mall")
    k, w, t = _stores()
    storage.save_daily_targets(t, 2027)
    storage.save_daily_targets({"Siam": _csv("date,target\n2027-03-01,7\n2028-01-01,8\n")[None]})
    got = storage.daily_targets()
    assert len(got["Siam"]) == 366 and got["Siam"].at[START, "target"] == 7 and got["Siam"].at[START, "typed"] == "file"
    assert (got["Mall"]["target"] == t["Mall"]["target"]).all()
    table = dt.day_weights(2027, k)
    again = _csv(dt.csv(t, table).decode("utf-8-sig"))
    assert all((again[s]["target"] == t[s]["target"]).all() for s in t)
    one = _csv(dt.csv({"Mall": t["Mall"]}, table, "Mall").decode("utf-8-sig"))[None]
    assert (one["target"] == t["Mall"]["target"]).all()
    # A whole uploaded year can still be changed, and stays when the year is suggested again.
    weight = w["Mall"]["weight"]
    day = change_days(one, {START: 1}, weight, True)
    assert _month(day, 3) == _month(one, 3) and day.at[START, "target"] == 1
    assert change_months(one, {1: 5}, weight, True)["target"].sum() == one["target"].sum()
    assert (suggest(one["target"].sum(), weight, one)["target"] == one["target"]).all()
    with pytest.raises(ValueError, match="nowhere to go"):
        suggest(one["target"].sum() + 9, weight, one)
    storage.save_daily_targets({s: dt.EMPTY for s in t}, 2027)
    assert list(storage.daily_targets()) == ["Siam"]
    storage.drop_daily_targets(["Siam"])
    assert storage.daily_targets() == {}


def test_targets_made_before_there_were_stores_are_shared_over_them():
    _stock("Siam", "Mall")
    _receipts()
    (storage.folder() / "daily_targets.csv").write_text("date,target,typed\n2027-01-01,1000,day\n2027-01-02,2001,\n")
    got = storage.daily_targets()
    assert dt.together(got)["target"].to_list() == [1000, 2001] and got["Siam"].at[D("2027-01-01"), "target"] == pytest.approx(750, abs=10)
    assert got["Mall"]["typed"].to_list() == ["day", ""]
    assert "store" in (storage.folder() / "daily_targets.csv").read_text().splitlines()[0]
    # A file without stores later follows what each store has on that day.
    storage.save_daily_targets({"Siam": _csv("date,target\n2027-01-02,1\n")[None], "Mall": _csv("date,target\n2027-01-02,3\n")[None]})
    new = dt.over_stores(_csv("date,target\n2027-01-02,400\n")[None])
    assert new["Siam"]["target"].item() == 100 and new["Mall"]["target"].item() == 300


# --- The other pages ---

def test_overview_and_weekly_plan_compare_with_the_daily_targets():
    *_, t = _stores(12_000_000)
    storage.save_daily_targets(t, 2027)
    daily = dt.complete()
    both = dt.together(t)
    done, ahead, *_ = _load()
    fitted = outlook.fit_targets(ahead, daily)
    assert (fitted["sales"] == ahead["sales"]).all() and (fitted["plan"] == ahead["plan"]).all()       # a goal moves no stock
    week = both.loc["2027-03-01":"2027-03-07", "target"].sum()
    for s, x in t.items():                                          # each store its own target
        mine = fitted[fitted["store"] == s]
        assert outlook.by_week(done, mine, fitted, START, START)["target_value"].iloc[0] == pytest.approx(x.loc["2027-03-01":"2027-03-07", "target"].sum())
    assert outlook.by_week(done, fitted, fitted, START, START)["target_value"].iloc[0] == pytest.approx(week)
    days = ov.by_day(done, fitted, daily)
    assert ov.total(days, D("2027-04-01"), D("2027-04-30"))["target"] == _month(both, 4)
    assert ov.total(days, D("2027-03-01"), D("2027-03-07"))["target"] == week
    plain = ov.total(ov.by_day(done, ahead), D("2027-04-01"), D("2027-04-30"))["discount_target"]
    assert ov.total(days, D("2027-04-01"), D("2027-04-30"))["discount_target"] == pytest.approx(plain, abs=0.02)


def test_an_item_target_typed_in_the_weekly_plan_stays_and_half_a_week_is_left_alone():
    *_, t = _stores(12_000_000)
    key = _load()[1]["key"].iloc[0]
    storage.save_revised("targets", {f"{START:%Y-%m-%d}": {key: 777}})
    ahead = _load()[1]
    t["Store A"] = t["Store A"].drop(D("2027-03-10"))              # one store lacks a day: the day has no total
    fitted = outlook.fit_targets(ahead, dt.complete(t))
    first = fitted[fitted["week"] == START]
    assert first.loc[first["key"] == key, "target"].item() == 777 and first["fitted"].all()
    second = fitted["week"] == START + pd.Timedelta(weeks=1)
    assert not fitted.loc[second, "fitted"].any() and (fitted.loc[second, "target"] == ahead.loc[second, "target"]).all()
    for nothing in ({}, {"Store A": t["Store A"]}):
        none = outlook.fit_targets(ahead, dt.complete(nothing))
        assert (none["target"] == ahead["target"]).all() and not none["fitted"].any()


# --- The page ---

def _page(name):
    from alligator.modules import replenishment
    getattr(replenishment, name)()


def _total(at):
    return next(n for n in at.number_input if n.label.startswith("Sales target for the year"))


def test_page_suggests_a_year_per_store_and_the_other_pages_open():
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_function(_page, args=("data_page",), default_timeout=30).run()
    assert not at.exception
    _total(at).set_value(6_000_000).run()
    at.button(key="day_suggest").click().run()
    assert not at.exception and dt.totals(storage.daily_targets()).sum() == 6_000_000
    before = dt.totals(storage.daily_targets())
    at.selectbox(key="day_store").set_value("Store B").run()
    assert not at.exception and _total(at).value == before["Store B"]
    _total(at).set_value(1_000_000).run()
    at.button(key="day_suggest").click().run()
    now = dt.totals(storage.daily_targets())
    assert not at.exception and now["Store B"] == 1_000_000 and now["Store A"] == before["Store A"] and dt.locked(2027) == ["Store B"]
    for page in ("overview_page", "sales_plan"):
        other = AppTest.from_function(_page, args=(page,), default_timeout=30).run()
        assert not other.exception
    assert any("follow your daily targets" in c.value for c in other.caption)


def test_page_with_one_shop_has_no_stores():
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest
    _stock("Shop")
    at = AppTest.from_function(_page, args=("data_page",), default_timeout=30).run()
    _total(at).set_value(1_000_000).run()
    at.button(key="day_suggest").click().run()
    assert not at.exception and dt.totals(storage.daily_targets()).to_dict() == {"Shop": 1_000_000}
    assert "day_store" not in [x.key for x in at.selectbox]
