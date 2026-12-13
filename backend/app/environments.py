"""The two execution environments: Ubuntu (WSL) and Windows."""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

from .agent_client import AgentClient, AgentError

log = logging.getLogger("ptsim.env")

AGENT_PATH = Path(__file__).resolve().parent.parent / "agent" / "agent.py"
CREATE_NO_WINDOW = 0x08000000  # Windows flag: hide extra console windows for background agents


def windows_to_wsl_path(path: str) -> str:
    """Convert a Windows path like C:\\Users\\me\\x to a WSL path /mnt/c/Users/me/x."""
    m = re.match(r"^([A-Za-z]):[\\/](.*)$", path)
    if not m:
        raise ValueError(f"cannot translate '{path}' to a WSL path (is the project on a normal drive?)")
    return f"/mnt/{m.group(1).lower()}/" + m.group(2).replace("\\", "/")


def _decode_wsl(raw: bytes) -> str:
    # `wsl.exe -l` prints UTF-16LE
    if b"\x00" in raw:
        return raw.decode("utf-16-le", "replace").replace("\ufeff", "")
    return raw.decode("utf-8", "replace")


def list_wsl_distros() -> list[str]:
    wsl = shutil.which("wsl.exe") or shutil.which("wsl")
    if not wsl:
        return []
    try:
        out = subprocess.run([wsl, "-l", "-q"], capture_output=True, timeout=30,
                             creationflags=CREATE_NO_WINDOW).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    names = [ln.strip() for ln in _decode_wsl(out).splitlines() if ln.strip()]
    return [n for n in names if not n.lower().startswith("docker-desktop")]


def pick_distro(distros: list[str]) -> str | None:
    wanted = os.environ.get("PTSIM_WSL_DISTRO")
    if wanted:
        return wanted
    for d in distros:
        if "ubuntu" in d.lower():
            return d
    return distros[0] if distros else None


class Environment:
    def __init__(self, name: str, label: str, method: str):
        self.name = name
        self.label = label
        self.method = method          # "os.fork()" / "multiprocessing spawn"
        self.state = "probing"        # probing | ready | unavailable
        self.detail = "Checking..."
        self.emulated = False
        self.distro: str | None = None
        self.client: AgentClient | None = None
        self.command: list[str] = []
        self.lock = threading.Lock()

    def public(self) -> dict:
        info = self.client.info if self.client and self.client.alive else {}
        return {
            "name": self.name, "label": self.label, "method": self.method,
            "state": self.state, "available": self.state == "ready", "detail": self.detail,
            "emulated": self.emulated, "distro": self.distro,
            "running": bool(self.client and self.client.alive), "info": info,
        }


class Environments:
    def __init__(self):
        self.envs = {
            "linux": Environment("linux", "Ubuntu (WSL)", "os.fork()"),
            "windows": Environment("windows", "Windows", "multiprocessing (spawn)"),
        }
        self._probe_thread: threading.Thread | None = None

    # -- discovery ---------------------------------------------------------
    def probe_async(self) -> None:
        self._probe_thread = threading.Thread(target=self.probe, daemon=True, name="env-probe")
        self._probe_thread.start()

    def probe(self) -> None:
        self._probe_windows()
        self._probe_linux()

    def _probe_windows(self) -> None:
        """Configure the native Windows agent command."""
        env = self.envs["windows"]
        env.command = [sys.executable, "-u", str(AGENT_PATH), "--env", "windows", "--mode", "spawn"]
        env.state = "ready"
        env.detail = "Native Windows processes (multiprocessing spawn / CreateProcess)"

    def _probe_linux(self) -> None:
        """Check that WSL and an Ubuntu distribution with python3 are available."""
        env = self.envs["linux"]
        wsl = shutil.which("wsl.exe") or shutil.which("wsl")
        if not wsl:
            env.state = "unavailable"
            env.detail = "WSL is not installed. Open PowerShell as administrator and run: wsl --install -d Ubuntu"
            return
        distros = list_wsl_distros()
        distro = pick_distro(distros)
        if not distro:
            env.state = "unavailable"
            env.detail = "No Ubuntu distribution found in WSL. Run: wsl --install -d Ubuntu"
            return
        try:
            agent_wsl = windows_to_wsl_path(str(AGENT_PATH))
            probe = subprocess.run(
                [wsl, "-d", distro, "-e", "python3", "-c", "import sys; print(sys.version.split()[0])"],
                capture_output=True, timeout=90, creationflags=CREATE_NO_WINDOW)
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            env.state, env.detail = "unavailable", f"Could not start WSL: {exc}"
            return
        if probe.returncode != 0:
            err = _decode_wsl(probe.stderr or probe.stdout).strip()[:200]
            env.state = "unavailable"
            env.detail = f"python3 is not available in WSL distro '{distro}'. {err}"
            return
        env.distro = distro
        env.command = [wsl, "-d", distro, "-e", "python3", "-u", agent_wsl, "--env", "linux", "--mode", "fork"]
        env.state = "ready"
        env.detail = f"WSL distro '{distro}' (Python {_decode_wsl(probe.stdout).strip()}), processes created with os.fork()"

    # -- access ------------------------------------------------------------
    def status(self) -> list[dict]:
        return [e.public() for e in self.envs.values()]

    def get(self, name: str) -> Environment:
        env = self.envs.get(name)
        if env is None:
            raise AgentError(f"unknown environment '{name}'")
        return env

    def client(self, name: str) -> AgentClient:
        """Return a running agent for the environment, starting it when needed."""
        env = self.get(name)
        if env.state == "probing" and self._probe_thread:
            self._probe_thread.join(timeout=120)
        if env.state != "ready":
            raise AgentError(f"{env.label} is not available: {env.detail}")
        with env.lock:
            if env.client is None or not env.client.alive:
                client = AgentClient(env.name, env.command)
                client.start(timeout=90)
                env.client = client
            return env.client

    def stop_all(self) -> None:
        for env in self.envs.values():
            if env.client:
                try:
                    env.client.stop()
                except Exception:
                    log.exception("error stopping %s agent", env.name)
