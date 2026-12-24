"""Adversarial CLI checks. Every operation opens a new process and database connection."""

import json
import sqlite3
import subprocess
import time
import sys

from test_cli import Tracker, PLAN


class Recovery(Tracker):
    def test_retry_rejects_late_events(self):
        self.init()
        old = self.start("scope")
        stopped = ("block", "scope", "Worker stopped after timeout")
        self.call(*stopped, fail=True)
        self.call(*stopped, "--attempt", old["attempt"])
        self.call("retry", "scope", "New worker is available")
        new = self.start("scope")
        self.assertNotEqual(old["attempt"], new["attempt"])
        before = self.call("history")
        self.accept("scope", old, fail=True)
        self.call(*stopped, "--attempt", old["attempt"], fail=True)
        self.call("heartbeat", "scope", "--attempt", old["attempt"], fail=True)
        self.call("done", "scope", "Scope verified against plan", fail=True)
        self.assertEqual(before, self.call("history"))
        self.accept("scope", new)
        self.accept("scope", new, fail=True)

    def test_lost_worker_holds_slot_until_stopped(self):
        self.call("init", "codex", PLAN, "--slots", "1", "--models", "sol", "--stale-after", "1")
        self.finish("scope")
        job = self.start("build", "sol")
        self.call("heartbeat", "build", "--attempt", job["attempt"])
        time.sleep(1.1)
        view = self.call("reconcile")
        self.assertEqual(view["active"]["build"]["state"], "lost")
        self.assertNotIn("sources", view["next"])
        self.call("retry", "build", "Worker status unknown", fail=True)
        self.call("start", "sources", "sol", "worker-sources", fail=True)
        self.call("reopen", "scope", "Scope requires revision", fail=True)
        self.call("block", "build", "Worker confirmed stopped", "--attempt", job["attempt"])
        self.start("sources", "sol")

    def test_pause_and_resume(self):
        self.init()
        self.assertEqual(self.call("pause")["next"], {})
        self.call("start", "scope", "@current", "local", fail=True)
        self.assertIn("scope", self.call("resume")["next"])
        self.start("scope")
        for command in ("agents", "why", "cost", "audit", "status"):
            self.assertTrue(self.call(command))

    def test_evidence_bound_to_retry_and_input_revision(self):
        self.init()
        for key in ("scope", "sources", "build", "guide"):
            self.finish(key)
        test = self.start("checks")
        proof = self.proof("checks", test)
        self.accept("checks", test, fail=True)
        self.accept("checks", test, {}, fail=True)
        for bad in [
            {"attempt": "stale"},
            {"revision": "old"},
            {"exit_code": 1},
            {"exit_code": False},
            {"command": ""},
            {"output": " "},
        ]:
            with self.subTest(bad=bad):
                self.accept("checks", test, dict(proof, **bad), fail=True)
        self.accept("checks", test, proof)
        review = self.start("audit")
        good = self.proof("audit", review)
        for bad in ({"verdict": "fail"}, {"reviewer": ""}, {"revision": "old"}):
            self.accept("audit", review, dict(good, **bad), fail=True)
        self.accept("audit", review, good)
        self.call("reopen", "build", "Defect found in fixture")
        self.finish("build")
        self.finish("guide")
        new = self.start("checks")
        self.assertNotEqual(test["revision"], new["revision"])
        self.accept("checks", new, dict(proof, attempt=new["attempt"]), fail=True)
        self.accept("checks", new, self.proof("checks", new))
        self.assertIn("6/6", self.finish("audit")["bar"])

    def test_artifact_drift_revokes_completion(self):
        self.init(plan=self.plan(build={"writes": ["result.txt"]}))
        self.finish("scope")
        self.finish("sources")
        job = self.start("build")
        output = self.path / "result.txt"
        evidence = dict(self.proof("build", job), artifacts=["result.txt"])
        self.accept("build", job, evidence, fail=True)
        output.write_text("before")
        self.accept("build", job, evidence)
        for key in ("guide", "checks", "audit"):
            self.finish(key)
        output.write_text("edited")
        view = self.call("status")
        self.assertIn("build", view["stale"])
        self.assertIn("2/6", view["bar"])
        self.assertIn("build", self.call("reconcile")["next"])
        output.write_text("before")
        self.assertIn("2/6", self.call("status")["bar"])

    def race_branches(self):
        racers = [
            subprocess.Popen(
                self.cmd + ["start", key, "sol", "worker-" + key],
                cwd=self.path,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            for key in ("build", "sources")
        ]
        try:
            results = [p.communicate(timeout=15) for p in racers]
            self.assertEqual(sum(p.returncode == 0 for p in racers), 1, results)
            self.assertNotIn(b"Traceback", b"".join(err for out, err in results))
        finally:
            for p in racers:
                if p.poll() is None:
                    p.kill()
                    p.wait()
        view = self.call("status")
        self.assertEqual(len(view["active"]), 1)
        self.assertFalse(view["next"])
        return next(iter(view["active"].items()))

    def test_path_conflict_checked_inside_transaction(self):
        plan = self.plan(build={"writes": ["src"]}, sources={"writes": ["src/file.py"]})
        self.init("codex", "sol", plan=plan, slots="2")
        self.assertEqual(len(self.finish("scope")["next"]), 1)
        self.race_branches()

    def test_concurrent_start_last_slot(self):
        self.init("codex", "sol", slots="1")
        self.finish("scope")
        self.race_branches()

    def test_concurrent_start_last_budget(self):
        estimate = {"estimate_tokens": 70, "estimate_cost": 90}
        plan = self.plan(
            scope={"estimate_tokens": 1, "estimate_cost": 1}, build=estimate, sources=estimate
        )
        self.call(
            "init",
            "codex",
            plan,
            "--slots",
            "2",
            "--models",
            "sol",
            "--token-limit",
            "100",
            "--cost-limit",
            "100",
        )
        self.accept("scope", self.start("scope"), None, "--tokens", "1", "--cost", "1")
        key, job = self.race_branches()
        self.accept(key, job, None, "--tokens", "-1", fail=True)
        self.accept(key, job, None, "--tokens", "70", "--cost", "90")
        cost = self.call("cost")
        self.assertEqual(cost["tokens"]["actual"], 71)
        self.assertEqual(cost["cost"]["actual"], 91)
        self.call("reopen", key, "Another pass required")
        self.assertEqual(self.call("cost")["tokens"]["actual"], 71)

    def test_reject_invalid_plan_fields(self):
        for fields in (
            {"writes": ["../escape"]},
            {"writes": ["/tmp/file"]},
            {"estimate_tokens": True},
            {"estimate_cost": -1},
            {"state": "done"},
        ):
            with self.subTest(fields=fields):
                self.init(plan=self.plan(build=fields), fail=True)

    def test_legacy_read_only(self):
        self.init()
        with sqlite3.connect(self.path / "run.sqlite") as db:
            run = json.loads(db.execute("SELECT body FROM run").fetchone()[0])
            old = {k: run[k] for k in ("host", "config", "tasks", "models", "limit", "events")}
            db.execute("UPDATE run SET body=?", (json.dumps(old),))
        db.close()
        self.assertTrue(self.call("status"))
        self.call("start", "scope", "@current", "local", fail=True)

    def test_worker_identity_and_fresh_review(self):
        self.init("codex", "astra", "sol")
        self.finish("scope", "astra")
        old = self.start("build", "sol", "first-builder")
        self.call("block", "build", "Worker stopped after failure", "--attempt", old["attempt"])
        self.call("retry", "build", "Switch to a fresh worker")
        job = self.start("build", "sol")
        self.call("start", "sources", "sol", job["handle"], fail=True)
        self.accept("build", job)
        for key in ("sources", "guide"):
            self.finish(key, "sol")
        self.finish("checks", "astra")
        for used in ("worker-checks", "worker-build", "first-builder"):
            self.call("start", "audit", "astra", used, fail=True)
        self.assertTrue(self.finish("audit", "astra")["complete"])

    def test_lost_worker_reconfirmed_by_heartbeat(self):
        self.call("init", "codex", PLAN, "--slots", "0", "--stale-after", "2")
        job = self.start("scope")
        with sqlite3.connect(self.path / "run.sqlite") as db:
            run = json.loads(db.execute("SELECT body FROM run").fetchone()[0])
            run["tasks"]["scope"]["heartbeat"] -= 60
            db.execute("UPDATE run SET body=?", (json.dumps(run),))
        db.close()
        self.assertEqual(self.call("status")["active"]["scope"]["state"], "unconfirmed")
        self.call("handoff", "scope", fail=True)
        self.accept("scope", job, fail=True)
        self.call("reconcile")
        self.accept("scope", job, fail=True)
        self.call("heartbeat", "scope", "--attempt", job["attempt"])
        self.assertEqual(self.accept("scope", job)["done"], 1)

    def test_quota_failure_reroutes_retry(self):
        self.init("codex", "sol", "luna")
        self.finish("scope")
        job = self.start("build", "sol")
        self.call("block", "build", "Quota exceeded", "--attempt", job["attempt"], "--quota")
        view = self.call("retry", "build", "Use a different worker")
        self.assertEqual(view["next"]["build"][0], "luna")
        self.call("start", "build", "sol", "new-handle", fail=True)

    def test_modes_and_exclusive_resources(self):
        exclusive = {"resources": ["dev-server"]}
        self.init("codex", "sol", "astra", plan=self.plan(build=exclusive, sources=exclusive))
        self.finish("scope", "astra")
        for mode, expected in (
            ("economy", "sol"),
            ("quality", "astra"),
            ("speed", "sol"),
            ("balanced", "sol"),
        ):
            view = self.call("mode", mode)
            self.assertEqual(view["mode"], mode)
            self.assertEqual(view["next"]["sources"][0], expected)
            self.assertNotIn("build", view["next"])
        self.assertIsNone(self.call("handoff", "build")["attempt"])
        job = self.start("build", "sol")
        self.assertEqual(self.call("handoff", "build")["attempt"], job["attempt"])
        self.call("start", "sources", "sol", "distinct-worker", fail=True)

    def test_captured_test_evidence_is_explicit_and_preserved(self):
        self.init()
        for key in ("scope", "sources", "build", "guide"):
            self.finish(key)
        job = self.start("checks")
        base = ("check", "checks", "--attempt", job["attempt"], "--save")
        test = ("--exec", sys.executable, "-c")
        self.call(*base, "failed.json", *test, "raise SystemExit(9)", fail=True)
        failure = json.loads((self.path / "failed.json").read_text())
        self.assertEqual(failure["exit_code"], 9)
        self.call(*base, "failed.json", *test, "open('side-effect', 'w').close()", fail=True)
        self.assertFalse((self.path / "side-effect").exists())
        self.accept("checks", job, failure, fail=True)
        good = self.call(*base, "passed.json", *test, "print('Fixture checks passed')")
        self.assertEqual(good["output"], "Fixture checks passed")
        self.assertEqual(good["revision"], job["revision"])
        self.assertEqual(json.loads((self.path / "failed.json").read_text()), failure)
        self.call(
            "done",
            "checks",
            "Verified fixture exit status",
            "--attempt",
            job["attempt"],
            "--evidence",
            "passed.json",
        )

    def test_bounded_context_and_sanitized_status(self):
        self.init(plan=self.plan(build={"context": "x" * 5000}))
        self.finish("scope")
        job = self.start("build")
        handoff = self.call("handoff", "build")
        self.assertIn("context", handoff["truncated"])
        self.assertLessEqual(len(handoff["context"]), 2048)
        self.assertEqual([p["task"] for p in handoff["dependencies"]], ["scope"])
        view = self.call("block", "build", "Worker stopped\n\x1b[2J", "--attempt", job["attempt"])
        self.assertNotIn("\x1b", view["bar"])
        self.assertNotIn("\n", view["bar"])

    def test_signal_finished_requires_verification(self):
        self.init("codex", "astra")
        job = self.start("scope", "astra")
        base = ("signal", "scope", job["handle"])
        attempt = ("--attempt", job["attempt"])
        self.call("signal", "scope", "other-worker", "finished", *attempt, fail=True)
        self.call(*base, "lost", *attempt)
        view = self.call(*base, "running", *attempt, "--observed-model", "astra")
        self.assertEqual(view["active"]["scope"]["observed_model"], "astra")
        view = self.call(*base, "finished", *attempt)
        self.assertEqual(view["active"]["scope"]["state"], "awaiting verification")
        self.assertEqual(view["done"], 0)
        self.assertFalse(view["next"])
        self.call(*base, "finished", *attempt, fail=True)
        self.assertEqual(self.accept("scope", job)["done"], 1)

    def test_signal_model_mismatch_is_quarantined(self):
        self.init("codex", "astra", "sol", slots="1")
        job = self.start("scope", "astra")
        base = ("signal", "scope", job["handle"])
        attempt = ("--attempt", job["attempt"])
        view = self.call(*base, "running", *attempt, "--observed-model", "sol")
        self.assertEqual(view["active"]["scope"]["state"], "lost")
        self.assertEqual(view["active"]["scope"]["drift"], "sol")
        self.assertEqual(self.call("agents")["free"], 0)
        self.call(*base, "running", *attempt, "--observed-model", "astra", fail=True)
        self.call("heartbeat", "scope", *attempt, fail=True)
        self.accept("scope", job, fail=True)
        self.call(*base, "stopped", *attempt)
        self.assertEqual(self.call("agents")["free"], 1)

    def test_signal_quota_retries_are_bounded_and_charged(self):
        self.init("codex", "sol", "luna")
        self.finish("scope")
        job = self.start("build", "sol")
        base = ("signal", "build", job["handle"], "quota", "--retry", "1", "--tokens", "9")
        view = self.call(*base, "--attempt", job["attempt"])
        self.assertEqual(view["next"]["build"][0], "luna")
        replacement = self.start("build", "luna")
        self.call(*base, "--attempt", job["attempt"], fail=True)
        view = self.call(*base, "--attempt", replacement["attempt"])
        self.assertNotIn("build", view["next"])
        self.assertEqual(self.call("history")["tasks"]["build"]["state"], "blocked")
        self.assertEqual(self.call("cost")["tokens"]["actual"], 18)

    def test_changed_input_blocks_dispatched_test_and_handoff(self):
        self.init(plan=self.plan(build={"writes": ["input.txt"]}))
        source = self.path / "input.txt"
        source.write_text("initial")
        for key in ("scope", "sources", "build", "guide"):
            self.finish(key)
        job = self.start("checks")
        source.write_text("replacement")
        self.call("handoff", "checks", fail=True)
        self.call(
            "check",
            "checks",
            "--attempt",
            job["attempt"],
            "--save",
            "result.json",
            "--exec",
            sys.executable,
            "-c",
            "open('side-effect', 'w').close()",
            fail=True,
        )
        self.assertFalse((self.path / "side-effect").exists())
        self.accept("checks", job, self.proof("checks", job), fail=True)

    def test_refresh_does_not_silently_drop_busy_handles(self):
        self.init("codex", "astra")
        job = self.start("scope", "astra")
        state = self.call("refresh", "--slots", "0")
        self.assertIn("no longer selectable", state["bar"])
        self.assertEqual(state["active"]["scope"]["attempt"], job["attempt"])
        self.call("done", "scope", "x" * 24, "--attempt", job["attempt"], fail=True)
        self.accept("scope", job)
