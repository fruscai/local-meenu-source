"""Exercise the existing goal matrix through the mock-only supervisor."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import tempfile
from threading import Barrier

from goal_state import decide, matrix

from supervisor import INTERVAL, MockThreads, Snapshot, Supervisor


def main():
    fixture = "released_with_handoff"
    mock = MockThreads()
    decisions = {}
    for name, evidence, expected in matrix():
        decision = decide(evidence)
        assert decision == expected, name
        decisions[name] = decision
        if decision == "eligible_for_one_resume" and name != fixture:
            continue  # The background eligibility control stays a matrix-only case.
        state = {"verified_stall": "stalled", "finished": "complete"}[evidence.turn]
        mock.states[name] = Snapshot(state, 0, "checkpoint-1",
                                     decision == "eligible_for_one_resume")

    with tempfile.TemporaryDirectory() as directory:
        db = Path(directory) / "scheduler.sqlite"
        scheduler = Supervisor(db, mock)
        gated = [scheduler.check(name, INTERVAL, INTERVAL)
                 for name in mock.states if name != fixture]
        assert len(gated) == 8 and all(event["result"] == "observed" for event in gated)
        assert not mock.calls
        barrier = Barrier(2)

        def tick():
            barrier.wait(timeout=2)
            return scheduler.check(fixture, INTERVAL, INTERVAL)

        with ThreadPoolExecutor(max_workers=2) as pool:
            checks = [pool.submit(tick) for _ in range(2)]
            overlap = sorted((check.result(timeout=5) for check in checks),
                             key=lambda event: event["result"])
        assert [event["result"] for event in overlap] == ["resume_dispatched", "retry_already_claimed"]
        scheduler = Supervisor(db, mock)
        restart = scheduler.check(fixture, 2 * INTERVAL, 2 * INTERVAL)
        assert restart["result"] == "retry_already_claimed"
        mock.states[fixture] = Snapshot("running", 2 * INTERVAL + 30, "checkpoint-2")
        readback = scheduler.check(fixture, 3 * INTERVAL, 3 * INTERVAL)
        assert readback["result"] == "progress_verified"
        assert readback["attempted"] == INTERVAL and readback["verified"] == 3 * INTERVAL
        assert mock.calls == [(fixture, "checkpoint-1")]

    print(json.dumps({"mode": "simulated", "matrix_decisions": decisions,
                      "matrix_only_eligible_control": "verified_stall",
                      "gated_checks": gated, "overlapping_checks": overlap,
                      "restart": restart, "readback": readback,
                      "mock_dispatches": mock.calls}, indent=2))


if __name__ == "__main__":
    main()
