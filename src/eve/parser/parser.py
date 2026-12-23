from __future__ import annotations

from pathlib import Path

from lark import Lark, Token, Transformer, UnexpectedInput, v_args
from lark.exceptions import VisitError
from lark.lexer import Lexer

from eve.ast import nodes as ast
from eve.diagnostics.diagnostic import Diagnostic, Span
from eve.parser.lexer import tokenize
from eve.parser.source import SourceText
from eve.parser.strings import InvalidString, decode_json_string

_GRAMMAR = Path(__file__).with_name("eve.lark").read_text(encoding="utf-8")
_TOKENS: list[Token] = []


class _Prelexed(Lexer):
    def __init__(self, lexer_conf) -> None:  # noqa: ANN001
        self.lexer_conf = lexer_conf

    def lex(self, data: str):  # noqa: ANN201
        yield from _TOKENS


_PARSER = Lark(
    _GRAMMAR,
    parser="lalr",
    lexer=_Prelexed,
    propagate_positions=True,
    maybe_placeholders=False,
)


def parse_source(source: str, filename: str = "<memory>", complete: bool = True) -> ast.Module:
    text = SourceText.from_text(source, filename)
    lexed = tokenize(text, complete=complete)
    diagnostics = list(lexed.diagnostics)
    incomplete = lexed.incomplete
    items: list[ast.Item] = []

    if lexed.tokens:
        parsed, parse_diagnostics, parse_incomplete, recovered = _parse_tokens(
            text, lexed.tokens, complete=complete
        )
        items.extend(parsed)
        diagnostics.extend(parse_diagnostics)
        incomplete = incomplete or parse_incomplete
        if recovered:
            items.extend(recovered)

    if not complete and incomplete:
        diagnostics = [
            d if d.incomplete or d.code != "E01" else Diagnostic(
                code=d.code,
                message=d.message,
                span=d.span,
                incomplete=True,
            )
            for d in diagnostics
        ]

    return ast.Module(
        filename=filename,
        source=text.text,
        items=items,
        diagnostics=diagnostics,
        incomplete=incomplete and not complete,
    )


def _parse_tokens(
    source: SourceText,
    tokens: list[Token],
    complete: bool,
) -> tuple[list[ast.Item], list[Diagnostic], bool, list[ast.Item]]:
    global _TOKENS
    try:
        _TOKENS = tokens
        tree = _PARSER.parse("")
        module_items = AstBuilder(source).transform(tree)
        return list(module_items), [], False, []
    except UnexpectedInput as exc:
        diagnostic, incomplete = _unexpected(source, exc, complete)
        recovered_items, recovered_diagnostics, recovered_incomplete = _recover(
            source, tokens, complete
        )
        return recovered_items, [diagnostic, *recovered_diagnostics], incomplete or recovered_incomplete, []
    except (InvalidString, VisitError) as exc:
        invalid = exc if isinstance(exc, InvalidString) else getattr(exc, "orig_exc", None)
        if isinstance(invalid, InvalidString) or isinstance(exc, InvalidString):
            recovered_items, recovered_diagnostics, recovered_incomplete = _recover(
                source, tokens, complete
            )
            span = invalid.span if isinstance(invalid, InvalidString) else None
            diagnostic = Diagnostic(
                code="E01",
                message=str(invalid if isinstance(invalid, InvalidString) else exc),
                span=span or source.span(0, min(1, len(source.text))),
            )
            return recovered_items, recovered_diagnostics or [diagnostic], recovered_incomplete, []
        span = source.span(0, min(1, len(source.text)))
        diagnostic = Diagnostic(code="E01", message=str(exc), span=span)
        return [], [diagnostic], False, []
    except Exception as exc:  # transformer or grammar mismatch
        span = source.span(0, min(1, len(source.text)))
        diagnostic = Diagnostic(code="E01", message=str(exc), span=span)
        return [], [diagnostic], False, []


def _recover(
    source: SourceText,
    tokens: list[Token],
    complete: bool,
) -> tuple[list[ast.Item], list[Diagnostic], bool]:
    chunks = _split_top_level(tokens)
    items: list[ast.Item] = []
    diagnostics: list[Diagnostic] = []
    incomplete = False
    global _TOKENS
    for chunk in chunks:
        if not chunk:
            continue
        try:
            _TOKENS = chunk
            tree = _PARSER.parse("")
            built = AstBuilder(source).transform(tree)
            items.extend(built)
        except UnexpectedInput as exc:
            diagnostic, chunk_incomplete = _unexpected(source, exc, complete)
            diagnostics.append(diagnostic)
            incomplete = incomplete or chunk_incomplete
            start = chunk[0].start_pos
            end = chunk[-1].end_pos
            fragment = source.text[start:end]
            items.append(
                ast.ErrorRegion(
                    span=source.span(start, end),
                    message=diagnostic.message,
                    fragment=fragment,
                    incomplete=chunk_incomplete,
                )
            )
        except (InvalidString, VisitError) as exc:
            invalid = exc if isinstance(exc, InvalidString) else getattr(exc, "orig_exc", None)
            start = chunk[0].start_pos
            end = chunk[-1].end_pos
            message = str(invalid if isinstance(invalid, InvalidString) else exc)
            span = invalid.span if isinstance(invalid, InvalidString) and invalid.span is not None else source.span(start, end)
            diagnostics.append(Diagnostic(code="E01", message=message, span=span))
            items.append(
                ast.ErrorRegion(
                    span=source.span(start, end),
                    message=message,
                    fragment=source.text[start:end],
                )
            )
        except Exception as exc:
            start = chunk[0].start_pos
            end = chunk[-1].end_pos
            diagnostics.append(
                Diagnostic(code="E01", message=str(exc), span=source.span(start, end))
            )
            items.append(
                ast.ErrorRegion(
                    span=source.span(start, end),
                    message=str(exc),
                    fragment=source.text[start:end],
                )
            )
    return items, diagnostics, incomplete


_TOP_LEVEL = {
    "FN",
    "TYPE",
    "NAME",
    "BEGIN",
    "REPLACE",
    "INSERT",
    "RESOLVE",
    "EXTEND",
    "REMOVE",
    "RENAME",
}


def _split_top_level(tokens: list[Token]) -> list[list[Token]]:
    chunks: list[list[Token]] = []
    current: list[Token] = []
    depth = 0
    for token in tokens:
        starts_item = (
            depth == 0
            and token.type in _TOP_LEVEL
            and current
            and current[-1].type in {"NL", "DEDENT"}
        )
        if starts_item:
            chunks.append(current)
            current = [token]
        else:
            current.append(token)
        if token.type == "INDENT":
            depth += 1
        elif token.type == "DEDENT":
            depth = max(0, depth - 1)
    if current:
        chunks.append(current)
    return chunks


def _unexpected(source: SourceText, exc: UnexpectedInput, complete: bool) -> tuple[Diagnostic, bool]:
    token = getattr(exc, "token", None)
    start = getattr(token, "start_pos", None)
    end = getattr(token, "end_pos", None)
    if start is None:
        start = len(source.text)
        end = start
    at_eof = start >= len(source.text) or (token is not None and getattr(token, "type", "") == "$END")
    incomplete = (not complete) and at_eof
    message = "unexpected end of input" if at_eof else f"syntax error near {getattr(token, 'value', '')!r}"
    if not complete and at_eof:
        message = "incomplete input"
    return (
        Diagnostic(
            code="E01",
            message=message,
            span=source.span(start or 0, end or (start or 0)),
            incomplete=incomplete,
        ),
        incomplete,
    )


@v_args(meta=True)
class AstBuilder(Transformer):
    def __init__(self, source: SourceText) -> None:
        super().__init__()
        self.source = source

    def _span(self, meta) -> Span:  # noqa: ANN001
        start = meta.start_pos if meta.start_pos is not None else 0
        end = meta.end_pos if meta.end_pos is not None else start
        return self.source.span(start, end)

    def _token_span(self, token: Token) -> Span:
        return self.source.span(token.start_pos, token.end_pos)

    def start(self, meta, items):  # noqa: ANN001
        return items

    def item(self, meta, items):  # noqa: ANN001
        return items[0]

    def fn_def(self, meta, items):  # noqa: ANN001
        _fn, name, params, block = items
        return ast.FunctionDef(span=self._span(meta), name=str(name), params=params, body=block)

    def compact_fn(self, meta, items):  # noqa: ANN001
        name, params, _eq, expr = items[0], items[1], items[2], items[3]
        ret = ast.Return(span=expr.span, value=expr)
        body = ast.Block(span=self._span(meta), statements=[ret])
        return ast.FunctionDef(
            span=self._span(meta),
            name=str(name),
            params=params,
            body=body,
            compact=True,
        )

    def record_def(self, meta, items):  # noqa: ANN001
        name = str(items[0])
        fields = [item for item in items[1:] if isinstance(item, ast.Field)]
        return ast.RecordDef(span=self._span(meta), name=name, fields=fields)

    def field(self, meta, items):  # noqa: ANN001
        type_expr = next(item for item in items if isinstance(item, ast.TypeExpr))
        return ast.Field(span=self._span(meta), name=str(items[0]), type_expr=type_expr)

    def type(self, meta, items):  # noqa: ANN001
        depth = sum(1 for item in items[1:] if getattr(item, "type", None) == "LSQB")
        return ast.TypeExpr(span=self._span(meta), name=str(items[0]), list_depth=depth)

    def params(self, meta, items):  # noqa: ANN001
        return [item for item in items if isinstance(item, ast.Param)]

    def param(self, meta, items):  # noqa: ANN001
        type_expr = next((item for item in items if isinstance(item, ast.TypeExpr)), None)
        return ast.Param(span=self._span(meta), name=str(items[0]), type_expr=type_expr)

    def block(self, meta, items):  # noqa: ANN001
        statements = [item for item in items if isinstance(item, ast.Node)]
        return ast.Block(span=self._span(meta), statements=statements)

    def stmt(self, meta, items):  # noqa: ANN001
        return items[0]

    def assign(self, meta, items):  # noqa: ANN001
        value = next(item for item in items if not isinstance(item, Token))
        return ast.Assign(span=self._span(meta), name=str(items[0]), value=value)

    def ret(self, meta, items):  # noqa: ANN001
        return ast.Return(span=self._span(meta), value=items[1])

    def hole(self, meta, items):  # noqa: ANN001
        return ast.Hole(span=self._span(meta), name=str(items[1]))

    def if_stmt(self, meta, items):  # noqa: ANN001
        condition = items[1]
        then_block = items[2]
        else_block = items[4] if len(items) > 4 else None
        return ast.If(
            span=self._span(meta),
            condition=condition,
            then_block=then_block,
            else_block=else_block,
        )

    def while_stmt(self, meta, items):  # noqa: ANN001
        return ast.While(span=self._span(meta), condition=items[1], body=items[2])

    def for_stmt(self, meta, items):  # noqa: ANN001
        return ast.For(span=self._span(meta), name=str(items[1]), iterable=items[3], body=items[4])

    def batch(self, meta, items):  # noqa: ANN001
        edits = [item for item in items if isinstance(item, ast.Node) and item.kind != "block"]
        edits = [item for item in items if getattr(item, "kind", None) in {
            "replace", "insert", "resolve", "extend", "remove", "rename"
        }]
        return ast.Batch(span=self._span(meta), edits=edits)

    def edit(self, meta, items):  # noqa: ANN001
        return items[0]

    def replace_edit(self, meta, items):  # noqa: ANN001
        return ast.Replace(span=self._span(meta), target=items[1], value=items[3])

    def insert_edit(self, meta, items):  # noqa: ANN001
        function = str(items[1])
        position = str(items[3])
        anchor = str(items[5])
        body = items[7]
        if position not in {"before", "after"}:
            raise ValueError(f"insert position must be before or after, got {position}")
        return ast.Insert(
            span=self._span(meta),
            function=function,
            position=position,
            anchor=anchor,
            body=body,
        )

    def resolve_edit(self, meta, items):  # noqa: ANN001
        name = str(items[1])
        rest = items[2]
        if isinstance(rest, ast.Block):
            return ast.Resolve(span=self._span(meta), name=name, body=rest)
        # EQ expr NL
        expr = items[3]
        return ast.Resolve(span=self._span(meta), name=name, value=expr)

    def extend_edit(self, meta, items):  # noqa: ANN001
        return ast.Extend(span=self._span(meta), record=str(items[1]), field=items[2])

    def remove_edit(self, meta, items):  # noqa: ANN001
        return ast.Remove(span=self._span(meta), record=str(items[1]), field=str(items[3]))

    def rename_edit(self, meta, items):  # noqa: ANN001
        return ast.Rename(
            span=self._span(meta),
            record=str(items[1]),
            old=str(items[3]),
            new=str(items[5]),
        )

    def target(self, meta, items):  # noqa: ANN001
        function = str(items[0])
        selector = str(items[2])
        arg_index = None
        arg_name = None
        names = [item for item in items if isinstance(item, Token) and item.type == "NAME"]
        ints = [item for item in items if isinstance(item, Token) and item.type == "INT"]
        if len(names) >= 3:
            if names[2] != "args" and str(names[2]) != "args":
                raise ValueError("expected args selector")
            if ints:
                arg_index = int(str(ints[0]))
            elif len(names) >= 4:
                arg_name = str(names[3])
        return ast.EditTarget(
            span=self._span(meta),
            function=function,
            selector=selector,
            arg_index=arg_index,
            arg_name=arg_name,
        )

    def expr(self, meta, items):  # noqa: ANN001
        if len(items) == 1:
            return items[0]
        return ast.Binary(span=self._span(meta), op=str(items[1]), left=items[0], right=items[2])

    def sum(self, meta, items):  # noqa: ANN001
        return self._fold(meta, items)

    def product(self, meta, items):  # noqa: ANN001
        return self._fold(meta, items)

    def _fold(self, meta, items):  # noqa: ANN001
        node = items[0]
        index = 1
        while index < len(items):
            node = ast.Binary(
                span=self._span(meta),
                op=str(items[index]),
                left=node,
                right=items[index + 1],
            )
            index += 2
        return node

    def unary(self, meta, items):  # noqa: ANN001
        if len(items) == 1:
            return items[0]
        return ast.Unary(span=self._span(meta), op="-", operand=items[1])

    def postfix(self, meta, items):  # noqa: ANN001
        node = items[0]
        for trailer in items[1:]:
            node = trailer(node, self._span(meta))
        return node

    def trailer(self, meta, items):  # noqa: ANN001
        if items[0].type == "DOT":
            name = str(items[1])
            args = items[2] if len(items) > 2 else None

            def apply(receiver, span):  # noqa: ANN001
                return ast.MethodCall(span=span, receiver=receiver, name=name, args=args)

            return apply
        index_expr = items[1]

        def apply_index(receiver, span):  # noqa: ANN001
            return ast.Index(span=span, receiver=receiver, index=index_expr)

        return apply_index

    def primary(self, meta, items):  # noqa: ANN001
        first = items[0]
        if isinstance(first, Token) and first.type == "LPAR":
            return items[1]
        if isinstance(first, Token) and first.type == "DOT":
            return ast.ImplicitField(span=self._span(meta), name=str(items[1]))
        if isinstance(first, Token) and first.type == "INT":
            return ast.IntLit(span=self._token_span(first), value=int(str(first)))
        if isinstance(first, Token) and first.type == "STRING":
            span = self._token_span(first)
            return ast.StrLit(span=span, value=decode_json_string(str(first), span))
        if isinstance(first, Token) and first.type == "TRUE":
            return ast.BoolLit(span=self._token_span(first), value=True)
        if isinstance(first, Token) and first.type == "FALSE":
            return ast.BoolLit(span=self._token_span(first), value=False)
        if isinstance(first, Token) and first.type == "NAME":
            if len(items) > 1:
                return ast.Call(
                    span=self._span(meta),
                    callee=str(first),
                    args=items[1],
                    callee_kind="function",
                )
            return ast.Name(span=self._token_span(first), name=str(first))
        if isinstance(first, Token) and first.type == "TYPE":
            return ast.Call(
                span=self._span(meta),
                callee=str(first),
                args=items[1],
                callee_kind="record",
            )
        return first

    def list_lit(self, meta, items):  # noqa: ANN001
        elements = [item for item in items if not isinstance(item, Token)]
        return ast.ListLit(span=self._span(meta), elements=elements)

    def args(self, meta, items):  # noqa: ANN001
        return [item for item in items if isinstance(item, ast.Arg)]

    def arg(self, meta, items):  # noqa: ANN001
        if len(items) == 1:
            return ast.Arg(span=self._span(meta), value=items[0])
        return ast.Arg(span=self._span(meta), name=str(items[0]), value=items[2])

    def INT(self, token: Token) -> Token:
        return token

    def NAME(self, token: Token) -> Token:
        return token

    def TYPE(self, token: Token) -> Token:
        return token

    def STRING(self, token: Token) -> Token:
        return token
