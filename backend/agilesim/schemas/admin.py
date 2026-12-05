"""Bodies of the administration endpoints (US-28) and of the confidence survey (US-25)."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from agilesim.db.enums import SessionStatus


class FacilitatorAdminOut(BaseModel):
    id: uuid.UUID
    display_name: str
    email: str
    is_active: bool
    is_admin: bool
    created_at: datetime
    sessions: int


class ActiveRequest(BaseModel):
    active: bool


class SessionAdminOut(BaseModel):
    id: uuid.UUID
    name: str
    join_code: str
    status: SessionStatus
    facilitator_name: str
    participants: int
    created_at: datetime


class ParticipantAdminOut(BaseModel):
    id: uuid.UUID
    display_name: str
    team_name: str | None
    survey_answers: int


SurveyPhaseCode = Literal["pre", "post"]


class SurveyAnswer(BaseModel):
    phase: SurveyPhaseCode = Field(description="pre: before or at the start, post: after the game")
    confidence: int = Field(ge=1, le=5, description="Confidence in Kanban, 1 (low) to 5 (high)")


class MySurveyOut(BaseModel):
    pre: int | None
    post: int | None
    open_phase: SurveyPhaseCode | None = Field(
        description="The question the player can answer now, null when there is none"
    )


class SurveyRow(BaseModel):
    display_name: str
    pre: int | None
    post: int | None


class SurveyResultsOut(BaseModel):
    answers: list[SurveyRow]
    paired: int = Field(description="Players who answered before and after")
    mean_pre: float | None
    mean_post: float | None
