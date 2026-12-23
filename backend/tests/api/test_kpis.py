"""KPI evidence of the business analysis (Table 6 and Table 20), measured in every CI run.

One scripted Startup Flow game is played through the API for all eight days with the rules of
0017: the dice are chosen, the facilitator triggers four library events on the days the scenario
suggests them (this test scenario has no emergency card, so no critical bug), the WIP limits are
switched on for Round 2, every card finishes one stage a day at most (a card finished today stays
in progress until the day closes and moves on the next morning), the captain closes every day, and
seven of the ten cards reach Done on four different
days. Each test plays the game again, because every test runs in its own rolled-back transaction.

- K1, logging completeness: every change of a card the game made is in ``card_movements`` once,
  in the order of play; every Done card has a recorded state for every day from its pull to Done
  (US-17 AC2, read from the ``card_daily_state`` view); the movement chain of every card has no
  gap and replaying it gives the final board; the CSV export has one row per movement (US-18).
- K2, metric correctness: Lead Time and Cycle Time of every Done card, recomputed from the log,
  equal what the API reports; the team money is the sum of the Done card values only.

K3 (response time under load) is measured separately by ``scripts/load_test.py``; K4 (illegal
actions refused) is ``test_k4_illegal_actions.py``.
"""

import csv
import io
import uuid
from dataclasses import dataclass, field
from statistics import mean
from typing import Any

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from agilesim.db.models import ScenarioEvent
from tests.api.test_game import Game, new_game

pytestmark = pytest.mark.db

ORDER = ("backlog", "analysis", "development", "testing", "done")
WORK = ORDER[1:4]
STAGE_NAMES = {code: code.capitalize() for code in ORDER}  # names of the seeded stages
WIP_LIMITS = {"analysis": 2, "development": 3, "testing": 2}  # the scenario's default limits
BLOCK_POINTS = 3  # full Development points that remove the integration error's block
SPEND_MAX = 7

CARDS = 10  # cards 1..10 worth 10..100 (Analysis 2, Development 3, Testing 2 squares each)
# Marketing push names its cards like ID-107 and ID-108 in the catalogue; card 5 is pulled by
# the team on day 1 already, so the event pulls only card 4 (the "still in the backlog" rule).
MARKETING_CARDS = [5, 4]
# Faces of the Analysis, Development and Testing dice, day by day. Chosen so that the block of
# day 3 is removed on day 3, the WIP limits of Round 2 keep ready cards waiting, some cards wait a
# whole day in a ready state (Cycle Time shorter than Lead Time) and some point is spent every
# day (the captain's close-day condition).
FACES = (
    (5, 4, 4),
    (1, 6, 1),
    (4, 6, 5),
    (3, 6, 5),
    (3, 6, 1),
    (1, 3, 2),
    (3, 4, 4),
    (2, 6, 2),
)
# The library event the facilitator triggers at the start of a day (0017: no fixed days; the
# script keeps the days the scenario suggests).
TRIGGERS = {
    2: ("marketing_push", "Marketing push"),
    3: ("integration_error", "Integration error"),
    4: ("testing_pile_up", "Testing pile-up"),
    6: ("technical_debt", "Technical debt"),  # the team does not refactor
}
WIP_ON_DAY = 5  # the facilitator switches the limits on when Round 2 starts (US-15)
# What the script must produce, traced by hand through the rules (card: pulled day, Done day,
# Lead Time, Cycle Time; 'difference' convention, 'active' Cycle Time). Card 10 is ready in
# Development when the integration error blocks it, and waits all of day 3; card 5 waits all of
# day 6 and card 4 all of day 7, because Testing is full: a Cycle Time one shorter than the Lead
# Time. Card 4 is finished in Testing on the last day and released when that day closes.
EXPECTED_DONE = {
    10: (1, 5, 4, 3),
    9: (1, 4, 3, 3),
    8: (1, 5, 4, 4),
    7: (1, 7, 6, 6),
    6: (1, 8, 7, 7),
    5: (1, 8, 7, 6),
    4: (2, 8, 6, 5),
}


Change = tuple[int, str, str | None, int]  # card number, stage, state, day


@dataclass
class ScriptedGame:
    game: Game
    ids: dict[int, str]  # card number -> card id
    changes: list[Change] = field(default_factory=list)  # every change the game made, in order
    blocked: list[int] = field(default_factory=list)


@dataclass(frozen=True)
class Movement:
    card: int
    from_stage: str | None
    from_state: str | None
    to_stage: str
    to_state: str | None
    day: int
    is_manual: bool


def by_number(game: Game) -> dict[int, dict[str, Any]]:
    return {card["number"]: card for card in game.board()["cards"]}


def spend(script: ScriptedGame, number: int, stage: str, points: int) -> dict[str, Any]:
    body = {
        "card_id": script.ids[number],
        "source_stage": stage,
        "points": points,
        "request_id": str(uuid.uuid4()),
        "help": False,
    }
    response = script.game.post(f"/v1/teams/{script.game.team_id}/spend", body)
    assert response.status_code == 200, response.text
    return response.json()


def move(script: ScriptedGame, number: int, to_stage: str, day: int) -> None:
    game = script.game
    body = {"to_stage": to_stage, "request_id": str(uuid.uuid4())}
    response = game.post(f"/v1/teams/{game.team_id}/cards/{script.ids[number]}/move", body)
    assert response.status_code == 200, response.text
    card = response.json()["card"]
    assert card["stage"] == to_stage
    script.changes.append((number, to_stage, card["state"], day))


def decide_event(script: ScriptedGame, day: int) -> None:
    """Trigger the library event of the day and note the cards it pulled or blocked."""
    game = script.game
    assert all(event["status"] == "applied" for event in game.events())  # nothing ever waits
    trigger = TRIGGERS.get(day)
    if trigger is None:
        return
    before = by_number(game)
    response = game.trigger(trigger[0])
    assert response.status_code == 201, response.text
    assert (response.json()["title"], response.json()["team_days"]) == (
        trigger[1],
        {game.team_id: day},
    )
    after = by_number(game)
    moved = [n for n in after if after[n]["stage"] != before[n]["stage"]]
    pulled = [n for n in MARKETING_CARDS if n in moved]  # the event's order of the named cards
    assert sorted(moved) == sorted(pulled)
    script.changes += [(n, after[n]["stage"], after[n]["state"], day) for n in pulled]
    newly_blocked = [n for n in after if after[n]["is_blocked"] and not before[n]["is_blocked"]]
    if newly_blocked:
        # US-12: the most valuable card in Development is blocked.
        development = [n for n in before if before[n]["stage"] == "development"]
        assert newly_blocked == [max(development)]
        script.blocked += newly_blocked


def spend_the_dice(script: ScriptedGame, day: int, left: dict[str, int]) -> None:
    """Points go to the cards of their own stage, the most valuable first, nearest to Done first;
    a blocked Development card gets 3 Development points to remove the block, nothing more."""
    cards = by_number(script.game)
    for stage in reversed(WORK):
        in_stage = sorted((n for n in cards if cards[n]["stage"] == stage), reverse=True)
        for number in in_stage:
            card = cards[number]
            if card["is_blocked"]:
                if stage == "development" and left[stage] >= BLOCK_POINTS:
                    body = spend(script, number, stage, BLOCK_POINTS)
                    assert body["card"]["is_blocked"] is False
                    left[stage] -= BLOCK_POINTS
                continue
            squares = card["squares_left"].get(stage, 0)
            points = min(squares, left[stage], SPEND_MAX)
            if points == 0:
                continue
            body = spend(script, number, stage, points)
            left[stage] -= points
            # A finished card stays in progress until the captain closes the day.
            assert body["card"]["state"] == "in_progress"
            assert body["card"]["finished_today"] is (points == squares)


def move_the_cards(script: ScriptedGame, day: int) -> None:
    """Every ready card moves one column on, right to left, unless a WIP limit of Round 2 stops
    it; then the most valuable backlog card is pulled if Analysis has room."""
    cards = by_number(script.game)
    limits_on = day >= WIP_ON_DAY
    count = {stage: sum(1 for c in cards.values() if c["stage"] == stage) for stage in WORK}
    order = sorted(cards, key=lambda n: (-ORDER.index(cards[n]["stage"]), -n))
    for number in order:
        card = cards[number]
        stage = card["stage"]
        if (
            stage not in WORK
            or card["state"] != "ready"
            or card["is_blocked"]
            or card["entered_today"]
        ):
            continue
        target = ORDER[ORDER.index(stage) + 1]
        if target in WORK and limits_on and count[target] >= WIP_LIMITS[target]:
            continue  # the card waits, ready, for room in the next column
        move(script, number, target, day)
        count[stage] -= 1
        if target in WORK:
            count[target] += 1
    waiting = [n for n in cards if cards[n]["stage"] == "backlog"]
    if waiting and not (limits_on and count["analysis"] >= WIP_LIMITS["analysis"]):
        move(script, max(waiting), "analysis", day)


def note_the_night(script: ScriptedGame, day: int) -> None:
    """What closing the day must do: every finished card becomes ready in its stage; the last
    day also releases the cards ready in Testing, because no next day follows."""
    cards = by_number(script.game)
    for number in sorted(cards):
        card = cards[number]
        if card["stage"] not in WORK or card["is_blocked"]:
            continue
        finished = card["squares_left"].get(card["stage"], 0) == 0
        if finished and card["state"] == "in_progress":
            script.changes.append((number, card["stage"], "ready", day))
        if finished and card["stage"] == "testing" and day == len(FACES):
            script.changes.append((number, "done", None, day))


def scripted_game(client: TestClient, db: Session, dice: list[int]) -> ScriptedGame:
    db.execute(
        sa.update(ScenarioEvent)
        .where(ScenarioEvent.code == "marketing_push")
        .values(effect_card_numbers=MARKETING_CARDS)
    )
    game = new_game(client, db, cards=CARDS)
    cards = by_number(game)
    script = ScriptedGame(game, {n: card["id"] for n, card in cards.items()})
    # The start pulls the five most valuable cards, the most valuable first.
    started = sorted((n for n in cards if cards[n]["stage"] == "analysis"), reverse=True)
    script.changes += [(n, "analysis", "in_progress", 1) for n in started]

    for day, faces in enumerate(FACES, start=1):
        decide_event(script, day)
        if day == WIP_ON_DAY:
            assert game.wip_limits().status_code == 200
        left: dict[str, int] = {}
        for stage, face in zip(WORK, faces, strict=True):
            dice.append(face)
            rolled = game.roll(stage)
            assert rolled.status_code == 200, rolled.text
            left[stage] = rolled.json()["points_left"]
        move_the_cards(script, day)
        spend_the_dice(script, day, left)
        note_the_night(script, day)
        # Every die is rolled and points were spent: the captain (Anna) closes the day.
        closed = game.close_day(expected_day=day)
        assert closed.status_code == 200, closed.text
    assert game.session()["status"] == "finished"
    return script


def movements(db: Session, script: ScriptedGame) -> list[Movement]:
    """The team's movement log, oldest first."""
    numbers = {uuid.UUID(card_id): number for number, card_id in script.ids.items()}
    rows = db.execute(
        sa.text(
            "SELECT m.card_id, fs.code AS from_stage, m.from_state, ts.code AS to_stage, "
            "m.to_state, m.day, m.is_manual FROM card_movements m "
            "LEFT JOIN scenario_stages fs ON fs.id = m.from_stage_id "
            "JOIN scenario_stages ts ON ts.id = m.to_stage_id "
            "WHERE m.team_id = :team ORDER BY m.id"
        ),
        {"team": uuid.UUID(script.game.team_id)},
    )
    return [
        Movement(
            numbers[row.card_id],
            row.from_stage,
            row.from_state,
            row.to_stage,
            row.to_state,
            row.day,
            row.is_manual,
        )
        for row in rows
    ]


def flow(script: ScriptedGame) -> dict[int, dict[str, Any]]:
    game = script.game
    response = game.client.get(f"/v1/teams/{game.team_id}/flow", headers=game.facilitator)
    assert response.status_code == 200, response.text
    return {card["card_number"]: card for card in response.json()}


def flow_from_log(
    log: list[Movement],
) -> tuple[int | None, int | None, int | None, int | None]:
    """Pull day, Done day, Lead Time and Cycle Time of one card, from its own movements only.

    The definitions of the BA: the last pull counts; Lead Time = Done day - pull day (the
    session's 'difference' convention); Cycle Time leaves out the days the card waited the whole
    day in a ready state ('active' definition).
    """
    final = log[-1].to_stage if log else "backlog"
    pulls = [m.day for m in log if m.from_stage in (None, "backlog") and m.to_stage != "backlog"]
    dones = [m.day for m in log if m.to_stage == "done" and m.from_stage != "done"]
    pulled = pulls[-1] if pulls and final != "backlog" else None
    done = dones[-1] if dones and final == "done" else None
    if pulled is None or done is None:
        return pulled, done, None, None
    lead = done - pulled
    waiting = 0
    for day in range(pulled + 1, done):
        latest = [m for m in log if m.day <= day][-1]
        if latest.day < day and latest.to_state == "ready":
            waiting += 1
    return pulled, done, lead, lead - waiting


def daily_states(db: Session, card_id: str) -> list[tuple[int, str, str | None]]:
    rows = db.execute(
        sa.text(
            "SELECT day, stage_code, stage_state FROM card_daily_state "
            "WHERE card_id = :card ORDER BY day"
        ),
        {"card": uuid.UUID(card_id)},
    )
    return [(row.day, row.stage_code, row.stage_state) for row in rows]


def state_label(stage: str, state: str | None) -> str:
    """The CSV's wording of a position: 'Analysis in progress', 'Done'."""
    name = STAGE_NAMES[stage]
    return name if state is None else f"{name} {state.replace('_', ' ')}"


# --------------------------------------------------------------------------- K1


def test_k1_every_change_of_a_card_is_logged_once_in_the_order_of_play(
    client: TestClient, db: Session, dice: list[int]
):
    script = scripted_game(client, db, dice)

    log = movements(db, script)

    # Start pulls, the event's pull, every finished stage and every move: nothing missing,
    # nothing twice, nothing the game did not do.
    assert [(m.card, m.to_stage, m.to_state, m.day) for m in log] == script.changes
    assert {m.day for m in log} == set(range(1, 9))  # every day of the game left a trace
    assert script.blocked == [10]  # the blocked card is one of the measured Done cards


def test_k1_every_done_card_has_a_state_for_every_day_from_its_pull_to_done(
    client: TestClient, db: Session, dice: list[int]
):
    script = scripted_game(client, db, dice)
    done = {n: card for n, card in flow(script).items() if card["done_day"] is not None}
    assert set(done) == set(EXPECTED_DONE)
    assert len({card["done_day"] for card in done.values()}) == 4

    complete = []
    for number, card in done.items():
        states = daily_states(db, script.ids[number])
        days = [day for day, _, _ in states]
        positions = [ORDER.index(stage) for _, stage, _ in states]
        work_states = [state for _, stage, state in states if stage in WORK]
        if (
            days == list(range(card["pulled_day"], card["done_day"] + 1))  # US-17 AC2: no gap
            and states[-1][1:] == ("done", None)
            and positions == sorted(positions)  # never back to an earlier column
            and None not in work_states
        ):
            complete.append(number)
    assert len(complete) / len(done) == 1.0, f"cards with a gap: {set(done) - set(complete)}"

    # The state of a day without a movement is carried forward from the last movement; the
    # script must contain such days, or that part of the view is not measured.
    moved_on = {(number, day) for number, _, _, day in script.changes}
    quiet_days = [
        (number, day)
        for number, card in done.items()
        for day in range(card["pulled_day"], card["done_day"] + 1)
        if (number, day) not in moved_on
    ]
    assert quiet_days


def test_k1_the_movement_chain_has_no_gap_and_replaying_it_gives_the_final_board(
    client: TestClient, db: Session, dice: list[int]
):
    script = scripted_game(client, db, dice)
    log = movements(db, script)

    replayed: dict[int, Movement] = {}
    for m in log:
        before = replayed.get(m.card)
        if before is None:
            assert (m.from_stage, m.from_state) == ("backlog", None)
        else:
            assert (m.from_stage, m.from_state) == (before.to_stage, before.to_state), m
            assert m.day >= before.day
        assert m.from_stage is not None
        step = ORDER.index(m.to_stage) - ORDER.index(m.from_stage)
        assert step in (0, 1), f"a player move skipped a stage or went back: {m}"
        if step == 0:
            assert (m.from_state, m.to_state) == ("in_progress", "ready")
        assert not m.is_manual
        replayed[m.card] = m

    board = by_number(script.game)
    for number, card in board.items():
        last = replayed.get(number)
        position = (last.to_stage, last.to_state) if last else ("backlog", None)
        assert position == (card["stage"], card["state"]), number


def test_k1_the_csv_export_has_one_row_per_logged_movement(
    client: TestClient, db: Session, dice: list[int]
):
    script = scripted_game(client, db, dice)
    log = movements(db, script)

    url = f"/v1/sessions/{script.game.session_id}/export.csv"
    response = client.get(url, headers=script.game.facilitator)

    assert response.status_code == 200
    rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))
    assert len(rows) == len(log)
    assert [(row["card"], row["day"], row["to"]) for row in rows] == [
        (f"ID-{m.card}", str(m.day), state_label(m.to_stage, m.to_state)) for m in log
    ]


# --------------------------------------------------------------------------- K2


def test_k2_lead_and_cycle_time_of_every_done_card_match_the_log(
    client: TestClient, db: Session, dice: list[int]
):
    script = scripted_game(client, db, dice)
    log = movements(db, script)
    cards = flow(script)

    for number, card in cards.items():
        reported = (
            card["pulled_day"],
            card["done_day"],
            card["lead_time_days"],
            card["cycle_time_days"],
        )
        assert reported == flow_from_log([m for m in log if m.card == number]), number
    done = {
        n: (c["pulled_day"], c["done_day"], c["lead_time_days"], c["cycle_time_days"])
        for n, c in cards.items()
        if c["done_day"] is not None
    }
    assert done == EXPECTED_DONE
    assert any(cycle < lead for _, _, lead, cycle in done.values())  # a ready day left out

    response = client.get(
        f"/v1/sessions/{script.game.session_id}/results", headers=script.game.facilitator
    )
    assert response.status_code == 200
    [team] = response.json()
    assert team["done_cards"] == len(done)
    assert team["avg_lead_time_days"] == pytest.approx(round(mean(d[2] for d in done.values()), 2))
    assert team["avg_cycle_time_days"] == pytest.approx(round(mean(d[3] for d in done.values()), 2))


def test_k2_the_team_money_is_the_sum_of_the_done_card_values_only(
    client: TestClient, db: Session, dice: list[int]
):
    script = scripted_game(client, db, dice)
    board = by_number(script.game)
    done_values = [card["value"] for card in board.values() if card["stage"] == "done"]
    in_work = [card["value"] for card in board.values() if card["stage"] in WORK]
    assert sum(in_work) > 0, "unfinished cards must be on the board, or 'only' is not measured"

    response = client.get(
        f"/v1/sessions/{script.game.session_id}/results", headers=script.game.facilitator
    )

    assert response.status_code == 200
    [team] = response.json()
    assert team["money_earned"] == pytest.approx(sum(done_values))
    assert team["money_earned"] == pytest.approx(sum(10 * n for n in EXPECTED_DONE))  # $490
