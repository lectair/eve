# 013 — 5B audit corrections: live nodes, export protection, failed publication

## Problem

An independent audit of milestone 5B confirmed publication, replay, restart, and undo, then reproduced three defects. Repeated replacements accumulated obsolete revision-bound function nodes in `graph.nodes`, so a constant program grew in SQLite without structural change. Session export compared only resolved path strings, so it could overwrite the active database or a hard-link alias of the original source. A failed source load kept `failed_publication` after persistence, but dropped the rejected-operation diagnostics; export then emitted the rolled-back program.

## Decision

Rebuild `graph.nodes` on every stamp from two live sets only: surviving stable symbol identities (`function`, `record`, `field`, `hole`) and the current AST nodes of the stamped revision. Do not keep function, record, or field entries merely because their kind once needed to survive restamping. Stable identities remain in `graph.symbols`, `record_ids`, `field_ids`, and hole tables. Historical revision rows stay immutable. Restoring an older bloated snapshot reanalyzes and drops obsolete live-table entries without rewriting the stored JSON.

Protect export destinations by file identity, not only by resolved path equality. Reject the original source, existing aliases of that source, the active SQLite database, and the database WAL, SHM, and journal sidecar paths. Write a temporary file in the destination directory and replace the destination only after that write succeeds. Do not truncate a protected or ordinary destination in place.

Persist the diagnostics of a failed publication together with the rolled-back graph. On restore, regenerate diagnostics that belong to the confirmed graph, then merge the stored failure diagnostics without duplication. Executable export rejects `failed_publication` even if a diagnostic list is empty. Independently identified historical revisions remain readable. Unrelated pre-existing errors still use reachable-only execution.

Discard is a session mutation and now requires `session`, `base`, and `op`. A replay of a confirmed operation after discard returns `SESSION_GONE`. Graph serialization for publication happens before `BEGIN IMMEDIATE`, so the write lock is not held during JSON encoding.

## Alternatives considered

- Copy the experimental runtime patch that only dropped obsolete function entries: rejected; the live node table needs a single ownership rule for every node category.
- Compact or rewrite historical snapshots: rejected; full revision snapshots remain acceptable, and restore already rebuilds a live table.
- Keep export checks as resolved-path equality: rejected; hard links and sidecar files share identity or protection without sharing that string.
- Reconstruct failed-publication diagnostics from the rolled-back graph: rejected; those diagnostics belong to the rejected operation, not to the restored valid graph.

## Consequences

Decision 012 still describes durable sessions and the §14.2 protocol. The quadratic suffix scan in `core/load.py` remains separate technical debt. Milestone 5C is still unstarted.
