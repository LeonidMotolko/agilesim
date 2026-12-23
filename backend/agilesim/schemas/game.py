"""Request and response bodies of the game endpoints (board, dice, points, moves, results)."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, model_validator

from agilesim.core.constants import MAX_GAME_DAYS, SPEND_MAX
from agilesim.db.enums import CardColumnState, EventEffect, EventSource, EventStatus
from agilesim.schemas.retro import RetroOut
from agilesim.schemas.text import MULTI_LINE, SINGLE_LINE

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
    unblock_points_left: int | None = Field(
        default=None,
        description="Points of the card's own stage that still remove the block; null when the "
        "card is not blocked",
    )
    squares_left: dict[str, int] = Field(
        description="Work squares still open per work stage of the card"
    )
    squares_total: dict[str, int] = Field(
        description="Work squares the card needs per work stage (same keys as squares_left), "
        "from the scenario card: the board shows 'Development 3 left of 5'",
    )
    entered_today: bool = Field(
        default=False,
        description="The card entered its stage today (a move, a pull, an event or a card added "
        "into Analysis): it takes points at once and moves on from the team's next day at the "
        "earliest",
    )
    finished_today: bool = Field(
        default=False,
        description="No work is left in the card's stage: it stays in progress until the team's "
        "day closes, then it goes to the stage's Done list (state ready) and can move on",
    )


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


class CloseDayOut(BaseModel):
    allowed: bool = Field(description="The captain can close the team's day now")
    reasons: list[str] = Field(
        default_factory=list, description="What is still missing, as sentences for the players"
    )


class BoardOut(BaseModel):
    team_id: uuid.UUID
    version: str = Field(
        default="",
        description="The version of the board as GET /teams/{id}/version gives it, read before the "
        "data: a page that has it need not load the board again for that version",
    )
    day: int = Field(description="The team's own day (0 in the lobby)")
    total_days: int = 8
    finished: bool = Field(default=False, description="The team has closed its last day")
    captain_id: uuid.UUID | None = None
    captain_name: str | None = None
    is_captain: bool = Field(default=False, description="The caller is the team's captain")
    my_vote_id: uuid.UUID | None = Field(
        default=None,
        description="The member the calling player voted for as captain; null for the "
        "facilitator and for a player who has not voted",
    )
    close_day: CloseDayOut = Field(default_factory=lambda: CloseDayOut(allowed=False))
    retro: RetroOut | None = Field(
        default=None,
        description="The retrospective the team is in now: until it ends the team cannot roll, "
        "spend, move or close the day",
    )
    feedback_count: int = Field(
        default=0, description="Published feedbacks of the team: load them when it grows"
    )
    wip_limits_enabled: bool
    cards: list[CardOut]
    wip: list[WipCounter]
    dice: list[DiceOut]
    timer_seconds_left: int | None = Field(
        default=None, description="Advisory game timer: seconds left, 0 when up, null when off"
    )
    paused: bool = False
    refactoring_available: bool = Field(
        default=False,
        description="Today the technical-debt event is applied and the team may refactor",
    )
    refactored_on_day: int | None = None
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
    """Close a team's day: the captain, or the facilitator of the session."""

    expected_day: int = Field(
        ge=0,
        le=MAX_GAME_DAYS,
        description="The day the caller sees; another day means it was closed meanwhile (409)",
    )
    force: bool = Field(
        default=False,
        description="Facilitator only: close the day although dice are not rolled or no point "
        "was spent",
    )


class CaptainVoteRequest(BaseModel):
    participant_id: uuid.UUID = Field(description="The member of your team you vote for")


class CaptainRequest(BaseModel):
    participant_id: uuid.UUID | None = Field(
        default=None,
        description="The captain the facilitator sets; null hands the choice back to the vote",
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
    current_day: int = Field(default=0, description="The team's own day")
    finished: bool = False
    backlog_cards: int
    columns: list[DashboardColumn]
    blocked_cards: int
    done_cards: int
    money_earned: float
    avg_lead_time_days: float | None


class StepOut(BaseModel):
    """What the facilitator should do now (US-32)."""

    code: str = Field(description="lobby, paused, decide_event, retro, play, close or finished")
    day: int
    title: str
    detail: str
    help: str = Field(description="The rule of this step")
    close_allowed: bool = Field(
        description="The facilitator may close the days of the teams (always while the game runs "
        "and is not paused)"
    )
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
    first_day: int = Field(default=1, description="The team's first day of the round")
    last_day: int = Field(default=0, description="The team's last day of the round")
    complete: bool = Field(default=False, description="The team has closed every day of it")


class RoundOut(BaseModel):
    """A round of every team that has started it. Round 2 of a team starts on its day when the
    WIP limits were first switched on, so the days can differ per team (``teams``)."""

    number: int
    first_day: int = Field(description="The earliest first day of the round over the teams")
    last_day: int = Field(description="The latest last day of the round over the teams")
    complete: bool = Field(description="Every team has closed every day of the round")
    teams: list[RoundTeamOut]


class CardFlowOut(BaseModel):
    card_number: int
    title: str
    value: float
    pulled_day: int | None
    done_day: int | None
    lead_time_days: int | None
    cycle_time_days: int | None
    elapsed_days: int | None = Field(
        default=None,
        description="The Cycle Time of the Kanban Guide (US-19): the days from the pull to Done, "
        "waiting included, counted like the Lead Time",
    )


EventTitle = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120, pattern=SINGLE_LINE)
]
EventDescription = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000, pattern=MULTI_LINE)
]


class EventCreate(BaseModel):
    """An event the facilitator triggers now, on the current day of each chosen team.

    Either ``library_code``: an event card of the session's scenario (Marketing push,
    Integration error, ...), or an event of her own (``title``, ``description`` and the
    effect). The parameters of an own event are checked per effect (agilesim.rules.events):
    ``block_top_card`` uses ``stage`` (default development), ``amount`` = cards 1 to 3 (default
    1) and ``points`` = points that unblock a card, 1 to 6 (default 3); ``skip_roll`` needs
    ``stage``; ``roll_modifier`` needs ``stage`` and ``points`` -3 to +3, not 0; ``pull_cards``
    needs ``amount`` 1 to 5; ``none`` only informs. Parameters an effect does not use are
    ignored, and so are the own-event fields when ``library_code`` is given.
    """

    library_code: str | None = Field(
        default=None,
        max_length=40,
        pattern=SINGLE_LINE,
        description="Code of a library event (GET /sessions/{id}/events/library)",
    )
    team_ids: list[uuid.UUID] | None = Field(
        default=None,
        max_length=50,
        description="The teams the event hits; default: every team still playing",
    )
    title: EventTitle | None = None
    description: EventDescription | None = None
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
    planned: bool = Field(
        default=False,
        description="Keep the event for later instead of applying it now: it hits each chosen "
        "team when that team's planned_day begins, or when the facilitator applies it",
    )
    planned_day: int | None = Field(
        default=None,
        ge=1,
        le=MAX_GAME_DAYS,
        description="The team day on which a planned event hits; null: decided later",
    )

    @model_validator(mode="after")
    def _library_or_own(self) -> "EventCreate":
        if self.library_code is None and (self.title is None or self.description is None):
            msg = "Give a library_code, or the title and the description of your own event"
            raise ValueError(msg)
        if self.planned_day is not None and not self.planned:
            msg = "A day needs planned = true"
            raise ValueError(msg)
        return self


class EventPlan(BaseModel):
    """The new day of a planned event."""

    planned_day: int | None = Field(
        ge=1, le=MAX_GAME_DAYS, description="The team day on which it hits; null: decided later"
    )


class LibraryEventOut(BaseModel):
    """An event card of the session's scenario, ready to be triggered on any day."""

    code: str
    title: str
    description: str
    effect: EventEffect
    stage: str | None = None
    amount: int | None = None
    points: int | None = None
    effect_text: str = Field(description="What the event does, as one plain sentence")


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
    team_ids: list[uuid.UUID] = Field(
        default_factory=list, description="The teams the event hits (or will hit once applied)"
    )
    team_days: dict[str, int] = Field(
        default_factory=dict,
        description="Team id -> the team's day when the event hit it (applied events only)",
    )
    planned: bool = Field(default=False, description="Created for later (0022)")
    planned_day: int | None = Field(
        default=None, description="The team day a planned event hits on; null: not decided yet"
    )
    waiting_team_ids: list[uuid.UUID] = Field(
        default_factory=list, description="The teams a planned event will still hit"
    )
    skipped_teams: dict[str, str] = Field(
        default_factory=dict,
        description="Team id -> why the event could not happen to the team on its day",
    )
