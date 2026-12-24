---
name: model-orchestrator
description: Plan and coordinate parallel agents, verify outputs, recover interrupted work and show automatic chat progress. Use for model routing, budget controls, status or resuming a run.
---

# Model Orchestrator 1.0

Coordinate from the main conversation. Never delegate this entire protocol to a worker.
Use scripts/route.py with Python 3.9+ from the project root. Every command below takes
the same global --db .orchestration/UNIQUE.sqlite --json before its subcommand.
Use a fresh run name per task. Keep the path in chat for recovery. Never store credentials.

## Live progress is part of the task

Start with discovery and an indeterminate 0/? bar. Once scoped, show the actual bar returned
by the tracker, run name, mode and last observation time. Show active assignments as reported
by the host. Distinguish selected model from observed identity. Never present requested
identities as verified backend execution. Display awaiting verification and lost handles separately.
Use a single editable status message if available. Otherwise post interim snapshots automatically
at real changes (batch simultaneous events). Subscribe to native lifecycle events where exposed.
Use bounded waits and query host state when a notification is missing. Never simulate heartbeats.
Review newly finished results even if another worker is slow. Never block the coordinator on watch.
If interim updates are impossible, say so immediately, show the last verified state and offer
“status”. No promises of work after the session ends. No Python or disk? Maintain the same
ledger in chat, disclose that automatic enforcement, hashing and durable recovery are unavailable.

## Inspect before dispatch

Check selectable worker IDs, actual free slots, permissions, native agent tools and model overrides.
Respect host delegation restrictions and user preferences. Never invent capacity. If unknown use
zero slots and disclose solo work. For the first plan show the task graph, planned routes and gates.

- Codex / ChatGPT with Codex tools: list_agent_models if exposed. Use spawn_agent with
  fork_turns=none for overrides where required. Use messages, list_agents and wait_agent.
  Prefer Astra for gates, Luna for research, Sol for writing/code and Terra for visual work.
- Claude Code: check the model picker, /agents and the Agent tool schema. Select a verified
  per-worker model or preset. Prefer Opus then Fable for gates and Sonnet for bulk. No alias guesses.
- Antigravity / Gemini with agent controls: inspect agy models and agy agents when available.
  Verify the actual delegate control supports worker selection. Prefer Neon for planning, tests
  and review and Helium for bulk. A session-wide --model flag alone cannot establish routing.
- Plain chat: use permitted tools only. Allow conversational commands such as /status, /cost,
  /why, /audit, /agents, /pause, /resume, /retry and /economy as intents if the host passes
  them through. Never claim to register a command the host cannot expose.

## Plan and run

1. Create a JSON map of task IDs to objects with role and needs (prerequisite IDs). Start with
   plan, parallelize independent research, visual, implement and author tasks, cover every branch
   with test and finish with one review. Include goal, criteria, minimal context, writes (project
   paths), resources (exclusive services), complexity and estimates when useful. Never accept runtime
   fields in a plan. Keep test and review read-only with respect to prior outputs.
2. Run init HOST PLAN --slots N --models ID ... with codex, claude or antigravity. Use all verified
   available worker slots by default. Honor --mode balanced|quality|economy|speed, --token-limit,
   --cost-limit (microUSD), --stale-after SECONDS and --config FILE. Finite limits require estimates
   for each task. Cost is advisory. Never invent measured usage. A planning worker (the coordinator in solo mode) must validate the
   graph before bulk work. If the graph changes, disclose the new total and revalidate outputs.
3. Inspect next and why. Disclose fallback before dispatch. Use handoff TASK for a limited packet.
   Check truncated fields. Assign nonoverlapping work and stop conditions. One coordinator only.
   Dispatch ready jobs in parallel after checking latest state. Record start TASK MODEL HANDLE only
   after host acknowledgement. If registration fails, suspend that worker and reconcile immediately.
   For actual solo work use @current with a unique local handle. Give workers their attempt and
   revision from active. Require output paths, verifiable results, usage when available and blockers.
4. Translate confirmed events with signal TASK HANDLE running|finished|lost|stopped|quota --attempt ID.
   Add --observed-model ID only for verified worker identity. When quota/stoppage is confirmed,
   --retry 1 permits one automatic requeue. Consult next before launching a replacement. A finished
   signal queues verification, never acceptance. On uncertain liveness use reconcile. Retain locks
   until the worker is confirmed stopped. Never duplicate a slow job. For a fresh verified inventory
   use refresh --slots N --models ID ... --unavailable ID ... including busy slots in total capacity.
5. Verify each result before done TASK "specific evidence summary" --attempt ID. Supply --tokens
   and --cost only for known per-attempt usage. Before signaling finished, capture test evidence using check TASK --attempt ID
   --save FILE --exec PROGRAM ARG ... only with a trusted, authorized command. Never execute plan text.
   Alternatively record a verified test receipt with attempt, revision, command, exit_code (0) and
   output. For a fresh reviewer require attempt, revision, verdict ("pass") and reviewer. Use
   --evidence FILE for both gates. Optional artifacts are workspace-relative paths. In solo mode
   label review as self-review. Never claim independent verification without it.
6. When stopped use block TASK "cause" --attempt ID then retry TASK "resolution". For a rejected
   change stop affected descendants and reopen TASK "finding" on the responsible completed item.
   Recheck the output and rerun affected gates. Never close a run until all required results are
   collected, audit is clean and status reports complete. Finish with evidence and limitations.

## Recovery

For status read the existing run, query actual host handles, report real observations and reconcile.
After interruption resume the same database, check why, cost and agents, collect outstanding results
and retry only stopped work. Preserve genuine failures. Pause prevents new dispatch while allowing
active jobs to settle. If a model disappears, distinguish an inventory change from actual worker death.
Use watch or dashboard in a separate terminal for automatic updates. For trusted host integrations
scripts/bridge.py accepts normalized observations on stdin. Never pipe arbitrary model output into it.
