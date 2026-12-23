"""K4 of the business analysis (Table 6 and Table 20): 100 % of a scripted set of illegal actions
is refused, checked by pytest in every CI run.

One row per rule the server enforces, Startup Flow and LegoScrum: the row builds the situation
through the API, then tries the illegal action. Every row asserts the status code, the key part
of the message the player or facilitator reads, and that nothing changed: the counts of the logs
(``card_movements``, ``point_spends``, ``dice_rolls``, events, sprint items...) and the positions
of the cards, the dice pools, the sessions and the teams are the same as before the action.

The rows include the refusals that no other test executed before (review finding G2), named
after their service: game.py "This is a LegoScrum session" (next day, WIP limits, play) and "The
game is not running" (WIP limits, correction), "Card not found in this team" (correction), the
unblock overspend, events.py "This is a LegoScrum session", scrum.py (participant of another
session, backlog and capacity after the end, deleting a planned item, starting twice, planning an
accepted item, unknown sprint items, reviewing an earlier sprint) and sessions.py (joining or
assigning a team in a finished session). The rows of the supervisor's feedback of 12 December
(0017) cover the team's own day: closing it by someone who is not the captain, before its dice
are rolled, twice, or after the team finished; the one-step-a-day rule; the captain vote; card
editing outside the lobby or in a session that plays on a shared template version.
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy.orm import Session

from tests.api.conftest import auth_header, create_team, join, register_facilitator
from tests.api.test_game import Game, new_game, two_teams

pytestmark = pytest.mark.db

Act = Callable[[], Response]
Setup = Callable[[TestClient, Session, list[int]], Act]

SCRUM_ITEMS = (3, 5)  # story points of the two backlog items of a LegoScrum session

# What an illegal action must leave untouched: the logs (counted) and the state they drive.
COUNTS = sa.text(
    "SELECT (SELECT count(*) FROM card_movements) AS card_movements, "
    "(SELECT count(*) FROM point_spends) AS point_spends, "
    "(SELECT count(*) FROM dice_rolls) AS dice_rolls, "
    "(SELECT count(*) FROM game_events) AS game_events, "
    "(SELECT count(*) FROM backlog_items) AS backlog_items, "
    "(SELECT count(*) FROM sprint_items) AS sprint_items, "
    "(SELECT count(*) FROM participants) AS participants, "
    "(SELECT count(*) FROM teams) AS teams, "
    "(SELECT count(*) FROM scenario_cards) AS scenario_cards, "
    "(SELECT count(*) FROM game_event_teams) AS game_event_teams"
)
SNAPSHOTS = (
    sa.text("SELECT id, stage_id, stage_state, is_blocked, unblock_points FROM cards ORDER BY id"),
    sa.text("SELECT card_id, stage_id, squares_left FROM card_work ORDER BY card_id, stage_id"),
    sa.text(
        "SELECT id, status, current_day, wip_limits_enabled, paused_at, current_sprint, "
        "sprint_phase, state_version FROM game_sessions ORDER BY id"
    ),
    sa.text(
        "SELECT id, capacity, refactored_on_day, state_version, current_day, finished_at, "
        "captain_id, captain_by_facilitator, wip_from_day FROM teams ORDER BY id"
    ),
    sa.text("SELECT id, team_id, captain_vote_id FROM participants ORDER BY id"),
    sa.text("SELECT id, number, title, value FROM scenario_cards ORDER BY id"),
    sa.text("SELECT squares FROM scenario_card_work ORDER BY scenario_card_id, stage_id"),
    sa.text("SELECT id, status FROM game_events ORDER BY id"),
    sa.text("SELECT id, story_points, priority FROM backlog_items ORDER BY id"),
    sa.text("SELECT id, status, sprint FROM sprint_items ORDER BY id"),
)


def footprint(db: Session) -> list[Any]:
    db.flush()  # a change the refused request left pending must show up, not hide
    counts = db.execute(COUNTS).one()._asdict()
    return [counts, *([tuple(row) for row in db.execute(query)] for query in SNAPSHOTS)]


def ok(response: Response, status: int = 200) -> Response:
    assert response.status_code == status, response.text
    return response


# --------------------------------------------------------------------------- Startup Flow helpers


def to_day(game: Game, day: int) -> None:
    """Close days until ``day``; waiting scenario events are skipped, as in the UI."""
    current = game.board()["day"]
    for _ in range(day - current):
        ok(game.next_day())


def finished(client: TestClient, db: Session) -> Game:
    game = new_game(client, db)
    to_day(game, 8)
    assert ok(game.next_day()).json()["status"] == "finished"
    return game


def team_of_two(client: TestClient, db: Session) -> tuple[Game, Game]:
    """Team Alpha, started: Anna (the captain, she joined first) and Bob."""
    anna = new_game(client, db, start=False)
    code = ok(client.get(f"/v1/sessions/{anna.session_id}", headers=anna.facilitator)).json()
    bob = join(client, code["join_code"], "Bob", anna.team_id)
    ok(client.post(f"/v1/sessions/{anna.session_id}/start", headers=anna.facilitator))
    return anna, replace(anna, player=auth_header(bob["access_token"]))


def card_id(game: Game, number: int) -> str:
    url = f"/v1/sessions/{game.session_id}/cards"
    cards = ok(game.client.get(url, headers=game.facilitator)).json()
    return next(card["id"] for card in cards if card["number"] == number)


CARD_BODY = {"title": "Changed", "value": 55, "work": {"analysis": 1}}


def rolled(game: Game, dice: list[int], stage: str, face: int) -> None:
    dice.append(face)
    ok(game.roll(stage))


def blocked_card_six(client: TestClient, db: Session, dice: list[int]) -> Game:
    """Day 3: card 6, the only card in Development, blocked by the integration error (US-12)."""
    game = new_game(client, db)
    rolled(game, dice, "analysis", 6)
    ok(game.spend(6, "analysis", 2))
    to_day(game, 3)
    ok(game.move(6, "development"))
    ok(game.trigger("integration_error"), 201)
    assert game.card(6)["is_blocked"] is True
    return game


def correction(game: Game, card_id: str, comment: str = "Dropped in the wrong column") -> Act:
    url = f"/v1/teams/{game.team_id}/cards/{card_id}/correct"
    body = {"to_stage": "analysis", "to_state": "ready", "comment": comment}
    return lambda: game.client.post(url, json=body, headers=game.facilitator)


def move_body() -> dict[str, str]:
    return {"to_stage": "development", "request_id": str(uuid.uuid4())}


# --------------------------------------------------------------------------- Startup Flow setups


def unfinished_stage(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = new_game(client, db)
    return lambda: game.move(6, "development")


def skipped_stage(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = new_game(client, db)
    return lambda: game.move(1, "development")  # card 1 waits in the backlog


def backwards(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = new_game(client, db)
    return lambda: game.move(6, "backlog")


def move_into_a_full_column(client: TestClient, db: Session, dice: list[int]) -> Act:
    """Day 5, limits on: Development holds 6, 5 and 4 (limit 3); card 3 is ready in Analysis."""
    game = new_game(client, db)
    rolled(game, dice, "analysis", 6)
    rolled(game, dice, "development", 4)
    for number in (6, 5, 4):
        ok(game.spend(number, "analysis", 2))
    ok(game.spend(3, "development", 4, help=True))  # 2 squares of help finish card 3
    to_day(game, 2)
    for number in (6, 5, 4):
        ok(game.move(number, "development"))
    to_day(game, 5)
    ok(game.wip_limits())
    return lambda: game.move(3, "development")


def pull_over_the_limit(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = new_game(client, db)
    to_day(game, 5)
    ok(game.wip_limits())
    return lambda: game.move(1, "analysis")  # five cards sit in Analysis, the limit is 2


def points_of_another_stage(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = new_game(client, db)
    rolled(game, dice, "development", 5)
    return lambda: game.spend(6, "development", 2)  # card 6 is in Analysis, no help asked


def help_to_the_own_stage(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = new_game(client, db)
    rolled(game, dice, "analysis", 4)
    return lambda: game.spend(6, "analysis", 2, help=True)


def help_of_one_point(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = new_game(client, db)
    rolled(game, dice, "development", 5)
    return lambda: game.spend(6, "development", 1, help=True)


def overspent_pool(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = new_game(client, db)
    rolled(game, dice, "analysis", 2)
    return lambda: game.spend(6, "analysis", 3)


def spend_before_rolling(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = new_game(client, db)
    return lambda: game.spend(6, "analysis", 1)


def spend_on_a_backlog_card(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = new_game(client, db)
    rolled(game, dice, "analysis", 6)
    return lambda: game.spend(1, "analysis", 1)


def more_squares_than_left(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = new_game(client, db)
    rolled(game, dice, "analysis", 6)
    return lambda: game.spend(6, "analysis", 3)  # card 6 has 2 Analysis squares


def spend_on_finished_work(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = new_game(client, db)
    rolled(game, dice, "analysis", 6)
    ok(game.spend(6, "analysis", 2))
    return lambda: game.spend(6, "analysis", 1)


def spend_of_eight_points(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = new_game(client, db)
    rolled(game, dice, "analysis", 6)
    return lambda: game.spend(6, "analysis", 8)  # 7 is the most one spend can take (US-14)


def second_roll(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = new_game(client, db)
    rolled(game, dice, "analysis", 3)
    return lambda: game.roll("analysis")


def move_a_blocked_card(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = blocked_card_six(client, db, dice)
    return lambda: game.move(6, "testing")


def unblock_with_another_stage(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = blocked_card_six(client, db, dice)
    rolled(game, dice, "analysis", 4)
    return lambda: game.spend(6, "analysis", 2)


def unblock_with_help(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = blocked_card_six(client, db, dice)
    rolled(game, dice, "testing", 4)
    return lambda: game.spend(6, "testing", 2, help=True)


def unblock_beyond_the_pool(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = blocked_card_six(client, db, dice)
    rolled(game, dice, "development", 2)
    return lambda: game.spend(6, "development", 3)


def unblock_beyond_the_need(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = blocked_card_six(client, db, dice)
    rolled(game, dice, "development", 5)
    return lambda: game.spend(6, "development", 4)  # the block needs 3


def roll_on_another_teams_board(client: TestClient, db: Session, dice: list[int]) -> Act:
    alpha, beta = two_teams(client, db)
    url = f"/v1/teams/{alpha.team_id}/dice"
    return lambda: client.post(url, json={"stage": "analysis"}, headers=beta.player)


def move_on_another_teams_board(client: TestClient, db: Session, dice: list[int]) -> Act:
    alpha, beta = two_teams(client, db)
    url = f"/v1/teams/{alpha.team_id}/cards/{alpha.card(6)['id']}/move"
    return lambda: client.post(url, json=move_body(), headers=beta.player)


def another_teams_card_on_the_own_board(client: TestClient, db: Session, dice: list[int]) -> Act:
    alpha, beta = two_teams(client, db)
    url = f"/v1/teams/{beta.team_id}/cards/{alpha.card(6)['id']}/move"
    return lambda: client.post(url, json=move_body(), headers=beta.player)


def facilitator_rolls(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = new_game(client, db)
    url = f"/v1/teams/{game.team_id}/dice"
    return lambda: client.post(url, json={"stage": "analysis"}, headers=game.facilitator)


def player_closes_the_day(client: TestClient, db: Session, dice: list[int]) -> Act:
    _, bob = team_of_two(client, db)
    return lambda: bob.close_day(expected_day=1)  # Anna is the captain


def another_facilitator_closes_the_day(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = new_game(client, db)
    other = register_facilitator(client, "other@x.com")
    return lambda: game.close_day(expected_day=1, force=True, headers=other)


def close_the_day_before_it_is_played(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = new_game(client, db)
    rolled(game, dice, "analysis", 4)
    return lambda: game.close_day(expected_day=1)  # two dice not rolled, no point spent


def captain_forces_the_day(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = new_game(client, db)
    return lambda: game.close_day(expected_day=1, force=True)


def close_a_closed_day(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = new_game(client, db)
    ok(game.close_day(expected_day=1, force=True, headers=game.facilitator))
    return lambda: game.close_day(expected_day=1, force=True, headers=game.facilitator)


def close_the_day_of_a_finished_team(client: TestClient, db: Session, dice: list[int]) -> Act:
    alpha, _ = two_teams(client, db, settings={"total_days": 1})
    ok(alpha.close_day(expected_day=1, force=True, headers=alpha.facilitator))
    return lambda: alpha.close_day(expected_day=1, force=True, headers=alpha.facilitator)


def session_wide_next_day(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = new_game(client, db)
    url = f"/v1/sessions/{game.session_id}/next-day"
    return lambda: client.post(url, headers=game.facilitator)


def move_a_card_finished_today(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = new_game(client, db)
    rolled(game, dice, "analysis", 6)
    ok(game.spend(6, "analysis", 2))
    return lambda: game.move(6, "development")


def move_a_card_twice_a_day(client: TestClient, db: Session, dice: list[int]) -> Act:
    # Card 6 has work in Testing only: it is ready in Analysis and in Development at once.
    game = new_game(client, db, squares={6: {"testing": 2}})
    ok(game.move(6, "development"))
    return lambda: game.move(6, "testing")


def vote_for_another_team(client: TestClient, db: Session, dice: list[int]) -> Act:
    alpha, _ = two_teams(client, db)
    teams = ok(client.get(f"/v1/sessions/{alpha.session_id}/teams", headers=alpha.facilitator))
    boris = next(t for t in teams.json() if t["name"] == "Beta")["votes"][0]["participant_id"]
    url = f"/v1/teams/{alpha.team_id}/captain-vote"
    return lambda: client.post(url, json={"participant_id": boris}, headers=alpha.player)


def captain_from_another_team(client: TestClient, db: Session, dice: list[int]) -> Act:
    alpha, _ = two_teams(client, db)
    teams = ok(client.get(f"/v1/sessions/{alpha.session_id}/teams", headers=alpha.facilitator))
    boris = next(t for t in teams.json() if t["name"] == "Beta")["votes"][0]["participant_id"]
    url = f"/v1/sessions/{alpha.session_id}/teams/{alpha.team_id}/captain"
    return lambda: client.put(url, json={"participant_id": boris}, headers=alpha.facilitator)


def edit_a_card_while_running(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = new_game(client, db)
    url = f"/v1/sessions/{game.session_id}/cards/{card_id(game, 6)}"
    return lambda: client.put(url, json=CARD_BODY, headers=game.facilitator)


def remove_a_card_while_running(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = new_game(client, db)
    url = f"/v1/sessions/{game.session_id}/cards/{card_id(game, 6)}"
    return lambda: client.delete(url, headers=game.facilitator)


def edit_a_shared_template_card(client: TestClient, db: Session, dice: list[int]) -> Act:
    """A session from before 0017 plays on the shared template version: its cards are the
    template's, and they stay unchangeable."""
    game = new_game(client, db, start=False)
    db.execute(
        sa.text(
            "UPDATE game_sessions SET scenario_id = (SELECT id FROM scenarios "
            "WHERE code = 'startup-flow' AND version = 1 AND owner_session_id IS NULL) "
            "WHERE id = :id"
        ),
        {"id": uuid.UUID(game.session_id)},
    )
    url = f"/v1/sessions/{game.session_id}/cards/{card_id(game, 6)}"
    return lambda: client.put(url, json=CARD_BODY, headers=game.facilitator)


def critical_bug_twice(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = new_game(client, db, emergency=True)
    ok(game.trigger("critical_bug"), 201)
    return lambda: game.trigger("critical_bug")


def act_while_paused(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = new_game(client, db)
    url = f"/v1/sessions/{game.session_id}/pause"
    ok(client.post(url, json={"paused": True}, headers=game.facilitator))
    return lambda: game.roll("analysis")


def limits_before_the_start(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = new_game(client, db, start=False)
    return lambda: game.wip_limits()


def roll_after_the_end(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = finished(client, db)
    return lambda: game.roll("analysis")


def close_a_day_after_the_end(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = finished(client, db)
    return lambda: game.next_day()


def correct_after_the_end(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = finished(client, db)
    return correction(game, game.card(6)["id"])


def correct_an_unknown_card(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = new_game(client, db)
    return correction(game, str(uuid.uuid4()))


def correct_without_a_reason(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = new_game(client, db)
    return correction(game, game.card(6)["id"], comment="   ")


def start_twice(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = new_game(client, db)
    url = f"/v1/sessions/{game.session_id}/start"
    return lambda: client.post(url, headers=game.facilitator)


def team_after_the_start(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = new_game(client, db)
    url = f"/v1/sessions/{game.session_id}/teams"
    return lambda: client.post(url, json={"name": "Gamma"}, headers=game.facilitator)


def join_a_finished_session(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = finished(client, db)
    session = ok(client.get(f"/v1/sessions/{game.session_id}", headers=game.facilitator)).json()
    body = {"join_code": session["join_code"], "display_name": "Lena", "consent": True}
    return lambda: client.post("/v1/join", json=body)


def assign_a_team_after_the_end(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = finished(client, db)
    url = f"/v1/sessions/{game.session_id}/participants"
    [anna] = ok(client.get(url, headers=game.facilitator)).json()
    return lambda: client.put(
        f"{url}/{anna['id']}/team", json={"team_id": None}, headers=game.facilitator
    )


def refactor_without_the_event(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = new_game(client, db)
    return lambda: game.post(f"/v1/teams/{game.team_id}/refactor", {})


def points_past_the_emergency(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = new_game(client, db, emergency=True, settings={"total_days": 9})
    to_day(game, 7)
    ok(game.trigger("critical_bug"), 201)  # day 7: the critical bug enters Analysis (US-13)
    ok(game.next_day())  # day 8: it moves on to Development
    ok(game.move(99, "development"))
    ok(game.next_day())  # day 9: it can take Development points, every die goes to it
    return lambda: game.spend(6, "analysis", 1)


def roll_a_skipped_die(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = new_game(client, db)
    created = game.trigger(
        title="Power cut",
        description="The analysts are offline today.",
        effect="skip_roll",
        stage="analysis",
    )
    ok(created, 201)  # applied at once
    return lambda: game.roll("analysis")


# --------------------------------------------------------------------------- LegoScrum helpers


@dataclass
class Scrum:
    client: TestClient
    facilitator: dict[str, str]
    session_id: str
    team_id: str
    player: dict[str, str]
    items: list[str]  # backlog item ids, by priority

    def url(self, path: str = "") -> str:
        return f"/v1/sessions/{self.session_id}{path}"

    def state(self) -> dict[str, Any]:
        return ok(self.client.get(self.url("/scrum"), headers=self.facilitator)).json()

    def plan(self, item_id: str, headers: dict[str, str] | None = None) -> Response:
        return self.client.post(
            f"/v1/teams/{self.team_id}/sprint-items",
            json={"item_id": item_id},
            headers=headers or self.facilitator,
        )

    def next_phase(self, times: int = 1) -> None:
        for _ in range(times):
            ok(self.client.post(self.url("/scrum/next-phase"), headers=self.facilitator))

    def review(self, sprint_item_id: str) -> Response:
        url = self.url(f"/scrum/review/{sprint_item_id}")
        return self.client.post(url, json={"accepted": True}, headers=self.facilitator)

    def add_item(self) -> Response:
        body = {"title": "Late idea", "story_points": 2}
        return self.client.post(self.url("/scrum/backlog"), json=body, headers=self.facilitator)

    def sprint_item(self) -> str:
        """The id of the first sprint item of the current sprint."""
        return self.state()["teams"][0]["items"][0]["id"]


def scrum(client: TestClient, *, sprints: int = 3) -> Scrum:
    """A running LegoScrum session in sprint 1 planning: team Builders (capacity 1) with the
    player Anna, two backlog items."""
    facilitator = register_facilitator(client, "po@example.com")
    created = client.post(
        "/v1/sessions",
        json={"name": "Scrum group", "template": "legoscrum", "sprint_count": sprints},
        headers=facilitator,
    )
    session = ok(created, 201).json()
    team = create_team(client, facilitator, session["id"], "Builders")
    player = auth_header(join(client, session["join_code"], "Anna", team["id"])["access_token"])
    for number, points in enumerate(SCRUM_ITEMS, start=1):
        body = {"title": f"Item {number}", "story_points": points}
        url = f"/v1/sessions/{session['id']}/scrum/backlog"
        ok(client.post(url, json=body, headers=facilitator), 201)
    capacity = {"capacity": 1}
    ok(client.put(f"/v1/teams/{team['id']}/capacity", json=capacity, headers=facilitator), 204)
    ok(client.post(f"/v1/sessions/{session['id']}/scrum/start", headers=facilitator))
    game = Scrum(client, facilitator, session["id"], team["id"], player, [])
    game.items = [item["id"] for item in game.state()["backlog"]]
    return game


def scrum_finished(client: TestClient) -> Scrum:
    game = scrum(client, sprints=1)
    game.next_phase(4)  # sprinting, review, retrospective, end
    assert game.state()["status"] == "finished"
    return game


# --------------------------------------------------------------------------- LegoScrum setups


def kanban_roll_in_legoscrum(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = scrum(client)
    url = f"/v1/teams/{game.team_id}/dice"
    return lambda: client.post(url, json={"stage": "analysis"}, headers=game.player)


def kanban_next_day_in_legoscrum(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = scrum(client)
    url = f"/v1/teams/{game.team_id}/next-day"
    body = {"expected_day": 0, "force": True}
    return lambda: client.post(url, json=body, headers=game.facilitator)


def kanban_limits_in_legoscrum(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = scrum(client)
    body = {"enabled": True}
    return lambda: client.post(game.url("/wip-limits"), json=body, headers=game.facilitator)


def kanban_event_in_legoscrum(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = scrum(client)
    body = {"title": "Fire drill", "description": "Everyone leaves the room for a minute."}
    return lambda: client.post(game.url("/events"), json=body, headers=game.facilitator)


def kanban_start_of_legoscrum(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = scrum(client)
    return lambda: client.post(game.url("/start"), headers=game.facilitator)


def over_capacity(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = scrum(client)
    ok(game.plan(game.items[0]), 204)
    return lambda: game.plan(game.items[1])


def planned_twice(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = scrum(client)
    ok(game.plan(game.items[0]), 204)
    return lambda: game.plan(game.items[0])


def planned_outside_planning(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = scrum(client)
    game.next_phase()  # sprinting
    return lambda: game.plan(game.items[0])


def planned_unknown_item(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = scrum(client)
    return lambda: game.plan(str(uuid.uuid4()))


def planned_after_acceptance(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = scrum(client)
    ok(game.plan(game.items[0]), 204)
    game.next_phase(2)  # sprinting, review
    ok(game.review(game.sprint_item()), 204)
    game.next_phase(2)  # retrospective, sprint 2 planning
    return lambda: game.plan(game.items[0])


def reviewed_in_a_later_sprint(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = scrum(client)
    ok(game.plan(game.items[0]), 204)
    earlier = game.sprint_item()
    game.next_phase(6)  # sprint 1 ends unreviewed; sprint 2 planning, sprinting, review
    state = game.state()
    assert (state["current_sprint"], state["phase"]) == (2, "review")
    return lambda: game.review(earlier)


def reviewed_unknown_item(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = scrum(client)
    game.next_phase(2)  # review
    return lambda: game.review(str(uuid.uuid4()))


def reviewed_outside_review(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = scrum(client)
    ok(game.plan(game.items[0]), 204)
    sprint_item = game.sprint_item()
    return lambda: game.review(sprint_item)  # still planning


def unplanned_item_not_in_the_sprint(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = scrum(client)
    url = f"/v1/teams/{game.team_id}/sprint-items/{game.items[1]}"
    return lambda: client.delete(url, headers=game.facilitator)


def deleted_planned_item(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = scrum(client)
    ok(game.plan(game.items[0]), 204)
    url = game.url(f"/scrum/backlog/{game.items[0]}")
    return lambda: client.delete(url, headers=game.facilitator)


def backlog_outside_planning(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = scrum(client)
    game.next_phase()  # sprinting
    return game.add_item


def backlog_after_the_end(client: TestClient, db: Session, dice: list[int]) -> Act:
    return scrum_finished(client).add_item


def capacity_after_the_end(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = scrum_finished(client)
    url = f"/v1/teams/{game.team_id}/capacity"
    return lambda: client.put(url, json={"capacity": 2}, headers=game.facilitator)


def phase_after_the_end(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = scrum_finished(client)
    return lambda: client.post(game.url("/scrum/next-phase"), headers=game.facilitator)


def scrum_started_twice(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = scrum(client)
    return lambda: client.post(game.url("/scrum/start"), headers=game.facilitator)


def player_plans(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = scrum(client)
    return lambda: game.plan(game.items[0], headers=game.player)


def outsider_reads_the_sprints(client: TestClient, db: Session, dice: list[int]) -> Act:
    game = scrum(client)
    created = client.post("/v1/sessions", json={"name": "Other group"}, headers=game.facilitator)
    olga = join(client, ok(created, 201).json()["join_code"], "Olga")
    return lambda: client.get(game.url("/scrum"), headers=auth_header(olga["access_token"]))


# --------------------------------------------------------------------------- the set


@dataclass(frozen=True)
class Illegal:
    id: str
    setup: Setup
    status: int
    message: str  # the key part of the refusal message


ILLEGAL_ACTIONS = [
    # Startup Flow: moves (one stage forward, finished work, WIP limits US-15, block US-12)
    Illegal("move-with-work-left", unfinished_stage, 422, "Stage Analysis is not complete"),
    Illegal("move-skipping-a-stage", skipped_stage, 422, "Next stage is Analysis"),
    Illegal("move-backwards", backwards, 422, "Cards move forward only"),
    Illegal("move-over-the-wip-limit", move_into_a_full_column, 422, "WIP limit Development 3/3"),
    Illegal("pull-over-the-wip-limit", pull_over_the_limit, 422, "WIP limit Analysis 5/2"),
    Illegal("move-a-blocked-card", move_a_blocked_card, 422, "Card blocked"),
    # Startup Flow: dice and points (US-08, US-09, US-12, US-13)
    Illegal("second-roll-of-a-stage", second_roll, 409, "The Analysis die was already rolled"),
    Illegal("spend-before-rolling", spend_before_rolling, 422, "Roll the Analysis die first"),
    Illegal("spend-over-the-pool", overspent_pool, 422, "Only 2 points left"),
    Illegal(
        "spend-on-another-stage-without-help",
        points_of_another_stage,
        422,
        "Points of Development can only go to Development cards",
    ),
    Illegal("help-to-the-own-stage", help_to_the_own_stage, 422, "Help goes to a card of another"),
    Illegal("help-of-one-point", help_of_one_point, 422, "Help from another stage needs at least"),
    Illegal("spend-on-a-backlog-card", spend_on_a_backlog_card, 422, "a card in a work stage"),
    Illegal("spend-past-the-squares", more_squares_than_left, 422, "has only 2 squares left"),
    Illegal("spend-on-finished-work", spend_on_finished_work, 422, "No work left in Analysis"),
    Illegal("spend-of-eight-points", spend_of_eight_points, 422, "Invalid request"),
    Illegal(
        "unblock-with-another-stage",
        unblock_with_another_stage,
        422,
        "only Development points can unblock it",
    ),
    Illegal(
        "unblock-with-help-points",
        unblock_with_help,
        422,
        "only Development points can unblock it",
    ),
    Illegal("unblock-over-the-pool", unblock_beyond_the_pool, 422, "Only 2 points left"),
    Illegal(
        "unblock-over-the-need",
        unblock_beyond_the_need,
        422,
        "Only 3 more points are needed to unblock the card",
    ),
    Illegal(
        "spend-past-the-emergency",
        points_past_the_emergency,
        422,
        "All dice go to the emergency card",
    ),
    Illegal("roll-a-skipped-die", roll_a_skipped_die, 422, "No Analysis roll today: Power cut"),
    Illegal(
        "refactor-without-the-event",
        refactor_without_the_event,
        422,
        "Refactoring is possible on the day the technical-debt event hits your team",
    ),
    # Startup Flow: who may act, and when (US-06, US-11; the team's own day, 0017)
    Illegal(
        "roll-on-another-teams-board",
        roll_on_another_teams_board,
        403,
        "You are not a player of this team",
    ),
    Illegal(
        "move-on-another-teams-board",
        move_on_another_teams_board,
        403,
        "You are not a player of this team",
    ),
    Illegal(
        "move-another-teams-card-on-the-own-board",
        another_teams_card_on_the_own_board,
        404,
        "Card not found in this team",
    ),
    Illegal("facilitator-rolls", facilitator_rolls, 403, "Only a player can do this"),
    Illegal(
        "a-player-who-is-not-the-captain-closes-the-day",
        player_closes_the_day,
        403,
        "Only the captain of the team closes its day",
    ),
    Illegal(
        "another-facilitator-closes-the-day",
        another_facilitator_closes_the_day,
        403,
        "This session belongs to another facilitator",
    ),
    Illegal("act-while-paused", act_while_paused, 409, "Game paused"),
    Illegal(
        "close-the-day-with-dice-not-rolled-and-no-point-spent",
        close_the_day_before_it_is_played,
        422,
        "Day 1 cannot close yet. Roll the Development and Testing dice. Spend at least one point.",
    ),
    Illegal(
        "the-captain-forces-the-day",
        captain_forces_the_day,
        403,
        "Only the facilitator can close a day past its conditions",
    ),
    Illegal("close-a-day-already-closed", close_a_closed_day, 409, "Alpha is on day 2, not day 1"),
    Illegal(
        "close-a-day-of-a-finished-team",
        close_the_day_of_a_finished_team,
        409,
        "Alpha has finished the game",
    ),
    Illegal("the-session-wide-next-day", session_wide_next_day, 410, "Each team now closes"),
    Illegal(
        "move-a-card-finished-today",
        move_a_card_finished_today,
        422,
        "ID-6 was finished in Analysis today: it can move on from day 2",
    ),
    Illegal(
        "move-a-card-twice-a-day",
        move_a_card_twice_a_day,
        422,
        "ID-6 entered Development today: it can move on from day 2",
    ),
    Illegal(
        "vote-for-a-member-of-another-team",
        vote_for_another_team,
        422,
        "Vote for a member of your own team",
    ),
    Illegal(
        "set-a-captain-of-another-team",
        captain_from_another_team,
        422,
        "The captain must be a member of the team",
    ),
    Illegal(
        "edit-a-card-outside-the-lobby",
        edit_a_card_while_running,
        409,
        "Cards can be changed or removed only in the lobby",
    ),
    Illegal(
        "remove-a-card-outside-the-lobby",
        remove_a_card_while_running,
        409,
        "Cards can be changed or removed only in the lobby",
    ),
    Illegal(
        "edit-a-card-of-the-shared-template",
        edit_a_shared_template_card,
        409,
        "This session was created before card editing",
    ),
    Illegal(
        "critical-bug-twice-for-a-team",
        critical_bug_twice,
        422,
        "Alpha already has the emergency card",
    ),
    Illegal("limits-before-the-start", limits_before_the_start, 409, "The game is not running"),
    Illegal("roll-after-the-end", roll_after_the_end, 409, "The game is not running"),
    Illegal("close-a-day-after-the-end", close_a_day_after_the_end, 409, "The game is not running"),
    Illegal("correct-after-the-end", correct_after_the_end, 409, "The game is not running"),
    Illegal("correct-an-unknown-card", correct_an_unknown_card, 404, "Card not found in this team"),
    Illegal("correct-without-a-reason", correct_without_a_reason, 422, "Write why the card"),
    Illegal("start-twice", start_twice, 409, "The game has already started"),
    Illegal("add-a-team-after-the-start", team_after_the_start, 409, "Teams can only be added"),
    Illegal("join-a-finished-session", join_a_finished_session, 409, "The session is finished"),
    Illegal(
        "assign-a-team-after-the-end",
        assign_a_team_after_the_end,
        409,
        "The session is finished",
    ),
    # Kanban actions on a LegoScrum session
    Illegal("roll-in-legoscrum", kanban_roll_in_legoscrum, 409, "This is a LegoScrum session"),
    Illegal(
        "close-a-day-in-legoscrum",
        kanban_next_day_in_legoscrum,
        409,
        "This is a LegoScrum session",
    ),
    Illegal("limits-in-legoscrum", kanban_limits_in_legoscrum, 409, "This is a LegoScrum session"),
    Illegal("event-in-legoscrum", kanban_event_in_legoscrum, 409, "This is a LegoScrum session"),
    Illegal(
        "kanban-start-of-legoscrum", kanban_start_of_legoscrum, 409, "This is a LegoScrum session"
    ),
    # LegoScrum (US-29, US-30, UC-03)
    Illegal("plan-over-capacity", over_capacity, 422, "Capacity 1 reached"),
    Illegal("plan-twice", planned_twice, 422, "This item is already in a sprint"),
    Illegal("plan-outside-planning", planned_outside_planning, 409, "This is done during planning"),
    Illegal("plan-an-unknown-item", planned_unknown_item, 404, "Backlog item not found"),
    Illegal(
        "plan-an-accepted-item",
        planned_after_acceptance,
        422,
        "This item was accepted in an earlier sprint",
    ),
    Illegal(
        "review-an-earlier-sprint",
        reviewed_in_a_later_sprint,
        409,
        "Only items of the current sprint are reviewed",
    ),
    Illegal(
        "review-an-unknown-item",
        reviewed_unknown_item,
        404,
        "Sprint item not found in this session",
    ),
    Illegal("review-outside-review", reviewed_outside_review, 409, "This is done during review"),
    Illegal(
        "unplan-an-item-not-in-the-sprint",
        unplanned_item_not_in_the_sprint,
        404,
        "The item is not in this team's sprint",
    ),
    Illegal(
        "delete-a-planned-item",
        deleted_planned_item,
        409,
        "An item that was in a sprint stays in the backlog",
    ),
    Illegal(
        "backlog-change-outside-planning",
        backlog_outside_planning,
        409,
        "The product backlog changes in the lobby or during planning",
    ),
    Illegal("backlog-change-after-the-end", backlog_after_the_end, 409, "The session is finished"),
    Illegal("capacity-after-the-end", capacity_after_the_end, 409, "The session is finished"),
    Illegal("next-phase-after-the-end", phase_after_the_end, 409, "The game is not running"),
    Illegal("scrum-start-twice", scrum_started_twice, 409, "The game has already started"),
    Illegal("player-plans", player_plans, 403, "Only a facilitator can do this"),
    Illegal(
        "outsider-reads-the-sprints",
        outsider_reads_the_sprints,
        403,
        "You are not a participant of this session",
    ),
]


@pytest.mark.parametrize("case", ILLEGAL_ACTIONS, ids=[case.id for case in ILLEGAL_ACTIONS])
def test_k4_every_illegal_action_is_refused_and_changes_nothing(
    client: TestClient, db: Session, dice: list[int], case: Illegal
):
    act = case.setup(client, db, dice)
    before = footprint(db)

    response = act()

    assert response.status_code == case.status, response.text
    assert case.message in response.json()["error"]["message"]
    assert footprint(db) == before
    assert dice == []  # no die was rolled by the refused action, and every prepared roll was used


def test_k4_every_row_of_the_set_is_named_once():
    ids = [case.id for case in ILLEGAL_ACTIONS]
    assert len(ids) == len(set(ids))
