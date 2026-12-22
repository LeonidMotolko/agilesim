"""Bodies of the LegoScrum endpoints (US-26, US-29, US-30, US-31)."""

import uuid
from typing import Literal

from pydantic import BaseModel, Field

from agilesim.db.enums import SprintItemStatus, SprintPhase
from agilesim.schemas.text import CleanText, OptionalMultilineText


class BacklogItemCreate(BaseModel):
    title: CleanText = Field(max_length=200)
    story_points: int = Field(ge=1, le=12, description="Estimate, 1 to 12 story points")


class BacklogItemUpdate(BaseModel):
    title: CleanText | None = Field(default=None, max_length=200)
    story_points: int | None = Field(default=None, ge=1, le=12)
    priority: int | None = Field(default=None, ge=0, le=10000)


class BacklogItemOut(BaseModel):
    id: uuid.UUID
    title: str
    story_points: int
    priority: int
    status: Literal["open", "planned", "accepted"] = Field(
        description="open: in the product backlog; planned: in a team's current sprint; "
        "accepted: done at a review"
    )
    team_id: uuid.UUID | None = None
    sprint: int | None = None


class CapacityRequest(BaseModel):
    capacity: int = Field(ge=1, le=50, description="Items the team commits to in a sprint")


class PlanItemRequest(BaseModel):
    item_id: uuid.UUID


class ReviewRequest(BaseModel):
    accepted: bool
    note: OptionalMultilineText | None = Field(default=None, max_length=500)


class SprintItemOut(BaseModel):
    id: uuid.UUID
    item_id: uuid.UUID
    title: str
    story_points: int
    sprint: int
    status: SprintItemStatus
    note: str | None


class VelocityOut(BaseModel):
    sprint: int
    planned_points: int
    accepted_points: int = Field(description="Velocity: story points of accepted items (US-30)")
    accepted_items: int
    notes: list[str] = Field(description="Review notes, for the retrospective")


class ScrumTeamOut(BaseModel):
    team_id: uuid.UUID
    team_name: str
    members: int = Field(default=0, description="Players in the team (4 to 6 in the scenario)")
    capacity: int | None
    board_url: str | None = Field(
        default=None,
        description="The team's own whiteboard; null: the session's board_url is used",
    )
    items: list[SprintItemOut] = Field(description="The team's items of the current sprint")
    velocities: list[VelocityOut]


class ScrumStateOut(BaseModel):
    sprint_count: int
    current_sprint: int | None
    phase: SprintPhase | None
    phase_minutes: int | None = Field(description="Length of the current phase in the scenario")
    timer_seconds_left: int | None
    paused: bool
    status: str
    board_url: str | None
    backlog: list[BacklogItemOut]
    teams: list[ScrumTeamOut]


class BoardUrlRequest(BaseModel):
    """A whiteboard link (https only), or null to remove it; for the session or one team."""

    board_url: str | None = Field(
        default=None, max_length=500, pattern=r"^https://[^\s\x00-\x1f\x7f]+$"
    )
