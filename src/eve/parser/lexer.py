from __future__ import annotations

from dataclasses import dataclass

from lark import Token

from eve.diagnostics.diagnostic import Diagnostic
from eve.parser.source import SourceText

KEYWORDS = {
    "fn": "FN",
    "return": "RETURN",
    "if": "IF",
    "else": "ELSE",
    "while": "WHILE",
    "for": "FOR",
    "in": "IN",
    "true": "TRUE",
    "false": "FALSE",
    "begin": "BEGIN",
    "commit": "COMMIT",
    "replace": "REPLACE",
    "insert": "INSERT",
    "before": "BEFORE",
    "after": "AFTER",
    "resolve": "RESOLVE",
    "extend": "EXTEND",
    "remove": "REMOVE",
    "rename": "RENAME",
}

TWO_CHAR = {
    "->": "ARROW",
    "==": "EQEQ",
    "!=": "NEQ",
    "<=": "LE",
    ">=": "GE",
    "//": "DDSLASH",
}

ONE_CHAR = {
    "=": "EQ",
    "<": "LT",
    ">": "GT",
    "+": "PLUS",
    "-": "MINUS",
    "*": "STAR",
    "%": "PERCENT",
    "(": "LPAR",
    ")": "RPAR",
    "[": "LSQB",
    "]": "RSQB",
    ",": "COMMA",
    ":": "COLON",
    ".": "DOT",
    "?": "HOLE",
}


@dataclass
class LexResult:
    tokens: list[Token]
    diagnostics: list[Diagnostic]
    incomplete: bool = False


class Lexer:
    def __init__(self, source: SourceText, complete: bool = True) -> None:
        self.source = source
        self.text = source.text
        self.complete = complete
        self.i = 1 if source.text.startswith("\ufeff") else 0
        self.tokens: list[Token] = []
        self.diagnostics: list[Diagnostic] = []
        self.incomplete = False
        self.indent_stack = [0]
        self.bracket_depth = 0
        self.at_line_start = True
        self.after_dot = False
        self.line_indent = 0
        self.continuation = False

    def tokenize(self) -> LexResult:
        while self.i < len(self.text):
            if self.bracket_depth == 0 and self.at_line_start:
                if not self._handle_line_start():
                    continue
            self._skip_inline_space()
            if self.i >= len(self.text):
                break
            char = self.text[self.i]
            if char == "\n":
                self._handle_newline()
                continue
            if char == "#":
                self._skip_comment()
                continue
            if char in " \t":
                self._error("E01", "unexpected whitespace", self.i, self.i + 1)
                self.i += 1
                continue
            self._read_token()
        self._finish()
        return LexResult(self.tokens, self.diagnostics, self.incomplete)

    def _handle_line_start(self) -> bool:
        start = self.i
        indent = 0
        while self.i < len(self.text) and self.text[self.i] in " \t":
            if self.text[self.i] == "\t":
                tab_at = self.i
                self._error("E01", "tabs are not allowed for indentation", tab_at, tab_at + 1)
                while self.i < len(self.text) and self.text[self.i] != "\n":
                    self.i += 1
                if self.i < len(self.text) and self.text[self.i] == "\n":
                    self.i += 1
                return False
            indent += 1
            self.i += 1
        if self.i >= len(self.text):
            return False
        if self.text[self.i] == "\n":
            self.i += 1
            return False
        if self.text[self.i] == "#":
            self._skip_comment()
            if self.i < len(self.text) and self.text[self.i] == "\n":
                self.i += 1
            return False
        if indent % 4 != 0:
            self._error("E01", "indentation must use multiples of four spaces", start, self.i)
        next_is_dot = self.text[self.i] == "."
        if next_is_dot and indent > self.line_indent and self.tokens and self.tokens[-1].type != "NL":
            # Continuation of a chained expression: extra indent before '.'.
            self.continuation = True
            self.at_line_start = False
            return True
        if self.continuation:
            self.continuation = False
        self._apply_indent(indent, start)
        self.line_indent = indent
        self.at_line_start = False
        return True

    def _apply_indent(self, indent: int, start: int) -> None:
        current = self.indent_stack[-1]
        if indent > current:
            if indent != current + 4:
                self._error("E01", "indentation can only increase by one level", start, self.i)
                # Recover by accepting the jump as a single indent.
            self.indent_stack.append(indent)
            self._emit("INDENT", "", self.i, self.i)
        elif indent < current:
            while self.indent_stack and indent < self.indent_stack[-1]:
                self.indent_stack.pop()
                self._emit("DEDENT", "", self.i, self.i)
            if not self.indent_stack or indent != self.indent_stack[-1]:
                self._error("E01", "inconsistent dedent", start, self.i)
                self.indent_stack.append(indent)

    def _handle_newline(self) -> None:
        start = self.i
        self.i += 1
        if self.bracket_depth > 0:
            if self._next_line_is_top_level():
                self._error("E01", "unclosed delimiter", start, self.i)
                self.bracket_depth = 0
            else:
                self.after_dot = False
                return
        # Look ahead: if the next content line is a dotted continuation, suppress NL.
        if self._next_line_is_continuation():
            self.at_line_start = True
            self.after_dot = False
            return
        if self.tokens and self.tokens[-1].type not in {"NL", "INDENT"}:
            self._emit("NL", "\n", start, self.i)
        elif not self.tokens:
            pass
        elif self.tokens[-1].type == "INDENT":
            self._emit("NL", "\n", start, self.i)
        self.at_line_start = True
        self.after_dot = False

    def _next_line_is_continuation(self) -> bool:
        j = self.i
        while j < len(self.text):
            indent = 0
            line_start = j
            while j < len(self.text) and self.text[j] in " \t":
                indent += 1
                j += 1
            if j >= len(self.text):
                return False
            if self.text[j] == "\n":
                j += 1
                continue
            if self.text[j] == "#":
                while j < len(self.text) and self.text[j] != "\n":
                    j += 1
                if j < len(self.text) and self.text[j] == "\n":
                    j += 1
                continue
            return self.text[j] == "." and indent > self.line_indent
        return False

    def _next_line_is_top_level(self) -> bool:
        j = self.i
        while j < len(self.text):
            indent = 0
            while j < len(self.text) and self.text[j] in " \t":
                indent += 1
                j += 1
            if j >= len(self.text):
                return False
            if self.text[j] == "\n":
                j += 1
                continue
            if self.text[j] == "#":
                while j < len(self.text) and self.text[j] != "\n":
                    j += 1
                if j < len(self.text) and self.text[j] == "\n":
                    j += 1
                continue
            if indent != 0:
                return False
            rest = self.text[j:]
            starters = (
                "fn ",
                "begin",
                "replace ",
                "insert ",
                "resolve ",
                "extend ",
                "remove ",
                "rename ",
            )
            if rest.startswith(starters):
                return True
            if rest[0].isupper():
                return True
            k = j
            if rest[0].isalpha() or rest[0] == "_":
                while k < len(self.text) and (self.text[k].isalnum() or self.text[k] == "_"):
                    k += 1
                while k < len(self.text) and self.text[k] == " ":
                    k += 1
                return k < len(self.text) and self.text[k] == "("
            return False
        return False

    def _skip_inline_space(self) -> None:
        while self.i < len(self.text) and self.text[self.i] == " ":
            self.i += 1

    def _skip_comment(self) -> None:
        while self.i < len(self.text) and self.text[self.i] != "\n":
            self.i += 1

    def _read_token(self) -> None:
        start = self.i
        char = self.text[self.i]
        two = self.text[self.i : self.i + 2]
        if two in TWO_CHAR:
            self.i += 2
            self._emit(TWO_CHAR[two], two, start, self.i)
            self.after_dot = False
            return
        if char in ONE_CHAR:
            self.i += 1
            kind = ONE_CHAR[char]
            self._emit(kind, char, start, self.i)
            if kind == "LPAR" or kind == "LSQB":
                self.bracket_depth += 1
            elif kind in {"RPAR", "RSQB"}:
                self.bracket_depth = max(0, self.bracket_depth - 1)
            self.after_dot = kind == "DOT"
            return
        if char == '"':
            self._read_string()
            self.after_dot = False
            return
        if char.isdigit():
            self._read_int()
            self.after_dot = False
            return
        if char.isalpha() or char == "_":
            self._read_name()
            self.after_dot = False
            return
        self._error("E01", f"unexpected character {char!r}", start, start + 1)
        self.i += 1
        self.after_dot = False

    def _read_string(self) -> None:
        start = self.i
        self.i += 1
        escaped = False
        while self.i < len(self.text):
            char = self.text[self.i]
            if char == "\n":
                break
            if escaped:
                escaped = False
                self.i += 1
                continue
            if char == "\\":
                escaped = True
                self.i += 1
                continue
            if char == '"':
                self.i += 1
                self._emit("STRING", self.text[start:self.i], start, self.i)
                return
            self.i += 1
        self.incomplete = not self.complete
        self._error(
            "E01",
            "unterminated string",
            start,
            self.i,
            incomplete=not self.complete,
        )

    def _read_int(self) -> None:
        start = self.i
        while self.i < len(self.text) and self.text[self.i].isdigit():
            self.i += 1
        self._emit("INT", self.text[start:self.i], start, self.i)

    def _read_name(self) -> None:
        start = self.i
        self.i += 1
        while self.i < len(self.text) and (self.text[self.i].isalnum() or self.text[self.i] == "_"):
            self.i += 1
        value = self.text[start:self.i]
        if self.after_dot:
            # After a dot, reserved words such as `return` are legal selector names.
            self._emit("NAME", value, start, self.i)
            return
        if value in KEYWORDS:
            self._emit(KEYWORDS[value], value, start, self.i)
            return
        if value[0].isupper():
            self._emit("TYPE", value, start, self.i)
            return
        self._emit("NAME", value, start, self.i)

    def _finish(self) -> None:
        if self.bracket_depth > 0:
            self.incomplete = not self.complete
            self._error(
                "E01",
                "unclosed delimiter",
                max(0, len(self.text) - 1),
                len(self.text),
                incomplete=not self.complete,
            )
        if self.tokens and self.tokens[-1].type not in {"NL", "DEDENT"}:
            self._emit("NL", "\n", len(self.text), len(self.text))
        while len(self.indent_stack) > 1:
            self.indent_stack.pop()
            self._emit("DEDENT", "", len(self.text), len(self.text))

    def _emit(self, kind: str, value: str, start: int, end: int) -> None:
        span = self.source.span(start, end)
        token = Token(kind, value)
        token.line = span.start_line
        token.column = span.start_column
        token.end_line = span.end_line
        token.end_column = span.end_column
        token.start_pos = start
        token.end_pos = end
        self.tokens.append(token)

    def _error(
        self,
        code: str,
        message: str,
        start: int,
        end: int,
        incomplete: bool = False,
    ) -> None:
        self.diagnostics.append(
            Diagnostic(
                code=code,
                message=message,
                span=self.source.span(start, end),
                incomplete=incomplete,
            )
        )
        if incomplete:
            self.incomplete = True


def tokenize(source: SourceText, complete: bool = True) -> LexResult:
    return Lexer(source, complete=complete).tokenize()
