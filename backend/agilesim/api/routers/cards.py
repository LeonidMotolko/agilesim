"""The card list of a Startup Flow session: written by the facilitator (0017)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from agilesim.api.deps import CurrentFacilitator, DbSession
from agilesim.schemas.cards import CardBody, CardBulkCreate, CardCreate, SessionCardOut
from agilesim.services.cards import CardService

router = APIRouter(tags=["cards"])


def get_card_service(session: DbSession) -> CardService:
    return CardService(session)


CardServiceDep = Annotated[CardService, Depends(get_card_service)]


@router.get("/sessions/{session_id}/cards")
def list_cards(
    session_id: uuid.UUID, facilitator: CurrentFacilitator, service: CardServiceDep
) -> list[SessionCardOut]:
    """The cards of the session (its own copy of the template), by number."""
    return service.list_cards(session_id, facilitator.id)


@router.post("/sessions/{session_id}/cards", status_code=status.HTTP_201_CREATED)
def add_card(
    session_id: uuid.UUID,
    body: CardCreate,
    facilitator: CurrentFacilitator,
    service: CardServiceDep,
) -> SessionCardOut:
    """Add a card: to the backlog list in the lobby; while the game runs also to the boards of
    the chosen teams, in the backlog or in Analysis."""
    return service.add(session_id, facilitator.id, body)


@router.post("/sessions/{session_id}/cards/bulk", status_code=status.HTTP_201_CREATED)
def add_cards(
    session_id: uuid.UUID,
    body: CardBulkCreate,
    facilitator: CurrentFacilitator,
    service: CardServiceDep,
) -> list[SessionCardOut]:
    """Add up to 50 cards at once in the lobby (the AI cards the facilitator accepted)."""
    return service.add_bulk(session_id, facilitator.id, body)


@router.put("/sessions/{session_id}/cards/{card_id}")
def update_card(
    session_id: uuid.UUID,
    card_id: uuid.UUID,
    body: CardBody,
    facilitator: CurrentFacilitator,
    service: CardServiceDep,
) -> SessionCardOut:
    """Change a card's title, value and work squares (lobby only)."""
    return service.update(session_id, card_id, facilitator.id, body)


@router.delete("/sessions/{session_id}/cards", status_code=status.HTTP_204_NO_CONTENT)
def delete_all_cards(
    session_id: uuid.UUID, facilitator: CurrentFacilitator, service: CardServiceDep
) -> Response:
    """Empty the session's card list, except the emergency card (lobby only)."""
    service.delete_all(session_id, facilitator.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/sessions/{session_id}/cards/{card_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_card(
    session_id: uuid.UUID,
    card_id: uuid.UUID,
    facilitator: CurrentFacilitator,
    service: CardServiceDep,
) -> Response:
    """Remove a card from the session's list (lobby only)."""
    service.delete(session_id, card_id, facilitator.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
