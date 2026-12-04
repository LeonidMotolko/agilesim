# Startup Flow: rules and facilitation notes

Knowledge base of the AgileSim assistant. Each "##" section is one retrievable passage, so a
section must make sense on its own.

## Goal of the game

Startup Flow is a Kanban simulation played by teams. Each team builds a startup product: the backlog holds feature cards with a money value. A card earns its value
when it reaches Done. The game lasts 8 days. The team that earns the most money ranks first;
the results table also shows the average Lead Time of the finished cards (shorter is better), but
it does not change the rank.

## Board and stages

The board has five columns from left to right: Backlog, Analysis, Development, Testing, Done.
Analysis, Development and Testing are work stages. Every card shows how many squares of work it
needs in each work stage. A card can leave a work stage only when all its squares of that stage
are crossed out; it then shows the label Ready. Cards move forward only, one column at a time.

## Day 1 and dealing the cards

At the start every team gets the same backlog cards. On day 1 the five most valuable cards are
pulled into Analysis automatically. Later the team decides itself which backlog cards to pull,
and the facilitator's events can pull more cards.

## Dice and points

Each day the team rolls one die per work stage: Analysis, Development and Testing, once per
stage and day. The value of a die (1 to 6) is the number of points that stage can spend today.
One point crosses out one square of the same stage on a card. Points that are not spent are lost
at the end of the day. A card cannot receive more points than the squares it has left in that
stage.

## Helping another stage

Points of one stage may be spent on the work of another stage, for example Testing points on
Development squares. Help counts half: two points cross out one square, rounded down, so help
needs at least 2 points. Helping is how a team swarms on a bottleneck instead of starting new
work.

## Moving cards

A card moves to the next column when the work of its current stage is finished. Moving a card
from Backlog to Analysis is called pulling; it starts the card's Lead Time. Moving it to Done
finishes it. The server checks every move and explains a refused move, for example "Finish the
work in Analysis first" or "Next stage is Development".

## WIP limits

Days 1 to 4 (Round 1) are played without work-in-progress (WIP) limits. After Retrospective 1
the facilitator switches the limits on for Round 2 (days 5 to 8): Analysis 2 cards, Development
3 cards, Testing 2 cards. The session overview says whether they are on. A card cannot enter a
stage that already holds as many cards as its limit; cards already over the limit stay, and no
card can enter that stage until it holds fewer cards than the limit. The emergency card ignores the limits. The facilitator may set
other limits for a session. WIP limits reduce multitasking, make bottlenecks visible and shorten
Lead Time.

## Blocked cards

The event "Integration error" (day 3) blocks the most valuable card in Development of every
team. A blocked card cannot receive points for its normal work. To remove the block the team
spends 3 Development points on it; only Development points can unblock a card.
While a card is blocked it still occupies a place in Development and its Lead Time keeps
growing.

## Emergency card

The event "Critical bug" (day 7) adds an emergency card worth $0 to Analysis of every team. It
is outside the WIP limits and should get all the dice until it is done, like a production
incident in a real team. It earns no money, but ignoring it is against the event's rule.

## Events of the scenario

Events are proposed on their day; the facilitator applies or dismisses each one before closing
the day: a day cannot be closed while its event is still waiting, unless the facilitator skips
the event, which dismisses it. An event can be applied only on its own day, because its effect
was written for that day (for example, pulling cards before the WIP limits of Round 2).
Day 2 "Marketing push": every team pulls the cards ID-107 and ID-108 into Analysis, and ID-106
if it is still in the backlog (it is usually pulled on day 1), whatever the load. Day 3 "Integration error": the most valuable card in Development is blocked
until 3 full Development points are spent on it. Day 4 "Testing pile-up": a warning that many
cards reach Testing while the team has one Testing die. Day 6 "Technical debt": once the event is
applied, a team that has rolled its Development die and spent nothing of it may spend the whole
roll on refactoring (the "Refactor" button): no card gets those points, and every later
Development roll of that team gives one point more (a 3 counts as 4, a 6 as 7). Day 7 "Critical bug": the emergency card enters. The facilitator can add own events
and the AI assistant can propose events; such events have no automatic effect.

## Metrics: Lead Time and Cycle Time

Lead Time of a card is the number of days from the day it was pulled out of the backlog to the
day it reached Done: by default Done day minus pull day, so a card pulled on day 2 and finished
on day 4 has a Lead Time of 2 days. The facilitator can choose, when creating the session, to
count the pull day too (+1, the "inclusive" convention), which gives 3 days for the same card;
the session overview names the convention in use. Cards on the start board count from day 1.

Cycle Time leaves out the days a card only waited: a day on which the card did not move and
stayed in a "ready" state since an earlier day. A card in Analysis on day 1 (ready the same day),
waiting on days 2 and 3, in Development on day 4, in Testing on day 5 and Done on day 6 has a
Lead Time of 5 and a Cycle Time of 3. The facilitator can also choose "elapsed", which makes
Cycle Time equal to Lead Time. The difference between the two shows how long cards wait.

Average Lead Time and average Cycle Time are computed over the cards in Done only. Long Lead
Times usually mean too much work started at once.

## Metrics: money and rank

Money earned is the sum of the values of the cards in Done. Rank orders the teams by money; teams
with the same money share a rank. Cards still in work earn nothing, which is why finishing work
matters more than starting it.

## Results and retrospective

After day 8 the facilitator closes the game and the results table shows for every team the cards
done, the money earned, the average Lead Time and the rank. The retrospective compares the first
round (days 1-4, no WIP limits) with the second (days 5-8, with limits): typical findings are
how many cards were in progress at once, where cards waited, and whether the team helped the
bottleneck.

## Kanban principles behind the game

Visualise the work, limit work in progress, manage the flow, make the rules explicit, and
improve step by step. "Stop starting, start finishing": a new card should be pulled only when
there is capacity. Little's Law links the measures: average Lead Time equals the average work in
progress divided by the throughput, so fewer cards in progress at the same throughput means
shorter Lead Time.

## Finding and handling a bottleneck

A bottleneck is the stage where cards pile up as Ready-to-move or wait for points, often Testing
in this game. Signs: a full column before it, an empty column after it, unused points in other
stages. Remedies in the game: help the bottleneck stage with points of other stages (half
value), stop pulling new cards, respect the WIP limits, and finish the most valuable cards
first.

## Facilitator tips

Explain the rules in the first day and let teams make mistakes in the first round. Apply events
on their day so that all teams face the same conditions. In the second round point to the WIP
counters. For the retrospective, ask the team what they would change before showing the numbers,
then use the numbers to check their impressions.
