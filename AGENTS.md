# eve engineering guide

eve is a programming language designed to maximize useful intelligence per token. The model writes forward, leaves decisions pending, and edits earlier code without repeating it. The host toolchain owns identities, revisions, inference, and execution.

Authoritative specification: `docs/eve-spec-v0.1.md`  
Expected revision: **v0.1 — Revision 6 — 23 December 2026**.

If that file is missing or not Revision 6, stop and report the blocker. Do not invent a replacement language.

## Non-negotiable constraints

- Keep Write, Core, and Read as distinct representations.
- Portable `.eve` files must execute without SQLite, an LLM, or network access.
- Structural edits operate on resolved entities, never on global string replacement.
- The interpreter consumes a validated snapshot. It does not reparse source, apply edits, write revisions, or call `eval`/`exec`.
- `eve check` validates the complete program without executing. `eve run` validates the reachable closure of the entry, then uses the dedicated interpreter. `eve build` is reserved.
- Do not implement native compilation, bytecode, LLVM, Cranelift, WebAssembly, or a JIT in v0.1.
- Do not add classes, inheritance, user methods, or interfaces unless the spec includes them.
- Python is the implementation language. eve semantics must not silently inherit Python coercion.

## Current session boundary

This repository currently implements **milestones 1–4, 4.5, 5A, and 5B**:

1. Lexer, grammar, parser, recoverable AST.
2. Symbol resolution, `prepare`/`execute`, interpreter, `eve run` / `eve check`.
3. Semantic graph, holes, `resolve`, `replace`, consolidation, and isolated snapshots.
4. Type inference, records, collections, conditionals, loops, Fibonacci, and executable ranking.
4.5. `for`/`in`, `min`/`max`/`abs`, `sum`/`any`/`all`, and reachable-only execution validation.
5A. In-memory `begin`/`commit`, `insert`, argument edits, semantic `rename`, revision-bound node selectors, core export, and publication invariants, including confirmed-state identity and shared transaction publication.
5B. Durable local sessions, SQLite persistence, receipts, undo, recovery, and multi-process publication.

Correctness fixes after 4.5, recorded in `docs/decisions/007-canonical-source-and-aggregate-budget.md`: canonical consolidation preserves precedence and JSON strings; inference does not reserve user identifiers; `sum`/`any`/`all` charge the step budget. Unpaired Unicode surrogates are rejected; see `docs/decisions/008-unpaired-surrogates.md`. Implicit element syntax is not part of the language; `docs/research/implicit-elements.md` is non-normative.

Publication architecture for 5A is recorded in `docs/decisions/011-confirmed-state-and-shared-publication.md`. Durable sessions and the §14.2 protocol are recorded in `docs/decisions/012-durable-sessions-and-sqlite-publication.md`. Do not start milestone 5C until that work is explicitly requested. Milestone 5C adds remaining schema edits and the public patch/export/undo CLI. Milestone 5 is not complete.

## Install and test

```sh
python -m pip install -e ".[dev]"
python -m pytest
eve check examples/calculate.eve
eve run examples/calculate.eve
eve run examples/forward.eve
eve run examples/fibonacci.eve
eve run examples/ranking.eve
eve run examples/streak.eve
```

`eve run` prints only the JSON value of `main` on stdout. Diagnostics go to stderr.

## Implementation conventions

- Source, comments, and technical docs are English. Preserve the Spanish specification as written.
- Package layout is `src/eve/`. Grammar lives in `src/eve/parser/eve.lark`.
- Lark parses a pre-tokenized stream. Indentation, spans, and recovery live in the dedicated lexer.
- Public execution boundary: `prepare(program, entry)` then `execute(executable, input, limits)`.
- Type inference runs on the resolved revision before `prepare`. `check` infers the whole program. `prepare` infers only the reachable closure. Do not re-infer inside `execute`.
- Tests use temporary directories. Do not hardcode acceptance examples in production code.
- Record significant interpretations in `docs/decisions/`.
- Keep `docs/implementation-status.md` truthful.
- Consolidation must emit reloadable source: restore §8.1 grouping and JSON string escapes. Do not store inference state in user-visible names.
- Structural edits copy the graph, apply resolved operations, and publish only after the candidate succeeds.
- Recheck candidate lineage, base revision, and confirmed state identity at publication. Publish a copy. Reject stale, foreign, consumed, or semantically invalid candidates.
- Isolated source edits and isolated API edits share the same implicit transaction boundary. A failed publication must not let `run` execute the previous revision as a substitute.
- Portable `.eve` execution must not initialize SQLite. Session mutations require `session`, `base`, and `op`. Read the receipt and head from one snapshot, prepare the candidate outside the write lock, then publish with `BEGIN IMMEDIATE`. Replay a confirmed `op`; never rebase a stale intention.
- Persist confirmed graphs as explicit JSON. Do not use pickle, `eval`, or `exec` for stored program data. Undo publishes a new revision and never reuses revision numbers or old selectors.
- `graph.nodes` holds only live stable identities and the current revision's AST selectors. Export must not overwrite the original source, its aliases, or the session database and sidecars. A failed publication keeps its diagnostics across restore, and executable export rejects that state.

## Resume after context loss

1. Read this file, `docs/implementation-status.md`, and `docs/architecture.md`.
2. Confirm the spec revision.
3. Run `python -m pytest`.
4. Continue from the next action recorded in the status document.
