"""Every team plays at its own pace (supervisor's feedback of 12 December, 0017): the team's own
day, the captain chosen by a vote who closes it, the close-day conditions, one step a day, the
number of days and the end of the game."""

from dataclasses import replace

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.api.conftest import auth_header, join, register_facilitator
from tests.api.test_game import Game, new_game, roll_all, two_teams

pytestmark = pytest.mark.db


@pytest.fixture
def game(client: TestClient, db: Session) -> Game:
    """A started game with one team and one player (the same as in test_game.py)."""
    return new_game(client, db)


def team_of_two(client: TestClient, db: Session, **options) -> tuple[Game, Game]:
    """Team Alpha with Anna (who joined first) and Bob, started."""
    anna = new_game(client, db, start=False, **options)
    bob = join(client, anna.session()["join_code"], "Bob", anna.team_id)
    started = client.post(f"/v1/sessions/{anna.session_id}/start", headers=anna.facilitator)
    assert started.status_code == 200, started.text
    return anna, replace(anna, player=auth_header(bob["access_token"]))


def team(game: Game) -> dict:
    return next(t for t in game.teams() if t["id"] == game.team_id)


def member_ids(game: Game) -> dict[str, str]:
    return {vote["display_name"]: vote["participant_id"] for vote in team(game)["votes"]}


def vote(game: Game, for_id: str, team_id: str | None = None):
    return game.client.post(
        f"/v1/teams/{team_id or game.team_id}/captain-vote",
        json={"participant_id": for_id},
        headers=game.player,
    )


def set_captain(game: Game, participant_id: str | None, headers: dict[str, str] | None = None):
    return game.client.put(
        f"/v1/sessions/{game.session_id}/teams/{game.team_id}/captain",
        json={"participant_id": participant_id},
        headers=headers or game.facilitator,
    )


def ready_to_close(game: Game, dice: list[int]) -> None:
    """Roll the three dice and spend one point on card 6 (in Analysis since the start)."""
    roll_all(game, dice)
    assert game.spend(6, "analysis", 1).status_code == 200


# --------------------------------------------------------------------------- the captain


def test_the_first_member_is_captain_until_the_votes_say_otherwise(client: TestClient, db: Session):
    anna, bob = team_of_two(client, db)
    ids = member_ids(anna)

    before = team(anna)
    anna_for_bob = vote(anna, ids["Bob"])
    tie = vote(bob, ids["Anna"])  # one vote each: Anna joined first
    bob_for_himself = vote(bob, ids["Bob"])  # a changed vote

    assert (before["captain_name"], before["captain_by_facilitator"]) == ("Anna", False)
    assert [(v["display_name"], v["votes"]) for v in before["votes"]] == [("Anna", 0), ("Bob", 0)]
    assert anna_for_bob.status_code == 200, anna_for_bob.text
    assert anna_for_bob.json()["captain_name"] == "Bob"
    assert tie.json()["captain_name"] == "Anna"
    assert bob_for_himself.json()["captain_name"] == "Bob"
    assert [(v["display_name"], v["votes"]) for v in bob_for_himself.json()["votes"]] == [
        ("Anna", 0),
        ("Bob", 2),
    ]
    assert bob.board()["captain_name"] == "Bob"
    assert (bob.board()["is_captain"], anna.board()["is_captain"]) == (True, False)


def test_a_player_reads_the_own_vote_so_the_vote_form_can_close(client: TestClient, db: Session):
    anna, bob = team_of_two(client, db)
    ids = member_ids(anna)
    before = anna.board()["my_vote_id"]

    voted = vote(anna, ids["Bob"])
    after_vote = anna.board()["my_vote_id"]
    vote(anna, ids["Anna"])  # "Change vote"
    teams_url = f"/v1/sessions/{anna.session_id}/teams"
    [as_anna] = client.get(teams_url, headers=anna.player).json()
    [as_bob] = client.get(teams_url, headers=bob.player).json()
    as_facilitator = client.get(f"/v1/teams/{anna.team_id}/board", headers=anna.facilitator)

    assert before is None
    assert voted.json()["my_vote_id"] == ids["Bob"]
    assert after_vote == ids["Bob"]
    assert anna.board()["my_vote_id"] == ids["Anna"]
    assert as_anna["my_vote_id"] == ids["Anna"]
    assert (bob.board()["my_vote_id"], as_bob["my_vote_id"]) == (None, None)  # Bob has not voted
    assert as_facilitator.json()["my_vote_id"] is None
    assert team(anna)["my_vote_id"] is None  # the facilitator's team list


def test_a_vote_goes_only_to_a_member_of_the_own_team(client: TestClient, db: Session):
    alpha, beta = two_teams(client, db)
    anna_id = member_ids(alpha)["Anna"]
    boris_id = member_ids(beta)["Boris"]

    for_other_team = vote(alpha, boris_id)
    in_other_team = vote(alpha, boris_id, team_id=beta.team_id)

    assert for_other_team.status_code == 422
    assert for_other_team.json()["error"]["message"] == "Vote for a member of your own team"
    assert in_other_team.status_code == 403
    assert vote(alpha, anna_id).status_code == 200


def test_the_facilitator_sets_the_captain_and_hands_the_choice_back(
    client: TestClient, db: Session
):
    anna, bob = team_of_two(client, db)
    ids = member_ids(anna)
    vote(anna, ids["Anna"])

    override = set_captain(anna, ids["Bob"])
    still_bob = vote(bob, ids["Anna"])  # two votes for Anna, the facilitator's choice stays
    by_player = set_captain(anna, ids["Anna"], headers=anna.player)
    back = set_captain(anna, None)

    assert override.status_code == 200, override.text
    assert (override.json()["captain_name"], override.json()["captain_by_facilitator"]) == (
        "Bob",
        True,
    )
    assert still_bob.json()["captain_name"] == "Bob"
    assert by_player.status_code == 403
    assert (back.json()["captain_name"], back.json()["captain_by_facilitator"]) == ("Anna", False)


def test_the_captain_must_be_a_member_of_the_team(client: TestClient, db: Session):
    alpha, beta = two_teams(client, db)

    refused = set_captain(alpha, member_ids(beta)["Boris"])

    assert refused.status_code == 422
    assert refused.json()["error"]["message"] == "The captain must be a member of the team"


def test_the_public_team_list_shows_no_player_names(client: TestClient, db: Session):
    alpha = new_game(client, db)

    [listed] = client.get(f"/v1/join/{alpha.session()['join_code']}/teams").json()

    assert listed["name"] == "Alpha"
    assert (listed["captain_name"], listed["votes"]) == (None, [])


# --------------------------------------------------------------------------- closing a day


def test_only_the_captain_closes_the_day_and_only_when_it_is_played(
    client: TestClient, db: Session, dice: list[int]
):
    anna, bob = team_of_two(client, db)  # Anna is the captain

    by_bob = bob.close_day(expected_day=1)
    too_early = anna.close_day(expected_day=1)
    ready_to_close(anna, dice)
    closed = anna.close_day(expected_day=1)

    assert by_bob.status_code == 403
    assert by_bob.json()["error"]["message"] == "Only the captain of the team closes its day"
    assert too_early.status_code == 422
    assert too_early.json()["error"]["message"] == (
        "Day 1 cannot close yet. Roll the Analysis, Development and Testing dice. "
        "Spend at least one point."
    )
    assert closed.status_code == 200, closed.text
    board = closed.json()
    assert (board["day"], board["is_captain"], board["dice"]) == (2, True, [])
    assert board["close_day"]["allowed"] is False


def test_the_board_lists_what_is_missing_before_the_day_can_close(game: Game, dice: list[int]):
    start = game.board()["close_day"]
    dice.append(4)
    game.roll("analysis")
    rolled_one = game.board()["close_day"]
    game.spend(6, "analysis", 1)
    spent = game.board()["close_day"]

    assert start == {
        "allowed": False,
        "reasons": [
            "Roll the Analysis, Development and Testing dice.",
            "Spend at least one point.",
        ],
    }
    assert rolled_one["reasons"] == [
        "Roll the Development and Testing dice.",
        "Spend at least one point.",
    ]
    assert spent["reasons"] == ["Roll the Development and Testing dice."]
    dice.append(2)
    game.roll("development")
    assert game.board()["close_day"]["reasons"] == ["Roll the Testing die."]


def test_a_stale_close_is_refused_so_a_second_click_closes_nothing(game: Game, dice: list[int]):
    ready_to_close(game, dice)
    assert game.close_day(expected_day=1).status_code == 200

    again = game.close_day(expected_day=1)

    assert again.status_code == 409
    assert again.json()["error"]["message"] == "Alpha is on day 2, not day 1: reload the board"
    assert game.board()["day"] == 2


def test_only_the_facilitator_forces_a_day_past_its_conditions(game: Game):
    by_captain = game.close_day(expected_day=1, force=True)
    unforced = game.close_day(expected_day=1, headers=game.facilitator)
    forced = game.close_day(expected_day=1, force=True, headers=game.facilitator)

    assert by_captain.status_code == 403
    assert unforced.status_code == 422
    assert forced.status_code == 200, forced.text
    assert forced.json()["day"] == 2


def test_a_die_an_event_forbids_today_is_not_needed_to_close(game: Game, dice: list[int]):
    skip = game.trigger(
        title="Server down",
        description="No development today.",
        effect="skip_roll",
        stage="development",
    )
    assert skip.status_code == 201, skip.text
    dice.extend([3, 3])
    game.roll("analysis")
    game.roll("testing")
    game.spend(6, "analysis", 1)

    assert game.board()["close_day"] == {"allowed": True, "reasons": []}
    assert game.close_day(expected_day=1).status_code == 200


def test_refactoring_counts_as_the_spend_of_the_day(game: Game, dice: list[int]):
    assert game.trigger("technical_debt").status_code == 201
    roll_all(game, dice, value=4)
    refactored = game.post(f"/v1/teams/{game.team_id}/refactor", {})
    assert refactored.status_code == 200, refactored.text

    assert game.board()["close_day"]["allowed"] is True
    assert game.close_day(expected_day=1).status_code == 200


def test_no_day_closes_while_the_game_is_paused(game: Game, dice: list[int]):
    ready_to_close(game, dice)
    url = f"/v1/sessions/{game.session_id}/pause"
    game.client.post(url, json={"paused": True}, headers=game.facilitator)

    refused = game.close_day(expected_day=1)
    forced = game.close_day(expected_day=1, force=True, headers=game.facilitator)

    assert (refused.status_code, forced.status_code) == (409, 409)
    assert refused.json()["error"]["message"] == "Game paused"
    assert game.board()["close_day"]["reasons"] == ["The game is paused."]


# --------------------------------------------------------------------------- own pace, the end


def test_every_team_has_its_own_day(client: TestClient, db: Session, dice: list[int]):
    alpha, beta = two_teams(client, db)

    alpha.close_day(expected_day=1, force=True, headers=alpha.facilitator)
    dice.append(5)
    rolled = alpha.roll("analysis")
    days = {t["name"]: t["current_day"] for t in alpha.teams()}

    assert days == {"Alpha": 2, "Beta": 1}
    assert alpha.session()["current_day"] == 2  # the highest day of any team
    assert rolled.json()["day"] == 2
    assert (alpha.board()["day"], beta.board()["day"]) == (2, 1)
    beta_rolls = {d["stage"] for d in beta.board()["dice"]}
    assert beta_rolls == set()  # Alpha's day-2 roll is not Beta's day-1 roll


def test_a_team_finishes_after_its_last_day_and_the_game_after_the_last_team(
    client: TestClient, db: Session, dice: list[int]
):
    alpha, beta = two_teams(client, db, settings={"total_days": 2})
    for day in (1, 2):
        assert (
            alpha.close_day(expected_day=day, force=True, headers=alpha.facilitator).status_code
            == 200
        )

    alpha_team = next(t for t in alpha.teams() if t["name"] == "Alpha")
    running = alpha.session()
    dice.append(4)
    late_roll = alpha.roll("analysis")
    late_close = alpha.close_day(expected_day=2, force=True, headers=alpha.facilitator)
    for day in (1, 2):
        beta.close_day(expected_day=day, force=True, headers=beta.facilitator)
    finished = alpha.session()

    assert (alpha_team["current_day"], alpha_team["finished"]) == (2, True)
    assert running["status"] == "running"
    assert alpha.board()["finished"] is True
    assert late_roll.status_code == 409
    assert late_roll.json()["error"]["message"] == "Your team has finished the game"
    assert late_close.status_code == 409
    assert (finished["status"], finished["current_day"]) == ("finished", 2)
    assert finished["finished_at"] is not None


def test_the_facilitator_finishes_the_game_for_every_team(client: TestClient, db: Session):
    alpha, _ = two_teams(client, db)
    url = f"/v1/sessions/{alpha.session_id}/finish"

    by_player = alpha.client.post(url, headers=alpha.player)
    finished = alpha.client.post(url, headers=alpha.facilitator)
    again = alpha.client.post(url, headers=alpha.facilitator)

    assert by_player.status_code == 403
    assert finished.status_code == 200, finished.text
    assert finished.json()["status"] == "finished"
    assert all(t["finished"] for t in alpha.teams())
    assert again.status_code == 409


def test_the_number_of_days_is_chosen_at_creation_and_changed_only_in_the_lobby(
    client: TestClient, db: Session
):
    facilitator = register_facilitator(client, "days@x.com")
    default = client.post("/v1/sessions", json={"name": "Default"}, headers=facilitator)
    short = client.post(
        "/v1/sessions", json={"name": "Short", "total_days": 3}, headers=facilitator
    )
    too_long = client.post(
        "/v1/sessions", json={"name": "Long", "total_days": 31}, headers=facilitator
    )
    settings = f"/v1/sessions/{short.json()['id']}/settings"
    changed = client.patch(settings, json={"total_days": 5}, headers=facilitator)
    game = new_game(client, db, email="running@x.com")
    late = client.patch(
        f"/v1/sessions/{game.session_id}/settings", json={"total_days": 5}, headers=game.facilitator
    )

    assert default.json()["total_days"] == 8
    assert short.json()["total_days"] == 3
    assert too_long.status_code == 422
    assert changed.status_code == 200, changed.text
    assert changed.json()["total_days"] == 5
    assert late.status_code == 409
    assert game.board()["total_days"] == 8


# --------------------------------------------------------------------------- one step a day


def test_cards_placed_at_the_start_count_as_entered_before_day_one(game: Game):
    assert all(card["entered_today"] is False for card in game.board()["cards"])


def test_a_card_pulled_today_can_be_worked_on_at_once(game: Game, dice: list[int]):
    pulled = game.move(1, "analysis")  # card 1 waited in the backlog
    dice.extend([6, 6])
    game.roll("analysis")
    game.roll("development")

    own_points = game.spend(1, "analysis", 1)
    help_points = game.spend(1, "development", 2, help=True)
    flags = {card["number"]: card["entered_today"] for card in game.board()["cards"]}
    moved_today = game.move(1, "development")
    game.next_day()
    moved_tomorrow = game.move(1, "development")

    assert pulled.status_code == 200, pulled.text
    assert pulled.json()["card"]["entered_today"] is True
    assert own_points.status_code == 200, own_points.text
    assert help_points.status_code == 200, help_points.text
    assert (flags[1], flags[6]) == (True, False)
    assert moved_today.status_code == 422
    assert moved_tomorrow.status_code == 200, moved_tomorrow.text


def test_a_card_moves_one_stage_a_day(game: Game, dice: list[int]):
    dice.append(6)
    game.roll("analysis")
    game.spend(6, "analysis", 2)
    game.next_day()
    assert game.move(6, "development").status_code == 200
    dice.append(6)
    game.roll("development")
    worked = game.spend(6, "development", 3)

    again = game.move(6, "testing")

    assert worked.status_code == 200, worked.text
    assert again.status_code == 422
    assert again.json()["error"]["message"] == (
        "ID-6 was finished in Development today: it can move on from day 3"
    )


def test_a_card_without_work_in_a_stage_waits_there_for_the_next_day(
    client: TestClient, db: Session
):
    no_development = {6: {"testing": 2}}
    game = new_game(client, db, squares=no_development)  # ready in Analysis from the start
    assert game.move(6, "development").status_code == 200

    again = game.move(6, "testing")

    assert again.status_code == 422
    assert again.json()["error"]["message"] == (
        "ID-6 entered Development today: it can move on from day 2"
    )
    game.next_day()
    assert game.move(6, "testing").status_code == 200


def test_the_log_names_the_captain_who_closed_the_day(
    client: TestClient, db: Session, game: Game, dice: list[int]
):
    roll_all(game, dice)
    game.spend(6, "analysis", 2)
    assert game.close_day().status_code == 200

    row = db.execute(
        sa.text(
            "SELECT m.day, m.from_state, m.to_state, p.display_name, m.is_manual "
            "FROM card_movements m JOIN participants p ON p.id = m.actor_participant_id "
            "ORDER BY m.id DESC LIMIT 1"
        )
    ).one()
    assert tuple(row) == (1, "in_progress", "ready", "Anna", False)


def test_cards_pulled_by_an_event_count_as_entered_today(game: Game, dice: list[int]):
    pushed = game.trigger(
        title="Investor visit", description="Pull one more card.", effect="pull_cards", amount=1
    )
    dice.append(6)
    game.roll("analysis")
    worked = game.spend(1, "analysis", 1)

    assert pushed.status_code == 201, pushed.text
    assert game.card(1)["stage"] == "analysis"
    assert game.card(1)["entered_today"] is True
    assert worked.status_code == 200, worked.text
