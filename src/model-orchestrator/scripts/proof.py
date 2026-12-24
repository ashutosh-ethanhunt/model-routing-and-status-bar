"""Validate completion receipts and track workspace output revisions."""

import hashlib
import json
import re
import stat
import unicodedata
from graphlib import TopologicalSorter
from pathlib import Path, PureWindowsPath


GATES = {"test", "review"}
PLACEHOLDERS = {
    "ack",
    "checked",
    "complete",
    "completed",
    "done",
    "finished",
    "fixed",
    "lgtm",
    "na",
    "none",
    "ok",
    "okay",
    "pass",
    "passed",
    "ready",
    "success",
    "succeeded",
    "tested",
    "verified",
    "works",
    "yes",
}


def _paths(value, field):
    if not isinstance(value, list):
        raise ValueError(f"{field} must be a list of workspace-relative paths")
    seen = set()
    for name in value:
        if (
            not isinstance(name, str)
            or "\\" in name
            or ":" in name
            or "\x00" in name
            or any(not part or part.endswith((".", " ")) for part in name.split("/"))
            or PureWindowsPath(name).is_reserved()
        ):
            raise ValueError(f"{field} has an invalid workspace-relative path: {name!r}")
        if name.split("/", 1)[0].casefold() == ".orchestration":
            raise ValueError(f"{field} cannot include orchestrator data: {name!r}")
        if name in seen:
            raise ValueError(f"{field} has a duplicate path: {name!r}")
        seen.add(name)
    return value


def validate_task(task):
    """Validate the optional write footprint in a task declaration."""
    _paths(task.get("writes", []), "writes")


def _within(path, parent):
    return path == parent or path.startswith(parent + "/")


def _overlap(left, right):
    return _within(left, right) or _within(right, left)


def conflicts(task, other):
    """Check declared write paths for equality or directory containment."""
    left = [unicodedata.normalize("NFC", name).casefold() for name in task.get("writes", ())]
    right = [unicodedata.normalize("NFC", name).casefold() for name in other.get("writes", ())]
    return any(_overlap(a, b) for a in left for b in right)


def _digest(value):
    data = json.dumps(value, sort_keys=True, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(data).hexdigest()


def _ancestors(tasks, key):
    pending = list(tasks[key]["needs"])
    found = set()
    while pending:
        dependency = pending.pop()
        if dependency not in found:
            found.add(dependency)
            pending.extend(tasks[dependency]["needs"])
    return sorted(found)


def revision(state, key):
    """Return the input revision for a task whose dependencies are complete."""
    tasks = state["tasks"]
    ancestors = _ancestors(tasks, key)
    inputs = {}
    for name in ancestors:
        dependency = tasks[name]
        if dependency["state"] != "done" or not dependency.get("proof"):
            raise ValueError(f"dependency {name!r} has no completed proof")
        inputs[name] = dependency["proof"]["revision"]

    if tasks[key]["role"] in GATES:
        # A later write may replace earlier output outside this gate's graph.
        ancestor_paths = [
            (path, tasks[name]["proof"]["sequence"])
            for name in ancestors
            for path in tasks[name]["proof"]["paths"]
        ]
        for name, task in tasks.items():
            if name == key or name in inputs or task["state"] != "done" or not task.get("proof"):
                continue
            proof = task["proof"]
            overlap = any(
                proof["sequence"] > seq and _overlap(path, written)
                for path, seq in ancestor_paths
                for written in proof["writes"]
            )
            if overlap and key not in _ancestors(tasks, name):
                inputs[name] = proof["revision"]

    return _digest({"task": key, "inputs": inputs})


def _root(state):
    root = Path(state["root"])
    if not root.is_absolute():
        raise ValueError("workspace root must be absolute")
    try:
        resolved = root.resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise ValueError("workspace root is unavailable") from error
    if resolved != root or not stat.S_ISDIR(_mode(root, "workspace root")):
        raise ValueError("workspace root must be a directory")
    return root


def _check_ledger(state, root, paths):
    ledger = state.get("ledger")
    if not ledger:
        return
    try:
        relative = Path(ledger).relative_to(root).as_posix()
    except ValueError:
        return
    protected = {
        "writes": [relative, *(relative + suffix for suffix in ("-wal", "-shm", "-journal"))]
    }
    if conflicts({"writes": paths}, protected):
        raise ValueError("output paths cannot contain orchestrator ledger files")


def _mode(path, name):
    try:
        info = path.lstat()
    except OSError as error:
        raise ValueError(f"cannot inspect output {name!r}: {error.strerror}") from error
    if stat.S_ISLNK(info.st_mode):
        raise ValueError(f"symbolic links are unsupported in output {name!r}")
    if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"reparse points are unsupported in output {name!r}")
    return info.st_mode


def _snapshot(root, name, masks=()):
    parts = name.split("/")
    for i in range(1, len(parts)):
        if not stat.S_ISDIR(_mode(root.joinpath(*parts[:i]), name)):
            raise ValueError(f"output {name!r} has a parent that is not a directory")

    entries = {}
    pending = [name]
    while pending:
        entry = pending.pop()
        if any(_within(entry, mask) for mask in masks):
            continue
        path = root / entry
        mode = _mode(path, entry)
        try:
            if stat.S_ISDIR(mode):
                entries[entry] = "directory"
                pending.extend(f"{entry}/{child.name}" for child in path.iterdir())
            elif stat.S_ISREG(mode):
                digest = hashlib.sha256()
                with path.open("rb") as content:
                    for block in iter(lambda: content.read(65536), b""):
                        digest.update(block)
                entries[entry] = digest.hexdigest()
            else:
                raise ValueError(f"output {entry!r} must be a regular file or directory")
        except OSError as error:
            raise ValueError(f"cannot read output {entry!r}: {error.strerror}") from error
    return entries


def _visible(entries, masks):
    # A descendant write may create intermediate directories. Their other
    # entries still belong to the earlier snapshot and remain visible.
    return {
        path: digest
        for path, digest in entries.items()
        if not any(
            _within(path, mask) or (digest == "directory" and _within(mask, path)) for mask in masks
        )
    }


def _changed(root, proof, masks):
    for name, expected in proof["paths"].items():
        if any(_within(name, mask) for mask in masks):
            continue
        covered = tuple(mask for mask in masks if _within(mask, name))
        try:
            actual = _snapshot(root, name, covered)
        except ValueError:
            return True
        if _visible(actual, covered) != _visible(expected, covered):
            return True
    return False


def stale(state, *, writes=()):
    """Return completed task IDs whose proof or dependencies are out of date."""
    tasks = state["tasks"]
    graph = {name: task["needs"] for name, task in tasks.items()}
    owners = [
        task["proof"]
        for task in tasks.values()
        if task["state"] == "done" and task.get("proof") and task["proof"]["writes"]
    ]
    try:
        root = (
            _root(state)
            if any((task.get("proof") or {}).get("paths") for task in tasks.values())
            else None
        )
    except ValueError:
        root = None
    out_of_date = set()
    for name in TopologicalSorter(graph).static_order():
        task = tasks[name]
        if task["state"] != "done":
            continue
        proof = task.get("proof")
        if (
            not proof
            or proof["attempt"] != task.get("attempt")
            or any(
                dependency in out_of_date or tasks[dependency]["state"] != "done"
                for dependency in graph[name]
            )
        ):
            out_of_date.add(name)
            continue
        if proof["input_revision"] != revision(state, name):
            out_of_date.add(name)
            continue
        if proof["paths"]:
            masks = tuple(writes) + tuple(
                path
                for owner in owners
                if owner["sequence"] > proof["sequence"]
                for path in owner["writes"]
            )
            if root is None or _changed(root, proof, masks):
                out_of_date.add(name)
    return [name for name in tasks if name in out_of_date]


def _text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be nonempty text")
    return value.strip()


def _evidence(role, evidence, attempt, input_revision):
    if evidence is None and role not in GATES:
        return {}
    if not isinstance(evidence, dict):
        raise ValueError(f"{role} completion requires an evidence JSON object")
    if evidence.get("attempt") != attempt:
        raise ValueError("evidence attempt does not match the active attempt")
    if evidence.get("revision") != input_revision:
        raise ValueError("evidence revision does not match the current input revision")
    receipt = {"attempt": attempt, "revision": input_revision}
    if role == "test":
        if type(evidence.get("exit_code")) is not int or evidence["exit_code"] != 0:
            raise ValueError("test evidence requires integer exit_code 0")
        receipt.update(
            command=_text(evidence.get("command"), "test command"),
            exit_code=0,
            output=_text(evidence.get("output"), "test output summary"),
        )
        if "output_sha256" in evidence:
            output_hash = evidence["output_sha256"]
            if not isinstance(output_hash, str) or not re.fullmatch(
                r"[0-9a-fA-F]{64}", output_hash
            ):
                raise ValueError("test output_sha256 must contain 64 hexadecimal digits")
            receipt["output_sha256"] = output_hash.lower()
    if role == "review":
        if evidence.get("verdict") != "pass":
            raise ValueError("review evidence requires verdict 'pass'")
        receipt.update(verdict="pass", reviewer=_text(evidence.get("reviewer"), "reviewer"))
    if "artifacts" in evidence:
        receipt["artifacts"] = list(_paths(evidence["artifacts"], "artifacts"))
    return receipt


def verify(state, key, note, evidence):
    """Return a completion proof for the current attempt and its input revision."""
    task = state["tasks"][key]
    if task["state"] != "active":
        raise ValueError("task has no active completion attempt")
    role = task["role"]
    attempt = _text(task.get("attempt"), "active attempt")
    note = _text(note, "completion note")
    summary = "".join(char for char in note.casefold() if char.isalnum())
    if not summary or (role not in GATES and summary in PLACEHOLDERS):
        raise ValueError("completion note must describe the work or outcome")
    validate_task(task)
    writes = list(task.get("writes", []))
    if role in GATES and any(
        conflicts(task, {"writes": list(previous["proof"]["paths"])})
        for previous in state["tasks"].values()
        if previous["state"] == "done" and previous.get("proof")
    ):
        raise ValueError(f"{role} writes must be separate from previously verified outputs")
    input_revision = revision(state, key)
    if task.get("input_revision", input_revision) != input_revision:
        raise ValueError("task inputs changed since this attempt started")
    receipt = _evidence(role, evidence, attempt, input_revision)

    changed = set(stale(state, writes=writes)).intersection(_ancestors(state["tasks"], key))
    if changed:
        raise ValueError(
            f"reopen stale dependencies before completing {key!r}: {', '.join(sorted(changed))}"
        )

    paths = sorted(set(writes).union(receipt.get("artifacts", ())))
    root = _root(state) if paths else None
    if paths:
        _check_ledger(state, root, paths)
    snapshots = {path: _snapshot(root, path) for path in paths}
    sequence = 1 + max(
        (t["proof"]["sequence"] for t in state["tasks"].values() if t.get("proof")), default=0
    )
    proof = {
        "attempt": attempt,
        "input_revision": input_revision,
        "sequence": sequence,
        "note": note,
        "writes": writes,
        "paths": snapshots,
        "evidence": receipt,
    }
    proof["revision"] = _digest(proof)
    return proof
