# Live dispatch e2e harness

`run_live_dispatch.py` is the executable regression for the **real** dispatch
path: it dispatches a disposable nonsense task to a real cmux lane via
`cmux-fleet.py`, then verifies that `orch` captured the dispatch, that a sweep
reads the lane, and that `reconcile-observed` records diagnostic `worker_idle`
without releasing capacity. It then records explicit `worker_terminal`
evidence and verifies that this terminal fact releases exactly one lane.

## Why it is not a pytest

It depends on a **live cmux tree and a spare lane**, so it can never be
deterministic. It has no `test_` prefix and lives outside the collected suite:
`.venv/bin/python -m pytest orch/tests/` does NOT run it and never will. The
deterministic parts of the dispatch machinery (capture, occupancy, reconcile,
frontier) are covered by `test_e2e_parallel.py` and `test_e2e_lifecycle.py`
through the real store + CLI seam; this harness covers only the final live hop
that those cannot.

## Running it

Pick a spare, IDLE lane (check with `python cmux-fleet.py sweep` first) so the
probe does not interrupt real work, then:

```bash
python orch/tests/e2e_live/run_live_dispatch.py --lane 303
```

Options:

- `--lane LANE` (required): a cmux lane token present in the resolved
  `lanes.json` (env `CMUX_LANES` > project `.orchestration/lanes.json` > the
  shipped default).
- `--store DIR`: use a specific store dir instead of a throwaway temp store.
- `--stage impl`: also render + route the implementation prompt template (the
  full staged dispatch path). Omit for a raw, harmless probe prompt (default).
- `--keep`: keep the throwaway store on exit for inspection.
- `--require-working`: require the lane to become WORKING after Enter (needs a
  live agent in the lane). Default sends with `--no-verify` and proves the
  dispatch via the orch capture, so the harness runs against any resolvable
  lane, not only a live-agent one.

The probe supplies a closed no-edit policy: source ceiling `0`, generated
artifacts counted with no allowed exclusions, the exact leased checkout
attached from an empty path list, and browser and renderer authority denied.
The prompt instructs the receiving agent to reply `PROBE-ACK` and take no other
action, so it is safe to send to an idle worker lane. Exit code is `0` on PASS,
nonzero on FAIL (with the failing step named).
