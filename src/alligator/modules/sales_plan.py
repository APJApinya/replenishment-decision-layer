"""Weekly Sales Plan. For the manager first: the money, the decisions of this week and the stock.
Then the weekly plan, which can be typed in, and one tool at a time below it for the planner.

In the style of Uniqlo's Hanbai Keikaku (sales plan). The layout is still our own guess.
"""
from __future__ import annotations

import hashlib
import pickle

import altair as alt
import pandas as pd
import streamlit as st

from alligator import advice, day_targets, edit_grid, items, outlook, planning, rules, storage
from alligator.modules.replenishment import campaign_status, refresh_sheet, the_plan, tiles
from rdl.actions import NEW_COLOR
from rdl.campaigns import estimate_uplift

BACK, AHEAD, MAX_AHEAD = 4, 8, 26              # weeks shown at first, and the furthest forecast
MAX_ITEMS = 30                                  # in the weekly grid
STATUS = {"out": outlook.RUNNING_OUT, "low": outlook.LOW, "over": outlook.TOO_MUCH, "enough": outlook.ENOUGH}
ICON = {outlook.RUNNING_OUT: "🔴", outlook.LOW: "🟡", outlook.TOO_MUCH: "🟣", outlook.ENOUGH: "🟢"}
BLUE, ORANGE, AQUA, GRAY, INK = "#257de0", "#f47230", "#00b894", "#9c9c9c", "#666666"
TOP = 5                                         # decisions shown
TREND, REACH, DISCOUNT, CELLS, HOW = PANELS = ["Sales trend", "Reach the target", "What a discount does",
                                               "Change many cells", "How it is calculated"]


def show() -> None:
    s = storage.settings()
    week = pd.Timestamp(s["week"])
    try:
        weekly, arrivals, prices, holidays = (storage.load(n) for n in (*storage.OUTLOOK, "holidays"))
    except ValueError as e:
        st.error(f"Can't read the weekly tables: {e}")
        st.stop()
    done = items.add_money(items.with_items(outlook.past(weekly, week), prices))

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
    warnings(done, lines, campaigns, holidays, prices, week, end)
    # One week more than shown, because week cover looks at the week after.
    weeks = (end - week).days // 7 + 2
    factor = outlook.factors(done, lines, campaigns, holidays, week, weeks, storage.revised("factors"),
                             items.decisions())
    typed = storage.revised("items")
    history = storage.load("plan_history")

    def run(plan, actions):
        return outlook.expected(lines, plan, campaigns, log, history, week, weeks, factor, arrivals, actions, typed)

    def trial(action):
        """Expected demand and sales in the period if this action were added, all products together."""
        actions = [*items.decisions(typed), action]
        first, _ = planning.apply_edits(planning.calculate(lines, campaigns, log, history, s["week"], actions=actions),
                                        storage.edits(s["week"]))
        out = run(first, actions)
        return out.loc[out["week"] <= end, ["plan", "sales"]].sum()

    ahead = items.add_prices(run(plan, items.decisions(typed)), prices, lines, campaigns, storage.actions(), typed)
    daily = day_targets.complete()
    ahead = outlook.fit_targets(ahead, daily)
    follow_daily(ahead[ahead["week"] <= end])

    def body():
        mine = filters(ahead)
        if mine.empty:
            st.info("Nothing matches.")
            return
        whole = ahead[ahead["item"].isin(mine["item"])]             # every store of the items shown
        limit = rules.config()["stock"]["too_much_weeks"]
        of_mine = done[done["key"].isin(mine["key"])]
        with st.container(key="card_money"):
            money_section(outlook.by_week(of_mine, mine, ahead, start, end), whole[whole["week"] <= end], end, s["gp_target"])
        todo = advice.problems(whole, end, limit)
        with st.container(key="card_decide"):
            decisions(todo, s["week"])
            if len(whole) > len(mine):
                st.caption("Decisions look at every store of these items, because they share the DC's stock.")

        with st.container(key="card"):
            head, box = st.columns([3, 2], vertical_alignment="bottom")
            head.subheader("Stock situation")
            view = box.segmented_control("Show stock by", list(outlook.VIEWS), default="Product + color",
                                         required=True, key="outlook_view", width="stretch")
            by = outlook.VIEWS[view]
            state = outlook.situation(of_mine, mine, start, end, by, whole, limit)
            count = state["status"].value_counts()
            tiles({k: (name, count.get(name, 0)) for k, name in STATUS.items()}, "outlook_tile")
            tile = st.session_state.get("outlook_tile")
            if tile in STATUS:
                state = state[state["status"] == STATUS[tile]].reset_index(drop=True)
            if state.empty:
                st.info("Nothing matches. Click the box again to show everything.")
                return
            picked = situation_table(state, by, end, limit)
        shown = state if picked is None else state.iloc[[picked]]
        name = ", ".join(shown.iloc[0][by]) if len(shown) == 1 else f"all {len(shown)} rows added up"
        keep = [k for ks in shown["keys"] for k in ks]
        past, mine = done[done["key"].isin(keep)], ahead[ahead["key"].isin(keep)]
        table = outlook.by_week(past, mine, ahead, start, end).join(factor)
        used = lines[outlook.keys(lines).isin(keep)]
        table["campaigns"] = pd.Series(outlook.campaigns_by_week(used, campaigns, table.index))
        coming = mine[mine["week"] <= end]
        whole = ahead[ahead["item"].isin(coming["item"]) & (ahead["week"] <= end)]

        with st.container(key="card_plan"):
            text, button = st.columns([5, 1.2], vertical_alignment="bottom")
            text.subheader(f"Weekly sales plan: {name}")
            text.caption("Blue columns are forecast. **Click an underlined number to change it**, then press Enter. Empty it to "
                         "go back to the suggestion. Click a ▸ heading to see and change more.")
            kinds = list(coming["item"].unique())
            go = st.session_state.pop("grid_go", None)
            if len(kinds) > MAX_ITEMS:
                text.caption(f"Only {MAX_ITEMS} of {len(kinds)} items are listed. Use the filters above to see others.")
                # The item asked for is always one of them. The order stays, so a cell keeps its place.
                asked = st.session_state.get("grid_item")
                kinds = kinds[:MAX_ITEMS] if asked not in kinds[MAX_ITEMS:] else [*kinds[:MAX_ITEMS - 1], asked]
            each = outlook.by_item(past[past["item"].isin(kinds)], mine[mine["item"].isin(kinds)], ahead, start, end)
            edit = editable(coming, whole, typed, kinds) | {outlook.TOTAL: editable_total(table)}
            edit_grid.show(outlook.grid(table, each, edit, notes(todo)), st.session_state.get("target_version", 0), "weekly_grid",
                           lambda new: grid_changed(new, kinds, coming, whole, s["week"]), go)
            button.download_button("Download CSV", outlook.csv(table, each),
                                   f"sales_plan_{start:%Y-%m-%d}_{end:%Y-%m-%d}.csv", "text/csv", width="stretch")

        with st.container(key="card_more"):
            panel = st.segmented_control("More detail and tools", PANELS, default=TREND, required=True, key="panel")
            if panel == TREND:
                st.subheader(f"Sales trend and stock: {name}")
                charts(table)
            elif panel == REACH:
                st.subheader(f"Reach the target: {name}")
                every_store = set(ahead.merge(coming[["style", "color"]].drop_duplicates())["key"]) == set(keep)
                target_section(coming, table, factor, every_store, end)
                now = ahead.loc[ahead["week"] <= end, ["plan", "sales"]].sum()
                decide(coming, name, campaigns, log, now, trial)
            elif panel == DISCOUNT:
                st.subheader("What a discount does to sales")
                price_note(typed, s["week"])
                learned(list(whole.loc[whole["color"] != NEW_COLOR, "style"].unique()))
            elif panel == CELLS:
                st.subheader(f"Change many cells: {name}")
                plan_by_item(coming, whole, typed, s["week"])
            else:
                st.subheader(f"How it is calculated: {name}")
                how(mine, end)

    body()
    # Last, so that nothing above moves when it appears.
    before_and_after(ahead, end, s["week"], [done, lines, campaigns, log, prices, history, arrivals, holidays, daily])


# --- For the manager -----------------------------------------------------------

def money_section(table: pd.DataFrame, whole: pd.DataFrame, end, gp_target: float | None) -> None:
    coming = table[table["forecast"]]
    title, box = st.columns([5, 1.2], vertical_alignment="center")
    title.subheader(f"This plan: {advice.day(coming.index.min())} to {advice.day(end + pd.Timedelta(days=6))}")
    new = box.number_input("GP % target", 0.0, 100.0, None if gp_target is None else gp_target * 100, step=1.0, format="%.1f",
                           placeholder="Not set", help="Your goal for the whole period. Empty = no target")
    new = None if new is None else round(new / 100, 4)
    if new != gp_target:
        storage.save_settings(gp_target=new)
        st.rerun()
    st.html(f'<div class="kpi">{"".join(kpi(k, *v) for k, v in advice.money(table, gp_target).items())}</div>')
    if coming["last_year_value"].isna().any():
        st.caption("No sales value for all of these weeks last year. Fill in `price` for them on the Data page, tab Weekly sales.")
    target, sales = coming["target"].sum(), coming["sales"].sum()
    st.markdown(verdict(target, coming["plan"].sum(), sales, coming["lost"].sum()))
    price_warnings(whole)


def kpi(name: str, now, target, before) -> str:
    """One money box: the number, then how it compares."""
    share = name == "GP %"
    show = lambda x: "–" if x is None else f"{x:.1%}" if share else f"{x:,.0f}" if name == "Units" else f"฿{x:,.0f}".replace("฿-", "−฿")
    lines = []
    if target is None:
        lines.append("No GP % target yet" if name in ("GP %", "Gross profit") else "No target")
    elif now is not None:
        ok = now >= target - (0.0005 if share else 0.5)
        lines.append(f"{'🟢' if ok else '🔴'} Target {show(target)}: " + (
            f"{(now - target) * 100:+.1f} points" if share else f"{now / target:.0%} reached" if target else "none"))
    if before is None or now is None:
        lines.append("Last year: not known")
    else:
        lines.append(f"Last year {show(before)}: " + (f"{(now - before) * 100:+.1f} points" if share
                                                        else f"{now / before - 1:+.0%}" if before > 0 else ""))
    label = {"Units": "Units you can sell", "Sales value": "Sales value (with VAT)"}.get(name, name)
    return (f'<div><div class="n">{label}</div><div class="v">{show(now)}</div>'
            + "".join(f'<div class="r">{x}</div>' for x in lines) + "</div>")


def decisions(todo: list[dict], week: str) -> None:
    st.subheader("Decisions this week")
    if not todo:
        st.markdown("🟢 No item runs out, has too much stock or sells below cost in these weeks, and expected demand reaches the target.")
        return
    icon = {"out": "🔴", "over": "🟣", "loss": "🔴", "target": "🟠"}
    worth = {"out": "of sales lost", "over": "tied up, at cost", "loss": "lost on these sales", "target": "short of the target"}
    for n, p in enumerate(todo[:TOP]):
        text, buttons = st.columns([5, 1.2], vertical_alignment="center")
        amount = f"**฿{p['value']:,.0f}** {worth[p['kind']]} ({p['units']:,.0f} units)" if pd.notna(p["value"]) else \
            f"**{p['units']:,.0f} units**, no price known"
        text.markdown(f"{icon[p['kind']]} **{plain(p['text'])}.** {amount}  \n{plain(p['action'])}")
        if p["kind"] == "target":
            buttons.button("Decide how", key=f"do_{n}", width="stretch", on_click=go_to_panel, args=[REACH])
            continue
        buttons.button("Show in table", key=f"show_{n}", width="stretch", on_click=go_to_item, args=[p["item"]])
        if p.get("markdown"):
            buttons.button(f"Try {p['markdown']['discount']:.0%} off", key=f"try_{n}", width="stretch", on_click=try_markdown,
                           args=[p["item"], p["markdown"], week],
                           help="Puts the price in the plan and shows before and after. You can undo it")
    if len(todo) > TOP:
        st.caption(f"And {len(todo) - TOP} smaller. See the stock situation below.")


def notes(todo: list[dict]) -> dict:
    """What an item's heading in the grid says."""
    say = {"out": "🔴 runs out", "over": "🟣 too much stock", "loss": "🔴 sells below cost"}
    out = {}
    for p in todo:
        if p["item"]:
            text = say[p["kind"]] + (f" week of {advice.day(p['week'])}" if "week" in p else "")
            out.setdefault(p["item"].replace(" | ", ", "), []).append(text)
    return {k: ", ".join(v) for k, v in out.items()}


def plain(x) -> str:
    """Text without Markdown meaning."""
    return "".join("\\" + c if c in "\\`*_[]<>$#~" else c for c in str(x))


def follow_daily(ahead: pd.DataFrame) -> None:
    """Say that the targets come from the daily ones, and what was typed here on top."""
    weeks = ahead.groupby("week")["fitted"].any()
    if not weeks.any():
        return
    text = "**Sales targets follow your daily targets** on the Data page, per store, shared over the items by expected sales"
    text += "." if weeks.all() else f", in {weeks.sum()} of these {len(weeks)} weeks. The others have days without a daily target."
    if ahead["typed_target"].any():
        text += " Item targets you typed on this page stay as typed, so the total here can differ from your daily targets."
    st.caption(text)


def go_id() -> int:
    st.session_state["go_id"] = st.session_state.get("go_id", 0) + 1
    return st.session_state["go_id"]


def go_to_item(item: str) -> None:
    """Open the item in the grid. A box or a ticked row could be hiding it."""
    st.session_state["outlook_tile"] = None
    st.session_state["situation_version"] = st.session_state.get("situation_version", 0) + 1
    st.session_state["grid_item"] = item
    st.session_state["grid_go"] = {"id": go_id(), "fold": f"item {item.replace(' | ', ', ')}"}


def go_to_panel(panel: str) -> None:
    st.session_state["panel"] = panel
    st.session_state["grid_go"] = {"id": go_id(), "to": ".st-key-card_more"}


def try_markdown(item: str, m: dict, week: str) -> None:
    items.revise("price", {(f"{w:%Y-%m-%d}", item): m["price"] for w in m["weeks"]}, week)
    next_targets()


def rules_now() -> str:
    """The rules, without the discount levels: those are choices on this page."""
    s = storage.settings()
    return repr((s["rules"], s["channels"], s["one_shop"]))


def before_and_after(ahead: pd.DataFrame, end, week: str, data: list) -> None:
    """What the last change did, for all items, with a way back. It compares with the page as it was before,
    so it only shows while the period and the data stay the same."""
    now = {"on": (week, end, rules_now(), hashlib.md5(pickle.dumps([d.to_csv() for d in data])).hexdigest()),
           "choices": storage.choices(week), "totals": advice.totals(ahead, end)}
    old = st.session_state.get("plan_seen")
    if old and old["on"] == now["on"] and old["choices"] != now["choices"]:
        st.session_state["plan_change"] = None if st.session_state.pop("undone", False) else (old, now)
    elif not old or old["on"] != now["on"]:
        st.session_state["plan_change"] = None
    st.session_state["plan_seen"] = now
    change = st.session_state.get("plan_change")
    if not change:
        return
    old, now = change
    with st.container(key="card_change"):
        text, undo, close = st.columns([6, 1, 1], vertical_alignment="center")
        text.markdown(f"**Your last change, all items together.** {plain(advice.what_changed(old['choices'], now['choices']))}")
        undo.button("Undo", key="undo", width="stretch", on_click=take_back, args=[week, old["choices"]])
        close.button("Hide", key="hide_change", width="stretch", on_click=lambda: st.session_state.update(plan_change=None))
        st.html(f'<div class="ba">{"".join(compared(k, old["totals"][k], now["totals"][k]) for k in now["totals"])}</div>')


def compared(name: str, was: float, now: float) -> str:
    share, sign = name == "GP %", "฿" if name in ("Sales value", "Gross profit") else ""
    show = lambda x: "–" if pd.isna(x) else f"{x:.1%}" if share else f"{sign}{x:,.0f}"
    step = (now - was) * 100 if share else now - was
    moved = pd.notna(step) and abs(step) >= (0.05 if share else 0.5)
    diff = f"{step:+,.1f} points" if share else f"{step:+,.0f}"
    good = step > 0 if name != "Lost sales" else step < 0
    mark = "" if name in ("Sales target", "Stock left") else ("🟢 " if good else "🔴 ")
    if not moved and name in ("Lost sales", "Sales target"):
        return ""
    return f'<span>{name} <b>{show(now)}</b> <small>{f"{mark}{diff}, was {show(was)}" if moved else "no change"}</small></span>'


def take_back(week: str, choices: dict) -> None:
    storage.restore(week, choices)
    st.session_state["undone"] = True
    st.session_state["price_start_version"] = st.session_state.get("price_start_version", 0) + 1
    st.session_state["action_version"] = st.session_state.get("action_version", 0) + 1
    next_targets()


def warnings(done, lines, campaigns, holidays, prices, week, end) -> None:
    if not done["week"].eq(week - outlook.WEEK).any():
        st.warning("The weekly sales table has no sales for the week before the one you are planning, so the "
                   "trend has a gap. Add it on the Data page, tab Weekly sales.")
    if holidays.empty or holidays["date"].max() < f"{end:%Y-%m-%d}":
        st.warning("The holiday list ends before the last week you picked. Add the missing holidays on the Data "
                   "page, tab Thai holidays.")
    wrong = items.wrong_category(lines, prices, campaigns)
    if wrong:
        st.warning("Check these campaigns, because they lift the wrong category: " + "; ".join(wrong)
                   + ". Change campaign_id or later_campaigns on the Data page.")
    later = {c for text in lines["later_campaigns"].dropna() for c in outlook.campaign_list(None, text)}
    unknown = later - set(campaigns["campaign_id"])
    if unknown:
        st.warning(f"Not in the campaign sheet, so not counted: {', '.join(sorted(unknown))} "
                   "(later_campaigns on the Data page).")


def filters(ahead: pd.DataFrame) -> pd.DataFrame:
    for col, (label, field) in zip(st.columns(3), {"Product": "style", "Color": "color", "Store": "store"}.items()):
        chosen = col.multiselect(label, sorted(ahead[field].unique()), key=f"outlook_{field}", placeholder="All")
        if chosen:
            ahead = ahead[ahead[field].isin(chosen)]
    return ahead


def situation_table(state: pd.DataFrame, by: list[str], end, limit: float) -> int | None:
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
                                              "target stock. Too much: more is left at the end than sells in "
                                              f"{limit:g} ordinary weeks. Enough: none of these"),
        **{f: names[f] for f in by},
        "runs_out": st.column_config.TextColumn("runs out week of", help="First week a store can't sell its full demand"),
        "short_in": st.column_config.TextColumn("short in", help="Which colors or stores lose sales in the period"),
        "lost": n("lost sales", "Expected demand that can't be sold because the store has no stock"),
        "too_much": n("too many units", f"Left at the end of the period, beyond what sells in {limit:g} more ordinary weeks"),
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
    tick, weeks, more = st.columns([4, 1.4, 1.2], vertical_alignment="center")
    tick.caption("Tick a row to see only that one in the weekly plan below. Without a tick, all rows are added up.")
    new = weeks.number_input("Too much stock: lasts over … weeks", 1, 52, int(limit), key="too_much_weeks",
                             help="Counted from the end of the period, at ordinary sales without campaigns")
    if new != limit:
        storage.save_settings(too_much_weeks=int(new))
        st.rerun()
    if not more.toggle("More columns", key="more_columns"):
        fields = {k: v for k, v in fields.items() if k in ("status", *by, "runs_out", "short_in", "lost", "too_much", "trend",
                                                           "forecast_sales", "cover")}
    # A new table when the rows change, so a tick never points at another row.
    event = st.dataframe(view[list(fields)], hide_index=True, width="stretch", column_config=fields,
                         height=min(38 + 35 * len(view), 400), on_select="rerun", selection_mode="single-row",
                         key=f"outlook_{st.session_state.get('situation_version', 0)}_{hash(tuple(sorted(state['key'])))}", row_height=35)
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
    st.caption("Type the target of one week in the table above, row Sales target. Trend × and Holiday × are there too, "
               "under Factors behind the forecast.")
    total, split, reset, clear = st.columns([1.6, 1.4, 1.4, 1.8], vertical_alignment="bottom")
    new = total.number_input("Total target for these weeks", min_value=0, value=int(round(target)), step=1,
                             key=f"total_{st.session_state.get('target_version', 0)}_{hash((*t.index, *coming['key'].unique()))}_{target:.0f}")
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
            "- A **target** is your goal. It does not change the expected demand or what the DC ships. To sell more, "
            "decide what to do about the gap below.")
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
        parts.append(f"**{above:,.0f}** because the target is higher than expected demand. For that part, "
                     "shipping more does not help: decide below what will")
    return f"🔴 **{target - sales:,.0f} short of the target**: " + ", and ".join(parts) + "."


def next_targets() -> None:
    st.session_state["target_version"] = st.session_state.get("target_version", 0) + 1


def keep_targets(targets: dict) -> None:
    storage.save_revised("targets", targets)
    next_targets()
    st.rerun()


# --- How to reach the target ---------------------------------------------------

KINDS = {"New items": "new", "Campaign or promotion": "campaign", "Store layout": "layout"}


def decide(coming: pd.DataFrame, name: str, campaigns, log, now: pd.Series, trial) -> None:
    """Ask what will bring the extra sales, show what it would add, and keep the choice."""
    actions = storage.actions()
    lines = coming[coming["color"] != NEW_COLOR]
    short = coming["target"].sum() - coming["plan"].sum()
    if short > 0:
        st.markdown(f"#### How will you sell the extra {short:,.0f}?")
    elif not actions:
        return
    else:
        st.markdown("#### Your actions to sell more")
    for i, a in enumerate(actions):
        text, button = st.columns([6, 1], vertical_alignment="center")
        text.markdown(describe(a))
        if button.button("Remove", key=f"remove_{i}_{len(actions)}", width="stretch"):
            keep_actions(actions[:i] + actions[i + 1:])
    if lines.empty:
        st.caption("Pick one of your existing products, or all rows, to add an action.")
        return
    with st.expander("Add an action", expanded=short > 0 and not actions):
        version = st.session_state.get("action_version", 0)
        kind = KINDS[st.segmented_control("What will you do?", list(KINDS), default="Campaign or promotion",
                                          required=True, key=f"kind_{version}")]
        weeks = list(lines["week"].drop_duplicates())
        a, b = st.columns(2)
        start = a.selectbox("First week", weeks, format_func=lambda w: f"{w.day} {w:%b %Y}", key=f"start_{version}",
                            index=min(1, len(weeks) - 1))
        n = b.number_input("For how many weeks", 1, 26 if kind != "campaign" else 8, 2 if kind == "campaign" else 8,
                           key=f"weeks_{kind}_{version}")
        action = {"kind": kind, "start": f"{start:%Y-%m-%d}", "weeks": int(n)}
        if kind == "new":
            action |= new_item_form(version, short, coming)
        else:
            lines, covers = covered(lines, name, version)
            during = lines[(lines["week"] >= start) & (lines["week"] < start + n * outlook.WEEK)]
            plan = during["plan"].sum()
            if short > 0 and plan > 0:
                st.caption(f"To close the gap alone, sales of {covers} must reach **× {1 + short / plan:.2f}** on average "
                           "in these weeks.")
            action |= {"keys": sorted(lines["key"].unique()), "label": covers}
            action |= (campaign_form(version, action, log, campaigns, lines) if kind == "campaign" else
                       layout_form(version))
        ready = bool(action["name"]) and bool(kind == "new" or action["keys"]) and (kind != "new" or (action["sales"] > 0 and action["units"] > 0)) \
            and not (kind != "new" and action["impact"] == 1 and action.get("facing", 1) == 1)
        if ready:
            preview(trial(action) - now)
        if st.button("Add to the plan", type="primary", disabled=not ready, key=f"add_{version}"):
            keep_actions([*actions, action])


def covered(lines: pd.DataFrame, name: str, version: int) -> tuple[pd.DataFrame, str]:
    """Let a campaign or layout touch only some categories or items."""
    a, b = st.columns(2)
    groups = sorted(lines["category"].dropna().unique())
    chosen = a.multiselect("Product categories it covers", groups, key=f"covers_{version}_{hash(tuple(groups))}",
                           placeholder="All", disabled=not groups)
    if chosen:
        lines = lines[lines["category"].isin(chosen)]
    options = list(lines["item"].unique())
    one = b.multiselect("Items it covers", options, key=f"covers_item_{version}_{hash(tuple(options))}",
                        placeholder="All in these categories", format_func=lambda i: i.replace(" | ", ", "))
    if one:
        lines = lines[lines["item"].isin(one)]
    label = ", ".join(i.replace(" | ", " ") for i in one) or ", ".join(chosen) or name.removesuffix(" added up")
    return lines, label


def preview(extra: pd.Series) -> None:
    demand, sales = round(extra["plan"]), round(extra["sales"])
    text = f"Adds **{demand:,} expected demand** and **{sales:,} sales you can make** in the period."
    if demand > sales:
        text += f" The other {demand - sales:,} can't be sold because the stock runs out."
    st.markdown(("🟢 " if sales >= demand > 0 else "🟡 ") + text)


def new_item_form(version: int, short: float, coming: pd.DataFrame) -> dict:
    a, b, c = st.columns(3)
    name = a.text_input("Name of the new item", key=f"new_name_{version}").strip()
    sales = b.number_input("Extra sales a week, all stores", 0, step=10, key=f"new_sales_{version}",
                           help="Leave out sales it would take from your other items")
    units = c.number_input("Units you will buy", 0, step=50, key=f"new_units_{version}",
                           help="They must be at the DC the week before the first week")
    taken = set(coming["style"]) | set(storage.load("lines")["style"]) | {x["name"] for x in storage.actions()}
    if name in taken:
        st.error("There is already an item or action with this name.")
        name = ""
    a, b = st.columns(2)
    price = a.number_input("Full price, with VAT", 0.0, key=f"new_price_{version}", help="For GP %. Can be left at 0")
    cost = b.number_input("Cost, without VAT", 0.0, key=f"new_cost_{version}", help="For GP %. At 0 it is estimated")
    st.caption("A new item gets its own row in the stock situation, and counts in the total of all rows.")
    return {"name": name, "sales": int(sales), "units": int(units), "price": price, "cost": cost}


def campaign_form(version: int, action: dict, log: pd.DataFrame, campaigns: pd.DataFrame, lines: pd.DataFrame) -> dict:
    a, c = st.columns(2)
    kinds, groups = sorted(campaigns["type"].dropna().unique()), lines["category"].dropna().unique()
    kind = a.selectbox("Type", kinds, key=f"camp_type_{version}", accept_new_options=True)
    discount = c.number_input("Discount %", 0, 90, 0, step=5, key=f"camp_discount_{version}")
    cfg = rules.config()["campaigns"]
    e = estimate_uplift({"type": kind, "category": groups[0] if len(groups) == 1 else "", "discount": discount / 100, "days": 7 * action["weeks"],
                         "month": pd.Timestamp(action["start"]).month}, log, cfg)
    if e.source == "none":
        st.caption("No similar campaign has been measured, so type the impact you expect.")
    else:
        st.caption(f"Similar campaigns reached × {e.uplift:.2f} in week 1 ({', '.join(e.matches['campaign_id'])}, from "
                   f"× {e.low:.2f} to × {e.high:.2f}). You can type your own.")
    impact = st.number_input("Impact in week 1, × normal sales", 0.0, 30.0, round(float(e.uplift), 2), step=0.1,
                             key=f"camp_impact_{version}_{e.uplift:.4f}",
                             help=f"After week 1, {cfg['fade']:.0%} of the extra sales stay each week")
    return {"name": kind or "", "impact": float(impact), "fade": cfg["fade"], "discount": discount / 100}


def layout_form(version: int) -> dict:
    a, b = st.columns(2)
    facing = a.number_input("Change in facing %", -90, 500, 50, step=10, key=f"layout_facing_{version}",
                            help="More units on the shelf raises target stock, and so ship QTY")
    lift = b.number_input("Extra sales you expect %", -90, 500, 0, step=5, key=f"layout_lift_{version}")
    st.caption("The app has no measured layout changes, so the extra sales are your own estimate."
               + (" At 0% the stores hold more stock but sell the same." if lift == 0 else ""))
    return {"name": "Store layout", "impact": 1 + lift / 100, "facing": 1 + facing / 100}


def describe(a: dict) -> str:
    """One saved action in words."""
    first, end = pd.Timestamp(a["start"]), pd.Timestamp(a["start"]) + (a["weeks"] - 1) * outlook.WEEK
    when = f"week of {first.day} {first:%b}" + (f" to {end.day} {end:%b}" if a["weeks"] > 1 else "")
    safe = lambda x: "".join("\\" + c if c in "\\`*_[]<>$#~:" else c for c in str(x))
    if a["kind"] == "new":
        return (f"**New item: {safe(a['name'])}**, {when}: {a['sales']:,} a week, {a['units']:,} units bought. "
                "Once it is in the stores, add it on the Data page and remove it here")
    if a["kind"] == "campaign":
        off = f", {a['discount']:.0%} off" if a.get("discount") else ""
        return (f"**Campaign: {safe(a['name'])}**{off}, {when}, on {safe(a['label'])}: × {a['impact']:.2f} in week 1. "
                "Once it is in the campaign sheet and on the Data page, remove it here so it doesn't count twice")
    return (f"**Store layout**, {when}, on {safe(a['label'])}: facing {a['facing'] - 1:+.0%}, "
            f"sales {a['impact'] - 1:+.0%}")


def keep_actions(actions: list[dict]) -> None:
    storage.save_actions(actions)
    st.session_state["action_version"] = st.session_state.get("action_version", 0) + 1
    next_targets()
    st.rerun()


# --- Item by item --------------------------------------------------------------

FIELDS = {
    "Selling price": ("price", "%.2f", "Starts at full price, less the discount of a campaign that runs that week. "
                      "The same price counts in every store."),
    "Campaign ×": ("campaign", "%.2f", "Starts at the campaign sheet's impact for that week. Your own number counts in every "
                   "store, instead of the sheet's. The suggested target moves with it."),
    "Sales factor ×": ("factor", "%.2f", "Starts at the effect of the discount you typed (see What a discount does), or "
                       "1. Type your own when you know better: 1.2 = 20% more. It counts on top of trend, holiday "
                       "and campaign."),
    "Stock target": ("stock", "%.0f", "What all stores together should start the week with. The DC ships up to it. "
                     "Starts at expected demand + buffer + facing."),
    "Sales target": ("target", "%.0f", "Your goal in units, per item."),
}


def price_warnings(whole: pd.DataFrame) -> None:
    unknown = whole.loc[whole["full_price"].isna(), "item"].unique()
    if len(unknown):
        st.warning(f"No full price for {', '.join(unknown[:5]).replace(' | ', ' ')}"
                   + (f" and {len(unknown) - 5} more" if len(unknown) > 5 else "")
                   + ". Their sales are not in the sales value and GP %. Add them on the Data page, tab Items and prices.")
    known = storage.load("items").dropna(subset=["cost"])
    guess = [i for i in whole.loc[whole["full_price"].notna(), "item"].unique() if i not in set(items.item_of(known))]
    if guess:
        share = rules.config()["money"]["unknown_cost"]
        st.caption(f"Estimated cost, {share:.1%} of full price, for {', '.join(guess[:5]).replace(' | ', ' ')}"
                   + (f" and {len(guess) - 5} more" if len(guess) > 5 else "")
                   + ". GP % is only as good as this estimate. Add the cost on the Data page, tab Items and prices.")


def plan_by_item(coming: pd.DataFrame, whole: pd.DataFrame, typed: dict, week: str) -> None:
    """The same cells as in the weekly plan, one kind at a time, to paste many or reset them."""
    version = st.session_state.get("target_version", 0)
    choice = st.segmented_control("Type here to change", list(FIELDS), default="Selling price", required=True,
                                  key="item_field")
    field, form, about = FIELDS[choice]
    rows = coming if field == "target" else whole
    if field != "price":
        rows = rows[rows["color"] != NEW_COLOR]
    if rows.empty:
        st.caption("A new item has only a price here. Change its action above.")
        return
    cells = items.matrix(rows, field, typed)
    weeks = list(cells.columns)
    view = cells.set_axis([f"{w.day} {w:%b}" for w in weeks], axis=1)
    if field == "price":
        view.insert(0, "full price", rows.groupby("item", sort=False)["full_price"].first())
    if field in ("stock", "target"):
        view = view.round()
    names = [i.replace(" | ", ", ") for i in cells.index]
    view.insert(0, "item", names)
    fixed = [c for c in ("item", "full price") if c in view]
    name = f"items_{field}_{version}"
    st.data_editor(view.reset_index(drop=True), key=name, hide_index=True, width="stretch", disabled=fixed, row_height=35,
                   height=min(38 + 35 * len(view), 460), on_change=items_changed,
                   args=[name, field, weeks, list(cells.index), rows, week],
                   column_config={"item": st.column_config.TextColumn("item", pinned=True), **{
                       c: st.column_config.NumberColumn(c, format=form, min_value=0.0 if form == "%.2f" else 0,
                                                        step=None if form == "%.2f" else 1)
                       for c in view if c != "item"}})
    about_box, reset = st.columns([5, 1.2], vertical_alignment="center")
    about_box.caption(about + " Empty a cell to go back to the suggestion.")
    keys = {f"{w:%Y-%m-%d}" for w in weeks}
    if field != "target":
        yours = [(w, i) for w in keys for i in cells.index if field in typed.get(w, {}).get(i, {})]
        first_stock = field == "stock" and any(k.endswith(f" | {i}") and "target" in e for i in cells.index
                                               for k, e in storage.edits(week).items())
        if reset.button("Reset these", width="stretch", disabled=not (yours or first_stock),
                        help=f"Puts every {choice.lower()} shown here back to the suggestion"):
            items.revise(field, {(w, i): None for w in keys for i in cells.index}, week)
            next_targets()
            st.rerun()


def price_note(typed: dict, week: str) -> None:
    """Say what the typed discounts do to expected sales."""
    lifts = {k: x for k, (x, _) in items.price_factors(typed).items() if k[0] >= week}
    if not lifts:
        st.caption("A price at least 5% below full price raises expected sales. See by how much below. "
                   "On a campaign week it does not, because the campaign's impact already has its discount in it.")
        return
    show = [f"{i.replace(' | ', ' ')} {pd.Timestamp(w).day} {pd.Timestamp(w):%b} **× {x:.2f}**"
            for (w, i), x in sorted(lifts.items())]
    st.info("Your discounts raise expected sales: " + ", ".join(show[:6])
            + (f" and {len(show) - 6} more" if len(show) > 6 else "") + ". To use your own number, change Sales factor ×.")


def learned(products: list[str]) -> None:
    """The effect of a discount: where it starts, and what the user's own sales changed since."""
    effect = items.price_effect()
    seen, first = effect.seen, storage.learn_from()
    st.caption(f"{len(seen)} of your own discounts so far.")
    with st.container():
        st.markdown(
            "**Overall.** It starts at the numbers below, with a straight line between them. Type over them if you know better.")
        start = effect.cfg["start"]
        version = f"price_start_{st.session_state.get('price_start_version', 0)}"
        st.data_editor(pd.DataFrame([start.values()], columns=[f"{d:.0%} off" for d in start]), key=version,
                       hide_index=True, width="stretch", on_change=start_changed, args=[version, list(start)],
                       column_config={f"{d:.0%} off": st.column_config.NumberColumn(format="× %.2f", min_value=0.1,
                                                                                    max_value=30.0) for d in start})
        if st.button("Reset these levels", disabled=not storage.settings()["price_start"]):
            storage.save_settings(price_start={})
            st.session_state["price_start_version"] = st.session_state.get("price_start_version", 0) + 1
            st.rerun()
        product_table(products)
        st.markdown(
            f"**The overall numbers then follow your own results.** The start weighs as much as {effect.cfg['start_counts_as']} discount "
            "weeks of a big seller. Each discount week after the day below moves the numbers: first in the same category "
            "at a similar discount, other categories a little. It is worked out again whenever sales or campaign results "
            "change, so import new sales on the Data page, tab Past sales, or keep `price` filled in under Weekly sales.")
        if first is None:
            st.caption("Only invented example data is in, so nothing is learned from it.")
            return
        day = st.date_input("Learn from sales since", first, key=f"learn_{first:%Y%m%d}", format="DD/MM/YYYY",
                            help="Earlier sales are only shown for comparison")
        if day and pd.Timestamp(day) != first:
            storage.save_settings(learn_from=f"{day:%Y-%m-%d}")
            next_targets()
            st.rerun()
        if seen.empty:
            st.caption("No discounts since that day yet, so the engine uses the start.")
        else:
            seen_table(effect, True)
            miss, plain = effect.miss()
            st.caption(f"Check: guessing each of your discounts from the others is on average × {miss:.2f} off, against "
                       f"× {plain:.2f} with the start alone."
                       + (" With so few discounts, this can still change a lot." if len(seen) < 20 else ""))
        old = items.price_effect(before=True)
        if len(old.seen) and st.toggle(f"Compare with {len(old.seen):,} earlier discounts (not used)", key="old_discounts"):
            seen_table(old, False)


def product_table(products: list[str]) -> None:
    """A product can react more or less to a discount than the rest."""
    st.markdown("**By product.** Type over a level when a product reacts more or less than the rest, such as a hero "
                "product. Its other levels move along. Products you don't touch follow the overall numbers. It counts "
                "for every color and every week.")
    typed = storage.revised("product_effect")
    table = items.product_effects(products)
    levels = list(table.columns)
    names = [f"{d:.0%} off" for d in levels]
    view = table.set_axis(names, axis=1).rename_axis("product").reset_index()
    view["yours"] = [", ".join(f"{float(d):.0%}" for d in sorted(typed.get(p, {}), key=float)) for p in products]
    version = f"product_effect_{st.session_state.get('price_start_version', 0)}_{hash(tuple(products))}"
    st.data_editor(view, key=version, hide_index=True, width="stretch", disabled=["product", "yours"],
                   height=min(38 + 35 * len(view), 400), row_height=35, on_change=product_changed,
                   args=[version, products, levels], column_config={
        "yours": st.column_config.TextColumn("yours", help="The levels you typed. The others follow from them"),
        **{n: st.column_config.NumberColumn(format="× %.2f", min_value=0.1, max_value=30.0) for n in names}})
    text, button = st.columns([4, 1.4], vertical_alignment="center")
    text.caption("Empty a cell to go back to the overall number.")
    if button.button("Reset these products", width="stretch", disabled=not any(typed.get(p) for p in products)):
        storage.save_revised("product_effect", {p: v for p, v in typed.items() if p not in products})
        st.session_state["price_start_version"] = st.session_state.get("price_start_version", 0) + 1
        next_targets()
        st.rerun()


def product_changed(name: str, products: list, levels: list) -> None:
    key = {f"{d:.0%} off": f"{d:g}" for d in levels}
    for row, cells in st.session_state[name]["edited_rows"].items():
        keep_levels(products[int(row)], {key[column]: value for column, value in cells.items()})
    next_targets()


def seen_table(effect, used: bool) -> None:
    o = effect.overview()
    table = pd.DataFrame({
        "category": o["category"], "discount": [f"{a:.0%} to {b:.0%}" for a, b in zip(o["low"], o["high"])],
        "discount weeks": o["weeks"], "start": effect.start(o["discount"]), "sales went up": o["seen"]})
    if used:
        table["engine uses"] = o["used"]
    st.dataframe(table, hide_index=True, width="stretch", column_config={
        "start": st.column_config.NumberColumn(format="× %.2f"),
        "sales went up": st.column_config.NumberColumn(format="× %.2f", help="On average, against the full-price weeks "
                                                       "around it"),
        "engine uses": st.column_config.NumberColumn(format="× %.2f", help="After the start and similar discounts in "
                                                     "other categories")})
    seen = effect.seen
    each = seen.assign(week=[f"{w:%Y-%m-%d}" if pd.notna(w) else "" for w in seen["week"]],
                       discount=seen["discount"] * 100, item=seen["item"].str.replace(" | ", ", "))
    st.dataframe(each.sort_values("week", ascending=False), hide_index=True, width="stretch",
                 height=min(38 + 35 * len(each), 300), column_config={
        "discount": st.column_config.NumberColumn("discount", format="%.0f%%"),
        "normal": st.column_config.NumberColumn("normal sales a week", format="%.0f"),
        "lift": st.column_config.NumberColumn("sales went up", format="× %.2f")})


def start_changed(name: str, levels: list) -> None:
    typed = dict(storage.settings()["price_start"])
    for cells in st.session_state[name]["edited_rows"].values():
        for column, value in cells.items():
            key = f"{next(d for d in levels if f'{d:.0%} off' == column):g}"
            typed.pop(key, None) if value is None else typed.update({key: float(value)})
    storage.save_settings(price_start=typed)
    st.session_state["price_start_version"] = st.session_state.get("price_start_version", 0) + 1
    next_targets()


def items_changed(name: str, field: str, weeks: list, index: list, rows: pd.DataFrame, week: str) -> None:
    changed = {}
    at = {f"{w.day} {w:%b}": w for w in weeks}
    for row, cells in st.session_state[name]["edited_rows"].items():
        for column, value in cells.items():
            if column in at:
                changed[(f"{at[column]:%Y-%m-%d}", index[int(row)])] = value
    keep_cells(field, changed, rows, week)
    next_targets()


def keep_cells(field: str, changed: dict, rows: pd.DataFrame, week: str) -> None:
    """Save {(week, item): value or None} for one field."""
    if field == "target":
        targets = storage.revised("targets")
        for (w, item), value in changed.items():
            mine = rows[(rows["item"] == item) & (rows["week"] == pd.Timestamp(w))]
            targets = outlook.forget(targets, mine) if value is None else outlook.revise(
                targets, mine, {pd.Timestamp(w): int(value)})
            rows = outlook.add_targets(rows, targets)
        storage.save_revised("targets", targets)
    else:
        items.revise(field, changed, week)


# --- Typing in the grid --------------------------------------------------------

def editable(coming: pd.DataFrame, whole: pd.DataFrame, typed: dict, kinds: list[str]) -> dict:
    """What outlook.grid needs to make cells of each item editable."""
    here = whole[whole["item"].isin(kinds)]
    old = here[here["color"] != NEW_COLOR]
    tables = {"price": items.matrix(here, "price", typed)}
    if len(old):
        shown = coming[coming["item"].isin(old["item"])]
        tables |= {f: items.matrix(old, f, typed) for f in ("campaign", "factor", "stock")}
        tables["target"] = items.matrix(shown, "target", typed)
    full = here.groupby("item")["full_price"].first()
    tables["discount"] = ((1 - tables["price"].div(full, axis=0)) * 100).round(1)
    # A stock target is for all stores together, so it can't be typed while some are hidden.
    every = here.groupby("item")["key"].nunique() == coming.groupby("item")["key"].nunique().reindex(full.index)
    products = list(old["style"].unique())
    effects = items.product_effects(products) if products else None
    own_levels, targets = storage.revised("product_effect"), storage.revised("targets")
    edits = storage.edits(f"{here['week'].min():%Y-%m-%d}")
    out = {}
    for n, item in enumerate(kinds):
        cells, yours = {}, set()
        for field, t in tables.items():
            if item not in t.index or (field == "stock" and not every[item]):
                continue
            digits = 0 if field in ("stock", "target") else 2
            cells[field] = {w: round(x, digits) for w, x in t.loc[item].items() if pd.notna(x)}
            for w in cells[field]:
                name = f"{w:%Y-%m-%d}"
                mine = typed.get(name, {}).get(item, {})
                if ({"discount": "price"}.get(field, field) in mine
                        or field == "target" and any(k.endswith(f" | {item}") for k in targets.get(name, {}))
                        or field == "stock" and w == here["week"].min()
                        and any(k.endswith(f" | {item}") and "target" in e for k, e in edits.items())):
                    yours.add((field, w))
        style = item.split(" | ")[0]
        out[item.replace(" | ", ", ")] = {
            "id": n, "cells": cells, "yours": yours,
            "levels": effects.loc[style].to_dict() if style in products else {},
            "own": {float(d) for d in own_levels.get(style, {})}}
    return out


def editable_total(table: pd.DataFrame) -> dict:
    """The rows for all items together: the target, and the trend and holiday that count for every product."""
    coming, targets, factors = table[table["forecast"]], storage.revised("targets"), storage.revised("factors")
    cells = {"target": coming["target"].round().to_dict(),
             **{f: coming[f].iloc[1:].dropna().round(2).to_dict() for f in ("trend", "holiday")}}
    yours = {(f, w) for f in ("trend", "holiday") for w in cells[f] if f in factors.get(f"{w:%Y-%m-%d}", {})}
    return {"id": "all", "cells": cells, "yours": yours | {("target", w) for w in cells["target"] if table.at[w, "typed"]}}


def grid_changed(new: list[dict], kinds: list[str], coming: pd.DataFrame, whole: pd.DataFrame, week: str) -> None:
    for e in new:
        field, n, at = e["key"].split("|")
        if n == "all":
            keep_total(field, pd.Timestamp(at), e["value"], coming)
            continue
        item, value = kinds[int(n)], e["value"]
        if field == "level":
            keep_levels(item.split(" | ")[0], {at: value})
            continue
        if field == "discount":
            full = whole.loc[whole["item"] == item, "full_price"].iloc[0]
            field, value = "price", None if value is None else round(full * (1 - min(value, 100) / 100), 2)
        if value is not None and field in ("stock", "target"):
            value = int(round(value))
        keep_cells(field, {(at, item): value}, coming if field == "target" else whole, week)
    next_targets()


def keep_total(field: str, w: pd.Timestamp, value, coming: pd.DataFrame) -> None:
    if field == "target":
        targets = storage.revised("targets")
        storage.save_revised("targets", outlook.forget(targets, coming[coming["week"] == w]) if value is None else
                             outlook.revise(targets, coming, {w: int(round(value))}))
        return
    typed = storage.revised("factors")
    mine = typed.setdefault(f"{w:%Y-%m-%d}", {})
    mine.pop(field, None) if value is None else mine.update({field: float(value)})
    storage.save_revised("factors", typed)


def keep_levels(product: str, levels: dict) -> None:
    """Save a product's own discount effect, {"0.2": multiplier or None}."""
    typed = storage.revised("product_effect")
    mine = typed.setdefault(product, {})
    for d, value in levels.items():
        mine.pop(d, None) if value is None else mine.update({d: float(value)})
    storage.save_revised("product_effect", typed)
    st.session_state["price_start_version"] = st.session_state.get("price_start_version", 0) + 1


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
    with st.container():
        st.markdown(
            "1. **Expected demand** = normal sales × week change × price × campaign × your actions. The first week is the plan on the "
            "Allocation Recommendation page. Each later week starts from the normal sales of the week before, and the "
            "week change is how trend × holiday moves from one week to the next.\n"
            "2. **Delivered** = what the engine would send that week: target stock (expected demand + buffer + facing) − "
            "store stock, as long as the DC has units. The first week uses your ship QTY.\n"
            "3. **Sales you can make** = expected demand, but never more than the store holds.\n"
            "4. **Stock at end** = stock at start + delivered − sales. The next week starts with it.")
        keys = list(mine["key"].unique())
        line = keys[0] if one else st.selectbox("Show the numbers of one store line", keys)
        table = outlook.working(mine[mine["key"] == line], end)
        digits = {"Normal sales": 1, "× week change": 2, "× price": 2, "× your action": 2, "× campaign": 2}
        st.dataframe(table, hide_index=True, width="stretch", column_config={
            c: st.column_config.NumberColumn(c, format=f"%.{digits.get(c, 0)}f") for c in table.columns[1:]})
