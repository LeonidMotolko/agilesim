"""Events of the facilitator's own with an effect the server enforces (an extension after the
supervisor's feedback), and the effect sentence every event carries."""

import uuid
from typing import Any

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from agilesim.db.enums import EventSource
from agilesim.db.models import Card, GameEvent
from tests.api.test_events import BIG_BACKLOG, apply, events
from tests.api.test_game import Game, new_game, two_teams

pytestmark = pytest.mark.db

BLOCK_TEXT = (
    "Blocks the 1 most valuable card in Development of every team until 3 Development points "
    "are spent on it"
)


def add_event(game: Game, title: str = "Own event", **effect: Any):
    body = {"title": title, "description": "Read aloud by the facilitator.", **effect}
    return game.client.post(
        f"/v1/sessions/{game.session_id}/events", json=body, headers=game.facilitator
    )


def add_and_apply(game: Game, title: str = "Own event", **effect: Any) -> dict:
    """An own event applies at once to every team still playing (0017)."""
    created = add_event(game, title, **effect)
    assert created.status_code == 201, created.text
    assert created.json()["status"] == "applied"
    return created.json()


def to_development(game: Game, dice: list[int], numbers: tuple[int, ...] = (6, 5)) -> None:
    """Day 1: an Analysis roll of 6 finishes the Analysis of the cards; they enter Development."""
    dice.append(6)
    assert game.roll("analysis").status_code == 200
    for number in numbers:
        assert game.spend(number, "analysis", 2).status_code == 200
        assert game.move(number, "development").status_code == 200


def to_testing(game: Game, dice: list[int]) -> None:
    """Cards 6 and 5 enter Development on day 1 and Testing on day 2 (one step a day)."""
    to_development(game, dice)
    game.next_day()  # day 2
    dice.append(6)
    assert game.roll("development").status_code == 200
    for number in (6, 5):
        assert game.spend(number, "development", 3).status_code == 200
        assert game.move(number, "testing").status_code == 200


def blocked(game: Game) -> list[int]:
    return sorted(card["number"] for card in game.board()["cards"] if card["is_blocked"])


# --------------------------------------------------------------------------- effect sentences


def test_every_scenario_event_explains_its_effect(client: TestClient, db: Session):
    game = new_game(client, db, cards=BIG_BACKLOG, emergency=True)
    codes = (
        "marketing_push",
        "integration_error",
        "testing_pile_up",
        "technical_debt",
        "critical_bug",
    )
    for code in codes:
        assert game.trigger(code).status_code == 201

    by_title = {event["title"]: event for event in events(client, game)}
    # Keyed by the day the scenario suggests each event.
    by_day = {
        2: by_title["Marketing push"],
        3: by_title["Integration error"],
        4: by_title["Testing pile-up"],
        6: by_title["Technical debt"],
        7: by_title["Critical bug"],
    }

    marketing = by_day[2]
    assert marketing["effect_text"] == (
        "Pulls the cards ID-107, ID-108 and ID-106 into Analysis if they are still in the backlog"
    )
    assert (marketing["effect_stage"], marketing["effect_amount"]) == (None, 3)
    integration = by_day[3]
    assert integration["effect_text"] == BLOCK_TEXT
    assert (
        integration["effect"],
        integration["effect_stage"],
        integration["effect_amount"],
        integration["effect_points"],
    ) == ("block_top_card", "development", 1, 3)
    assert by_day[4]["effect_text"] == "No effect on the boards"
    assert by_day[6]["effect_text"] == (
        "Each team may spend today's whole Development roll on refactoring; later Development "
        "rolls give 1 point more"
    )
    assert by_day[7]["effect_text"] == (
        "Adds the $0 emergency card to Analysis of every team; all dice go to it until it is Done"
    )


def test_an_own_event_without_an_effect_only_informs(client: TestClient, db: Session):
    game = new_game(client, db)

    event = add_and_apply(game, "Fire drill")

    assert (event["effect"], event["effect_text"]) == ("none", "No effect on the boards")
    assert (event["effect_stage"], event["effect_amount"], event["effect_points"]) == (
        None,
        None,
        None,
    )
    assert game.board()["rules_today"] == []


def test_an_own_event_from_before_the_effects_reads_as_no_effect(client: TestClient, db: Session):
    game = new_game(client, db)
    db.add(
        GameEvent(
            session_id=uuid.UUID(game.session_id),
            day=1,
            title="Old manual event",
            description="d",
            source=EventSource.MANUAL,
        )
    )
    db.flush()

    [event] = events(client, game)

    assert (event["effect"], event["effect_text"]) == (None, "No effect on the boards")
    assert apply(client, game, event).json()["status"] == "applied"


def test_an_event_from_the_ai_proposal_is_marked_as_such(client: TestClient, db: Session):
    game = new_game(client, db)

    created = add_event(game, effect="skip_roll", stage="testing", from_ai=True)

    assert created.status_code == 201, created.text
    assert created.json()["source"] == "ai"
    assert created.json()["effect_text"] == "The Testing die is not rolled today"


# --------------------------------------------------------------------------- validation


@pytest.mark.parametrize(
    ("effect", "message"),
    [
        ({"effect": "skip_roll"}, "Choose the stage whose die is not rolled"),
        ({"effect": "roll_modifier", "points": 1}, "Choose the stage whose rolls change"),
        (
            {"effect": "roll_modifier", "stage": "testing"},
            "A roll changes by -3 to +3 points, not 0",
        ),
        (
            {"effect": "roll_modifier", "stage": "testing", "points": 0},
            "A roll changes by -3 to +3 points, not 0",
        ),
        (
            {"effect": "roll_modifier", "stage": "testing", "points": -4},
            "A roll changes by -3 to +3 points, not 0",
        ),
        ({"effect": "block_top_card", "amount": 0}, "Block 1 to 3 cards"),
        ({"effect": "block_top_card", "amount": 4}, "Block 1 to 3 cards"),
        ({"effect": "block_top_card", "points": 7}, "Unblocking needs 1 to 6 points"),
        ({"effect": "pull_cards"}, "Pull 1 to 5 cards"),
        ({"effect": "pull_cards", "amount": 6}, "Pull 1 to 5 cards"),
    ],
)
def test_an_effect_with_wrong_parameters_is_refused(
    client: TestClient, db: Session, effect: dict, message: str
):
    game = new_game(client, db)

    refused = add_event(game, **effect)

    assert refused.status_code == 422
    assert refused.json()["error"] == {"code": "rule_violation", "message": message}
    assert events(client, game) == []


@pytest.mark.parametrize(
    "effect",
    [{"effect": "dev_roll_bonus"}, {"effect": "emergency_card"}, {"stage": "done"}],
    ids=["scenario-only", "emergency", "stage"],
)
def test_an_effect_outside_the_catalogue_is_invalid(client: TestClient, db: Session, effect: dict):
    game = new_game(client, db)

    refused = add_event(game, **effect)

    assert refused.status_code == 422
    assert refused.json()["error"]["code"] == "validation_error"


@pytest.mark.parametrize(
    "text",
    [
        {"title": "   "},
        {"title": "Power\x00cut"},
        {"description": "  \n "},
        {"description": "Offline\x00"},
    ],
    ids=["blank-title", "nul-title", "blank-description", "nul-description"],
)
def test_a_blank_text_or_a_control_character_is_invalid(
    client: TestClient, db: Session, text: dict
):
    """A blank title was stored as ""; a NUL byte made the database fail with a 500 (B4, C1)."""
    game = new_game(client, db)
    body = {"title": "Own event", "description": "Read aloud.", **text}

    refused = game.client.post(
        f"/v1/sessions/{game.session_id}/events", json=body, headers=game.facilitator
    )

    assert refused.status_code == 422
    assert refused.json()["error"]["code"] == "validation_error"
    assert events(client, game) == []


def test_the_text_of_an_event_is_stored_without_surrounding_space_and_keeps_its_lines(
    client: TestClient, db: Session
):
    game = new_game(client, db)

    created = add_event(game, "  Fire drill  ", description="Line one.\nLine two.\t")

    assert created.status_code == 201, created.text
    assert (created.json()["title"], created.json()["description"]) == (
        "Fire drill",
        "Line one.\nLine two.",
    )


def test_defaults_are_filled_and_unused_parameters_dropped(client: TestClient, db: Session):
    game = new_game(client, db)

    block = add_event(game, effect="block_top_card").json()
    skip = add_event(game, effect="skip_roll", stage="testing", amount=2, points=3).json()
    plain = add_event(game, stage="analysis", amount=1, points=2).json()

    assert (block["effect_stage"], block["effect_amount"], block["effect_points"]) == (
        "development",
        1,
        3,
    )
    assert block["effect_text"] == BLOCK_TEXT
    assert (skip["effect_stage"], skip["effect_amount"], skip["effect_points"]) == (
        "testing",
        None,
        None,
    )
    assert (plain["effect"], plain["effect_stage"], plain["effect_amount"]) == ("none", None, None)


# --------------------------------------------------------------------------- block cards


def test_a_block_in_testing_is_removed_only_by_testing_points(
    client: TestClient, db: Session, dice: list[int]
):
    game = new_game(client, db)
    to_testing(game, dice)
    game.next_day()  # day 3: the cards entered Testing yesterday

    event = add_and_apply(
        game, "Test server down", effect="block_top_card", stage="testing", points=2
    )

    assert event["effect_text"] == (
        "Blocks the 1 most valuable card in Testing of every team until 2 Testing points are "
        "spent on it"
    )
    assert blocked(game) == [6]  # card 5 is less valuable
    refused_move = game.move(6, "done")
    assert refused_move.json()["error"]["message"] == "Card blocked"
    dice.extend([5, 6])
    game.roll("testing")
    game.roll("analysis")

    help_refused = game.spend(6, "analysis", 2, help=True)
    assert help_refused.status_code == 422
    assert help_refused.json()["error"]["message"] == (
        "Card blocked: only Testing points can unblock it"
    )
    first = game.spend(6, "testing", 1)
    assert first.status_code == 200, first.text
    assert (first.json()["squares_crossed"], first.json()["card"]["is_blocked"]) == (0, True)
    too_many = game.spend(6, "testing", 2)
    assert too_many.json()["error"]["message"] == (
        "Only 1 more point is needed to unblock the card"
    )
    last = game.spend(6, "testing", 1)
    assert last.json()["card"]["is_blocked"] is False
    assert last.json()["card"]["squares_left"]["testing"] == 2  # the points went to the block
    assert last.json()["points_left"] == 3
    working = game.spend(6, "testing", 2)
    assert working.json()["card"]["squares_left"]["testing"] == 0


def test_a_block_hits_the_most_valuable_cards_of_every_team(
    client: TestClient, db: Session, dice: list[int]
):
    alpha, beta = two_teams(client, db)
    to_development(alpha, dice, (6, 5, 4))
    to_development(beta, dice, (6, 5, 4))

    add_and_apply(alpha, "Server outage", effect="block_top_card", amount=2, points=1)

    assert blocked(alpha) == [5, 6]
    assert blocked(beta) == [5, 6]
    alpha.next_day()  # day 2 of both teams: the cards entered Development yesterday
    dice.append(4)
    beta.roll("development")
    freed = beta.spend(6, "development", 1)  # one point frees a card of this event
    assert freed.json()["card"]["is_blocked"] is False
    assert blocked(beta) == [5]


def test_a_block_takes_ready_cards_too_but_not_blocked_ones(
    client: TestClient, db: Session, dice: list[int]
):
    """BA US-12: the most valuable card in Development, whether in progress or ready."""
    game = new_game(client, db)
    to_development(game, dice)
    game.next_day()  # day 2
    dice.append(3)
    game.roll("development")
    game.spend(6, "development", 3)  # card 6 is ready in Development

    add_and_apply(game, "Outage", effect="block_top_card")
    assert game.card(6)["state"] == "ready"
    assert blocked(game) == [6]
    add_and_apply(game, "Second outage", effect="block_top_card")
    assert blocked(game) == [5, 6]  # the second event takes the next card


def test_a_block_skips_cards_that_left_the_stage_or_are_blocked_already(
    client: TestClient, db: Session, dice: list[int]
):
    """The cards an event blocks are locked in card-id order and only then picked (V1-02: no
    deadlock with a player's spend or move, no block on a card that has just left the stage).

    A real race needs two transactions on two connections at the same time; the API tests run
    every request on the one rolled-back connection of the test, so they cannot show it. This
    test checks that the pick under the lock still chooses the right cards.
    """
    game = new_game(client, db)
    to_development(game, dice, (6, 5, 4))
    add_and_apply(game, "Outage", effect="block_top_card")
    assert blocked(game) == [6]
    game.next_day()  # day 2
    dice.append(3)
    assert game.roll("development").status_code == 200
    assert game.spend(5, "development", 3).status_code == 200
    assert game.move(5, "testing").status_code == 200

    add_and_apply(game, "Bigger outage", effect="block_top_card", amount=3)

    # Card 6 was blocked already and card 5 has left Development: only card 4 is left to block.
    assert blocked(game) == [4, 6]
    assert game.card(5)["stage"] == "testing"


def test_a_correction_removes_the_block_and_its_points(
    client: TestClient, db: Session, dice: list[int]
):
    game = new_game(client, db)
    to_development(game, dice)
    add_and_apply(game, "Outage", effect="block_top_card", points=1)

    corrected = client.post(
        f"/v1/teams/{game.team_id}/cards/{game.card(6)['id']}/correct",
        json={"to_stage": "development", "to_state": "ready", "comment": "Wrong block"},
        headers=game.facilitator,
    )

    assert corrected.status_code == 200, corrected.text
    assert corrected.json()["is_blocked"] is False
    card_id = uuid.UUID(corrected.json()["id"])
    assert db.scalar(sa.select(Card.unblock_points).where(Card.id == card_id)) is None


# --------------------------------------------------------------------------- no roll for a stage


def test_a_skipped_die_cannot_be_rolled_by_any_team_today(
    client: TestClient, db: Session, dice: list[int]
):
    alpha, beta = two_teams(client, db)
    add_and_apply(alpha, "Testers at a workshop", effect="skip_roll", stage="testing")

    for team in (alpha, beta):
        refused = team.roll("testing")
        assert refused.status_code == 422
        assert refused.json()["error"]["message"] == (
            "No Testing roll today: Testers at a workshop"
        )
        board = team.board()
        assert board["rules_today"] == ["The Testing die is not rolled today"]
        assert board["no_roll_stages"] == ["testing"]
    dice.append(4)
    assert alpha.roll("analysis").status_code == 200  # the other dice are rolled as usual


def test_with_a_skipped_die_the_day_can_be_closed_after_the_other_rolls(
    client: TestClient, db: Session, dice: list[int]
):
    game = new_game(client, db)
    add_and_apply(game, "Testers at a workshop", effect="skip_roll", stage="testing")
    dice.extend([3, 4])

    game.roll("analysis")
    game.roll("development")
    game.spend(6, "analysis", 1)

    step = client.get(f"/v1/sessions/{game.session_id}/step", headers=game.facilitator).json()
    assert step["code"] == "close"
    assert step["detail"].startswith("Alpha: day 1, ready to close.")
    assert game.close_day().status_code == 200


def test_a_skip_lasts_only_for_the_day_of_the_event(
    client: TestClient, db: Session, dice: list[int]
):
    game = new_game(client, db)
    add_and_apply(game, "Testers at a workshop", effect="skip_roll", stage="testing")

    game.next_day()  # day 2

    board = game.board()
    assert (board["rules_today"], board["no_roll_stages"]) == ([], [])
    dice.append(3)
    assert game.roll("testing").status_code == 200


def test_a_skip_triggered_after_the_roll_keeps_the_roll(
    client: TestClient, db: Session, dice: list[int]
):
    game = new_game(client, db)
    dice.append(5)

    rolled = game.roll("testing")
    assert rolled.status_code == 200
    add_and_apply(game, "Testers at a workshop", effect="skip_roll", stage="testing")

    board = game.board()
    assert [die["stage"] for die in board["dice"]] == ["testing"]  # the roll stays
    assert board["no_roll_stages"] == ["testing"]


# --------------------------------------------------------------------------- change a roll


def test_a_roll_modifier_changes_the_points_of_every_roll_of_the_stage(
    client: TestClient, db: Session, dice: list[int]
):
    alpha, beta = two_teams(client, db)
    add_and_apply(alpha, "Pair programming", effect="roll_modifier", stage="analysis", points=2)
    dice.extend([5, 3, 4])

    rolled = alpha.roll("analysis")
    assert rolled.json() == {
        "stage": "analysis",
        "day": 1,
        "value": 5,
        "points": 7,
        "points_left": 7,
    }
    assert beta.roll("analysis").json()["points"] == 5
    assert alpha.roll("testing").json()["points"] == 4  # another stage: unchanged
    spent = alpha.spend(6, "analysis", 2)
    assert spent.json()["points_left"] == 5
    analysis = next(die for die in alpha.board()["dice"] if die["stage"] == "analysis")
    assert (analysis["value"], analysis["points"], analysis["points_left"]) == (5, 7, 5)
    assert alpha.board()["rules_today"] == ["Analysis rolls give 2 points more today"]


def test_a_roll_never_gives_less_than_nothing(client: TestClient, db: Session, dice: list[int]):
    game = new_game(client, db)
    add_and_apply(game, "Testers are sick", effect="roll_modifier", stage="testing", points=-1)
    add_and_apply(game, "Flu", effect="roll_modifier", stage="testing", points=-1)
    dice.append(1)

    rolled = game.roll("testing")

    assert (rolled.json()["value"], rolled.json()["points"]) == (1, 0)
    assert game.board()["rules_today"] == [
        "Testing rolls give 1 point fewer today",
        "Testing rolls give 1 point fewer today",
    ]


def test_a_modifier_applied_after_spending_leaves_no_negative_points(
    client: TestClient, db: Session, dice: list[int]
):
    game = new_game(client, db)
    dice.append(2)
    game.roll("analysis")
    game.spend(6, "analysis", 2)

    add_and_apply(game, "Meeting", effect="roll_modifier", stage="analysis", points=-1)

    analysis = game.board()["dice"][0]
    assert (analysis["points"], analysis["points_left"]) == (1, 0)
    refused = game.spend(5, "analysis", 1)
    assert refused.json()["error"]["message"] == "Only 0 points left"


def test_a_replayed_spend_counts_the_modifier_too(client: TestClient, db: Session, dice: list[int]):
    game = new_game(client, db)
    add_and_apply(game, "Focus day", effect="roll_modifier", stage="analysis", points=1)
    dice.append(4)
    game.roll("analysis")
    request_id = str(uuid.uuid4())

    first = game.spend(6, "analysis", 2, request_id)
    again = game.spend(6, "analysis", 2, request_id)

    assert first.json()["points_left"] == 3
    assert (again.json()["replayed"], again.json()["points_left"]) == (True, 3)


def test_a_modifier_lasts_only_for_the_day_of_the_event(
    client: TestClient, db: Session, dice: list[int]
):
    game = new_game(client, db)
    add_and_apply(game, "Focus day", effect="roll_modifier", stage="analysis", points=3)
    game.next_day()
    dice.append(2)

    assert game.roll("analysis").json()["points"] == 2


# --------------------------------------------------------------------------- pull cards


def test_pull_cards_takes_the_most_valuable_backlog_cards_of_every_team(
    client: TestClient, db: Session
):
    alpha, beta = two_teams(client, db, cards=BIG_BACKLOG)

    event = add_and_apply(alpha, "Investor visit", effect="pull_cards", amount=2)

    assert event["effect_text"] == "Pulls the 2 most valuable backlog cards into Analysis"
    for team in (alpha, beta):
        stages = {card["number"]: card["stage"] for card in team.board()["cards"]}
        assert [stages[n] for n in (4, 3)] == ["analysis", "analysis"]
        assert [stages[n] for n in (2, 1)] == ["backlog", "backlog"]
        assert team.card(4)["state"] == "in_progress"


def test_pull_cards_skips_a_card_a_player_has_pulled_already(client: TestClient, db: Session):
    """Like the block, the backlog cards are locked first and picked under the lock (V1-02);
    see the block test above for why the race itself cannot be shown here."""
    alpha, beta = two_teams(client, db, cards=BIG_BACKLOG)
    assert alpha.move(4, "analysis").status_code == 200  # Anna pulls card 4 herself

    add_and_apply(alpha, "Investor visit", effect="pull_cards", amount=2)

    alpha_stages = {card["number"]: card["stage"] for card in alpha.board()["cards"]}
    beta_stages = {card["number"]: card["stage"] for card in beta.board()["cards"]}
    assert [alpha_stages[n] for n in (4, 3, 2, 1)] == [
        "analysis",
        "analysis",
        "analysis",
        "backlog",
    ]
    assert [beta_stages[n] for n in (4, 3, 2, 1)] == ["analysis", "analysis", "backlog", "backlog"]
