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

**Overview.** The first page, for the owner (`overview.py`, `modules/overview.py`). Pick weekly, monthly, quarterly or yearly, and a period.

- *Summary* and *Business Health*: actual sales, gross profit, stock value, Total Week Holding and cash recovered. Sales are kept per
  week, so a week that crosses two months counts in both, by its days. Last year is the same weeks, 52 weeks earlier. A period in which
  a week has no target shows none, instead of a target that is too low.
- *What's ahead*: target (the baseline) against planned (the forecast of the Weekly Sales Plan), as a line or bar chart and a table. Stock that
  is not ordered yet is not in the plan, so months far ahead fall below target. The page says how much of the gap that is.
- *Items that need a decision*: obstacles and opportunities, the biggest in baht first. Each has what happened, why, what happens if you do
  nothing, and what each choice brings in the next 8 weeks.

  | Tag | When | Suggestion |
  |---|---|---|
  | Behind target | Under 70% of its target, 2 weeks in a row | The price with the most cash, even below the margin floor: you decide. If sizes or stores were empty, refill first |
  | Slow-moving | More than 12 weeks of stock at today's ordinary sales | The price with the most cash that keeps the margin floor, even if profit drops |
  | Running out | A store loses sales within 8 weeks | Get a late delivery sooner, or order what can still arrive in time |
  | Margin below floor | The planned price leaves less than the floor after fees | The price above the floor that earns the most |
  | In the wrong store, Waiting at the DC | Another store or the DC has the missing units | Move or send them |
  | Room for full price | Planned at a discount, while full price brings in more cash | Back to full price |
  | Order you can cut | A delivery would leave too much stock | Cancel or delay it |
  | Strong seller, Sells out next | Enough for 8 weeks, not for 12 | Reorder |
  | Ahead of target | 10% or more above target, with enough stock | More space or a campaign |

  Cash in = sales after VAT and channel fees, less the cost of a new order. Price choices treat all stores' stock as one, so they are an
  estimate; campaign weeks keep their price. **Accept** puts a new price in the Weekly Sales Plan. The app can't place orders or move
  stock, so for those it keeps your decision and says what to do. Decisions are kept per planning week and can be undone.
- *Cash Recovered* counts sales, after VAT and fees, of the items that were slow-moving the first time the page opened with your own stock.

**Settings.** The business rules in one place (`rules.py`). The defaults are in `config/plan.yaml`, what you type is in `settings.json`, and every
page uses it. The channel fees and the 2 weeks for a new order are examples: type your own. Say per store whether it is your own store, Shopee or
TikTok Shop, because that decides the fee. *My business has one shop* hides the Allocation page and suggestions to move stock.

**Allocation Recommendation.** One row per store, product and color.

- Five boxes on top stay in view and filter the table when clicked.
- *target stock* and *ship QTY* can be typed over. Need, unmet, DC left and week cover follow.
  A new target also moves ship QTY. A store gets at most what the DC has left after the other
  stores, so lower one store to give another more. Edits are saved as you type, per week.
  **Reset** puts the rows shown back to the system's numbers.
- Tick **why** on a row to see every step from last week's sales to ship QTY, and where each
  number came from.
- "Group rows by" adds the lines up like a pivot table.

**Weekly Sales Plan.** Money, decisions, weekly targets and stock over the weeks you pick, past and
coming, in the style of Uniqlo's Hanbai Keikaku. We had no copy of that format, so the rows and their
order follow the usual weekly sales and stock grid and are open to change.

The page starts with what a manager decides on, and keeps the planner's tools closed until asked for:

- *This plan*: sales value, gross profit, GP % and units for the coming weeks, against target and last year.
  The target in baht is the target in units at the planned price; a price you type does not lower it. Type a
  GP % target to compare with. Last year needs a `price` in every one of those weeks.
- *Decisions this week* (`advice.py`): the five biggest problems in baht, each with a suggested action. Lost
  sales count at the selling price, stock that is too much at its cost.

  | Problem | Suggestion |
  |---|---|
  | Runs out | Units still at the DC, then units another store can miss (it keeps 4 weeks), then an order or an earlier delivery, with the week it must reach the DC |
  | Too much stock: more left at the end than sells in 12 ordinary weeks | The smallest discount that would clear it without selling below cost, and what that does to gross profit. *Try* puts it in the plan |
  | Sells below cost | Raise the price, or accept it to clear stock |
  | Target above expected demand | Decide on a campaign, new items or the store layout |

  The 12 weeks can be changed on the page or in Settings. 12 and 4 are our own choices.
- *Stock situation*: by product and color, by product, or by store. **Running out** = a store can't
  sell its full demand in at least one week. **Getting low** = no lost sales, but the DC is empty and
  can't fill a store to target stock. **Too much** = see above. **Enough** = none of these. Tick a row to see only that one below.
- *Weekly sales plan*: one table with weeks across, first all rows added up, then each item (product and
  color). Coming weeks are blue. Headings with ▸ open: an item's other rows and discount levels, the factors behind the
  forecast, and the stock movement. Click an underlined number and type; Enter saves, Tab goes to
  the next one, Escape cancels, and an empty cell goes back to the suggestion. Your own numbers are blue.
  In the rows of all items together you can type the *sales target* of a week, which is shared between the lines by their
  targets so far, and the *trend* and *holiday*, which count for every product.
- *Before and after*: after each change a bar at the bottom shows what it did to all items together, with Undo.
  It compares with the page as it was just before, so it goes away when you pick other weeks or reload.
- Below the table, one at a time: *Sales trend*, *Reach the target* (split a total over the weeks, and decide
  how to sell more), *What a discount does*, *Change many cells* and *How it is calculated*.

Per item and week:

  | You type | Starts at | What it changes |
  |---|---|---|
  | Selling price | Full price less the discount of a campaign that week | Sales value, discount %, GP %, and expected sales (below) |
  | Discount % | From the selling price | The selling price |
  | Campaign × | The campaign sheet's impact that week | Expected sales and the suggested target, in every store, instead of the sheet's number |
  | Sales factor × | The effect of the discount you typed, or 1 | Expected sales of that item in that week, and so stock and ship QTY |
  | Stock target | Demand + buffer + facing | What the DC ships up to, all stores together. For this week it becomes an edit on the Allocation page |
  | Sales target | The suggested target | Your goal only |

GP % = (price without VAT − cost) ÷ price without VAT. `full_price` holds 7% VAT and `cost` does not. An
item without a cost gets an estimate, 37.5% of full price, and the page says so. Both numbers are in
`config/plan.yaml`. An item without a full price is left out of the money totals, with a warning.

What a discount does to sales (`src/rdl/price_effect.py`, settings in `config/plan.yaml`):

- It starts from the planner's experience: 20% off sells **× 1.5** and 50% off **× 3**, with a straight line
  between and after: 10% × 1.25, 30% × 2, 40% × 2.5, 60% × 3.5, 70% × 4, 80% and more × 4.5. Every level can be
  typed over on the page.
- Then it follows your own results. Each week in which an item sold at a discount is compared with the
  full-price weeks within 6 weeks of it, and moves the effect up or down from the start. Discounts within 10
  points count, the same category fully and others a quarter. An item that sells 20 a week counts fully, a
  smaller one less, and under 3 a week not at all. The start weighs as much as 6 big discount weeks.
- A product can have its own levels, for example × 2 at 20% off for a hero product and × 1.25 for another. A
  typed level holds as typed, for every color and week. The product's other levels keep the same distance to the
  overall ones (× 2 against × 1.5 is a third more, so 50% off becomes × 4), but not below × 1. A sales factor typed
  for one item and week still comes first.
- Only sales since *Learn from sales since* count. That day is set when your own data first comes in, and can be
  changed on the page. Earlier sales are shown for comparison and change nothing.
- A deeper discount never gets less than a smaller one. Under 5% off counts as no discount.
- Sources: receipt lines imported on the Data page (tab Past sales), later weeks in the weekly sales table
  with a `price`, and measured price promotions in the campaign sheet. It is worked out again each time any of them
  changes. The page shows what was seen, what is used, and how far off the guesses are.
  The invented examples teach nothing.
- Campaign weeks and the weeks of Songkran, New Year and Chinese New Year are left out, and so are weeks that sold out, where
  stock is known. Receipts have no stock, so an item that was marked down while its sizes ran out makes the
  discount look weaker than it is.
- An item's heading in the grid shows its product's levels, and they can be typed there too.
- On a line with a campaign, or in a week with your own Campaign ×, a typed price changes money only: the campaign's impact has its discount in it.
- A campaign only counts for the lines that carry its ID, and an action can be limited to product categories
  or items. The page warns when a line has a campaign of another category.

How the suggested target (= expected demand) is built (`src/rdl/targets.py`, settings in `config/plan.yaml`):

- **Trend**: half of last year's movement over the same weeks, all products together. On the M5 data,
  8 weeks ahead, half gave an error of 21.6%, all of it 21.7% and no trend 22.2%. Without last-year
  sales: the trend of the last 8 weeks, fading. Extending each item's own recent trend was worse than
  no trend (24.4%), so the app does not do that. M5 is not fashion, so check this on your own sales.
- **Thai holidays**: last year's sales in the same holiday week against the ordinary weeks around it.
  Songkran, New Year and Chinese New Year also count the shopping week before. Effects under 5% are
  ignored. A campaign in that week last year is in the number too. The dates are in
  `config/thai_holidays.csv` (2025 to 2027) and can be changed on the Data page.
- **Campaigns**: the campaign sheet's impact in the dates each campaign runs. `campaign_id` is the
  campaign of this week; put coming ones in `later_campaigns`. One campaign per line counts at a time.
- Trend and holiday can be typed over, per week, for all products. The first week always comes from
  the Allocation page.

How the sales you can make are worked out (`src/rdl/outlook.py`): the first week is the Allocation
page, with your edits. After that the weekly plan runs again for each week, from the stock the week
before left. The DC refills every store to target stock each week while it has units. What it assumes:

- A sales target is a goal. It does not change expected demand or what the DC ships, because more
  stock does not sell more by itself. When the target is above expected demand, the page asks what
  you will do about it, shows what that would add before you save it, and then puts it in the plan:

  | Your action | What changes | Where the number comes from |
  |---|---|---|
  | New items | Their own row: extra sales up to the units you buy | You |
  | Campaign or promotion | Sales × impact, fading each week. Stock and ship QTY follow | Similar campaigns in the campaign sheet, or you |
  | Store layout | Facing, so target stock and ship QTY. Sales only if you enter extra sales | You |

  An action on existing products also counts on the Allocation page in the weeks it runs, as its own
  step under *why*. Several actions multiply. Sales a new item takes from other items are not worked
  out. Remove an action once the campaign is in the sheet, or the item is on the Data page.
- `price_factor` and `buffer_override` stay the same in every week.
- Units reaching the DC can go to stores from the week after. Every store is refilled weekly.
- Sales don't slow down when some sizes run out before others, so real sales can be lower.

Not in it yet: the weather forecast.

**Campaigns.** Each campaign's impact by week, as the calculation uses it, with the button that
opens the Google Sheet and the steps to connect it.

**Data.** Stock and sales, sales targets, items and prices, weekly sales, DC arrivals, Thai holidays and plan history: edit in the table, or
download and upload a CSV. Two imports read Excel files from the shop system (`src/alligator/receipts.py`):

- *Past sales*: receipt lines. Only date, store, receipt number, item, class, units, price and discount type are read;
  customer names, phones and staff are not. Returns, canceled receipts, staff discounts, shopping bags and
  gifts are left out. Buy 1 get 1 free counts as 2 units at 50% off. The class decides the category
  (`config/categories.yaml`).
- *Item master*: fills empty prices, costs and categories, by SKU or by product name and color.

Both stay in `data/alligator/` on your computer. Never commit them, or numbers learned from them.

*Sales targets* (`day_targets.py`, `src/rdl/day_targets.py`): the sales target per day and store in baht, with VAT.

- Type a target for the year and the app suggests a split: month × weekday × holiday. Or upload Excel or CSV with `date` and `target`.
  An upload changes only the days in it. Dates in the Buddhist calendar work too.
- The year is first split over the stores by what they sold in the last 12 months, per day since they opened. Then each store follows its own
  weekdays, months and holidays. What a store has not shown yet (a full year of months, a holiday) comes from all stores together. Stores are those
  of the stock table, and past sales count for a store when the name is the same. If one has no past sales, last week's sales decide the split.
- *All stores* shows the sum. A day or month typed there is shared by the stores as they share it at that moment, and no store's year changes with
  *Keep the total*. The table *By store* changes a store's year. Pick a store to change only that one, or to give it its own weekday and holiday ×.
- Upload for all stores: a column per store, or rows with `date`, `store` and `target`. A file without stores is shared over them.
- With receipts of at least 56 days (tab Past sales), months, weekdays and holidays come from them. With only the weekly sales table, months and
  the weeks of Songkran, New Year and Chinese New Year do, and weekends start from a guess (`day_targets` in `config/plan.yaml`).
  Where the same months were seen a year apart, growth is taken out, so it does not look like season.
- A holiday effect smaller than what a day can be off by chance counts as none. A holiday not seen yet counts like a Sunday.
- Every month and day can be typed over. *Keep the total*: the month's other days, or the other months, share the difference. *Change the
  total*: nothing else moves. Typed numbers stay until you replace them. An empty cell goes back to the suggestion.
- The Overview uses these targets on every day on which all stores have one, before the weekly ones. The Weekly Sales Plan scales its suggested item targets to them, per store, in
  weeks with a target on all 7 days. Item targets typed there stay. Demand and ship QTY do not change.
- Actual sales are kept per week and count evenly over its days, so a month that starts mid-week compares a little roughly.
- Not in it: campaigns in the split.

It starts with the invented numbers in `examples/weekly_plan/`. Once your stock table has items of
your own, the example weekly sales and arrivals are no longer used.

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

## The icon

The browser tab and the logo use `src/alligator/icon.png`. To change it, replace that file with another square PNG.

## Adding a module

The engine (`src/rdl/`) knows nothing about the interface (`src/alligator/`).

| File | What it does |
|---|---|
| `app.py` | The shell: logo, menu, look |
| `modules/__init__.py` | The list of modules in the menu |
| `modules/replenishment.py`, `modules/sales_plan.py` | The pages above |
| `modules/overview.py`, `modules/settings.py` | The first page, and the rules |
| `overview.py` | Money per period, and the items that need a decision |
| `rules.py` | The business rules: defaults and what the user typed |
| `planning.py` | Runs the engine, applies edits, builds the steps shown |
| `outlook.py` | Past and coming weeks side by side, the stock situation, the weekly grid |
| `advice.py` | Money against target, the biggest problems and what to do, before and after |
| `google_sheet.py` | Reads the sheet |
| `day_targets.py`, `modules/day_targets.py` | Sales targets per day and store: numbers and page |
| `storage.py` | Files in `data/alligator/`, and checks on what is entered |

For a new module, add a file in `modules/` with its own `PAGES` list and name it in `MODULES`.
