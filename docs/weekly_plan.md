# The weekly plan

The engine plans the way a store planner does: start from what sold, move it to
this week's target, then add what the shelf needs.

| Step | Example | Where it comes from |
|---|---|---|
| Last week's sales | 100 | Sales, plus sales missed because sizes ran out, without last week's campaign. During a campaign: sales before it |
| x weekly target | 120 | This week's target against last week's, +20% |
| x price and campaign | 240 | A x2 campaign, entered by the planner or taken from similar past campaigns |
| + buffer | 40 | How far sales went over plan in similar past weeks |
| + facing | 100 | Units needed to fill the shelf this week, for this color |
| **= target stock** | **380** | At the start of the week, or when the delivery arrives |

Send = target stock - stock in store - stock on the way. When the warehouse is
short, every store gets the same share of what it needs.

## How each step works

**Weekly targets (`budget.py`).** The total budget is spread by last year's
weekly sales. Last year's campaigns are taken out of the shape and this year's put
in. Holidays that move are compared with the same holiday last year.

**Campaign record (`campaigns.py`).** Campaigns live in a Google Sheet with two
tabs: *Campaigns* (dates and planned impact) and *Results* (what they sold). Impact
is a multiple of normal weekly sales **before** the campaign, so week 2 is never
stacked on top of week 1.

- **Fading.** The *extra* sales halve each week by default: x10, x5.5, x3.25, x2.1.
  A x2 campaign fades to x1.5, then x1.25. Halving the whole number instead would
  put a x2 campaign back at normal in week 2. Any week can be typed over, such as
  x10, x5, x2.5, x2. The 50% is a starting assumption until results are recorded.
- **Dates.** A campaign that covers part of a planning week lifts only those days.
- **No number yet?** The engine finds past campaigns of the same type, closest in
  category, discount, month and length, and averages their first-week impact. One
  that ran out of stock only shows a minimum, so it can raise the estimate but never
  lower it. With no similar campaign, the engine says so and asks for a number.
- **After a campaign.** If the sales before it are not entered, last week's impact is
  divided out of last week's sales.

**Buffer (`weekly_plan.py`).** If sales went over plan by 40 or less in 9 of 10
similar weeks, a buffer of 40 covers 90% of weeks. "Similar" means a plan of about
the same size. How many weeks to cover follows from what a mistake costs, per 100 of
selling price, using the planner's own rough figures:

| | Basics | Seasonal |
|---|---|---|
| Cost of goods (35-40%) | 37.5 | 37.5 |
| Missed sale loses the margin | 62.5 | 62.5 |
| Clearance discount | 50% | 80% |
| A cleared leftover loses | 0 (sells at 50) | 17.5 (sells at 20) |
| Weeks to cover | **90%, a cap** | 62.5 / (62.5 + 17.5) = **78%** |

Basics still clear above cost, so the formula alone would say "cover every week". The
90% cap is a judgement: leftovers also take up space and cash. For seasonal items the
level runs from 75% (40% cost) to 81% (35% cost).

**Facing (`facing.py`).** Full facing while the warehouse holds four weeks of plan,
then shrinking in a straight line to the minimum as it empties. A style's shelf is
shared between colors by sales. Every color shown gets one of each size, and when
the shelf is too small the slowest color comes off.

**Sizes (`sizes.py`).** Demand is split by size and each size sells at most what it
has. Expected sales therefore slow as sizes run out, and never exceed stock.

## Use it

1. Fill in the campaign sheet. Download *Campaigns* as `campaigns.csv` and *Results* as
   `results.csv` (File > Download > CSV).
2. Put them in a copy of [examples/weekly_plan](../examples/weekly_plan/README.md) and
   edit the other CSVs.
3. Run `rdl plan --inputs examples/weekly_plan --week 2027-03-01`.

Every line comes with its reason:

> Sold 90 a week before the campaign. Target +0%, campaign week 2 x5.0 (planner): plan
> 450 + buffer 23 + facing 40 = 513. Send 393.
