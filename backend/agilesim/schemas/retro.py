"""Request and response bodies of the team retrospectives (US-22; 0020)."""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from agilesim.core.constants import MAX_RETRO_MINUTES


class RetroStart(BaseModel):
    minutes: int | None = Field(
        default=None,
        ge=1,
        le=MAX_RETRO_MINUTES,
        description="Length of the retrospective; null: the length set for the session",
    )


class RetroOut(BaseModel):
    """A retrospective of one team with the numbers of the days it looks back on."""

    id: uuid.UUID
    team_id: uuid.UUID
    team_name: str
    number: int = Field(description="1 for the team's first retrospective")
    first_day: int = Field(description="The first day it looks back on")
    after_day: int = Field(description="The last day it looks back on")
    minutes: int
    automatic: bool = Field(description="It started by itself after the day set for the session")
    started_at: datetime
    ended_at: datetime | None
    seconds_left: int | None = Field(
        description="Advisory timer: seconds left, 0 when up, null once it has ended"
    )
    done_cards: int = Field(description="Cards that reached Done in those days")
    stuck_cards: int = Field(description="Cards in Development or Testing at the end of them")
    money_earned: float
    points_spent: int
    roi: float | None = Field(description="Money per dice point; null before any spend")
