"""Request and response bodies of the game endpoints (board, dice, points, moves, results)."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from agilesim.db.enums import CardColumnState, EventEffect, EventSource, EventStatus

WorkStageCode = Literal["analysis", "development", "testing"]
TargetStageCode = Literal["backlog", "analysis", "development", "testing", "done"]


class CardOut(BaseModel):
    id: uuid.UUID
    number: int
    title: str
    value: float
    is_emergency: bool
    stage: str
    state: CardColumnState | None
    is_blocked: bool
    squares_left: dict[str, int]


class WipCounter(BaseModel):
    stage: str
    count: int
    limit: int | None


class DiceOut(BaseModel):
    stage: str
    day: int
    value: int = Field(description="The face of the die")
    points: int = Field(
        description="Points the roll gives: +1 on Development after refactoring (US-14), "
        "0 on the day the whole roll went to refactoring"
    )
    points_left: int


class BoardOut(BaseModel):
    team_id: uuid.UUID
    day: int
    wip_limits_enabled: bool
    cards: list[CardOut]
    wip: list[WipCounter]
    dice: list[DiceOut]
    timer_seconds_left: int | None = None
    paused: bool = False
    refactoring_available: bool = Field(
        default=False,
        description="Today the technical-debt event is applied and the team may refactor",
    )
    refactored_on_day: int | None = None


class MoveRequest(BaseModel):
    to_stage: TargetStageCode
    request_id: uuid.UUID = Field(description="Client-made id: a repeated request changes nothing")


class CorrectionRequest(BaseModel):
    """A manual correction by the facilitator (US-06): any column, logged with a comment."""

    to_stage: TargetStageCode
    to_state: Literal["in_progress", "ready"] | None = Field(
        default=None, description="Required for Analysis, Development and Testing"
    )
    comment: str = Field(min_length=1, max_length=500, description="Why the card is moved")


class MoveOut(BaseModel):
    card: CardOut
    replayed: bool = Field(description="True when this request id was already accepted")


class NextDayRequest(BaseModel):
    skip_events: bool = Field(
        default=False, description="Dismiss the events still waiting instead of refusing"
    )


class WipLimitsRequest(BaseModel):
    enabled: bool


class DiceRequest(BaseModel):
    stage: WorkStageCode


class SpendRequest(BaseModel):
    card_id: uuid.UUID
    source_stage: WorkStageCode = Field(description="The stage whose die points are spent")
    points: int = Field(ge=1, le=6)
    request_id: uuid.UUID


class SpendOut(BaseModel):
    card: CardOut
    points_spent: int
    squares_crossed: int
    points_lost_to_rounding: int
    points_left: int
    replayed: bool = False


class TeamResultOut(BaseModel):
    team_id: uuid.UUID
    team_name: str
    done_cards: int
    money_earned: float
    avg_lead_time_days: float | None
    avg_cycle_time_days: float | None
    money_rank: int
    points_spent: int = 0
    roi: float | None = Field(
        default=None, description="Money earned per dice point spent; null before any spend"
    )


class StepOut(BaseModel):
    """What the facilitator should do now (US-32)."""

    code: str = Field(description="lobby, decide_event, switch_on_wip, play, close or finished")
    day: int
    title: str
    detail: str
    help: str = Field(description="The rule of this step")
    close_allowed: bool = Field(description="False while an event of the day is waiting")
    help_opened: int = Field(description="Help openings in this session (pilot measure)")


class HelpOpenedOut(BaseModel):
    help_opened: int


class RoundTeamOut(BaseModel):
    team_id: uuid.UUID
    team_name: str
    done_cards: int = Field(description="Cards that reached Done during the round")
    money_earned: float = Field(description="Value of those cards")
    stuck_cards: int = Field(description="Cards in Development or Testing at the end of the round")
    points_spent: int
    roi: float | None = Field(description="Money per dice point of the round")


class RoundOut(BaseModel):
    number: int
    first_day: int
    last_day: int
    complete: bool = Field(description="All days of the round are closed")
    teams: list[RoundTeamOut]


class CardFlowOut(BaseModel):
    card_number: int
    title: str
    value: float
    pulled_day: int | None
    done_day: int | None
    lead_time_days: int | None
    cycle_time_days: int | None


class EventCreate(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    description: str = Field(min_length=1, max_length=2000)


class EventOut(BaseModel):
    id: uuid.UUID
    day: int
    title: str
    description: str
    source: EventSource
    status: EventStatus
    effect: EventEffect | None = Field(description="Mechanical effect; none for manual events")
    effect_amount: int | None
    applied_at: datetime | None
