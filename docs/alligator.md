# Alligator project: the interface

A web app on your own computer that shows what the engine recommends, how each number was
calculated, and what the campaign Google Sheet does to it.

## Start it

```bash
pip install -e ".[app]"
alligator
```

It opens in the browser at http://localhost:8501. Stop it with Ctrl+C. Only your own
computer can open it, so there is no login.

## Pages

**Allocation Recommendation.** One row per store, product and color.

- Five boxes on top stay in view and filter the table when clicked.
- *target stock* and *ship QTY* can be typed over. Need, unmet, DC left and week cover follow.
  A new target also moves ship QTY. A store gets at most what the DC has left after the other
  stores, so lower one store to give another more. Edits are saved as you type, per week.
  **Reset** puts the rows shown back to the system's numbers.
- Tick **why** on a row to see every step from last week's sales to ship QTY, and where each
  number came from.
- "Group rows by" adds the lines up like a pivot table.

**Weekly Sales Plan.** The sales trend and stock over the weeks you pick, past and coming. A first
version in the style of Uniqlo's Hanbai Keikaku. We had no copy of that format, so the rows and
their order follow the usual weekly sales and stock grid and are open to change.

- *Stock situation*: one row per line, worst first. **Running out** = the store can't sell its full
  plan in at least one week. **Getting low** = no lost sales, but the DC is empty and can't fill the
  store to target stock. **Enough** = neither. Tick a row to see only that line below.
- *Sales trend and stock*: actual, forecast, plan and last year. The gap between the plan and the
  forecast is lost sales.
- *Weekly sales plan*: weeks across; sales, store stock and DC stock down. Coming weeks are blue.

How the coming weeks are worked out (`src/rdl/outlook.py`): the first week is the Allocation page,
with your edits. After that the weekly plan runs again for each week, from the stock the week before
left. The DC refills every store to target stock each week while it has units. What it assumes:

- Normal sales stay level unless you enter a weekly target. Last year is shown but not used.
- `price_factor` and `buffer_override` stay the same in every week.
- Only the campaign on the line counts, so a later campaign on the same line is not seen.
- Units reaching the DC can go to stores from the week after. Every store is refilled weekly.
- Sales don't slow down when some sizes run out before others, so real sales can be lower.

**Campaigns.** Each campaign's impact by week, as the calculation uses it, with the button that
opens the Google Sheet and the steps to connect it.

**Data.** Stock and sales, weekly sales, DC arrivals, weekly targets and plan history: edit in the table, or download and upload a CSV.

It starts with the invented numbers in `examples/weekly_plan/`. Once your stock table has items of
your own, the example weekly sales, arrivals and targets are no longer used.

## The campaign Google Sheet

The sheet stays private. The app signs in as a Google *service account*, a robot user with its
own email address, and you share the sheet with that address as Viewer. The app can read the
sheet but never change it. The Campaigns page has the steps.

- The app reads the sheet when a page opens or changes, at most once a minute, and always when
  you press **Update New Data**.
- If the sheet can't be read, or a row is half typed, the app keeps the last good copy and says so.
- A line whose campaign is not in the sheet is planned without it, with a warning.
- Without a key, upload the two tabs as CSV instead.

## Where things are kept

Everything you enter is in `data/alligator/` on your computer: data, edits, the sheet copy and the
Google key. Git ignores that folder. Never commit or share the key.

## Adding a module

The engine (`src/rdl/`) knows nothing about the interface (`src/alligator/`).

| File | What it does |
|---|---|
| `app.py` | The shell: logo, menu, look |
| `modules/__init__.py` | The list of modules in the menu |
| `modules/replenishment.py`, `modules/sales_plan.py` | The pages above |
| `planning.py` | Runs the engine, applies edits, builds the steps shown |
| `outlook.py` | Past and coming weeks side by side, the stock situation, the weekly grid |
| `google_sheet.py` | Reads the sheet |
| `storage.py` | Files in `data/alligator/`, and checks on what is entered |

For a new module, add a file in `modules/` with its own `PAGES` list and name it in `MODULES`.
