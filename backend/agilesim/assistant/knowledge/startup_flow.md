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

At the start every team gets the same backlog cards. Two cards begin on the start board (see
"Start board"). On day 1 the five most valuable cards still in the backlog are pulled into
Analysis automatically. Later the team decides itself which backlog cards to pull, and the
facilitator's events can pull more cards.

## Start board

The game does not start with an empty board. As on the supervisor's start board, card ID-101
starts in Testing and card ID-102 starts in Development, with no work left in the stages before
that column. Their Lead Time counts from day 1. All other cards start in the backlog.

## Dice and points

Each day the team rolls one die per work stage: Analysis, Development and Testing, once per
stage and day. The value of a die (1 to 6) is the number of points that stage can spend today.
One point crosses out one square of the same stage on a card. Points that are not spent are lost
at the end of the day. A card cannot receive more points than the squares it has left in that
stage.

## Helping another stage

Points of a stage normally go to cards of the same stage: "Points of Development can only go to
Development cards". Giving points to a card of another stage is a separate action, help, which
the player chooses on purpose, for example Testing points on Development squares. Help counts
half: two points cross out one square, rounded down, so help needs at least 2 points, and the
screen says when a point is lost to rounding. Help on a card of the same stage is refused ("Help
goes to a card of another stage"). Helping is how a team swarms on a bottleneck instead of
starting new work.

## Moving cards

A card moves to the next column when the work of its current stage is finished. Moving a card
from Backlog to Analysis is called pulling; it starts the card's Lead Time. Moving it to Done
finishes it. The server checks every move and explains a refused move, for example "Stage
Development is not complete: 2 squares left" or "Next stage is Development".

## WIP limits

Days 1 to 4 (Round 1) are played without work-in-progress (WIP) limits. After Retrospective 1
the facilitator switches the limits on for Round 2 (days 5 to 8): Analysis 2 cards, Development
3 cards, Testing 2 cards. She can switch them on from day 4; once day 5 has started they stay on
until the end of the game. The session overview says whether they are on. A card cannot enter a
stage that already holds as many cards as its limit; cards already over the limit stay, and no
card can enter that stage until it holds fewer cards than the limit. The emergency card ignores the limits. The facilitator may set
other limits for a session. WIP limits reduce multitasking, make bottlenecks visible and shorten
Lead Time.

## Blocked cards

The event "Integration error" (day 3) blocks the most valuable card in Development of every
team. A blocked card cannot receive points for its normal work. To remove the block the team
spends 3 Development points on it; only Development points can unblock a card. A block from the
facilitator's own event can hit another stage and name other points: then only points of the
card's own stage unblock it.
While a card is blocked it still occupies a place in Development and its Lead Time keeps
growing.

## Emergency card

The event "Critical bug" (day 7) adds an emergency card worth $0 to Analysis of every team. It
has no Analysis work, so it enters as Ready and can move on at once. It is outside the WIP
limits. While it is not Done, all dice go to it: points spent on any other card are refused with
"All dice go to the emergency card", like a production incident in a real team. It earns no
money.

## Unresolved emergency

If the emergency card is still not Done when the game ends, the results table marks the team
with "unresolved emergency". The facilitator sets a penalty when she creates the session (0 by
default); that amount is taken off the team's money and the ranking uses the money after the
penalty.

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
Development roll of that team gives one point more (a 3 counts as 4, a 6 as 7; if the session
caps the bonus, a 6 stays 6). Day 7 "Critical bug": the emergency card enters. The facilitator
can also add own events with an effect (see "Own events with an effect"). The AI assistant does
not create events: it words the scheduled event of the day, whose effect stays the scenario's.

## Own events with an effect

Besides the scenario's events the facilitator can add an event of her own for the current day in
"Add your own event" and choose what it does; the server enforces it once she applies it, for
every team. Block cards: the most valuable cards of a chosen stage, in progress or ready (1 to 3 cards), are
blocked until 1 to 6 points of that stage are spent on each. No roll for a stage: that die cannot
be rolled for the rest of the day ("No Testing roll today"). Change a roll: every roll of a stage
gives 1 to 3 points more or fewer that day, never below 0. Pull cards: the 1 to 5 most valuable
backlog cards enter Analysis. No effect: the event only informs. Every event shows a sentence of
what it does, and the players' board lists today's dice rules. With the opt-in for typed text,
"Let the AI set the effect" turns her text into one of these effects; she checks the fields
before she adds the event.

## Event of the day comes before the dice

On a day with a scheduled event the facilitator decides the event first: she applies or
dismisses it. Until then the players wait: rolling, spending, moving and refactoring are refused
with "Wait for the facilitator to decide the event of the day". This way every team plays the
day with the event's effect already on the board.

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

## Facilitator controls: pause, timer and correction

The facilitator can pause the game. While it is paused the players see their boards but cannot
roll, spend, move or refactor, and the day timer stands still; it goes on when she resumes. The
day timer is advisory: it shows the time left and does not end the day by itself. A correction
puts a card into another column when something went wrong at the table. It needs a comment, is
written to the log as a manual row with the facilitator's name, and removes a block from the
card. Teams can be changed only in the lobby; after the start only a player without a team can
be put into a team.

## Facilitator controls: export, step bar and dashboard

The step bar tells the facilitator what to do next, for example "Day 3: confirm the event",
"Day 5: switch on the WIP limits", "Day 2: pull cards, then roll the dice", "Close day 4" or
"Game paused". It shows "Close day N" once every team has rolled its three dice. The dashboard
shows all teams at once: cards per column with the WIP counters, blocked cards, cards done,
money and average Lead Time. The log of moves can be exported as XLSX and CSV; the CSV gives
times in UTC and names the facilitator for her manual corrections. Boards and the dashboard
update within about a second.

## Facilitator tips

Explain the rules in the first day and let teams make mistakes in the first round. Apply events
on their day so that all teams face the same conditions. In the second round point to the WIP
counters. For the retrospective, ask the team what they would change before showing the numbers,
then use the numbers to check their impressions.
