"""Events of a session: a library the facilitator triggers for chosen teams on any day (0017),
listed for everyone in the session."""

import uuid

from fastapi import APIRouter, status

from agilesim.api.deps import CurrentFacilitator, CurrentPrincipal, EventServiceDep
from agilesim.schemas.game import EventCreate, EventOut, EventPlan, LibraryEventOut

router = APIRouter(tags=["events"])


@router.get("/sessions/{session_id}/events")
def list_events(
    session_id: uuid.UUID, caller: CurrentPrincipal, service: EventServiceDep
) -> list[EventOut]:
    """The events of a session in order of days, with the teams they hit and the team days."""
    return service.list_events(session_id, caller.id, caller.role)


@router.get("/sessions/{session_id}/events/library")
def event_library(
    session_id: uuid.UUID, facilitator: CurrentFacilitator, service: EventServiceDep
) -> list[LibraryEventOut]:
    """The scenario's event cards of the session, which the facilitator triggers on any day."""
    return service.library(session_id, facilitator.id)


@router.post("/sessions/{session_id}/events", status_code=status.HTTP_201_CREATED)
def create_event(
    session_id: uuid.UUID,
    body: EventCreate,
    facilitator: CurrentFacilitator,
    service: EventServiceDep,
) -> EventOut:
    """Trigger a library event (``library_code``) or an event of your own: it applies at once to
    the current day of each chosen team (default: every team still playing). With ``planned`` it
    is kept for later and hits each team when that team's ``planned_day`` begins; this works in
    the lobby too."""
    return service.trigger(session_id, facilitator.id, body)


@router.post("/sessions/{session_id}/events/{event_id}/apply")
def apply_event(
    session_id: uuid.UUID,
    event_id: uuid.UUID,
    facilitator: CurrentFacilitator,
    service: EventServiceDep,
) -> EventOut:
    """Apply an event that still waits (a planned one, or one proposed before the library): it
    hits its teams on each team's current day."""
    return service.apply(session_id, event_id, facilitator.id)


@router.put("/sessions/{session_id}/events/{event_id}/plan")
def plan_event(
    session_id: uuid.UUID,
    event_id: uuid.UUID,
    body: EventPlan,
    facilitator: CurrentFacilitator,
    service: EventServiceDep,
) -> EventOut:
    """Set, change or clear the day on which a planned event hits its teams."""
    return service.plan(session_id, event_id, facilitator.id, body.planned_day)


@router.post("/sessions/{session_id}/events/{event_id}/dismiss")
def dismiss_event(
    session_id: uuid.UUID,
    event_id: uuid.UUID,
    facilitator: CurrentFacilitator,
    service: EventServiceDep,
) -> EventOut:
    """Drop an event that waits; a planned event hits no further team."""
    return service.dismiss(session_id, event_id, facilitator.id)
