"""The game endpoints: start, team days, dice, points, moves, WIP limits and results."""

import uuid
from dataclasses import dataclass, replace
from decimal import Decimal

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from agilesim.db.models import ScenarioCard, ScenarioCardWork
from tests.api.conftest import (
    auth_header,
    create_session,
    create_team,
    join,
    register_facilitator,
)
from tests.db import factories

pytestmark = pytest.mark.db

# Work squares of every test card: Analysis 2, Development 3, Testing 2.
SQUARES = {"analysis": 2, "development": 3, "testing": 2}
CARD_COUNT = 6  # numbers 1..6, worth 10..60: the five best are 2..6, card 1 stays in the backlog


@dataclass
class Game:
    client: TestClient
    facilitator: dict[str, str]
    session_id: str
    team_id: str
    player: dict[str, str]

    def post(self, path: str, body: dict | None = None, headers: dict[str, str] | None = None):
        return self.client.post(path, json=body or {}, headers=headers or self.player)

    def board(self) -> dict:
        response = self.client.get(f"/v1/teams/{self.team_id}/board", headers=self.player)
        assert response.status_code == 200, response.text
        return response.json()

    def card(self, number: int) -> dict:
        return next(c for c in self.board()["cards"] if c["number"] == number)

    def roll(self, stage: str):
        return self.post(f"/v1/teams/{self.team_id}/dice", {"stage": stage})

    def spend(
        self,
        number: int,
        source: str,
        points: int,
        request_id: str | None = None,
        *,
        help: bool = False,
    ):
        body = {
            "card_id": self.card(number)["id"],
            "source_stage": source,
            "points": points,
            "request_id": request_id or str(uuid.uuid4()),
            "help": help,
        }
        return self.post(f"/v1/teams/{self.team_id}/spend", body)

    def move(self, number: int, to_stage: str, request_id: str | None = None):
        body = {"to_stage": to_stage, "request_id": request_id or str(uuid.uuid4())}
        return self.post(f"/v1/teams/{self.team_id}/cards/{self.card(number)['id']}/move", body)

    def teams(self) -> list[dict]:
        url = f"/v1/sessions/{self.session_id}/teams"
        response = self.client.get(url, headers=self.facilitator)
        assert response.status_code == 200, response.text
        return response.json()

    def session(self) -> dict:
        url = f"/v1/sessions/{self.session_id}"
        response = self.client.get(url, headers=self.facilitator)
        assert response.status_code == 200, response.text
        return response.json()

    def close_day(
        self,
        *,
        expected_day: int | None = None,
        force: bool = False,
        headers: dict[str, str] | None = None,
        team_id: str | None = None,
    ):
        """Close the day of this team (default: as its player, on the day the board shows)."""
        team_id = team_id or self.team_id
        if expected_day is None:
            day = next(t["current_day"] for t in self.teams() if t["id"] == team_id)
            expected_day = day
        return self.client.post(
            f"/v1/teams/{team_id}/next-day",
            json={"expected_day": expected_day, "force": force},
            headers=headers or self.player,
        )

    def next_day(self, **_ignored: object):
        """Close the day of every team still playing, as the facilitator with ``force`` (the
        shortcut of a test that only needs the next day), and return the session. The first
        refused close is returned instead (for example once the game is over)."""
        teams = self.teams()
        playing = [team for team in teams if not team["finished"]] or teams
        for team in playing:
            response = self.client.post(
                f"/v1/teams/{team['id']}/next-day",
                json={"expected_day": team["current_day"], "force": True},
                headers=self.facilitator,
            )
            if response.status_code != 200:
                return response
        return self.client.get(f"/v1/sessions/{self.session_id}", headers=self.facilitator)

    def trigger(
        self, library_code: str | None = None, team_ids: list[str] | None = None, **own: object
    ):
        """Trigger a library event, or an own event with the fields in ``own``, now."""
        body: dict = {**own}
        if library_code is not None:
            body["library_code"] = library_code
        if team_ids is not None:
            body["team_ids"] = team_ids
        return self.client.post(
            f"/v1/sessions/{self.session_id}/events", json=body, headers=self.facilitator
        )

    def events(self) -> list[dict]:
        url = f"/v1/sessions/{self.session_id}/events"
        response = self.client.get(url, headers=self.facilitator)
        assert response.status_code == 200, response.text
        return response.json()

    def dismiss_events(self) -> None:
        """Dismiss the events still waiting (none since events apply at once, 0017)."""
        for event in self.events():
            if event["status"] in ("proposed", "confirmed"):
                url = f"/v1/sessions/{self.session_id}/events/{event['id']}/dismiss"
                response = self.client.post(url, headers=self.facilitator)
                assert response.status_code == 200, response.text

    def wip_limits(self, enabled: bool = True):
        return self.client.post(
            f"/v1/sessions/{self.session_id}/wip-limits",
            json={"enabled": enabled},
            headers=self.facilitator,
        )


EMERGENCY_NUMBER = 99
# Like ID-999 of the catalogue: the emergency card has no Analysis work.
EMERGENCY_SQUARES = {"development": 3, "testing": 2}


def seed_cards(
    db: Session,
    count: int = CARD_COUNT,
    *,
    emergency: bool = False,
    start_board: dict[int, tuple[str, str]] | None = None,
    squares: dict[int, dict[str, int]] | None = None,
) -> None:
    """Cards 1..count, card n worth 10 * n; ``start_board`` gives a card's start column and
    state (Q20), ``squares`` replaces a card's work squares."""
    scenario = factories.startup_flow(db)
    stage_ids = {code: stage.id for code, stage in factories.stages(db, scenario).items()}
    numbers = [*range(1, count + 1), *([EMERGENCY_NUMBER] if emergency else [])]
    start_board = start_board or {}
    squares = {EMERGENCY_NUMBER: EMERGENCY_SQUARES, **(squares or {})}
    for number in numbers:
        is_emergency = number == EMERGENCY_NUMBER
        start_stage, start_state = start_board.get(number, (None, None))
        card = ScenarioCard(
            scenario_id=scenario.id,
            number=number,
            title="Critical bug" if is_emergency else f"Card {number}",
            value=Decimal(0 if is_emergency else number * 10),
            is_emergency=is_emergency,
            start_stage_code=start_stage,
            start_state=start_state,
        )
        db.add(card)
        db.flush()
        for code, work in squares.get(number, SQUARES).items():
            db.add(
                ScenarioCardWork(
                    scenario_card_id=card.id,
                    stage_id=stage_ids[code],
                    scenario_id=scenario.id,
                    squares=work,
                )
            )
    db.flush()


def new_game(
    client: TestClient,
    db: Session,
    *,
    start: bool = True,
    email: str = "f@x.com",
    cards: int = CARD_COUNT,
    emergency: bool = False,
    settings: dict | None = None,
    start_board: dict[int, tuple[str, str]] | None = None,
    squares: dict[int, dict[str, int]] | None = None,
) -> Game:
    """A session with team Alpha and its player Anna; ``settings`` go into the session.

    The automatic retrospective after day 4 is off, so a test can play every day in a row;
    tests/api/test_retro.py switches it on."""
    seed_cards(db, cards, emergency=emergency, start_board=start_board, squares=squares)
    facilitator = register_facilitator(client, email)
    body = {"name": "Group 1", "retro_after_day": None, **(settings or {})}
    created = client.post("/v1/sessions", json=body, headers=facilitator)
    assert created.status_code == 201, created.text
    session = created.json()
    team = create_team(client, facilitator, session["id"], "Alpha")
    joined = join(client, session["join_code"], "Anna", team["id"])
    game = Game(client, facilitator, session["id"], team["id"], auth_header(joined["access_token"]))
    if start:
        response = client.post(f"/v1/sessions/{session['id']}/start", headers=facilitator)
        assert response.status_code == 200, response.text
    return game


def two_teams(client: TestClient, db: Session, **options) -> tuple[Game, Game]:
    """Teams Alpha (Anna) and Beta (Boris) of one started session."""
    alpha = new_game(client, db, start=False, **options)
    beta_team = create_team(client, alpha.facilitator, alpha.session_id, "Beta")
    session_url = f"/v1/sessions/{alpha.session_id}"
    code = client.get(session_url, headers=alpha.facilitator).json()["join_code"]
    boris = join(client, code, "Boris", beta_team["id"])
    started = client.post(f"{session_url}/start", headers=alpha.facilitator)
    assert started.status_code == 200, started.text
    beta = replace(alpha, team_id=beta_team["id"], player=auth_header(boris["access_token"]))
    return alpha, beta


@pytest.fixture
def game(client: TestClient, db: Session) -> Game:
    return new_game(client, db)


# --------------------------------------------------------------------------- start and days


def test_start_deals_the_cards_and_pulls_the_five_most_valuable(game: Game):
    board = game.board()
    assert board["day"] == 1
    assert board["wip_limits_enabled"] is False
    assert len(board["cards"]) == CARD_COUNT
    stages = {c["number"]: c["stage"] for c in board["cards"]}
    assert stages == {
        1: "backlog",
        2: "analysis",
        3: "analysis",
        4: "analysis",
        5: "analysis",
        6: "analysis",
    }
    pulled = game.card(6)
    assert pulled["state"] == "in_progress"
    assert pulled["squares_left"] == SQUARES


def test_start_needs_a_lobby_session_with_a_team_and_enough_cards(client: TestClient, db: Session):
    facilitator = register_facilitator(client, "f@x.com")
    session = create_session(client, facilitator)
    url = f"/v1/sessions/{session['id']}/start"

    no_team = client.post(url, headers=facilitator)
    assert no_team.status_code == 422
    assert "at least one team" in no_team.json()["error"]["message"]

    create_team(client, facilitator, session["id"], "Alpha")
    no_cards = client.post(url, headers=facilitator)
    assert no_cards.status_code == 422
    assert "backlog cards" in no_cards.json()["error"]["message"]

    # The session plays on its private copy of the template, made when it was created: its
    # backlog is filled through the session's card list, not by seeding the shared template.
    for number in range(1, 6):
        added = client.post(
            f"/v1/sessions/{session['id']}/cards",
            json={
                "title": f"Card {number}",
                "value": 10 * number,
                "work": {"analysis": 1, "development": 1, "testing": 1},
            },
            headers=facilitator,
        )
        assert added.status_code == 201, added.text
    assert client.post(url, headers=facilitator).status_code == 200
    again = client.post(url, headers=facilitator)
    assert again.status_code == 409


def test_only_the_owner_facilitator_closes_a_team_day(client: TestClient, game: Game):
    other = register_facilitator(client, "other@x.com")

    refused = game.close_day(expected_day=1, force=True, headers=other)
    closed = game.close_day(expected_day=1, force=True, headers=game.facilitator)

    assert refused.status_code == 403
    assert closed.status_code == 200, closed.text
    assert closed.json()["day"] == 2
    assert game.session()["current_day"] == 2


def test_players_cannot_start_the_game(client: TestClient, db: Session):
    game = new_game(client, db, start=False)

    response = client.post(f"/v1/sessions/{game.session_id}/start", headers=game.player)

    assert response.status_code == 403


def test_the_session_wide_next_day_is_gone(client: TestClient, game: Game):
    response = client.post(f"/v1/sessions/{game.session_id}/next-day", headers=game.facilitator)

    assert response.status_code == 410
    assert "/v1/teams/{team_id}/next-day" in response.json()["error"]["message"]


def test_the_game_ends_after_day_eight_and_the_limits_stay_off_until_switched_on(game: Game):
    for expected_day in (2, 3, 4, 5):
        assert game.next_day().json()["wip_limits_enabled"] is False
        assert game.board()["day"] == expected_day
    for _ in range(3):
        game.next_day()
    last = game.next_day()  # closes day 8
    assert last.json()["status"] == "finished"
    assert last.json()["finished_at"] is not None
    assert game.next_day().status_code == 409
    assert game.roll("analysis").status_code == 409


# --------------------------------------------------------------------------- dice


def test_a_die_is_rolled_once_per_stage_and_day(game: Game, dice: list[int]):
    dice.extend([4, 5])
    first = game.roll("analysis")
    assert first.status_code == 200
    assert first.json() == {
        "stage": "analysis",
        "day": 1,
        "value": 4,
        "points": 4,
        "points_left": 4,
    }
    assert game.roll("analysis").status_code == 409
    assert game.roll("development").json()["value"] == 5
    game.next_day()
    game.dismiss_events()  # day 2: Marketing push is decided before the dice are rolled
    dice.append(2)
    assert game.roll("analysis").json()["day"] == 2


def test_dice_show_up_on_the_board_with_points_left(game: Game, dice: list[int]):
    dice.append(6)
    game.roll("analysis")
    game.spend(6, "analysis", 2)
    assert game.board()["dice"] == [
        {"stage": "analysis", "day": 1, "value": 6, "points": 6, "points_left": 4}
    ]


def test_only_a_player_of_the_team_can_roll(client: TestClient, db: Session):
    # the second team must exist before the start: teams are fixed once the game runs
    game = new_game(client, db, start=False)
    other_team = create_team(client, game.facilitator, game.session_id, "Beta")
    outsider = join(
        client,
        client.get(f"/v1/sessions/{game.session_id}", headers=game.facilitator).json()["join_code"],
        "Boris",
        other_team["id"],
    )
    started = client.post(f"/v1/sessions/{game.session_id}/start", headers=game.facilitator)
    assert started.status_code == 200, started.text
    response = client.post(
        f"/v1/teams/{game.team_id}/dice",
        json={"stage": "analysis"},
        headers=auth_header(outsider["access_token"]),
    )
    assert response.status_code == 403
    facilitator_roll = client.post(
        f"/v1/teams/{game.team_id}/dice", json={"stage": "analysis"}, headers=game.facilitator
    )
    assert facilitator_roll.status_code == 403
    unknown = game.roll("review")
    assert unknown.status_code == 422


# --------------------------------------------------------------------------- spending points


def test_points_in_the_own_stage_cross_one_square_each(game: Game, dice: list[int]):
    dice.append(4)
    game.roll("analysis")
    response = game.spend(6, "analysis", 1)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["squares_crossed"] == 1
    assert body["points_left"] == 3
    assert body["card"]["squares_left"]["analysis"] == 1
    assert body["card"]["state"] == "in_progress"


def test_a_card_reports_the_squares_it_needs_next_to_the_squares_left(game: Game, dice: list[int]):
    """The board shows "Analysis 1 left of 2": the scenario card's work beside what is open."""
    dice.append(4)
    game.roll("analysis")

    spent = game.spend(6, "analysis", 1).json()["card"]
    on_board = game.card(6)
    in_backlog = game.card(1)

    for card in (spent, on_board):
        assert card["squares_total"] == SQUARES
        assert card["squares_left"] == {**SQUARES, "analysis": 1}
    assert in_backlog["squares_total"] == SQUARES == in_backlog["squares_left"]
    for card in game.board()["cards"]:
        assert set(card["squares_total"]) == set(card["squares_left"])
        assert all(
            card["squares_left"][stage] <= total for stage, total in card["squares_total"].items()
        )


def test_a_finished_card_stays_in_progress_until_the_day_closes(game: Game, dice: list[int]):
    dice.append(4)
    game.roll("analysis")
    body = game.spend(6, "analysis", 2).json()
    assert body["card"]["squares_left"]["analysis"] == 0
    assert (body["card"]["state"], body["card"]["finished_today"]) == ("in_progress", True)
    nothing_left = game.spend(6, "analysis", 1)
    assert nothing_left.status_code == 422
    assert "No work left in Analysis" in nothing_left.json()["error"]["message"]
    game.next_day()
    assert (game.card(6)["state"], game.card(6)["finished_today"]) == ("ready", False)
    assert game.card(5)["state"] == "in_progress"  # not finished


def test_help_from_another_stage_counts_half_rounded_down(game: Game, dice: list[int]):
    dice.append(5)
    game.roll("development")
    # A card in Analysis, helped by Development (US-09).
    response = game.spend(6, "development", 3, help=True)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["squares_crossed"] == 1
    assert body["points_lost_to_rounding"] == 1
    assert body["points_left"] == 2
    assert body["card"]["squares_left"]["analysis"] == 1
    single = game.spend(6, "development", 1, help=True)
    assert single.status_code == 422
    assert single.json()["error"]["message"] == "Help from another stage needs at least 2 points"


def test_points_go_to_cards_of_their_own_stage_unless_given_as_help(game: Game, dice: list[int]):
    dice.extend([4, 5])
    game.roll("analysis")
    game.roll("development")

    other_stage = game.spend(6, "development", 2)  # US-08 AC3: no silent help
    same_stage_help = game.spend(6, "analysis", 2, help=True)

    assert other_stage.status_code == 422
    assert other_stage.json()["error"]["message"] == (
        "Points of Development can only go to Development cards"
    )
    assert same_stage_help.status_code == 422
    assert same_stage_help.json()["error"]["message"] == "Help goes to a card of another stage"
    assert game.card(6)["squares_left"] == SQUARES  # nothing was spent
    assert game.spend(6, "analysis", 2).json()["points_left"] == 2


def test_cannot_spend_more_than_the_die_gave_or_before_rolling(game: Game, dice: list[int]):
    before = game.spend(6, "analysis", 1)
    assert before.status_code == 422
    assert "Roll the Analysis die first" in before.json()["error"]["message"]
    dice.append(2)
    game.roll("analysis")
    too_many = game.spend(5, "analysis", 3)
    assert too_many.status_code == 422
    assert "Only 2 points left" in too_many.json()["error"]["message"]
    assert game.spend(6, "analysis", 1).status_code == 200
    one_left = game.spend(5, "analysis", 2)
    assert one_left.json()["error"]["message"] == "Only 1 point left"
    assert game.spend(6, "analysis", 1).status_code == 200
    assert game.spend(5, "analysis", 1).status_code == 422  # the die is used up


def test_a_spend_takes_up_to_seven_points(game: Game, dice: list[int]):
    dice.append(4)
    game.roll("analysis")

    seven = game.spend(6, "analysis", 7)  # a 6 counts as 7 after refactoring (US-14)
    eight = game.spend(6, "analysis", 8)

    assert seven.status_code == 422
    assert seven.json()["error"]["code"] == "rule_violation"  # accepted by the schema
    assert seven.json()["error"]["message"] == "Only 4 points left"
    assert eight.status_code == 422
    assert eight.json()["error"]["code"] == "validation_error"


def test_cannot_spend_more_squares_than_the_card_needs(game: Game, dice: list[int]):
    dice.append(6)
    game.roll("analysis")
    response = game.spend(6, "analysis", 3)
    assert response.status_code == 422
    assert "only 2 squares left" in response.json()["error"]["message"]


def test_a_repeated_spend_request_changes_nothing(game: Game, dice: list[int]):
    dice.append(6)
    game.roll("analysis")
    request_id = str(uuid.uuid4())
    first = game.spend(6, "analysis", 1, request_id)
    second = game.spend(6, "analysis", 1, request_id)
    assert second.status_code == 200
    assert second.json()["replayed"] is True
    assert second.json()["points_left"] == first.json()["points_left"] == 5
    assert game.card(6)["squares_left"]["analysis"] == 1


def test_backlog_cards_take_no_points(game: Game, dice: list[int]):
    dice.append(6)
    game.roll("analysis")
    response = game.spend(1, "analysis", 1)
    assert response.status_code == 422
    assert "work stage" in response.json()["error"]["message"]


# --------------------------------------------------------------------------- moves


def roll_all(game: Game, dice: list[int], value: int = 6) -> None:
    """Roll the three dice of the team's day (each gives ``value``)."""
    dice.extend([value] * 3)
    for stage in ("analysis", "development", "testing"):
        assert game.roll(stage).status_code == 200


def play_card_six_to_done(game: Game, dice: list[int]) -> None:
    """Card 6 finishes one stage a day: Analysis on day 1, Development on day 2, Testing on
    day 3; on day 4 it goes to Done."""
    roll_all(game, dice)
    assert game.spend(6, "analysis", 2).status_code == 200
    assert game.close_day().status_code == 200  # Anna, the only member, is the captain
    roll_all(game, dice)
    assert game.move(6, "development").status_code == 200
    assert game.spend(6, "development", 3).status_code == 200
    assert game.close_day().status_code == 200
    roll_all(game, dice)
    assert game.move(6, "testing").status_code == 200
    assert game.spend(6, "testing", 2).status_code == 200
    assert game.close_day().status_code == 200
    assert game.move(6, "done").status_code == 200


def test_card_walks_through_the_board_one_stage_a_day(game: Game, dice: list[int]):
    roll_all(game, dice)
    game.spend(6, "analysis", 2)
    today = game.move(6, "development")
    assert today.status_code == 422
    assert today.json()["error"]["message"] == (
        "ID-6 was finished in Analysis today: it can move on from day 2"
    )
    assert game.close_day().status_code == 200
    moved = game.move(6, "development")
    assert moved.status_code == 200, moved.text
    assert moved.json()["card"]["stage"] == "development"
    assert moved.json()["card"]["state"] == "in_progress"
    assert moved.json()["card"]["entered_today"] is True
    roll_all(game, dice)
    assert game.spend(6, "development", 3).status_code == 200  # worked on where it just came
    assert game.move(6, "testing").status_code == 422
    assert game.close_day().status_code == 200
    roll_all(game, dice)
    game.move(6, "testing")
    game.spend(6, "testing", 2)
    assert game.move(6, "done").status_code == 422
    assert game.close_day().status_code == 200
    done = game.move(6, "done")
    assert done.json()["card"]["stage"] == "done"
    assert done.json()["card"]["state"] is None
    assert game.board()["day"] == 4


def test_closing_the_last_day_releases_the_cards_finished_in_testing(
    client: TestClient, db: Session, dice: list[int]
):
    """There is no next day on which the team could move them, so they reach Done that night;
    a card finished in an earlier stage does not."""
    start = {6: ("testing", "in_progress"), 5: ("development", "in_progress")}
    game = new_game(client, db, cards=8, start_board=start, settings={"total_days": 1})
    roll_all(game, dice)
    game.spend(6, "testing", 2)
    game.spend(5, "development", 3)

    assert game.close_day().status_code == 200

    assert (game.card(6)["stage"], game.card(5)["stage"]) == ("done", "development")
    assert game.card(5)["state"] == "ready"
    flow = client.get(f"/v1/teams/{game.team_id}/flow", headers=game.player).json()
    six = next(card for card in flow if card["card_number"] == 6)
    assert (six["pulled_day"], six["done_day"]) == (1, 1)


def test_finishing_the_whole_game_early_releases_nothing(
    client: TestClient, db: Session, dice: list[int]
):
    """The facilitator stops the game in the middle of a day: nobody closed it."""
    game = new_game(client, db, cards=8, start_board={6: ("testing", "in_progress")})
    roll_all(game, dice)
    game.spend(6, "testing", 2)

    ended = client.post(f"/v1/sessions/{game.session_id}/finish", headers=game.facilitator)

    assert ended.status_code == 200, ended.text
    assert (game.card(6)["stage"], game.card(6)["state"]) == ("testing", "in_progress")


def test_move_is_refused_when_work_is_left_or_a_stage_is_skipped(game: Game):
    unfinished = game.move(6, "development")
    assert unfinished.status_code == 422
    assert unfinished.json()["error"]["message"] == "Stage Analysis is not complete: 2 squares left"
    skipped = game.move(1, "development")
    assert skipped.status_code == 422
    assert "Next stage is Analysis" in skipped.json()["error"]["message"]
    backwards = game.move(6, "backlog")
    assert backwards.status_code == 422
    assert "forward only" in backwards.json()["error"]["message"]
    assert game.card(6)["stage"] == "analysis"


def test_the_move_refusal_counts_one_square_in_the_singular(game: Game, dice: list[int]):
    dice.append(1)
    game.roll("analysis")
    game.spend(6, "analysis", 1)

    refused = game.move(6, "development")

    assert refused.json()["error"]["message"] == "Stage Analysis is not complete: 1 square left"


def test_a_repeated_move_request_is_not_applied_twice(game: Game, dice: list[int]):
    dice.append(6)
    game.roll("analysis")
    game.spend(6, "analysis", 2)
    game.next_day()
    request_id = str(uuid.uuid4())
    first = game.move(6, "development", request_id)
    second = game.move(6, "development", request_id)
    assert first.json()["replayed"] is False
    assert second.status_code == 200
    assert second.json()["replayed"] is True
    assert game.card(6)["stage"] == "development"


def test_the_facilitator_switches_the_limits_on_any_day(client: TestClient, game: Game):
    url = f"/v1/sessions/{game.session_id}/wip-limits"
    assert client.post(url, json={"enabled": True}, headers=game.player).status_code == 403

    switched = game.wip_limits()  # day 1: allowed since 0017
    assert switched.status_code == 200, switched.text
    assert switched.json()["wip_limits_enabled"] is True
    assert switched.json()["wip_switched_on_day"] == 1  # kept for the record (m7)
    off_again = game.wip_limits(enabled=False).json()  # the same day: a change of mind
    assert (off_again["wip_limits_enabled"], off_again["wip_switched_on_day"]) == (False, None)


def test_the_limits_go_off_and_on_again_and_keep_the_first_day(game: Game):
    for _ in range(4):
        game.next_day()  # day 5

    switched = game.wip_limits()
    game.next_day()  # day 6
    off = game.wip_limits(enabled=False)
    again = game.wip_limits()

    assert switched.json()["wip_switched_on_day"] == 5
    assert off.status_code == 200, off.text
    assert off.json()["wip_limits_enabled"] is False
    assert off.json()["wip_switched_on_day"] == 5  # Round 2 of the team started on day 5
    assert again.json()["wip_switched_on_day"] == 5  # switching on again keeps the first day
    assert game.board()["wip_limits_enabled"] is True


def test_wip_limit_applies_once_switched_on(game: Game):
    # Day 1: five cards sit in Analysis although the limit is 2, because there is no limit yet.
    assert game.board()["wip"][0] == {"stage": "analysis", "count": 5, "limit": 2}
    for _ in range(4):
        game.next_day()
    assert game.wip_limits().status_code == 200
    assert game.board()["wip_limits_enabled"] is True
    pulled = game.move(1, "analysis")
    assert pulled.status_code == 422
    assert "WIP limit Analysis 5/2" in pulled.json()["error"]["message"]


def test_a_move_into_a_free_column_is_allowed_with_limits_on(game: Game, dice: list[int]):
    dice.append(6)
    game.roll("analysis")
    game.spend(6, "analysis", 2)
    for _ in range(4):
        game.next_day()  # day 5
    game.wip_limits()
    moved = game.move(6, "development")  # Development is empty, its limit is 3
    assert moved.status_code == 200, moved.text


# --------------------------------------------------------------------------- events never wait


def test_no_event_waits_on_any_day_and_players_play_on(game: Game, dice: list[int]):
    game.next_day()  # day 2: the Marketing push of the scenario no longer comes by itself

    assert game.events() == []
    assert "event_waiting" not in game.board()
    dice.append(4)
    assert game.roll("analysis").status_code == 200


def test_an_event_of_the_facilitator_applies_at_once_and_the_dice_go_on(
    game: Game, dice: list[int]
):
    created = game.trigger(title="Fire drill", description="Everyone leaves the room for a minute.")
    assert created.status_code == 201, created.text
    dice.append(3)

    assert created.json()["status"] == "applied"
    assert created.json()["team_ids"] == [game.team_id]
    assert created.json()["team_days"] == {game.team_id: 1}
    assert game.roll("analysis").status_code == 200


# --------------------------------------------------------------------------- reading


def test_board_is_private_to_the_team_and_its_facilitator(client: TestClient, game: Game):
    other = register_facilitator(client, "other@x.com")
    assert client.get(f"/v1/teams/{game.team_id}/board", headers=other).status_code == 403
    assert client.get(f"/v1/teams/{game.team_id}/board").status_code == 401
    assert (
        client.get(f"/v1/teams/{game.team_id}/board", headers=game.facilitator).status_code == 200
    )
    unknown = client.get(f"/v1/teams/{uuid.uuid4()}/board", headers=game.facilitator)
    assert unknown.status_code == 404


def test_results_and_flow_report_money_and_lead_time(
    client: TestClient, game: Game, dice: list[int]
):
    play_card_six_to_done(game, dice)

    results = client.get(f"/v1/sessions/{game.session_id}/results", headers=game.facilitator)
    assert results.status_code == 200
    [row] = results.json()
    assert row["team_name"] == "Alpha"
    assert row["done_cards"] == 1
    assert float(row["money_earned"]) == 60.0
    assert float(row["avg_lead_time_days"]) == 3.0  # pulled on day 1, Done on day 4: 4 - 1
    assert float(row["avg_cycle_time_days"]) == 3.0  # it never waited a whole day ready
    assert row["money_rank"] == 1

    flow = client.get(f"/v1/teams/{game.team_id}/flow", headers=game.player).json()
    done = next(c for c in flow if c["card_number"] == 6)
    assert (done["pulled_day"], done["done_day"], done["lead_time_days"]) == (1, 4, 3)
    assert done["cycle_time_days"] == 3
    waiting = next(c for c in flow if c["card_number"] == 1)
    assert waiting["pulled_day"] is None
    assert waiting["lead_time_days"] is None


def test_results_are_for_the_facilitator_of_the_session(client: TestClient, game: Game):
    other = register_facilitator(client, "other@x.com")
    assert client.get(f"/v1/sessions/{game.session_id}/results", headers=other).status_code == 403
    assert (
        client.get(f"/v1/sessions/{game.session_id}/results", headers=game.player).status_code
        == 403
    )


def test_unknown_card_is_not_found(game: Game):
    response = game.post(
        f"/v1/teams/{game.team_id}/cards/{uuid.uuid4()}/move",
        {"to_stage": "analysis", "request_id": str(uuid.uuid4())},
    )
    assert response.status_code == 404


def test_the_movement_log_keeps_every_pull(db: Session, game: Game):
    count = db.scalar(sa.text("SELECT count(*) FROM card_movements"))
    assert count == 5  # the five cards pulled on day 1
