# 011 — Confirmed-state identity and shared publication

## Problem

A second audit of milestone 5A found four remaining publication defects after decision 010. Divergent in-memory branches from one load shared a lineage and a revision number, so a candidate from one branch could publish onto the other. A failed edit whose type error lived in an unreachable function rolled back, then `run` executed the previous revision. Source loading validated only the final file state, while an isolated API edit validated each operation. Recovery after a persistent early failure reloaded every shorter prefix.

## Decision

Give every confirmed graph a `state_id` in addition to `lineage_id` and `revision`. Copies of the same confirmed state keep that identity. Each successful publication allocates a new `state_id`. A candidate binds lineage, base revision, and base `state_id`. Publication rechecks all three and rejects a mismatched exact base with `STALE_BASE`. Revision-bound node selectors include the confirmed `state_id`, so a sibling state with the same revision number cannot reuse them. Portable `.eve` text still stores none of these identifiers.

Use one publication engine for source loading, isolated API edits, and candidate commit. Isolated edits are implicit transactions. `begin`/`commit` remains one transaction and may repair a transient error before confirmation. Source loading registers declarations in order, applies each transaction structurally, then validates transactions after later declarations in the same file are known. That preserves forward references without treating the whole file as one semantic batch.

Mark a failed edit or transaction with `failed_publication`. `prepare` and `run` reject that result even when the restored graph is otherwise runnable. An independent invalid function in a program that never failed publication still uses reachable-only execution. The host may inspect or explicitly execute the previous valid revision.

Recover a failed source load from the last valid structural checkpoint, then register later declarations and skip later edits. Do not reload every shorter prefix. Validity is not assumed to be monotonic: validation walks checkpoints in order and stops at the first failure.

## Alternatives considered

- Identify a confirmed state by hashing the whole program: rejected; copies and coincidentally identical texts would collide or become expensive on every edit.
- Treat lineage plus revision as sufficient: rejected; two publications from the same base share both values.
- Require whole-program `check` success before `run`: rejected; independent local errors must still allow a valid entry.
- Validate every source edit immediately, before later declarations: rejected; a legitimate forward call would fail.
- Binary-search the longest valid prefix: rejected; an intermediate transaction can fail even when a later repair would make the final text valid.

## Consequences

Decision 010 still describes stale, foreign, consumed, and semantically invalid candidates. Decision 012 adds SQLite receipts, sessions, undo, and multi-process compare-and-swap. Per-transaction validation is required to keep isolated source edits equivalent to the API. A later measurement found that `_register_later_declarations` still scans later module items at every checkpoint, so total source-load cost is not unconditionally linear.
