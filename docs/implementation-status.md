# Implementation status

Current milestone: **2 complete**. Stopped before milestone 3 as requested.

Specification: `docs/eve-spec-v0.1.md`, Revision 5, 23 December 2026.

## Completed

- Installable `src` package and `eve` CLI.
- UTF-8 lexer with spans, indentation, comments, CRLF, BOM skip, and dotted continuation.
- Lark grammar covering v0.1 declarations, expressions, holes, and edit operations.
- Explicit AST and recoverable top-level parsing.
- Symbol resolution with forward references, locals, and arity checks.
- `prepare` / `execute` boundary and dedicated interpreter for the milestone 2 subset: functions, parameters, locals, compact functions, integers, arithmetic, comparisons, returns, nested calls, recursion limits.
- `eve run` and `eve check` on portable files, without SQLite.
- `examples/calculate.eve` executes and prints `24`.

## Partial

- Parser accepts milestone 4 constructs (`if`, `while`, lists, records, methods), but execution reports `U01`.
- Holes are parsed and block reachable execution, but cannot be resolved yet.
- Edit operations are parsed and rejected with `E14` until the editing engine exists.
- Recovery keeps later valid top-level functions; automatic typed holes are not implemented.

## Unimplemented

Milestones 3–7: semantic graph identities, `resolve`/`replace`/`insert`/`rename`, type and effect inference, collections, transactions, sessions, CLI context/graph/patch, JSON-RPC, primer, acceptance suite A01–A20 and B01–B09, benchmarks.

## Acceptance criteria

| ID | Status |
|---|---|
| A01 | Pending milestone 3. `examples/forward.eve` parses; `run` currently fails with `E14`. |
| A02 | Pending milestone 3. |
| A03 | Verified on the consolidated program: `eve run examples/calculate.eve` prints `24`. Equivalent renamed programs are covered by tests. |
| A04–A20 | Not started. |
| B01–B09 | Not started. Research probe was read; it is not production code. |

## Last successful tests

```text
python -m pytest tests -q
30 passed
```

```text
eve run examples/calculate.eve
24
```

## Known limitations

- Structural editing is not applied. A file that still contains `resolve` or `replace` cannot run.
- Type inference is not implemented. Runtime checks reject mixed `Bool`/`Int` arithmetic.
- Named arguments, collections, and control flow are parsed only.
- `check` currently fails programs that use constructs marked `U01`.
- No JSON-RPC, sessions, or context engine.

## Decisions

- `docs/decisions/001-lexer-and-lark.md`
- `docs/decisions/002-execution-boundary.md`
- `docs/decisions/003-milestone-2-edit-rejection.md`

## Next action

Start milestone 3: introduce stable identities and a semantic graph, apply `resolve` and `replace` before preparation, and make `examples/forward.eve` return 10 then 24.
