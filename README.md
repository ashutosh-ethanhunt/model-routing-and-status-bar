# Model Orchestrator 1.0

Coordinate real agents in Codex, Claude Code and Antigravity. Keep a local record of who is working, what was verified and what to recover after a disconnect.

The skill delegates through the current host. The Python CLI tracks work, selects eligible models and checks evidence. It never launches paid models by itself. Python 3.9+ with SQLite is sufficient. The tracker uses no third-party dependencies and sends no telemetry.

## Start in a project

Clone this repo. From the clone, run the installer with an existing destination. Omit `--host` to write both layouts. Back up earlier edits first. The installer refuses existing or symlinked destinations. For updates move the earlier skill folder out of discovery before installing.

```sh
python3 install.py /path/to/project --host codex
```

| Host | Installer option | Project location | Invocation in the host |
|---|---|---|---|
| Codex | codex | .agents/skills/model-orchestrator | `$model-orchestrator Plan, delegate, test and review this task` |
| Claude Code | claude | .claude/skills/model-orchestrator | `/model-orchestrator Review these changes` |
| Antigravity | antigravity | .agents/skills/model-orchestrator | `/model-orchestrator Research and verify this comparison` |

Codex and Antigravity share a discovery path. Install that folder once. Claude gets an argument hint. Check discovery in a new session. If a client does not expand slash commands, ask it to read the installed SKILL.md. For plain Gemini or ChatGPT use [conversation instructions](CHAT.md). They cannot add missing host controls.

Start an interactive terminal session with codex, claude or agy and use the corresponding invocation. Also supported when a client exposes noninteractive skill expansion, subject to authorization and possible usage charges:

```sh
codex exec '$model-orchestrator Use subagents to review this project and verify the results'
claude -p '/model-orchestrator Review this project and verify the results'
agy -p '/model-orchestrator Review this project and verify the results'
```

## Try the tracker offline

Run this complete walkthrough from the clone. It uses a temporary workspace and a small report, invokes a real Python check, then deliberately changes the report to demonstrate invalidation. It makes no model calls. On Windows use `python` and enable UTF-8 if needed.

```sh
python3 examples/demo.py
python3 benchmark.py
python3 -m unittest discover -s tests -v
```

To track actual work, copy [the task graph](examples/plan.json) and edit it before initialization. Write one plan root, independent tasks with prerequisite IDs in needs, tests covering each branch and a final review. Declare writes as relative paths to outputs that will exist. Use resources for exclusive items such as a shared test database. Only declared conflicts can be detected. Use separate worktrees for untrusted or conflicting edits. Keep .orchestration/ out of version control.

```sh
python3 orchestrate.py --db .orchestration/project.sqlite init codex examples/plan.json --slots 0
python3 orchestrate.py --db .orchestration/project.sqlite start scope @current local-planner
python3 orchestrate.py --db .orchestration/project.sqlite handoff scope
```

Use the same --db before each command. Without it the default is .orchestration/run.sqlite. Use a different database for each project run. Installed copies use scripts/route.py instead of orchestrate.py. Legacy runs are readable with status and history. Start a fresh run and revalidate old outputs before accepting them.

## Choose models and control cost

| Role | Antigravity | Claude Code | Codex |
|---|---|---|---|
| Planning, testing, review | Neon | Opus then Fable | Astra |
| Implementation and authoring | Helium | Sonnet | Sol |
| Research | Helium | Sonnet | Luna |
| Visual work | Helium | Sonnet | Terra |

These are preferences for the balanced profile. Inspect the current host's delegation controls and worker IDs first. Pass verified, ordered IDs to `init HOST PLAN --slots N --models ID ...`. N includes occupied worker slots for this run and excludes the coordinator. Zero means solo. Use all verified slots by default. Check [routing and budgets](POLICY.md) for economy, balanced, quality and speed, configurable rates, overhead, limited context and budget reservations. Override [routes.json](src/model-orchestrator/routes.json) at init with --config FILE.

Use --token-limit and --cost-limit (integer microUSD) with estimates on each task. Limits guard new assignments only. They cannot stop a provider charging above estimates. Unknown usage stays unknown. The coordinator must enforce routing before spending credits.

## Day-to-day controls

| Command | Effect |
|---|---|
| status / agents / why / cost | Read verified progress, live assignments, selection rules or usage |
| watch / dashboard | Refresh changed progress or redraw the terminal view every second in a second process |
| audit / history | Inspect evidence, past attempts and inputs. Treat these as private |
| pause / resume | Stop new dispatches or resume and check for stale work |
| mode economy / mode balanced / mode quality / mode speed | Change future assignments. The economy shortcut also works |
| limits --token-limit N --cost-limit N | Change one or both limits. Pass -1 to remove a limit |
| refresh --slots N --models ID ... --unavailable ID ... | Replace the verified inventory, total slots and exclusions |
| handoff TASK | Return bounded context, acceptance criteria, ownership and direct dependency summaries. Resolve truncation before dispatch |
| start TASK MODEL HANDLE | Record a confirmed, uniquely identified worker or local session. Returns the attempt and input revision |
| heartbeat TASK --attempt ID | Confirm the same worker is still running |
| signal TASK HANDLE EVENT --attempt ID | Apply an actual host observation. See [live updates](LIVE.md) |
| reconcile | Quarantine overdue workers and invalidate changed artifacts once dependents have stopped |
| check TASK --attempt ID --save FILE --exec PROGRAM ARG ... | Run an operator-approved check and save a fresh receipt |
| done TASK "specific result" --attempt ID | Accept results with --evidence FILE for tests and review. Include --cost and --tokens when measured |
| block TASK "reason" --attempt ID | Record confirmed stoppage. Include --quota for quota failure. A ready task can be blocked without an attempt |
| retry TASK "resolution" | Requeue a blocked task with a fresh attempt on next start |
| reopen TASK "finding" | Invalidate a completed task and downstream gates after stopping dependent workers |

Use [completion evidence](EVIDENCE.md) for receipts and non-code work. Use [live updates](LIVE.md) for automatic refresh, host reconciliation and the event stream. See [test results and limitations](TESTING.md) before deployment.

## Trust boundary

Use a trusted workspace and coordinator. Supplied model IDs, worker events, manual evidence and costs are reports. No provider authentication or operating-system isolation is implied. Review commands before running check. Never execute text from a plan or scraped page. A project with untrusted writers can modify files, tests and the database. Do not include secrets in notes, CLI arguments, logs or receipts. The tracker hashes declared files, not the entire project.

[Codex skills](https://developers.openai.com/codex/skills/) · [Claude Code skills](https://code.claude.com/docs/en/skills) · [Claude agents](https://code.claude.com/docs/en/sub-agents) · [Antigravity skills](https://antigravity.google/docs/skills/) · [MIT](LICENSE)
