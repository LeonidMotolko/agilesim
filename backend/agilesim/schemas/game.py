"""Request and response bodies of the game endpoints (board, dice, points, moves, results)."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from agilesim.core.constants import SPEND_MAX
from agilesim.db.enums import CardColumnState, EventEffect, EventSource, EventStatus
from agilesim.schemas.text import MULTI_LINE, CleanMultilineText, CleanText

WorkStageCode = Literal["analysis", "development", "testing"]
# Effects of an event of the facilitator's own (agilesim.rules.events, migration 0015).
CustomEffect = Literal["none", "block_top_card", "skip_roll", "roll_modifier", "pull_cards"]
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
    event_waiting: bool = Field(
        default=False,
        description="A scenario event of today waits for the facilitator: no rolls, spends or "
        "moves until it is decided (Q19)",
    )
    emergency_open: bool = Field(
        default=False, description="The emergency card is on the board: all dice go to it (US-13)"
    )
    rules_today: list[str] = Field(
        default_factory=list,
        description="What today's applied events do to the dice, as plain sentences (a stage "
        "without a roll, a roll that gives more or fewer points)",
    )
    no_roll_stages: list[str] = Field(
        default_factory=list,
        description="Stages whose die cannot be rolled today because of an applied event",
    )


class MoveRequest(BaseModel):
    to_stage: TargetStageCode
    request_id: uuid.UUID = Field(description="Client-made id: a repeated request changes nothing")


class CorrectionRequest(BaseModel):
    """A manual correction by the facilitator (US-06): any column, logged with a comment."""

    to_stage: TargetStageCode
    to_state: Literal["in_progress", "ready"] | None = Field(
        default=None, description="Required for Analysis, Development and Testing"
    )
    # Not stripped here: a blank comment gets the service's own message ("Write why the card is
    # moved"); control characters such as a NUL byte are refused here.
    comment: str = Field(
        min_length=1, max_length=500, pattern=MULTI_LINE, description="Why the card is moved"
    )


class MoveOut(BaseModel):
    card: CardOut
    replayed: bool = Field(description="True when this request id was already accepted")


class NextDayRequest(BaseModel):
    skip_events: bool = Field(
        default=False, description="Dismiss the events still waiting instead of refusing"
    )
    dismiss_event_ids: list[uuid.UUID] | None = Field(
        default=None,
        max_length=20,
        description="Dismiss only these waiting events (the ones the facilitator saw); any "
        "other waiting event stops the closing",
    )


class WipLimitsRequest(BaseModel):
    enabled: bool


class DiceRequest(BaseModel):
    stage: WorkStageCode


class SpendRequest(BaseModel):
    card_id: uuid.UUID
    source_stage: WorkStageCode = Field(description="The stage whose die points are spent")
    points: int = Field(
        ge=1, le=SPEND_MAX, description="Up to 7: a 6 counts as 7 after refactoring"
    )
    request_id: uuid.UUID
    help: bool = Field(
        default=False,
        description="Give the points to a card of another stage at half value (US-09); "
        "without it the points go only to cards of their own stage (US-08)",
    )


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
    emergency_unresolved: bool = Field(
        default=False, description="The emergency card was still open after the last day (US-13)"
    )
    penalty: float = Field(default=0, description="Money taken off for the unresolved emergency")


class VersionOut(BaseModel):
    version: str = Field(description="Changes whenever the page would show something new")


class DashboardColumn(BaseModel):
    stage: str
    count: int
    limit: int | None = Field(description="The WIP limit when the limits are on")


class DashboardTeamOut(BaseModel):
    """One team on the facilitator's dashboard (US-21)."""

    team_id: uuid.UUID
    team_name: str
    backlog_cards: int
    columns: list[DashboardColumn]
    blocked_cards: int
    done_cards: int
    money_earned: float
    avg_lead_time_days: float | None


class StepOut(BaseModel):
    """What the facilitator should do now (US-32)."""

    code: str = Field(
        description="lobby, paused, decide_event, switch_on_wip, play, close or finished"
    )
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
    """An event of the facilitator's own for today, with an effect the server enforces.

    The parameters are checked per effect (agilesim.rules.events): ``block_top_card`` uses
    ``stage`` (default development), ``amount`` = cards 1 to 3 (default 1) and ``points`` =
    points that unblock a card, 1 to 6 (default 3); ``skip_roll`` needs ``stage``;
    ``roll_modifier`` needs ``stage`` and ``points`` -3 to +3, not 0; ``pull_cards`` needs
    ``amount`` 1 to 5; ``none`` only informs. Parameters an effect does not use are ignored.
    """

    title: CleanText = Field(max_length=120)
    description: CleanMultilineText = Field(max_length=2000)
    effect: CustomEffect = Field(default="none", description="What the event does to the boards")
    stage: WorkStageCode | None = Field(default=None, description="The stage the effect concerns")
    amount: int | None = Field(default=None, description="Number of cards (block, pull)")
    points: int | None = Field(
        default=None, description="Points that unblock a card, or the change of a roll"
    )
    from_ai: bool = Field(
        default=False,
        description="The fields come from the AI's proposal, reviewed by the facilitator: the "
        "event is stored with the source ai",
    )


class EventOut(BaseModel):
    id: uuid.UUID
    day: int
    title: str
    description: str
    source: EventSource
    status: EventStatus
    effect: EventEffect | None = Field(
        description="Mechanical effect: the scenario's for its events, the chosen one for the "
        "facilitator's own events; null for own events added before effects existed"
    )
    effect_stage: str | None = Field(default=None, description="The stage the effect concerns")
    effect_amount: int | None = Field(description="Number of cards (block, pull)")
    effect_points: int | None = Field(
        default=None, description="Points that unblock a card, or the change of a roll"
    )
    effect_text: str = Field(description="What the event does, as one plain sentence")
    applied_at: datetime | None
