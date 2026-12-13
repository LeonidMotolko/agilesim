"""Request and response bodies of a session's card list (cards by the facilitator, 0017).

``CardBody`` is the one definition of a valid card: the facilitator's form, the bulk save of
accepted AI cards and the AI card proposals (agilesim.assistant) all validate with it.
"""

import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, model_validator

from agilesim.core.constants import CARD_TITLE_MAX, CARD_VALUE_MAX, CARD_WORK_MAX, CARDS_BULK_MAX
from agilesim.schemas.text import SINGLE_LINE

CardTitle = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=CARD_TITLE_MAX, pattern=SINGLE_LINE
    ),
]
Squares = Annotated[int, Field(ge=0, le=CARD_WORK_MAX)]


class CardWorkSquares(BaseModel):
    """Work squares of a card per stage; 0: the card has no work in that stage."""

    analysis: Squares = 0
    development: Squares = 0
    testing: Squares = 0


class CardBody(BaseModel):
    """A card written by the facilitator (or proposed by the AI and accepted by her)."""

    title: CardTitle
    value: float = Field(ge=0, le=CARD_VALUE_MAX, description="Business value in dollars")
    work: CardWorkSquares

    @model_validator(mode="after")
    def _some_work(self) -> "CardBody":
        if not (self.work.analysis or self.work.development or self.work.testing):
            msg = "A card needs work in at least one stage"
            raise ValueError(msg)
        return self


class CardCreate(CardBody):
    team_ids: list[uuid.UUID] | None = Field(
        default=None,
        max_length=50,
        description="While the game runs: the teams that get the card (default: every team "
        "still playing). Ignored in the lobby, where the card joins the backlog list",
    )
    column: Literal["backlog", "analysis"] = Field(
        default="backlog",
        description="While the game runs: the backlog, or Analysis in progress (the card counts "
        "as entered today)",
    )


class CardBulkCreate(BaseModel):
    cards: list[CardBody] = Field(min_length=1, max_length=CARDS_BULK_MAX)


class CardWorkOut(BaseModel):
    """Work squares of a stored card (a template card is not limited by the form's ranges)."""

    analysis: int = 0
    development: int = 0
    testing: int = 0


class SessionCardOut(BaseModel):
    id: uuid.UUID
    number: int
    title: str
    value: float
    work: CardWorkOut
    is_emergency: bool
    added_during_game: bool
