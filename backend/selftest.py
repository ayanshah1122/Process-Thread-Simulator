"""Self-test: loads all five scenarios in every available environment and checks that the
operating system really reports the structure the simulator claims.

Run from the project folder:
    backend\\.venv\\Scripts\\python.exe backend\\selftest.py        (Windows)
    python3 backend/selftest.py                                      (Linux)
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app import scenarios as sc  # noqa: E402
from app.agent_client import AgentError  # noqa: E402
from app.environments import Environments  # noqa: E402
from app.session import Session  # noqa: E402

failures: list[str] = []


def check(cond: bool, message: str, detail: str = "") -> None:
    print(("  [ OK ] " if cond else "  [FAIL] ") + message)
    if not cond:
        failures.append(message)
        if detail:
            print("         " + detail)


def process_view(session: Session, lid: str) -> dict:
    return next(p for p in session.snapshot()["processes"] if p["lid"] == lid)


def settled_os_threads(session: Session, lid: str, timeout: float = 8.0) -> int:
    """OS thread count of a process once it stops changing (a fresh Windows process can briefly
    carry loader/thread-pool threads that are not ours). Returns the last value seen."""
    end, last = time.time() + timeout, None
    while True:
        now = process_view(session, lid)["os_threads"]
        if now == last or time.time() > end:
            return now
        last = now
        time.sleep(0.4)


def wait_until(fn, timeout: float = 8.0, step: float = 0.3):
    """Re-sample a real measurement until `fn` accepts it or the time is up. Returns the last sample."""
    end = time.time() + timeout
    while True:
        sample = fn()
        if sample["ok"] or time.time() > end:
            return sample
        time.sleep(step)


def run_env(envs: Environments, session: Session, env_name: str) -> None:
    env = envs.get(env_name)
    print(f"\n=== {env.label}: {env.detail}")
    if env.state != "ready":
        print("  skipped (not available)")
        return
    for scenario in session.scenarios.values():
        print(f"\n- {scenario['title']}  [{scenario['category']}]")
        snap = session.load(scenario["id"], env_name)
        procs = {p["lid"]: p for p in snap["processes"]}
        expected = scenario["processes"]
        check(len(procs) == len(expected), f"{len(expected)} processes created (got {len(procs)})")
        check(all(p["alive"] for p in procs.values()), "all processes running")
        check(len({p["pid"] for p in procs.values()}) == len(procs), "every process has a unique real PID")
        bad_ppid = [p["name"] for p in procs.values() if p["ppid"] != p["expected_ppid"]]
        check(not bad_ppid, "real PPID equals the selected parent's PID" + (f"  (mismatch: {bad_ppid})" if bad_ppid else ""))
        want_threads = sum(len(p["threads"]) for p in expected)
        got_threads = sum(len(p["threads"]) for p in procs.values())
        check(got_threads == want_threads, f"{want_threads} managed threads inside their processes (got {got_threads})")
        time.sleep(1.5)
        snap = session.snapshot()
        threads = [t for p in snap["processes"] for t in p["threads"]]
        check(all(t["tid"] for t in threads), "every thread reports a real OS thread id")
        check(all(t["iterations"] > 0 for t in threads), "every thread is executing (iterations > 0)")
        for p in snap["processes"]:
            if p["threads"]:
                check(p["os_threads"] >= len(p["threads"]) + 1,
                      f"{p['name']}: OS reports {p['os_threads']} threads for {len(p['threads'])} managed (+ main)")

    # dynamic operations on the last scenario
    print("\n- dynamic operations")
    snap = session.snapshot()
    parent = snap["processes"][0]["lid"]
    child = session.add_process("Dynamic Child", parent, None)
    check(child["ppid"] == child["expected_ppid"] == snap["processes"][0]["pid"], "dynamic child's PPID is the chosen parent")

    baseline = settled_os_threads(session, child["lid"])          # threads the OS gives a process before we add any
    made = session.add_thread(child["lid"], "Dynamic Thread", "compute")

    def sample():
        me = process_view(session, child["lid"])
        managed = me["threads"]
        return {
            "ok": len(managed) == 1 and me["os_threads"] == baseline + 1
                  and bool(managed) and managed[0]["tid"] in me["os_thread_ids"],
            "me": me,
        }

    got = wait_until(sample)
    me = got["me"]
    detail = (f"baseline OS threads={baseline}, now={me['os_threads']}, managed={[(t['name'], t['tid']) for t in me['threads']]}, "
              f"os_thread_ids={me['os_thread_ids']}, stale={me.get('threads_stale')}, info_error={me.get('info_error')}")
    print("         " + detail)
    check(len(me["threads"]) == 1, "dynamic thread is reported by its owning process (1 managed thread)", detail)
    check(bool(me["threads"]) and me["threads"][0]["tid"] == made["tid"] and made["tid"] in me["os_thread_ids"],
          "dynamic thread's real TID is one of the OS-reported threads of that process", detail)
    check(me["os_threads"] == baseline + 1,
          f"OS reports exactly one more thread than before ({baseline} -> {baseline + 1}; on Linux that is 1 -> 2)", detail)
    session.terminate(child["lid"], True)
    snap = session.snapshot()
    me = next(p for p in snap["processes"] if p["lid"] == child["lid"])
    check(me["status"] == "terminated", "terminate works")
    session.reset()


def main() -> int:
    envs = Environments()
    envs.probe()
    session = Session(envs, sc.load_scenarios())
    check(len(session.scenarios) == 5, "exactly five scenarios are defined")
    try:
        for name in ("linux", "windows"):
            run_env(envs, session, name)
    except AgentError as exc:
        check(False, f"agent error: {exc}")
    finally:
        envs.stop_all()
    print("\n" + ("ALL CHECKS PASSED" if not failures else f"{len(failures)} CHECK(S) FAILED"))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
