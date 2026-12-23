# 010 — Candidate publication invariants

## Problem

An external audit of milestone 5A reproduced four publication defects. A stale candidate could overwrite a newer revision. A committed candidate still aliased the published graph. A candidate from one program could publish into another program with the same revision number. A transaction could publish a final semantic error and export it.

## Decision

Bind every candidate to the originating graph lineage and the exact base revision. Recheck both at publication time. Reject a stale or foreign candidate with `STALE_BASE` or `E16`. Do not rebase, merge, or retry against a newer revision.

Publish a copy of the candidate graph. Mark the candidate committed, failed, stale, or abandoned. A consumed candidate cannot edit or republish a confirmed revision.

After structural edits succeed, analyze the candidate and reject newly introduced semantic errors in modified entities and their dependents. Temporary inconsistencies inside a batch remain allowed if the final state is valid. An unrelated pre-existing error does not block a valid edit. Explicit holes remain draft state. Executable export rejects any remaining diagnostic, hole, or pending reference.

Source loading uses the same final validation. If a file edit leaves an invalid semantic state, later edits are not published and the last valid structural state is kept, with diagnostics. `run` does not execute that older state as a silent fallback.

These are in-memory publication rules. SQLite receipts, `BUSY`, and multi-process compare-and-swap remain milestone 5B.

## Alternatives considered

- Check the base only when the candidate is created: rejected; another commit can advance the revision first.
- Compare diagnostic counts: rejected; a repaired error and a new error can cancel out.
- Require whole-program `check` success for every edit: rejected; independent errors must not block unrelated valid edits.

## Consequences

Sibling candidates from the same base can prepare in parallel, but only one can publish. Decision 009 still describes the edit operations. Decision 011 adds confirmed-state identity, shared transaction boundaries, failed-publication rejection at `run`, and linear checkpoint recovery. `extend` and `remove` remain unimplemented.
