from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Span:
    filename: str
    start_offset: int
    end_offset: int
    start_line: int
    start_column: int
    end_line: int
    end_column: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "file": self.filename,
            "start": self.start_offset,
            "end": self.end_offset,
            "line": self.start_line,
            "column": self.start_column,
        }


@dataclass(frozen=True)
class Diagnostic:
    code: str
    message: str
    span: Span | None = None
    target: str | None = None
    expected: str | None = None
    received: str | None = None
    incomplete: bool = False
    data: dict[str, Any] = field(default_factory=dict)
    owner: str | None = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "code": self.code,
            "message": self.message,
        }
        if self.span is not None:
            payload["span"] = self.span.to_dict()
        if self.target is not None:
            payload["target"] = self.target
        if self.expected is not None:
            payload["expected"] = self.expected
        if self.received is not None:
            payload["received"] = self.received
        if self.incomplete:
            payload["incomplete"] = True
        if self.data:
            payload["data"] = self.data
        return payload

    def format(self) -> str:
        location = ""
        if self.span is not None:
            location = f"{self.span.filename}:{self.span.start_line}:{self.span.start_column}: "
        extras = []
        if self.target:
            extras.append(self.target)
        if self.expected:
            extras.append(f"expected={self.expected}")
        if self.received:
            extras.append(f"received={self.received}")
        suffix = f" {' '.join(extras)}" if extras else ""
        return f"{location}{self.code} {self.message}{suffix}"
