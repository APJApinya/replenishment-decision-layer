"""Data page, tab Sales targets: a target for the year, split into days, and every day can be changed."""
from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

from alligator import day_targets as dt, storage
from rdl.day_targets import BEFORE, DAYS, change_days, change_months, suggest

BLUE, ORANGE, GRAY = "#257de0", "#d97706", "#8a8a8a"
SHARE, CHANGE = "Keep the total", "Change the total"


def show() -> None:
    st.caption("Your sales target per day, in baht after discount and with VAT, all stores together. Type a target for the year and get a "
               "suggested split by day, or upload your own. The Overview and the Weekly Sales Plan compare with it. "
               "It is a goal: it does not change the forecast or what the DC ships.")
    if text := st.session_state.pop("day_note", None):
        st.success(text)
    if text := st.session_state.pop("day_error", None):
        st.error(f"Nothing was changed: {text}")
    try:
        p, last_year, daily = learned()
    except ValueError as e:
        st.error(f"Can't read past sales: {e}")
        return
    everything = storage.daily_targets()
    now = pd.Timestamp(storage.settings()["week"]).year
    years = sorted({now, now + 1, *everything.index.year})
    version = st.session_state.setdefault("day_version", 0)
    a, b, c, d = st.columns([1, 1.6, 1.6, 1.6], vertical_alignment="bottom")
    year = a.selectbox("Year", years, years.index(now), key="day_year")
    mine = everything[everything.index.year == year]
    w = dt.day_weights(year, p)
    have = len(mine) == len(w)
    total = b.number_input("Sales target for the year (฿)", 0, 10**12, int(mine["target"].sum()) if have else None, step=10_000, format="%d",
                           key=f"day_total_{year}_{version}", placeholder="For example 12000000")
    typed = mine["typed"].ne("").any()
    keep = c.checkbox("Keep the numbers I typed", True, key=f"day_keep_{year}_{version}", disabled=not typed,
                      help="Days and months you typed or uploaded stay. Untick to replace them with the suggestion too")
    if d.button("Suggest again" if have else "Suggest daily targets", type="primary", width="stretch", disabled=not total, key="day_suggest"):
        def split():
            try:
                storage.save_daily_targets(suggest(total, w["weight"], mine if typed and keep else None), year)
            except ValueError as e:
                raise ValueError(f"{e}. Untick Keep the numbers I typed to replace them") from None
        act(split, f"The {year} target is split into days.")
    about(total, last_year, p, year, w)
    if have:
        editor(mine, w, year, daily, version)
    elif len(mine):
        st.info(f"{len(mine)} of the {len(w)} days of {year} have a target. Type the target for the year and press **Suggest daily targets** "
                "to fill the others, or upload the missing days.")
    factors(w, p, year, version)
    upload(mine if have else None, w, year, version)
    if len(mine):
        with st.expander(f"Delete the targets of {year}"):
            sure = st.checkbox("Delete them all", key=f"day_sure_{year}_{version}")
            if st.button("Delete", key="day_delete", disabled=not sure):
                act(lambda: storage.save_daily_targets(mine.head(0), year), f"The targets of {year} are deleted.")


def learned():
    """Past sales are only read again when a file changes."""
    on = (storage.fingerprint(), storage.settings()["week"])
    kept = st.session_state.get("day_learned")
    if not kept or kept[0] != on:
        kept = st.session_state["day_learned"] = (on, dt.pattern())
    return kept[1]


def act(change, note: str | None = None) -> None:
    """Make a change and draw the page again with fresh tables. If it can't be done, nothing is saved."""
    try:
        change()
    except ValueError as e:
        st.session_state["day_error"] = str(e)
    else:
        if note:
            st.session_state["day_note"] = note
    st.session_state["day_version"] += 1
    st.rerun()


def about(total, last_year, p, year: int, w: pd.DataFrame) -> None:
    """What the suggestion stands on."""
    parts = []
    if last_year:
        parts.append(f"The last 12 months sold **฿{last_year:,.0f}**" + (f", so this target is {total / last_year - 1:+.0%}." if total else "."))
    span = f"{p.first:%b %Y} to {p.last:%b %Y}" if p.first is not None else ""
    if p.source == "days":
        parts.append(f"The split follows your receipts of {span}: month, weekday and holidays.")
    elif p.source == "weeks":
        parts.append(f"The split follows your weekly sales of {span} for months and big holidays. Weekly sales don't show which days are busy, so "
                     "weekends start from a guess. Import receipts in the tab Past sales to replace it with your own pattern.")
    else:
        parts.append("There are no past sales yet, so months are equal and weekends start from a guess.")
    if p.source != "none" and storage.is_example("weekly_sales") and p.source == "weeks":
        parts.append("These are the invented example sales.")
    missing = [m for m in range(1, 13) if m not in p.month]
    if p.source != "none" and missing:
        parts.append("No sales seen in " + ", ".join(f"{pd.Timestamp(2000, m, 1):%b}" for m in missing) + ": counted as average months.")
    st.caption(" ".join(parts))
    if w["event"].isna().all():
        st.warning(f"The holiday list has no days in {year}. Add them in the tab Thai holidays, then suggest again.")


def editor(t: pd.DataFrame, w: pd.DataFrame, year: int, daily, version: int) -> None:
    st.altair_chart(chart(t, w), width="stretch")
    how = st.segmented_control("When I type a number", [SHARE, CHANGE], default=SHARE, required=True, key="day_how",
                               help="Keep the total: after a day, the other days of that month share the difference. After a month, the other "
                               "months do. Numbers you typed before stay. Change the total: nothing else moves, so the year goes up or down.")
    keep = how == SHARE
    left, right = st.columns([1, 1.25])
    money = lambda name, **more: st.column_config.NumberColumn(name, format="localized", **more)
    with left:
        st.markdown(f"**By month** · {year} total ฿{t['target'].sum():,.0f}")
        months = dt.month_table(t, w)
        new = st.data_editor(months, hide_index=True, width="stretch", height=458, key=f"day_months_{year}_{version}",
                             disabled=["month", "share", "yours", "events"], column_config={
            "month": "Month", "target": money("Target ฿", min_value=0, step=1, help="Click to change. Empty it to go back to the suggestion"),
            "share": st.column_config.NumberColumn("Share", format="%.1f%%"),
            "yours": st.column_config.TextColumn("Typed by you"), "events": "Holidays"})
        if change := dt.moved(months, new):
            act(lambda: storage.save_daily_targets(change_months(t, change, w["weight"], keep), year))
    with right:
        week = pd.Timestamp(storage.settings()["week"])
        text, pick = st.columns([1, 1.6], vertical_alignment="center")
        month = pick.selectbox("Month", range(1, 13), week.month - 1 if week.year == year else 0, label_visibility="collapsed",
                               format_func=lambda m: f"{pd.Timestamp(year, m, 1):%B %Y}", key=f"day_month_{year}")
        text.markdown(f"**By day** · ฿{t.loc[t.index.month == month, 'target'].sum():,.0f}")
        days = dt.day_table(t, w, month, daily)
        new = st.data_editor(days, hide_index=True, width="stretch", height=420, key=f"day_days_{year}_{month}_{version}",
                             disabled=["date", "day", "event", "yours", "last_year"], column_config={
            "date": st.column_config.DateColumn("Date", format="D MMM YYYY"), "day": "Day", "event": "Holiday",
            "target": money("Target ฿", min_value=0, step=1, help="Click to change. Empty it to go back to the suggestion"),
            "yours": st.column_config.TextColumn("Typed by you"),
            "last_year": money("Last year ฿", help="The same weekday, 52 weeks earlier")})
        if change := dt.moved(days, new):
            act(lambda: storage.save_daily_targets(change_days(t, change, w["weight"], keep), year))
    st.caption("Changes are saved as you type. You can also paste a column from Excel into Target.")


def chart(t: pd.DataFrame, w: pd.DataFrame) -> alt.LayerChart:
    df = pd.DataFrame({"date": t.index, "target": t["target"].to_numpy(), "day": [DAYS[d.weekday()] for d in t.index],
                       "event": w["event"].fillna("").to_numpy()})
    df["kind"] = ["Ordinary day" if not e or e.startswith(BEFORE) else "Holiday" for e in df["event"]]
    tip = [alt.Tooltip("date:T", title="Date", format="%d %b %Y"), alt.Tooltip("day:N", title="Day"), alt.Tooltip("event:N", title="Holiday"),
           alt.Tooltip("target:Q", title="Target ฿", format=",")]
    base = alt.Chart(df).encode(x=alt.X("date:T", title=None, axis=alt.Axis(format="%b", tickCount="month", grid=False)),
                                y=alt.Y("target:Q", title="Target per day (฿)", axis=alt.Axis(format="~s")), tooltip=tip)
    bars = base.mark_bar(size=2.4).encode(color=alt.Color("kind:N", title=None, scale=alt.Scale(
        domain=["Ordinary day", "Holiday"], range=[BLUE, ORANGE]), legend=alt.Legend(orient="top")))
    return bars.properties(height=210)


def factors(w: pd.DataFrame, p, year: int, version: int) -> None:
    """The multipliers behind the suggestion. They count the next time the year is suggested."""
    with st.expander("How the suggestion is made, and change how busy days are"):
        st.markdown("Target of a day = year target × its share, and the share comes from **month × weekday × holiday**. "
                    "Change a number here, then press **Suggest again** above. Empty it to go back.")
        own = dt.typed()
        week = pd.DataFrame({"name": DAYS, "x": [round(w.loc[w.index.weekday == n, "weekday"].iloc[0], 2) for n in range(7)],
                             "from": ["you" if d in own.get("weekday", {}) else "past sales" if p.source == "days" else "a guess" for d in DAYS]},
                            index=DAYS)
        # Each holiday once: the same one can count differently on a Tuesday and a Saturday.
        g = w[w["event"].notna()].groupby("event", sort=False)
        event = pd.DataFrame({"name": list(g.groups), "days": [", ".join(f"{d.day} {d:%b}" for d in x.index) if len(x) < 5 else
                                                               f"{x.index[0].day} {x.index[0]:%b} to {x.index[-1].day} {x.index[-1]:%b}" for _, x in g],
                              "x": g["event_x"].mean().round(2).to_numpy(), "from": g["event_source"].first().to_numpy()}, index=list(g.groups))
        number = st.column_config.NumberColumn("×", min_value=0.0, max_value=20.0, format="%.2f")
        left, right = st.columns([1, 2])
        for side, table, group, name in ((left, week, "weekday", "Weekday"), (right, event, "event", "Holiday")):
            new = side.data_editor(table, hide_index=True, width="stretch", key=f"day_{group}_{year}_{version}",
                                   disabled=["name", "days", "from"], column_config={
                "name": name, "x": number, "from": "From", "days": "Days"})
            if change := dt.moved(table, new, "x"):
                def save(change=change, group=group):
                    for k, x in change.items():
                        dt.keep_typed(group, k, x)
                act(save, "Saved. Press Suggest again to use it in the split.")
        st.caption("Weekday × compares with an average day, holiday × with the same weekday without the holiday. A holiday that past sales don't show "
                   "yet counts like a Sunday. Campaigns are not in the split: raise their days by hand.")


def upload(t, w: pd.DataFrame, year: int, version: int) -> None:
    with st.expander("Upload your own daily targets, or download these", expanded=False):
        st.markdown("Excel or CSV with the columns `date` and `target`, one row per day. Dates as 2027-03-01 or 1/3/2027 (day first). "
                    "Days that are not in the file stay as they are, and other columns are ignored.")
        rows = t if t is not None else pd.DataFrame({"target": ""}, index=w.index)
        st.download_button("Download as CSV" if t is not None else f"Download an empty file for {year}", dt.csv(rows, w),
                           f"daily_targets_{year}.csv", "text/csv", key="day_download", help="Edit it in Excel and upload it back")
        file = st.file_uploader("Daily targets", type=["csv", "xlsx"], key=f"day_file_{version}")
        if file is None:
            return
        try:
            file.seek(0)
            new = storage.read_daily_targets(file, file.name)
        except Exception as e:                          # a broken or protected workbook can fail in many ways
            st.error(f"Can't use this file: {e}")
            return
        st.markdown(f"**{len(new):,} days**, {new.index.min():%d %b %Y} to {new.index.max():%d %b %Y}, ฿{new['target'].sum():,.0f} in total.")
        if st.button("Use these targets", type="primary", key="day_use"):
            act(lambda: storage.save_daily_targets(new), f"{len(new):,} days uploaded.")
