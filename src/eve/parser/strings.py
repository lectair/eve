from __future__ import annotations

import json

from eve.diagnostics.diagnostic import Span


class InvalidString(ValueError):
    def __init__(self, message: str, span: Span | None = None) -> None:
        super().__init__(message)
        self.span = span


def decode_json_string(literal: str, span: Span | None = None) -> str:
    try:
        value = json.loads(literal)
    except json.JSONDecodeError as exc:
        raise InvalidString(f"invalid string literal: {exc.msg}", span) from exc
    if not isinstance(value, str):
        raise InvalidString("string literal must decode to text", span)
    if has_unpaired_surrogate(value):
        raise InvalidString("unpaired Unicode surrogate in string", span)
    return value


def has_unpaired_surrogate(value: str) -> bool:
    return any(0xD800 <= ord(char) <= 0xDFFF for char in value)
