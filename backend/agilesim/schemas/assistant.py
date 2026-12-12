"""Request and response bodies of the AI assistant endpoints."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from agilesim.db.enums import AiDraftKind, AiDraftStatus
from agilesim.schemas.game import EventOut
from agilesim.schemas.text import CleanMultilineText, CleanText, OptionalMultilineText

MAX_MESSAGE_LENGTH = 1000
MAX_HISTORY = 12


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


class AffectedCards(BaseModel):
    team_id: uuid.UUID
    team_name: str
    cards: list[int] = Field(description="Card numbers the event affects on this team's board")


class EventProposalOut(BaseModel):
    """The AI's wording of today's scheduled event (US-24); nothing changes until approval."""

    event: EventOut = Field(description="The scheduled event, as it is now")
    title: str
    description: str
    action: str = Field(description="The event's effect, checked against the allowed list")
    affected: list[AffectedCards] = Field(description="What applying the event will do")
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


class DraftReview(BaseModel):
    approve: bool
    content: RetroContent | None = Field(
        default=None, description="The retrospective text as the facilitator edited it"
    )
    title: CleanText | None = Field(default=None, max_length=120)
    description: CleanMultilineText | None = Field(default=None, max_length=2000)


class FeedbackOut(BaseModel):
    """Approved retrospective feedback, as the team sees it (US-23)."""

    draft_id: uuid.UUID
    content: RetroContent
    approved_at: datetime | None
