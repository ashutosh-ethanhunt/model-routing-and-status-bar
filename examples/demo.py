"""Real file check with illustrative content and an explicitly local self-review."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

CLI = Path(__file__).resolve().parents[1] / "orchestrate.py"


def demo(root):
    def run(*args):
        result = subprocess.check_output([sys.executable, CLI, "--json", *args], cwd=root)
        state = json.loads(result)
        if "bar" in state:
            print(state["bar"])
        return state

    def start(task):
        return run("start", task, "@current", "local-" + task)["active"][task]

    plan = {
        "scope": {"role": "plan", "needs": []},
        "brief": {"role": "author", "needs": ["scope"], "writes": ["report.txt"]},
        "checks": {"role": "test", "needs": ["brief"]},
        "audit": {"role": "review", "needs": ["checks"]},
    }
    (root / "plan.json").write_text(json.dumps(plan))
    run("init", "codex", "plan.json", "--slots", "0")
    job = start("scope")
    run(
        "done",
        "scope",
        "Validate the illustrative response percentage",
        "--attempt",
        job["attempt"],
    )
    job = start("brief")
    report = root / "report.txt"
    report.write_text("18 of 24 respondents agreed (75%).")
    run("done", "brief", "Saved the illustrative survey brief", "--attempt", job["attempt"])
    job = start("checks")
    run(
        "check",
        "checks",
        "--attempt",
        job["attempt"],
        "--save",
        "test.json",
        "--exec",
        sys.executable,
        "-c",
        "from pathlib import Path; s=Path('report.txt').read_text(); "
        "print(s); raise SystemExit(0 if f'{18/24:.0%}' in s else 1)",
    )
    run(
        "done",
        "checks",
        "Recomputed the response rate",
        "--attempt",
        job["attempt"],
        "--evidence",
        "test.json",
    )
    job = start("audit")
    if report.read_text() != "18 of 24 respondents agreed (75%).":
        raise RuntimeError("Unexpected report content")
    (root / "review.json").write_text(
        json.dumps(
            dict(
                attempt=job["attempt"],
                revision=job["revision"],
                reviewer="local self-review",
                verdict="pass",
            )
        )
    )
    result = run(
        "done",
        "audit",
        "Self-review matched the expected report",
        "--attempt",
        job["attempt"],
        "--evidence",
        "review.json",
    )
    if not result["complete"]:
        raise RuntimeError("incomplete example")
    report.write_text("18 of 24 respondents agreed (70%).")
    if run("reconcile")["done"] != 1:
        raise RuntimeError("failed to invalidate stale results")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        demo(Path(directory))
