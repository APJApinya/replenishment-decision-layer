"""Allocation Recommendation, Campaigns and Data."""
from __future__ import annotations

import time
from datetime import date

import pandas as pd
import streamlit as st

from alligator import items, planning, receipts, storage
from alligator.google_sheet import SheetError, check_key, read_sheet, sheet_id
from alligator.style import TILES

SHEET_SECONDS = 60          # how old the sheet copy may be before a page reads it again
GROUPS = {"Store": "store", "Product": "style", "Color": "color", "Item type": "item_type",
          "Campaign": "campaign_id"}


# --- Campaign sheet ----------------------------------------------------------

def refresh_sheet(force: bool = False) -> None:
    """Read the Google Sheet again when the copy is older than a minute. If that
    fails, keep the last good copy and say so."""
    s = storage.settings()
    if s["campaigns_from"] != "google":
        return
    if not force and time.time() - st.session_state.get("sheet_tried", 0) < SHEET_SECONDS:
        return
    st.session_state["sheet_tried"] = time.time()
    try:
        storage.save_campaigns(*read_sheet(s["sheet_link"], storage.key_path()), source="google")
        st.session_state["sheet_error"] = None
    except (SheetError, ValueError) as e:
        st.session_state["sheet_error"] = str(e)


def campaign_status() -> None:
    """Which campaigns the numbers use, with the link to open the sheet."""
    s = storage.settings()
    text = {"example": "Campaigns: **invented examples**. Connect your sheet on the Campaigns page.",
            "upload": f"Campaigns: **files you uploaded**, {s['read_at']}.",
            "google": f"Campaigns: **your Google Sheet**, read {s['read_at']}."}[s["campaigns_from"]]
    left, right = st.columns([4, 1], vertical_alignment="center")
    left.caption(text)
    if s["sheet_link"]:
        right.link_button("Open campaign sheet ↗", s["sheet_link"], width="stretch")
    if s["campaigns_from"] == "google" and st.session_state.get("sheet_error"):
        st.warning(f"The sheet could not be read, so these numbers use the copy from "
                   f"{s['read_at']}. {st.session_state['sheet_error']}")


def the_plan():
    """(lines, campaigns, log, week) for the chosen week, or a clear message."""
    week = storage.settings()["week"]
    try:
        campaigns, log = storage.load_campaigns()
        lines = planning.calculate(storage.load("lines"), campaigns, log,
                                   storage.load("plan_history"), week, actions=items.decisions())
        items.claim_stock(week, lines)
    except ValueError as e:
        st.error(f"Can't calculate the plan: {e}")
        st.stop()
    return lines, campaigns, log, week


# --- Allocation Recommendation -----------------------------------------------

def recommendation() -> None:
    title, week_box, button = st.columns([5, 2, 2], vertical_alignment="bottom")
    title.title("Allocation Recommendation")
    s = storage.settings()
    picked = week_box.date_input("Week starting", date.fromisoformat(s["week"]), format="YYYY-MM-DD")
    if picked and picked.isoformat() != s["week"]:
        storage.save_settings(week=picked.isoformat())
        st.rerun()
    update = button.button("Update New Data", type="primary", width="stretch",
                           help="Read the campaign sheet again and recalculate")
    refresh_sheet(force=update)
    campaign_status()

    plan, campaigns, log, week = the_plan()
    edits = storage.edits(week)
    df, warnings = planning.apply_edits(plan, edits)
    for w in warnings + st.session_state.pop("edit_warnings", []):
        st.warning(w)
    missing = df["missing_campaign"].dropna()
    if len(missing):
        st.warning(f"{len(missing)} line(s) use a campaign that is not in the campaign sheet "
                   f"({', '.join(sorted(missing.unique()))}), so they are planned without it. Add it "
                   "to the sheet, or pick another campaign for those lines on the Data page.")
    unknown = df.loc[df["uplift_source"] == "none", "campaign_id"].unique()
    if len(unknown):
        st.warning(f"No impact entered and no similar past campaign for {', '.join(unknown)}. "
                   "It counts as × 1 until you enter a Week 1 impact in the sheet.")

    masks = tile_masks(df)
    tiles({"ship": ("Lines to ship", masks["ship"].sum()), "units": ("Units to ship", df["ship"].sum()),
           "short": ("Lines short at DC", masks["short"].sum()),
           "campaign": ("Lines on campaign", masks["campaign"].sum()),
           "edited": ("Manual edits", masks["edited"].sum())})
    df, by = filters(df)
    if by:
        grouped_table(df, by)
    else:
        lines_table(df, week, edits)
        show_working(df, campaigns, log, week)


def tiles(content: dict, chosen: str = "tile") -> None:
    """Boxes {key: (label, value)} that filter the table. `chosen` is where the pick is kept."""
    on = st.session_state.get(chosen)
    with st.container(key="tiles"):
        for col, (k, (label, value)) in zip(st.columns(len(content)), content.items()):
            with col.container(key=f"tile_{k}" + ("_on" if on == k else "")):
                st.button(f"{label}  \n**{value:,.0f}**", key=f"button_{k}", on_click=pick_tile, args=[k, chosen],
                          width="stretch",
                          help="Click to show only these lines. Click again to show all.")


def pick_tile(k: str, chosen: str) -> None:
    st.session_state[chosen] = None if st.session_state.get(chosen) == k else k


def tile_masks(df: pd.DataFrame) -> dict:
    # Short at the DC: it can't fill the gap. A quantity the planner lowered is not that.
    short = (df["unmet"] > 0) & (df["dc_left"] < df["unmet"])
    return {"ship": df["ship"] > 0, "units": df["ship"] > 0, "short": short,
            "campaign": df["campaign_uplift"] != 1, "edited": df["edited"]}


def filters(df: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    on = []
    with st.expander("Filters and grouping"):
        cols = st.columns(len(GROUPS))
        for col, (label, field) in zip(cols, GROUPS.items()):
            chosen = col.multiselect(label, sorted(df[field].dropna().unique()), key=f"filter_{field}")
            if chosen:
                df = df[df[field].isin(chosen)]
                on.append(f"{label}: {', '.join(chosen)}")
        by = st.multiselect("Group rows by", list(GROUPS), key="group",
                            help="Adds the lines up, like Rows in an Excel pivot table. "
                                 "Leave empty to see and edit every line.")
    tile = st.session_state.get("tile")
    if tile in TILES:
        df = df[tile_masks(df)[tile]]
        on.append({"ship": "Lines to ship", "units": "Lines to ship", "short": "Lines short at DC",
                   "campaign": "Lines on campaign", "edited": "Manual edits"}[tile])
    if on:
        st.caption("Filters on: " + " · ".join(on))
    return df, [GROUPS[b] for b in by]


COLUMNS = {
    # field: (header, help, decimals)
    "store": ("store", None, None), "style": ("product", None, None), "color": ("color", None, None),
    "stock": ("current stock", "In the store plus on the way", 0),
    "cover_before": ("(before) wkcover", "Current stock ÷ this week's plan", 1),
    "campaign_uplift": ("campaign ×", "This week's impact from the campaign sheet, against sales "
                        "before the campaign. 1 = no campaign", 2),
    "plan": ("weekly sale", "Planned sales this week: normal sales × weekly target × price × campaign", 0),
    "buffer": ("buffer", "Extra stock for weeks that sell over plan", 0),
    "facing": ("facing", "Units needed to fill the shelf", 0),
    "target_stock": ("target stock", "weekly sale + buffer + facing. You can type here", 0),
    "need": ("need", "Target stock − current stock, never below 0", 0),
    "ship": ("ship QTY", "What the DC sends. You can type here, up to what the DC has left", 0),
    "unmet": ("unmet", "Need the DC could not cover", 0),
    "dc_left": ("DC left", "Units of this color left at the DC after all stores", 0),
    "cover_after": ("(after) wkcover", "(Current stock + ship QTY) ÷ this week's plan", 1),
    "manual": ("manual edit", "Marked when you changed target stock or ship QTY", None),
}
EDITABLE = {"target_stock": "target", "ship": "ship"}


def column_config(fields) -> dict:
    out = {}
    for f in fields:
        label, tip, digits = COLUMNS[f]
        if digits is None:
            out[f] = st.column_config.TextColumn(label, help=tip, pinned=f in storage.LINE)
        else:
            out[f] = st.column_config.NumberColumn(label, help=tip, format=f"%.{digits}f", min_value=0,
                                                   step=1 if f in EDITABLE else None)
    return out


def lines_table(df: pd.DataFrame, week: str, edits: dict) -> None:
    if df.empty:
        st.info("No lines match.")
        return
    left, colors, reset = st.columns([6, 1.4, 1], vertical_alignment="center", gap="small")
    left.caption(f"{len(df)} lines. Tick **why** to see how a number was calculated.")
    with colors.popover("Column colors", width="stretch"):
        painted = pick_colors()
    if reset.button("Reset", key="reset", width="stretch", disabled=not df["edited"].any(),
                    help="Put the edited lines shown here back to the system's numbers"):
        shown = set(df["key"])
        storage.save_edits(week, {k: e for k, e in edits.items() if k not in shown})
        next_table()
        st.rerun()

    if st.session_state.get("why") not in set(df["key"]):
        st.session_state["why"] = df["key"].iloc[0]
    view = df.assign(why=df["key"] == st.session_state["why"],
                     manual=df["edited"].map({True: "✏️ edited", False: ""}))
    view = view[["why"] + list(COLUMNS)].reset_index(drop=True)
    styled = view.style
    for field, color in painted.items():
        styled = styled.set_properties(subset=[field], **{"background-color": color})
    name = f"lines_{st.session_state.get('table_version', 0)}"
    st.data_editor(
        styled, key=name, hide_index=True, width="stretch",
        height=min(38 + 35 * len(view), 600),
        disabled=[c for c in view if c not in EDITABLE and c != "why"],
        column_config={"why": st.column_config.CheckboxColumn("why", help="Show the calculation below",
                                                              pinned=True, width=60),
                       **column_config(COLUMNS)},
        on_change=table_changed, args=[name, week, df[["key", "system_target", "system_ship"]]])

    out = df[df["ship"] > 0].assign(manual_edit=df["edited"].map({True: "yes", False: "no"}))
    fields = ["store", "style", "color", "ship", "target_stock", "stock_now", "on_order", "plan",
              "buffer", "facing", "need", "unmet", "campaign_id", "campaign_uplift", "manual_edit"]
    st.download_button("Download shipment CSV", out[fields].rename(columns={"ship": "ship_qty"})
                       .to_csv(index=False).encode("utf-8-sig"), f"shipment_{week}.csv", "text/csv",
                       help="The lines shown above that have something to ship")


def pick_colors() -> dict:
    colors = st.session_state.setdefault("colors", {})
    free = [f for f in COLUMNS if f not in EDITABLE]
    field = st.selectbox("Column", free, format_func=lambda f: COLUMNS[f][0],
                         help="Columns you can type in can't be colored")
    color = st.color_picker("Color", colors.get(field, "#fff3bf"))
    if st.button("Apply", width="stretch"):
        colors[field] = color
    if st.button("Clear all colors", width="stretch"):
        colors.clear()
    return colors


def next_table() -> None:
    """A fresh table, so it shows the recalculated numbers and not what was typed."""
    st.session_state["table_version"] = st.session_state.get("table_version", 0) + 1


def table_changed(name: str, week: str, shown: pd.DataFrame) -> None:
    changes = st.session_state[name]["edited_rows"]
    edits = storage.edits(week)
    touched = []
    for row, cells in changes.items():
        line = shown.iloc[int(row)]
        if cells.get("why"):
            st.session_state["why"] = line["key"]
        typed = {EDITABLE[c]: int(v) for c, v in cells.items() if c in EDITABLE and v is not None}
        emptied = {EDITABLE[c] for c, v in cells.items() if c in EDITABLE and v is None}
        if not typed and not emptied:
            continue
        edit = {**edits.pop(line["key"], {}), **typed}
        if "target" in typed:
            edit.pop("ship", None) if "ship" not in typed else None     # ship QTY follows the new target
        edit = {k: v for k, v in edit.items() if k not in emptied}
        if edit.get("target") == line["system_target"]:
            edit.pop("target")
        if "target" not in edit and edit.get("ship") == line["system_ship"]:
            edit.pop("ship")
        if edit:
            edits[line["key"]] = edit
        touched.append(line["key"])
        st.session_state["why"] = line["key"]
    if touched:
        storage.save_edits(week, settle(week, edits, touched))
    next_table()


def settle(week: str, edits: dict, touched: list[str]) -> dict:
    """Lower a typed ship QTY to what the DC has left, once, and say so."""
    campaigns, log = storage.load_campaigns()
    plan = planning.calculate(storage.load("lines"), campaigns, log, storage.load("plan_history"), week,
                              actions=items.decisions())
    df, warnings = planning.apply_edits(plan, edits)
    ship, system = df.set_index("key")["ship"], df.set_index("key")["system_ship"]
    for k in touched:
        if edits.get(k, {}).get("ship") is not None:
            if edits[k]["ship"] > ship[k]:
                st.session_state["edit_warnings"] = warnings
            edits[k]["ship"] = int(ship[k])
            if "target" not in edits[k] and edits[k]["ship"] == system[k]:
                del edits[k]
    return edits


def grouped_table(df: pd.DataFrame, by: list[str]) -> None:
    if df.empty:
        st.info("No lines match.")
        return
    fields = ["stock", "cover_before", "plan", "buffer", "facing", "target_stock",
              "need", "ship", "unmet", "cover_after"]
    names = {v: k.lower() for k, v in GROUPS.items()}
    config = column_config(fields)
    for f in EDITABLE:
        config[f] = st.column_config.NumberColumn(COLUMNS[f][0], format="%.0f")
    st.dataframe(planning.group(df, by)[by + ["lines"] + fields], hide_index=True, width="stretch",
                 column_config={**config, **names})
    st.caption("Totals. Clear “Group rows by” to edit lines and see how each number is calculated.")


def show_working(df: pd.DataFrame, campaigns, log, week: str) -> None:
    if df.empty:
        return
    r = df.set_index("key", drop=False).loc[st.session_state["why"]].to_dict()
    with st.container(key="card"):
        st.subheader(f"How it was calculated: {r['store']}, {r['style']} {r['color']}")
        steps = pd.DataFrame(planning.explain(r, campaigns, log, week))
        steps["Result"] = steps["Result"].map(planning.number)
        totals = steps["Step"].str.startswith("=")
        steps["Step"] = steps["Step"].str.replace(r"^\+", r"\\+", regex=True)     # not a bullet point
        st.table(steps.style.hide(axis="index").apply(
            lambda row: ["font-weight: 700; background-color: #f2f2f2" if totals[row.name] else ""] * len(row),
            axis=1))
        st.caption("Results are shown to one decimal. The engine rounds the sales plan to whole units.")


# --- Campaigns ---------------------------------------------------------------

def campaigns_page() -> None:
    st.title("Campaigns")
    refresh = st.button("Read the sheet again", disabled=storage.settings()["campaigns_from"] != "google")
    refresh_sheet(force=refresh)
    campaign_status()
    try:
        campaigns, log = storage.load_campaigns()
    except ValueError as e:
        st.error(str(e))
        st.stop()
    rows = []
    for c in campaigns.to_dict("records"):
        e, impacts = planning.campaign_weeks(c, log)
        source = {"planner": "typed in the sheet", "none": "missing: enter a Week 1 impact"}.get(
            e.source, "similar: " + ", ".join(e.matches.get("campaign_id", [])))
        rows.append({"Campaign": c["campaign_id"], "Type": c["type"], "Category": c["category"],
                     "Start": c["start"].date(), "End": c["end"].date(), "Week 1 impact from": source,
                     **{f"Week {n}": f"× {planning.number(x, 2)}" for n, x in enumerate(impacts, 1)}})
    if rows:
        st.dataframe(pd.DataFrame(rows).fillna(""), hide_index=True, width="stretch")
    st.caption("Impact is a multiple of normal weekly sales before the campaign. This is what the "
               "calculation uses. To change it, edit the sheet.")
    connect_google()
    upload_campaigns()


def connect_google() -> None:
    s = storage.settings()
    with st.expander("Connect the campaign Google Sheet", expanded=s["campaigns_from"] != "google"):
        st.markdown("Your sheet stays private. The app reads it through its own Google address, "
                    "which you add to the sheet as a Viewer. You do this once.")
        link = st.text_input("1. Link to the campaign sheet", s["sheet_link"],
                             placeholder="https://docs.google.com/spreadsheets/d/...")
        st.markdown(
            "2. Make a key for the app:\n"
            "   - Open [Google Cloud](https://console.cloud.google.com/projectcreate) and create a "
            "project, for example `alligator`. It is free.\n"
            "   - With that project selected, open the [Google Sheets API]"
            "(https://console.cloud.google.com/apis/library/sheets.googleapis.com) and press **Enable**.\n"
            "   - Open [Service accounts](https://console.cloud.google.com/iam-admin/serviceaccounts), "
            "press **Create service account**, name it `alligator`, then **Done**. No role is needed.\n"
            "   - Click the new account, then **Keys** > **Add key** > **Create new key** > **JSON**. "
            "A file downloads.")
        key = st.file_uploader("3. Add that file here. It is saved only on this computer.", type="json")
        try:
            if key is not None:
                data = key.getvalue()
                check_key(data)
                path = storage.key_path()
                if not path.exists() or path.read_bytes() != data:
                    path.touch(mode=0o600)
                    path.chmod(0o600)
                    path.write_bytes(data)
            if storage.key_path().exists():
                st.markdown("4. In your sheet press **Share**, add this address as **Viewer**, and untick "
                            "**Notify people**:")
                st.code(check_key(storage.key_path().read_bytes()), language=None)
            else:
                st.markdown("4. The address to share the sheet with shows here once the file is added.")
            if st.button("Connect", type="primary", disabled=not (link and storage.key_path().exists())):
                sheet_id(link)
                storage.save_settings(sheet_link=link.strip())
                storage.save_campaigns(*read_sheet(link, storage.key_path()), source="google")
                st.session_state.update(sheet_error=None, sheet_tried=time.time())
                st.rerun()
        except (SheetError, ValueError) as e:
            st.error(str(e))


def upload_campaigns() -> None:
    with st.expander("Or upload the two tabs as CSV"):
        st.caption("In the sheet: File > Download > CSV, once on the Campaigns tab and once on Results. "
                   "Changes in the sheet then only count after you upload again.")
        a = st.file_uploader("Campaigns tab", type="csv")
        b = st.file_uploader("Results tab", type="csv")
        if st.button("Use these files", disabled=not (a and b)):
            try:
                storage.save_campaigns(a.getvalue(), b.getvalue(), source="upload")
                st.rerun()
            except ValueError as e:
                st.error(str(e))
        if storage.settings()["campaigns_from"] != "example" and st.button("Go back to the examples"):
            storage.save_settings(campaigns_from="example")
            st.rerun()


# --- Data --------------------------------------------------------------------

def data_page() -> None:
    st.title("Data")
    lines, targets, prices, weekly, past, arrivals, holidays, history = st.tabs(
        ["Stock and sales", "Sales targets", "Items and prices", "Weekly sales", "Past sales", "DC arrivals", "Thai holidays", "Plan history"])
    with lines:
        st.caption("One row per store, product and color. Changes count after you press Save.")
        try:
            known = list(storage.load_campaigns()[0]["campaign_id"])
        except ValueError:
            known = []
        table = storage.load("lines")
        ids = sorted({*known, *table["campaign_id"].dropna()})
        edit_table("lines", table, {
            "campaign_id": st.column_config.SelectboxColumn(
                "campaign_id", options=ids, help="The campaigns in the campaign sheet. Leave empty for none"),
            "later_campaigns": st.column_config.TextColumn(
                "later_campaigns", help="Campaigns that start in a coming week, for the Weekly Sales Plan page. "
                "Campaign IDs with a comma between them, such as C5, C6. Move one to campaign_id in the week "
                "it starts"),
            "item_type": st.column_config.SelectboxColumn("item_type", options=["core", "seasonal"],
                                                          help="Decides how many weeks the buffer covers"),
            "sales_before_campaign": st.column_config.NumberColumn(
                "sales_before_campaign", help="A normal week just before the campaign. Fill in while it runs"),
            "sizes_in_stock": st.column_config.NumberColumn(
                "sizes_in_stock", help="Share of normal size demand you could serve last week. 1 = every size"),
            "target_growth": st.column_config.NumberColumn(
                "target_growth", help="This week's target against last week, without campaigns. 0.2 = +20%"),
            "price_factor": st.column_config.NumberColumn("price_factor", help="1 = no price effect"),
            "buffer_override": st.column_config.NumberColumn(
                "buffer_override", help="Your own buffer. Leave empty to use the plan history"),
            "warehouse_units": st.column_config.NumberColumn(
                "warehouse_units", help="DC stock of this color, the same on every store's row"),
            "on_order": st.column_config.NumberColumn("on_order", help="On the way to the store")})
    with targets:
        from alligator.modules import day_targets
        day_targets.show()
    week = st.column_config.TextColumn("week", help="First day of the week, YYYY-MM-DD")
    with prices:
        st.caption("One row per product and color, for the prices, discount % and GP % on the Weekly Sales Plan page. "
                   "Enter `full_price` with VAT and `cost` without VAT. An empty cost is estimated. "
                   "Use the category names of the campaign sheet.")
        edit_table("items", storage.load("items"), {})
        item_master()
    with weekly:
        st.caption("What each line sold in past weeks, for the Weekly Sales Plan page. `sales` is needed; "
                   "`plan`, `received`, `stock_end` (stock at the end of the week) and `price` (average selling price) "
                   "can be empty. "
                   "Rows from last year fill the last-year comparison.")
        edit_table("weekly_sales", storage.load("weekly_sales"), {"week": week})
    with past:
        past_sales()
    with arrivals:
        st.caption("Units still to reach the DC, per color. They can go to stores from the week after. "
                   "Leave out what `warehouse_units` already counts.")
        edit_table("dc_arrivals", storage.load("dc_arrivals"), {"week": week})
    with holidays:
        st.caption("Used to suggest weekly targets. The list holds the national holidays of 2025 to 2027, their "
                   "substitute days, and Chinese New Year. Add your own days, or remove the ones that don't matter "
                   "for your stores. Use the same name every year, so the effect can be measured from last year.")
        edit_table("holidays", storage.load("holidays"), {
            "date": st.column_config.TextColumn("date", help="YYYY-MM-DD")})
    with history:
        st.caption("Past weekly plans and what really sold. The buffer comes from the difference. "
                   "Below 30 weeks of about the same size, the engine uses a formula instead.")
        edit_table("plan_history", storage.load("plan_history"), {})


def item_master() -> None:
    """Take prices and costs from the company's item master."""
    master = receipts.load_master()
    with st.expander("Fill prices and costs from an item master", expanded=False):
        st.caption("Excel file with the columns SKU, Product Name, Class, Color, RTP (THB) and Cost. An item is matched when "
                   "its `style` is the SKU, or its `style` and `color` are the product name and color. It stays on this "
                   "computer.")
        file = st.file_uploader("Item master", type="xlsx", key="master_file")
        if file is not None and st.button("Import the item master", key="master_import"):
            try:
                with st.spinner("Reading"):
                    receipts.save_master(receipts.read_master(file))
            except Exception as e:                      # a broken or protected workbook can fail in many ways
                st.error(f"Nothing was saved: {e}")
            else:
                st.rerun()
        if master.empty:
            return
        st.markdown(f"**{len(master):,} item codes** are in, {master['cost'].notna().sum():,} with a cost.")
        if st.button("Fill the empty prices, costs and categories", key="master_fill"):
            new, found = receipts.fill_items(storage.load("items"), storage.load("lines"), master)
            storage.save("items", new)
            st.session_state["items_version"] = st.session_state.get("items_version", 0) + 1
            st.session_state["master_found"] = f"{found} of {len(new)} items were found in the item master."
            st.rerun()
        if text := st.session_state.pop("master_found", None):
            st.success(text)


def past_sales() -> None:
    """Import receipt lines, for what discounts do to sales."""
    st.caption("Receipt lines from the shop system, to learn how much more sells at each discount. Excel or CSV with the "
               "columns Date, Store, Number, Item Code, Item description, Class, Qty, Base price and Tax incl. total. "
               "Customer names, phone numbers and staff are not read. Everything stays on this computer.")
    if text := st.session_state.pop("past_saved", None):
        st.success(text)
    if receipts.exists():
        df = receipts.load()
        boxes = st.columns(3)
        boxes[0].metric("Units sold", f"{df['units'].sum():,.0f}")
        boxes[1].metric("From", f"{df['day'].min():%d %b %Y}")
        boxes[2].metric("To", f"{df['day'].max():%d %b %Y}")
        st.caption("Sales from before you started are only for comparison. See what the engine learned since then on the "
                   "Weekly Sales Plan page, under What a discount does to sales. "
                   "Import a new file every week or month to keep it up to date.")
    files = st.file_uploader("Sales files", type=["xlsx", "csv"], accept_multiple_files=True,
                             key=f"past_file_{st.session_state.get('past_version', 0)}",
                             help="For days and stores that are already in, the new file replaces the old sales")
    if files and st.button("Import", type="primary", key="past_import"):
        try:
            with st.spinner("Reading the files. This can take a minute"):
                new = receipts.tidy(pd.concat([receipts.read(f, f.name) for f in files], ignore_index=True))
                receipts.add(new)
        except Exception as e:                          # a broken or protected workbook can fail in many ways
            st.error(f"Nothing was saved: {e}")
        else:
            st.session_state["past_version"] = st.session_state.get("past_version", 0) + 1
            st.session_state["past_saved"] = f"{new['units'].sum():,.0f} units imported."
            st.rerun()
    if receipts.exists():
        sure = st.checkbox("Delete the imported past sales", key="past_sure")
        if st.button("Delete", key="past_delete", disabled=not sure):
            receipts.clear()
            st.rerun()


def edit_table(name: str, table: pd.DataFrame, config: dict) -> None:
    if name != "holidays" and storage.is_example(name):
        st.info("These are invented example numbers. Edit them, or upload your own file.")
    version = st.session_state.get(f"{name}_version", 0)

    def keep(df):
        try:
            storage.save(name, df)
        except (ValueError, UnicodeDecodeError) as e:
            st.error(f"Nothing was saved: {e}")
            return
        st.session_state[f"{name}_version"] = version + 1
        st.rerun()

    edited = st.data_editor(table, key=f"{name}_{version}", num_rows="dynamic", hide_index=True,
                            width="stretch", column_config=config)
    save, download, example = st.columns([1, 1.4, 4])
    if save.button("Save", key=f"{name}_save", type="primary", width="stretch"):
        keep(edited)
    download.download_button("Download CSV", table.to_csv(index=False).encode("utf-8-sig"),
                             f"{name}.csv", "text/csv", key=f"{name}_download", width="stretch",
                             help="The data in use now. Edit it in Excel and upload it back")
    with st.expander("Upload a CSV or go back to the example"):
        file = st.file_uploader(f"{name}.csv, with the same columns as the download. "
                                "It replaces the whole table.", type="csv", key=f"{name}_file_{version}")
        if file is not None and st.button("Replace the table with this file", key=f"{name}_replace"):
            trial = storage.folder() / f"{name}.upload.new"
            trial.write_bytes(file.getvalue())
            try:
                new = storage.read_table(trial)
            except ValueError as e:
                st.error(f"Nothing was saved: {e}")
            else:
                keep(new)
            finally:
                trial.unlink(missing_ok=True)
        if not storage.is_example(name):
            sure = st.checkbox("Delete my table and use the "
                               + ("built-in list" if name == "holidays" else "example"), key=f"{name}_sure_{version}")
            if st.button("Go back to the " + ("built-in list" if name == "holidays" else "example"), key=f"{name}_example", disabled=not sure):
                storage.back_to_example(name)
                st.session_state[f"{name}_version"] = version + 1
                st.rerun()


def sales_plan() -> None:
    from alligator.modules import sales_plan as page       # it uses the helpers above
    page.show()


def overview_page() -> None:
    from alligator.modules import overview as page
    page.show()


def settings_page() -> None:
    from alligator.modules import settings as page
    page.show()


PAGES = [
    dict(page=overview_page, title="Overview", icon=":material/dashboard:", url_path="overview", default=True),
    dict(page=recommendation, title="Allocation Recommendation", icon=":material/local_shipping:",
         url_path="allocation"),
    dict(page=sales_plan, title="Weekly Sales Plan", icon=":material/trending_up:", url_path="sales-plan"),
    dict(page=campaigns_page, title="Campaigns", icon=":material/campaign:", url_path="campaigns"),
    dict(page=data_page, title="Data", icon=":material/inventory_2:", url_path="data"),
    dict(page=settings_page, title="Settings", icon=":material/tune:", url_path="settings"),
]
