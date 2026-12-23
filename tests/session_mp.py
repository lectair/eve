from __future__ import annotations

import time
from typing import Any

from eve.session import LostResponse, PublicationHooks, SessionStore


def retry_busy(store: SessionStore, method: str, kwargs: dict[str, Any], attempts: int = 20):
    result = None
    for _ in range(attempts):
        result = getattr(store, method)(**kwargs)
        if "BUSY" not in result.diagnostic_codes():
            return result
        time.sleep(0.02)
    return result


def publish_patch_worker(payload: dict[str, Any]) -> None:
    queue = payload["queue"]
    try:
        if payload.get("barrier") is not None:
            payload["barrier"].wait(timeout=payload.get("timeout", 30))
        store = SessionStore(payload["store"])
        result = retry_busy(
            store,
            "publish_patch",
            {
                "session_id": payload["session_id"],
                "base": payload["base"],
                "op": payload["op"],
                "text": payload["text"],
            },
        )
        queue.put(
            {
                "ok": result.ok,
                "revision": result.revision,
                "head": result.head,
                "replay": result.replay,
                "codes": result.diagnostic_codes(),
                "op": payload["op"],
            }
        )
    except Exception as exc:  # pragma: no cover - surfaced to the parent assertion
        queue.put({"error": repr(exc), "op": payload.get("op")})


def delayed_duplicate_worker(payload: dict[str, Any]) -> None:
    queue = payload["queue"]
    started = payload["started"]
    release = payload["release"]

    def before_write() -> None:
        started.set()
        if not release.wait(timeout=payload.get("timeout", 30)):
            raise TimeoutError("duplicate worker was not released")

    try:
        store = SessionStore(payload["store"], hooks=PublicationHooks(before_write=before_write))
        result = retry_busy(
            store,
            "publish_patch",
            {
                "session_id": payload["session_id"],
                "base": payload["base"],
                "op": payload["op"],
                "text": payload["text"],
            },
        )
        queue.put(
            {
                "ok": result.ok,
                "revision": result.revision,
                "head": result.head,
                "replay": result.replay,
                "codes": result.diagnostic_codes(),
            }
        )
    except Exception as exc:  # pragma: no cover
        queue.put({"error": repr(exc)})


def crash_before_commit_worker(payload: dict[str, Any]) -> None:
    queue = payload["queue"]

    def before_commit() -> None:
        raise RuntimeError("injected failure before commit")

    try:
        store = SessionStore(payload["store"], hooks=PublicationHooks(before_commit=before_commit))
        store.publish_patch(
            payload["session_id"],
            payload["base"],
            payload["op"],
            payload["text"],
        )
        queue.put({"error": "publication unexpectedly succeeded"})
    except RuntimeError as exc:
        queue.put({"crashed": True, "message": str(exc)})
    except Exception as exc:  # pragma: no cover
        queue.put({"error": repr(exc)})


def lost_response_worker(payload: dict[str, Any]) -> None:
    queue = payload["queue"]

    def after_commit() -> None:
        raise LostResponse()

    try:
        store = SessionStore(payload["store"], hooks=PublicationHooks(after_commit=after_commit))
        store.publish_patch(
            payload["session_id"],
            payload["base"],
            payload["op"],
            payload["text"],
        )
        queue.put({"error": "lost-response hook did not fire"})
    except LostResponse:
        queue.put({"lost": True})
    except Exception as exc:  # pragma: no cover
        queue.put({"error": repr(exc)})
