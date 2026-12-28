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

20 invented seasons of 24 weeks: 6 stores, 18 style-colors, 5 sizes, 5 campaigns, a
finite warehouse. The planner sees a log of 24 past campaigns but never the true
effects. **These numbers show the parts work together. They are not evidence about a
real retailer**, since the campaign effects were invented too.

| Plan | Lost sales | Lost in campaign weeks | Avg store stock |
|---|---|---|---|
| **Full weekly plan** | **1.9%** | **3.1%** | **2,306** |
| Without the campaign plan | 2.9% | 10.5% | 2,347 |
| Without weekly targets | 1.7% | 2.5% | 2,481 |
| Without adding back missing sizes | 1.9% | 3.1% | 2,296 |
| Facing fixed at launch level | 1.9% | 3.0% | 2,339 |
| Last week only as base | 2.1% | 3.8% | 2,452 |
| Rule: cover 2 weeks | 5.6% | 15.5% | 1,899 |
| Rule: cover 3 weeks | 1.8% | 4.2% | 3,847 |

- **The campaign plan matters most**: without it, lost sales in campaign weeks go
  from 3.1% to 10.5%.
- **Same service, less stock**: 40% less store stock than "cover 3 weeks", for about
  the same lost sales.
- **Weekly targets** mainly save stock as the season winds down.
- **Changing facing** leaves 7% less stock in stores at the end (1,717 against 1,840
  units) for the same lost sales.
- **Adding back missing sizes** made no difference, because sizes rarely ran out. The
  same idea was worth 1.4 points on M5 in [week 2](week2_results.md).

**Similar campaigns.** Average error of the uplift estimate over 100 campaigns: 15%
from similar campaigns, 17% from the average of all campaigns, 45% if ignored. With
a log of 24, most of the gain is from having any log. Finding similar ones adds a
little.

**Slowing as stock runs out.** When stores opened a week with half to one times the
plan in stock, the plan said 1,741 units, the size-aware projection 881, and actual
sales were 872. With 1 to 1.5 times the plan it projected 30,547 and 25,803 sold, so
it still runs high there.

## Limits

- No substitution between sizes or colors: a missing size is a lost sale.
- Facing is assumed not to change demand. A bigger display may sell more.
- Service costs, the four-week facing rule and the similarity weights are judgement
  calls in `config/plan.yaml`, not measured.
- The simulated season assumes delivery at the start of every week.
