"""Coordinate host-confirmed work. No API calls or implicit dispatch."""

import argparse
import json
import re
import sqlite3
import time
import sys
from pathlib import Path
from graphlib import TopologicalSorter

import copy
import uuid
import hashlib
import subprocess

sys.path.insert(0, str(Path(__file__).resolve().parent))
import policy
import proof

DEFAULT = Path(__file__).resolve().parents[1] / "routes.json"
GATES = {"plan", "test", "review"}
ROLES = GATES | {"implement", "author", "research", "visual"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    def unique(items):
        require(len(dict(items)) == len(items), "duplicate JSON key")
        return dict(items)

    def invalid(value):
        raise ValueError("invalid JSON number " + value)

    return json.loads(
        Path(path).read_text(encoding="utf8"), object_pairs_hook=unique, parse_constant=invalid
    )


def validate(plan):
    require(isinstance(plan, dict) and plan, "expected nonempty task map")
    for key, t in plan.items():
        require(re.fullmatch(r"[a-zA-Z0-9_-]+", key) and t["role"] in ROLES, "invalid task")
        require(
            isinstance(t["needs"], list) and set(t["needs"]) <= plan.keys(), "unknown dependency"
        )
    graph = {k: t["needs"] for k, t in plan.items()}
    ancestors = {}
    for k in TopologicalSorter(graph).static_order():
        parents = set(graph[k])
        ancestors[k] = parents.union(*(ancestors[p] for p in parents))
        role = plan[k]["role"]
        if role == "plan":
            require(not parents, "plan must be a root")
        else:
            require(any(plan[p]["role"] == "plan" for p in ancestors[k]), "missing plan gate")
    reviews = [k for k in plan if plan[k]["role"] == "review"]
    require(len(reviews) == 1, "one final review required")
    review = reviews[0]
    tests = {k for k in ancestors[review] if plan[k]["role"] == "test"}
    covered = set().union(*(ancestors[k] for k in tests))
    require(
        tests and covered | tests | {review} == set(plan), "all work must feed tests then review"
    )


VERSION = "1.0.0"
LIVE = ("active", "lost")
MODES = ("balanced", "economy", "quality", "speed")
PLAN_FIELDS = {
    "role",
    "needs",
    "goal",
    "criteria",
    "context",
    "writes",
    "estimate_tokens",
    "estimate_cost",
    "complexity",
    "resources",
}
READ = {"status", "audit", "history", "agents", "why", "cost", "handoff", "watch", "dashboard"}


def clean(value):
    return "".join(c if c.isprintable() else " " for c in str(value))


def validate_plan(plan):
    validate(plan)
    for t in plan.values():
        require(set(t) <= PLAN_FIELDS, "unexpected runtime or unknown plan field")
        require(len(t["needs"]) == len(set(t["needs"])), "duplicate dependency")
        for field in ("estimate_cost", "estimate_tokens"):
            require(field not in t or type(t[field]) is int and t[field] >= 0, "invalid estimate")
        criteria = t.get("criteria", "")
        require(
            isinstance(criteria, str)
            or isinstance(criteria, list)
            and all(isinstance(x, str) for x in criteria),
            "invalid criteria",
        )
        require(
            t.get("complexity", "normal") in ("low", "normal", "medium", "high"),
            "invalid complexity",
        )
        for field in ("context", "goal"):
            require(isinstance(t.get(field, ""), str), "goal, context and criteria must be strings")
        resources = t.get("resources", [])
        require(
            isinstance(resources, list)
            and all(isinstance(x, str) and x.strip() for x in resources),
            "resources must be a list of exclusive resource names",
        )
        proof.validate_task(t)


def inventory(s, a):
    require(s["config"].get("fallback") in ("solo", "stop"), "invalid fallback")
    cap = s["config"].get("max_workers")
    require(cap is None or type(cap) is int and cap > 0, "invalid max_workers")
    require(a.slots >= 0, "invalid slot count")
    require(
        len(a.models) == len(set(a.models))
        and all(x.strip() and x.isprintable() and x != "@current" for x in a.models),
        "invalid model inventory",
    )
    s.update(
        limit=min(a.slots, s["config"].get("max_workers") or a.slots),
        models=a.models if a.slots else [],
        unavailable=a.unavailable,
    )
    policy.validate_config(s)


def downstream(s, keys):
    affected = set(keys)
    graph = {k: t["needs"] for k, t in s["tasks"].items()}
    for k in TopologicalSorter(graph).static_order():
        if affected.intersection(graph[k]):
            affected.add(k)
    return affected


def invalidate(s, keys):
    affected = downstream(s, keys)
    require(
        not any(s["tasks"][k]["state"] in LIVE for k in affected),
        "confirm affected workers stopped before invalidating",
    )
    for k in affected:
        t = s["tasks"][k]
        s["tasks"][k] = {**{f: t[f] for f in PLAN_FIELDS if f in t}, "state": "pending"}
    return sorted(affected)


def ready(s, k):
    t = s["tasks"][k]
    return t["state"] == "pending" and all(s["tasks"][p]["state"] == "done" for p in t["needs"])


def eligible(s, k):
    if s["paused"]:
        return None, "paused"
    if not ready(s, k):
        return None, "task not ready"
    t = s["tasks"][k]
    model, reason = policy.choose(s, k)
    if not model:
        return None, reason
    for key, other in s["tasks"].items():
        if other["state"] not in LIVE:
            continue
        if proof.conflicts(t, other) or set(t.get("resources", [])).intersection(
            other.get("resources", [])
        ):
            return None, "resource conflict with " + key
        if model == "@current" and other["model"] == model:
            return None, "coordinator busy"
    if model != "@current" and policy.capacity(s) < 1:
        return None, "worker capacity reached"
    return model, reason


def recommendations(s, invalid):
    # Reserve hypothetical assignments on a copy to avoid overpromising a batch.
    shadow = copy.deepcopy({k: v for k, v in s.items() if k != "events"})
    proposals, waiting = {}, {}
    for k, t in shadow["tasks"].items():
        if not ready(shadow, k):
            continue
        if k in invalid:
            waiting[k] = "dependency changed"
            continue
        model, why = eligible(shadow, k)
        if not model:
            waiting[k] = why
            continue
        t.update(model=model, attempt="proposal-" + k)
        policy.reserve(shadow, k)
        t["state"] = "active"
        proposals[k] = [model, why]
    return proposals, waiting


def overdue(s, t):
    return (
        t["state"] == "active"
        and not t.get("reported")
        and time.time() - t["heartbeat"] >= s["stale_after"]
    )


def snapshot(s):
    tasks = s["tasks"]
    if s.get("schema") != 1:
        return dict(
            run=s["run"],
            bar="Legacy unverified run. Read history and start a fresh run.",
            next={},
            version=len(s["events"]),
            updated=s["events"][-1][0],
            complete=False,
        )
    stale = proof.stale(s)
    invalid = downstream(s, stale)
    proposals, waiting = recommendations(s, invalid)
    active = {}
    blocks = ["changed output " + k for k in stale]
    for k, t in tasks.items():
        if t["state"] in LIVE:
            record = {
                f: t[f]
                for f in ("attempt", "model", "handle", "revision", "state", "heartbeat", "started")
            }
            record.update(observed_model=t.get("observed_model"), drift=t.get("drift"))
            if t["model"] != "@current" and (
                t["model"] not in s["models"] or t["model"] in s["unavailable"]
            ):
                blocks.append(k + " no longer selectable for new work; check current handle")
            if t.get("drift"):
                blocks.append(k + " model mismatch: " + str(t["drift"]))
            if t.get("reported"):
                record["state"] = "awaiting verification"
            if overdue(s, t):
                record["state"] = "unconfirmed"
            if record["state"] != "active":
                blocks.append(k + " needs reconciliation")
            active[k] = record
        elif t["state"] == "blocked":
            blocks.append(k + "=" + t["note"])
    if s["paused"]:
        blocks.append("dispatch paused")
    blocks.extend(
        k + "=" + v
        for k, v in waiting.items()
        if v not in ("worker capacity reached", "coordinator busy", "paused")
    )
    done = sum(t["state"] == "done" and k not in invalid for k, t in tasks.items())
    total = len(tasks)
    count = 12 * done // total
    phase = ",".join(sorted({tasks[k]["role"] for k in active or proposals}))
    phase = phase or ("complete" if done == total else "paused" if s["paused"] else "blocked")
    running = ", ".join(k + "=" + t["model"] for k, t in active.items() if t["state"] == "active")
    bar = (
        f"{s['run']} [{'█' * count}{'░' * (12 - count)}] {done}/{total} | {phase} | "
        f"active {running or 'none'} | blockers {', '.join(blocks) or 'none'}"
    )
    return dict(
        run=s["run"],
        run_id=s["run_id"],
        host=s["host"],
        bar=clean(bar),
        next=proposals,
        waiting=waiting,
        version=len(s["events"]),
        updated=s["events"][-1][0],
        mode=s["mode"],
        active=active,
        stale=stale,
        blocked=blocks,
        paused=s["paused"],
        done=done,
        total=total,
        complete=done == total,
        phase=phase,
        budget=policy.budget(s),
        retries=sum(event[1] == "retry" or bool(event[2].get("requeued")) for event in s["events"]),
    )


def require_attempt(t, a):
    require(t["state"] in LIVE and a.attempt == t["attempt"], "missing or superseded attempt")


def change(s, a):
    now = time.time()
    cmd = a.cmd
    event = vars(a).copy()
    if cmd == "init":
        require(not s, "run exists")
        plan = read(a.plan)
        validate_plan(plan)
        require(a.stale_after > 0, "invalid stale threshold")
        s.update(
            schema=1,
            run=Path(a.db).stem,
            run_id=uuid.uuid4().hex,
            host=a.host,
            ledger=str(Path(a.db).resolve()),
            root=str(Path.cwd().resolve()),
            config=read(a.config),
            events=[],
            paused=False,
            mode=a.mode,
            token_limit=a.token_limit,
            cost_limit=a.cost_limit,
            stale_after=a.stale_after,
            tasks={k: dict(t, state="pending") for k, t in plan.items()},
        )
        inventory(s, a)
    elif cmd == "signal":
        # The host adapter provides observations, never authorization to accept work.
        t = s["tasks"][a.task]
        require_attempt(t, a)
        require(t["handle"] == a.handle, "worker mismatch")
        require(not t.get("reported"), "result already awaits verification")
        require(not a.observed_model or a.observed_model.isprintable(), "invalid model observation")
        if (
            a.signal not in ("quota", "stopped")
            and a.observed_model
            and t["model"] != "@current"
            and a.observed_model != t["model"]
        ):
            t.update(state="lost", drift=a.observed_model)
            event["mismatch"] = True
        elif a.signal == "lost":
            t["state"] = "lost"
        elif a.signal in ("stopped", "quota"):
            policy.settle(s, a.task, a.tokens, a.cost)
            if (
                a.signal == "quota"
                and t["model"] != "@current"
                and t["model"] not in s["unavailable"]
            ):
                s["unavailable"].append(t["model"])
            t.update(state="blocked", note=a.signal + " confirmed by host")
            if (
                a.retry
                and sum(
                    e[1] == "signal" and e[2].get("requeued") and e[2].get("task") == a.task
                    for e in s["events"]
                )
                < a.retry
            ):
                s["tasks"][a.task] = {
                    **{f: t[f] for f in PLAN_FIELDS if f in t},
                    "state": "pending",
                }
                event["requeued"] = True
        else:
            require(not t.get("drift"), "stop mismatched worker first")
            t.update(state="active", heartbeat=now, reported=a.signal == "finished")
            if a.observed_model:
                t["observed_model"] = a.observed_model
    elif cmd == "refresh":
        inventory(s, a)
    elif cmd in ("pause", "resume", "reconcile"):
        if cmd != "reconcile":
            s["paused"] = cmd == "pause"
        for t in s["tasks"].values():
            if overdue(s, t):
                t["state"] = "lost"
        stale = proof.stale(s)
        if stale and not any(s["tasks"][k]["state"] in LIVE for k in downstream(s, stale)):
            event["invalidated"] = invalidate(s, stale)
    elif cmd in ("mode", "economy"):
        s["mode"] = getattr(a, "mode", "economy")
    elif cmd == "limits":
        require(a.token_limit is not None or a.cost_limit is not None, "supply a limit")
        for name in ("token_limit", "cost_limit"):
            value = getattr(a, name)
            if value is not None:
                require(value >= -1, "negative limit")
                s[name] = None if value == -1 else value
        policy.validate_config(s)
    else:
        k = a.task
        t = s["tasks"][k]
        note = getattr(a, "note", "").strip()
        if cmd == "start":
            require(k not in downstream(s, proof.stale(s)), "changed prerequisite")
            model, why = eligible(s, k)
            require(model, why)
            require(model == a.model, "unexpected model, refresh inventory")
            require(
                a.handle.strip() and a.handle == a.handle.strip() and a.handle.isprintable(),
                "confirmed worker handle required",
            )
            require(
                not any(
                    x["state"] in LIVE and x["handle"] == a.handle for x in s["tasks"].values()
                ),
                "worker already assigned",
            )
            if t["role"] == "review" and model != "@current":
                require(
                    not any(
                        evt.get("handle") == a.handle
                        and s["tasks"][evt["task"]]["role"] not in ("plan", "review")
                        for _, op, evt in s["events"]
                        if op == "start"
                    ),
                    "need fresh reviewer",
                )
            t.update(
                model=model,
                handle=a.handle,
                route=why,
                attempt=uuid.uuid4().hex,
                revision=proof.revision(s, k),
                started=now,
                heartbeat=now,
            )
            t["input_revision"] = t["revision"]
            policy.reserve(s, k)
            t["state"] = "active"
            event.update(attempt=t["attempt"], revision=t["revision"], route=why)
        elif cmd == "heartbeat":
            require_attempt(t, a)
            require(
                not t.get("drift") and not t.get("reported"),
                "stop mismatched worker or collect result",
            )
            t.update(heartbeat=now, state="active", reported=False)
        elif cmd == "done":
            require_attempt(t, a)
            require(t["state"] == "active" and not overdue(s, t), "reconfirm worker with heartbeat")
            require(
                len(note) >= 12 and len(set(note.casefold().strip())) >= 4,
                "meaningful result required",
            )
            evidence = read(a.evidence) if a.evidence else None
            require(evidence is None or isinstance(evidence, dict), "invalid proof document")
            require(t["revision"] == proof.revision(s, k), "revision changed")
            t["proof"] = proof.verify(s, k, note, evidence)
            policy.settle(s, k, a.tokens, a.cost)
            t.update(state="done", note=note, finished=now)
            require(k not in downstream(s, proof.stale(s)), "stale inputs or outputs")
            event["proof"] = t["proof"]
        elif cmd == "block":
            require(note, "state a reason")
            if t["state"] in LIVE:
                require_attempt(t, a)
                policy.settle(s, k, a.tokens, a.cost)
                if a.quota and t["model"] != "@current" and t["model"] not in s["unavailable"]:
                    s["unavailable"].append(t["model"])
            else:
                require(ready(s, k) and not a.attempt and not a.quota, "task not active or ready")
            t.update(state="blocked", note=note)
        elif cmd == "retry":
            require(t["state"] == "blocked" and note, "only stopped, blocked work can retry")
            s["tasks"][k] = {**{f: t[f] for f in PLAN_FIELDS if f in t}, "state": "pending"}
        elif cmd == "reopen":
            require(t["state"] == "done" and note, "expected completed work and reason")
            event["invalidated"] = invalidate(s, [k])
        else:
            raise ValueError("unknown operation")
    s["events"].append([now, cmd, event])


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--version", action="version", version=VERSION)
    p.add_argument("--json", action="store_true", help="machine-readable result or JSON Lines")
    p.add_argument("--db", default=".orchestration/run.sqlite")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("init", "refresh", "limits"):
        q = sub.add_parser(name)
        if name == "init":
            q.add_argument("host")
            q.add_argument("plan")
            q.add_argument("--config", default=str(DEFAULT))
            q.add_argument("--mode", choices=MODES, default="balanced")
            q.add_argument("--stale-after", type=int, default=900)
        if name != "refresh":
            q.add_argument("--token-limit", type=int)
            q.add_argument("--cost-limit", type=int, help="microUSD")
        if name != "limits":
            q.add_argument("--slots", type=int, required=True)
            q.add_argument("--models", nargs="*", default=[])
            q.add_argument("--unavailable", nargs="*", default=[])
    for name in ("start", "done", "block", "retry", "reopen", "heartbeat", "handoff", "check"):
        q = sub.add_parser(name)
        q.add_argument("task")
        if name == "start":
            q.add_argument("model")
            q.add_argument("handle")
        if name in ("done", "block", "retry", "reopen"):
            q.add_argument("note")
        if name in ("heartbeat", "done", "block", "check"):
            q.add_argument("--attempt", required=name != "block")
        if name in ("done", "block"):
            q.add_argument("--tokens", type=int)
            q.add_argument("--cost", type=int)
        if name == "done":
            q.add_argument("--evidence")
        if name == "block":
            q.add_argument("--quota", action="store_true")
        if name == "check":
            q.add_argument("--save", required=True)
            q.add_argument("--timeout", type=int, default=120)
            q.add_argument("--exec", dest="argv", nargs=argparse.REMAINDER, required=True)
    q = sub.add_parser("signal", help="apply a host-confirmed worker observation")
    q.add_argument("task")
    q.add_argument("handle")
    q.add_argument("signal", choices=("running", "finished", "lost", "stopped", "quota"))
    q.add_argument("--attempt", required=True)
    q.add_argument("--observed-model")
    q.add_argument("--retry", type=int, default=0, choices=range(0, 6))
    q.add_argument("--tokens", type=int)
    q.add_argument("--cost", type=int)
    sub.add_parser("mode").add_argument("mode", choices=MODES)
    for name in sorted(READ - {"handoff"} | {"pause", "resume", "reconcile", "economy"}):
        sub.add_parser(name)
    return p


def capture(s, a):
    t = s["tasks"][a.task]
    require_attempt(t, a)
    require(
        t["role"] == "test"
        and t["state"] == "active"
        and not overdue(s, t)
        and not t.get("reported"),
        "need active test",
    )
    require(a.argv and a.timeout > 0, "provide explicit test argv")
    require(Path.cwd().resolve() == Path(s["root"]), "run check from the project root")
    require(a.task not in downstream(s, proof.stale(s)), "changed prerequisites")
    # Only execute the command the operator supplied, never text from a plan.
    with open(a.save, "x", encoding="utf8") as f:
        proc = subprocess.run(
            a.argv,
            cwd=s["root"],
            timeout=a.timeout,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
        )
        report = dict(
            attempt=t["attempt"],
            revision=t["revision"],
            command=subprocess.list2cmdline(a.argv),
            exit_code=proc.returncode,
            output=proc.stdout.decode("utf8", "replace").strip()[-3000:]
            or "Command returned without output",
            output_sha256=hashlib.sha256(proc.stdout).hexdigest(),
        )
        json.dump(report, f, indent=2)
    require(proc.returncode == 0, "test failed, evidence saved")
    return report


def result(s, a, v):
    if a.cmd == "history":
        return s
    if a.cmd == "audit":
        return {"status": v, "tasks": s["tasks"], "events": s["events"]}
    if a.cmd == "cost":
        return v["budget"]
    if a.cmd == "agents":
        return {
            "active": v["active"],
            "inventory": s["models"],
            "unavailable": s["unavailable"],
            "free": policy.capacity(s),
        }
    if a.cmd == "why":
        return {
            "host": s["host"],
            "mode": s["mode"],
            "routes": s["config"]["hosts"][s["host"]],
            "next": v["next"],
            "waiting": v["waiting"],
            "unavailable": s["unavailable"],
            "assigned": {k: t["route"] for k, t in s["tasks"].items() if "route" in t},
        }
    if a.cmd == "handoff":
        t = s["tasks"][a.task]
        require(
            a.task not in downstream(s, v["stale"])
            and (
                (t["state"] == "active" and not overdue(s, t) and not t.get("reported"))
                or eligible(s, a.task)[0]
            ),
            "no eligible handoff",
        )
        return dict(
            policy.handoff(s, a.task), revision=proof.revision(s, a.task), attempt=t.get("attempt")
        )
    if a.cmd == "check":
        return capture(s, a)
    return v


def draw(v):
    lines = [v["bar"], "Mode " + v["mode"] + " | retries " + str(v["retries"])]
    for k, t in v["active"].items():
        lines.append(
            f"{k}  {t['model']}  {t['state']}  last signal {int(time.time() - t['heartbeat'])}s ago"
        )
    for k, values in v["budget"].items():
        lines.append(k + " " + str(values))
    lines.append("Next " + json.dumps(v["next"]))
    print("\033[2J\033[H" + "\n".join(map(clean, lines)), end="\n", flush=True)


def persist(conn, s, v):
    conn.execute("CREATE TABLE IF NOT EXISTS snapshots(seq INTEGER PRIMARY KEY, view TEXT)")
    conn.execute("INSERT INTO snapshots VALUES(?,?)", (v["version"], json.dumps(v)))
    conn.execute("INSERT OR REPLACE INTO run VALUES(1,?)", (json.dumps(s),))
    conn.commit()


def run(conn, a):
    write = a.cmd not in READ and a.cmd != "check"
    if write:
        conn.execute("BEGIN IMMEDIATE")
    if a.cmd == "init":
        conn.execute("CREATE TABLE IF NOT EXISTS run(id INTEGER PRIMARY KEY, body TEXT)")
    previous = None
    while True:
        row = conn.execute("SELECT body FROM run WHERE id=1").fetchone()
        s = json.loads(row[0]) if row else {}
        require(s or a.cmd == "init", "empty run")
        if s:
            s.setdefault("run", Path(a.db).stem)
            require(
                s.get("schema") == 1 or a.cmd in ("history", "status"), "legacy run is read-only"
            )
        if write:
            change(s, a)
        v = snapshot(s)
        if write:
            persist(conn, s, v)
        watching = a.cmd in ("dashboard", "watch")
        if a.cmd == "dashboard" and not a.json and sys.stdout.isatty():
            draw(v)
        elif v != previous:
            if a.json and previous and previous["version"] < v["version"]:
                for (payload,) in conn.execute(
                    "SELECT view FROM snapshots WHERE seq>? AND seq<? ORDER BY seq",
                    (previous["version"], v["version"]),
                ):
                    print(payload, flush=True)
            out = result(s, a, v)
            if a.json or out is not v:
                print(json.dumps(out, indent=None if a.json else 2), flush=True)
            elif watching and sys.stdout.isatty():
                print("\r\033[2K" + v["bar"], end="", flush=True)
            else:
                print(v["bar"], flush=True)
                print(
                    "Next",
                    json.dumps(v["next"]),
                    time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(v["updated"])),
                )
                for k, t in v.get("active", {}).items():
                    print(k, t["state"], "attempt", t["attempt"], "revision", t["revision"])
                sys.stdout.flush()
        if not watching or v["complete"]:
            if watching and sys.stdout.isatty() and not a.json:
                print()
            return
        previous = v
        time.sleep(1)


def main():
    p = parser()
    a = p.parse_args()
    db = Path(a.db)
    try:
        if a.cmd == "init":
            db.parent.mkdir(parents=True, exist_ok=True)
        else:
            require(db.is_file(), "run missing")
        conn = sqlite3.connect(db, timeout=10, isolation_level=None)
        try:
            run(conn, a)
        finally:
            conn.close()
    except (
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        OSError,
        sqlite3.Error,
        subprocess.TimeoutExpired,
    ) as exc:
        p.error(clean(exc))
    except KeyboardInterrupt:
        return


if __name__ == "__main__":
    main()
