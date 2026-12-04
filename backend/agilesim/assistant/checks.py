"""Guards around the model: number verification and rate limits."""

import re
import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from agilesim.core.constants import (
    BLOCK_RELEASE_POINTS,
    DAY_ONE_PULL,
    DICE_MAX,
    FIRST_ROUND_LAST_DAY,
    GAME_DAYS,
    HELP_DIVISOR,
)
from agilesim.core.errors import TooManyRequestsError

# "1,585" is one number (thousands separator); a decimal uses a point ("4.6").
_NUMBER = re.compile(r"(?<![\w.,])(?:\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)(?![\d,]\d)")

# Numbers of the rules the text may mention without them being in the session data.
RULE_NUMBERS = frozenset(
    {
        0,
        1,
        BLOCK_RELEASE_POINTS,
        DAY_ONE_PULL,
        DICE_MAX,
        FIRST_ROUND_LAST_DAY,
        FIRST_ROUND_LAST_DAY + 1,
        GAME_DAYS,
        HELP_DIVISOR,
    }
)


def numbers_in(value: Any) -> set[float]:
    """Every number inside a JSON-like value (nested dicts and lists)."""
    found: set[float] = set()
    if isinstance(value, bool) or value is None:
        return found
    if isinstance(value, int | float):
        found.add(float(value))
    elif isinstance(value, str):
        found.update(numbers_in_text(value))
    elif isinstance(value, dict):
        for item in value.values():
            found |= numbers_in(item)
    elif isinstance(value, list | tuple):
        for item in value:
            found |= numbers_in(item)
    return found


def numbers_in_text(text: str) -> list[float]:
    return [float(match.replace(",", "")) for match in _NUMBER.findall(text)]


def _matches(value: float, allowed: Iterable[float]) -> bool:
    # Exact, or a decimal rounded to one digit (4.67 -> 4.7). Rounding to a whole number is not
    # accepted: "Lead Time 5" for an average of 4.6 would hide a real difference.
    return any(
        abs(value - known) < 1e-9 or abs(value - round(known, 1)) < 1e-9 for known in allowed
    )


@dataclass(frozen=True, slots=True)
class Problem:
    """A number in the text that the game data does not support, and why."""

    value: float
    reason: str


_WORDS = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
}
# A number in digits, or a number word that is not part of a longer number ("seventy",
# "five hundred").
_N = (
    r"(?P<n>\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?|(?:"
    + "|".join(_WORDS)
    + r")\b(?![- ](?:hundred|thousand|\w+ty\b)))"
)
_STAGES = "analysis|development|testing|backlog|done"


def _value(token: str) -> float:
    token = token.lower()
    return float(_WORDS[token]) if token in _WORDS else float(token.replace(",", ""))


def _pattern(text: str) -> re.Pattern[str]:
    return re.compile(text.replace("N", _N), re.IGNORECASE)


# Claims about one field of the data: the number must equal that field, not just appear somewhere.
# Text is checked after its whitespace is collapsed, so " " in a pattern means one space.
_CARDS_DONE = [
    _pattern(
        r"\bN (?:cards? |of the cards )(?:are |were |is |was )?"
        r"(?:done|finished|completed|delivered)\b"
    ),
    _pattern(r"\b(?:finished|completed|delivered) N cards?\b"),
    _pattern(r"\bcards? done ?[:=] ?N\b"),
    _pattern(r"\bN (?:finished|completed|done) cards?\b"),
]
_MONEY = [
    _pattern(r"\b(?:earned|made|earnings|income|revenue)(?: (?:of|is|was|were)| ?:)? \$?N"),
    _pattern(r"\bmoney(?: earned)?(?: (?:of|is|was)| ?:)? \$?N"),
    _pattern(r"\$?\bN (?:money |dollars )?earned\b"),
]
_AVG_LEAD_TIME = [
    _pattern(
        r"\b(?:average|avg|mean) lead ?time(?: (?:of|is|was)| ?[:=])?"
        r"(?: (?:about|around|roughly))? N"
    ),
    _pattern(r"\blead ?time averaged(?: (?:about|around|roughly))? N"),
]
_LEAD_TIME = [
    _pattern(r"(?<!average )(?<!avg )(?<!mean )\blead ?time(?: (?:of|is|was)| ?[:=])? N"),
    _pattern(r"\bN[- ]days? lead ?time"),
]
_RANK = [_pattern(r"\brank(?:ed)?(?: #| no\.?| number| ?:)? N")]
_IN_STAGE = [
    _pattern(
        r"\bN cards? (?:are |were |is |sit |stuck |waiting )?in (?:the )?(?P<stage>"
        + _STAGES
        + r")\b"
    ),
    _pattern(r"\b(?P<stage>" + _STAGES + r") (?:holds|has|had|held|contains) N cards?"),
]
_CARD_REFS = re.compile(
    r"\b(?:cards?|ID-) ?#?((?:\d+(?:, | and |/| ?, and ))*\d+)(?! ?days?\b)", re.IGNORECASE
)
# A count of finished cards for one day or a few days is not the team's total.
_ABOUT_DAYS = re.compile(
    r"\b(?:on|by|in|from|during|until) (?:the )?(?:days?|last|first)\b|\bday \d", re.IGNORECASE
)
# Money of one card, or money the team could have earned, is not the team's total.
_CARD_OR_WHAT_IF = re.compile(
    r"\b(?:card|ID-) ?#?\d|\b(?:could|would|might|more|potential|if)\b", re.IGNORECASE
)
_CLAUSE_END = re.compile(r"(?<=[.;!?])\s+|;\s*|\s+but\s+|\s+while\s+", re.IGNORECASE)


def _check(
    problems: list[Problem], value: float, allowed: list[Any], what: str, expected: str
) -> None:
    known = [float(a) for a in allowed if a is not None]
    if not _matches(value, known) and all(p.value != value for p in problems):
        problems.append(Problem(value, f"{value:g} {what}, but the data says {expected}"))


def _preceded_by_reference(clause: str, start: int) -> bool:
    """True for "card 105" or "day 5": the number names something, it is not a count."""
    before = clause[max(0, start - 6) : start].lower()
    return bool(re.search(r"(?:card|id-|day|#) ?$", before))


def _claims(patterns: list[re.Pattern[str]], clause: str) -> Iterable[re.Match[str]]:
    for pattern in patterns:
        for match in pattern.finditer(clause):
            if not _preceded_by_reference(clause, match.start("n")):
                yield match


def check_claims(texts: Iterable[str], facts: Any) -> list[Problem]:
    """Numbers in ``texts`` that the data does not support.

    Typed claims are checked against their own field: cards done (the total, or for one day at
    most the total), money earned (the team's total, or a card's value when a card is named),
    average Lead Time, a Lead Time (the named card's when the clause names one card, otherwise one
    of the cards' Lead Times or the average), rank, cards in a stage and card numbers. Money and
    stage counts in a clause about a day are not compared, as the data holds only today's values.
    Only these phrasings are recognised. Every other number only has to appear in the data or
    among the rule constants, which is a weaker check. Numbers written as words are checked only
    inside the typed claims.
    """
    data = facts if isinstance(facts, dict) else {}
    metrics = data.get("metrics") or {}
    flow = [c for c in (data.get("card_flow") or []) if isinstance(c, dict)]
    known_cards = {float(c["card"]) for c in flow if c.get("card") is not None}
    for key in ("in_progress", "ready_to_move"):
        known_cards |= {
            float(c["card"]) for c in metrics.get(key) or [] if c.get("card") is not None
        }
    known_cards |= {float(n) for n in metrics.get("blocked_cards") or [] if n is not None}
    lead_time_of = {
        float(c["card"]): c["lead_time_days"]
        for c in flow
        if c.get("card") is not None and c.get("lead_time_days") is not None
    }
    lead_times = list(lead_time_of.values())
    card_values = [c["value"] for c in flow if c.get("value") is not None]
    average = metrics.get("avg_lead_time_days")
    per_stage = {str(k).lower(): v for k, v in (metrics.get("cards_per_stage") or {}).items()}
    done = metrics.get("cards_done") or 0
    money = metrics.get("money_earned") or 0
    rank = metrics.get("rank")

    problems: list[Problem] = []
    texts = [re.sub(r"\s+", " ", text) for text in texts]
    for text in texts:
        for clause in _CLAUSE_END.split(text):
            about_days = bool(_ABOUT_DAYS.search(clause))
            card_or_what_if = bool(_CARD_OR_WHAT_IF.search(clause))

            for match in _claims(_CARDS_DONE, clause):
                allowed = list(range(int(done) + 1)) if about_days else [done]
                expected = f"at most {done}" if about_days else f"{done}"
                _check(problems, _value(match.group("n")), allowed, "cards done", expected)
            # The data has no money per day, so a clause about a day is left out.
            for match in [] if about_days else _claims(_MONEY, clause):
                if card_or_what_if:
                    allowed, expected = [money, *card_values], f"{money} or a card's value"
                else:
                    allowed, expected = [money], f"{money}"
                _check(problems, _value(match.group("n")), allowed, "money earned", expected)
            for match in _claims(_AVG_LEAD_TIME, clause):
                expected = "no average yet" if average is None else f"{average}"
                _check(problems, _value(match.group("n")), [average], "average Lead Time", expected)
            named = {
                float(token)
                for refs in _CARD_REFS.finditer(clause)
                for token in re.findall(r"\d+", refs.group(1))
            }
            for match in _claims(_LEAD_TIME, clause):
                card = next(iter(named)) if len(named) == 1 else None
                if card is not None and card in lead_time_of:
                    allowed, expected = (
                        [lead_time_of[card]],
                        f"{lead_time_of[card]} for card {card:g}",
                    )
                else:
                    allowed = [*lead_times, average]
                    expected = "one of the cards' Lead Times or the average"
                _check(problems, _value(match.group("n")), allowed, "days of Lead Time", expected)
            for match in _claims(_RANK, clause):
                _check(problems, _value(match.group("n")), [rank], "as the rank", f"{rank}")
            # Stage counts are compared with today's board; a clause about a day is left out.
            for match in [] if about_days else _claims(_IN_STAGE, clause):
                stage = match.group("stage").lower()
                count = per_stage.get(stage, 0)
                _check(problems, _value(match.group("n")), [count], f"cards in {stage}", f"{count}")
            for match in _CARD_REFS.finditer(clause):
                for token in re.findall(r"\d+", match.group(1)):
                    if known_cards and float(token) not in known_cards:
                        _check(problems, float(token), [], "as a card number", "no such card")

    allowed_loose = numbers_in(facts) | {float(n) for n in RULE_NUMBERS}
    for text in texts:
        for value in numbers_in_text(text):
            if not _matches(value, allowed_loose) and all(p.value != value for p in problems):
                problems.append(Problem(value, f"{value:g} is not in the data"))
    return problems


def unverified_numbers(texts: Iterable[str], facts: Any) -> list[float]:
    """The numbers of :func:`check_claims`, each once (empty when everything is supported)."""
    return [problem.value for problem in check_claims(texts, facts)]


class RateLimiter:
    """At most ``limit`` calls per ``window`` seconds for each key (a sliding window)."""

    def __init__(
        self, limit: int, window: float, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._limit = limit
        self._window = window
        self._clock = clock
        self._calls: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, message: str | None = None) -> None:
        now = self._clock()
        with self._lock:
            calls = self._calls[key]
            while calls and now - calls[0] >= self._window:
                calls.popleft()
            if len(calls) >= self._limit:
                wait = int(self._window - (now - calls[0])) + 1
                raise TooManyRequestsError(
                    message or f"Too many assistant requests; try again in {wait} seconds"
                )
            calls.append(now)
