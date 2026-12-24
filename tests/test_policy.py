import copy
import json
import sys
import unittest
from pathlib import Path


SKILL = Path(__file__).resolve().parents[1] / "src" / "model-orchestrator"
sys.path.insert(0, str(SKILL / "scripts"))
import policy


class Policy(unittest.TestCase):
    def setUp(self):
        self.state = {
            "host": "codex",
            "config": json.loads((SKILL / "routes.json").read_text()),
            "limit": 3,
            "models": ["gpt-sol", "gpt-astra", "gpt-terra", "gpt-luna"],
            "tasks": {
                "scope": {"role": "plan", "state": "pending", "needs": []},
                "build": {"role": "implement", "state": "pending", "needs": ["scope"]},
                "visual": {"role": "visual", "state": "pending", "needs": ["scope"]},
            },
        }
        self.build = self.state["tasks"]["build"]

    def reserve(self, key="build", model="gpt-sol"):
        task = self.state["tasks"][key]
        task["model"] = model
        policy.reserve(self.state, key)
        task["state"] = "active"

    def test_gate_priority_and_availability(self):
        for mode in policy.MODES:
            self.state["mode"] = mode
            self.assertEqual(policy.choose(self.state, "scope"), ("gpt-astra", "preferred"))
            self.state["unavailable"] = ["gpt-astra"]
            self.assertEqual(
                policy.choose(self.state, "scope"), ("@current", "solo (no eligible delegate)")
            )
            self.state["unavailable"] = []
        self.state["config"]["fallback"] = "stop"
        self.state["unavailable"] = ["gpt-astra"]
        self.assertEqual(policy.choose(self.state, "scope"), (None, "no eligible model"))

    def test_rankings_keep_verified_role_eligibility(self):
        self.assertEqual(policy.choose(self.state, "build"), ("gpt-sol", "preferred"))
        self.assertEqual(policy.choose(self.state, "visual"), ("gpt-terra", "preferred"))
        self.state["unavailable"] = ["gpt-sol"]
        self.assertEqual(policy.choose(self.state, "build"), ("gpt-luna", "alternative"))
        self.build["complexity"] = "high"
        self.assertEqual(policy.choose(self.state, "build"), ("gpt-astra", "alternative"))
        for mode, model in (
            ("economy", "gpt-luna"),
            ("quality", "gpt-astra"),
            ("speed", "gpt-luna"),
        ):
            self.state["mode"] = mode
            self.assertEqual(policy.choose(self.state, "build"), (model, mode))
            if mode != "quality":
                self.assertEqual(policy.choose(self.state, "visual"), ("gpt-terra", mode))
        self.state["mode"] = "economy"
        self.state["config"]["policy"]["economy_order"] = ["gpt-terra"]
        self.assertEqual(policy.choose(self.state, "build"), ("gpt-terra", "economy"))
        self.assertEqual(policy.choose(self.state, "visual"), ("gpt-terra", "economy"))

    def test_caps_and_lost_workers(self):
        self.assertEqual(policy.capacity(self.state), 3)
        self.reserve()
        self.reserve("scope", "@current")
        self.build["state"] = "lost"
        self.assertEqual(policy.capacity(self.state), 2)
        self.state["mode"] = "economy"
        self.assertEqual(policy.capacity(self.state), 0)
        self.state["config"]["policy"]["economy_max_workers"] = 2
        self.assertEqual(policy.capacity(self.state), 1)
        self.state["config"]["policy"]["economy_max_workers"] = None
        self.assertEqual(policy.capacity(self.state), 2)

    def test_overhead_and_pricing_used_for_eligible_models(self):
        self.state.update(mode="economy", cost_limit=3)
        self.build.update(estimate_tokens=3, complexity="low")
        settings = self.state["config"]["policy"]
        settings.update(
            overhead_tokens=4,
            cost_per_million_tokens={"gpt-sol": 999_999, "gpt-luna": 300_001, "@current": 1},
        )
        self.assertEqual(
            policy.choose(self.state, "build"),
            ("@current", "solo (low complexity and delegation overhead)"),
        )
        self.state["tasks"]["scope"].update(estimate_tokens=0, estimate_cost=0)
        self.reserve("scope", "@current")
        self.assertEqual(policy.choose(self.state, "build"), ("gpt-luna", "economy"))
        self.reserve(model="gpt-luna")
        self.assertEqual(policy.budget(self.state)["tokens"]["reserved"], 7)
        self.assertEqual(policy.budget(self.state)["cost"]["reserved"], 3)

    def test_holds_and_settlement_survive_retry(self):
        self.state.update(token_limit=100, cost_limit=50)
        self.build.update(estimate_tokens=60, estimate_cost=20)
        self.state["tasks"]["visual"].update(estimate_tokens=50, estimate_cost=5)
        self.reserve()
        self.assertEqual(policy.choose(self.state, "visual"), (None, "token budget exceeded"))
        self.build["state"] = "lost"
        self.assertEqual(policy.budget(self.state)["tokens"]["reserved"], 60)
        policy.settle(self.state, "build", 30, None)
        self.build["state"] = "pending"
        self.reserve()
        policy.settle(self.state, "build", 90, 7)
        with self.assertRaisesRegex(ValueError, "no unsettled"):
            policy.settle(self.state, "build", 90, 7)
        self.build["state"] = "done"
        token, cost = (policy.budget(self.state)[item] for item in ("tokens", "cost"))
        self.assertEqual(
            (token["actual"], token["estimated"], token["reserved"], token["remaining"]),
            (120, 0, 0, -20),
        )
        self.assertEqual(
            (cost["actual"], cost["estimated"], cost["unreported"], cost["remaining"]),
            (7, 20, 1, 23),
        )

    def test_unknown_and_failed_reservations(self):
        self.state["token_limit"] = 100
        self.build["model"] = "gpt-sol"
        before = copy.deepcopy(self.state)
        with self.assertRaisesRegex(ValueError, "missing token estimate"):
            policy.reserve(self.state, "build")
        self.assertEqual(self.state, before)
        self.state["token_limit"] = None
        self.reserve()
        before = copy.deepcopy(self.state)
        with self.assertRaisesRegex(ValueError, "nonnegative integer"):
            policy.settle(self.state, "build", 1, -1)
        self.assertEqual(self.state, before)
        policy.settle(self.state, "build", None, None)
        self.build["state"] = "blocked"
        self.state["token_limit"] = 100
        self.assertEqual(policy.choose(self.state, "visual"), (None, "unknown token usage"))
        self.assertEqual(policy.budget(self.state)["tokens"]["unknown"], 1)

    def test_handoff_contains_bounded_direct_evidence(self):
        long_path = "a" * 600
        self.build.update(
            goal="Build the fixture",
            criteria="Use a deterministic clock",
            context="x" * 4000,
            writes=["src/result.py", long_path],
        )
        self.state["tasks"]["scope"].update(
            state="done",
            note="Clock input is an ISO timestamp",
            proof={"paths": {"spec.md": "hash"}},
        )
        self.state["events"] = ["unrelated event"]
        before = copy.deepcopy(self.state)
        result = policy.handoff(self.state, "build")
        self.assertEqual(result["writes"], ["src/result.py"])
        self.assertEqual(result["criteria"], "Use a deterministic clock")
        self.assertEqual(len(result["context"]), 2048)
        self.assertEqual(
            result["dependencies"],
            [
                {
                    "task": "scope",
                    "evidence": "Clock input is an ISO timestamp",
                    "artifacts": ["spec.md"],
                }
            ],
        )
        self.assertEqual(set(result["truncated"]), {"context", "writes"})
        self.assertNotIn("events", result)
        policy.choose(self.state, "build")
        policy.capacity(self.state)
        policy.budget(self.state)
        self.assertEqual(self.state, before)

        self.build["criteria"] = ["a" * 300] * 13
        result = policy.handoff(self.state, "build")
        self.assertEqual(result["criteria"], ["a" * 256] * 12)
        self.assertIn("criteria", result["truncated"])

    def test_invalid_settings_fail_before_dispatch(self):
        policy.validate_config(self.state)
        for key, value in (("max_workers", 0), ("max_workers", True), ("fallback", "unknown")):
            with self.subTest(key=key, value=value):
                state = copy.deepcopy(self.state)
                state["config"][key] = value
                with self.assertRaises(ValueError):
                    policy.validate_config(state)
        for key, value in (
            ("overhead_tokens", -1),
            ("economy_max_workers", 0),
            ("cost_per_million_tokens", {"gpt-sol": True}),
            ("speed_order", "sol"),
        ):
            with self.subTest(key=key, value=value):
                state = copy.deepcopy(self.state)
                state["config"]["policy"][key] = value
                with self.assertRaises(ValueError):
                    policy.validate_config(state)
