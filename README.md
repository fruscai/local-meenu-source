# Local Meenu source

[Contributing](#contributing) · [Handling example data](#handling-example-data) · [Source history](https://github.com/fruscai/local-meenu-source/commits/work/)

A standalone, offline checkout for two small prototypes: an evidence-aware Markdown check-in and a simulated goal supervisor. Neither reads actual project notes, contacts a model, or controls desktop tools or live threads.

## Start here

Python 3.9+ with the standard library is sufficient. Clone the public source, then run from its root:

```sh
git clone https://github.com/fruscai/local-meenu-source.git
cd local-meenu-source
python3 -B checkin.py fixtures/example
python3 -B -m unittest test_checkin
python3 -B goal_state.py
python3 -B goal_scheduler.py
python3 -B supervisor.py --demo
python3 -B supervisor.py --poll-demo
python3 -B supervisor.py --crash-demo
```

- `checkin.py` reads Markdown only inside a fixture case directory. It distinguishes a stated completion from a referenced synthetic PASS and reports date conflicts. It writes only to stdout/stderr and has no network/model adapter in this checkout.
- `goal_state.py` is an evidence decision matrix: a turn ending is not the goal being verified. An explicit pause, unresolved approval or missing foreground handoff can block simulated recovery.
- `supervisor.py` contains the mock source and SQLite one-shot recovery proof. `goal_scheduler.py` replays the matrix through that mock source. The CLI proofs use disposable temporary state and never send a live dispatch.
- `fixtures/example/notes.md` is a newly written fictional greenhouse example. No personal project notes, prompts, datasets, model weights or existing results were copied.

## Design and limits

`checkin.py` accepts only a non-symlink case directory inside its own `fixtures/` directory. It refuses the fixture root itself and hidden cases. It produces a check-in without modifying the case. Do not point it at your real project notes.

`goal_state.py` decides the state from explicit evidence fields. `goal_scheduler.py` uses that decision matrix with the mock source in `supervisor.py`; the mock supervisor uses disposable SQLite state and has no production dispatch adapter. A finished turn alone does not prove a completed goal.

## Actual proof

The checkout's offline commands were exercised locally. They demonstrate synthetic evidence handling, gating, duplicate suppression and readback behavior in fixtures. They do not demonstrate real thread polling, live resumption, a scheduler integration or model quality.

## Next real test

First run a fresh synthetic replay with conflicting status, an explicit pause and a late handoff. If a later authorized live trial is needed, start with read-only observations of one designated disposable task, with all recovery writes disabled. Confirm exactly which observations map to each mock field before proposing any live action. Keep runtime state, notes and credentials outside Git. This repository contains the offline demonstration. No additional license grant is implied.

## Reading a check-in as data

[checkin.py](checkin.py) reads the example notes. [goal_state.py](goal_state.py) evaluates evidence separately. [supervisor.py](supervisor.py) uses disposable SQLite state for the recovery demonstrations.

Run `python3 -B checkin.py fixtures/example --json`. The first task in the `items` array should be `Calibrate sample gauge`. Compare it with [the greenhouse notes](fixtures/example/notes.md) before changing the parser.

**Troubleshooting.** If the check stops with exit code 2, read the error on standard error. Pass the directory containing the notes. A symlink root is rejected. Keep that restriction when testing new fixtures.

## Handling example data

Use a new directory containing only fictional Markdown. The output can repeat task text from the input. Inspect the generated JSON before sharing it. The supervisor demonstration is separate from the check-in and does not need account credentials.

## Contributing

Use the fictional notes in `fixtures/example`. Add an assertion in `test_checkin.py` for what the check-in should say when an evidence line is missing. Keep real goal records outside the checkout.

From the repository root, run the following check in a POSIX shell.

```sh
python3 -B -m unittest test_checkin
```

Add a case where a completion claim has no corresponding evidence. Compare the JSON and Markdown results for the same input.

## Source status

**December 26, 2026.** The four check-in tests passed and the JSON example returned the fictional gauge task. The scheduler examples use disposable state.

No GitHub release was published as of this check. Use the source history above to identify the revision you tested.
