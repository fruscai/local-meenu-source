#!/usr/bin/env python3
"""Deterministic five-minute supervisor proof using fictional threads only."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from threading import Barrier, Lock

INTERVAL = 300


@dataclass(frozen=True)
class Snapshot:
    state: str
    heartbeat: int
    checkpoint: str
    authorized: bool = False


class MockThreads:
    def __init__(self):
        self.states = {}
        self.calls = []
        self.lock = Lock()

    def read(self, name):
        with self.lock:
            if name not in self.states:
                raise PermissionError(name)
            return self.states[name]

    def resume(self, name, observed, key):
        with self.lock:
            if self.states.get(name) != observed:
                return False
            self.calls.append((name, observed.checkpoint))
            return True


class Supervisor:
    def __init__(self, path, source):
        self.path = path
        self.source = source
        with sqlite3.connect(path) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS checks (
                    name TEXT PRIMARY KEY, last_success INTEGER, access_lost INTEGER
                );
                CREATE TABLE IF NOT EXISTS recovery (
                    name TEXT, checkpoint TEXT, heartbeat INTEGER,
                    attempted INTEGER, dispatched INTEGER, verified INTEGER,
                    PRIMARY KEY (name, checkpoint, heartbeat)
                );
            """)

    def check(self, name, scheduled, actual):
        event = dict(thread=name, scheduled=scheduled, actual=actual,
                     missed_intervals=max(0, (actual - scheduled) // INTERVAL))
        try:
            observed = self.source.read(name)
        except PermissionError:
            with sqlite3.connect(self.path) as db:
                db.execute("BEGIN IMMEDIATE")
                previous = db.execute("SELECT last_success, access_lost FROM checks WHERE name=?",
                                      (name,)).fetchone()
                last_success, lost = previous or (None, 0)
                db.execute("INSERT OR REPLACE INTO checks VALUES (?, ?, 1)", (name, last_success))
            return dict(event, result="access_lost", report_access_loss=not lost,
                        last_success=last_success)

        with sqlite3.connect(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""
                INSERT INTO checks VALUES (?, ?, 0)
                ON CONFLICT(name) DO UPDATE SET
                    last_success=MAX(COALESCE(last_success, 0), excluded.last_success),
                    access_lost=0
            """, (name, actual))
            event["last_success"] = db.execute(
                "SELECT last_success FROM checks WHERE name=?", (name,)).fetchone()[0]
            event.update(state=observed.state, heartbeat=observed.heartbeat,
                         checkpoint=observed.checkpoint, result="observed")
            if observed.state in {"running", "complete"}:
                pending = db.execute("""
                    SELECT checkpoint, heartbeat, attempted FROM recovery
                    WHERE name=? AND dispatched=1 AND verified IS NULL AND attempted<=?
                      AND heartbeat<? AND checkpoint<>?
                    ORDER BY attempted DESC LIMIT 1
                """, (name, actual, observed.heartbeat, observed.checkpoint)).fetchone()
                if pending:
                    checkpoint, heartbeat, attempted = pending
                    db.execute("""
                        UPDATE recovery SET verified=? WHERE name=? AND checkpoint=? AND heartbeat=?
                    """, (actual, name, checkpoint, heartbeat))
                    event.update(result="progress_verified", attempted=attempted, verified=actual)

            if (observed.state != "stalled" or not observed.authorized
                    or actual - observed.heartbeat < INTERVAL):
                return event
            incident = (name, observed.checkpoint, observed.heartbeat)
            claim = db.execute("INSERT OR IGNORE INTO recovery VALUES (?, ?, ?, ?, NULL, NULL)",
                               (*incident, actual))
            if not claim.rowcount:
                attempted, dispatched = db.execute("""
                    SELECT attempted, dispatched FROM recovery
                    WHERE name=? AND checkpoint=? AND heartbeat=?
                """, incident).fetchone()
                if dispatched is None and actual > attempted:
                    return dict(event, result="recovery_ambiguous", attempted=attempted)
                return dict(event, result="retry_already_claimed")
        key = json.dumps(incident, separators=(",", ":"))
        dispatched = self.source.resume(name, observed, key)
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE recovery SET dispatched=? WHERE name=? AND checkpoint=? AND heartbeat=?",
                       (int(dispatched), *incident))
        return dict(event, result="resume_dispatched" if dispatched else "state_changed",
                    attempted=actual)


def proof(path):
    source = MockThreads()
    source.states.update(
        stalled=Snapshot("stalled", 0, "checkpoint-1", True),
        waiting=Snapshot("expected_wait", 0, "wait", True),
        stopped=Snapshot("user_stopped", 0, "stop", True),
        approval=Snapshot("owner_approval", 0, "approval", True),
        unauthorized=Snapshot("stalled", 0, "unauthorized"),
        recent=Snapshot("stalled", 299, "recent", True),
        access=Snapshot("running", 0, "access"),
    )
    supervisor = Supervisor(path, source)
    events = [supervisor.check(name, 300, 300) for name in source.states if name != "stalled"]
    assert all(event["result"] == "observed" for event in events)
    assert not source.calls
    barrier = Barrier(2)

    def overlapping_check():
        barrier.wait(timeout=2)
        return supervisor.check("stalled", 300, 300)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(overlapping_check) for _ in range(2)]
        overlap = sorted((future.result(timeout=5) for future in futures),
                         key=lambda event: event["result"])
    assert {event["result"] for event in overlap} == {"resume_dispatched", "retry_already_claimed"}
    events.extend(overlap)
    supervisor = Supervisor(path, source)
    events.append(supervisor.check("stalled", 600, 600))
    assert events[-1]["result"] == "retry_already_claimed"
    source.states["stalled"] = Snapshot("running", 630, "checkpoint-2")
    events.append(supervisor.check("stalled", 900, 900))
    assert events[-1]["result"] == "progress_verified"
    assert events[-1]["attempted"] == 300 and events[-1]["verified"] == 900
    assert source.calls == [("stalled", "checkpoint-1")]

    del source.states["access"]
    first = supervisor.check("access", 600, 900)
    repeat = supervisor.check("access", 1200, 1200)
    assert first["report_access_loss"] and not repeat["report_access_loss"]
    assert first["missed_intervals"] == 1
    assert first["last_success"] == repeat["last_success"] == 300
    source.states["access"] = Snapshot("running", 1450, "access-restored")
    restored = supervisor.check("access", 1500, 1500)
    assert restored["last_success"] == 1500
    events.extend((first, repeat, restored))
    return {"mode": "simulated", "interval_seconds": INTERVAL, "events": events,
            "resume_dispatches": source.calls, "passed": True}


class FixtureStatusReader:
    """Read the latest visible status for an explicitly scoped fictional ID."""

    def __init__(self, messages, scope):
        self.messages = messages
        self.scope = frozenset(scope)

    def read(self, name, actual):
        if name not in self.scope:
            raise ValueError("thread ID is outside the polling scope")
        visible = [message for message in self.messages
                   if message["thread_id"] == name and message["observed_at"] <= actual]
        if not visible:
            raise LookupError("no status visible at check time")
        latest = max(visible, key=lambda message: message["observed_at"])
        if latest["state"] == "access_lost":
            raise PermissionError("status source denied access")
        return latest


def poll_read_only(reader, scope, ticks):
    """Return timing and source evidence without dispatching any action."""
    last_success = {}
    events = []
    for scheduled, actual in ticks:
        for name in scope:
            event = dict(thread_id=name, scheduled=scheduled, actual=actual,
                         delay_seconds=actual - scheduled)
            try:
                status = reader.read(name, actual)
            except (PermissionError, LookupError) as error:
                event["error"] = str(error)
            else:
                last_success[name] = actual
                event.update(state=status["state"], observed_at=status["observed_at"],
                             heartbeat=status["heartbeat"],
                             source_age_seconds=actual - status["observed_at"])
            event["last_success"] = last_success.get(name)
            events.append(event)
    return events


def poll_proof():
    scope = ("mock-alpha",)
    messages = (
        dict(thread_id="mock-alpha", observed_at=299, heartbeat=297, state="running"),
        dict(thread_id="mock-other", observed_at=300, heartbeat=300, state="running"),
        dict(thread_id="mock-alpha", observed_at=601, heartbeat=597, state="expected_wait"),
        dict(thread_id="mock-alpha", observed_at=899, state="access_lost"),
        dict(thread_id="mock-alpha", observed_at=1204, heartbeat=1203, state="complete"),
    )
    reader = FixtureStatusReader(messages, scope)
    events = poll_read_only(reader, scope, ((300, 300), (600, 603), (900, 900),
                                            (1200, 1200), (1500, 1502)))
    assert [event.get("state") for event in events] == [
        "running", "expected_wait", None, None, "complete"]
    assert [event["last_success"] for event in events] == [300, 603, 603, 603, 1502]
    assert [event["delay_seconds"] for event in events] == [0, 3, 0, 0, 2]
    assert [event.get("observed_at") for event in events] == [299, 601, None, None, 1204]
    assert {event["thread_id"] for event in events} == set(scope)
    try:
        reader.read("mock-other", 603)
    except ValueError:
        pass
    else:
        raise AssertionError("out-of-scope read was allowed")
    return {"mode": "simulated_read_only", "scope": scope, "interval_seconds": INTERVAL,
            "events": events, "passed": True}


class CrashRecipient:
    """Mock receiver with a durable idempotency ledger and no external side effects."""

    def __init__(self, path, crash=False):
        self.path = path
        self.crash = crash
        self.resume_calls = 0
        with sqlite3.connect(path) as db:
            db.execute("CREATE TABLE IF NOT EXISTS accepted (key TEXT PRIMARY KEY)")

    def read(self, name):
        if name != "mock-crash":
            raise PermissionError(name)
        return Snapshot("stalled", 0, "mock-checkpoint", True)

    def resume(self, name, observed, key):
        self.resume_calls += 1
        with sqlite3.connect(self.path) as db:
            accepted = db.execute("INSERT OR IGNORE INTO accepted VALUES (?)", (key,)).rowcount
        if self.crash:
            os._exit(73)
        return bool(accepted)


def crash_proof():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        outbox = root / "supervisor.sqlite"
        inbox = root / "recipient.sqlite"
        # A child exits inside dispatch after the receiver commits, before the
        # supervisor can acknowledge the delivery. The parent holds no DB state.
        pid = os.fork()
        if pid == 0:
            recipient = CrashRecipient(inbox, crash=True)
            Supervisor(outbox, recipient).check("mock-crash", 300, 300)
            os._exit(74)
        _, status = os.waitpid(pid, 0)
        child_exit = os.waitstatus_to_exitcode(status)
        assert child_exit == 73

        recipient = CrashRecipient(inbox)
        restarted = Supervisor(outbox, recipient)
        events = [restarted.check("mock-crash", tick, tick) for tick in (600, 900)]
        assert all(event["result"] == "recovery_ambiguous" for event in events)
        restart_resume_calls = recipient.resume_calls
        assert restart_resume_calls == 0
        with sqlite3.connect(outbox) as db:
            intent = db.execute("SELECT attempted, dispatched, verified FROM recovery").fetchone()
        assert intent == (300, None, None)
        with sqlite3.connect(inbox) as db:
            accepted = db.execute("SELECT key FROM accepted").fetchall()
        assert len(accepted) == 1
        key = accepted[0][0]
        assert key == '["mock-crash","mock-checkpoint",0]'
        # Exercise recipient-side deduplication separately with the same key.
        duplicate_accepted = recipient.resume("mock-crash", recipient.read("mock-crash"), key)
        assert not duplicate_accepted
        with sqlite3.connect(inbox) as db:
            assert db.execute("SELECT COUNT(*) FROM accepted").fetchone()[0] == 1
    return {"mode": "simulated_crash", "child_exit": child_exit,
            "intent_attempted": intent[0], "dispatch_acknowledged": False,
            "verified_progress": False, "events": events, "idempotency_key": key,
            "recipient_acceptances": len(accepted), "duplicate_accepted": duplicate_accepted,
            "restart_resume_calls": restart_resume_calls,
            "live_actions_enabled": False, "passed": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--demo", action="store_true", help="run the bounded recovery proof")
    modes.add_argument("--poll-demo", action="store_true", help="run the bounded read-only proof")
    modes.add_argument("--crash-demo", action="store_true", help="run the crash recovery proof")
    args = parser.parse_args()
    if args.crash_demo:
        result = crash_proof()
    elif args.poll_demo:
        result = poll_proof()
    else:
        with tempfile.TemporaryDirectory() as directory:
            result = proof(Path(directory) / "supervisor.sqlite")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
