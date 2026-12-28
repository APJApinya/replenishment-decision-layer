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

**Campaigns.** Each campaign's impact by week, as the calculation uses it, with the button that
opens the Google Sheet and the steps to connect it.

**Data.** Stock, sales and plan history: edit in the table, or download and upload a CSV.

It starts with the invented numbers in `examples/weekly_plan/`.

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
| `modules/replenishment.py` | The three pages above |
| `planning.py` | Runs the engine, applies edits, builds the steps shown |
| `google_sheet.py` | Reads the sheet |
| `storage.py` | Files in `data/alligator/`, and checks on what is entered |

For a new module, add a file in `modules/` with its own `PAGES` list and name it in `MODULES`.
