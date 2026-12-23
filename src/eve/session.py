from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from eve import LANGUAGE_VERSION
from eve.core.consolidate import ConsolidateError, export_program
from eve.core.load import load_source
from eve.core.program import ResolvedProgram
from eve.diagnostics.diagnostic import Diagnostic
from eve.operations.publish import publish_structural, stale_base_diagnostic
from eve.operations.transaction import (
    Candidate,
    apply_candidate_text,
    begin_candidate,
    commit_candidate,
)
from eve.store.codec import CodecError
from eve.store.restore import adopt_session_graph, persist_program, restore_program, snapshot_loaded_program
from eve.store.sqlite import (
    STORAGE_VERSION,
    StoreError,
    connect,
    initialize_store,
    is_busy_error,
    require_compatible,
)

WRITE_ATTEMPTS = 8
WRITE_RETRY_SLEEP_S = 0.02


class LostResponse(Exception):
    """Test hook: publication committed, but the caller never received the result."""


@dataclass
class PublicationHooks:
    after_snapshot: Callable[[], None] | None = None
    after_prepare: Callable[[], None] | None = None
    before_write: Callable[[], None] | None = None
    before_commit: Callable[[], None] | None = None
    after_commit: Callable[[], None] | None = None


@dataclass
class SessionInfo:
    session_id: str
    revision: int
    state_id: str
    lineage_id: str
    language_version: str
    storage_version: int
    source_kind: str
    source_path: str | None = None
    source_root: str | None = None
    source_relpath: str | None = None
    source_version: str | None = None
    filename: str = "<memory>"
    load_failed: bool = False


@dataclass
class RevisionInfo:
    session_id: str
    revision: int
    parent_revision: int | None
    state_id: str
    parent_state_id: str | None
    lineage_id: str
    language_version: str
    change: dict[str, Any]
    failed_publication: bool = False


@dataclass
class MutationResult:
    ok: bool
    revision: int | None = None
    head: int | None = None
    replay: bool = False
    result: dict[str, Any] = field(default_factory=dict)
    diagnostics: list[Diagnostic] = field(default_factory=list)
    state_id: str = ""

    def diagnostic_codes(self) -> list[str]:
        return [item.code for item in self.diagnostics]


@dataclass
class _Snapshot:
    session: sqlite3.Row | None
    receipt: sqlite3.Row | None
    discarded: bool
    head_revision: int | None
    head_state_id: str | None


class SessionStore:
    def __init__(self, path: str | Path, hooks: PublicationHooks | None = None) -> None:
        self.path = initialize_store(path)
        self.hooks = hooks or PublicationHooks()

    def create_from_source(
        self,
        source: str,
        filename: str = "<memory>",
        session_id: str | None = None,
    ) -> SessionInfo:
        program = load_source(source, filename=filename)
        return self._create_session(
            program,
            source=source,
            filename=filename,
            session_id=session_id,
            source_kind="source",
        )

    def create_from_file(
        self,
        path: str | Path,
        root: str | Path | None = None,
        session_id: str | None = None,
    ) -> SessionInfo:
        origin = identify_file(path, root)
        program = load_source(origin["source"], filename=origin["source_path"])
        return self._create_session(
            program,
            source=origin["source"],
            filename=origin["source_path"],
            session_id=session_id,
            source_kind="file",
            origin=origin,
        )

    def open_session(self, session_id: str) -> SessionInfo:
        if not session_id:
            raise StoreError("INVALID_REQUEST", "session identity is required")
        conn = connect(self.path)
        try:
            require_compatible(conn)
            row = _session_row(conn, session_id)
            if row is None or int(row["discarded"]) or _is_discarded(conn, session_id):
                raise StoreError("SESSION_GONE", f"session {session_id} is not available")
            return _session_info(row)
        finally:
            conn.close()

    def current_revision(self, session_id: str) -> RevisionInfo:
        info = self.open_session(session_id)
        return self.revision_info(session_id, info.revision)

    def revision_info(self, session_id: str, revision: int) -> RevisionInfo:
        conn = connect(self.path)
        try:
            require_compatible(conn)
            self._require_live_session(conn, session_id)
            row = conn.execute(
                "SELECT * FROM revisions WHERE session_id = ? AND revision = ?",
                (session_id, revision),
            ).fetchone()
            if row is None:
                raise StoreError("E16", f"revision {revision} is not available")
            return _revision_info(row)
        finally:
            conn.close()

    def history(self, session_id: str) -> list[RevisionInfo]:
        conn = connect(self.path)
        try:
            require_compatible(conn)
            self._require_live_session(conn, session_id)
            rows = conn.execute(
                "SELECT * FROM revisions WHERE session_id = ? ORDER BY revision",
                (session_id,),
            ).fetchall()
            return [_revision_info(row) for row in rows]
        finally:
            conn.close()

    def program(self, session_id: str, revision: int | None = None) -> ResolvedProgram:
        conn = connect(self.path)
        try:
            require_compatible(conn)
            session = self._require_live_session(conn, session_id)
            target = int(session["head_revision"] if revision is None else revision)
            row = conn.execute(
                "SELECT * FROM revisions WHERE session_id = ? AND revision = ?",
                (session_id, target),
            ).fetchone()
            if row is None:
                raise StoreError("E16", f"revision {target} is not available")
            return restore_program(
                row["graph_json"],
                row["diagnostics_json"],
                session["filename"],
                session["original_source"] or "",
                failed_publication=bool(row["failed_publication"]),
            )
        except CodecError as exc:
            raise StoreError("STORAGE_VERSION", str(exc)) from exc
        finally:
            conn.close()

    def prepare_candidate(self, session_id: str, base: int) -> tuple[ResolvedProgram, Candidate]:
        program = self.program(session_id, revision=base)
        candidate = begin_candidate(program, base=base)
        return program, candidate

    def publish_patch(
        self,
        session_id: str | None,
        base: int | None,
        op: str | None,
        text: str | None,
    ) -> MutationResult:
        request = {"method": "patch", "base": base, "text": text}
        return self._mutate(session_id, base, op, request, prepare=self._prepare_patch)

    def undo(self, session_id: str | None, base: int | None, op: str | None) -> MutationResult:
        request = {"method": "undo", "base": base}
        return self._mutate(session_id, base, op, request, prepare=self._prepare_undo)

    def export_source(self, session_id: str, revision: int | None = None) -> str:
        program = self.program(session_id, revision=revision)
        try:
            return export_program(program)
        except ConsolidateError as exc:
            raise StoreError("E16", exc.message) from exc

    def export_to(self, session_id: str, destination: str | Path, revision: int | None = None) -> Path:
        info = self.open_session(session_id)
        dest = Path(destination)
        protected = protected_export_destinations(self.path, info.source_path)
        conflict = protected_destination(dest, protected)
        if conflict is not None:
            raise StoreError("E16", f"export must not overwrite protected path {conflict}")
        text = self.export_source(session_id, revision=revision)
        write_export_atomically(dest, text)
        return dest

    def source_changed(self, session_id: str) -> bool:
        info = self.open_session(session_id)
        if info.source_kind != "file" or info.source_path is None or info.source_version is None:
            return False
        return current_source_version(info.source_path) != info.source_version

    def discard_session(
        self,
        session_id: str | None,
        base: int | None = None,
        op: str | None = None,
    ) -> MutationResult:
        invalid = _validate_mutation(session_id, base, op, {"method": "discard"})
        if invalid is not None:
            return invalid
        assert session_id is not None and base is not None
        conn = connect(self.path)
        try:
            require_compatible(conn)
            busy = _begin_immediate(conn)
            if busy is not None:
                return busy
            try:
                row = _session_row(conn, session_id)
                if row is None or int(row["discarded"]) or _is_discarded(conn, session_id):
                    conn.execute("ROLLBACK")
                    return _conflict("SESSION_GONE", f"session {session_id} is not available")
                if int(row["head_revision"]) != base:
                    conn.execute("ROLLBACK")
                    return _stale(int(row["head_revision"]), base, str(row["head_state_id"]))
                conn.execute("UPDATE sessions SET discarded = 1 WHERE session_id = ?", (session_id,))
                conn.execute(
                    "INSERT OR IGNORE INTO discarded_sessions(session_id) VALUES (?)",
                    (session_id,),
                )
                conn.execute("COMMIT")
            except Exception:
                _safe_rollback(conn)
                raise
            return MutationResult(ok=True, revision=int(row["head_revision"]), head=int(row["head_revision"]))
        finally:
            conn.close()

    def _create_session(
        self,
        program: ResolvedProgram,
        source: str,
        filename: str,
        session_id: str | None,
        source_kind: str,
        origin: dict[str, str] | None = None,
    ) -> SessionInfo:
        graph, parse_diagnostics, load_failed = snapshot_loaded_program(program)
        adopted = adopt_session_graph(graph)
        graph_json, diagnostics_json = persist_program_graph(adopted, parse_diagnostics)
        restored = restore_program(
            graph_json,
            diagnostics_json,
            filename,
            source,
            failed_publication=load_failed,
        )
        identity = session_id or uuid4().hex
        graph_json, diagnostics_json = persist_program(restored)
        change = {"method": "open", "changed": sorted(restored.functions)}
        conn = connect(self.path)
        try:
            require_compatible(conn)
            busy = _begin_immediate(conn)
            if busy is not None:
                raise StoreError("BUSY", "session store is busy")
            try:
                if _session_row(conn, identity) is not None or _is_discarded(conn, identity):
                    conn.execute("ROLLBACK")
                    raise StoreError("E16", f"session identity {identity} cannot be reused")
                conn.execute(
                    """
                    INSERT INTO sessions(
                        session_id, lineage_id, head_revision, head_state_id, language_version,
                        storage_version, source_kind, source_path, source_root, source_relpath,
                        source_version, original_source, filename, discarded, load_failed
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                    """,
                    (
                        identity,
                        restored.graph.lineage_id if restored.graph is not None else adopted.lineage_id,
                        restored.revision,
                        restored.graph.state_id if restored.graph is not None else adopted.state_id,
                        LANGUAGE_VERSION,
                        STORAGE_VERSION,
                        source_kind,
                        None if origin is None else origin["source_path"],
                        None if origin is None else origin["source_root"],
                        None if origin is None else origin["source_relpath"],
                        None if origin is None else origin["source_version"],
                        source,
                        filename,
                        1 if load_failed else 0,
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO revisions(
                        session_id, revision, parent_revision, state_id, parent_state_id, lineage_id,
                        language_version, graph_json, diagnostics_json, failed_publication, change_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        identity,
                        restored.revision,
                        restored.graph.parent if restored.graph is not None else None,
                        restored.graph.state_id if restored.graph is not None else adopted.state_id,
                        restored.graph.parent_state_id if restored.graph is not None else None,
                        restored.graph.lineage_id if restored.graph is not None else adopted.lineage_id,
                        LANGUAGE_VERSION,
                        graph_json,
                        diagnostics_json,
                        1 if load_failed else 0,
                        json.dumps(change, ensure_ascii=False, separators=(",", ":"), sort_keys=True),
                    ),
                )
                conn.execute("COMMIT")
            except Exception:
                _safe_rollback(conn)
                raise
            row = _session_row(conn, identity)
            assert row is not None
            return _session_info(row)
        finally:
            conn.close()

    def _mutate(
        self,
        session_id: str | None,
        base: int | None,
        op: str | None,
        request: dict[str, Any],
        prepare: Callable[[sqlite3.Row, dict[str, Any]], tuple[ResolvedProgram | None, list[Diagnostic], dict[str, Any]]],
    ) -> MutationResult:
        invalid = _validate_mutation(session_id, base, op, request)
        if invalid is not None:
            return invalid
        assert session_id is not None and base is not None and op is not None
        fingerprint = request_fingerprint(request)

        snapshot = self._read_snapshot(session_id, op)
        if isinstance(snapshot, MutationResult):
            return snapshot
        replayed = _receipt_outcome(snapshot, fingerprint, current_head=snapshot.head_revision)
        if replayed is not None:
            return replayed
        gone = _missing_session(snapshot, session_id)
        if gone is not None:
            return gone
        if snapshot.head_revision != base:
            return _stale(snapshot.head_revision, base, snapshot.head_state_id)
        source_conflict = self._source_conflict(snapshot.session)
        if source_conflict is not None:
            return source_conflict

        if self.hooks.after_snapshot is not None:
            self.hooks.after_snapshot()

        assert snapshot.session is not None
        prepared, diagnostics, change = prepare(snapshot.session, request)
        if prepared is None:
            return MutationResult(
                ok=False,
                revision=snapshot.head_revision,
                head=snapshot.head_revision,
                diagnostics=diagnostics,
            )
        if self.hooks.after_prepare is not None:
            self.hooks.after_prepare()
        if self.hooks.before_write is not None:
            self.hooks.before_write()

        return self._publish_prepared(
            session_id=session_id,
            base=base,
            op=op,
            fingerprint=fingerprint,
            method=str(request["method"]),
            prepared=prepared,
            change=change,
            expected_source=None if snapshot.session is None else snapshot.session["source_version"],
        )

    def _prepare_patch(
        self,
        session: sqlite3.Row,
        request: dict[str, Any],
    ) -> tuple[ResolvedProgram | None, list[Diagnostic], dict[str, Any]]:
        text = request.get("text")
        if not isinstance(text, str):
            return None, [_diag("INVALID_REQUEST", "patch text is required")], {}
        base_row = self._revision_payload(session["session_id"], int(request["base"]))
        program = restore_program(
            base_row["graph_json"],
            base_row["diagnostics_json"],
            session["filename"],
            session["original_source"] or "",
            failed_publication=bool(base_row["failed_publication"]),
        )
        if program.failed_publication:
            return None, list(program.diagnostics) or [_diag("E16", "session base is not a confirmed publication")], {}
        candidate = begin_candidate(program, base=int(request["base"]))
        apply_diagnostics = apply_candidate_text(candidate, text)
        if apply_diagnostics:
            return None, apply_diagnostics, {}
        confirmed, conflicts = commit_candidate(program, candidate)
        if conflicts:
            return None, conflicts, {}
        change = {
            "method": "patch",
            "changed": sorted(candidate.touched_functions | candidate.touched_records),
            "text": text,
        }
        return confirmed, [], change

    def _prepare_undo(
        self,
        session: sqlite3.Row,
        request: dict[str, Any],
    ) -> tuple[ResolvedProgram | None, list[Diagnostic], dict[str, Any]]:
        base = int(request["base"])
        current_row = self._revision_payload(session["session_id"], base)
        parent = current_row["parent_revision"]
        if parent is None:
            return None, [_diag("E16", "undo requires a previous confirmed revision")], {}
        previous_row = self._revision_payload(session["session_id"], int(parent))
        previous = restore_program(
            previous_row["graph_json"],
            previous_row["diagnostics_json"],
            session["filename"],
            session["original_source"] or "",
            failed_publication=bool(previous_row["failed_publication"]),
        )
        current = restore_program(
            current_row["graph_json"],
            current_row["diagnostics_json"],
            session["filename"],
            session["original_source"] or "",
            failed_publication=bool(current_row["failed_publication"]),
        )
        if previous.graph is None or current.graph is None:
            return None, [_diag("E16", "undo could not restore the previous revision")], {}
        restored = previous.graph.copy()
        restored.revision = current.graph.revision
        restored.state_id = current.graph.state_id
        restored.parent = current.graph.parent
        restored.parent_state_id = current.graph.parent_state_id
        publish_structural(restored)
        previous_diagnostics = previous_row["diagnostics_json"]
        confirmed = restore_program(
            persist_program_graph(restored, [])[0],
            previous_diagnostics,
            session["filename"],
            session["original_source"] or "",
            failed_publication=bool(previous_row["failed_publication"]),
        )
        change = {
            "method": "undo",
            "changed": sorted(set(previous.functions) | set(current.functions)),
            "restored_revision": int(parent),
        }
        return confirmed, [], change

    def _publish_prepared(
        self,
        session_id: str,
        base: int,
        op: str,
        fingerprint: str,
        method: str,
        prepared: ResolvedProgram,
        change: dict[str, Any],
        expected_source: str | None,
    ) -> MutationResult:
        if prepared.graph is None:
            return MutationResult(
                ok=False,
                diagnostics=[_diag("E16", "prepared revision has no semantic graph")],
            )
        graph_json, diagnostics_json = persist_program(prepared)
        new_revision = int(prepared.revision or 0)
        last_busy: MutationResult | None = None
        for attempt in range(WRITE_ATTEMPTS):
            conn = connect(self.path)
            try:
                require_compatible(conn)
                busy = _begin_immediate(conn)
                if busy is not None:
                    last_busy = busy
                    time.sleep(WRITE_RETRY_SLEEP_S)
                    continue
                try:
                    snapshot = _snapshot_from_connection(conn, session_id, op)
                    replayed = _receipt_outcome(snapshot, fingerprint, current_head=snapshot.head_revision)
                    if replayed is not None:
                        conn.execute("ROLLBACK")
                        return replayed
                    gone = _missing_session(snapshot, session_id)
                    if gone is not None:
                        conn.execute("ROLLBACK")
                        return gone
                    if snapshot.head_revision != base:
                        conn.execute("ROLLBACK")
                        return _stale(snapshot.head_revision, base, snapshot.head_state_id)
                    session = snapshot.session
                    assert session is not None
                    if session["source_kind"] == "file":
                        live_version = current_source_version(session["source_path"])
                        if live_version != session["source_version"] or (
                            expected_source is not None and live_version != expected_source
                        ):
                            conn.execute("ROLLBACK")
                            return _conflict(
                                "SOURCE_CHANGED",
                                "original source changed; reload or reconcile before publishing",
                                revision=snapshot.head_revision,
                            )
                    if prepared.graph.lineage_id != session["lineage_id"]:
                        conn.execute("ROLLBACK")
                        return MutationResult(
                            ok=False,
                            revision=snapshot.head_revision,
                            head=snapshot.head_revision,
                            diagnostics=[_diag("E16", "candidate belongs to a different program lineage")],
                        )
                    if new_revision != base + 1:
                        conn.execute("ROLLBACK")
                        return MutationResult(
                            ok=False,
                            revision=snapshot.head_revision,
                            head=snapshot.head_revision,
                            diagnostics=[_diag("E16", "prepared revision is not the successor of the base")],
                        )
                    conn.execute(
                        """
                        INSERT INTO revisions(
                            session_id, revision, parent_revision, state_id, parent_state_id, lineage_id,
                            language_version, graph_json, diagnostics_json, failed_publication, change_json
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                        """,
                        (
                            session_id,
                            new_revision,
                            base,
                            prepared.graph.state_id,
                            prepared.graph.parent_state_id,
                            prepared.graph.lineage_id,
                            LANGUAGE_VERSION,
                            graph_json,
                            diagnostics_json,
                            json.dumps(change, ensure_ascii=False, separators=(",", ":"), sort_keys=True),
                        ),
                    )
                    updated = conn.execute(
                        """
                        UPDATE sessions
                        SET head_revision = ?, head_state_id = ?, load_failed = 0
                        WHERE session_id = ? AND head_revision = ? AND discarded = 0
                        """,
                        (new_revision, prepared.graph.state_id, session_id, base),
                    )
                    if updated.rowcount != 1:
                        conn.execute("ROLLBACK")
                        head = _session_row(conn, session_id)
                        current = None if head is None else int(head["head_revision"])
                        return _stale(current, base, None if head is None else head["head_state_id"])
                    result_payload = {
                        "ok": True,
                        "revision": new_revision,
                        "state_id": prepared.graph.state_id,
                        "result": {"changed": change.get("changed", []), "method": method},
                    }
                    conn.execute(
                        """
                        INSERT INTO receipts(
                            session_id, op_id, request_fingerprint, method, result_json, result_revision
                        ) VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            session_id,
                            op,
                            fingerprint,
                            method,
                            json.dumps(result_payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True),
                            new_revision,
                        ),
                    )
                    if self.hooks.before_commit is not None:
                        self.hooks.before_commit()
                    conn.execute("COMMIT")
                except LostResponse:
                    _safe_rollback(conn)
                    raise
                except Exception:
                    _safe_rollback(conn)
                    raise
                if self.hooks.after_commit is not None:
                    self.hooks.after_commit()
                return MutationResult(
                    ok=True,
                    revision=new_revision,
                    head=new_revision,
                    replay=False,
                    result=result_payload["result"],
                    state_id=prepared.graph.state_id,
                )
            except sqlite3.IntegrityError:
                last_busy = None
                replay = self._replay_after_race(session_id, op, fingerprint)
                if replay is not None:
                    return replay
                raise
            except sqlite3.OperationalError as exc:
                if is_busy_error(exc):
                    last_busy = _busy()
                    time.sleep(WRITE_RETRY_SLEEP_S)
                    continue
                raise
            finally:
                conn.close()
        return last_busy or _busy()

    def _read_snapshot(self, session_id: str, op: str) -> _Snapshot | MutationResult:
        last_busy: MutationResult | None = None
        for _attempt in range(WRITE_ATTEMPTS):
            conn = connect(self.path)
            try:
                require_compatible(conn)
                conn.execute("BEGIN")
                snapshot = _snapshot_from_connection(conn, session_id, op)
                conn.execute("COMMIT")
                return snapshot
            except sqlite3.OperationalError as exc:
                _safe_rollback(conn)
                if is_busy_error(exc):
                    last_busy = _busy()
                    time.sleep(WRITE_RETRY_SLEEP_S)
                    continue
                raise
            finally:
                conn.close()
        return last_busy or _busy()

    def _replay_after_race(self, session_id: str, op: str, fingerprint: str) -> MutationResult | None:
        snapshot = self._read_snapshot(session_id, op)
        if isinstance(snapshot, MutationResult):
            return snapshot
        return _receipt_outcome(snapshot, fingerprint, current_head=snapshot.head_revision)

    def _source_conflict(self, session: sqlite3.Row | None) -> MutationResult | None:
        if session is None or session["source_kind"] != "file":
            return None
        live_version = current_source_version(session["source_path"])
        if live_version != session["source_version"]:
            return _conflict(
                "SOURCE_CHANGED",
                "original source changed; reload or reconcile before publishing",
                revision=int(session["head_revision"]),
            )
        return None

    def _revision_payload(self, session_id: str, revision: int) -> sqlite3.Row:
        conn = connect(self.path)
        try:
            require_compatible(conn)
            row = conn.execute(
                "SELECT * FROM revisions WHERE session_id = ? AND revision = ?",
                (session_id, revision),
            ).fetchone()
            if row is None:
                raise StoreError("E16", f"revision {revision} is not available")
            return row
        finally:
            conn.close()

    def _require_live_session(self, conn: sqlite3.Connection, session_id: str) -> sqlite3.Row:
        row = _session_row(conn, session_id)
        if row is None or int(row["discarded"]) or _is_discarded(conn, session_id):
            raise StoreError("SESSION_GONE", f"session {session_id} is not available")
        return row


def persist_program_graph(graph, parse_diagnostics: list[Diagnostic]) -> tuple[str, str]:
    from eve.store.codec import dumps_diagnostics, dumps_graph

    return dumps_graph(graph), dumps_diagnostics(parse_diagnostics)


def protected_export_destinations(store_path: str | Path, source_path: str | None) -> list[Path]:
    database = Path(store_path)
    protected = [
        database,
        Path(str(database) + "-wal"),
        Path(str(database) + "-shm"),
        Path(str(database) + "-journal"),
    ]
    if source_path:
        protected.append(Path(source_path))
    return protected


def protected_destination(destination: Path, protected: list[Path]) -> str | None:
    for candidate in protected:
        if paths_alias(destination, candidate):
            return str(candidate)
    return None


def paths_alias(left: Path, right: Path) -> bool:
    try:
        if left.exists() and right.exists() and left.samefile(right):
            return True
    except OSError:
        pass
    try:
        left_resolved = left.resolve()
    except OSError:
        left_resolved = left.absolute()
    try:
        right_resolved = right.resolve()
    except OSError:
        right_resolved = right.absolute()
    if left_resolved == right_resolved:
        return True
    return os.path.normcase(str(left_resolved)) == os.path.normcase(str(right_resolved))


def write_export_atomically(destination: Path, text: str) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".eve-export-", suffix=".tmp", dir=destination.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, destination)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def identify_file(path: str | Path, root: str | Path | None = None) -> dict[str, str]:
    file_path = Path(path).resolve()
    physical_root = Path(root).resolve() if root is not None else file_path.parent
    try:
        relpath = file_path.relative_to(physical_root).as_posix()
    except ValueError:
        physical_root = file_path.parent
        relpath = file_path.name
    source = file_path.read_text(encoding="utf-8")
    return {
        "source_path": str(file_path),
        "source_root": str(physical_root),
        "source_relpath": relpath,
        "source_version": hashlib.sha256(source.encode("utf-8")).hexdigest(),
        "source": source,
    }


def current_source_version(path: str | None) -> str | None:
    if not path:
        return None
    file_path = Path(path)
    if not file_path.is_file():
        return None
    source = file_path.read_text(encoding="utf-8")
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


def request_fingerprint(request: dict[str, Any]) -> str:
    payload = {
        "method": request.get("method"),
        "base": request.get("base"),
        "text": request.get("text"),
        "target": request.get("target"),
        "replacement": request.get("replacement"),
    }
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _validate_mutation(
    session_id: str | None,
    base: int | None,
    op: str | None,
    request: dict[str, Any],
) -> MutationResult | None:
    if not session_id or base is None or not op:
        return _tool_error("session, base, and op are required")
    if not isinstance(base, int) or isinstance(base, bool):
        return _tool_error("base must be an integer revision")
    if request.get("method") == "patch" and not isinstance(request.get("text"), str):
        return _tool_error("patch text is required")
    return None


def _session_row(conn: sqlite3.Connection, session_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM sessions WHERE session_id = ?", (session_id,)).fetchone()


def _is_discarded(conn: sqlite3.Connection, session_id: str) -> bool:
    row = conn.execute(
        "SELECT session_id FROM discarded_sessions WHERE session_id = ?",
        (session_id,),
    ).fetchone()
    return row is not None


def _snapshot_from_connection(conn: sqlite3.Connection, session_id: str, op: str) -> _Snapshot:
    session = _session_row(conn, session_id)
    discarded = _is_discarded(conn, session_id) or (session is not None and int(session["discarded"]) == 1)
    receipt = conn.execute(
        "SELECT * FROM receipts WHERE session_id = ? AND op_id = ?",
        (session_id, op),
    ).fetchone()
    head_revision = None if session is None else int(session["head_revision"])
    head_state_id = None if session is None else str(session["head_state_id"])
    return _Snapshot(
        session=session,
        receipt=receipt,
        discarded=discarded,
        head_revision=head_revision,
        head_state_id=head_state_id,
    )


def _receipt_outcome(
    snapshot: _Snapshot,
    fingerprint: str,
    current_head: int | None,
) -> MutationResult | None:
    if snapshot.receipt is None:
        return None
    if snapshot.discarded or snapshot.session is None:
        return _conflict("SESSION_GONE", "session is not available")
    stored = str(snapshot.receipt["request_fingerprint"])
    if stored != fingerprint:
        return _conflict(
            "OP_MISMATCH",
            "operation identity was reused with a different request",
            revision=int(snapshot.receipt["result_revision"]),
            head=current_head,
        )
    payload = json.loads(snapshot.receipt["result_json"])
    return MutationResult(
        ok=True,
        revision=int(payload["revision"]),
        head=current_head,
        replay=True,
        result=dict(payload.get("result") or {}),
        state_id=str(payload.get("state_id") or ""),
    )


def _missing_session(snapshot: _Snapshot, session_id: str) -> MutationResult | None:
    if snapshot.session is None or snapshot.discarded:
        return _conflict("SESSION_GONE", f"session {session_id} is not available")
    return None


def _session_info(row: sqlite3.Row) -> SessionInfo:
    return SessionInfo(
        session_id=str(row["session_id"]),
        revision=int(row["head_revision"]),
        state_id=str(row["head_state_id"]),
        lineage_id=str(row["lineage_id"]),
        language_version=str(row["language_version"]),
        storage_version=int(row["storage_version"]),
        source_kind=str(row["source_kind"]),
        source_path=row["source_path"],
        source_root=row["source_root"],
        source_relpath=row["source_relpath"],
        source_version=row["source_version"],
        filename=str(row["filename"]),
        load_failed=bool(row["load_failed"]),
    )


def _revision_info(row: sqlite3.Row) -> RevisionInfo:
    return RevisionInfo(
        session_id=str(row["session_id"]),
        revision=int(row["revision"]),
        parent_revision=row["parent_revision"],
        state_id=str(row["state_id"]),
        parent_state_id=row["parent_state_id"],
        lineage_id=str(row["lineage_id"]),
        language_version=str(row["language_version"]),
        change=json.loads(row["change_json"]),
        failed_publication=bool(row["failed_publication"]),
    )


def _begin_immediate(conn: sqlite3.Connection) -> MutationResult | None:
    try:
        conn.execute("BEGIN IMMEDIATE")
        return None
    except sqlite3.OperationalError as exc:
        if is_busy_error(exc):
            return _busy()
        raise


def _safe_rollback(conn: sqlite3.Connection) -> None:
    try:
        conn.execute("ROLLBACK")
    except sqlite3.Error:
        return


def _stale(current: int | None, requested: int | None, current_state: str | None) -> MutationResult:
    diagnostic = stale_base_diagnostic(current, requested, current_state, None)
    return MutationResult(
        ok=False,
        revision=current,
        head=current,
        diagnostics=[diagnostic],
    )


def _busy() -> MutationResult:
    return MutationResult(
        ok=False,
        diagnostics=[
            Diagnostic(
                code="BUSY",
                message="session store is busy",
                data={"retryable": True},
            )
        ],
    )


def _conflict(
    code: str,
    message: str,
    revision: int | None = None,
    head: int | None = None,
) -> MutationResult:
    return MutationResult(
        ok=False,
        revision=revision if revision is not None else head,
        head=head if head is not None else revision,
        diagnostics=[Diagnostic(code=code, message=message, data={"retryable": False})],
    )


def _tool_error(message: str) -> MutationResult:
    return MutationResult(
        ok=False,
        diagnostics=[Diagnostic(code="INVALID_REQUEST", message=message, data={"retryable": False})],
    )


def _diag(code: str, message: str) -> Diagnostic:
    return Diagnostic(code=code, message=message)
