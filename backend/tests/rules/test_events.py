"""The pure rules of event effects: allowed parameters, defaults and the effect sentence."""

import pytest

from agilesim.db.enums import EventEffect
from agilesim.rules.events import (
    EffectError,
    EffectParams,
    check_effect,
    effect_text,
    modified_points,
    template_params,
)


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        (("none", "testing", 2, 3), EffectParams(EventEffect.NONE)),
        (
            ("block_top_card", None, None, None),
            EffectParams(EventEffect.BLOCK_TOP_CARD, "development", 1, 3),
        ),
        (
            ("block_top_card", "testing", 3, 6),
            EffectParams(EventEffect.BLOCK_TOP_CARD, "testing", 3, 6),
        ),
        (("skip_roll", "analysis", 4, 9), EffectParams(EventEffect.SKIP_ROLL, "analysis")),
        (
            ("roll_modifier", "testing", 5, -3),
            EffectParams(EventEffect.ROLL_MODIFIER, "testing", points=-3),
        ),
        (("pull_cards", "testing", 5, 1), EffectParams(EventEffect.PULL_CARDS, amount=5)),
    ],
)
def test_allowed_effects_get_their_defaults_and_lose_unused_parameters(
    arguments: tuple, expected: EffectParams
):
    assert check_effect(*arguments) == expected


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (("dev_roll_bonus", None, None, None), "The effect must be one of: none, block_top_card"),
        (("emergency_card", None, None, None), "The effect must be one of"),
        (("teleport", None, None, None), "The effect must be one of"),
        (("block_top_card", "done", None, None), "The stage must be analysis, development"),
        (("block_top_card", None, 0, None), "Block 1 to 3 cards"),
        (("block_top_card", None, 4, None), "Block 1 to 3 cards"),
        (("block_top_card", None, None, 0), "Unblocking needs 1 to 6 points"),
        (("block_top_card", None, None, 7), "Unblocking needs 1 to 6 points"),
        (("skip_roll", None, None, None), "Choose the stage whose die is not rolled"),
        (("skip_roll", "", None, None), "Choose the stage whose die is not rolled"),
        (("roll_modifier", None, None, 1), "Choose the stage whose rolls change"),
        (("roll_modifier", "testing", None, None), "A roll changes by -3 to +3 points, not 0"),
        (("roll_modifier", "testing", None, 0), "A roll changes by -3 to +3 points, not 0"),
        (("roll_modifier", "testing", None, 4), "A roll changes by -3 to +3 points, not 0"),
        (("pull_cards", None, None, None), "Pull 1 to 5 cards"),
        (("pull_cards", None, 0, None), "Pull 1 to 5 cards"),
        (("pull_cards", None, 6, None), "Pull 1 to 5 cards"),
    ],
)
def test_wrong_parameters_are_explained(arguments: tuple, message: str):
    with pytest.raises(EffectError, match=message.replace("+", r"\+")):
        check_effect(*arguments)


@pytest.mark.parametrize(
    ("params", "text"),
    [
        (EffectParams(EventEffect.NONE), "No effect on the boards"),
        (
            EffectParams(EventEffect.BLOCK_TOP_CARD, "development", 1, 3),
            "Blocks the 1 most valuable card in Development of every team until 3 Development "
            "points are spent on it",
        ),
        (
            EffectParams(EventEffect.BLOCK_TOP_CARD, "testing", 2, 1),
            "Blocks the 2 most valuable cards in Testing of every team until 1 Testing point is "
            "spent on each",
        ),
        (EffectParams(EventEffect.SKIP_ROLL, "testing"), "The Testing die is not rolled today"),
        (
            EffectParams(EventEffect.ROLL_MODIFIER, "testing", points=-1),
            "Testing rolls give 1 point fewer today",
        ),
        (
            EffectParams(EventEffect.ROLL_MODIFIER, "analysis", points=3),
            "Analysis rolls give 3 points more today",
        ),
        (
            EffectParams(EventEffect.PULL_CARDS, amount=2),
            "Pulls the 2 most valuable backlog cards into Analysis",
        ),
        (
            EffectParams(EventEffect.PULL_CARDS, amount=1),
            "Pulls the 1 most valuable backlog card into Analysis",
        ),
        (
            EffectParams(EventEffect.PULL_CARDS, amount=3, cards=(107, 108, 106)),
            "Pulls the cards ID-107, ID-108 and ID-106 into Analysis if they are still in the "
            "backlog",
        ),
        (
            EffectParams(EventEffect.PULL_CARDS, amount=1, cards=(5,)),
            "Pulls the card ID-5 into Analysis if it is still in the backlog",
        ),
    ],
)
def test_every_effect_reads_as_one_sentence(params: EffectParams, text: str):
    assert effect_text(params) == text


def test_scenario_cards_keep_their_rules():
    block = template_params(EventEffect.BLOCK_TOP_CARD, 3, None)
    named = template_params(EventEffect.PULL_CARDS, 3, [107, 108])
    by_value = template_params(EventEffect.PULL_CARDS, 3, None)
    bonus = template_params(EventEffect.DEV_ROLL_BONUS, 1, None)

    assert block == EffectParams(EventEffect.BLOCK_TOP_CARD, "development", 1, 3)
    assert (named.amount, named.cards) == (2, (107, 108))
    assert (by_value.amount, by_value.cards) == (3, ())
    assert bonus == EffectParams(EventEffect.DEV_ROLL_BONUS, amount=1)
    assert "refactoring" in effect_text(bonus)
    assert "emergency card" in effect_text(template_params(EventEffect.EMERGENCY_CARD, 0, None))


@pytest.mark.parametrize(
    ("points", "modifier", "result"), [(4, 2, 6), (6, 3, 9), (2, -1, 1), (1, -3, 0), (0, 1, 1)]
)
def test_a_modified_roll_never_goes_below_zero(points: int, modifier: int, result: int):
    assert modified_points(points, modifier) == result
