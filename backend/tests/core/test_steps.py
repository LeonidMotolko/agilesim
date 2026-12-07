"""The step bar of the facilitator (US-32), without a database."""

from datetime import UTC, datetime

import pytest

from agilesim.db.enums import SessionStatus
from agilesim.db.models import GameSession
from agilesim.services.steps import HELP, current_step


def game(day: int, status: SessionStatus = SessionStatus.RUNNING, wip: bool = False, paused=False):
    paused_at = datetime.now(UTC) if paused else None
    return GameSession(status=status, current_day=day, wip_limits_enabled=wip, paused_at=paused_at)


def test_a_waiting_event_comes_first_and_blocks_closing_the_day():
    step = current_step(game(3), ["Integration error"], teams_total=2, teams_rolled=2)

    assert step.code == "decide_event"
    assert step.title == "Day 3: confirm the event"
    assert "Integration error" in step.detail
    assert "Close day 3" in step.detail
    assert step.close_allowed is False


def test_a_paused_game_comes_before_everything_else():
    step = current_step(game(3, paused=True), ["Integration error"], teams_total=2, teams_rolled=2)

    assert (step.code, step.title, step.close_allowed) == ("paused", "Game paused", False)
    assert "resume" in step.detail


def test_when_every_team_has_rolled_the_step_is_to_close_the_day():
    playing = current_step(game(3), [], teams_total=2, teams_rolled=1)
    done = current_step(game(3), [], teams_total=2, teams_rolled=2)

    assert playing.code == "play"
    assert playing.title == "Day 3: pull cards, then roll the dice"
    assert playing.detail.startswith("1 of 2 teams have rolled all three dice today.")
    assert (done.code, done.title, done.close_allowed) == ("close", "Close day 3", True)


def test_a_skipped_die_lowers_the_dice_each_team_must_roll():
    step = current_step(game(3), [], teams_total=2, teams_rolled=2, dice=2)

    assert (step.code, step.close_allowed) == ("close", True)
    assert step.detail.startswith("2 of 2 teams have rolled the 2 dice allowed today.")


def test_day_four_announces_retrospective_one_and_day_eight_finishes_the_game():
    assert "Retrospective 1" in current_step(game(4), [], 1, 0).detail
    assert current_step(game(8, wip=True), [], 1, 1).title == "Finish the game"


def test_round_two_asks_for_the_wip_limits_until_they_are_on():
    asking = current_step(game(5), [], 1, 1)

    assert (asking.code, asking.title) == ("switch_on_wip", "Day 5: switch on the WIP limits")
    assert asking.close_allowed is False  # m7: the day cannot be closed without the limits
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
    assert set(HELP) == {
        "lobby",
        "paused",
        "decide_event",
        "switch_on_wip",
        "play",
        "close",
        "finished",
    }
    assert all(len(text) > 80 for text in HELP.values())
