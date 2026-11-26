"""One kind of error for the whole program: it becomes JSON and a non-zero exit."""

from __future__ import annotations

from typing import Any


class HexError(Exception):
    """A failure that is data: a code, a message, and what is known about it.

    Exit code 1. A bad argument is the other failure, exit code 2: `BadArgument`.
    """

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details


class BadArgument(HexError):
    """A failure that is a bad argument: exit code 2.

    `code` is `invalid_argument` unless the caller names what was wrong, so that a
    member, a test and the skill can tell one bad argument from another.
    """

    def __init__(
        self,
        message: str,
        details: dict[str, Any] | None = None,
        *,
        code: str = "invalid_argument",
    ) -> None:
        super().__init__(code, message, details)
