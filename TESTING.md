# Version 1.0 verification

On 24 December 2026, 50 offline tests passed locally on macOS with Python 3.9.6. The native manifest validator and Ruff checks for syntax and undefined names passed. The demo ran a real subprocess and detected a modified survey brief. The GitHub Actions workflow repeats the suite, demo and benchmark on Python 3.10 and 3.13 on Ubuntu, Windows and macOS. See the run for the exact commit before treating a platform as verified.

## Coverage

| Failure | Protection exercised | Test file |
|---|---|---|
| Completion notification missed | Explicit handle query, normalized event ingestion, replay checks and awaiting verification | test_bridge.py, test_recovery.py |
| False completion | Receipt schema, exit status, input revision, review verdict and artifact hashes | test_proof.py, test_recovery.py |
| Budget exhaustion | Reservation races, reported usage, conservative estimates and retry charges | test_policy.py, test_recovery.py |
| Model override leaks | Phase selection, wrong-worker rejection and observed model mismatch quarantine | test_policy.py, test_recovery.py |
| Duplicate work | Attempt-bound results, unique active handles, parallel claim races and stale events | test_recovery.py |
| Lost worker after quota failure | Quarantined handles, re-confirmation, explicit stop and bounded requeue | test_recovery.py |
| Conflicting writes | Directory overlap, case and Unicode normalization, exclusive resources | test_proof.py, test_recovery.py |
| Unavailable model | Verified ordered substitutes, quota exclusions, solo or stop | test_cli.py, test_policy.py |
| Opaque routing | Assigned routes, waiting reasons, budget and host controls | test_cli.py, test_recovery.py |
| Repeated context | Bounded direct dependencies and marked truncation | test_policy.py, test_recovery.py |

## Reproduction

Run these commands from the project root.

```sh
python3 -m unittest discover -s tests -v
python3 examples/demo.py
python3 benchmark.py --tasks 16
```

The benchmark runs 12 offline combinations of three host inventories and four modes. It schedules 16 independent bulk tasks in a four-slot fixture. The balanced Codex fixture assigned four research tasks to Luna, four visual tasks to Terra and eight writing or implementation tasks to Sol. Balanced, quality and speed required four scheduling waves. Economy required 16 at its default single-worker cap. Timings measure scheduler work on the machine running the script. No model inference, token savings or quality improvement is measured.

## Host checks

| Host | Observed | Still unverified |
|---|---|---|
| Codex | The app-server skills/list response included the disposable project skill. A live Codex coordinator used Astra for planning, tests and review and two Sol workers for implementation. An Astra worker also exercised the new CLI on a temporary report with self-review, changing a claim from 75% to 70% and confirming a drop from 4/4 to 1/4. | Automatic selection of every family by a fresh host session. Terra and Luna routing used fixtures. |
| Claude Code | Version 2.1.141 loaded the single test project skill. Its bundled Python entry point reported 1.0.0. | Isolated CLI required sign-in before inference. No live Opus, Fable or Sonnet request was verified. |
| Antigravity | The bundled agy CLI exposed model and agent controls. The shared layout's CLI reported 1.0.0. | Local profile logging was restricted. The isolated profile required sign-in to list models. Native skill discovery, Neon and Helium remain unverified. |
| Plain Gemini and ChatGPT | Conversation instructions and CLI event contracts are included. | An editable universal chat widget is not provided. Actual refresh depends on each client's message APIs. |

No persistent skill installation is needed for the checks. The host tests used temporary project layouts.

## Authenticated acceptance test

1. In a disposable project use install.py as described in README. Check discovery, permissions, available model IDs, worker capacity and interim messages.
2. Ask the host to use model-orchestrator with subagents to calculate revenue and cost independently for 12 units sold at 100 each costing 65 each, derive gross profit, test by another method and review.
3. Confirm revenue 1200, cost 780 and profit 420. Compare handles and observed model IDs against host records. With two eligible slots the independent tasks can overlap. Acknowledgement alone must never increase the completed count.
4. Compare the second-terminal dashboard with chat. Test status after a disconnect. Withhold one completion notice, query the host by handle, supply the real result and confirm it is counted once.
5. Exclude a preferred model, simulate a stopped worker in a disposable run, and check the fallback reason. Change a declared artifact after acceptance, reconcile and rerun affected gates. Confirm lost jobs are never replaced purely due to elapsed time.
6. Keep host versions, worker evidence, support for editable messages and any failures separate from offline test totals. Remove the temporary project when finished.
