# Implementation status

Current milestone: **5A complete**, including publication-invariant corrections and confirmed-state publication. Milestone 5 is not complete.

Specification: `docs/eve-spec-v0.1.md`, Revision 6, 23 December 2026.

## Completed

- Milestones 1 and 2 remain in place: parser, resolver, `prepare`/`execute`, `eve run` / `eve check`.
- Semantic graph with stable function, record, field, and hole identities.
- Sequential loading: declarations as they appear, then isolated edits and batches as implicit or explicit transactions.
- Explicit holes and their resolution, including holes nested in `for`.
- Unique `replace` of a return expression, call, collection method, positional argument, or named argument.
- `insert` before or after a unique defining assignment, including nested scopes.
- Semantic `rename` of record fields and their resolved references.
- Atomic `begin`/`commit` batches and implicit transactions for isolated edits.
- Revision-bound node selectors for ambiguous edit targets, also bound to the confirmed state identity.
- Consolidation and core `export_program`: precedence, JSON strings, reload, and a second canonical pass.
- Snapshot cloning so an older prepared revision stays isolated.
- Static type inference, records, field access, lists, conditionals, `while`, `for`, locals, and named arguments.
- Collection operations: `len`, `append`, `filter`, `map`, `sort`, `take`, `sum`, `any`, `all`.
- Scalar builtins: `min`, `max`, `abs`.
- `check` validates the whole program. `run` validates the reachable closure and can execute `main` when an independent function is invalid.
- `examples/forward.eve` runs and prints `24`.
- `examples/fibonacci.eve` runs and prints the length-10 sequence.
- `examples/ranking.eve` filters, sorts, and takes ranked users.
- `examples/streak.eve` computes the longest streak of values `>= 3`.
- Canonical `tests/test_forward.py` covers A01–A03.
- User identifiers such as `__return__` are ordinary locals and parameters.
- `sum`, `any`, and `all` charge one step per examined element and keep short-circuiting.
- Unpaired Unicode surrogates in strings are rejected before execution or export.
- Candidate publication rechecks lineage, base revision, and confirmed `state_id`, copies the published graph, and rejects stale, foreign, consumed, or semantically invalid candidates.
- Isolated source edits and isolated API edits share implicit transaction boundaries. Explicit `begin`/`commit` can still repair a transient error.
- A failed edit keeps the previous valid graph for inspection, marks `failed_publication`, and does not let `run` execute that older revision as a substitute.
- Source recovery validates transaction checkpoints in order and does not reload every shorter prefix.
- Executable export rejects semantically invalid programs.

## Partial

- A04 core export, reload, and byte-identical second export are verified. `eve export` remains a later CLI command.
- A05 ranking transaction, homonyms, ties, and limit 20 are verified in the core API.
- A19 cases for an untyped empty list, invalid index, division by zero, and an exhausted step budget are covered. Broader acceptance packaging remains later.

## Unimplemented

Milestone 5B: SQLite persistence, sessions, undo, receipts, and multi-process publication.

Milestone 5C: `extend`, `remove`, public `eve patch` / `eve export` / `eve undo`, and session recovery after restart.

Milestones 6–7: CLI context/graph, JSON-RPC, primer, remaining acceptance cases, benchmarks.

Implicit element syntax is **not** implemented. See the non-normative note `docs/research/implicit-elements.md`.

## Acceptance criteria

| ID | Status |
|---|---|
| A01 | Verified: 10 before replace, 24 after replace. |
| A02 | Verified: renamed program with 7 and 3 yields 10 and 21. |
| A03 | Verified: consolidated program prints 24 without a local database. |
| A04 | Partial: core export, reload in another folder, and repeated export are byte-identical. CLI export remains later. |
| A05 | Verified: ranking transaction, stable ties, homonym field, and limit 20. |
| A06 | Verified: rename collision rolls back the whole transaction. |
| A07 | Verified: insert in normalize, limit 1 keeps 9, ambiguous take is rejected. |
| A08 | Verified: Fibonacci for −1, 0, 1, 2, and 10. |
| A09 | Not started: token-split loading is a later milestone. |
| A10 | Not started: automatic expression holes are later work. |
| A11 | Verified: independent hole does not block `run` of `main`; `check` still reports it. |
| A12–A18 | Not started, except snapshot isolation of older prepared revisions. |
| A19 | Partial: empty untyped list, invalid index, division by zero, and step-limit loop are diagnosed. |
| A20 | Not started. |
| A21 | Verified: `for` over lists, including empty, nested, and internal `return`. |
| A22 | Verified: `min`, `max`, `abs` on `Int`; `Bool` and bad arity rejected. |
| A23 | Verified: `sum`, `any`, `all`, empty contextual lists, and filter/map chaining. |
| A24 | Verified: independent type error fails `check` and does not block `run` of `main`. |
| A25 | Verified: independent incompatible caller fails `check`; `run` of `main` returns 6. |
| A26 | Verified: hole inside `for` can be resolved. |
| A27 | Verified: unique replace inside `for`; two matches rejected. |
| A28 | Verified: reassigning the source list does not change the captured iteration. |
| B01–B09 | Not started. Persistence and typed host input belong to later milestones. |

## Last successful tests

```text
python -m pytest tests -q
187 passed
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

```text
eve run examples/streak.eve
3
```

## Known limitations

- Inference is monomorphic. `check` uses one signature per function for the whole program. `run` recomputes signatures for the reachable closure only.
- Incremental inference reuse is not implemented yet. 5A reanalyzes after publication.
- A hole may leave types partial. Complete functions still require a unique inferred type or an annotation.
- Nested method calls currently share the parser span of the whole chain. Ambiguous selectors still distinguish candidates by revision-bound node identity.
- `extend` and `remove` remain parsed and rejected with `E14`.
- `main(input:T)` remains milestone 6.
- No JSON-RPC, sessions, SQLite, or CLI patch/export.
- `break`, `continue`, `range`, and extra collection methods are not part of v0.1.
- `take`, `append`, and `len` do not charge one step per copied or counted element. Aggregations `sum`, `any`, and `all` do.
- Implicit element expressions such as `it` are not part of Revision 6.
- Commit of a batch does not require the whole program to type-check. Independent local errors remain `check` diagnostics.
- Publication validation is in-memory. SQLite receipts, `BUSY`, and multi-process compare-and-swap remain milestone 5B.
- Successful source loads now validate each implicit transaction, so a long edit history costs more than a single final analysis. Recovery work is linear in the number of edits.
- `extend` and `remove` remain outstanding specification work.

## Decisions

- `docs/decisions/001-lexer-and-lark.md`
- `docs/decisions/002-execution-boundary.md`
- `docs/decisions/003-milestone-2-edit-rejection.md` (superseded by 004)
- `docs/decisions/004-graph-edits-and-snapshots.md`
- `docs/decisions/005-type-inference.md`
- `docs/decisions/006-milestone-4-5.md`
- `docs/decisions/007-canonical-source-and-aggregate-budget.md`
- `docs/decisions/008-unpaired-surrogates.md`
- `docs/decisions/009-milestone-5a-transactions.md`
- `docs/decisions/010-publication-invariants.md`
- `docs/decisions/011-confirmed-state-and-shared-publication.md`

Do not reopen 007 without a new failing reload, identifier, or budget case. Do not treat `docs/research/implicit-elements.md` as specification.

## Next action

Start milestone 5B only when requested: SQLite persistence, sessions, undo, receipts, and recovery of a published revision without duplicating operations.
