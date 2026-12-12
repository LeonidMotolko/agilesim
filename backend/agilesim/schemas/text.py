"""Shared types for the free text of request bodies.

Every text the server stores goes through one of these types. Leading and trailing whitespace is
stripped before the length is checked, so "   " is refused instead of being stored as "".
Control characters are refused: PostgreSQL rejects a NUL byte in a text value (which surfaced as
a 500), and other control characters make an XLSX export unreadable (m12). Multi-line texts keep
newlines, carriage returns and tabs. The maximum length is set per field with ``Field``.
"""

from typing import Annotated

from pydantic import StringConstraints

# No control character at all (a name, a title, an e-mail address).
SINGLE_LINE = r"^[^\x00-\x1f\x7f]*$"
# Tab, newline and carriage return are allowed (a description, a comment, a note).
MULTI_LINE = r"^[^\x00-\x08\x0b\x0c\x0e-\x1f\x7f]*$"

# A required one-line text: a title or a name.
CleanText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, pattern=SINGLE_LINE)
]
# A required text that may span lines: a description or a comment.
CleanMultilineText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, pattern=MULTI_LINE)
]
# A text that may be empty (an optional wish or note), still without control characters.
OptionalMultilineText = Annotated[str, StringConstraints(strip_whitespace=True, pattern=MULTI_LINE)]
