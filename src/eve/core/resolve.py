from __future__ import annotations

from dataclasses import replace

from eve.ast import nodes as ast
from eve.core.graph import SemanticGraph
from eve.core.program import ResolvedFunction, ResolvedProgram
from eve.diagnostics.diagnostic import Diagnostic
from eve.parser.parser import parse_source
from eve.runtime.builtins import BUILTINS

IMPLEMENTED_OPS = {"+", "-", "*", "//", "%", "==", "!=", "<", "<=", ">", ">="}


def resolve_source(source: str, filename: str = "<memory>") -> ResolvedProgram:
    from eve.core.load import load_source

    return load_source(source, filename=filename)


def resolve_graph(
    graph: SemanticGraph,
    module: ast.Module,
    diagnostics: list[Diagnostic],
) -> ResolvedProgram:
    current = ast.Module(
        filename=module.filename,
        source=module.source,
        items=[entity.decl for entity in graph.functions.values()]
        + list(graph.records.values()),
        diagnostics=[],
    )
    program = resolve_module(current)
    program.diagnostics = _dedupe(list(diagnostics) + program.diagnostics)
    program.graph = graph
    program.revision = graph.revision
    program.records = graph.records
    pending: list[str] = []
    for name, resolved in program.functions.items():
        entity = graph.functions.get(name)
        if entity is not None:
            resolved.symbol_id = entity.symbol_id
        for callee in resolved.calls:
            if callee not in program.functions and callee not in pending:
                pending.append(callee)
        for diagnostic in program.diagnostics:
            if diagnostic.code == "E03" and diagnostic.target and diagnostic.target not in pending:
                if diagnostic.target not in program.functions:
                    pending.append(diagnostic.target)
        graph.edges = [edge for edge in graph.edges if edge.kind != "calls" or edge.source != resolved.symbol_id]
        if entity is not None:
            for callee in resolved.calls:
                target = graph.functions.get(callee)
                if target is not None:
                    graph.add_edge(entity.symbol_id, target.symbol_id, "calls")
    program.pending_references = tuple(pending)
    return program


def resolve_module(module: ast.Module) -> ResolvedProgram:
    diagnostics = list(module.diagnostics)
    functions: dict[str, ast.FunctionDef] = {}
    records: dict[str, ast.RecordDef] = {}

    for item in module.items:
        if isinstance(item, ast.ErrorRegion):
            diagnostics.append(
                Diagnostic(code="E01", message=item.message, span=item.span, incomplete=item.incomplete)
            )
            continue
        if isinstance(item, ast.FunctionDef):
            if item.name in functions:
                diagnostics.append(
                    Diagnostic(
                        code="E02",
                        message=f"duplicate function {item.name}",
                        span=item.span,
                        target=item.name,
                    )
                )
            else:
                functions[item.name] = item
            continue
        if isinstance(item, ast.RecordDef):
            if item.name in records:
                diagnostics.append(
                    Diagnostic(
                        code="E02",
                        message=f"duplicate record {item.name}",
                        span=item.span,
                        target=item.name,
                    )
                )
            else:
                records[item.name] = item
            continue
        if isinstance(item, (ast.Replace, ast.Insert, ast.Resolve, ast.Extend, ast.Remove, ast.Rename, ast.Batch)):
            diagnostics.append(
                Diagnostic(
                    code="E14",
                    message="structural edits must be applied by the loader before resolution",
                    span=item.span,
                    target=getattr(item, "name", None) or getattr(getattr(item, "target", None), "function", None),
                )
            )

    resolved: dict[str, ResolvedFunction] = {}
    for name, decl in functions.items():
        before = len(diagnostics)
        resolved[name] = _resolve_function(decl, functions, records, diagnostics)
        for index in range(before, len(diagnostics)):
            if diagnostics[index].owner is None:
                diagnostics[index] = replace(diagnostics[index], owner=name)

    return ResolvedProgram(
        module=module,
        functions=resolved,
        records=records,
        diagnostics=_dedupe(diagnostics),
    )


def _resolve_function(
    decl: ast.FunctionDef,
    functions: dict[str, ast.FunctionDef],
    records: dict[str, ast.RecordDef],
    diagnostics: list[Diagnostic],
) -> ResolvedFunction:
    params: list[str] = []
    for param in decl.params:
        if param.name in params:
            diagnostics.append(
                Diagnostic(
                    code="E02",
                    message=f"duplicate parameter {param.name}",
                    span=param.span,
                    target=f"{decl.name}.{param.name}",
                )
            )
        params.append(param.name)

    calls: list[str] = []
    unsupported: list[str] = []
    has_hole = False
    locals_defined: set[str] = set(params)

    for stmt in decl.body.statements:
        nested_hole, locals_defined, _returned = _resolve_stmt(
            stmt,
            decl,
            functions,
            records,
            locals_defined,
            calls,
            unsupported,
            diagnostics,
        )
        has_hole = nested_hole or has_hole

    return ResolvedFunction(
        name=decl.name,
        decl=decl,
        param_names=tuple(params),
        calls=tuple(calls),
        has_hole=has_hole,
        unsupported=tuple(unsupported),
    )


def _resolve_stmt(
    stmt: ast.Stmt,
    decl: ast.FunctionDef,
    functions: dict[str, ast.FunctionDef],
    records: dict[str, ast.RecordDef],
    locals_defined: set[str],
    calls: list[str],
    unsupported: list[str],
    diagnostics: list[Diagnostic],
) -> tuple[bool, set[str], bool]:
    if isinstance(stmt, ast.ErrorRegion):
        diagnostics.append(Diagnostic(code="E01", message=stmt.message, span=stmt.span))
        return False, locals_defined, False
    if isinstance(stmt, ast.Hole):
        return True, locals_defined, False
    if isinstance(stmt, ast.Return):
        _resolve_expr(stmt.value, decl, functions, records, locals_defined, calls, unsupported, diagnostics)
        return False, locals_defined, True
    if isinstance(stmt, ast.Assign):
        _resolve_expr(stmt.value, decl, functions, records, locals_defined, calls, unsupported, diagnostics)
        defined = set(locals_defined)
        defined.add(stmt.name)
        return False, defined, False
    if isinstance(stmt, ast.If):
        _resolve_expr(stmt.condition, decl, functions, records, locals_defined, calls, unsupported, diagnostics)
        then_hole, then_defined, then_returned = _resolve_block(
            stmt.then_block.statements, decl, functions, records, set(locals_defined), calls, unsupported, diagnostics
        )
        if stmt.else_block is None:
            else_hole, else_defined, else_returned = False, set(locals_defined), False
        else:
            else_hole, else_defined, else_returned = _resolve_block(
                stmt.else_block.statements, decl, functions, records, set(locals_defined), calls, unsupported, diagnostics
            )
        if then_returned and else_returned:
            after = set(locals_defined)
            returned = True
        elif then_returned:
            after = else_defined
            returned = False
        elif else_returned:
            after = then_defined
            returned = False
        else:
            after = then_defined & else_defined
            returned = False
        return then_hole or else_hole, after, returned
    if isinstance(stmt, ast.While):
        _resolve_expr(stmt.condition, decl, functions, records, locals_defined, calls, unsupported, diagnostics)
        nested_hole, _body_defined, _body_returned = _resolve_block(
            stmt.body.statements, decl, functions, records, set(locals_defined), calls, unsupported, diagnostics
        )
        return nested_hole, set(locals_defined), False
    if isinstance(stmt, ast.For):
        _resolve_expr(stmt.iterable, decl, functions, records, locals_defined, calls, unsupported, diagnostics)
        if stmt.name in locals_defined:
            diagnostics.append(
                Diagnostic(
                    code="E02",
                    message=f"loop variable {stmt.name} shadows an existing local",
                    span=stmt.span,
                    target=stmt.name,
                )
            )
        body_locals = set(locals_defined)
        body_locals.add(stmt.name)
        nested_hole, _body_defined, _body_returned = _resolve_block(
            stmt.body.statements, decl, functions, records, body_locals, calls, unsupported, diagnostics
        )
        return nested_hole, set(locals_defined), False
    diagnostics.append(
        Diagnostic(code="E01", message=f"unknown statement {stmt.kind}", span=stmt.span)
    )
    return False, locals_defined, False


def _resolve_block(
    statements: list[ast.Stmt],
    decl: ast.FunctionDef,
    functions: dict[str, ast.FunctionDef],
    records: dict[str, ast.RecordDef],
    locals_defined: set[str],
    calls: list[str],
    unsupported: list[str],
    diagnostics: list[Diagnostic],
) -> tuple[bool, set[str], bool]:
    has_hole = False
    defined = set(locals_defined)
    returned = False
    for stmt in statements:
        nested_hole, defined, stmt_returned = _resolve_stmt(
            stmt, decl, functions, records, defined, calls, unsupported, diagnostics
        )
        has_hole = nested_hole or has_hole
        if stmt_returned:
            returned = True
            break
    return has_hole, defined, returned


def _resolve_expr(
    expr: ast.Expr,
    decl: ast.FunctionDef,
    functions: dict[str, ast.FunctionDef],
    records: dict[str, ast.RecordDef],
    locals_defined: set[str],
    calls: list[str],
    unsupported: list[str],
    diagnostics: list[Diagnostic],
) -> None:
    if isinstance(expr, (ast.IntLit, ast.BoolLit, ast.StrLit)):
        return
    if isinstance(expr, ast.Name):
        if expr.name in locals_defined:
            expr.binding = "local"
            expr.resolved = expr.name
            return
        if expr.name in functions or expr.name in BUILTINS:
            diagnostics.append(
                Diagnostic(
                    code="E06",
                    message=f"function {expr.name} cannot be used as a value",
                    span=expr.span,
                    target=expr.name,
                )
            )
            return
        diagnostics.append(
            Diagnostic(
                code="E03",
                message=f"undefined name {expr.name}",
                span=expr.span,
                target=expr.name,
            )
        )
        return
    if isinstance(expr, ast.Unary):
        _resolve_expr(expr.operand, decl, functions, records, locals_defined, calls, unsupported, diagnostics)
        return
    if isinstance(expr, ast.Binary):
        if expr.op not in IMPLEMENTED_OPS:
            unsupported.append(expr.op)
        _resolve_expr(expr.left, decl, functions, records, locals_defined, calls, unsupported, diagnostics)
        _resolve_expr(expr.right, decl, functions, records, locals_defined, calls, unsupported, diagnostics)
        return
    if isinstance(expr, ast.Call):
        if expr.callee_kind == "record":
            if expr.callee not in records:
                diagnostics.append(
                    Diagnostic(
                        code="E03",
                        message=f"undefined record {expr.callee}",
                        span=expr.span,
                        target=expr.callee,
                    )
                )
        else:
            if expr.callee in functions:
                expr.resolved = expr.callee
                calls.append(expr.callee)
            elif expr.callee in BUILTINS:
                expr.callee_kind = "builtin"
                expr.resolved = expr.callee
            else:
                diagnostics.append(
                    Diagnostic(
                        code="E03",
                        message=f"undefined function {expr.callee}",
                        span=expr.span,
                        target=expr.callee,
                    )
                )
                calls.append(expr.callee)
        for arg in expr.args:
            _resolve_expr(arg.value, decl, functions, records, locals_defined, calls, unsupported, diagnostics)
        return
    if isinstance(expr, ast.ImplicitField):
        return
    if isinstance(expr, ast.ListLit):
        for element in expr.elements:
            _resolve_expr(element, decl, functions, records, locals_defined, calls, unsupported, diagnostics)
        return
    if isinstance(expr, ast.MethodCall):
        _resolve_expr(expr.receiver, decl, functions, records, locals_defined, calls, unsupported, diagnostics)
        if expr.args:
            for index, arg in enumerate(expr.args):
                if (
                    expr.name == "sort"
                    and index == 1
                    and isinstance(arg.value, ast.Name)
                    and arg.value.name in {"asc", "desc"}
                ):
                    continue
                _resolve_expr(arg.value, decl, functions, records, locals_defined, calls, unsupported, diagnostics)
        return
    if isinstance(expr, ast.Index):
        _resolve_expr(expr.receiver, decl, functions, records, locals_defined, calls, unsupported, diagnostics)
        _resolve_expr(expr.index, decl, functions, records, locals_defined, calls, unsupported, diagnostics)
        return
    diagnostics.append(
        Diagnostic(code="E01", message=f"unknown expression {expr.kind}", span=expr.span)
    )


def _dedupe(diagnostics: list[Diagnostic]) -> list[Diagnostic]:
    seen: set[tuple] = set()
    unique: list[Diagnostic] = []
    for diagnostic in diagnostics:
        key = (
            diagnostic.code,
            diagnostic.message,
            None if diagnostic.span is None else (diagnostic.span.start_offset, diagnostic.span.end_offset),
        )
        if key in seen:
            continue
        seen.add(key)
        unique.append(diagnostic)
    return unique
