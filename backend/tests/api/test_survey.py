"""The confidence survey (US-25): one question before and after the game, paired by name."""

import csv
import io

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.api.conftest import auth_header, join, register_facilitator
from tests.api.test_game import Game, new_game
from tests.api.test_live_updates import session_version, team_version

pytestmark = pytest.mark.db


@pytest.fixture
def game(client: TestClient, db: Session) -> Game:
    return new_game(client, db)


def answer(game: Game, phase: str, confidence: int, headers: dict[str, str] | None = None):
    return game.client.post(
        "/v1/participants/me/survey",
        json={"phase": phase, "confidence": confidence},
        headers=headers or game.player,
    )


def mine(game: Game, headers: dict[str, str] | None = None) -> dict:
    response = game.client.get("/v1/participants/me/survey", headers=headers or game.player)
    assert response.status_code == 200, response.text
    return response.json()


def finish(game: Game) -> None:
    for _ in range(8):
        game.next_day()


def test_a_player_answers_before_and_after_the_game(game: Game):
    assert mine(game) == {"pre": None, "post": None, "open_phase": "pre"}

    first = answer(game, "pre", 2)
    assert first.status_code == 201, first.text
    assert first.json() == {"pre": 2, "post": None, "open_phase": None}
    too_early = answer(game, "post", 4)
    assert too_early.status_code == 409
    assert too_early.json()["error"]["message"] == "This question is answered after the game"

    finish(game)
    assert mine(game)["open_phase"] == "post"
    assert answer(game, "post", 4).json() == {"pre": 2, "post": 4, "open_phase": None}
    too_late = answer(game, "pre", 3)
    assert too_late.status_code == 409
    assert too_late.json()["error"]["message"] == "This question is answered before the game ends"


def test_a_question_is_answered_once(client: TestClient, db: Session):
    lobby = new_game(client, db, start=False)  # the "pre" question opens in the lobby
    assert answer(lobby, "pre", 3).status_code == 201

    again = answer(lobby, "pre", 5)

    assert again.status_code == 409
    assert again.json()["error"]["message"] == "You have already answered this question"
    assert mine(lobby)["pre"] == 3


@pytest.mark.parametrize(
    "body", [{"phase": "pre", "confidence": 0}, {"phase": "pre", "confidence": 6}, {"phase": "x"}]
)
def test_the_answer_is_a_phase_and_a_confidence_of_one_to_five(game: Game, body: dict):
    response = game.client.post("/v1/participants/me/survey", json=body, headers=game.player)

    assert response.status_code == 422


def test_only_players_answer(game: Game):
    assert answer(game, "pre", 3, headers=game.facilitator).status_code == 403
    assert game.client.get("/v1/participants/me/survey").status_code == 401


def test_the_facilitator_sees_the_pairs_and_the_means(client: TestClient, game: Game):
    session = client.get(f"/v1/sessions/{game.session_id}", headers=game.facilitator).json()
    boris = auth_header(join(client, session["join_code"], "Boris")["access_token"])
    answer(game, "pre", 2)
    answer(game, "pre", 3, headers=boris)
    finish(game)
    answer(game, "post", 5)

    response = client.get(f"/v1/sessions/{game.session_id}/survey", headers=game.facilitator)

    assert response.status_code == 200, response.text
    assert response.json() == {
        "answers": [
            {"display_name": "Anna", "pre": 2, "post": 5},
            {"display_name": "Boris", "pre": 3, "post": None},
        ],
        "paired": 1,
        "mean_pre": 2.5,
        "mean_post": 5.0,
    }


def test_a_survey_without_answers_has_no_means(client: TestClient, game: Game):
    body = client.get(f"/v1/sessions/{game.session_id}/survey", headers=game.facilitator).json()

    assert body == {
        "answers": [{"display_name": "Anna", "pre": None, "post": None}],
        "paired": 0,
        "mean_pre": None,
        "mean_post": None,
    }


def test_the_survey_downloads_as_csv(client: TestClient, game: Game):
    session = client.get(f"/v1/sessions/{game.session_id}", headers=game.facilitator).json()
    formula = auth_header(join(client, session["join_code"], "=cmd")["access_token"])
    answer(game, "pre", 4)
    answer(game, "pre", 1, headers=formula)

    response = client.get(f"/v1/sessions/{game.session_id}/survey.csv", headers=game.facilitator)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    disposition = response.headers["content-disposition"]
    assert disposition == f'attachment; filename="Group_1_{session["join_code"]}_survey.csv"'
    header, *rows = csv.reader(io.StringIO(response.content.decode("utf-8-sig")))
    assert header == ["display_name", "pre", "post"]
    # The order follows the database collation; a formula-like name is written as text (M3).
    assert sorted(rows) == [["'=cmd", "1", ""], ["Anna", "4", ""]]


def test_the_results_belong_to_the_facilitator_of_the_session(client: TestClient, game: Game):
    other = register_facilitator(client, "survey@x.com")
    for path in ("survey", "survey.csv"):
        url = f"/v1/sessions/{game.session_id}/{path}"
        assert client.get(url, headers=other).status_code == 403
        assert client.get(url, headers=game.player).status_code == 403


def test_a_stored_answer_changes_the_versions_the_pages_poll(client: TestClient, game: Game):
    waiting = join(client, game.session()["join_code"], "Boris")  # no team yet
    team_before, session_before = team_version(game), session_version(game)

    answer(game, "pre", 3)  # Anna of team Alpha
    team_after, session_after = team_version(game), session_version(game)
    answer(game, "pre", 4, headers=auth_header(waiting["access_token"]))

    assert team_after != team_before  # Anna's page reloads
    assert session_after != session_before  # and the facilitator's
    assert session_version(game) != session_after  # a player without a team reaches it too
