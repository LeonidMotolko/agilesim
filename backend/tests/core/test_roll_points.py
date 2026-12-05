"""Points of a roll after the technical-debt refactoring (US-14), without a database."""

import pytest

from agilesim.db.models import Team
from agilesim.services.game import roll_points


@pytest.mark.parametrize(
    ("stage", "day", "value", "points"),
    [
        ("development", 5, 3, 3),  # before refactoring: the face of the die
        ("development", 6, 3, 0),  # the refactoring day: the whole roll went to it
        ("development", 7, 3, 4),  # later: one point more
        ("development", 8, 6, 7),  # no cap at 6
        ("analysis", 7, 3, 3),  # other dice are not changed
    ],
)
def test_points_after_refactoring_on_day_six(stage: str, day: int, value: int, points: int):
    assert roll_points(Team(refactored_on_day=6), stage, day, value) == points


def test_a_team_that_did_not_refactor_gets_the_face_of_the_die():
    assert roll_points(Team(refactored_on_day=None), "development", 8, 6) == 6


@pytest.mark.parametrize(
    ("day", "value", "points"),
    [
        (5, 6, 6),  # before refactoring nothing changes
        (6, 6, 0),  # the refactoring day
        (7, 3, 4),  # the +1 still counts below the cap
        (8, 6, 6),  # US-14 "cap at 6 is a setting": a 6 stays a 6
    ],
)
def test_the_bonus_can_be_capped_at_six(day: int, value: int, points: int):
    team = Team(refactored_on_day=6)

    assert roll_points(team, "development", day, value, capped=True) == points
