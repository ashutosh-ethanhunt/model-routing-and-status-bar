# Live updates and recovery

The terminal and a chat client can observe the same local SQLite run. Use one coordinator for dispatch. Serialize each authorization and worker launch. The tracker protects its own writes, but cannot reverse a provider request that was already sent.

## Choose the display

* In a separate terminal run `python3 orchestrate.py dashboard` for the live view or `python3 orchestrate.py watch` for a single line. A TTY redraws, redirected output produces text snapshots. Stop the viewer with Ctrl+C. It exits on completion. A later file edit needs a new status check.
* In an integration run `python3 orchestrate.py --json watch`. Consume one JSON object per line. Start with the current state, then read recorded transitions since the last poll. To recover missed history after restart use audit. Deduplicate whole snapshots. Timeouts and file changes can affect status without incrementing version. The updated timestamp is the last recorded event in Unix seconds.
* Key the chat message by run_id. Render bar, mode and the latest observation time. Edit it only when supported. Otherwise post interim messages on actual changes. If no streaming is available, announce that limitation and provide status on request. A final-only chat cannot be forced to refresh. No server, chat credentials or automatic external messaging are bundled.

The bar measures accepted tasks, equally weighted. Next is a conflict-free suggested batch. Active contains reserved handles including lost workers and uncollected results. Only the active state counts as running in the bar. Selected IDs are coordinator declarations. observed_model records a worker identity reported by the host, or null if unavailable.

## Translate host events

Use the native host's authorized tools. Check Codex worker handles and completion messages, Claude Code Agent results and background notifications, or Antigravity's visible agent status. When a completion notice is missing, query the host for that exact handle. Never infer success from an elapsed delay. If the host has no lookup API use lost and investigate before retrying.

| Observed state | Signal | What happens |
|---|---|---|
| Confirmed running | running | Updates heartbeat. A mismatched reported model is quarantined |
| Result returned | finished | Waits for verification. Does not count as done |
| No reliable status | lost | Keeps the reservation and write locks |
| Confirmed terminal failure or cancellation | stopped | Accounts usage and blocks, or requeues within the retry allowance |
| Confirmed terminal quota failure | quota | Also excludes the model until an inventory refresh |

Run `signal TASK HANDLE EVENT --attempt ID`. Supply --observed-model only if confirmed. Report measured --tokens and --cost on stopped or quota events. For success supply usage when accepting with done. If a worker fails before returning a handle, don't register it as active. Correct the inventory and re-evaluate why. For confirmed stops, --retry N allows up to N automatic requeues per task across the run (0–5, default zero). Requeueing creates a proposal, never a paid call. To resolve a model mismatch confirm the worker stopped, then send stopped or block. For unconfirmed work, check host status before issuing a heartbeat.

A trusted host wrapper can stream these same observations to
`python3 src/model-orchestrator/scripts/bridge.py --db .orchestration/run.sqlite --retry 1`.
The bridge accepts normalized JSON Lines from stdin. A sample with placeholders follows.

```json
{"run_id":"RUN_ID","host":"codex","task":"build","attempt":"ATTEMPT_ID","handle":"WORKER_HANDLE","signal":"running","sequence":1,"observed_model":"EXACT_ID"}
```

Use actual values from status and the host. Increase sequence within each attempt. Replaying the most recent identical event is safe even after restart. Older or conflicting signals return an error. Errors do not prevent processing later lines. The process exits nonzero after any rejected input. A bridge producer must be trusted. Model text, website content and arbitrary user submissions are never an event source.

## Recover after interruption

1. Run status and agents against the original database. Compare handles with the host. For a confirmed worker use running, finished, stopped or quota. A missing worker remains lost until its fate is known.
2. Run reconcile or resume. The default heartbeat window is 900 seconds, set by --stale-after at initialization. Status and watch flag missed signals without needing a write. Reconciliation persists lost state. Lost jobs retain their original slots, paths and budgets. Pausing stops new assignments only.
3. Collect finished results before accepting them. For an explicit automated check, use check before reporting finished. Validate the receipt against the current attempt and revision. Manual checks require honest reporting by the coordinator.
4. If an artifact changed, stop affected live workers first. Reconcile resets stale results and downstream tasks when safe. Re-run their checks. For human findings use reopen on the original completed task. A stale result cannot close its replacement.
5. Inspect audit for proof, outstanding blockers and usage. Distinguish coordinator self-review from a separate reviewer. If the declaration was wrong, keep the old record and start a new graph with a corrected plan.
