"""Coordinate host-confirmed work. No API calls or implicit dispatch."""
import argparse
import json
import re
import sqlite3
import time
import sys
from pathlib import Path
from graphlib import TopologicalSorter

DEFAULT = Path(__file__).resolve().parents[1] / "routes.json"
GATES = {"plan","test","review"}
ROLES = GATES | {"implement","author","research","visual"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    def unique(items):
        require(len(dict(items)) == len(items), "duplicate JSON key")
        return dict(items)
    return json.loads(Path(path).read_text(encoding="utf8"), object_pairs_hook=unique)


def validate(plan):
    require(isinstance(plan,dict) and plan, "expected nonempty task map")
    for key,t in plan.items():
        require(re.fullmatch(r"[a-zA-Z0-9_-]+",key) and t["role"] in ROLES, "invalid task")
        require(isinstance(t["needs"],list) and set(t["needs"]) <= plan.keys(), "unknown dependency")
    graph = {k:t["needs"] for k,t in plan.items()}
    ancestors = {}
    for k in TopologicalSorter(graph).static_order():
        parents = set(graph[k])
        ancestors[k] = parents.union(*(ancestors[p] for p in parents))
        role = plan[k]["role"]
        if role == "plan":
            require(not parents, "plan must be a root")
        else:
            require(any(plan[p]["role"]=="plan" for p in ancestors[k]), "missing plan gate")
    reviews = [k for k in plan if plan[k]["role"]=="review"]
    require(len(reviews)==1, "one final review required")
    review = reviews[0]
    tests = {k for k in ancestors[review] if plan[k]["role"]=="test"}
    covered = set().union(*(ancestors[k] for k in tests))
    require(tests and covered | tests | {review} == set(plan), "all work must feed tests then review")


def route(s,role):
    rules = s["config"]["hosts"][s["host"]]
    order = rules.get(role,rules["gate" if role in GATES else "bulk"])
    require(isinstance(order,list) and all(isinstance(x,str) and x for x in order),"bad route")
    for i, family in enumerate(order):
        for model in s["models"]:
            if family.lower() in re.split("[-:/ ._]+",model.lower()) or family.lower()==model.lower():
                return model, "alternative" if i else "preferred"
    if s["config"]["fallback"]=="solo":
        return "@current","solo (no eligible delegate)"
    return None,"no eligible model"


def ready(s,k):
    t = s["tasks"][k]
    return t["state"]=="pending" and all(s["tasks"][p]["state"]=="done" for p in t["needs"])


def snapshot(s):
    tasks = s["tasks"]
    active = {k:t for k,t in tasks.items() if t["state"]=="active"}
    free = max(0,s["limit"]-sum(t["model"]!="@current" for t in active.values()))
    solo = not any(t["model"]=="@current" for t in active.values())
    proposals = {}
    blocks = [k+"="+t["note"] for k,t in tasks.items() if t["state"]=="blocked"]
    for k,t in tasks.items():
        if not ready(s,k):
            continue
        model,why = route(s,t["role"])
        if not model:
            blocks.append(k+"="+why)
        elif model=="@current" and solo:
            proposals[k] = [model,why]
            solo = False
        elif model!="@current" and free:
            proposals[k] = [model,why]
            free -= 1
    done = sum(t["state"]=="done" for t in tasks.values())
    total = len(tasks)
    count = 12*done//total
    phase = ",".join(sorted({tasks[k]["role"] for k in active or proposals}))
    running = ", ".join(k+"="+t["model"] for k,t in active.items())
    bar = (f"{s['run']} [{'█'*count}{'░'*(12-count)}] {done}/{total} | "
           f"{phase or ('complete' if done==total else 'blocked')} | "
           f"active {running or 'none'} | blockers {', '.join(blocks) or 'none'}")
    return {"run":s["run"],"bar":bar,"next":proposals,"version":len(s["events"]),"updated":s["events"][-1][0]}


def inventory(s,a):
    cfg = s["config"]
    cap = cfg["max_workers"]
    require(cap is None or (type(cap) is int and cap>0),"invalid max_workers")
    require(cfg["fallback"] in ("solo","stop") and a.slots>=0,"invalid fallback or capacity")
    s["limit"] = min(a.slots,cap or a.slots)
    s["models"] = a.models if s["limit"] else []
    for role in ROLES:
        route(s,role)


def change(s,a):
    cmd = a.cmd
    if cmd=="init":
        require(not s,"run exists")
        plan = read(a.plan)
        validate(plan)
        s.update(run=Path(a.db).stem,host=a.host,config=read(a.config),events=[],
                 tasks={k:dict(t,state="pending") for k,t in plan.items()})
        inventory(s,a)
    elif cmd=="refresh":
        inventory(s,a)
    else:
        t = s["tasks"][a.task]
        note = a.note.strip()
        require(note,"supply evidence or reason")
        if cmd=="start":
            require(ready(s,a.task),"not ready")
            model,why = route(s,t["role"])
            require(model and model==a.model,"use selected model or refresh inventory")
            active = [v["model"] for v in s["tasks"].values() if v["state"]=="active"]
            require("@current" not in active if model=="@current" else
                    len(active)-active.count("@current") < s["limit"],"capacity reached")
            t.update(state="active",model=model,route=why)
        elif cmd=="done":
            require(t["state"]=="active","task not active")
            t.update(state="done")
        elif cmd=="block":
            require(t["state"]=="active" or ready(s,a.task),"cannot block")
            t.update(state="blocked")
        elif cmd=="retry":
            require(t["state"]=="blocked","task not blocked")
            t.update(state="pending")
        elif cmd=="reopen":
            require(t["state"]=="done","expected completed work")
            affected = {a.task}
            for key in TopologicalSorter({k:v["needs"] for k,v in s["tasks"].items()}).static_order():
                if affected.intersection(s["tasks"][key]["needs"]):
                    affected.add(key)
            require(all(s["tasks"][k]["state"]!="active" for k in affected),"stop dependent workers first")
            for k in affected:
                s["tasks"][k].update(state="pending",note="invalidated by "+a.task)
        t["note"] = note
    s["events"].append([time.time(),cmd,vars(a)])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--json",action="store_true",help="emit JSON Lines for chat adapters")
    p.add_argument("--db",default=".orchestration/run.sqlite")
    sub = p.add_subparsers(dest="cmd",required=True)
    for name in ("init","refresh"):
        q = sub.add_parser(name,help="record verified delegation capacity and ordered model IDs")
        if name=="init":
            q.add_argument("host")
            q.add_argument("plan")
            q.add_argument("--config",default=str(DEFAULT))
        q.add_argument("--slots",required=True,type=int)
        q.add_argument("--models",nargs="*",default=[])
    for name in ("start","done","block","retry","reopen"):
        q = sub.add_parser(name)
        q.add_argument("task")
        if name=="start":
            q.add_argument("model")
        q.add_argument("note")
    for name in ("status","watch","history"):
        sub.add_parser(name)
    a = p.parse_args()
    db = Path(a.db)
    try:
        if a.cmd=="init":
            db.parent.mkdir(parents=True,exist_ok=True)
        else:
            require(db.is_file(),"run missing")
        conn = sqlite3.connect(db,timeout=10,isolation_level=None)
        previous = None
        while True:
            write = a.cmd not in ("status","watch","history")
            if write:
                conn.execute("BEGIN IMMEDIATE")
            if a.cmd=="init":
                conn.execute("CREATE TABLE IF NOT EXISTS run(id INTEGER PRIMARY KEY, body TEXT)")
            row = conn.execute("SELECT body FROM run WHERE id=1").fetchone()
            s = json.loads(row[0]) if row else {}
            require(s or a.cmd=="init","empty run")
            if s:
                s.setdefault("run",db.stem)
            if write:
                change(s,a)
            view = snapshot(s)
            if write:
                conn.execute("CREATE TABLE IF NOT EXISTS snapshots(seq INTEGER PRIMARY KEY, view TEXT)")
                conn.execute("INSERT INTO snapshots VALUES(?,?)",(view["version"],json.dumps(view)))
                conn.execute("INSERT OR REPLACE INTO run VALUES(1,?)",(json.dumps(s),))
                conn.commit()
            if a.cmd=="watch" and a.json and previous and view!=previous:
                for (payload,) in conn.execute("SELECT view FROM snapshots WHERE seq>? AND seq<=? ORDER BY seq",
                                               (previous["version"],view["version"])):
                    print(payload,flush=True)
            elif view!=previous:
                if a.json:
                    print(json.dumps(s if a.cmd=="history" else view,ensure_ascii=False),flush=True)
                elif a.cmd=="watch" and sys.stdout.isatty():
                    print("\r\033[2K"+view["bar"],end="",flush=True)
                elif a.cmd=="history":
                    print(json.dumps(s,indent=2))
                else:
                    print(view["bar"],flush=True)
                    print("Next",json.dumps(view["next"]),time.strftime("%Y-%m-%d %H:%M:%S UTC",time.gmtime(view["updated"])),flush=True)
            if a.cmd!="watch" or all(t["state"]=="done" for t in s["tasks"].values()):
                if a.cmd=="watch" and sys.stdout.isatty() and not a.json:
                    print()
                return
            previous = view
            time.sleep(1)
    except (ValueError,KeyError,TypeError,AttributeError,OSError,sqlite3.Error) as e:
        p.error(str(e))
    except KeyboardInterrupt:
        return


if __name__=="__main__":
    main()
