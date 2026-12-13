"""Talks to one agent subprocess (JSON lines over stdin/stdout)."""
from __future__ import annotations

import itertools
import json
import logging
import subprocess
import threading
from typing import Any

log = logging.getLogger("ptsim.agent")

CREATE_NO_WINDOW = 0x08000000


class AgentError(RuntimeError):
    pass


# Backend side of the link to an Agent: commands go to stdin, replies come from stdout.
class AgentClient:
    def __init__(self, name: str, command: list[str]):
        self.name = name
        self.command = command
        self.proc: subprocess.Popen | None = None
        self.info: dict[str, Any] = {}
        self._ids = itertools.count(1)
        self._pending: dict[int, dict] = {}
        self._write_lock = threading.Lock()
        self._ready = threading.Event()
        self._dead = threading.Event()
        self.stderr_tail: list[str] = []

    # -- lifecycle ---------------------------------------------------------
    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None and not self._dead.is_set()

    def start(self, timeout: float = 60.0) -> dict:
        kwargs: dict[str, Any] = {}
        if hasattr(subprocess, "STARTUPINFO"):  # Windows: no console window
            kwargs["creationflags"] = CREATE_NO_WINDOW
        log.info("starting %s agent: %s", self.name, " ".join(self.command))
        self.proc = subprocess.Popen(
            self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            bufsize=0, **kwargs,
        )
        threading.Thread(target=self._read_stdout, daemon=True, name=f"{self.name}-out").start()
        threading.Thread(target=self._read_stderr, daemon=True, name=f"{self.name}-err").start()
        if not self._ready.wait(timeout):
            self.stop()
            tail = "\n".join(self.stderr_tail[-5:])
            raise AgentError(f"{self.name} agent did not start within {timeout:.0f}s. {tail}".strip())
        if self._dead.is_set():
            tail = "\n".join(self.stderr_tail[-5:])
            raise AgentError(f"{self.name} agent exited immediately. {tail}".strip())
        return self.info

    def stop(self) -> None:
        proc = self.proc
        if proc is None:
            return
        try:
            if proc.poll() is None:
                try:
                    self.request("shutdown", timeout=8)
                except Exception:
                    pass
                try:
                    proc.stdin.close()
                except Exception:
                    pass
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
        finally:
            self._dead.set()
            self._fail_pending()

    # -- requests ----------------------------------------------------------
    def request(self, op: str, timeout: float = 30.0, **args) -> Any:
        if not self.alive:
            raise AgentError(f"the {self.name} environment is not running")
        mid = next(self._ids)
        slot = {"ev": threading.Event(), "resp": None}
        self._pending[mid] = slot
        line = (json.dumps({"id": mid, "op": op, "args": args}) + "\n").encode("utf-8")
        try:
            with self._write_lock:
                self.proc.stdin.write(line)
                self.proc.stdin.flush()
            if not slot["ev"].wait(timeout):
                raise AgentError(f"{self.name} agent did not answer '{op}' within {timeout:.0f}s")
        except (OSError, ValueError) as exc:
            raise AgentError(f"lost connection to the {self.name} agent: {exc}") from exc
        finally:
            self._pending.pop(mid, None)
        resp = slot["resp"]
        if resp is None:
            raise AgentError(f"the {self.name} agent stopped")
        if not resp.get("ok"):
            raise AgentError(resp.get("error") or "operation failed")
        return resp.get("result")

    # -- reader threads ----------------------------------------------------
    def _read_stdout(self) -> None:
        assert self.proc and self.proc.stdout
        try:
            for raw in iter(self.proc.stdout.readline, b""):
                try:
                    msg = json.loads(raw.decode("utf-8", "replace"))
                except ValueError:
                    log.debug("%s agent stdout: %r", self.name, raw)
                    continue
                if msg.get("event") == "ready":
                    self.info = msg.get("info", {})
                    self._ready.set()
                    continue
                slot = self._pending.get(msg.get("id"))
                if slot:
                    slot["resp"] = msg
                    slot["ev"].set()
        except (OSError, ValueError):
            pass
        self._dead.set()
        self._ready.set()
        self._fail_pending()

    def _read_stderr(self) -> None:
        assert self.proc and self.proc.stderr
        try:
            for raw in iter(self.proc.stderr.readline, b""):
                text = raw.decode("utf-8", "replace").rstrip()
                if text:
                    self.stderr_tail = (self.stderr_tail + [text])[-30:]
                    log.debug("%s agent: %s", self.name, text)
        except (OSError, ValueError):
            pass

    def _fail_pending(self) -> None:
        for slot in list(self._pending.values()):
            slot["ev"].set()
