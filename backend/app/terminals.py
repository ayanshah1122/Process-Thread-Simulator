"""Two independent, persistent interactive terminals using Windows ConPTY (pywinpty).

  linux   -> `wsl.exe` inside a ConPTY (Ubuntu Bash shell)
  windows -> `powershell.exe` inside a ConPTY (Windows PowerShell)
"""
from __future__ import annotations

import asyncio
import logging
import shutil
import threading
import time

from winpty import PtyProcess

from .environments import list_wsl_distros, pick_distro

log = logging.getLogger("ptsim.term")
MAX_REPLAY = 200_000  # max characters kept so a browser reload can replay recent output


class WinPty:
    """Thin wrapper around pywinpty's ConPTY process."""

    def __init__(self, argv: list[str], rows: int, cols: int):
        self.p = PtyProcess.spawn(argv, dimensions=(rows, cols))

    def read(self) -> str:
        return self.p.read(65536)  # blocks until output arrives; raises EOFError when shell exits

    def write(self, text: str) -> None:
        self.p.write(text)

    def resize(self, rows: int, cols: int) -> None:
        try:
            self.p.setwinsize(rows, cols)
        except Exception:
            pass

    def close(self) -> None:
        try:
            self.p.terminate(force=True)
        except Exception:
            pass


class TerminalSession:
    """One persistent shell session (Ubuntu or PowerShell) shared by WebSocket clients."""

    def __init__(self, kind: str):
        self.kind = kind
        self.pty: WinPty | None = None
        self.rows, self.cols = 24, 80
        self.buffer = ""
        self.subs: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = []
        self.lock = threading.Lock()
        self.closing = False
        self.error: str | None = None

    # -- shell command -----------------------------------------------------
    def _command(self) -> list[str]:
        if self.kind == "windows":
            exe = shutil.which("powershell.exe") or shutil.which("powershell")
            if not exe:
                raise RuntimeError("powershell.exe was not found")
            return [exe, "-NoLogo"]
        wsl = shutil.which("wsl.exe") or shutil.which("wsl")
        if not wsl:
            raise RuntimeError("WSL is not installed (run: wsl --install -d Ubuntu)")
        distro = pick_distro(list_wsl_distros())
        if not distro:
            raise RuntimeError("no Ubuntu distribution found in WSL (run: wsl --install -d Ubuntu)")
        return [wsl, "-d", distro, "--cd", "~"]

    # -- lifecycle -----------------------------------------------------------
    def ensure_started(self) -> None:
        """Start the shell process if it is not already running."""
        with self.lock:
            if self.pty is not None or self.closing:
                return
            try:
                argv = self._command()
                self.pty = WinPty(argv, self.rows, self.cols)
                self.error = None
            except Exception as exc:  # noqa: BLE001
                self.error = str(exc)
                log.warning("terminal %s could not start: %s", self.kind, exc)
                self._emit("\x1b[31m[terminal unavailable] %s\x1b[0m\r\n" % exc)
                return
            threading.Thread(target=self._reader, args=(self.pty,), daemon=True,
                             name=f"term-{self.kind}").start()

    def _reader(self, pty: WinPty) -> None:
        """Background thread: reads terminal output and forwards it to connected clients."""
        while not self.closing:
            try:
                data = pty.read()
            except (EOFError, OSError):
                break
            except Exception:  # noqa: BLE001
                log.exception("terminal read failed")
                break
            if data:
                self._emit(data)
        if self.closing:
            return
        # If the user types `exit`, automatically start a fresh shell
        self._emit("\r\n\x1b[90m[shell exited - starting a new one]\x1b[0m\r\n")
        with self.lock:
            if self.pty is pty:
                pty.close()
                self.pty = None
        time.sleep(0.5)
        self.ensure_started()

    def _emit(self, data: str) -> None:
        self.buffer = (self.buffer + data)[-MAX_REPLAY:]
        for loop, queue in list(self.subs):
            try:
                loop.call_soon_threadsafe(queue.put_nowait, data)
            except RuntimeError:
                pass

    # -- client side ---------------------------------------------------------
    def subscribe(self, loop) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue()
        self.subs.append((loop, queue))
        return queue

    def unsubscribe(self, queue) -> None:
        self.subs = [s for s in self.subs if s[1] is not queue]

    def write(self, text: str) -> None:
        if self.pty is not None:
            try:
                self.pty.write(text)
            except Exception:  # noqa: BLE001
                pass

    def resize(self, rows: int, cols: int) -> None:
        self.rows, self.cols = max(2, rows), max(2, cols)
        if self.pty is not None:
            self.pty.resize(self.rows, self.cols)

    def close(self) -> None:
        self.closing = True
        if self.pty is not None:
            self.pty.close()
            self.pty = None


# One real shell session (PowerShell or WSL Bash) connected through a PTY.
class Terminals:
    def __init__(self):
        self.sessions = {"linux": TerminalSession("linux"), "windows": TerminalSession("windows")}

    def get(self, kind: str) -> TerminalSession | None:
        return self.sessions.get(kind)

    def close_all(self) -> None:
        for s in self.sessions.values():
            s.close()
