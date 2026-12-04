"""The step bar of the facilitator (US-32), without a database."""

import pytest

from agilesim.db.enums import SessionStatus
from agilesim.db.models import GameSession
from agilesim.services.steps import HELP, current_step


def game(day: int, status: SessionStatus = SessionStatus.RUNNING, wip: bool = False):
    return GameSession(status=status, current_day=day, wip_limits_enabled=wip)


def test_a_waiting_event_comes_first_and_blocks_closing_the_day():
    step = current_step(game(3), ["Integration error"], teams_total=2, teams_rolled=2)

    assert step.code == "decide_event"
    assert step.title == "Day 3: apply or dismiss the event"
    assert "Integration error" in step.detail
    assert step.close_allowed is False


def test_when_every_team_has_rolled_the_step_is_to_close_the_day():
    playing = current_step(game(3), [], teams_total=2, teams_rolled=1)
    done = current_step(game(3), [], teams_total=2, teams_rolled=2)

    assert playing.code == "play"
    assert playing.title == "Day 3: teams pull cards, roll the dice and move cards"
    assert playing.detail.startswith("1 of 2 teams have rolled today.")
    assert (done.code, done.title, done.close_allowed) == ("close", "Close day 3", True)


def test_day_four_announces_retrospective_one_and_day_eight_finishes_the_game():
    assert "Retrospective 1" in current_step(game(4), [], 1, 0).detail
    assert current_step(game(8, wip=True), [], 1, 1).title == "Finish the game"


def test_round_two_asks_for_the_wip_limits_until_they_are_on():
    assert current_step(game(5), [], 1, 0).code == "switch_on_wip"
    assert current_step(game(5, wip=True), [], 1, 0).code == "play"


@pytest.mark.parametrize(
    ("status", "code", "title"),
    [
        (SessionStatus.LOBBY, "lobby", "Add teams and start the game"),
        (SessionStatus.FINISHED, "finished", "The game is over: lead the debrief"),
    ],
)
def test_before_and_after_the_game(status: SessionStatus, code: str, title: str):
    step = current_step(game(0 if code == "lobby" else 8, status), [], 1, 0)

    assert (step.code, step.title, step.close_allowed) == (code, title, False)


def test_every_step_has_a_rule_to_show():
    assert set(HELP) == {"lobby", "decide_event", "switch_on_wip", "play", "close", "finished"}
    assert all(len(text) > 80 for text in HELP.values())
