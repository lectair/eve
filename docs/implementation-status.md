# Implementation status

Current milestone: **3 complete**. Stopped before milestone 4 as requested.

Specification: `docs/eve-spec-v0.1.md`, Revision 5, 23 December 2026.

## Completed

- Milestones 1 and 2 remain in place: parser, resolver, `prepare`/`execute`, `eve run` / `eve check`.
- Semantic graph with stable function and hole identities.
- Sequential loading: declarations first as they appear, then `resolve` and `replace`.
- Explicit holes and their resolution.
- Unique `replace` of a return expression or call.
- Consolidation of the current declarations.
- Snapshot cloning so an older prepared revision stays isolated.
- `examples/forward.eve` runs and prints `24`.
- Canonical `tests/test_forward.py` covers A01–A03.

## Partial

- Parser accepts milestone 4 constructs (`if`, `while`, lists, records, methods), but execution reports `U01`.
- `replace` of call arguments is rejected until milestone 5.
- `insert`, `rename`, `extend`, `remove`, `begin`/`commit` are parsed and rejected with `E14`.

## Unimplemented

Milestones 4–7: type and effect inference, collections, transactions, sessions, CLI context/graph/patch, JSON-RPC, primer, remaining acceptance cases, benchmarks.

## Acceptance criteria

| ID | Status |
|---|---|
| A01 | Verified: 10 before replace, 24 after replace. |
| A02 | Verified: renamed program with 7 and 3 yields 10 and 21. |
| A03 | Verified: consolidated program prints 24 without a local database. |
| A04–A20 | Not started, except snapshot isolation of the 10/24 revisions, which is covered by tests. |
| B01–B09 | Not started. |

## Last successful tests

```text
python -m pytest tests -q
47 passed
```

```text
python -m unittest discover -s tests -p test_forward.py -v
OK
```

```text
eve run examples/forward.eve
24
```

## Known limitations

- Type inference is not implemented. Runtime checks reject mixed `Bool`/`Int` arithmetic.
- Named arguments, collections, and control flow are parsed only.
- No JSON-RPC, sessions, or context engine.
- Argument-level and record edits belong to later milestones.

## Decisions

- `docs/decisions/001-lexer-and-lark.md`
- `docs/decisions/002-execution-boundary.md`
- `docs/decisions/003-milestone-2-edit-rejection.md` (superseded by 004)
- `docs/decisions/004-graph-edits-and-snapshots.md`

## Next action

Start milestone 4: type inference, records, collections, conditionals, loops, and the Fibonacci/ranking examples.
