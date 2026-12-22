# Startup Flow: rules and facilitation notes

Knowledge base of the AgileSim assistant. Each "##" section is one retrievable passage, so a
section must make sense on its own.

## Goal of the game

Startup Flow is a Kanban simulation played by teams. Each team builds a startup product: the
backlog holds feature cards with a money value. A card earns its value when it reaches Done. The
facilitator chooses the number of days when she creates the session (1 to 30, 8 by default) and
can change it in the lobby. The team that earns the most money ranks first; the results table
also shows the average Lead Time of the finished cards (shorter is better), but it does not
change the rank.

## Board and stages

The board has five columns from left to right: Backlog, Analysis, Development, Testing, Done.
Analysis, Development and Testing are work stages, and each of them shows two columns: "In
progress" and "Done". Every card shows how many squares of work it needs in each work stage. A
card can leave a work stage only when all its squares of that stage are crossed out; it then
stands in the stage's Done column (the API calls this state ready). Cards move forward only, one
column at a time. The last column, Done, holds the shipped cards.

## Day 1 and dealing the cards

At the start every team gets the same backlog cards: the session's own card list, which the
facilitator prepared in the lobby (see "Cards of the session"). Two cards begin on the start
board (see "Start board"). On day 1 the five most valuable cards still in the backlog are pulled
into Analysis automatically; these cards count as entered before the day, so they can be worked
on day 1. Later the team decides itself which backlog cards to pull, and the facilitator's
events can pull more cards.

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
Development is not complete: 2 squares left" or "Next stage is Development". A card moves at
most one step per day (see "One step per day").

## One step per day

The rule is strict: a card that entered a stage today, by a move, a pull or an event (anything
after the team's day started), gets no points of that stage today and cannot move again today.
The board marks such a card "entered today" and the refusal says why, for example "ID-104
entered Testing today: it can take Testing points from day 5". Cards placed at the start of day
1 (the start board and the five most valuable cards) count as entered before the day, so they
can be worked on day 1. A card pulled into Analysis on day 3 gets Analysis points from day 4.

## WIP limits

The game starts without work-in-progress (WIP) limits. The facilitator can switch the limits
on and off on any day, usually after a first round and a retrospective: Analysis 2 cards,
Development 3 cards, Testing 2 cards. The session overview says whether they are on. Round 2 of
a team starts at the team's day on which the limits were first switched on; without limits the
game has one round. A card cannot enter a stage that already holds as many cards as its limit;
cards already over the limit stay, and no card can enter that stage until it holds fewer cards
than the limit. The emergency card ignores the limits. The facilitator may set other limits for
a session. WIP limits reduce multitasking, make bottlenecks visible and shorten Lead Time.

## Blocked cards

The event "Integration error" blocks the most valuable card in Development (in progress or
done there) of every team it hits. A blocked card cannot receive points for its normal work. To remove the block the team
spends 3 Development points on it; only Development points can unblock a card. A block from the
facilitator's own event can hit another stage and name other points: then only points of the
card's own stage unblock it.
While a card is blocked it still occupies a place in Development and its Lead Time keeps
growing.

## Emergency card

The event "Critical bug" adds an emergency card worth $0 to Analysis of every team it hits. It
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

The scenario's events are a library with no fixed days: the facilitator triggers any of them
whenever she wants, for the teams she chooses (all teams still playing by default). An event
applies at once to each chosen team's current day. There is no event waiting for a decision and
nothing locks the game: the teams keep playing.
"Marketing push": the team pulls the cards ID-107 and ID-108 into Analysis, and ID-106 if it is
still in the backlog, whatever the load; the pulled cards count as entered today. "Integration
error": the most valuable card in Development is blocked until 3 full Development points are
spent on it. "Testing pile-up": a warning that many cards reach Testing while the team has one
Testing die. "Technical debt": on that team day a team that has rolled its Development die and
spent nothing of it may spend the whole roll on refactoring (the "Refactor" button): no card gets
those points, and every later Development roll of that team gives one point more (a 3 counts as
4, a 6 as 7; if the session caps the bonus, a 6 stays 6). "Critical bug": the emergency card
enters. The facilitator can also trigger own events with an effect (see "Own events with an
effect"). The AI assistant does not trigger events: its "Propose an event" button suggests one
library event or an own event for chosen teams, and the facilitator applies or drops it.

## Own events with an effect

Besides the scenario's events the facilitator can add an event of her own in "Add your own
event" and choose what it does; the server enforces it at once on the current day of every team
she chose (all teams still playing by default). Block cards: the most valuable cards of a chosen stage, in progress or ready (1 to 3 cards), are
blocked until 1 to 6 points of that stage are spent on each. No roll for a stage: that die cannot
be rolled for the rest of the day ("No Testing roll today"). Change a roll: every roll of a stage
gives 1 to 3 points more or fewer that day, never below 0. Pull cards: the 1 to 5 most valuable
backlog cards enter Analysis. No effect: the event only informs. Every event shows a sentence of
what it does, and the players' board lists today's dice rules. With the opt-in for typed text,
"Let the AI set the effect" turns her text into one of these effects; she checks the fields
before she adds the event.

## Each team plays at its own pace

Every team has its own current day; one team can be on day 5 while another is still on day 3.
The team's captain closes the team's day (see "Closing a team's day"). An event hits each chosen
team on that team's current day. The session shows the highest day any team has reached. A team
that has closed its last day is finished and its board is read-only; the session finishes when
every team has finished, or when the facilitator ends the game for all teams.

## Captain of a team

The captain closes the team's day. The team chooses its captain by a vote: each member votes for
one member of the same team and may change the vote; the member with the most votes is the
captain, and a tie goes to the member who joined first. The facilitator can override the vote
and set a captain herself, and she can hand the choice back to the vote.

## Closing a team's day

The captain closes the team's day when two conditions are met, and the board lists the unmet
ones as instructions: every stage die of the team's current day is rolled (a stage whose roll an
event forbids today is exempt), and at least one point was spent today (any spend: work, help,
unblock or refactoring). In short: roll all three dice, spend points, then the captain closes the
day. Points not spent are lost. The facilitator can also close a team's day herself, and she may
force it past these two conditions. A day that was already closed cannot be closed twice.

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

When every team has closed its last day (or the facilitator ends the game) the results table
shows for every team the cards done, the money earned, the average Lead Time and the rank. The
retrospective compares the first round (before the WIP limits were switched on) with the second
(with limits): typical findings are how many cards were in progress at once, where cards waited,
and whether the team helped the bottleneck.

Every team also has its own retrospective during the game. It starts by itself when the team
closes the day set for the session (day 4 by default), or when the facilitator starts it. The team
does not play until the facilitator ends it; the other teams go on. It never switches the WIP
limits on: the facilitator does that by hand, whenever she wants.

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
roll, spend, move, refactor or close a day, and the game timer stands still; it goes on when she
resumes. The game timer runs for the whole game (set in the lobby, it starts with the game) and is
advisory: it shows the time left and ends neither a day nor the game by itself. A correction
puts a card into another column when something went wrong at the table. It needs a comment, is
written to the log as a manual row with the facilitator's name, and removes a block from the
card. Teams can be changed only in the lobby; after the start only a player without a team can
be put into a team.

## Facilitator controls: export, step bar and dashboard

The step bar tells the facilitator what happens now: the teams roll all three dice, spend
points, and each captain closes the team's day; it also says when the game is paused or
finished. The teams panel shows every team's day, whether it has finished, its captain and the
votes, with "Close day" per team. The dashboard shows all teams at once: cards per column with
the WIP counters, blocked cards, cards done, money and average Lead Time. The log of moves can be exported as XLSX and CSV; the CSV gives
times in UTC and names the facilitator for her manual corrections. Boards and the dashboard
update within about a second.

## Facilitator tips

Explain the rules in the first day and let teams make mistakes in the first round. Trigger an
event for all teams at once when they should face the same conditions, or for one team to
discuss a specific problem. In the second round point to the WIP counters. For the retrospective, ask the team what they would change before showing the numbers,
then use the numbers to check their impressions.

## Cards of the session

Every new Startup Flow session has its own copy of the card list. In the lobby the facilitator
edits it: she adds, edits and removes cards (title, value 0 to 1000, work 0 to 12 squares per
stage, at least one above 0), or lets the AI write cards from an instruction such as "20 cards
for a fintech startup, values 10-120" and accepts or drops each proposed card. During the game
she can write a new card that appears at once on the boards of the teams she chooses (all by
default), in the backlog or in Analysis; a card put into Analysis counts as entered today.
