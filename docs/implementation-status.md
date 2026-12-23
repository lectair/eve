# Implementation status

Current milestone: **4 complete**. Stopped before milestone 5 as requested.

Specification: `docs/eve-spec-v0.1.md`, Revision 5, 23 December 2026.

## Completed

- Milestones 1 and 2 remain in place: parser, resolver, `prepare`/`execute`, `eve run` / `eve check`.
- Semantic graph with stable function and hole identities.
- Sequential loading: declarations first as they appear, then `resolve` and `replace`.
- Explicit holes and their resolution.
- Unique `replace` of a return expression, call, or collection method.
- Consolidation of the current declarations.
- Snapshot cloning so an older prepared revision stays isolated.
- Static type inference, records, field access, lists, conditionals, loops, locals, and named arguments.
- Collection operations: `len`, `append`, `filter`, `map`, `sort`, `take`.
- `examples/forward.eve` runs and prints `24`.
- `examples/fibonacci.eve` runs and prints the length-10 sequence.
- `examples/ranking.eve` filters, sorts, and takes ranked users.
- Canonical `tests/test_forward.py` covers A01–A03.

## Partial

- A05 executable ranking is verified: stable order, ties, homonyms, and a limit of 20. The `begin`/`commit`/`rename` transaction from §4 remains milestone 5.
- A19 cases for an untyped empty list, invalid index, division by zero, and an exhausted step budget are covered. Broader acceptance packaging remains later.
- `replace` of call arguments is rejected until milestone 5.
- `insert`, `rename`, `extend`, `remove`, `begin`/`commit` are parsed and rejected with `E14`.

## Unimplemented

Milestones 5–7: transactions, sessions, CLI context/graph/patch, JSON-RPC, primer, remaining acceptance cases, benchmarks.

## Acceptance criteria

| ID | Status |
|---|---|
| A01 | Verified: 10 before replace, 24 after replace. |
| A02 | Verified: renamed program with 7 and 3 yields 10 and 21. |
| A03 | Verified: consolidated program prints 24 without a local database. |
| A04 | Not started: export CLI and byte-identical reload belong to later milestones. Consolidation itself exists. |
| A05 | Partial: executable ranking verified. Transactional rename and rollback remain milestone 5. |
| A06 | Not started: rename conflict rollback is milestone 5. |
| A07 | Not started: `insert` is milestone 5. |
| A08 | Verified: Fibonacci for −1, 0, 1, 2, and 10. |
| A09 | Not started: token-split loading is a later milestone. |
| A10 | Not started: automatic expression holes are later work. |
| A11 | Verified: independent hole does not block `run` of `main`; `check` still reports it. |
| A12–A18 | Not started. Snapshot isolation of the 10/24 revisions remains covered. |
| A19 | Partial: empty untyped list, invalid index, division by zero, and step-limit loop are diagnosed. |
| A20 | Not started. |
| B01–B09 | Not started. Typed host input is milestone 6. |

## Last successful tests

```text
python -m pytest tests -q
76 passed
```

```text
python -m unittest discover -s tests -p test_forward.py -v
OK
```

```text
eve run examples/forward.eve
24
```

```text
eve run examples/fibonacci.eve
[0, 1, 1, 2, 3, 5, 8, 13, 21, 34]
```

```text
eve run examples/ranking.eve
[{"id": 2, "name": "bea", "score": 9, "active": true}, {"id": 1, "name": "ada", "score": 5, "active": true}]
```

## Known limitations

- Inference is monomorphic and whole-program for the current revision. Incremental reuse is not implemented yet.
- A hole may leave types partial. Complete functions still require a unique inferred type or an annotation.
- `main(input:T)` remains milestone 6.
- No JSON-RPC, sessions, or context engine.
- Argument-level and record edits belong to later milestones.

## Decisions

- `docs/decisions/001-lexer-and-lark.md`
- `docs/decisions/002-execution-boundary.md`
- `docs/decisions/003-milestone-2-edit-rejection.md` (superseded by 004)
- `docs/decisions/004-graph-edits-and-snapshots.md`
- `docs/decisions/005-type-inference.md`

## Next action

Start milestone 5: transactions, `insert`, argument edits, ranking rename conflict, and session persistence.
