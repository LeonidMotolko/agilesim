"""Request and response bodies of the AI assistant endpoints."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from agilesim.core.constants import CARD_TITLE_MAX, CARD_VALUE_MAX, CARD_WORK_MAX
from agilesim.db.enums import AiDraftKind, AiDraftStatus
from agilesim.schemas.cards import CardBody, CardWorkSquares
from agilesim.schemas.game import EventOut
from agilesim.schemas.text import CleanMultilineText, CleanText, OptionalMultilineText

MAX_MESSAGE_LENGTH = 1000
MAX_HISTORY = 12
# Card proposals (POST /sessions/{id}/assistant/cards): the bounds of the card body of
# POST /sessions/{id}/cards, so an accepted proposal always saves.
MAX_CARD_INSTRUCTION = 1000
MAX_PROPOSED_CARDS = 30
MAX_CARD_TITLE = CARD_TITLE_MAX
MAX_CARD_VALUE = CARD_VALUE_MAX
MAX_CARD_SQUARES = CARD_WORK_MAX


class AssistantStatusOut(BaseModel):
    enabled: bool
    chat_model: str | None
    fast_model: str | None
    tools: list[str]


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=MAX_MESSAGE_LENGTH)
    history: list[ChatMessage] = Field(
        default_factory=list,
        max_length=40,
        description="Earlier turns of this conversation; only the last 12 are sent to the model",
    )


class ToolUse(BaseModel):
    name: str
    arguments: dict[str, object]
    is_error: bool


class ChatReply(BaseModel):
    reply: str
    tools_used: list[ToolUse]
    created_events: list[EventOut]
    model: str
    input_tokens: int
    output_tokens: int


class EventProposalRequest(BaseModel):
    hint: OptionalMultilineText = Field(
        default="", max_length=300, description="Optional wish of the facilitator"
    )
    team_ids: list[uuid.UUID] | None = Field(
        default=None,
        max_length=50,
        description="The teams the event would hit; omitted or empty: every team still playing",
    )


class AffectedCards(BaseModel):
    team_id: uuid.UUID
    team_name: str
    cards: list[int] = Field(description="Card numbers the event would affect on this board now")


class EventProposalOut(BaseModel):
    """The AI's proposal of one event for the chosen teams (US-24); nothing changes in the game.

    To apply it the facilitator triggers it with POST /sessions/{id}/events: a library event with
    ``{library_code, team_ids}``, an own event with ``{title, description, effect, stage,
    amount, points, from_ai: true, team_ids}``. She records her decision (and edited wording)
    with the draft review."""

    kind: Literal["library", "own"] = Field(
        description="library: an event card of the scenario; own: an own event with an effect"
    )
    library_code: str | None = Field(description="The library event's code (kind library)")
    title: str
    description: str
    effect: str = Field(description="The effect, checked against the library or the catalogue")
    stage: str | None = Field(description="Own event: the stage the effect concerns")
    amount: int | None = Field(description="Own event: number of cards (block, pull)")
    points: int | None = Field(description="Own event: points to unblock, or the roll change")
    effect_text: str = Field(description="What the event will do, as the server enforces it")
    team_ids: list[uuid.UUID] = Field(description="The teams the event would hit")
    affected: list[AffectedCards] = Field(description="What triggering the event would do now")
    reason: str
    draft_id: uuid.UUID
    model: str


class EventEffectRequest(BaseModel):
    text: CleanMultilineText = Field(
        max_length=2000, description="The facilitator's own text of the event"
    )


class EventEffectOut(BaseModel):
    """The AI's proposal of an enforceable effect for the facilitator's event; nothing is
    created: she reviews the fields in the event form and adds the event herself."""

    title: str
    description: str
    effect: str = Field(
        description="none, block_top_card, skip_roll, roll_modifier or pull_cards, checked "
        "like the event form"
    )
    stage: str | None
    amount: int | None
    points: int | None
    effect_text: str = Field(description="What the event will do, as the server enforces it")
    reason: str
    model: str


class CardsRequest(BaseModel):
    instruction: CleanMultilineText = Field(
        max_length=MAX_CARD_INSTRUCTION,
        description="What the cards are about, typed by the facilitator, for example '20 cards "
        "for a fintech startup, values 10-120'; sent to the AI because she pressed Generate",
    )
    count: int = Field(ge=1, le=MAX_PROPOSED_CARDS, description="How many cards to propose")


# A proposed card is checked with the card body of POST /sessions/{id}/cards itself (the one
# definition of a valid card), so an accepted proposal always saves with the bulk endpoint.
ProposedCard = CardBody
ProposedCardWork = CardWorkSquares


class CardsProposalOut(BaseModel):
    """Proposed backlog cards; nothing is saved (the facilitator accepts or drops each one)."""

    cards: list[ProposedCard]
    source: Literal["ai", "template"] = Field(
        description="template: the AI is off, rate-limited, too slow or failed, so a generic "
        "set is offered"
    )
    fallback_reason: str | None = Field(
        default=None, description="Why the template set is offered (source template)"
    )
    dropped: int = Field(
        default=0, description="AI cards left out because they broke the card rules"
    )
    model: str


class RetroRequest(BaseModel):
    team_id: uuid.UUID


class RetroContent(BaseModel):
    summary: str = Field(min_length=1, max_length=600)
    went_well: list[str] = Field(max_length=4)
    to_improve: list[str] = Field(max_length=4)
    experiments: list[str] = Field(max_length=3)


class RetroDraftOut(BaseModel):
    draft_id: uuid.UUID
    team_id: uuid.UUID
    team_name: str
    content: RetroContent
    verified: bool = Field(
        description=(
            "The automatic number check found no mismatch. It checks typed claims (cards done, "
            "money, Lead Time, rank, cards in a stage, card numbers) and is not complete: the "
            "facilitator reviews every draft"
        )
    )
    unverified_numbers: list[float]
    model: str
    source: Literal["ai", "template"] = Field(
        default="ai",
        description="template: the AI did not answer in time, failed, or wrote numbers that do "
        "not match the data, so a text filled from the metrics is offered (US-23)",
    )
    fallback_reason: str | None = None


class DraftOut(BaseModel):
    id: uuid.UUID
    kind: AiDraftKind
    team_id: uuid.UUID | None
    content: str
    model: str
    status: AiDraftStatus
    created_at: datetime
    reviewed_at: datetime | None
    team_day: int | None = Field(
        default=None, description="The team's day when the draft was made; null without a team"
    )


class DraftReview(BaseModel):
    approve: bool
    content: RetroContent | None = Field(
        default=None, description="The retrospective text as the facilitator edited it"
    )
    title: CleanText | None = Field(default=None, max_length=120)
    description: CleanMultilineText | None = Field(default=None, max_length=2000)


class FeedbackOut(BaseModel):
    """Approved retrospective feedback, as the team sees it (US-23): one labelled block each
    ("Feedback 2 · day 8 · 14:32")."""

    draft_id: uuid.UUID
    number: int = Field(
        description="1 for the team's first approved feedback, 2 for the next (by approval time)"
    )
    team_day: int | None = Field(
        description="The team's day when the draft was made; null for drafts made before 0018"
    )
    created_at: datetime = Field(description="When the draft was made")
    content: RetroContent
    approved_at: datetime | None


class TeamFeedbackOut(BaseModel):
    """The published feedback of one team, for the facilitator's history (newest first)."""

    team_id: uuid.UUID
    team_name: str
    items: list[FeedbackOut]
