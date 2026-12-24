"""Pure routing decisions and per-attempt budget accounting for the tracker."""

import re


GATES = {"plan", "test", "review"}
ROLES = GATES | {"implement", "author", "research", "visual"}
MODES = ("economy", "balanced", "quality", "speed")
RUNNING = {"active", "lost"}
DIMENSIONS = ("tokens", "cost")
COUNTERS = ("actual", "estimated", "unreported", "unknown")


def _nonnegative(value):
    return type(value) is int and value >= 0


def _order(value):
    return isinstance(value, list) and all(isinstance(item, str) and item for item in value)


def validate_config(s):
    """Validate routing data even when no model or ready task can use it yet."""
    config = s["config"]
    cap = config.get("max_workers")
    if cap is not None and (not _nonnegative(cap) or cap == 0):
        raise ValueError("max_workers must be a positive integer or null")
    if config.get("fallback") not in ("solo", "stop"):
        raise ValueError("fallback must be solo or stop")
    rules = config["hosts"][s["host"]]
    for key in {"gate", "bulk"} | (ROLES & rules.keys()):
        if not _order(rules.get(key)):
            raise ValueError(f"invalid route order for {key}")
    settings = config.get("policy", {})
    if not isinstance(settings, dict):
        raise ValueError("policy settings must be an object")
    for key in ("economy_order", "speed_order"):
        value = settings.get(key, [])
        role_orders = (
            isinstance(value, dict)
            and value.keys() <= {"bulk"} | (ROLES - GATES)
            and all(_order(order) for order in value.values())
        )
        if not _order(value) and not role_orders:
            raise ValueError(f"invalid policy {key}")
    if not _nonnegative(settings.get("overhead_tokens", 0)):
        raise ValueError("overhead_tokens must be a nonnegative integer")
    economy_cap = settings.get("economy_max_workers", 1)
    if economy_cap is not None and (not _nonnegative(economy_cap) or economy_cap == 0):
        raise ValueError("economy_max_workers must be a positive integer or null")
    rates = settings.get("cost_per_million_tokens", {})
    if not isinstance(rates, dict) or any(
        not isinstance(key, str) or not key or not _nonnegative(value)
        for key, value in rates.items()
    ):
        raise ValueError("cost_per_million_tokens must map model IDs to nonnegative integers")
    if s.get("mode", "balanced") not in MODES:
        raise ValueError("invalid policy mode")
    for key in ("token_limit", "cost_limit"):
        if s.get(key) is not None and not _nonnegative(s[key]):
            raise ValueError(f"{key} must be a nonnegative integer")


def _preference(model, families):
    model = model.lower()
    tokens = set(re.split(r"[-:/ ._]+", model))
    return next(
        (
            i
            for i, family in enumerate(families)
            if family.lower() == model or family.lower() in tokens
        ),
        len(families),
    )


def _setting_order(settings, key, role):
    order = settings.get(key, [])
    return order.get(role, order.get("bulk", [])) if isinstance(order, dict) else order


def capacity(s):
    """Return unused delegate slots. The current session has a separate lane."""
    limit = s["limit"]
    if s.get("mode") == "economy":
        cap = s["config"].get("policy", {}).get("economy_max_workers", 1)
        if cap is not None:
            limit = min(limit, cap)
    delegates = sum(
        task["state"] in RUNNING and task.get("model") != "@current" for task in s["tasks"].values()
    )
    return max(0, limit - delegates)


def _estimate(s, k, model):
    task = s["tasks"][k]
    settings = s["config"].get("policy", {})
    tokens, cost = (task.get("estimate_" + dimension) for dimension in DIMENSIONS)
    for label, value in (("estimate_tokens", tokens), ("estimate_cost", cost)):
        if value is not None and not _nonnegative(value):
            raise ValueError(f"{label} must be a nonnegative integer")
    if tokens is not None:
        if model != "@current":
            tokens += settings.get("overhead_tokens", 0)
        rate = settings.get("cost_per_million_tokens", {}).get(model)
        if cost is None and rate is not None:
            cost = (tokens * rate + 999_999) // 1_000_000
    return {"tokens": tokens, "cost": cost}


def budget(s):
    """Return a read-only accounting summary from the run ledger."""
    usage = s.get("usage", {})
    totals = usage.get("totals", {})
    attempts = usage.get("attempts", {})
    open_attempts = [attempt["estimate"] for attempt in attempts.values() if not attempt["settled"]]
    for k, task in s["tasks"].items():
        if task["state"] in RUNNING and k not in attempts:
            open_attempts.append(_estimate(s, k, task.get("model")))
    result = {}
    for dimension, limit_field in (("tokens", "token_limit"), ("cost", "cost_limit")):
        row = {field: totals.get(dimension, {}).get(field, 0) for field in COUNTERS}
        row["limit"] = s.get(limit_field)
        estimates = [attempt[dimension] for attempt in open_attempts]
        row["reserved"] = sum(value for value in estimates if value is not None)
        row["unknown"] += estimates.count(None)
        if row["limit"] is None or row["unknown"]:
            row["remaining"] = None
        else:
            row["remaining"] = row["limit"] - row["actual"] - row["estimated"] - row["reserved"]
        result[dimension] = row
    return result


def _budget_reason(summary, estimate):
    for dimension, label in (("tokens", "token"), ("cost", "cost")):
        row = summary[dimension]
        if row["limit"] is None:
            continue
        if row["unknown"]:
            return f"unknown {label} usage"
        if estimate[dimension] is None:
            return f"missing {label} estimate"
        if estimate[dimension] > row["remaining"]:
            return f"{label} budget exceeded"
    return None


def _cheap_solo(s, k, summary, estimates):
    overhead = s["config"].get("policy", {}).get("overhead_tokens", 0)
    if not overhead or s["tasks"][k].get("complexity") != "low":
        return False
    if any(t["state"] in RUNNING and t.get("model") == "@current" for t in s["tasks"].values()):
        return False
    estimate = _estimate(s, k, "@current")
    if (
        estimate["tokens"] is None
        or estimate["tokens"] > overhead
        or _budget_reason(summary, estimate)
    ):
        return False
    known_costs = [row["cost"] for row in estimates.values() if row["cost"] is not None]
    return not known_costs or (
        estimate["cost"] is not None and estimate["cost"] <= min(known_costs)
    )


def choose(s, k):
    """Propose a verified, eligible model affordable for this attempt."""
    task = s["tasks"][k]
    role = task["role"]
    mode = s.get("mode", "balanced")
    config = s["config"]
    rules = config["hosts"][s["host"]]
    settings = config.get("policy", {})
    order = rules.get(role, rules["gate" if role in GATES else "bulk"])
    unavailable = set(s.get("unavailable", ()))
    models = s["models"] if s["limit"] else []
    models = [model for model in models if model != "@current" and model not in unavailable]
    candidates = [(_preference(model, order), model) for model in models]
    candidates = sorted(
        (item for item in candidates if item[0] < len(order)), key=lambda item: item[0]
    )
    estimates = {model: _estimate(s, k, model) for _, model in candidates}
    bulk = role not in GATES
    if bulk:
        gate_order = rules["gate"]
        if mode == "quality" or (mode == "balanced" and task.get("complexity") == "high"):
            candidates.sort(key=lambda item: _preference(item[1], gate_order))
        elif mode == "economy":
            economy_order = _setting_order(settings, "economy_order", role)

            def economy_key(item):
                model = item[1]
                cost = estimates[model]["cost"]
                gate_capable = _preference(model, gate_order) < len(gate_order)
                return (
                    cost is None,
                    cost if cost is not None else 0,
                    _preference(model, economy_order),
                    gate_capable,
                )

            candidates.sort(key=economy_key)
        elif mode == "speed":
            speed_order = _setting_order(settings, "speed_order", role)
            candidates.sort(key=lambda item: _preference(item[1], speed_order))
    summary = budget(s)
    solo = config["fallback"] == "solo" and "@current" not in unavailable
    if solo and candidates and bulk and mode == "economy" and _cheap_solo(s, k, summary, estimates):
        return "@current", "solo (low complexity and delegation overhead)"
    reason = None
    for position, model in candidates:
        blocked = _budget_reason(summary, estimates[model])
        if blocked is None:
            if mode == "balanced" or role in GATES:
                return model, "alternative" if position else "preferred"
            return model, mode
        reason = reason or blocked
    if solo:
        blocked = _budget_reason(summary, _estimate(s, k, "@current"))
        if blocked is None:
            return "@current", "solo (no eligible delegate)"
        reason = reason or blocked
    return None, reason or "no eligible model"


def _writable_usage(s):
    return s.setdefault("usage", {"totals": {}, "attempts": {}})


def reserve(s, k):
    """Reserve an attempt after model selection and before starting the task."""
    task = s["tasks"][k]
    attempts = s.get("usage", {}).get("attempts", {})
    if k in attempts and not attempts[k]["settled"]:
        raise ValueError("attempt already reserved")
    if task["state"] != "pending":
        raise ValueError("reserve a pending task")
    estimate = _estimate(s, k, task["model"])
    blocked = _budget_reason(budget(s), estimate)
    if blocked:
        raise ValueError(blocked)
    _writable_usage(s)["attempts"][k] = {"estimate": estimate, "settled": False}


def settle(s, k, tokens, cost):
    """Replace a live hold with actual usage or a conservatively retained estimate."""
    task = s["tasks"][k]
    attempts = s.get("usage", {}).get("attempts", {})
    if task["state"] not in RUNNING or (k in attempts and attempts[k]["settled"]):
        raise ValueError("no unsettled running attempt")
    actual = {"tokens": tokens, "cost": cost}
    if any(value is not None and not _nonnegative(value) for value in actual.values()):
        raise ValueError("actual usage must be a nonnegative integer")
    attempt = attempts.get(k)
    if attempt is None:
        attempt = {"estimate": _estimate(s, k, task.get("model")), "settled": False}
    usage = _writable_usage(s)
    for dimension, value in actual.items():
        totals = usage["totals"].setdefault(dimension, dict.fromkeys(COUNTERS, 0))
        if value is None:
            estimate = attempt["estimate"][dimension]
            totals["unreported"] += 1
            totals["estimated"] += estimate if estimate is not None else 0
            totals["unknown"] += estimate is None
        else:
            totals["actual"] += value
    usage["attempts"][k] = dict(attempt, settled=True)


def handoff(s, k):
    """Return bounded task data and evidence from direct prerequisites."""
    task = s["tasks"][k]
    shortened = []

    def bounded(field, value, limit):
        if len(value) > limit and field not in shortened:
            shortened.append(field)
        return value[:limit]

    def paths(field, values, limit):
        result = [path for path in bounded(field, values, limit) if len(path) <= 512]
        if len(result) < len(values) and field not in shortened:
            shortened.append(field)
        return result

    criteria = task.get("criteria", "")
    if isinstance(criteria, list):
        criteria = [bounded("criteria", item, 256) for item in bounded("criteria", criteria, 12)]
    else:
        criteria = bounded("criteria", criteria, 2048)
    dependencies = []
    for parent in bounded("dependencies", task["needs"], 8):
        prerequisite = s["tasks"][parent]
        if prerequisite["state"] == "done":
            record = {
                "task": bounded("dependencies", parent, 128),
                "evidence": bounded("dependencies", prerequisite.get("note", ""), 512),
            }
            artifacts = list(prerequisite.get("proof", {}).get("paths", {}))
            if artifacts:
                record["artifacts"] = paths("dependencies", artifacts, 4)
            dependencies.append(record)
    result = {
        "task": bounded("task", k, 128),
        "role": task["role"],
        "goal": bounded("goal", task.get("goal") or "", 512),
        "criteria": criteria,
        "context": bounded("context", task.get("context") or "", 2048),
        "writes": paths("writes", task.get("writes", []), 16),
        "dependencies": dependencies,
    }
    if task.get("resources"):
        result["resources"] = paths("resources", task["resources"], 16)
    if shortened:
        result["truncated"] = shortened
    return result
