"""The single simulator session: current environment, loaded scenario, live processes."""
from __future__ import annotations

import logging
import threading
import time

from . import scenarios as sc
from .agent_client import AgentError
from .environments import Environments

log = logging.getLogger("ptsim.session")


# Holds the loaded scenario and passes user actions to the right Agent.
class Session:
    def __init__(self, envs: Environments, scenario_list: list[dict]):
        self.envs = envs
        self.scenarios = {s["id"]: s for s in scenario_list}
        self.lock = threading.RLock()
        self.env_name: str | None = None
        self.scenario: dict | None = None
        self.last_error: str | None = None

    # -- helpers -----------------------------------------------------------
    def _client(self):
        if self.env_name is None:
            raise AgentError("No environment selected. Load a scenario first.")
        return self.envs.client(self.env_name)

    def _use_env(self, env_name: str | None):
        """Make `env_name` the active environment (stopping the previous one's processes)."""
        with self.lock:
            if env_name and env_name != self.env_name:
                old = self.envs.envs.get(self.env_name) if self.env_name else None
                if old and old.client and old.client.alive:
                    try:
                        old.client.request("reset", timeout=30)
                    except AgentError:
                        pass
                self.env_name = env_name
                self.scenario = None
            elif self.env_name is None:
                self.env_name = env_name or "linux"
            return self.envs.client(self.env_name)

    # -- operations --------------------------------------------------------
    def load(self, scenario_id: str, env_name: str | None) -> dict:
        scenario = self.scenarios.get(scenario_id)
        if scenario is None:
            raise AgentError(f"unknown scenario '{scenario_id}'")
        with self.lock:
            client = self._use_env(env_name or self.env_name or "linux")
            client.request("reset", timeout=60)
            key_to_lid: dict[str, str] = {}
            for proc in sc.creation_order(scenario):
                parent = key_to_lid.get(proc["parent"]) if proc["parent"] else None
                made = client.request("create_process", name=proc["name"], parent=parent)
                key_to_lid[proc["key"]] = made["lid"]
                for th in proc["threads"]:
                    client.request("create_thread", process=made["lid"], name=th["name"], task=th["task"])
            self.scenario = sc.summary(scenario)
            self.last_error = None
        return self.snapshot()

    def add_process(self, name: str, parent: str | None, env_name: str | None) -> dict:
        with self.lock:
            client = self._use_env(env_name) if self.env_name is None else self._client()
            return client.request("create_process", name=name, parent=parent)

    def add_thread(self, process: str, name: str, task: str) -> dict:
        with self.lock:
            return self._client().request("create_thread", process=process, name=name, task=task)

    def terminate(self, process: str, cascade: bool) -> dict:
        with self.lock:
            return self._client().request("terminate", timeout=60, process=process, cascade=cascade)

    def clear_terminated(self) -> None:
        with self.lock:
            self._client().request("forget_terminated")

    def reset(self) -> dict:
        with self.lock:
            if self.env_name:
                self._client().request("reset", timeout=60)
            self.scenario = None
        return self.snapshot()

    # -- state -------------------------------------------------------------
    def snapshot(self) -> dict:
        base = {
            "time": time.time(), "env": None, "scenario": self.scenario, "processes": [],
            "agent_pid": None, "error": None,
            "stats": {"processes": 0, "running": 0, "terminated": 0, "threads": 0},
        }
        with self.lock:
            name = self.env_name
            if not name:
                return base
            env = self.envs.envs[name]
            base["env"] = env.public()
            if not (env.client and env.client.alive):
                base["error"] = f"The {env.label} environment is not running."
                return base
            try:
                snap = env.client.request("snapshot", timeout=15)
            except AgentError as exc:
                base["error"] = str(exc)
                return base
        procs = snap["processes"]
        base["processes"] = procs
        base["agent_pid"] = snap["agent_pid"]
        running = [p for p in procs if p["alive"]]
        base["stats"] = {
            "processes": len(procs), "running": len(running), "terminated": len(procs) - len(running),
            "threads": sum(len(p["threads"]) for p in running),
        }
        return base
