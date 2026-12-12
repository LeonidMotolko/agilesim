"""Bodies of the administration endpoints (US-28) and of the confidence survey (US-25)."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from agilesim.db.enums import EventEffect, ScenarioKind, SessionStatus
from agilesim.schemas.text import CleanMultilineText, CleanText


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


# --------------------------------------------------------------------------- templates (US-28)


class TemplateSummaryOut(BaseModel):
    code: str
    name: str
    kind: ScenarioKind
    version: int = Field(description="The latest version; new sessions start from it")
    cards: int
    events: int
    sessions: int = Field(description="Sessions of every version of this template")


class TemplateCardOut(BaseModel):
    number: int
    title: str
    value: float
    is_emergency: bool
    start_stage: str | None
    work: dict[str, int] = Field(description="Work squares by stage code")


class TemplateEventOut(BaseModel):
    code: str
    day: int
    title: str
    description: str
    effect: EventEffect


class TemplateOut(BaseModel):
    code: str
    name: str
    kind: ScenarioKind
    version: int
    stages: list[str] = Field(description="Codes of the work stages, in board order")
    cards: list[TemplateCardOut]
    events: list[TemplateEventOut]


class TemplateCardEdit(BaseModel):
    number: int
    title: CleanText = Field(max_length=200)
    value: float = Field(ge=0, le=10000)


class TemplateEventEdit(BaseModel):
    code: str
    title: CleanText = Field(max_length=120)
    description: CleanMultilineText = Field(max_length=2000)


class TemplateEdit(BaseModel):
    """Changes to the latest version; cards and events not listed keep their text and value."""

    version: int = Field(description="The version the edit starts from (stale edits get 409)")
    name: CleanText | None = Field(default=None, max_length=120)
    cards: list[TemplateCardEdit] = Field(default_factory=list, max_length=200)
    events: list[TemplateEventEdit] = Field(default_factory=list, max_length=50)
