from pathlib import Path
from tempfile import TemporaryDirectory

from eve.session import SessionStore


BASE = """\
fn main()
    return 1
"""


def test_replay_after_discard_returns_session_gone():
    with TemporaryDirectory() as tmp:
        store = SessionStore(Path(tmp) / "session.sqlite")
        info = store.create_from_source(BASE)
        published = store.publish_patch(info.session_id, 1, "p1", "replace main.return = 2\n")
        assert published.ok
        discarded = store.discard_session(info.session_id, base=2, op="d1")
        assert discarded.ok
        replay = store.publish_patch(info.session_id, 1, "p1", "replace main.return = 2\n")
        assert replay.diagnostic_codes() == ["SESSION_GONE"]
        again = store.discard_session(info.session_id, base=2, op="d1")
        assert again.diagnostic_codes() == ["SESSION_GONE"]


def test_discard_requires_session_base_and_op_before_touching_state():
    with TemporaryDirectory() as tmp:
        store = SessionStore(Path(tmp) / "session.sqlite")
        info = store.create_from_source(BASE)
        missing = store.discard_session(info.session_id)
        assert missing.diagnostic_codes() == ["INVALID_REQUEST"]
        assert store.open_session(info.session_id).revision == 1
        stale = store.discard_session(info.session_id, base=9, op="d1")
        assert stale.diagnostic_codes() == ["STALE_BASE"]
        assert store.open_session(info.session_id).revision == 1
