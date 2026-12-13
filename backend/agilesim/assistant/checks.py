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
    GAME_DAYS,
    HELP_DIVISOR,
)
from agilesim.core.errors import TooManyRequestsError

# A session lasts 1 to 30 days (total_days): a number after "day" up to this names a day.
MAX_DAY_NUMBER = 30
# Days 4 and 5 of the default game, where advice usually puts the switch to WIP limits; kept as
# rule numbers after the fixed rounds were dropped, so such advice is not flagged.
_USUAL_ROUND_DAYS = (4, 5)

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
        *_USUAL_ROUND_DAYS,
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


_UNITS = {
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
}
_TEENS = {
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
}
_TENS = {
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
}
_WORDS = _UNITS | _TEENS | _TENS
_ORDINALS = {
    "first": 1,
    "second": 2,
    "third": 3,
    "fourth": 4,
    "fifth": 5,
    "sixth": 6,
    "seventh": 7,
    "eighth": 8,
    "ninth": 9,
    "tenth": 10,
}
# "twenty-one" or "twenty one", a teen, or a unit. The tens come first, so that "seventy" is not
# read as "seven".
_WORD_NUMBER = (
    "(?:"
    + "|".join(_TENS)
    + ")(?:[- ](?:"
    + "|".join(word for word in _UNITS if word != "zero")
    + "))?|"
    + "|".join(_TEENS)
    + "|"
    + "|".join(_UNITS)
)
# A number in digits, or a number word that is not part of a longer number ("five hundred").
_N = (
    r"(?P<n>\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?|(?:"
    + _WORD_NUMBER
    + r")\b(?![- ](?:hundred|thousand|\w+ty\b)))"
)
# A rank: "2nd" or "second".
_ORD = r"(?P<n>\d+(?:st|nd|rd|th)|" + "|".join(_ORDINALS) + r")\b"
_STAGES = "analysis|development|testing|backlog|done"


def _value(token: str) -> float:
    token = token.lower()
    if token in _ORDINALS:
        return float(_ORDINALS[token])
    ordinal = re.fullmatch(r"(\d+)(?:st|nd|rd|th)", token)
    if ordinal:
        return float(ordinal.group(1))
    parts = re.split(r"[- ]", token)
    if all(part in _WORDS for part in parts):
        return float(sum(_WORDS[part] for part in parts))
    return float(token.replace(",", ""))


def _pattern(text: str) -> re.Pattern[str]:
    return re.compile(text.replace("N", _N).replace("O", _ORD), re.IGNORECASE)


# Claims about one field of the data: the number must equal that field, not just appear somewhere.
# Text is checked after its whitespace is collapsed, so " " in a pattern means one space. In the
# patterns "N" stands for a number and "O" for a rank ("2nd", "second"); no other capital letters.
_CARDS_DONE = [
    _pattern(
        r"\bN (?:cards? |of the cards )(?:are |were |is |was |have been |has been )?"
        r"(?:now |all |already )?(?:done|finished|completed|delivered)\b"
    ),
    _pattern(r"\b(?:finished|completed|delivered) (?:only |just )?N cards?\b"),
    _pattern(r"\bcards? done ?[:=] ?N\b"),
    _pattern(r"\bN (?:finished|completed|done) cards?\b"),
    # The template's own wording ("3 cards reached Done").
    _pattern(r"\bN cards? (?:have |has )?(?:reached|moved to|got to|made it to|arrived in) done\b"),
]
_MONEY = [
    _pattern(
        r"\b(?:earned|made|earnings|income|revenue|profits?|cash)"
        r"(?: (?:of|is|was|were|reached|reaches|hit|totals?|totaled|totalled|came to|comes to"
        r"|stood at|stands at|sits at|sat at))?(?: ?:)? \$?N"
    ),
    _pattern(
        r"\bmoney(?: earned)?(?: (?:of|is|was|reached|totals?|came to|stood at|stands at))?"
        r"(?: ?:)? \$?N"
    ),
    _pattern(r"\$?\bN (?:money |dollars )?earned\b"),
    _pattern(r"\$?\bN (?:dollars )?(?:in |of )?(?:revenue|profit|income|earnings)\b"),
]
_AVG_LEAD_TIME = [
    _pattern(
        r"\b(?:average|avg|mean) lead ?time"
        r"(?: (?:of|is|was|sits at|stands at|stood at|sat at|came to|comes to|reached|equals)"
        r"| ?[:=])?(?: (?:about|around|roughly|only|just))? N"
    ),
    # "The mean Lead Time for Alpha is 4.6", "... of the team sits at 4.6", "... for Team 1 is".
    _pattern(
        r"\b(?:average|avg|mean) lead ?time (?:for|of) (?:the )?[\w']+(?: \d+)?"
        r" (?:is|was|sits at|stands at|stood at|sat at|came to|comes to|reached|equals)"
        r"(?: (?:about|around|roughly|only|just))? N"
    ),
    _pattern(r"\blead ?time averaged(?: (?:about|around|roughly))? N"),
    _pattern(
        r"\bon average,? (?:the )?(?:[\w']+ )?cards? (?:took|needed|spent|waited)"
        r"(?: (?:about|around|roughly))? N"
    ),
    _pattern(
        r"\bcards? (?:took|needed|spent|waited)(?: (?:about|around|roughly))? N days? on average"
    ),
]
_LEAD_TIME = [
    _pattern(r"(?<!average )(?<!avg )(?<!mean )\blead ?time(?: (?:of|is|was)| ?[:=])? N"),
    _pattern(r"\bN[- ]days? lead ?time"),
    # Both ends of a range must be Lead Times of the data ("ranged from 3 to 7 days").
    _pattern(r"\blead ?times? (?:ranged|range|ranging|varied|vary|went|were) (?:from|between) N"),
    _pattern(
        r"\blead ?times? (?:ranged|range|ranging|varied|vary|went|were) (?:from|between) \S+"
        r"(?: days?)? (?:to|and) N"
    ),
]
_RANK = [
    _pattern(r"\brank(?:ed|s)?(?: #| no\.?| number| ?:)? N"),
    _pattern(r"\brank(?:ed|s)?(?: #| no\.?| number| ?:)? O"),
    _pattern(
        r"\b(?:in|took|takes|take|reached|holds?|held|is|was|finished|ended) (?:the )?O place\b"
    ),
]
_IN_STAGE = [
    _pattern(
        r"\bN cards? (?:are |were |is |was )?(?:still |now |currently )?"
        r"(?:sit |sits |sitting |stuck |waiting |wait |remain |remaining )?in (?:the )?(?P<stage>"
        + _STAGES
        + r")\b"
    ),
    _pattern(
        r"\b(?P<stage>"
        + _STAGES
        + r") (?:column )?(?:is |was )?(?:holds|holding|has|had|held|contains|contained)"
        r" (?:only |just |still |now )?N cards?"
    ),
]
_BLOCKED = [
    _pattern(r"\bN (?:cards? |of the cards )(?:are |were |is |was )?(?:still |now )?blocked\b"),
    _pattern(r"\bN blocked cards?\b"),
]
_CARD_REFS = re.compile(
    r"\b(?:cards?|ID-) ?#?((?:\d+(?:, | and |/| ?, and ))*\d+)(?! ?days?\b)", re.IGNORECASE
)
# A count for one day or a few days ("two cards were finished on day 5") is not today's value.
# It loosens only the claim it stands next to (see _near_a_day), never the whole sentence.
_ABOUT_DAYS = re.compile(
    r"\b(?:on|by|in|from|during|until) (?:the )?(?:days?|last|first)\b|\bday \d", re.IGNORECASE
)
# ...unless the clause speaks about the whole game: then the counts are the totals.
_WHOLE_GAME = re.compile(
    r"\bsince (?:the )?(?:day (?:1|one)|first day|start)\b"
    r"|\bfrom (?:the )?(?:day (?:1|one)|first day|start) (?:to|until|through|till)\b"
    r"|\bday (?:1|one) to day\b"
    r"|\b(?:over|during|in|across) the (?:whole|entire|full) game\b"
    r"|\bin total\b|\bso far\b",
    re.IGNORECASE,
)
# How far a day phrase may stand from a count to be about that count.
_DAY_REACH_BEFORE = 30
_DAY_REACH_AFTER = 25
# Money the team could have earned is not its total; only a word right next to the amount says
# so ("could have earned $80", "$80 more"), never one elsewhere in the sentence.
_WHAT_IF_BEFORE = re.compile(r"\b(?:could|would|might|potential(?:ly)?|if)\b", re.IGNORECASE)
_MORE_AFTER = re.compile(r"(?: dollars)? more\b", re.IGNORECASE)
_CLAUSE_END = re.compile(r"(?<=[.;!?])\s+|;\s*|\s+but\s+|\s+while\s+", re.IGNORECASE)
_DAY_NUMBER = re.compile(r"\bdays? #?$", re.IGNORECASE)


def _check(
    problems: list[Problem], value: float, allowed: list[Any], what: str, expected: str
) -> None:
    known = [float(a) for a in allowed if a is not None]
    if not _matches(value, known) and all(p.value != value for p in problems):
        problems.append(Problem(value, f"{value:g} {what}, but the data says {expected}"))


def _preceded_by_reference(clause: str, start: int) -> bool:
    """True for "card 105", "day 5" or "Team 2": the number names something, it is not a
    count."""
    before = clause[max(0, start - 6) : start].lower()
    return bool(re.search(r"(?:card|id-|day|team|#) ?$", before))


def _claims(patterns: list[re.Pattern[str]], clause: str) -> Iterable[re.Match[str]]:
    for pattern in patterns:
        for match in pattern.finditer(clause):
            if not _preceded_by_reference(clause, match.start("n")):
                yield match


def _near_a_day(clause: str, match: re.Match[str]) -> bool:
    """True when a day phrase stands right before or after the claim ("on day 5 two cards were
    finished", "two cards were finished on day 5") and the clause is not about the whole game."""
    if _WHOLE_GAME.search(clause):
        return False
    around = clause[max(0, match.start() - _DAY_REACH_BEFORE) : match.end() + _DAY_REACH_AFTER]
    return bool(_ABOUT_DAYS.search(around))


def _what_if(clause: str, match: re.Match[str]) -> bool:
    """True for money the team could have earned: a modal word among the three words before the
    amount, or "more" right after it."""
    words_before = clause[: match.start("n")].split()[-4:]
    if _WHAT_IF_BEFORE.search(" ".join(words_before)):
        return True
    return bool(_MORE_AFTER.match(clause, match.end("n")))


def check_claims(texts: Iterable[str], facts: Any) -> list[Problem]:
    """Numbers in ``texts`` that the data does not support.

    Typed claims are checked against their own field: cards done (the total, or at most the
    total for a count that stands next to a day phrase), money earned (the team's total, or the
    value of a card the clause names; any card's value only for money the team could have earned,
    with "could", "would", "might", "if" or "potential" right before the amount or "more" right
    after it), average Lead Time, a Lead Time (the named card's when the clause names one card,
    otherwise one of the cards' Lead Times or the average; both ends of a range), rank (also
    "second", "2nd place"), cards in a stage and blocked cards (today's board, unless the count
    stands next to a day phrase) and card numbers. Money is always compared, as the data has no
    money per day. "Since day 1", "over the whole game" and the like mark totals. Only these
    phrasings are recognised. Every other number only has to appear in the data or among the
    rule constants, which is a weaker check; the number of a day ("day 7") is skipped there.
    Number words (up to the tens, "twenty-one") are read only inside the typed claims.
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
    value_of = {
        float(c["card"]): c["value"]
        for c in flow
        if c.get("card") is not None and c.get("value") is not None
    }
    card_values = [c["value"] for c in flow if c.get("value") is not None]
    average = metrics.get("avg_lead_time_days")
    per_stage = {str(k).lower(): v for k, v in (metrics.get("cards_per_stage") or {}).items()}
    done = metrics.get("cards_done") or 0
    money = metrics.get("money_earned") or 0
    rank = metrics.get("rank")
    blocked = len(metrics.get("blocked_cards") or [])

    problems: list[Problem] = []
    texts = [re.sub(r"\s+", " ", text) for text in texts]
    for text in texts:
        for clause in _CLAUSE_END.split(text):
            named = {
                float(token)
                for refs in _CARD_REFS.finditer(clause)
                for token in re.findall(r"\d+", refs.group(1))
            }
            for match in _claims(_CARDS_DONE, clause):
                if _near_a_day(clause, match):
                    allowed, expected = list(range(int(done) + 1)), f"at most {done}"
                else:
                    allowed, expected = [done], f"{done}"
                _check(problems, _value(match.group("n")), allowed, "cards done", expected)
            # The data has no money per day, so money is compared whatever day the clause names.
            for match in _claims(_MONEY, clause):
                if _what_if(clause, match):
                    allowed, expected = [money, *card_values], f"{money} or a card's value"
                elif named & value_of.keys():
                    allowed = [money, *(value_of[card] for card in named if card in value_of)]
                    expected = f"{money} or the value of the card named"
                else:
                    allowed, expected = [money], f"{money}"
                _check(problems, _value(match.group("n")), allowed, "money earned", expected)
            for match in _claims(_AVG_LEAD_TIME, clause):
                expected = "no average yet" if average is None else f"{average}"
                _check(problems, _value(match.group("n")), [average], "average Lead Time", expected)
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
            # Stage and blocked counts are compared with today's board, except a count that
            # stands next to a day phrase (the data has no board of an earlier day).
            for match in _claims(_IN_STAGE, clause):
                if _near_a_day(clause, match):
                    continue
                stage = match.group("stage").lower()
                count = per_stage.get(stage, 0)
                _check(problems, _value(match.group("n")), [count], f"cards in {stage}", f"{count}")
            for match in _claims(_BLOCKED, clause):
                if not _near_a_day(clause, match):
                    _check(problems, _value(match.group("n")), [blocked], "blocked", f"{blocked}")
            for match in _CARD_REFS.finditer(clause):
                for token in re.findall(r"\d+", match.group(1)):
                    if known_cards and float(token) not in known_cards:
                        _check(problems, float(token), [], "as a card number", "no such card")

    allowed_loose = numbers_in(facts) | {float(n) for n in RULE_NUMBERS}
    for text in texts:
        for found in _NUMBER.finditer(text):
            value = float(found.group(0).replace(",", ""))
            if value <= MAX_DAY_NUMBER and _DAY_NUMBER.search(
                text[max(0, found.start() - 6) : found.start()]
            ):
                continue  # the number of a day names it, it is not a count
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
