from __future__ import annotations

from dataclasses import dataclass

from eve.diagnostics.diagnostic import Span


@dataclass(frozen=True)
class SourceText:
    filename: str
    original: str
    text: str
    byte_offsets: tuple[int, ...]
    line_starts: tuple[int, ...]

    @classmethod
    def from_text(cls, text: str, filename: str) -> SourceText:
        original = text
        normalized = text.replace("\r\n", "\n").replace("\r", "\n")
        byte_offsets = [0]
        running = 0
        for char in original:
            running += len(char.encode("utf-8"))
            byte_offsets.append(running)
        line_starts = [0]
        for index, char in enumerate(normalized):
            if char == "\n":
                line_starts.append(index + 1)
        return cls(
            filename=filename,
            original=original,
            text=normalized,
            byte_offsets=tuple(byte_offsets),
            line_starts=tuple(line_starts),
        )

    def span(self, start: int, end: int) -> Span:
        start = max(0, min(start, len(self.text)))
        end = max(start, min(end, len(self.text)))
        start_line, start_col = self._line_col(start)
        end_line, end_col = self._line_col(end)
        return Span(
            filename=self.filename,
            start_offset=self._byte_offset(start),
            end_offset=self._byte_offset(end),
            start_line=start_line,
            start_column=start_col,
            end_line=end_line,
            end_column=end_col,
        )

    def _line_col(self, index: int) -> tuple[int, int]:
        line = 1
        for i, start in enumerate(self.line_starts):
            if start > index:
                break
            line = i + 1
        line_start = self.line_starts[line - 1]
        return line, index - line_start + 1

    def _byte_offset(self, index: int) -> int:
        if index <= 0:
            return 0
        if self.original == self.text:
            return len(self.text[:index].encode("utf-8"))
        # Map normalized index back through original text, treating CRLF as one newline.
        original_index = 0
        normalized_index = 0
        original = self.original
        while original_index < len(original) and normalized_index < index:
            if original.startswith("\r\n", original_index):
                original_index += 2
            else:
                original_index += 1
            normalized_index += 1
        return len(original[:original_index].encode("utf-8"))
