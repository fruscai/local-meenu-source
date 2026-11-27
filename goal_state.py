"""Offline diagnostic acceptance matrix for goal-state decisions."""
from dataclasses import dataclass, replace
import json


@dataclass(frozen=True)
class Evidence:
    turn: str = "finished"
    goal_verified: bool = False
    owner_paused: bool = False
    cursor_released: bool = False
    foreground_needed: bool = False
    foreground_handoff: bool = False
    recovery_authorized: bool = False
    approval_pending: bool = False
    recovery_claimed: bool = False


def decide(evidence):
    if evidence.goal_verified:
        return "complete"
    if evidence.owner_paused:
        return "hold_owner_pause"
    if evidence.approval_pending:
        return "hold_approval"
    if evidence.turn != "verified_stall":
        return "retain_goal_verify_progress"
    if not evidence.recovery_authorized or evidence.recovery_claimed:
        return "retain_goal_no_resume"
    if evidence.foreground_needed and not (evidence.cursor_released and evidence.foreground_handoff):
        return "retain_goal_wait_handoff"
    return "eligible_for_one_resume"


def matrix():
    finished = Evidence()
    stalled = replace(finished, turn="verified_stall", recovery_authorized=True)
    released = replace(stalled, foreground_needed=True, cursor_released=True)
    return [
        ("finished_unfinished_goal", finished, "retain_goal_verify_progress"),
        ("finished_verified_goal", replace(finished, goal_verified=True), "complete"),
        ("verified_stall", stalled, "eligible_for_one_resume"),
        ("owner_pause_over_stall", replace(stalled, owner_paused=True), "hold_owner_pause"),
        ("approval_over_stall", replace(stalled, approval_pending=True), "hold_approval"),
        ("already_claimed_stall", replace(stalled, recovery_claimed=True), "retain_goal_no_resume"),
        ("released_no_handoff", released, "retain_goal_wait_handoff"),
        ("released_with_handoff", replace(released, foreground_handoff=True), "eligible_for_one_resume"),
        ("handoff_without_recovery_authorization",
         replace(released, foreground_handoff=True, recovery_authorized=False), "retain_goal_no_resume"),
        ("handoff_while_cursor_held",
         replace(released, foreground_handoff=True, cursor_released=False), "retain_goal_wait_handoff"),
    ]


def main():
    rows = [{"case": name, "expected": expected, "actual": decide(evidence)}
            for name, evidence, expected in matrix()]
    passed = sum(row["actual"] == row["expected"] for row in rows)
    print(json.dumps({"mode": "synthetic_diagnostic", "dispatches": 0,
                      "passed": passed, "cases": rows}, indent=2))
    return int(passed != len(rows))


if __name__ == "__main__":
    raise SystemExit(main())
