"""Read trusted host observations from JSON Lines. Never execute worker content."""

import argparse
import json
import sqlite3
import sys
from pathlib import Path

import route

FIELDS = {
    "run_id",
    "host",
    "task",
    "attempt",
    "handle",
    "signal",
    "sequence",
    "observed_model",
    "tokens",
    "cost",
}


def apply(db, event, retry):
    route.require(isinstance(event, dict) and event.keys() <= FIELDS, "invalid observation fields")
    seq = event["sequence"]
    route.require(type(seq) is int and seq >= 1, "sequence must start at one")
    for key in FIELDS - {"sequence", "tokens", "cost"}:
        if key == "observed_model" and key not in event:
            continue
        value = event[key]
        route.require(isinstance(value, str) and value and value.isprintable(), "invalid " + key)
    route.require(
        event["signal"] in ("running", "finished", "quota", "lost", "stopped"), "unknown signal"
    )
    route.require(Path(db).is_file(), "missing run")
    conn = sqlite3.connect(db, timeout=10, isolation_level=None)
    try:
        conn.execute("BEGIN IMMEDIATE")
        state = json.loads(conn.execute("SELECT body FROM run WHERE id=1").fetchone()[0])
        route.require(
            state["run_id"] == event["run_id"] and state["host"] == event["host"],
            "wrong run or host",
        )
        last = state.setdefault("observations", {}).get(event["attempt"])
        if last and last["sequence"] == seq and last == event:
            return {"duplicate": True, "version": len(state["events"])}
        route.require(seq > (last or {}).get("sequence", 0), "out-of-order or conflicting signal")
        args = argparse.Namespace(
            cmd="signal",
            retry=retry,
            **dict({"tokens": None, "cost": None, "observed_model": None}, **event),
        )
        route.change(state, args)
        state["observations"][event["attempt"]] = event
        view = route.snapshot(state)
        route.persist(conn, state, view)
        return view
    finally:
        conn.close()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", default=".orchestration/run.sqlite")
    p.add_argument("--retry", type=int, default=0, choices=range(6))
    args = p.parse_args()
    errors = 0
    for line in sys.stdin:
        try:
            response = apply(args.db, json.loads(line), args.retry)
        except (KeyError, ValueError, TypeError, OSError, sqlite3.Error) as error:
            response = {"error": route.clean(error)}
            errors += 1
        print(json.dumps(response), flush=True)
    return int(errors > 0)


if __name__ == "__main__":
    sys.exit(main())
