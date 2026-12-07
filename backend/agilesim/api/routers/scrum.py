"""LegoScrum endpoints (US-26, US-29, US-30, US-31; UC-03).

The facilitator (Product Owner) edits the product backlog, sets capacities, plans sprints, runs
the phases and reviews; every participant of the session reads the state.
"""

import uuid

from fastapi import APIRouter, Response, status

from agilesim.api.deps import CurrentFacilitator, CurrentPrincipal, ScrumServiceDep
from agilesim.schemas.scrum import (
    BacklogItemCreate,
    BacklogItemUpdate,
    BoardUrlRequest,
    CapacityRequest,
    PlanItemRequest,
    ReviewRequest,
    ScrumStateOut,
)
from agilesim.schemas.sessions import SessionOut

router = APIRouter(tags=["legoscrum"])


@router.get("/sessions/{session_id}/scrum")
def scrum_state(
    session_id: uuid.UUID, caller: CurrentPrincipal, service: ScrumServiceDep
) -> ScrumStateOut:
    """Sprint, phase, timer, product backlog, sprint backlogs and velocities."""
    return service.state(session_id, caller.id, caller.role)


@router.post("/sessions/{session_id}/scrum/backlog", status_code=status.HTTP_201_CREATED)
def add_backlog_item(
    session_id: uuid.UUID,
    body: BacklogItemCreate,
    facilitator: CurrentFacilitator,
    service: ScrumServiceDep,
) -> ScrumStateOut:
    """Add an item to the product backlog (lobby or planning)."""
    service.add_item(session_id, facilitator.id, body)
    return service.state(session_id, facilitator.id, facilitator.role)


@router.patch("/sessions/{session_id}/scrum/backlog/{item_id}")
def update_backlog_item(
    session_id: uuid.UUID,
    item_id: uuid.UUID,
    body: BacklogItemUpdate,
    facilitator: CurrentFacilitator,
    service: ScrumServiceDep,
) -> ScrumStateOut:
    """Change the title, the estimate or the priority of an item."""
    service.update_item(session_id, facilitator.id, item_id, body)
    return service.state(session_id, facilitator.id, facilitator.role)


@router.delete(
    "/sessions/{session_id}/scrum/backlog/{item_id}", status_code=status.HTTP_204_NO_CONTENT
)
def delete_backlog_item(
    session_id: uuid.UUID,
    item_id: uuid.UUID,
    facilitator: CurrentFacilitator,
    service: ScrumServiceDep,
) -> Response:
    """Delete an item that was never in a sprint."""
    service.delete_item(session_id, facilitator.id, item_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/sessions/{session_id}/scrum/board-url")
def set_board_url(
    session_id: uuid.UUID,
    body: BoardUrlRequest,
    facilitator: CurrentFacilitator,
    service: ScrumServiceDep,
) -> ScrumStateOut:
    """Link to the team whiteboards where the teams build (Q9)."""
    service.set_board_url(session_id, facilitator.id, body.board_url)
    return service.state(session_id, facilitator.id, facilitator.role)


@router.put("/teams/{team_id}/board-url")
def set_team_board_url(
    team_id: uuid.UUID,
    body: BoardUrlRequest,
    facilitator: CurrentFacilitator,
    service: ScrumServiceDep,
) -> ScrumStateOut:
    """Link to the team's own whiteboard; null removes it (the session's link is the fallback)."""
    game = service.set_team_board_url(team_id, facilitator.id, body.board_url)
    return service.state(game.id, facilitator.id, facilitator.role)


@router.put("/teams/{team_id}/capacity", status_code=status.HTTP_204_NO_CONTENT)
def set_capacity(
    team_id: uuid.UUID,
    body: CapacityRequest,
    facilitator: CurrentFacilitator,
    service: ScrumServiceDep,
) -> Response:
    """How many items the team commits to in a sprint (US-29)."""
    service.set_capacity(team_id, facilitator.id, body.capacity)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/sessions/{session_id}/scrum/start")
def start_scrum(
    session_id: uuid.UUID, facilitator: CurrentFacilitator, service: ScrumServiceDep
) -> SessionOut:
    """Start sprint 1 with its planning; the phase timer starts (US-31)."""
    return SessionOut.model_validate(service.start(session_id, facilitator.id))


@router.post("/teams/{team_id}/sprint-items", status_code=status.HTTP_204_NO_CONTENT)
def plan_item(
    team_id: uuid.UUID,
    body: PlanItemRequest,
    facilitator: CurrentFacilitator,
    service: ScrumServiceDep,
) -> Response:
    """Move a backlog item into the team's sprint; refused at the capacity (US-29)."""
    service.plan(team_id, facilitator.id, body.item_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/teams/{team_id}/sprint-items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def unplan_item(
    team_id: uuid.UUID,
    item_id: uuid.UUID,
    facilitator: CurrentFacilitator,
    service: ScrumServiceDep,
) -> Response:
    """Put an item back into the product backlog during planning."""
    service.unplan(team_id, facilitator.id, item_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/sessions/{session_id}/scrum/review/{sprint_item_id}", status_code=204)
def review_item(
    session_id: uuid.UUID,
    sprint_item_id: uuid.UUID,
    body: ReviewRequest,
    facilitator: CurrentFacilitator,
    service: ScrumServiceDep,
) -> Response:
    """Accept or reject an item at the review, with an optional note (UC-03 step 4)."""
    service.review(
        session_id, facilitator.id, sprint_item_id, accepted=body.accepted, note=body.note
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/sessions/{session_id}/scrum/next-phase")
def next_phase(
    session_id: uuid.UUID, facilitator: CurrentFacilitator, service: ScrumServiceDep
) -> SessionOut:
    """Go to the next phase, the next sprint or the end of the game; starts the phase timer."""
    return SessionOut.model_validate(service.next_phase(session_id, facilitator.id))
