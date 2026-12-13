"""AI assistant of the facilitator: chat with tools, event proposals, card proposals and
retrospective drafts.

Only the facilitator who runs a session can use its assistant. Without an API key on the server
the chat, the event proposal and the effect of an own event answer 503 ``assistant_disabled``;
the card proposals and the retrospective draft still work with their template (US-23). The
approved feedback of a team is readable by its players, and the facilitator reads what she
published to every team of her session.
"""

import uuid

from fastapi import APIRouter, status

from agilesim.api.deps import AssistantServiceDep, CurrentFacilitator, CurrentParticipant
from agilesim.schemas.assistant import (
    AssistantStatusOut,
    CardsProposalOut,
    CardsRequest,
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
    TeamFeedbackOut,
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
    """Propose one library event or own event for the chosen teams (all still playing by
    default); a draft: the facilitator triggers it with POST /sessions/{id}/events or drops it."""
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


@router.post("/sessions/{session_id}/assistant/cards")
def propose_cards(
    session_id: uuid.UUID,
    body: CardsRequest,
    facilitator: CurrentFacilitator,
    service: AssistantServiceDep,
) -> CardsProposalOut:
    """Propose backlog cards from the facilitator's instruction (Startup Flow); nothing is
    saved: she accepts or drops each card and saves the accepted ones with the cards endpoints.
    Without the AI (off, rate-limited, slow or failing) a generic template set is returned."""
    return service.propose_cards(session_id, facilitator.id, body)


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
    """The retrospective feedback the facilitator approved for the player's team, newest first;
    each item is numbered per team (1 = the first approved) and carries the team's day."""
    return service.team_feedback(team_id, participant.id)


@router.get("/sessions/{session_id}/feedback")
def session_feedback(
    session_id: uuid.UUID, facilitator: CurrentFacilitator, service: AssistantServiceDep
) -> list[TeamFeedbackOut]:
    """The feedback published to each team of the session (every team, in the order they were
    added, with its approved feedback newest first): the facilitator's history."""
    return service.session_feedback(session_id, facilitator.id)
