"""Weekly Sales Plan: weekly targets, the sales trend and the stock over the weeks picked.

In the style of Uniqlo's Hanbai Keikaku (sales plan). The layout is still our own guess.
"""
from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

from alligator import outlook, planning, storage
from alligator.modules.replenishment import campaign_status, refresh_sheet, the_plan, tiles
from rdl.targets import growth

BACK, AHEAD, MAX_AHEAD = 8, 8, 26              # weeks shown at first, and the furthest forecast
STATUS = {"out": outlook.RUNNING_OUT, "low": outlook.LOW, "enough": outlook.ENOUGH}
ICON = {outlook.RUNNING_OUT: "🔴", outlook.LOW: "🟡", outlook.ENOUGH: "🟢"}
BLUE, ORANGE, AQUA, GRAY, INK = "#257de0", "#f47230", "#00b894", "#9c9c9c", "#666666"


def show() -> None:
    s = storage.settings()
    week = pd.Timestamp(s["week"])
    try:
        weekly, arrivals, holidays = (storage.load(n) for n in (*storage.OUTLOOK, "holidays"))
    except ValueError as e:
        st.error(f"Can't read the weekly tables: {e}")
        st.stop()
    done = outlook.past(weekly, week)

    title, a, b = st.columns([5, 1.6, 1.6], vertical_alignment="bottom")
    title.title("Weekly Sales Plan")
    label = lambda w: f"{w.day} {w:%b %Y}" + (" (this week)" if w == week else "")
    recent = done.loc[done["week"] >= week - 51 * outlook.WEEK, "week"]
    first = recent.min() if len(recent) else week
    begin = list(pd.date_range(first, week, freq=outlook.WEEK))
    until = list(pd.date_range(week, periods=MAX_AHEAD, freq=outlook.WEEK))
    start = a.selectbox("From week", begin, index=max(len(begin) - 1 - BACK, 0), format_func=label)
    end = b.selectbox("To week", until, index=AHEAD - 1, format_func=label)
    refresh_sheet()
    campaign_status()

    plan, campaigns, log, _ = the_plan()
    plan, _ = planning.apply_edits(plan, storage.edits(s["week"]))      # the Allocation page shows its warnings
    lines = storage.load("lines")
    warnings(done, lines, campaigns, holidays, week, end)
    # One week more than shown, because week cover looks at the week after.
    weeks = (end - week).days // 7 + 2
    factor = outlook.factors(done, lines, campaigns, holidays, week, weeks, storage.revised("factors"))
    ahead = outlook.forecast(lines, plan, campaigns, log, storage.load("plan_history"), week, weeks,
                             growth(factor), arrivals)
    ahead = outlook.add_targets(ahead, storage.revised("targets"))

    tile_box = st.container()
    mine, by = filters(ahead)
    state = outlook.situation(done, mine, start, end, by)
    count = state["status"].value_counts()
    with tile_box:
        tiles({k: (name, count.get(name, 0)) for k, name in STATUS.items()}, "outlook_tile")
    tile = st.session_state.get("outlook_tile")
    if tile in STATUS:
        state = state[state["status"] == STATUS[tile]].reset_index(drop=True)
    if state.empty:
        st.info("Nothing matches.")
        return

    st.subheader("Stock situation")
    picked = situation_table(state, by, end)
    shown = state if picked is None else state.iloc[[picked]]
    name = ", ".join(shown.iloc[0][by]) if len(shown) == 1 else f"all {len(shown)} rows added up"
    keep = [k for ks in shown["keys"] for k in ks]
    done, mine = done[done["key"].isin(keep)], ahead[ahead["key"].isin(keep)]
    table = outlook.by_week(done, mine, ahead, start, end)
    used = lines[outlook.keys(lines).isin(keep)]
    table["campaigns"] = pd.Series(outlook.campaigns_by_week(used, campaigns, table.index))

    coming = mine[mine["week"] <= end]
    with st.container(key="card"):
        st.subheader(f"Sales target by week: {name}")
        every_store = set(ahead.merge(coming[["style", "color"]].drop_duplicates())["key"]) == set(keep)
        target_section(coming, table, factor, every_store, end)
    with st.container(key="card_trend"):
        st.subheader(f"Sales trend and stock: {name}")
        charts(table)
    st.subheader(f"Weekly sales plan: {name}")
    st.html(outlook.grid(table))
    left, right = st.columns([5, 1.2])
    left.caption("Blue columns are forecast. Point at a row name to see what it means. "
                 "DC stock and its week cover are for every store together.")
    right.download_button("Download CSV", outlook.csv(table), f"sales_plan_{start:%Y-%m-%d}_{end:%Y-%m-%d}.csv",
                          "text/csv", width="stretch")
    how(mine, end)


def warnings(done, lines, campaigns, holidays, week, end) -> None:
    if not done["week"].eq(week - outlook.WEEK).any():
        st.warning("The weekly sales table has no sales for the week before the one you are planning, so the "
                   "trend has a gap. Add it on the Data page, tab Weekly sales.")
    if holidays.empty or holidays["date"].max() < f"{end:%Y-%m-%d}":
        st.warning("The holiday list ends before the last week you picked. Add the missing holidays on the Data "
                   "page, tab Thai holidays.")
    later = {c for text in lines["later_campaigns"].dropna() for c in outlook.campaign_list(None, text)}
    unknown = later - set(campaigns["campaign_id"])
    if unknown:
        st.warning(f"Not in the campaign sheet, so not counted: {', '.join(sorted(unknown))} "
                   "(later_campaigns on the Data page).")


def filters(ahead: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    cols = st.columns([1.6, 1, 1, 1], vertical_alignment="bottom")
    view = cols[0].segmented_control("Show stock by", list(outlook.VIEWS), default="Product + color",
                                     required=True, key="outlook_view", width="stretch")
    for col, (label, field) in zip(cols[1:], {"Product": "style", "Color": "color", "Store": "store"}.items()):
        chosen = col.multiselect(label, sorted(ahead[field].unique()), key=f"outlook_{field}", placeholder="All")
        if chosen:
            ahead = ahead[ahead[field].isin(chosen)]
    return ahead, outlook.VIEWS[view]


def situation_table(state: pd.DataFrame, by: list[str], end) -> int | None:
    """The rows, worst first. Returns the position of the one that was ticked, or None."""
    until = f"{end.day} {end:%b}"
    view = state.assign(status=state["status"].map(lambda x: f"{ICON[x]} {x}"),
                        runs_out=[f"{d.day} {d:%b}" if pd.notna(d) else "" for d in state["runs_out"]])
    n = lambda label, tip, f="%.0f": st.column_config.NumberColumn(label, help=tip, format=f)
    names = {"store": "store", "style": "product", "color": "color"}
    stores = "In the store now" if by == storage.LINE else "In all stores shown, now"
    fields = {
        "status": st.column_config.TextColumn("stock situation", help="Running out: sales are lost before the period "
                                              "ends. Getting low: no lost sales, but the DC can't fill a store to "
                                              "target stock. Enough: neither"),
        **{f: names[f] for f in by},
        "runs_out": st.column_config.TextColumn("runs out week of", help="First week a store can't sell its full demand"),
        "short_in": st.column_config.TextColumn("short in", help="Which colors or stores lose sales in the period"),
        "lost": n("lost sales", "Expected demand that can't be sold because the store has no stock"),
        "trend": st.column_config.LineChartColumn("sales trend", help="Actual then forecast sales, over the "
                                                  "weeks you picked", y_min=0, color="blue"),
        "last_week": n("last week sale", "Actual sales last week"),
        "target": n("sales target", f"From this week to the week of {until}"),
        "forecast_sales": n("can sell", f"Sales you can make from this week to the week of {until}"),
        "stock_now": n("store stock", stores), "dc_now": n("DC stock", "Shared by all stores"),
        "dc_arrivals": n("arriving at DC", "In the period, shared by all stores"),
        "closing": n(f"store stock end of {until}", "What is left in the stores after the last week"),
        "dc_closing": n(f"DC stock end of {until}", "What is left at the DC, for all stores"),
        "cover": n("wkcover then", ("Store stock" if by == storage.LINE else "Store and DC stock")
                   + " left ÷ the next week's expected demand", "%.1f")}
    if by == storage.LINE:
        fields.pop("short_in")
    # A new table when the rows change, so a tick never points at another row.
    event = st.dataframe(view[list(fields)], hide_index=True, width="stretch", column_config=fields,
                         height=min(38 + 35 * len(view), 400), on_select="rerun", selection_mode="single-row",
                         key="outlook_" + str(hash(tuple(sorted(state["key"])))), row_height=35)
    st.caption("Tick a row to see its own target, trend and weekly plan below. Without a tick, all rows shown "
               "are added up.")
    rows = event.selection.rows
    return rows[0] if rows and rows[0] < len(state) else None


# --- Sales target --------------------------------------------------------------

def target_section(coming: pd.DataFrame, table: pd.DataFrame, factor: pd.DataFrame, every_store: bool, end) -> None:
    t = outlook.target_table(coming, table, factor)
    target, sales, lost = t["target"].sum(), t["sales"].sum(), t["lost"].sum()
    boxes = st.columns(4 if every_store else 3)
    boxes[0].metric("Sales target", f"{target:,.0f}")
    boxes[1].metric("Sales you can make", f"{sales:,.0f}",
                    f"{sales / target:.0%} of target" if target else None, delta_color="off", delta_arrow="off")
    boxes[2].metric("Lost to empty stock", f"{lost:,.0f}")
    if every_store:
        boxes[3].metric("Stock you can sell from", f"{outlook.stock_available(coming, end):,.0f}",
                        help="In the stores, on the way, at the DC, and arriving at the DC before the last week")
    st.markdown(verdict(target, t["plan"].sum(), sales, lost))

    changed = f"targets_{st.session_state.get('target_version', 0)}"
    weeks = list(t.index)
    view = pd.DataFrame({
        "week": [f"{w.day} {w:%b}" for w in weeks], "holidays": t["holidays"], "campaigns": t["campaigns"],
        "trend": t["trend"], "holiday": t["holiday"], "campaign": t["campaign"], "plan": t["plan"],
        "target": t["target"], "typed": t["typed"].map({True: "✏️ yours", False: ""}), "sales": t["sales"],
        "gap": t["gap"], "reach": t["reach"] * 100}).reset_index(drop=True)
    view.loc[0, ["trend", "holiday"]] = None            # the first week comes from the Allocation page
    n = lambda label, tip, f="%.0f", **kw: st.column_config.NumberColumn(label, help=tip, format=f, **kw)
    st.data_editor(view, key=changed, hide_index=True, width="stretch", height=38 + 35 * len(view), row_height=35,
                   disabled=[c for c in view if c not in ("trend", "holiday", "target")],
                   on_change=targets_changed, args=[changed, weeks, coming],
                   column_config={
        "week": "week of", "holidays": st.column_config.TextColumn("Thai holidays", width=215),
        "campaigns": st.column_config.TextColumn("campaigns", width="small"),
        "trend": n("trend ×", "Sales against this week without holidays or campaigns. You can type here. "
                   "It counts for all products", "%.2f", min_value=0.0, max_value=20.0),
        "holiday": n("holiday ×", "The holiday's effect on the week. You can type here. It counts for all products",
                     "%.2f", min_value=0.0, max_value=20.0),
        "campaign": n("campaign ×", "From the campaign sheet, for the lines shown", "%.2f"),
        "plan": n("suggested", "Expected demand: normal sales × trend × holiday × price × campaign"),
        "target": n("sales target", "Your target. You can type here", min_value=0, step=1),
        "typed": st.column_config.TextColumn("", width=70),
        "sales": n("can sell", "Sales you can make: expected demand, but never more than the stores hold"),
        "gap": n("gap", "Can sell − sales target", "%+.0f"),
        "reach": n("% of target", "", "%.0f%%")})
    if st.session_state.pop("first_week_factor", False):
        st.warning("The first week's trend and holiday can't be changed here. Its plan comes from the Allocation "
                   "Recommendation page: change target_growth on the Data page.")

    total, split, reset, clear = st.columns([1.6, 1.4, 1.4, 1.8], vertical_alignment="bottom")
    new = total.number_input("Total target for these weeks", min_value=0, value=int(round(target)), step=1,
                             key=f"total_{changed}_{hash((*t.index, *coming['key'].unique()))}_{target:.0f}")
    if split.button("Split over the weeks", type="primary", width="stretch",
                    help="Shares the total over the weeks the way the suggestion does. Replaces the weeks you typed"):
        keep_targets(outlook.split_total(storage.revised("targets"), coming, int(new)))
    if reset.button("Use suggestion", width="stretch", disabled=not t["typed"].any(),
                    help="Removes your targets for the lines and weeks shown"):
        keep_targets(outlook.forget(storage.revised("targets"), coming))
    typed = storage.revised("factors")
    if clear.button("Reset trend and holiday ×", width="stretch", disabled=not any(typed.values()),
                    help="Back to the suggested multipliers, in every week"):
        storage.save_revised("factors", {})
        next_targets()
        st.rerun()
    with st.expander("Where the suggestion comes from"):
        st.markdown(
            "- **Trend**: follows half of how last year's sales moved over the same weeks, for all products together. "
            "Without last-year sales it uses the trend of the last 8 weeks, and lets it fade.\n"
            "- **Holiday**: last year's sales in the same holiday week, against the ordinary weeks around it. Songkran, "
            "New Year and Chinese New Year also count the shopping week before. If last year had a campaign in that "
            "week, its sales are in this number too, so correct it when needed.\n"
            "- **Campaign**: the impact in the campaign sheet, for the dates each campaign runs.\n"
            "- A **target** is your goal. It does not change the expected demand or what the DC ships.")
        why = t[["holidays", "holiday_source", "trend_source"]].iloc[1:]
        st.dataframe(why.set_axis([f"{w.day} {w:%b}" for w in why.index]).rename_axis("week of").rename(columns={
            "holidays": "Thai holidays", "holiday_source": "holiday × from", "trend_source": "trend × from"}),
            width="stretch")


def verdict(target: float, demand: float, sales: float, lost: float) -> str:
    """Can the target be reached, and if not, what stands in the way?"""
    if sales >= target:
        return f"🟢 **The target can be reached.** You can sell {sales:,.0f} against a target of {target:,.0f}."
    above = max(target - demand, 0)
    parts = []
    if lost and target > sales:
        parts.append(f"**{min(lost, target - sales):,.0f}** because stores run out of stock")
    if above:
        parts.append(f"**{above:,.0f}** because the target is higher than expected demand, so it needs a stronger "
                     "campaign, price or range")
    return f"🔴 **{target - sales:,.0f} short of the target**: " + ", and ".join(parts) + "."


def next_targets() -> None:
    st.session_state["target_version"] = st.session_state.get("target_version", 0) + 1


def keep_targets(targets: dict) -> None:
    storage.save_revised("targets", targets)
    next_targets()
    st.rerun()


def targets_changed(name: str, weeks: list, coming: pd.DataFrame) -> None:
    typed, new = storage.revised("factors"), {}
    clear = []
    for row, cells in st.session_state[name]["edited_rows"].items():
        w = weeks[int(row)]
        for field in ("trend", "holiday"):
            if field in cells and int(row) == 0:
                st.session_state["first_week_factor"] = True
            elif field in cells:
                mine = typed.setdefault(f"{w:%Y-%m-%d}", {})
                mine.pop(field, None) if cells[field] is None else mine.update({field: float(cells[field])})
        if "target" in cells:                               # an emptied cell goes back to the suggestion
            clear.append(w) if cells["target"] is None else new.update({w: int(cells["target"])})
    storage.save_revised("factors", typed)
    targets = outlook.forget(storage.revised("targets"), coming[coming["week"].isin(clear)])
    storage.save_revised("targets", outlook.revise(targets, coming, new))
    next_targets()


# --- Charts --------------------------------------------------------------------

def charts(table: pd.DataFrame) -> None:
    df = table.reset_index(names="week")
    # The forecast line starts at the last actual point, so the two parts join.
    last = df.index[~df["forecast"]].max() if (~df["forecast"]).any() else None
    ahead = df[df["forecast"] | (df.index == last)]
    parts = [df[~df["forecast"]].assign(series="Sales", part="Actual", value=lambda d: d["sales"]),
             ahead.assign(series="Sales", part="Forecast", value=ahead["sales"]),
             df.assign(series="Sales target", part="Target", value=df["target"]),
             df.assign(series="Last year", part="Last year", value=df["last_year"])]
    long = pd.concat([p[["week", "series", "part", "value"]] for p in parts]).dropna(subset="value")
    x = alt.X("week:T", title=None, scale=alt.Scale(padding=16),
              axis=alt.Axis(format="%-d %b", values=[int(w.timestamp() * 1000) for w in df["week"]],
                            grid=False, labelOverlap=True))
    axis = alt.Axis(gridColor="#e7e7e7", domain=False, ticks=False, labelColor=INK, tickCount=5, format=",.0f")
    names, tones = ["Sales", "Sales target", "Last year"], [BLUE, ORANGE, GRAY]
    room = lambda top: alt.Scale(domainMin=0, domainMax=max(float(top), 1) * 1.15)     # for the word Forecast
    lines = alt.Chart(long).mark_line(strokeWidth=2, strokeCap="round", strokeJoin="round").encode(
        x=x, y=alt.Y("value:Q", title=None, axis=axis, scale=room(long["value"].max())),
        color=alt.Color("series:N", scale=alt.Scale(domain=names, range=tones),
                        legend=alt.Legend(title=None, orient="top", labelColor=INK, symbolStrokeWidth=3)),
        strokeDash=alt.condition("datum.part == 'Forecast'", alt.value([5, 4]), alt.value([1, 0])),
        detail="part:N")
    tips = [alt.Tooltip("week:T", title="Week starting", format="%-d %b %Y")] + [
        alt.Tooltip(f"{f}:Q", title=t, format=",.0f") for f, t in [
            ("sales", "Sales"), ("target", "Sales target"), ("plan", "Expected demand"), ("last_year", "Last year"), ("lost", "Lost sales"),
            ("delivered", "Delivered to stores"), ("closing", "Store stock at end"), ("dc_closing", "DC stock at end")]]
    near = alt.selection_point(nearest=True, on="pointerover", fields=["week"], empty=False, clear="pointerout")
    cross = alt.Chart(df).mark_rule(color=INK, strokeWidth=1).encode(
        x=x, opacity=alt.condition(near, alt.value(.6), alt.value(0)), tooltip=tips).add_params(near)
    layers = [lines, cross]
    first = df.loc[df["forecast"], "week"].min()
    band = alt.Chart(pd.DataFrame({"a": [first - pd.Timedelta(days=3.5)], "b": [df["week"].max() + pd.Timedelta(days=3.5)],
                                   "t": ["Forecast"]}))
    shade = band.mark_rect(color="#eef5fd").encode(x="a:T", x2="b:T")
    word = band.mark_text(align="left", dx=6, dy=10, color=INK, fontSize=12).encode(
        x="a:T", y=alt.value(0), text="t")
    st.markdown("**Weekly sales** (units)")
    st.altair_chart(alt.layer(shade, *layers, word).properties(height=260), width="stretch")
    st.markdown("**Store stock at the end of each week** (units)")
    width = min(24, 520 / len(df))
    bars = alt.Chart(df.dropna(subset="closing")).mark_bar(
        color=AQUA, size=width, cornerRadiusTopLeft=4, cornerRadiusTopRight=4).encode(
        x=x, y=alt.Y("closing:Q", title=None, axis=axis, scale=room(df["closing"].max())), tooltip=tips)
    st.altair_chart(alt.layer(shade, bars, word).properties(height=180), width="stretch")
    lost = df["lost"].sum()
    if lost:
        w = df.loc[df["lost"] > 0, "week"].min()
        st.markdown(f"🔴 **{lost:,.0f} units of expected demand are lost** because stores run out, starting in the "
                    f"week of {w.day} {w:%b}.")


def how(mine: pd.DataFrame, end) -> None:
    one = mine["key"].nunique() == 1
    with st.expander("How the sales you can make are calculated", expanded=one):
        st.markdown(
            "1. **Expected demand** = normal sales × week change × price × campaign. The first week is the plan on the "
            "Allocation Recommendation page. Each later week starts from the normal sales of the week before, and the "
            "week change is how trend × holiday moves from one week to the next.\n"
            "2. **Delivered** = what the engine would send that week: target stock (expected demand + buffer + facing) − "
            "store stock, as long as the DC has units. The first week uses your ship QTY.\n"
            "3. **Sales you can make** = expected demand, but never more than the store holds.\n"
            "4. **Stock at end** = stock at start + delivered − sales. The next week starts with it.")
        keys = list(mine["key"].unique())
        line = keys[0] if one else st.selectbox("Show the numbers of one store line", keys)
        table = outlook.working(mine[mine["key"] == line], end)
        digits = {"Normal sales": 1, "× week change": 2, "× price": 2, "× campaign": 2}
        st.dataframe(table, hide_index=True, width="stretch", column_config={
            c: st.column_config.NumberColumn(c, format=f"%.{digits.get(c, 0)}f") for c in table.columns[1:]})
