# 012 — Durable sessions and SQLite publication

## Problem

Milestone 5A confirmed in-memory publication: lineage, base revision, and exact `state_id`. It did not survive process restart, coordinate several processes, or remember operation receipts. Milestone 5B must add durable local sessions, undo, recovery, and the publication protocol of specification §14.2 without creating a second editing engine.

## Decision

Keep the semantic engine as the only authority for language meaning. SQLite stores session identity, confirmed revisions, receipts, and the current head. Portable `.eve` files still load and execute without SQLite, a network, or an LLM.

Persist each confirmed revision as an explicit JSON encoding of the semantic graph: declarations, bodies, holes, stable symbol identities, lineage, `state_id`, and revision-bound node identifiers. Do not use pickle, `eval`, or `exec`. Canonical source remains an export format. Reconstructing a session from consolidated text alone would lose holes, identities, and revision metadata. Reopening a session restores the stored graph and reanalyzes it. Ordinary reads and publications do not replay the historical edit stream.

A session created from source or from a file starts at revision 1. Surviving function, record, field, and hole identities from the loaded graph are kept. The session allocates its own confirmed `state_id` and restamps node selectors. File-backed sessions record the physical worktree root, normalized relative path, absolute path, and a content hash of the original bytes. Patch and export never write the original file. A later content change yields `SOURCE_CHANGED` and leaves the session draft intact.

Every durable mutation requires `session`, `base`, and `op`. Missing metadata is rejected before persistent state is touched. The receipt and head are read from one SQLite snapshot. Candidate preparation happens after that read transaction closes. Publication uses a short `BEGIN IMMEDIATE` transaction that rechecks session existence, the receipt, the expected base, and the registered source version. The head advances only with a conditional update that must change exactly one row. Revision, change metadata, and receipt commit together. Success is returned only after commit.

A confirmed operation retried with the same semantic request returns the original revision with `replay=true` and reports the current head separately. The same `op` with a different method, base, or content returns `OP_MISMATCH`. A missing receipt and a stale base return `STALE_BASE`. SQLite contention after a bounded wait returns `BUSY`. Discarded or unknown sessions return `SESSION_GONE` and the identity is not reused.

Undo is a normal mutation. It publishes a new revision whose program content is the previous confirmed graph, with surviving identities preserved and a new `state_id`. Revision numbers never decrease. Old bases and old selectors stay invalid even if the earlier text returns.

Storage version 1 is initialized explicitly. An incompatible version is rejected. There is no speculative migration framework.

## Alternatives considered

- Persist only canonical source and reload it: rejected; holes, identities, and session metadata would be lost.
- Replay the stored edit history on every open or patch: rejected; ordinary operations must not rescan the whole history.
- Hold the SQLite write lock during parse, analysis, or execution: rejected by §8.4 and §14.2.
- Share one mutable last-attempt candidate on the session: rejected; private drafts belong to the client that prepared them.
- Treat lineage plus revision as enough for durable publication: rejected; 5A already showed that exact `state_id` is required, and SQLite must preserve that check.

## Consequences

Decision 011 still describes in-memory confirmed-state identity. 5B adds durable coordination around that engine. Decision 013 records the later audit corrections for live node tables, export protection, and failed-publication diagnostics. Public `eve patch`, `eve export`, and `eve undo`, plus `extend`/`remove`, remain milestone 5C. CLI-facing parts of B01–B05 stay incomplete until those commands exist.

`core/load.py` still scans later module items at every structural checkpoint. With a fixed two-function program and only replacements, the measured suffix visits remain 1,225 / 4,950 / 19,900 for 50 / 100 / 200 edits. Session persistence avoids repeating that historical load on ordinary reopen, publish, replay, and undo. Total source-load cost is not unconditionally linear.
