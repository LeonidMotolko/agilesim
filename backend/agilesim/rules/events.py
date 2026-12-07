"""Effects of events as small pure functions: the allowed parameters and the plain text.

The scenario's event cards carry their effect in the catalogue; an event the facilitator adds
herself carries one of ``CUSTOM_EFFECTS`` with its parameters (an extension after the
supervisor's feedback). Both are described by ``EffectParams``, so the server checks, explains
and enforces them the same way: the event form, the event list, the AI proposal and the
players' board all use ``check_effect`` and ``effect_text`` from here.

No database and no HTTP: a problem is an ``EffectError`` with the message the facilitator sees.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from agilesim.core.constants import (
    BLOCK_RELEASE_POINTS,
    STAGE_ANALYSIS,
    STAGE_DEVELOPMENT,
    STAGE_TESTING,
    WORK_STAGES,
)
from agilesim.db.enums import CUSTOM_EFFECTS, EventEffect

STAGE_NAMES = {
    STAGE_ANALYSIS: "Analysis",
    STAGE_DEVELOPMENT: "Development",
    STAGE_TESTING: "Testing",
}

# Ranges of the parameters (the database checks the outer bounds too, migration 0015).
BLOCK_CARDS_MAX = 3
BLOCK_POINTS_MAX = 6
PULL_CARDS_MAX = 5
ROLL_MODIFIER_MAX = 3

# Effects that change the dice of the event's day once it is applied (enforced on every roll).
DAY_RULE_EFFECTS = (EventEffect.SKIP_ROLL, EventEffect.ROLL_MODIFIER)


class EffectError(ValueError):
    """The parameters do not describe an allowed effect; the message says what is wrong."""


@dataclass(frozen=True, slots=True)
class EffectParams:
    """An effect with its parameters, filled with the defaults.

    ``stage`` is a work stage code; ``amount`` the number of cards (block, pull); ``points`` the
    points that unblock a card (block) or the change of a roll (roll modifier); ``cards`` the
    named cards of the scenario's Marketing push.
    """

    effect: EventEffect
    stage: str | None = None
    amount: int | None = None
    points: int | None = None
    cards: tuple[int, ...] = ()


def check_effect(
    effect: str, stage: str | None, amount: int | None, points: int | None
) -> EffectParams:
    """Validate the effect of an event of the facilitator's own and fill the defaults.

    Parameters an effect does not use are dropped (the form may send what was typed before the
    effect was changed).
    """
    allowed = [member.value for member in CUSTOM_EFFECTS]
    if effect not in allowed:
        raise EffectError(f"The effect must be one of: {', '.join(allowed)}")
    kind = EventEffect(effect)
    match kind:
        case EventEffect.BLOCK_TOP_CARD:
            cards = 1 if amount is None else amount
            needed = BLOCK_RELEASE_POINTS if points is None else points
            if not 1 <= cards <= BLOCK_CARDS_MAX:
                raise EffectError(f"Block 1 to {BLOCK_CARDS_MAX} cards")
            if not 1 <= needed <= BLOCK_POINTS_MAX:
                raise EffectError(f"Unblocking needs 1 to {BLOCK_POINTS_MAX} points")
            return EffectParams(kind, _stage(stage) or STAGE_DEVELOPMENT, cards, needed)
        case EventEffect.SKIP_ROLL:
            chosen = _stage(stage)
            if chosen is None:
                raise EffectError("Choose the stage whose die is not rolled")
            return EffectParams(kind, chosen)
        case EventEffect.ROLL_MODIFIER:
            chosen = _stage(stage)
            if chosen is None:
                raise EffectError("Choose the stage whose rolls change")
            if points is None or points == 0 or abs(points) > ROLL_MODIFIER_MAX:
                raise EffectError(
                    f"A roll changes by -{ROLL_MODIFIER_MAX} to +{ROLL_MODIFIER_MAX} points, not 0"
                )
            return EffectParams(kind, chosen, points=points)
        case EventEffect.PULL_CARDS:
            if amount is None or not 1 <= amount <= PULL_CARDS_MAX:
                raise EffectError(f"Pull 1 to {PULL_CARDS_MAX} cards")
            return EffectParams(kind, amount=amount)
        case _:
            return EffectParams(EventEffect.NONE)


def _stage(stage: str | None) -> str | None:
    if stage is None or stage == "":
        return None
    if stage not in WORK_STAGES:
        raise EffectError("The stage must be analysis, development or testing")
    return stage


def template_params(
    effect: EventEffect, amount: int | None, card_numbers: Sequence[int] | None
) -> EffectParams:
    """The parameters of a scenario event card: the scenario's rules, as the catalogue says.

    The day-3 "Integration error" blocks one card in Development until 3 Development points are
    spent on it; Marketing push pulls its named cards, or without names its ``amount`` most
    valuable backlog cards.
    """
    match effect:
        case EventEffect.BLOCK_TOP_CARD:
            return EffectParams(effect, STAGE_DEVELOPMENT, 1, BLOCK_RELEASE_POINTS)
        case EventEffect.PULL_CARDS:
            cards = tuple(card_numbers or ())
            return EffectParams(effect, amount=len(cards) if cards else amount, cards=cards)
        case _:
            return EffectParams(effect, amount=amount)


def _plural(count: int, noun: str) -> str:
    return noun if count == 1 else f"{noun}s"


def effect_text(params: EffectParams) -> str:
    """One plain sentence of what the event does, for the facilitator, the players and the AI."""
    stage = STAGE_NAMES.get(params.stage or "", params.stage or "")
    match params.effect:
        case EventEffect.BLOCK_TOP_CARD:
            cards = params.amount or 1
            points = params.points or BLOCK_RELEASE_POINTS
            verb = "is" if points == 1 else "are"
            target = "it" if cards == 1 else "each"
            return (
                f"Blocks the {cards} most valuable {_plural(cards, 'card')} in {stage} of every "
                f"team until {points} {stage} {_plural(points, 'point')} {verb} spent on {target}"
            )
        case EventEffect.SKIP_ROLL:
            return f"The {stage} die is not rolled today"
        case EventEffect.ROLL_MODIFIER:
            change = params.points or 0
            size = abs(change)
            direction = "more" if change > 0 else "fewer"
            return f"{stage} rolls give {size} {_plural(size, 'point')} {direction} today"
        case EventEffect.PULL_CARDS:
            if params.cards:
                names = [f"ID-{number}" for number in params.cards]
                if len(names) == 1:
                    return f"Pulls the card {names[0]} into Analysis if it is still in the backlog"
                listed = f"{', '.join(names[:-1])} and {names[-1]}"
                return f"Pulls the cards {listed} into Analysis if they are still in the backlog"
            cards = params.amount or 0
            return f"Pulls the {cards} most valuable backlog {_plural(cards, 'card')} into Analysis"
        case EventEffect.DEV_ROLL_BONUS:
            bonus = params.amount or 1
            return (
                "Each team may spend today's whole Development roll on refactoring; later "
                f"Development rolls give {bonus} {_plural(bonus, 'point')} more"
            )
        case EventEffect.EMERGENCY_CARD:
            return (
                "Adds the $0 emergency card to Analysis of every team; all dice go to it until "
                "it is Done"
            )
        case _:
            return "No effect on the boards"


def modified_points(points: int, modifier: int) -> int:
    """Points of a roll after today's roll modifiers: more or fewer, never below 0."""
    return max(0, points + modifier)
