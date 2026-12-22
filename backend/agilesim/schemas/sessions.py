"""Request and response bodies of the session, team and participant endpoints."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from agilesim.core.constants import (
    GAME_DAYS,
    JOIN_CODE_LENGTH,
    MAX_GAME_DAYS,
    MAX_RETRO_MINUTES,
    MAX_TIMER_MINUTES,
    MIN_GAME_DAYS,
    RETRO_AFTER_DAY,
    RETRO_MINUTES,
)
from agilesim.db.enums import (
    CycleTimeDefinition,
    LeadTimeConvention,
    ParticipantRole,
    SessionStatus,
)
from agilesim.schemas.auth import DisplayName


class SessionCreate(BaseModel):
    name: DisplayName
    template: Literal["startup_flow", "legoscrum"] = Field(
        default="startup_flow",
        description="startup_flow: the Kanban game; legoscrum: the simplified Scrum game (US-26)",
    )
    sprint_count: int = Field(
        default=3, ge=1, le=5, description="LegoScrum only: sprints of the game (2 or 3 usual)"
    )
    total_days: int = Field(
        default=GAME_DAYS,
        ge=MIN_GAME_DAYS,
        le=MAX_GAME_DAYS,
        description="Startup Flow: the number of days every team plays",
    )
    retro_after_day: int | None = Field(
        default=RETRO_AFTER_DAY,
        ge=MIN_GAME_DAYS,
        le=MAX_GAME_DAYS,
        description="Startup Flow: a team's retrospective starts by itself when the team closes "
        "this day; null: only by hand. The last day of the game starts none",
    )
    retro_minutes: int = Field(
        default=RETRO_MINUTES,
        ge=1,
        le=MAX_RETRO_MINUTES,
        description="Startup Flow: the length of a retrospective",
    )
    lead_time_convention: LeadTimeConvention = Field(
        default=LeadTimeConvention.DIFFERENCE,
        description="difference: Done day minus pull day; inclusive: the pull day counts too (+1)",
    )
    cycle_time_definition: CycleTimeDefinition = Field(
        default=CycleTimeDefinition.ACTIVE,
        description="active: without the days a card waited in a ready state; "
        "elapsed: equal to Lead Time",
    )
    emergency_penalty: float = Field(
        default=0,
        ge=0,
        le=10000,
        description="Money lost when the emergency card is still open after the last day",
    )
    dev_bonus_capped: bool = Field(
        default=False, description="After refactoring a Development roll gives at most 6"
    )
    ai_free_text: bool = Field(
        default=False, description="Send the facilitator's own typed text to the AI service"
    )


class SessionSettingsUpdate(BaseModel):
    ai_free_text: bool | None = None
    total_days: int | None = Field(
        default=None,
        ge=MIN_GAME_DAYS,
        le=MAX_GAME_DAYS,
        description="The number of days; changeable only in the lobby",
    )
    retro_after_day: int | None = Field(
        default=None,
        ge=MIN_GAME_DAYS,
        le=MAX_GAME_DAYS,
        description="The day after which a team's retrospective starts by itself; an explicit "
        "null switches that off, a missing field changes nothing. Changeable at any time",
    )
    retro_minutes: int | None = Field(
        default=None,
        ge=1,
        le=MAX_RETRO_MINUTES,
        description="The length of a retrospective; changeable at any time",
    )


class SessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    join_code: str
    status: SessionStatus
    current_day: int = Field(description="The highest day any team has reached")
    total_days: int = GAME_DAYS
    wip_limits_enabled: bool
    lead_time_convention: LeadTimeConvention
    cycle_time_definition: CycleTimeDefinition
    started_at: datetime | None
    finished_at: datetime | None
    timer_seconds_left: int | None = Field(
        default=None,
        description="Advisory game timer: seconds left, 0 when up, null when it does not run "
        "(also in the lobby, where a set timer waits for the start)",
    )
    timer_minutes: int | None = Field(
        default=None,
        description="The length of the game timer that was set, in minutes; null: none set",
    )
    retro_after_day: int | None = Field(
        default=None,
        description="A team's retrospective starts by itself after this day; null: only by hand",
    )
    retro_minutes: int = RETRO_MINUTES
    paused: bool = Field(default=False, description="Moves, rolls and spends wait (US-06)")
    emergency_penalty: float = 0
    dev_bonus_capped: bool = False
    ai_free_text: bool = False
    wip_switched_on_day: int | None = None
    kind: Literal["kanban", "scrum"] = "kanban"
    sprint_count: int | None = None
    current_sprint: int | None = None
    sprint_phase: str | None = None


class PauseRequest(BaseModel):
    paused: bool


class TimerRequest(BaseModel):
    minutes: int = Field(
        ge=0,
        le=MAX_TIMER_MINUTES,
        description="Length of the timer of the whole game; 0 stops it. Set in the lobby it "
        "starts with the game, set while the game runs it starts now",
    )


class TeamAssignment(BaseModel):
    team_id: uuid.UUID | None = Field(description="The team of the participant; null: no team")


class TeamCreate(BaseModel):
    name: DisplayName


class TeamVoteOut(BaseModel):
    participant_id: uuid.UUID
    display_name: str
    votes: int = Field(description="Votes of team members for this member as captain")


class TeamOut(BaseModel):
    id: uuid.UUID
    session_id: uuid.UUID
    name: str
    current_day: int = Field(default=0, description="The team's own day (0 in the lobby)")
    finished: bool = Field(default=False, description="The team has closed its last day")
    captain_id: uuid.UUID | None = None
    captain_name: str | None = None
    captain_by_facilitator: bool = Field(
        default=False, description="The facilitator set the captain instead of the vote"
    )
    votes: list[TeamVoteOut] = Field(
        default_factory=list,
        description="Every member of the team with the votes for them, in the order they joined",
    )
    my_vote_id: uuid.UUID | None = Field(
        default=None,
        description="The member the calling player voted for as captain; null for the "
        "facilitator, a visitor and a player who has not voted",
    )
    in_retro: bool = Field(
        default=False, description="The team is in its retrospective now and does not play"
    )


class JoinRequest(BaseModel):
    join_code: str = Field(
        min_length=JOIN_CODE_LENGTH, max_length=JOIN_CODE_LENGTH, pattern=r"^[A-Za-z0-9]+$"
    )
    display_name: DisplayName
    team_id: uuid.UUID | None = None
    consent: bool = Field(description="The player agreed to the processing of the game data")


class ParticipantOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    session_id: uuid.UUID
    team_id: uuid.UUID | None
    display_name: str
    role: ParticipantRole


class JoinResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105
    rejoin_token: str = Field(description="Shown once: lets the player return after a reload")
    participant: ParticipantOut


class RejoinRequest(BaseModel):
    rejoin_token: str = Field(min_length=16, max_length=128)
