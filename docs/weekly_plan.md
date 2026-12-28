# The weekly plan

The engine plans the way a store planner does: start from what sold, move it to
this week's target, then add what the shelf needs.

| Step | Example | Where it comes from |
|---|---|---|
| Last week's sales | 100 | Sales, plus sales missed because sizes ran out, without last week's campaign |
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

**Campaign log (`campaigns.py`).** Uplift = sales during the campaign against what
was expected, where the expectation follows similar lines without a campaign. For
a new campaign, the log finds past ones of the same type, closest in category,
discount, month and length, and averages their uplift. A campaign that ran out of
stock only shows a minimum, so it can raise the estimate but never lower it. The
planner's own number always wins. With no similar campaign, the engine says so and
asks for a number.

**Buffer (`weekly_plan.py`).** If sales went over plan by 40 or less in 9 of 10
similar weeks, a buffer of 40 covers 90% of weeks. "Similar" means a plan of about
the same size. The 90% follows from cost: margin / (margin + loss on a leftover
unit). With a 45% margin, a carry-over item that loses 5% gives 90%, and a seasonal
item that loses 15% in markdown gives 75%. **Those costs are examples. Real ones
should replace them in `config/plan.yaml`.**

**Facing (`facing.py`).** Full facing while the warehouse holds four weeks of plan,
then shrinking in a straight line to the minimum as it empties. A style's shelf is
shared between colors by sales. Every color shown gets one of each size, and when
the shelf is too small the slowest color comes off.

**Sizes (`sizes.py`).** Demand is split by size and each size sells at most what it
has. Expected sales therefore slow as sizes run out, and never exceed stock.

## Use it

Edit the CSVs in [examples/weekly_plan](../examples/weekly_plan/README.md), then
`rdl plan --inputs examples/weekly_plan`. Every line comes with its reason:

> Sold 60 last week with 80% of sizes in stock. Target +20%, campaign x2.0
> (planner): plan 180 + buffer 36 + facing 80 = 296. Send 251.
