"""Offline scheduling exercise. No model calls, token measurements or pricing claims."""

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src/model-orchestrator/scripts"))
import route


def benchmark(host, mode, n):
    inventory = {
        "codex": ["astra", "sol", "terra", "luna"],
        "claude": ["opus", "sonnet", "fable"],
        "antigravity": ["neon", "helium"],
    }[host]
    plan = {
        f"item-{i}": dict(
            role=("research", "visual", "implement", "author")[i % 4],
            state="pending",
            needs=[],
            estimate_tokens=100,
        )
        for i in range(n)
    }
    state = dict(
        host=host,
        mode=mode,
        limit=4,
        config=route.read(route.DEFAULT),
        models=inventory,
        tasks=plan,
        paused=False,
        unavailable=[],
        token_limit=None,
        cost_limit=None,
    )
    route.policy.validate_config(state)
    start = time.perf_counter()
    waves, assignments = 0, {}
    while any(t["state"] == "pending" for t in plan.values()):
        batch, _ = route.recommendations(state, set())
        if not batch:
            raise RuntimeError("scheduling stalled")
        waves += 1
        for key, (model, _) in batch.items():
            assignments[model] = assignments.get(model, 0) + 1
            plan[key]["state"] = "done"
    return dict(
        host=host,
        mode=mode,
        tasks=n,
        waves=waves,
        assignments=assignments,
        scheduler_ms=round((time.perf_counter() - start) * 1000, 2),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tasks", type=int, default=16)
    args = parser.parse_args()
    if not 1 <= args.tasks <= 500:
        parser.error("choose 1–500 tasks")
    for host in ("codex", "antigravity", "claude"):
        for mode in route.MODES:
            print(json.dumps(benchmark(host, mode, args.tasks)))
