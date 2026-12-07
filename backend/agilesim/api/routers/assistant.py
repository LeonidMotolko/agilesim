"""AI assistant of the facilitator: chat with tools, event proposals, retrospective drafts.

Only the facilitator who runs a session can use its assistant. Without an API key on the server
the chat and the event proposal answer 503 ``assistant_disabled``; the retrospective draft still
works with its template text (US-23). The approved feedback of a team is readable by its players.
"""

import uuid

from fastapi import APIRouter, status

from agilesim.api.deps import AssistantServiceDep, CurrentFacilitator, CurrentParticipant
from agilesim.schemas.assistant import (
    AssistantStatusOut,
    ChatReply,
    ChatRequest,
    DraftOut,
    DraftReview,
    EventEffectOut,
    EventEffectRequest,
    EventProposalOut,
    EventProposalRequest,
    FeedbackOut,
    RetroDraftOut,
    RetroRequest,
)

router = APIRouter(tags=["assistant"])


@router.get("/assistant/status")
def assistant_status(_: CurrentFacilitator, service: AssistantServiceDep) -> AssistantStatusOut:
    """Whether the assistant is switched on, which models it uses and which tools it has."""
    return service.status()


@router.post("/sessions/{session_id}/assistant/chat")
def chat(
    session_id: uuid.UUID,
    body: ChatRequest,
    facilitator: CurrentFacilitator,
    service: AssistantServiceDep,
) -> ChatReply:
    """Ask the assistant; it reads the session through its tools (needs the AI opt-in)."""
    return service.chat(session_id, facilitator.id, body)


@router.post("/sessions/{session_id}/assistant/event-proposal", status_code=status.HTTP_201_CREATED)
def propose_event(
    session_id: uuid.UUID,
    body: EventProposalRequest,
    facilitator: CurrentFacilitator,
    service: AssistantServiceDep,
) -> EventProposalOut:
    """Word today's scheduled event within its allowed action; nothing changes until approval."""
    return service.propose_event(session_id, facilitator.id, body)


@router.post("/sessions/{session_id}/assistant/event-effect")
def event_effect(
    session_id: uuid.UUID,
    body: EventEffectRequest,
    facilitator: CurrentFacilitator,
    service: AssistantServiceDep,
) -> EventEffectOut:
    """Turn the text of an own event into an enforceable effect (needs the AI opt-in); a
    proposal only: the facilitator reviews it in the event form and adds the event herself."""
    return service.event_effect(session_id, facilitator.id, body)


@router.post("/sessions/{session_id}/assistant/retro", status_code=status.HTTP_201_CREATED)
def retro_draft(
    session_id: uuid.UUID,
    body: RetroRequest,
    facilitator: CurrentFacilitator,
    service: AssistantServiceDep,
) -> RetroDraftOut:
    """Draft retrospective feedback for a team; its numbers are checked against the game data."""
    return service.retro_draft(session_id, facilitator.id, body.team_id)


@router.get("/sessions/{session_id}/assistant/drafts")
def list_drafts(
    session_id: uuid.UUID, facilitator: CurrentFacilitator, service: AssistantServiceDep
) -> list[DraftOut]:
    """Drafts the assistant produced for this session, newest first."""
    return service.list_drafts(session_id, facilitator.id)


@router.post("/sessions/{session_id}/assistant/drafts/{draft_id}/review")
def review_draft(
    session_id: uuid.UUID,
    draft_id: uuid.UUID,
    body: DraftReview,
    facilitator: CurrentFacilitator,
    service: AssistantServiceDep,
) -> DraftOut:
    """Approve (with the facilitator's edits) or reject a draft (human in the loop)."""
    return service.review_draft(session_id, facilitator.id, draft_id, body)


@router.get("/teams/{team_id}/feedback")
def team_feedback(
    team_id: uuid.UUID, participant: CurrentParticipant, service: AssistantServiceDep
) -> list[FeedbackOut]:
    """The retrospective feedback the facilitator approved for the player's team."""
    return service.team_feedback(team_id, participant.id)
