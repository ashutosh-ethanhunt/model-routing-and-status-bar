---
name: model-orchestrator
description: Coordinate multi-model work with dependencies, parallel workers, verified tests, review and automatic progress updates. Use for orchestration, live progress or resuming a tracked run.
---

# Model Orchestrator

Keep coordination in the main conversation. Never recursively orchestrate a worker.
For status or resume, find the run ID in this conversation, reconcile actual host events, then show status. Never start a replacement run for a refresh.

## Inspect first

Inspect this session's tools, model inventory, permissions, free worker slots, per-worker overrides, completion events, streaming and editable-message capabilities. Treat cached lists as hints. Only include selectable, authorized worker IDs in preference order. Never infer access from a brand name.

- Codex or ChatGPT with Codex tools — use list_agent_models if exposed. Use spawn_agent with a fresh context for overrides where required, then messages and wait_agent. Honor explicit delegation requirements. Use supported effort only.
- Antigravity or Gemini with Antigravity tools — inspect agy models and agy agents if available plus actual delegate controls. Prefer Neon for planning, tests and review, Helium for bulk. A session-level model flag alone does not establish worker selection.
- Claude Code — inspect /model, /agents or exposed model metadata. Use Agent with supported model overrides or a verified named subagent. Use Opus then Fable for gates and Sonnet for bulk. Never assume a Fable alias exists.
- Other chat surfaces — use only available controls. If there is no worker picker, run on the current session or a verified preset. If capacity is unknown, claim no parallel slots. Say when independent review is unavailable.

## Automatic chat status

Immediately show a bar for the actual known scope. Before decomposition show an indeterminate bar, 0/? and discovery, with observed active model or unknown and actual blockers. Replace it with the measured count once scoped. Include the run ID. Never invent an ETA, background activity or percentage.
On every confirmed dispatch, completion, block, retry, changed plan or gate result, update the same in-chat message when editable. Otherwise automatically send a new interim bar in chat, grouping simultaneous events. Subscribe to real completion notifications or use bounded host waits and reconcile events while running. Do not rely on hidden tool output. Never run a blocking watch in the only coordinating thread.
If interim output is unavailable, disclose that automatic in-chat refresh is unavailable here, give the last recorded bar with timestamp and offer “status”. If only snapshots work, explain that earlier messages stay unchanged. After interruption reconcile workers before calling them live. Never promise updates after the session stops.

## Plan and execute

Use scripts/route.py relative to this skill with Python 3.9+. Set a unique project-local --db .orchestration/RUN.sqlite before each subcommand. Store no secrets. Without filesystem or Python keep the equivalent ledger in conversation, show the same fields and disclose the persistence limit.

1. Scope deliverables and acceptance criteria. Create a JSON object keyed by short task IDs. Each entry has role and needs (array of prerequisite IDs). Include a plan root, independent research, visual, implement or author tasks as needed, test covering all work and one final review depending on tests. This initial breakdown is provisional. Have the planning model validate scope and dependencies before bulk dispatch. If the graph changes, explain the new denominator and create a new run, revalidating any reused evidence.
2. Run init HOST PLAN.json --slots N --models ID ... with codex, antigravity or claude. Use all verified worker capacity available to this run, excluding the coordinator. Supply zero for solo. Read routes.json or pass --config FILE. Show substitutions and solo fallback before work. For stop policy ask for resolution. Next is a proposal only.
3. Dispatch ready independent work concurrently within limits. Serialize overlapping writes. Send each worker the goal, acceptance criteria, allowed files, dependencies and evidence, tool constraints, expected output and stop condition. Require artifact paths, verification, risks and blockers. Keep only the coordinator writing state. Record start TASK ID "handle or confirmation" only after dispatch acknowledgement. Use @current for real solo execution. If model identity cannot be verified report it as requested or unknown, never claim backend identity from a request.
4. Validate the result against criteria before done TASK "evidence". For failure or refusal record block TASK "reason" after the worker stops. Refresh changed availability with refresh --slots N --models ID ... (total usable capacity including running workers). Use retry TASK "resolution" when ready. For failed checks stop affected workers, block the failed gate, then reopen TASK "finding" on the responsible completed item. This invalidates downstream checks. Rerun them. Never count failed or unverified work as complete.
5. Have a capable tester run relevant checks against integrated artifacts. Have a fresh capable reviewer independently inspect evidence and scope, including missed requirements. In solo mode perform a separate pass and disclose reduced independence. Require explicit pass before closing each gate. Use status for the bar and history for evidence. End with verified results, outstanding limitations and final bar. Progress measures accepted tasks, not elapsed time.
