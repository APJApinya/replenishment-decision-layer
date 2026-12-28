# Weekly plan results

Reproduce with `rdl evaluate-plan` (about a minute on 4 cores). The first part uses
real M5 sales. The second is a **simulated** fashion season, because M5 has no
campaigns, colors, sizes or facing.

## On M5 (real sales, simulated stock)

**The weekly plan does not beat the week 2 engine here.** At the same stock it loses
slightly more sales. M5 items are steady basics with no campaign data, so the parts
that make the plan useful have nothing to work on.

| Policy, 2016-01-04 to 2016-05-22 | Lost sales | Avg stock (units) |
|---|---|---|
| Week 2 engine (90% level) | 6.1% | 221,853 |
| Week 2 engine (92% level, for equal stock) | 5.4% | 236,705 |
| **Weekly plan** | **5.8%** | **236,092** |
| Weekly plan, no last-year shape | 5.8% | 233,109 |
| Weekly plan, no facing | 6.7% | 219,209 |

**Last week alone is a noisy base.** Error of next week's plan (sum of misses /
sales), before any target growth:

| Base | Per item and store | Per department and store |
|---|---|---|
| Last week | 46.9% | 6.8% |
| Last 2 weeks | 42.2% | 6.5% |
| Last 4 weeks (used) | 40.4% | 6.2% |
| Last 8 weeks | 41.0% | 6.7% |

Four weeks was chosen on Aug to Dec 2015, where it was also best. Last week works
well for a department and poorly for one item.

**Splitting a budget by last year's shape helps, unevenly.** Each method gets the
true total, so this scores only the spread over weeks:

| Weekly target error | Equal weeks | Last year, same week | Holidays matched |
|---|---|---|---|
| 2015, full year | 4.8% | 3.8% | 3.7% |
| Aug to Dec 2015 | 3.6% | 1.7% | 1.8% |
| Jan to May 2016 | 3.5% | 3.3% | 3.7% |

Matching moving holidays made no real difference on M5, where these categories
barely react to Easter. It is kept for markets where a holiday week is large.

**Price cuts.** M5 has real prices, but in a one-off check of 3,407 cuts of 5% or
more, deeper cuts did not sell more. Many look like clearance or items coming back
into stock. So M5 does not provide a price effect, and the price step is a number
the planner enters.

## On a simulated fashion season

20 invented seasons of 24 weeks: 6 stores, 18 style-colors, 5 sizes, a finite
warehouse and 4 campaigns, each 1 or 4 weeks long, from about x1.1 to more than x7. The
planner sees 24 past campaigns but never the true effects, nor how fast each one really
fades (30% to 70% of the extra sales kept each week, against the 50% assumed). **These
numbers show the parts work together. They are not evidence about a real retailer**,
since the campaign effects were invented too.

| Plan | Lost sales | Lost in campaign weeks | Avg store stock | Plan error |
|---|---|---|---|---|
| **Full weekly plan** | **2.6%** | **4.1%** | **2,422** | **29%** |
| Without the campaign plan | 9.8% | 23.8% | 2,631 | 45% |
| Campaign effect never fades | 2.4% | 3.3% | 2,796 | 40% |
| Campaign weeks kept in the base | 2.6% | 4.0% | 2,440 | 29% |
| Without weekly targets | 2.3% | 3.3% | 2,687 | 33% |
| Without adding back missing sizes | 2.6% | 4.2% | 2,412 | 29% |
| Facing fixed at launch level | 2.6% | 4.0% | 2,460 | 29% |
| Last week only as base | 3.0% | 5.1% | 2,589 | 35% |
| Rule: cover 2 weeks | 13.2% | 28.7% | 2,032 | 39% |
| Rule: cover 3 weeks | 7.0% | 16.2% | 4,383 | 45% |

- **The campaign plan matters most**: without it, lost sales in campaign weeks go
  from 4.1% to 23.8%.
- **Fading makes the plan more accurate** (29% error against 40%) and holds 13% less
  stock. Planning the first week's effect throughout loses slightly fewer sales,
  because it sends more stock.
- **Using sales from before the campaign** scores the same as dividing the impact out of
  campaign weeks. It is the default because a planner can check it.
- **Against "cover 3 weeks"**: fewer lost sales with 45% less store stock.
- **Changing facing** leaves 5% less stock in stores at the end (1,787 against 1,878
  units) for about the same lost sales.
- **Adding back missing sizes** made little difference, because sizes rarely ran out. The
  same idea was worth 1.4 points on M5 in [week 2](week2_results.md).

**Similar campaigns.** Average error of the first-week estimate over 80 campaigns: 17%
from similar campaigns, 39% from the average of all campaigns, 55% if ignored. When
campaigns range from small to very large, one average is not enough.

**Slowing as stock runs out.** When stores opened a week with half to one times the
plan in stock, the plan said 1,940 units, the size-aware projection 923, and actual
sales were 1,008. With 1 to 1.5 times the plan it projected 158,621 and 150,836 sold.

## Limits

- No substitution between sizes or colors: a missing size is a lost sale.
- Facing is assumed not to change demand. A bigger display may sell more.
- No dip after a campaign, when shoppers have already bought, is modelled.
- The 90% cap for basics, the 50% fade, the four-week facing rule and the similarity weights are judgement
  calls in `config/plan.yaml`, not measured.
- The simulated season assumes delivery at the start of every week.
