import json
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "examples/plan.json"
CLI = ROOT / "orchestrate.py"


class Tracker(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name)
        self.cmd = [sys.executable, CLI, "--db", self.path / "run.sqlite", "--json"]

    def call(self, *args, fail=False):
        r = subprocess.run(
            self.cmd + list(args),
            capture_output=True,
            text=True,
            timeout=10,
            cwd=self.path,
            encoding="utf8",
        )
        if fail:
            self.assertNotEqual(r.returncode, 0, args)
            self.assertNotIn("Traceback", r.stderr)
            return
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def init(self, host="codex", *models, slots="4", plan=PLAN, **kwargs):
        return self.call("init", host, plan, "--slots", slots, "--models", *models, **kwargs)

    def plan(self, **changes):
        data = json.loads(PLAN.read_text())
        for task, fields in changes.items():
            data[task].update(fields)
        return self.write_json("plan.json", data)

    def write_json(self, name, data):
        path = self.path / name
        path.write_text(json.dumps(data), encoding="utf8")
        return path

    def start(self, key, model="@current", handle=None):
        view = self.call("start", key, model, handle or "worker-" + key)
        return view["active"][key]

    def proof(self, key, job):
        proof = {"attempt": job["attempt"], "revision": job["revision"]}
        if key == "checks":
            proof.update(
                command="python -m unittest", exit_code=0, output="Six fixture checks passed"
            )
        if key == "audit":
            proof.update(reviewer="reviewer-a", verdict="pass")
        return proof

    def accept(self, key, job, proof=None, *options, fail=False):
        if proof is not None:
            options += ("--evidence", self.write_json("proof.json", proof))
        return self.call(
            "done",
            key,
            "Verified fixture for " + key,
            "--attempt",
            job["attempt"],
            *options,
            fail=fail,
        )

    def finish(self, key, model="@current"):
        job = self.start(key, model)
        return self.accept(key, job, self.proof(key, job) if key in ("checks", "audit") else None)


class Flow(Tracker):
    def test_codex(self):
        self.init("codex", "gpt-6.3-astra", "gpt-6-luna", "gpt-6.2-sol", "gpt-6.1-terra")
        v = self.finish("scope", "gpt-6.3-astra")
        self.assertEqual(v["next"]["sources"][0], "gpt-6-luna")
        self.assertEqual(v["next"]["build"][0], "gpt-6.2-sol")
        self.start("sources", "gpt-6-luna")
        v = self.call("start", "build", "gpt-6.2-sol", "worker-build")
        self.assertIn("sources=gpt-6-luna, build=gpt-6.2-sol", v["bar"])
        self.call("start", "guide", "gpt-6.2-sol", "early", fail=True)

    def test_antigravity(self):
        self.init("antigravity", "Helium", "Neon")
        self.finish("scope", "Neon")
        for k in ["sources", "build", "guide"]:
            self.finish(k, "Helium")
        self.finish("checks", "Neon")
        job = self.start("audit", "Neon")
        self.call("block", "audit", "Found a defect in build", "--attempt", job["attempt"])
        v = self.call("reopen", "build", "Fix failing build test")
        self.assertIn("2/6", v["bar"])
        self.accept("audit", job, self.proof("audit", job), fail=True)
        for k in ["build", "guide"]:
            self.finish(k, "Helium")
        self.finish("checks", "Neon")
        self.assertIn("6/6", self.finish("audit", "Neon")["bar"])

    def test_claude(self):
        v = self.init("claude", "fable", "sonnet", slots="1")
        self.assertEqual(v["next"]["scope"], ["fable", "alternative"])
        self.finish("scope", "fable")
        job = self.start("build", "sonnet")
        self.call("start", "sources", "sonnet", "worker-sources", fail=True)
        self.call("block", "build", "Worker quota exhausted", "--attempt", job["attempt"])
        self.call("refresh", "--slots", "1", "--models", "opus")
        self.call("retry", "build", "Quota restored for build")
        self.finish("build", "opus")

    def test_graph(self):
        f = self.path / "bad.json"
        for key, needs in [("checks", ["scope"]), ("guide", ["guide"]), ("audit", ["unknown"])]:
            data = json.loads(PLAN.read_text())
            data[key]["needs"] = needs
            f.write_text(json.dumps(data))
            self.init(plan=f, fail=True)

    def test_solo(self):
        self.init(slots="0")
        self.init(fail=True)
        job = self.start("scope")
        self.call("done", "scope", " ", "--attempt", job["attempt"], fail=True)
        self.assertIn("0/6", self.call("status")["bar"])

    def test_native_layout(self):
        cmd = [sys.executable, ROOT / "install.py", self.path]
        subprocess.run(cmd, check=True, capture_output=True)
        for name in (".agents", ".claude"):
            folder = self.path / name / "skills/model-orchestrator"
            self.assertIn("name: model-orchestrator", (folder / "SKILL.md").read_text())
            subprocess.run(
                [sys.executable, folder / "scripts/route.py", "--help"],
                check=True,
                capture_output=True,
            )
        self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)

    def test_watch(self):
        self.init()
        with subprocess.Popen(
            self.cmd + ["watch"], stdout=subprocess.PIPE, text=True, cwd=self.path, encoding="utf8"
        ) as p:
            deadline = threading.Timer(15, p.terminate)
            deadline.start()
            try:
                first = json.loads(p.stdout.readline())
                self.assertIn("0/6", first["bar"])
                self.finish("scope", "@current")
                start, done = [json.loads(p.stdout.readline()) for _ in range(2)]
                self.assertEqual(start["version"], first["version"] + 1)
                self.assertIn("scope", start["active"])
                self.assertEqual(done["version"], start["version"] + 1)
                self.assertIn("1/6", done["bar"])
            finally:
                deadline.cancel()
                p.terminate()

    def test_config(self):
        config = json.loads((ROOT / "src/model-orchestrator/routes.json").read_text())
        config.update(max_workers=1, fallback="stop")
        config["hosts"]["codex"]["plan"] = ["custom-1"]
        file = self.path / "rules.json"
        file.write_text(json.dumps(config))
        v = self.call("init", "codex", PLAN, "--config", file, "--slots", "5", "--models", "sol")
        self.assertIn("no eligible model", v["bar"])
        self.call("refresh", "--slots", "5", "--models", "custom-1", "sol")
        v = self.finish("scope", "custom-1")
        self.assertEqual(len(v["next"]), 1)

    def test_terra(self):
        data = json.loads(PLAN.read_text())
        data["sources"]["role"] = "visual"
        path = self.path / "visual.json"
        path.write_text(json.dumps(data))
        self.init("codex", "gpt-6.1-terra", "gpt-6.3-astra", plan=path)
        self.assertEqual(
            self.finish("scope", "gpt-6.3-astra")["next"]["sources"][0], "gpt-6.1-terra"
        )

    def test_resume_older_run(self):
        import sqlite3

        self.init()
        db = sqlite3.connect(self.path / "run.sqlite")
        with db:
            old = json.loads(db.execute("SELECT body FROM run").fetchone()[0])
            del old["run"]
            db.execute("UPDATE run SET body=?", (json.dumps(old),))
            db.execute("DROP TABLE snapshots")
        db.close()
        self.assertEqual(self.call("status")["run"], "run")
        self.finish("scope", "@current")
