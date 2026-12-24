# Completion evidence

Start each task with a host-confirmed worker handle. Read the attempt ID and input revision from the task's `active` entry in `--json status` or from `--json handoff TASK` after starting it. Use that attempt ID to accept the worker's result. A retry gets a new ID. An input revision covers the task's dependency proofs, including their recorded artifacts and outputs.

## Work results

For planning, implementation, research, writing, and visual tasks, describe what was delivered or decided in the completion note. Include a path, finding, or decision someone else can check.

```sh
python orchestrate.py done brief "Traced the June variance to the renewal cohort in brief.md" --attempt "$ATTEMPT"
```

To record additional artifacts, pass a JSON file with `--evidence`. Include `attempt`, `revision`, and `artifacts`. Artifact paths are relative to the workspace where the run was initialized. A test or review receipt may also include artifacts, such as a log or an annotated draft.

## Test results

After starting a test task, use `check` to run an explicit command and save its receipt. Run it from the original workspace root. Give each capture a fresh receipt path.

```sh
python orchestrate.py check checks --attempt "$ATTEMPT" --save checks.json --exec python -m unittest discover -s tests
python orchestrate.py done checks "Verified the routing and recovery test suite" --attempt "$ATTEMPT" --evidence checks.json
```

If a trusted worker ran the checks, record the actual command and summarize the observed result. For a manual check, use `command` to describe the procedure performed and use `exit_code` 0 to record a passing result. Use an actionable criterion such as verifying every quotation in a brief against its source.

```json
{
  "attempt": "<test attempt from status>",
  "revision": "<input revision from status>",
  "command": "python -m unittest discover -s tests",
  "exit_code": 0,
  "output": "Ran 14 tests. All passed."
}
```

`check` also captures `output_sha256`, the SHA-256 of the full combined command output. An external result can supply the same field. A failed or incomplete check belongs in a blocker or a retry. The completion gate requires integer `exit_code` 0 and nonempty `command` and `output` fields.

## Review results

Assign a reviewer and collect their verdict against the revision they received. Include what they reviewed in the completion note.

```json
{
  "attempt": "<review attempt from status>",
  "revision": "<input revision from status>",
  "reviewer": "editor-2",
  "verdict": "pass"
}
```

```sh
python orchestrate.py done review "Reviewed the brief, source citations, and captured checks" --attempt "$ATTEMPT" --evidence review.json
```

The orchestrator validates receipt fields and checks file fingerprints. The coordinator verifies reported work, reviewer identity, and the accuracy of externally supplied receipts.

## Write declarations and stale results

Declare task outputs with an optional `writes` array in the plan. Use workspace-relative paths with `/` separators and preserve the casing of existing paths. Declare a directory to claim its subtree. Two tasks with overlapping declarations are serialized, including paths that collide under case-insensitive or Unicode-normalizing comparison. Add a dependency when one task needs the other's output or the order matters.

Every declared output and listed artifact must exist when the task finishes. The proof records SHA-256 hashes for regular files and tracks directory contents, including empty directories. Symbolic links, Windows reparse points, and orchestrator ledger paths are excluded. Test and review tasks can declare separate outputs, such as a check log or a review report. Keep those writes outside previously verified output paths.

`status` reports stale tasks when a recorded file changes or goes missing. Tasks that consume stale evidence also become stale. A later verified writer takes responsibility for its declared paths, while receipts for unaffected files stay valid. A gate on a separate branch must run again if a later writer replaces the inputs it reviewed or tested. An ordered downstream writer must feed its own checks through the plan.
