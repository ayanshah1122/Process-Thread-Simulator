"""Loads the predefined, text-based scenarios from backend/scenarios/*.json."""
from __future__ import annotations

import json
import logging
from pathlib import Path

log = logging.getLogger("ptsim.scenarios")

SCENARIO_DIR = Path(__file__).resolve().parent.parent / "scenarios"
MODES = {"process", "thread", "combined"}
CATEGORIES = {"Process", "Thread", "Combined"}

# Tasks that managed threads can run inside a worker process
TASK_CATALOG = [
    {"key": "compute", "label": "CPU compute", "description": "CPU-bound loop that sums squares"},
    {"key": "io_wait", "label": "I/O wait", "description": "Simulated blocking I/O (waits, wakes, repeats)"},
    {"key": "timer", "label": "Timer", "description": "Ticks once per second"},
    {"key": "hashing", "label": "Data hashing", "description": "SHA-256 over random data blocks"},
    {"key": "queue", "label": "Queue worker", "description": "Consumes work items one after another"},
]


class ScenarioError(ValueError):
    pass


def _validate(data: dict, source: str) -> dict:
    for field in ("id", "title", "description", "category", "mode", "processes"):
        if field not in data:
            raise ScenarioError(f"{source}: missing field '{field}'")
    if data["mode"] not in MODES:
        raise ScenarioError(f"{source}: mode must be one of {sorted(MODES)}")
    if data["category"] not in CATEGORIES:
        raise ScenarioError(f"{source}: category must be one of {sorted(CATEGORIES)}")
    keys = set()
    for proc in data["processes"]:
        if "key" not in proc or "name" not in proc:
            raise ScenarioError(f"{source}: every process needs 'key' and 'name'")
        if proc["key"] in keys:
            raise ScenarioError(f"{source}: duplicate process key '{proc['key']}'")
        keys.add(proc["key"])
        proc.setdefault("parent", None)
        proc.setdefault("threads", [])
        proc.setdefault("role", "")
    for proc in data["processes"]:
        if proc["parent"] is not None and proc["parent"] not in keys:
            raise ScenarioError(f"{source}: unknown parent '{proc['parent']}' for '{proc['key']}'")
    data.setdefault("learning_points", [])
    data.setdefault("order", 99)
    return data


def load_scenarios() -> list[dict]:
    scenarios = []
    for path in sorted(SCENARIO_DIR.glob("*.json")):
        try:
            with path.open(encoding="utf-8") as fh:
                scenarios.append(_validate(json.load(fh), path.name))
        except (OSError, ValueError) as exc:
            log.error("could not load scenario %s: %s", path.name, exc)
    scenarios.sort(key=lambda s: (s["order"], s["id"]))
    return scenarios


def creation_order(scenario: dict) -> list[dict]:
    """Processes sorted so that every parent comes before its children."""
    by_key = {p["key"]: p for p in scenario["processes"]}
    ordered, seen = [], set()

    def visit(proc):
        if proc["key"] in seen:
            return
        if proc["parent"] is not None:
            visit(by_key[proc["parent"]])
        seen.add(proc["key"])
        ordered.append(proc)

    for proc in scenario["processes"]:
        visit(proc)
    return ordered


def summary(scenario: dict) -> dict:
    return {
        "id": scenario["id"], "order": scenario["order"], "title": scenario["title"],
        "description": scenario["description"], "category": scenario["category"],
        "mode": scenario["mode"], "learning_points": scenario["learning_points"],
        "processes": [
            {"key": p["key"], "name": p["name"], "parent": p["parent"], "role": p["role"],
             "threads": [{"name": t["name"], "task": t["task"]} for t in p["threads"]]}
            for p in scenario["processes"]
        ],
    }
