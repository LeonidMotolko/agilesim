"""Guards around the model: number verification and a per-facilitator rate limit."""

import re
import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable, Iterable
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

_NUMBER = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)?")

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
    return [float(match.replace(",", ".")) for match in _NUMBER.findall(text)]


def _matches(value: float, allowed: Iterable[float]) -> bool:
    # A decimal may be rounded to one digit (4.67 -> 4.7) or to a whole number.
    return any(
        abs(value - known) < 1e-9
        or abs(value - round(known, 1)) < 1e-9
        or abs(value - round(known)) < 1e-9
        for known in allowed
    )


def unverified_numbers(texts: Iterable[str], facts: Any) -> list[float]:
    """Numbers in ``texts`` that neither the facts nor the rules contain (should be empty)."""
    allowed = numbers_in(facts) | {float(n) for n in RULE_NUMBERS}
    missing: list[float] = []
    for text in texts:
        for value in numbers_in_text(text):
            if not _matches(value, allowed) and value not in missing:
                missing.append(value)
    return missing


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

    def check(self, key: str) -> None:
        now = self._clock()
        with self._lock:
            calls = self._calls[key]
            while calls and now - calls[0] >= self._window:
                calls.popleft()
            if len(calls) >= self._limit:
                wait = int(self._window - (now - calls[0])) + 1
                raise TooManyRequestsError(
                    f"Too many assistant requests; try again in {wait} seconds"
                )
            calls.append(now)
