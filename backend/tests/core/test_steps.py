"""The step bar of the facilitator (US-32), without a database."""

from datetime import UTC, datetime

import pytest

from agilesim.db.enums import SessionStatus
from agilesim.db.models import GameSession
from agilesim.services.steps import HELP, TeamProgress, current_step


def game(day: int, status: SessionStatus = SessionStatus.RUNNING, paused: bool = False):
    paused_at = datetime.now(UTC) if paused else None
    return GameSession(status=status, current_day=day, total_days=8, paused_at=paused_at)


ALPHA_PLAYING = TeamProgress("Alpha", 3, finished=False, can_close=False)
ALPHA_READY = TeamProgress("Alpha", 3, finished=False, can_close=True)
BETA_READY = TeamProgress("Beta", 2, finished=False, can_close=True)
GAMMA_DONE = TeamProgress("Gamma", 8, finished=True, can_close=False)


def test_a_waiting_event_comes_first_but_never_stops_the_teams():
    step = current_step(game(3), [ALPHA_PLAYING, BETA_READY], ["Integration error"])

    assert (step.code, step.title) == ("decide_event", "Decide the waiting event")
    assert "Integration error" in step.detail
    assert "play on" in step.detail
    assert step.close_allowed is True


def test_a_paused_game_comes_before_everything_else():
    step = current_step(game(3, paused=True), [ALPHA_READY], ["Integration error"])

    assert (step.code, step.title, step.close_allowed) == ("paused", "Game paused", False)
    assert "resume" in step.detail


def test_the_step_lists_the_day_of_every_team():
    step = current_step(game(3), [ALPHA_PLAYING, BETA_READY, GAMMA_DONE], [])

    assert (step.code, step.title, step.close_allowed) == (
        "play",
        "Teams play at their own pace",
        True,
    )
    assert step.detail.startswith("Alpha: day 3; Beta: day 2, ready to close; Gamma: finished.")
    assert "captain closes the day" in step.detail


def test_when_every_team_still_playing_can_close_the_captains_close():
    step = current_step(game(3), [ALPHA_READY, BETA_READY, GAMMA_DONE], [])

    assert (step.code, step.title, step.close_allowed) == (
        "close",
        "Captains can close their days",
        True,
    )


@pytest.mark.parametrize(
    ("status", "code", "title"),
    [
        (SessionStatus.LOBBY, "lobby", "Add teams and start the game"),
        (SessionStatus.FINISHED, "finished", "The game is over: lead the debrief"),
    ],
)
def test_before_and_after_the_game(status: SessionStatus, code: str, title: str):
    step = current_step(game(0 if code == "lobby" else 8, status), [ALPHA_PLAYING], [])

    assert (step.code, step.title, step.close_allowed) == (code, title, False)


def test_the_lobby_counts_the_teams_and_the_days():
    step = current_step(game(0, SessionStatus.LOBBY), [ALPHA_PLAYING, BETA_READY], [])

    assert step.detail == "2 teams so far; 8 days"


def test_every_step_has_a_rule_to_show():
    assert set(HELP) == {"lobby", "paused", "decide_event", "retro", "play", "close", "finished"}
    assert all(len(text) > 80 for text in HELP.values())
