"""Reproducible multi-process session stress. Not part of the routine suite."""

from __future__ import annotations

import argparse
import multiprocessing
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eve.session import SessionStore
from session_mp import publish_patch_worker
from test_session_concurrency import BASE, CTX, _collect


def run_b01(rounds: int) -> None:
    for round_index in range(rounds):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "stress.sqlite"
            store = SessionStore(path)
            info = store.create_from_source(BASE)
            barrier = CTX.Barrier(8)
            queue = CTX.Queue()
            workers = []
            for index in range(8):
                process = CTX.Process(
                    target=publish_patch_worker,
                    args=(
                        {
                            "store": str(path),
                            "session_id": info.session_id,
                            "base": 1,
                            "op": f"w{index}",
                            "text": f"replace calculate.return = {index}\n",
                            "barrier": barrier,
                            "queue": queue,
                        },
                    ),
                )
                workers.append(process)
                process.start()
            results = _collect(queue, 8)
            for process in workers:
                process.join(timeout=30)
            successes = [item for item in results if item.get("ok") and not item.get("replay")]
            conflicts = [item for item in results if item.get("codes") == ["STALE_BASE"]]
            if len(successes) != 1 or len(conflicts) != 7:
                raise SystemExit(f"B01 round {round_index} failed: {results}")
            print(f"B01 round {round_index}: 1 commit, 7 STALE_BASE")


def run_b02(rounds: int) -> None:
    text = "replace calculate.return = a * b\n"
    for round_index in range(rounds):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "stress.sqlite"
            store = SessionStore(path)
            info = store.create_from_source(BASE)
            barrier = CTX.Barrier(8)
            queue = CTX.Queue()
            workers = []
            for _index in range(8):
                process = CTX.Process(
                    target=publish_patch_worker,
                    args=(
                        {
                            "store": str(path),
                            "session_id": info.session_id,
                            "base": 1,
                            "op": "same",
                            "text": text,
                            "barrier": barrier,
                            "queue": queue,
                        },
                    ),
                )
                workers.append(process)
                process.start()
            results = _collect(queue, 8)
            for process in workers:
                process.join(timeout=30)
            originals = [item for item in results if item.get("ok") and not item.get("replay")]
            replays = [item for item in results if item.get("ok") and item.get("replay")]
            if len(originals) != 1 or len(replays) != 7:
                raise SystemExit(f"B02 round {round_index} failed: {results}")
            print(f"B02 round {round_index}: 1 revision, 7 replays")


def main() -> None:
    parser = argparse.ArgumentParser(description="Stress B01/B02 session publication")
    parser.add_argument("--rounds", type=int, default=10)
    args = parser.parse_args()
    multiprocessing.freeze_support()
    run_b01(args.rounds)
    run_b02(args.rounds)


if __name__ == "__main__":
    main()
