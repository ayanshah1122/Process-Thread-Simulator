#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ptsim agent - the part of the simulator that runs INSIDE one operating system.

One agent runs per environment:
  * Windows  : started natively  (python agent.py --env windows --mode spawn)
  * Ubuntu   : started in WSL    (wsl.exe -e python3 agent.py --env linux --mode fork)

Only the Python standard library is required (psutil is used when installed,
otherwise /proc is read on Linux).

How processes are created
-------------------------
Every managed process is a real OS process running `Worker`. A worker keeps a
TCP connection (loopback) to the agent and obeys commands:

    spawn       create a child process of THIS worker
    add_thread  start a thread INSIDE this worker process
    info        report this worker's managed threads
    exit        stop threads and exit

Because the *parent worker itself* creates its children, the real operating
system PPID of a child is the PID of the parent the user selected:

    Linux / WSL : os.fork()                          (mode "fork")
    Windows     : multiprocessing "spawn" start      (mode "spawn", CreateProcess)

Threads are created by the worker that owns them, never by the FastAPI server.

Protocol with the backend: one JSON object per line on stdin/stdout.
"""
from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import multiprocessing
import os
import platform
import secrets
import signal
import socket
import sys
import threading
import time
import traceback
import warnings

try:  # optional
    import psutil
except Exception:  # pragma: no cover
    psutil = None

IS_WINDOWS = os.name == "nt"
HAS_FORK = hasattr(os, "fork")

warnings.filterwarnings("ignore", category=DeprecationWarning)


def dbg(msg):
    """Low-level debug logging that never takes Python-level locks (fork safe)."""
    if not os.environ.get("PTSIM_DEBUG"):
        return
    try:
        os.write(2, ("[agent %s] %s\n" % (os.getpid(), msg)).encode("utf-8", "replace"))
    except Exception:
        pass


# --------------------------------------------------------------------------
# Thread tasks (what a managed thread does while it "runs")
# --------------------------------------------------------------------------
TASK_CATALOG = [
    {"key": "compute", "label": "CPU compute", "description": "CPU-bound loop that sums squares"},
    {"key": "io_wait", "label": "I/O wait", "description": "Simulated blocking I/O (waits, wakes, repeats)"},
    {"key": "timer", "label": "Timer", "description": "Ticks once per second"},
    {"key": "hashing", "label": "Data hashing", "description": "SHA-256 over random data blocks"},
    {"key": "queue", "label": "Queue worker", "description": "Consumes work items one after another"},
]


def _task_compute(t):
    total = 0
    for i in range(20000):
        total += i * i
    t.message = "checksum %d" % (total % 100000)
    t.stop_event.wait(0.05)


def _task_io_wait(t):
    t.message = "waiting for I/O"
    t.stop_event.wait(0.4)


def _task_timer(t):
    t.message = "tick #%d" % (t.iterations + 1)
    t.stop_event.wait(1.0)


def _task_hashing(t):
    digest = hashlib.sha256(os.urandom(32768)).hexdigest()
    t.message = "sha256 %s..." % digest[:10]
    t.stop_event.wait(0.15)


def _task_queue(t):
    t.message = "processed item #%d" % (t.iterations + 1)
    t.stop_event.wait(0.3)


TASKS = {
    "compute": _task_compute,
    "io_wait": _task_io_wait,
    "timer": _task_timer,
    "hashing": _task_hashing,
    "queue": _task_queue,
}


class ManagedThread:
    """A real threading.Thread owned by a worker process."""

    def __init__(self, key, name, task):
        self.key = key
        self.name = name
        self.task = task
        self.iterations = 0
        self.message = "starting"
        self.state = "starting"
        self.tid = None
        self.started = time.time()
        self.stop_event = threading.Event()
        self.ready = threading.Event()
        self.thread = threading.Thread(target=self._run, name=name, daemon=True)

    def start(self):
        self.thread.start()

    def _run(self):
        self.tid = threading.get_native_id()  # real OS thread id
        self.state = "running"
        self.ready.set()
        fn = TASKS[self.task]
        try:
            while not self.stop_event.is_set():
                fn(self)
                self.iterations += 1
        except Exception as exc:  # pragma: no cover
            self.state = "error"
            self.message = repr(exc)
            return
        self.state = "stopped"

    def stop(self):
        self.stop_event.set()

    def info(self):
        return {
            "key": self.key,
            "name": self.name,
            "task": self.task,
            "tid": self.tid,
            "state": self.state,
            "iterations": self.iterations,
            "message": self.message,
        }


# --------------------------------------------------------------------------
# Worker: the code that runs inside every managed process
# --------------------------------------------------------------------------
def _close_inherited_fds():
    """In a freshly forked child: drop everything inherited from the parent."""
    try:
        fd = os.open(os.devnull, os.O_RDONLY)
        os.dup2(fd, 0)
    except OSError:
        pass
    try:
        os.closerange(3, 65536)
    except OSError:
        pass


def worker_entry(lid, name, parent_lid, addr, token, mode):
    """Entry point used by multiprocessing ("spawn" mode)."""
    Worker(lid, name, parent_lid, addr, token, mode).run()


# A Worker is one managed process. Its threads are created inside it.
class Worker:
    def __init__(self, lid, name, parent_lid, addr, token, mode):
        self.lid = lid
        self.name = name
        self.parent_lid = parent_lid
        self.addr = (addr[0], int(addr[1]))
        self.token = token
        self.mode = mode
        self.threads = {}
        self.thread_seq = itertools.count(1)
        self.children = []  # multiprocessing.Process objects (spawn mode)
        self.sock = None

    # -- lifecycle -----------------------------------------------------
    def run(self):
        try:
            self.sock = socket.create_connection(self.addr, timeout=15)
            self.sock.settimeout(None)
            self._send({
                "op": "hello", "token": self.token, "lid": self.lid,
                "pid": os.getpid(), "ppid": os.getppid(), "name": self.name,
            })
            self._serve()
        except BaseException:
            dbg("worker %s crashed: %s" % (self.lid, traceback.format_exc()))
        finally:
            for t in list(self.threads.values()):
                t.stop()
            os._exit(0)

    def _send(self, obj):
        data = (json.dumps(obj, separators=(",", ":")) + "\n").encode("utf-8")
        self.sock.sendall(data)

    # Wait for commands from the Agent and reply to each one.
    def _serve(self):
        buf = b""
        while True:
            chunk = self.sock.recv(65536)
            if not chunk:  # agent went away -> we go too
                return
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                if not line.strip():
                    continue
                msg = json.loads(line.decode("utf-8"))
                try:
                    reply, stop = self._handle(msg)
                except Exception as exc:
                    reply, stop = {"ok": False, "error": "%s: %s" % (type(exc).__name__, exc)}, False
                reply["id"] = msg.get("id")
                self._send(reply)
                if stop:
                    return

    # -- commands ------------------------------------------------------
    def _handle(self, msg):
        op = msg.get("op")
        if op == "add_thread":
            task = msg.get("task") or "timer"
            if task not in TASKS:
                return {"ok": False, "error": "unknown task '%s'" % task}, False
            key = "t%d" % next(self.thread_seq)
            name = (msg.get("name") or "Worker Thread").strip()[:60] or "Worker Thread"
            mt = ManagedThread(key, name, task)
            self.threads[key] = mt
            mt.start()
            mt.ready.wait(2.0)  # wait until the thread records its real OS TID
            return {"ok": True, "thread": mt.info()}, False
        if op == "info":
            self._reap()
            return {
                "ok": True, "pid": os.getpid(), "ppid": os.getppid(),
                "main_tid": threading.get_native_id(),
                "threads": [t.info() for t in self.threads.values()],
            }, False
        if op == "spawn":
            pid = self._create_child(msg["lid"], msg["name"])
            return {"ok": True, "pid": pid}, False
        if op == "exit":
            return {"ok": True}, True
        return {"ok": False, "error": "unknown op '%s'" % op}, False

    def _reap(self):
        for p in list(self.children):
            try:
                p.join(0)
                if not p.is_alive():
                    self.children.remove(p)
            except Exception:
                pass

    def _create_child(self, lid, name):
        """Create a child process of THIS worker so its real OS PPID equals this PID."""
        addr = self.addr
        if self.mode == "fork" and HAS_FORK:
            # Linux: fork() copies this process; the copy becomes the child.
            pid = os.fork()                      # Linux: fork directly from this parent worker
            if pid == 0:
                try:
                    # Close parent sockets/FDs so the child does not hold them open
                    _close_inherited_fds()
                    Worker(lid, name, self.lid, addr, self.token, self.mode).run()
                finally:
                    os._exit(0)
            return pid
        # Windows: spawn a new Python process using CreateProcess
        ctx = multiprocessing.get_context("spawn")
        # Windows has no fork(), so multiprocessing starts a new process (spawn).
        p = ctx.Process(target=worker_entry,
                        args=(lid, name, self.lid, addr, self.token, self.mode),
                        name="ptsim-" + lid)
        p.start()
        self.children.append(p)
        return p.pid


# --------------------------------------------------------------------------
# Process monitoring (psutil if available, /proc otherwise)
# --------------------------------------------------------------------------
def pid_alive(pid):
    if not pid:
        return False
    if psutil:
        try:
            return psutil.pid_exists(pid) and psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
        except psutil.Error:
            return False
    if IS_WINDOWS:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:
        with open("/proc/%d/stat" % pid, "rb") as f:
            raw = f.read().decode("utf-8", "replace")
        return raw[raw.rfind(")") + 2:raw.rfind(")") + 3] != "Z"
    except OSError:
        return False


_PROC_STATE = {"R": "running", "S": "sleeping", "D": "disk-sleep", "Z": "zombie",
               "T": "stopped", "t": "tracing-stop", "I": "idle", "X": "dead"}


# Reads real PID, state and thread data from the operating system.
class Monitor:
    def __init__(self):
        self._ps = {}
        self._ticks = {}
        self._ncpu = (psutil.cpu_count() if psutil else os.cpu_count()) or 1

    def info(self, pid):
        """Real OS information about a pid, or None when it no longer exists."""
        return self._psutil(pid) if psutil else self._proc(pid)

    def _psutil(self, pid):
        try:
            p = self._ps.get(pid)
            if p is None:
                p = self._ps[pid] = psutil.Process(pid)
                p.cpu_percent(None)
            with p.oneshot():
                status = p.status()
                if status == psutil.STATUS_ZOMBIE:
                    return None
                threads = {}
                try:
                    threads = {t.id: round(t.user_time + t.system_time, 3) for t in p.threads()}
                except psutil.Error:
                    pass
                return {
                    "name": p.name(), "ppid": p.ppid(), "os_state": status,
                    "num_threads": p.num_threads(), "rss": p.memory_info().rss,
                    "cpu_percent": p.cpu_percent(None) / self._ncpu,
                    "threads": threads, "create_time": p.create_time(),
                }
        except psutil.NoSuchProcess:
            self._ps.pop(pid, None)
            return None
        except psutil.ZombieProcess:
            return None
        except psutil.AccessDenied:
            return {"name": "?", "ppid": None, "os_state": "unknown", "num_threads": 0,
                    "rss": 0, "cpu_percent": 0.0, "threads": {}, "create_time": None}

    def _proc(self, pid):  # Linux without psutil
        try:
            with open("/proc/%d/stat" % pid, "rb") as f:
                raw = f.read().decode("utf-8", "replace")
        except OSError:
            return None
        l, r = raw.find("("), raw.rfind(")")
        comm, rest = raw[l + 1:r], raw[r + 2:].split()
        state = rest[0]
        if state == "Z":
            return None
        hz = os.sysconf("SC_CLK_TCK")
        ticks = int(rest[11]) + int(rest[12])
        now = time.time()
        last = self._ticks.get(pid)
        self._ticks[pid] = (ticks, now)
        cpu = 0.0
        if last and now > last[1]:
            cpu = (ticks - last[0]) / hz / (now - last[1]) * 100.0 / self._ncpu
        rss = 0
        try:
            with open("/proc/%d/statm" % pid) as f:
                rss = int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
        except (OSError, ValueError, IndexError):
            pass
        threads = {}
        try:
            for tid in os.listdir("/proc/%d/task" % pid):
                with open("/proc/%d/task/%s/stat" % (pid, tid), "rb") as f:
                    tr = f.read().decode("utf-8", "replace")
                tf = tr[tr.rfind(")") + 2:].split()
                threads[int(tid)] = round((int(tf[11]) + int(tf[12])) / hz, 3)
        except (OSError, ValueError, IndexError):
            pass
        return {
            "name": comm, "ppid": int(rest[1]), "os_state": _PROC_STATE.get(state, state),
            "num_threads": int(rest[17]), "rss": rss, "cpu_percent": cpu,
            "threads": threads, "create_time": None,
        }


def kill_pid(pid):
    try:
        if psutil:
            psutil.Process(pid).kill()
        elif IS_WINDOWS:
            os.kill(pid, signal.SIGTERM)
        else:
            os.kill(pid, signal.SIGKILL)
    except Exception:
        pass


# --------------------------------------------------------------------------
# Agent side
# --------------------------------------------------------------------------
class Channel:
    """Agent end of the connection to one worker."""

    def __init__(self, sock, lid, leftover=b""):
        self.sock = sock
        self.lid = lid
        self.alive = True
        self._send_lock = threading.Lock()
        self._pending = {}
        self._ids = itertools.count(1)
        self._buf = leftover
        threading.Thread(target=self._reader, daemon=True).start()

    def _write(self, obj):
        data = (json.dumps(obj, separators=(",", ":")) + "\n").encode("utf-8")
        with self._send_lock:
            self.sock.sendall(data)

    def request(self, op, timeout=5.0, **kw):
        if not self.alive:
            raise RuntimeError("process is not reachable")
        mid = next(self._ids)
        slot = {"ev": threading.Event(), "resp": None}
        self._pending[mid] = slot
        try:
            self._write(dict(kw, op=op, id=mid))
            if not slot["ev"].wait(timeout):
                raise TimeoutError("no answer from process within %.1fs" % timeout)
        finally:
            self._pending.pop(mid, None)
        if slot["resp"] is None:
            raise RuntimeError("process closed the connection")
        return slot["resp"]

    def notify(self, op, **kw):
        try:
            self._write(dict(kw, op=op))
        except OSError:
            pass

    def _reader(self):
        buf = self._buf
        try:
            while True:
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    if line.strip():
                        msg = json.loads(line.decode("utf-8"))
                        slot = self._pending.get(msg.get("id"))
                        if slot:
                            slot["resp"] = msg
                            slot["ev"].set()
                chunk = self.sock.recv(65536)
                if not chunk:
                    break
                buf += chunk
        except (OSError, ValueError):
            pass
        self.alive = False
        for slot in list(self._pending.values()):
            slot["ev"].set()

    def close(self):
        self.alive = False
        try:
            self.sock.close()
        except OSError:
            pass


class ProcRec:
    def __init__(self, lid, name, parent):
        self.lid = lid
        self.name = name
        self.parent = parent
        self.pid = None
        self.created = time.time()
        self.ended = None
        self.terminated = False
        self.hello = threading.Event()
        self.last_threads = []
        self.info_error = None       # why the last worker "info" refresh failed (None = fresh)
        self.last_ppid = None
        self.main_tid = None
        self.create_time = None


# The Agent runs inside Windows or WSL and manages the Workers there.
class Agent:
    def __init__(self, env, mode):
        self.env = env
        self.mode = mode
        self.token = secrets.token_hex(16)
        self.procs = {}
        self.channels = {}
        self.root_procs = []
        self.counter = itertools.count(1)
        self.monitor = Monitor()
        self.lock = threading.RLock()
        self.server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(64)
        threading.Thread(target=self._accept_loop, daemon=True).start()

    # -- worker registration -------------------------------------------
    def _accept_loop(self):
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self._register, args=(conn,), daemon=True).start()

    # A new Worker connects back over a local TCP socket and is recorded here.
    def _register(self, conn):
        try:
            conn.settimeout(10)
            buf = b""
            while b"\n" not in buf:
                chunk = conn.recv(4096)
                if not chunk:
                    conn.close()
                    return
                buf += chunk
            line, rest = buf.split(b"\n", 1)
            msg = json.loads(line.decode("utf-8"))
            if msg.get("op") != "hello" or msg.get("token") != self.token:
                conn.close()
                return
            conn.settimeout(None)
            lid = msg["lid"]
            with self.lock:
                rec = self.procs.get(lid)
                if rec is None:
                    conn.close()
                    return
                rec.pid = msg["pid"]
                rec.last_ppid = msg.get("ppid")
                self.channels[lid] = Channel(conn, lid, rest)
            rec.hello.set()
        except Exception:
            dbg("register failed: " + traceback.format_exc())
            try:
                conn.close()
            except OSError:
                pass

    # -- requests from the backend ---------------------------------------
    def dispatch(self, op, args):
        fn = getattr(self, "op_" + op, None)
        if fn is None:
            raise ValueError("unknown operation '%s'" % op)
        return fn(**args)

    def op_ping(self):
        return {"pong": True}

    # Create a process: a root one here, or a child through its parent Worker.
    def op_create_process(self, name, parent=None):
        name = (name or "").strip()[:60] or "Process"
        with self.lock:
            lid = "p%d" % next(self.counter)
            prec = None
            if parent:
                prec = self.procs.get(parent)
                if prec is None:
                    raise ValueError("parent process does not exist")
                if prec.terminated:
                    raise ValueError("parent process '%s' is terminated" % prec.name)
            rec = ProcRec(lid, name, parent)
            self.procs[lid] = rec
        try:
            if prec is None:
                rec.pid = self._spawn_root(rec)
            else:
                ch = self.channels.get(parent)
                if ch is None or not ch.alive:
                    raise RuntimeError("parent process '%s' is not reachable" % prec.name)
                resp = ch.request("spawn", timeout=15, lid=lid, name=name)
                if not resp.get("ok"):
                    raise RuntimeError(resp.get("error", "spawn failed"))
                rec.pid = resp["pid"]
            if not rec.hello.wait(15):
                raise RuntimeError("new process did not report back")
        except Exception:
            with self.lock:
                self.procs.pop(lid, None)
            if rec.pid:
                kill_pid(rec.pid)
            raise
        return self._describe(rec)

    def _spawn_root(self, rec):
        addr = self.server.getsockname()
        if self.mode == "fork" and HAS_FORK:
            pid = os.fork()                      # <-- real Linux process creation
            if pid == 0:
                try:
                    _close_inherited_fds()
                    Worker(rec.lid, rec.name, None, addr, self.token, self.mode).run()
                finally:
                    os._exit(0)
            return pid
        ctx = multiprocessing.get_context("spawn")
        p = ctx.Process(target=worker_entry,
                        args=(rec.lid, rec.name, None, addr, self.token, self.mode),
                        name="ptsim-" + rec.lid)
        p.start()
        self.root_procs.append(p)
        return p.pid

    # Ask the owning Worker to start the thread (never the server).
    def op_create_thread(self, process, name, task):
        rec = self.procs.get(process)
        if rec is None:
            raise ValueError("process does not exist")
        if rec.terminated:
            raise ValueError("process '%s' is terminated" % rec.name)
        ch = self.channels.get(process)
        if ch is None or not ch.alive:
            raise RuntimeError("process is not reachable")
        resp = ch.request("add_thread", timeout=8, name=name, task=task)
        if not resp.get("ok"):
            raise RuntimeError(resp.get("error", "could not create thread"))
        thread = resp["thread"]
        # Record what the owning process told us, so the thread is never absent from a
        # snapshot even if the next "info" refresh is slow. A later refresh replaces it.
        rec.last_threads = [t for t in rec.last_threads if t.get("key") != thread["key"]] + [dict(thread)]
        return thread

    def _descendants(self, lid):
        out = []
        for rec in list(self.procs.values()):
            if rec.parent == lid:
                out.extend(self._descendants(rec.lid))
                out.append(rec.lid)
        return out

    # Stop a managed process, optionally with its children.
    def op_terminate(self, process, cascade=True):
        rec = self.procs.get(process)
        if rec is None:
            raise ValueError("process does not exist")
        order = (self._descendants(process) if cascade else []) + [process]
        done = []
        for lid in order:
            if self._terminate_one(self.procs[lid]):
                done.append(lid)
        return {"terminated": done}

    def _terminate_one(self, rec):
        if rec.terminated:
            return False
        ch = self.channels.get(rec.lid)
        if ch and ch.alive:
            ch.notify("exit")                    # polite: worker stops its threads and exits
        self._wait_dead(rec.pid, 2.0)
        if pid_alive(rec.pid):
            kill_pid(rec.pid)                    # forceful
            self._wait_dead(rec.pid, 2.0)
        rec.terminated = True
        rec.ended = time.time()
        if ch:
            ch.close()
        return True

    @staticmethod
    def _wait_dead(pid, timeout):
        end = time.time() + timeout
        while time.time() < end and pid_alive(pid):
            time.sleep(0.05)

    def op_forget_terminated(self):
        with self.lock:
            for lid in [l for l, r in self.procs.items() if r.terminated]:
                self.procs.pop(lid, None)
                self.channels.pop(lid, None)
        return {}

    def op_reset(self):
        for rec in [r for r in list(self.procs.values()) if r.parent is None]:
            for lid in self._descendants(rec.lid) + [rec.lid]:
                self._terminate_one(self.procs[lid])
        with self.lock:
            self.procs.clear()
            self.channels.clear()
        self._reap_roots()
        return {}

    def op_shutdown(self):
        self.op_reset()
        return {}

    def _reap_roots(self):
        for p in list(self.root_procs):
            try:
                p.join(0)
                if not p.is_alive():
                    self.root_procs.remove(p)
            except Exception:
                pass

    # -- snapshot ---------------------------------------------------------
    def op_snapshot(self):
        self._reap_roots()
        return {
            "env": self.env, "mode": self.mode, "agent_pid": os.getpid(), "time": time.time(),
            "processes": [self._describe(r) for r in list(self.procs.values())],
        }

    def _describe(self, rec):
        mi = None if rec.terminated else self.monitor.info(rec.pid)
        if mi is not None and rec.create_time and mi.get("create_time") \
                and abs(mi["create_time"] - rec.create_time) > 2:
            mi = None                              # pid was reused by something else
        if mi is not None and not rec.create_time:
            rec.create_time = mi.get("create_time")
        if mi is None and not rec.terminated:
            rec.terminated = True
            rec.ended = time.time()
        parent_rec = self.procs.get(rec.parent) if rec.parent else None
        expected_ppid = parent_rec.pid if parent_rec else os.getpid()
        d = {
            "lid": rec.lid, "name": rec.name, "parent": rec.parent, "pid": rec.pid,
            "created": rec.created, "ended": rec.ended,
            "alive": not rec.terminated, "status": "terminated" if rec.terminated else "running",
            "expected_ppid": expected_ppid,
        }
        if mi is not None:
            threads, main_tid = rec.last_threads, rec.main_tid
            stale = True
            ch = self.channels.get(rec.lid)
            if ch and ch.alive:
                try:
                    resp = ch.request("info", timeout=1.5)
                    threads, main_tid = resp["threads"], resp["main_tid"]
                    rec.last_threads, rec.main_tid = threads, main_tid
                    rec.info_error, stale = None, False
                except Exception as exc:  # noqa: BLE001
                    # Keep the last thread list the owning process gave us, but say it is not fresh.
                    # No retry here: queueing more work behind a busy worker only makes it slower;
                    # the UI refreshes every second, so the next snapshot is the retry.
                    rec.info_error = "%s: %s" % (type(exc).__name__, exc)
                    dbg("info for %s failed: %s" % (rec.lid, rec.info_error))
            else:
                rec.info_error = "process is not reachable"
            for t in threads:
                t["cpu_time"] = mi["threads"].get(t["tid"])
            rec.last_ppid = mi["ppid"]
            d.update(
                ppid=mi["ppid"], os_name=mi["name"], os_state=mi["os_state"],
                os_threads=mi["num_threads"], memory_mb=round(mi["rss"] / 1048576.0, 1),
                cpu_percent=round(mi["cpu_percent"], 1), main_tid=main_tid,
                orphaned=(mi["ppid"] != expected_ppid),
                threads=threads, threads_stale=stale, info_error=rec.info_error,
                os_thread_ids=sorted(mi["threads"]),
            )
        else:
            d.update(
                ppid=rec.last_ppid, os_name=None, os_state="terminated", os_threads=0,
                memory_mb=0, cpu_percent=0, main_tid=rec.main_tid, orphaned=False,
                threads=[dict(t, state="terminated") for t in rec.last_threads],
                threads_stale=False, info_error=None, os_thread_ids=[],
            )
        return d


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------
def _write_all(fd, data):
    view = memoryview(data)
    while view:
        n = os.write(fd, view)
        view = view[n:]


def environment_info(mode):
    info = {
        "os": platform.system(), "release": platform.release(), "python": platform.python_version(),
        "mode": mode, "uses_fork": bool(mode == "fork" and HAS_FORK), "psutil": bool(psutil),
        "pid": os.getpid(), "hostname": platform.node(), "tasks": TASK_CATALOG,
        "cpu_count": os.cpu_count(),
    }
    try:
        rel = platform.freedesktop_os_release()
        info["distro"] = rel.get("PRETTY_NAME") or rel.get("NAME")
    except Exception:
        pass
    if IS_WINDOWS:
        info["distro"] = "Windows " + platform.release()
    return info


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--env", default="linux" if not IS_WINDOWS else "windows")
    ap.add_argument("--mode", choices=["fork", "spawn"], default=None)
    args = ap.parse_args()
    mode = args.mode or ("fork" if HAS_FORK else "spawn")
    if mode == "fork" and not HAS_FORK:
        mode = "spawn"

    if IS_WINDOWS:
        # Use the base Python interpreter (not the venv launcher) so no extra wrapper process
        # sits between parent and child; prefer pythonw.exe so no console window flashes.
        base = getattr(sys, "_base_executable", sys.executable) or sys.executable
        pyw = os.path.join(os.path.dirname(base), "pythonw.exe")
        multiprocessing.set_executable(pyw if os.path.exists(pyw) else base)
    else:
        if mode == "fork":
            signal.signal(signal.SIGCHLD, signal.SIG_IGN)  # let Linux reap exited children automatically

    # Redirect stdin/stdout to /dev/null so stray prints cannot corrupt the JSON pipe
    out_fd = os.dup(1)
    proto_in = os.fdopen(os.dup(0), "rb")
    devnull = os.open(os.devnull, os.O_RDWR)
    os.dup2(devnull, 1)
    os.dup2(devnull, 0)

    def send(obj):
        _write_all(out_fd, (json.dumps(obj, separators=(",", ":")) + "\n").encode("utf-8"))

    agent = Agent(args.env, mode)
    send({"event": "ready", "info": environment_info(mode)})

    for raw in proto_in:
        raw = raw.strip()
        if not raw:
            continue
        try:
            req = json.loads(raw.decode("utf-8"))
        except ValueError:
            continue
        try:
            result = agent.dispatch(req.get("op"), req.get("args") or {})
            send({"id": req.get("id"), "ok": True, "result": result})
        except Exception as exc:
            dbg(traceback.format_exc())
            send({"id": req.get("id"), "ok": False, "error": "%s" % exc})
        if req.get("op") == "shutdown":
            break
    # stdin closed (backend gone) or shutdown requested: clean everything up
    try:
        agent.op_reset()
    finally:
        os._exit(0)


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
