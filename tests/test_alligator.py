import json

import pandas as pd
import pytest

from alligator import planning, storage
from alligator.google_sheet import SheetError, check_key, read_sheet, sheet_id
from rdl.config import load_yaml

WEEK = storage.EXAMPLE_WEEK
LINK = "https://docs.google.com/spreadsheets/d/abcdefghijklmnopqrstuvwxyz/edit?gid=0"
KEY = json.dumps({"type": "service_account", "private_key": "x", "client_email": "app@test"}).encode()
TEE_A, TEE_PINK_A, TEE_PINK_B = ("Store A | Example tee | Black", "Store A | Example tee | Pink",
                                 "Store B | Example tee | Pink")


@pytest.fixture(autouse=True)
def own_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("ALLIGATOR_DATA", str(tmp_path))
    return tmp_path


def _plan(lines=None, week=WEEK):
    campaigns, log = storage.load_campaigns()
    lines = storage.load("lines") if lines is None else lines
    return planning.calculate(lines, campaigns, log, storage.load("plan_history"), week), campaigns, log


def _tight_shelf():
    """Lines that use every step: missing sizes, a price change, last week's campaign."""
    lines = storage.load("lines")
    lines["price_factor"] = 1.1
    lines["sales_before_campaign"] = float("nan")
    lines["sizes_in_stock"] = 0.7
    return lines


@pytest.mark.parametrize("make", [lambda: storage.load("lines"), _tight_shelf])
@pytest.mark.parametrize("week", ["2027-02-22", WEEK, "2027-03-08", "2027-04-05"])
def test_the_working_shown_adds_up_to_the_engines_numbers(make, week):
    plan, campaigns, log = _plan(make(), week)
    df, _ = planning.apply_edits(plan, {})
    for r in df.to_dict("records"):
        steps = {s["Step"]: s["Result"] for s in planning.explain(r, campaigns, log, week)}
        assert steps["× campaign"] == pytest.approx(r["plan"], abs=0.501)
        target = steps["= sales plan this week"] + steps["+ buffer"] + steps["+ facing"]
        assert target == steps["= target stock"] == r["target_stock"]
        need = target - steps["− current stock"] - steps.get("− on the way", 0)
        assert max(need, 0) == steps["= need"] and steps["= ship QTY"] == r["send"]


def test_without_edits_nothing_changes():
    plan, *_ = _plan()
    df, warnings = planning.apply_edits(plan, {})
    assert (df["ship"] == plan["send"]).all() and not df["edited"].any() and not warnings
    assert (df["dc_left"] >= 0).all()


def test_edited_target_moves_need_and_ship():
    plan, *_ = _plan()
    df, _ = planning.apply_edits(plan, {TEE_A: {"target": 500}})
    r = df.set_index("key").loc[TEE_A]
    assert (r["need"], r["ship"], r["unmet"]) == (350, 350, 0)
    assert r["system_target"] == 380 and r["edited"]


def test_a_store_never_gets_more_than_the_dc_has_left():
    plan, *_ = _plan()                                 # pink: 90 at the DC, all of it used
    b = plan.set_index("key").loc[TEE_PINK_B, "send"]
    df, warnings = planning.apply_edits(plan, {TEE_PINK_A: {"ship": 85}})
    assert df.set_index("key").loc[TEE_PINK_A, "ship"] == 90 - b and "DC has" in warnings[0]
    # After lowering store B, store A can have it.
    df, warnings = planning.apply_edits(plan, {TEE_PINK_B: {"ship": 5}, TEE_PINK_A: {"ship": 85}})
    assert df.set_index("key").loc[TEE_PINK_A, "ship"] == 85 and not warnings
    assert (df["dc_left"] >= 0).all()


def test_campaign_missing_from_the_sheet_is_marked_not_fatal():
    lines = storage.load("lines").assign(campaign_id="NOPE")
    plan, campaigns, log = _plan(lines)
    assert (plan["campaign_uplift"] == 1).all() and (plan["missing_campaign"] == "NOPE").all()
    df, _ = planning.apply_edits(plan, {})
    steps = planning.explain(df.iloc[0].to_dict(), campaigns, log, WEEK)
    assert any("not in the campaign sheet" in s["Where it comes from"] for s in steps)


def test_groups_add_up():
    df, _ = planning.apply_edits(_plan()[0], {})
    g = planning.group(df, ["store"])
    assert g["ship"].sum() == df["ship"].sum() and g["lines"].sum() == len(df)


def test_similar_weeks_decide_the_buffer_text():
    plan, campaigns, log = _plan()
    df, _ = planning.apply_edits(plan, {})
    r = df[~df["buffer_typed"]].iloc[0].to_dict()
    text = lambda r: next(s["Where it comes from"] for s in planning.explain(r, campaigns, log, WEEK)
                          if s["Step"] == "+ buffer")
    assert r["similar_weeks"] >= load_yaml("plan.yaml")["min_similar_weeks"]
    assert "similar past weeks" in text(r) and "formula" in text({**r, "similar_weeks": 3})


@pytest.mark.parametrize("change, message", [
    (dict(stock_now=-1), "stock_now"), (dict(last_week_sales=None), "last_week_sales"),
    (dict(sizes_in_stock=80), "share"), (dict(style="same", color="same", store="same"), "twice"),
    (dict(warehouse_units=range(7)), "DC total"), (dict(store=" "), "store is empty")])
def test_bad_lines_are_refused_by_name(change, message):
    with pytest.raises(ValueError, match=message):
        storage.save("lines", storage.load("lines").assign(**change))
    assert storage.is_example("lines")


# --- Google Sheet ---

class Reply:
    def __init__(self, status, body):
        self.status_code, self._body = status, body

    def json(self):
        return self._body


class Google:
    """Answers like the Sheets API: short rows, percentages as numbers, dates as day numbers."""

    def __init__(self, impact=2, status=200, message=""):
        head = ["Campaign ID", "Name", "Type", "Category", "Discount", "Start date", "End date",
                "Week 1 impact"] + [f"Own week {n}" for n in range(2, 9)] + ["Weeks", "Extra sales kept"]
        row = ["C1", "Tee", "KOL", "tops", 0.1, 46447, 46460, impact] + [""] * 7 + [2, 0.25]
        results = ["Campaign ID", "Name", "Weekly sales before", "Change in other items"] + [
            f"Sales week {n}" for n in range(1, 9)] + ["Ran out of stock"]
        self.reply = Reply(status, {"error": {"message": message}} if status != 200 else {
            "valueRanges": [{"values": [["Campaigns"], [], head, row, ["", "", ""]]},
                            {"values": [["Results"], results, ["C1", "Tee", 100, 0.05, 210]]}]})

    def get(self, url, **_):
        assert "abcdefghijklmnopqrstuvwxyz" in url
        return self.reply


@pytest.fixture
def key():
    storage.key_path().write_bytes(KEY)
    return storage.key_path()


def test_a_change_in_the_google_sheet_changes_the_plan(key):
    plans = []
    for impact in (2, 3):
        storage.save_campaigns(*read_sheet(LINK, key, Google(impact)), source="google")
        campaigns, log = storage.load_campaigns()
        c = campaigns.iloc[0]
        assert (c["start"], c["end"]) == (pd.Timestamp("2027-03-01"), pd.Timestamp("2027-03-14"))
        assert (c["discount"], c["fade"]) == (0.1, 0.25)
        plans.append(_plan()[0].set_index("key").loc[TEE_A, "plan"])
    assert plans == [240, 360]


@pytest.mark.parametrize("status, message, says", [
    (403, "The caller does not have permission", "Share it with app@test"),
    (403, "Google Sheets API has not been used in project 1 before or it is disabled.", "not switched on"),
    (404, "Requested entity was not found.", "link"),
    (400, "Unable to parse range: Campaigns", "Results")])
def test_google_errors_say_what_to_do(key, status, message, says):
    with pytest.raises(SheetError, match=says):
        read_sheet(LINK, key, Google(status=status, message=message))


def test_a_half_typed_row_keeps_the_last_good_copy(key):
    storage.save_campaigns(*read_sheet(LINK, key, Google(2)), source="google")
    with pytest.raises(ValueError, match="C1"):
        storage.save_campaigns(b"Campaign ID,Name,Type,Category,Discount,Start date,End date,"
                               b"Week 1 impact\nC1,x,KOL,tops,10%,,,2\n", b"Campaign ID\n", "google")
    assert storage.load_campaigns()[0].loc[0, "planned_uplift"] == 2
    assert not list(storage.folder().glob("*.trial.csv"))


def test_links_and_keys_are_checked():
    assert sheet_id(LINK) == "abcdefghijklmnopqrstuvwxyz"
    for bad in (lambda: sheet_id("https://example.com"), lambda: check_key(b"[]"), lambda: check_key(b"no")):
        with pytest.raises(SheetError):
            bad()


# --- The pages ---

def _open():
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest
    return AppTest.from_file(str(storage.ROOT / "src/alligator/app.py"), default_timeout=30).run()


def test_pages_open_and_tiles_filter():
    at = _open()
    assert not at.exception and at.title[0].value == "Allocation Recommendation"
    at.button(key="button_short").click().run()
    assert not at.exception and any("Lines short at DC" in c.value for c in at.caption)
    for page in ("campaigns", "data"):
        from alligator.modules.replenishment import PAGES
        script = next(p["page"] for p in PAGES if p["url_path"] == page)
        from streamlit.testing.v1 import AppTest
        assert not AppTest.from_function(_page, args=(script.__name__,), default_timeout=30).run().exception


def _page(name):
    from alligator.modules import replenishment
    getattr(replenishment, name)()
