# Model Orchestrator

A portable skill for Antigravity, Codex and Claude Code. Break work into dependencies, dispatch independent jobs, verify the result and report measured progress. MIT licensed. Python 3.9+ with SQLite, no pip packages or API keys required for the tracker.

The host runs the models. The standalone CLI proposes routes and records confirmed events. Cloning this repository does not enable a skill, start a background service or spend model credits.

## Try the CLI without installing

From the repository root, run the following in a disposable directory checkout. The example tracks a local review of this repo. Use a fresh database name on each run.

```sh
python3 orchestrate.py --db .orchestration/demo.sqlite init codex examples/plan.json --slots 0
python3 orchestrate.py --db .orchestration/demo.sqlite watch
```

In another terminal in the same checkout, begin the planning task when ready.

```sh
python3 orchestrate.py --db .orchestration/demo.sqlite start scope @current "Local review started"
python3 orchestrate.py --db .orchestration/demo.sqlite status
```

Inspect examples/plan.json. Only after verifying the scope, run the following, replacing the evidence with your finding.

```sh
python3 orchestrate.py --db .orchestration/demo.sqlite done scope "Verified the example has two independent branches"
```

Follow Next for each remaining task. A watch exits at completion or Ctrl+C. Stopping a watcher leaves the run intact. On Windows use python in place of python3 and enable UTF-8 with PYTHONUTF8=1 if necessary.

## Optional project installation

Run from the clone. Supply an existing target directory. The installer refuses existing or symlinked destinations. Omit --host to create both native project layouts.

```sh
python3 install.py /path/to/project --host codex
```

| Host | --host | Project folder | Interactive invocation |
|---|---|---|---|
| Codex | codex | .agents/skills/model-orchestrator | `$model-orchestrator Plan, delegate, test and review the feature` |
| Antigravity | antigravity | .agents/skills/model-orchestrator | `/model-orchestrator Research and verify the comparison` |
| Claude Code | claude | .claude/skills/model-orchestrator | `/model-orchestrator Build and review the feature` |

Codex and Antigravity share one manifest to avoid name collisions. Install it once. Claude gets its own argument hint. Open a fresh session in the project. Confirm discovery in the skill picker. If slash expansion is unavailable, ask the agent to read the installed SKILL.md by path and use it. To update or remove, back up edits and move only the installed model-orchestrator folder out of the discovery path. Reinstall for updates. Ignore .orchestration/ in the target project's version control.

### Native terminal sessions

Start codex, agy or claude from the target project and enter the corresponding invocation above. For clients supporting print mode, these POSIX examples request real work and may consume credits. Check your installed client's help and permissions. Print mode may buffer the final response.

```sh
codex exec '$model-orchestrator Use subagents where available to audit the README and verify links'
agy -p '/model-orchestrator Audit the README and verify links'
claude -p '/model-orchestrator Audit the README and verify links'
```

## Routing

Inspect current host capabilities every run. For Antigravity check agy models and agy agents. In Claude Code inspect /model and /agents. In Codex check the session's available models and delegation tools. A model shown in the parent picker might be unavailable to workers. Verify per-worker selection before listing it. Do not copy another user's inventory.

| Role | Antigravity | Claude Code | Codex |
|---|---|---|---|
| Plan, tests and final review | Neon | Opus, then Fable | Astra |
| Implement and author | Helium | Sonnet | Sol |
| Bulk research | Helium | Sonnet | Luna |
| Visual work | Helium | Sonnet | Terra |

Edit [routes.json](src/model-orchestrator/routes.json) or supply an entire replacement with init --config FILE. Per-role lists override gate and bulk. Order exact IDs or whole family tokens by preference. For versions within one family the first matching supplied ID wins. Only supply verified IDs, ordered best first. Fable, Neon and Helium are conditional preferences. No entitlement is implied. Add other hosts by defining gate and bulk lists under hosts.

Set max_workers to null for all verified slots or a positive integer for a lower cap. Set fallback to solo for disclosed current-session work when no eligible alternative exists, or stop to block. The current session is a separate lane. Zero slots disables delegation. Recheck availability after refusals. Configuration is frozen per run.

### Handoffs and gates

Copy the [example graph](examples/plan.json) and edit task IDs, roles and needs. Every branch must descend from planning and feed testing before final review. Use explicit dependencies to serialize file conflicts. A capable planner confirms the graph. Give each worker its input artifacts, write boundaries, acceptance criteria and expected proof. Return changed paths, commands and results, unresolved risks and blockers. The coordinator verifies evidence, integrates changes and requests a fresh review. In solo mode disclose self-review.

Use the same --db PATH before each operation. All commands default to .orchestration/run.sqlite. Keep one coordinator per run. Each mutation is transactional.

| Command | When to use |
|---|---|
| init HOST PLAN --slots N --models ID ... | Start a run using verified capacity and ordered inventory |
| refresh --slots N --models ID ... | Replace inventory and total usable worker slots, including active jobs |
| start TASK ID "ack" | A worker has acknowledged or solo work has actually begun |
| done TASK "evidence" | Acceptance checks passed |
| block TASK "reason" | A ready task cannot start or a worker has stopped unsuccessfully |
| retry TASK "resolution" | Return a blocked task to the queue |
| reopen TASK "finding" | Invalidate a completed item and its downstream gates after stopping affected jobs |
| status / history | Read last recorded state or full evidence and event log |
| watch | Refresh the terminal bar automatically on changes |

Do not store secrets in task notes. Acknowledgements and evidence are supplied by the coordinator. The CLI enforces order and capacity but cannot independently authenticate a model, inspect a worker or prove that evidence is true.

## Live chat and CLI progress

Each task has equal weight. Only accepted tasks count. Reopening work may lower the count. The bar shows run ID, completed/total, phase, active assignments and blockers. @current means the coordinator. Next contains proposals. Status is the latest recorded state, which can become stale if the coordinator disconnects.

- In a host with editable chat messages, update one message. Otherwise emit interim snapshots for real changes. A final-only surface must disclose the limitation and respond to “status” with the last confirmed state.
- In a terminal, watch redraws once per changed snapshot, sampling every second. Use a separate process. For a custom chat client, consume `python3 orchestrate.py --json watch` as UTF-8 JSON Lines. Render bar keyed by run, deduplicate by version and display updated as Unix time. This feed starts at the current snapshot and emits each subsequent recorded transition. The client must provide its own authorized message update API. No outbound webhook is enabled.
- In plain ChatGPT or Gemini chats without native skill loading, paste [CHAT.md](CHAT.md). No cross-chat memory, autonomous refresh, background execution or UI modification is guaranteed. A prompt cannot add missing host capabilities.

## Verification

Run `python3 -m unittest discover -s tests -v`. See [TESTING.md](TESTING.md) for coverage and live checks. CI is configured for macOS, Linux and Windows.

Host references — [Antigravity skills](https://antigravity.google/docs/skills/), [Codex skills](https://developers.openai.com/codex/skills/), [Claude Code skills](https://code.claude.com/docs/en/skills), [Claude subagents](https://code.claude.com/docs/en/sub-agents).
