"""Request and response bodies of the session, team and participant endpoints."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from agilesim.core.constants import JOIN_CODE_LENGTH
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


class SessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    join_code: str
    status: SessionStatus
    current_day: int
    wip_limits_enabled: bool
    lead_time_convention: LeadTimeConvention
    cycle_time_definition: CycleTimeDefinition
    started_at: datetime | None
    finished_at: datetime | None
    timer_seconds_left: int | None = Field(
        default=None, description="Advisory day timer: seconds left, 0 when up, null when off"
    )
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
    minutes: int = Field(ge=0, le=60, description="Length of the day timer; 0 stops it")


class TeamAssignment(BaseModel):
    team_id: uuid.UUID | None = Field(description="The team of the participant; null: no team")


class TeamCreate(BaseModel):
    name: DisplayName


class TeamOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    session_id: uuid.UUID
    name: str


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
