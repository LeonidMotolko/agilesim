"""The retrospectives of the teams: start, end, and their numbers (US-22)."""

import uuid

from fastapi import APIRouter, status

from agilesim.api.deps import CurrentFacilitator, RetroServiceDep
from agilesim.schemas.retro import RetroOut, RetroStart

router = APIRouter(tags=["retrospectives"])


@router.get("/sessions/{session_id}/retrospectives")
def list_retrospectives(
    session_id: uuid.UUID, facilitator: CurrentFacilitator, service: RetroServiceDep
) -> list[RetroOut]:
    """Every retrospective of the session with its numbers, the newest of each team first."""
    return service.list_for_session(session_id, facilitator.id)


@router.post("/teams/{team_id}/retrospective", status_code=status.HTTP_201_CREATED)
def start_retrospective(
    team_id: uuid.UUID,
    body: RetroStart,
    facilitator: CurrentFacilitator,
    service: RetroServiceDep,
) -> RetroOut:
    """Stop one team for its retrospective now; the other teams play on."""
    return service.start(team_id, facilitator.id, body.minutes)


@router.post("/teams/{team_id}/retrospective/end")
def end_retrospective(
    team_id: uuid.UUID, facilitator: CurrentFacilitator, service: RetroServiceDep
) -> RetroOut:
    """End the team's retrospective: the team plays on."""
    return service.end(team_id, facilitator.id)
