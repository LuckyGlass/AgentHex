"""A walkthrough of AgentHex on a real clock, through the real command line.

    python tools/demo.py [--workspace DIR]

Everything is done the way an agent would do it: one `agenthex` command after
another, each a process of its own, with nothing injected and nothing faked. The
walkthrough starts by doing what the owner does, which is to start AgentHex: while
it is not running a bus is stopped and nothing on it may be changed, and while it
is, it keeps the clock of every bus (D66, D67). The only shortcuts are short
settings, so that the whole thing takes about a minute instead of an hour, and a
scratch workspace and a scratch registry that are removed afterwards unless a
workspace is given. Every command is printed before what it printed.

While it runs, the control panel of this platform is at the address it prints.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent

PROFILE = {
    "planner": ("antigravity", "slices work and integrates", "the plan"),
    "coder": ("codex", "implements inside locked paths", "the implementation"),
    "reviewer": ("zcode", "audits and never edits", "the review"),
}

# Short settings, so that waiting is seconds and not minutes.
SETTINGS = {
    "due.question": "3s",
    "hard_due.question": "6s",
    "ask_hold": "3s",
    "vote_due": "3s",
    "vote_hard_due": "8s",
    "away_max": "10s",
}
POLL = "5s"
# The platform's mark is fresh when its last beat is less than this old.
FRESH_S = 3.0


def free_port() -> int:
    """A port nobody holds, for the platform of this walkthrough."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


class Demo:
    def __init__(self, workspace: Path, home: Path) -> None:
        self.workspace = workspace
        self.bus = workspace / ".agenthex"
        self.home = home
        self.key = ""
        self.platform: subprocess.Popen[str] | None = None
        self.port = 0
        env = dict(os.environ)
        env["PYTHONPATH"] = str(ROOT)
        env["PYTHONIOENCODING"] = "utf-8"
        # The registry and the mark are this walkthrough's own.
        env["AGENTHEX_HOME"] = str(home)
        env.pop("AGENTHEX_BUS", None)
        env.pop("AGENTHEX_TOKEN", None)
        self.env = env

    def start(self) -> None:
        """Start AgentHex for this walkthrough, as the owner starts it.

        Nothing on a bus may change while it is not running (D67), and it is what
        keeps the clocks (D66).
        """
        self.port = free_port()
        argv = [sys.executable, "-m", "agenthex", "serve", "--port", str(self.port), "--no-open"]
        self.platform = subprocess.Popen(
            argv, cwd=self.workspace, env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        mark = self.home / "platform.json"
        limit = time.monotonic() + 30
        while time.monotonic() < limit:
            try:
                beat = float(json.loads(mark.read_text(encoding="utf-8"))["beat"])
            except (OSError, ValueError, KeyError):
                beat = 0.0
            if time.time() - beat < FRESH_S:
                return
            time.sleep(0.2)
        raise SystemExit("STOPPED: AgentHex did not start, so nothing can be shown.")

    def stop(self) -> None:
        if self.platform is not None:
            self.platform.terminate()
            try:
                self.platform.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.platform.kill()

    def run(self, *args: object) -> dict[str, Any]:
        """One command, one process. It must succeed, or the walkthrough stops."""
        argv = [sys.executable, "-m", "agenthex", *(str(a) for a in args)]
        proc = subprocess.run(
            argv, cwd=self.workspace, env=self.env, capture_output=True, encoding="utf-8"
        )
        lines = proc.stdout.strip().splitlines()
        out = json.loads(lines[-1]) if lines else {"ok": False, "error": {"message": proc.stderr[-400:]}}
        if proc.returncode != 0 or not out.get("ok"):
            raise SystemExit(
                f"STOPPED: `agenthex {' '.join(str(a) for a in args)}` failed\n  {json.dumps(out, ensure_ascii=False)}"
            )
        return out

    def step(self, title: str, *args: object) -> dict[str, Any]:
        print(f"\n== {title}")
        print(f"   $ agenthex {' '.join(str(a) for a in args)}")
        out = self.run(*args)
        if args and args[0] == "status":
            show_status(out)
        else:
            print("   " + json.dumps(out, ensure_ascii=False)[:700])
        return out

    def refused(self, title: str, *args: object) -> None:
        """A command that is meant to fail, shown for what it says."""
        print(f"\n== {title}")
        print(f"   $ agenthex {' '.join(str(a) for a in args)}")
        argv = [sys.executable, "-m", "agenthex", *(str(a) for a in args)]
        proc = subprocess.run(
            argv, cwd=self.workspace, env=self.env, capture_output=True, encoding="utf-8"
        )
        lines = proc.stdout.strip().splitlines()
        out = json.loads(lines[-1]) if lines else {}
        print(f"   (exit {proc.returncode}) " + json.dumps(out, ensure_ascii=False)[:700])

    def drain(self, role: str) -> int:
        """Read what is waiting and acknowledge all of it, as a member does."""
        inbox = self.run("recv", "--as", role)
        for view in inbox["messages"]:
            self.run("ack", "--as", role, "--msg-id", view["msg_id"])
        return len(inbox["messages"])

    def wait(self, seconds: float, why: str) -> None:
        print(f"\n   ... waiting {seconds:g}s: {why}")
        time.sleep(seconds)


def show_status(out: dict[str, Any]) -> None:
    """The owner's glance at the bus, on a few lines instead of one long line."""
    bus = out["bus"]
    print(
        f"   bus: {bus['state']}, {bus['members']} on it"
        f" ({bus['present']} present, {bus['unreachable']} unreachable), {out['warnings']} warnings so far"
    )
    for m in out["members"]:
        line = (
            f"     - {m['role']:<9} {m['state']:<11} quiet {m['quiet_for_ms'] // 1000}s"
            f" of {m['poll_interval_ms'] // 1000}s allowed"
        )
        if m.get("away"):
            line += f", away until {m['away']['until'][11:19]} ({m['away']['note']})"
        print(line)
    for kind, items in (("proposal", out["proposals"]), ("ask", out["asks"])):
        for item in items:
            line = f"     - {kind} {item['msg_id']} from {item['sender']}: waiting on {', '.join(item['awaiting']) or 'nobody'}"
            if item.get("holder"):
                line += f", held by {item['holder']}"
            print(line)
    for d in out["next_deadlines"][:4]:
        print(f"     - next: {d['rule']} ({d['about']}) at {d['due_at'][11:19]}")


def join(demo: Demo, role: str, voters: list[str]) -> dict[str, Any]:
    platform, characteristics, responsibilities = PROFILE[role]
    profile = demo.workspace / f"{role}.profile.json"
    profile.write_text(
        json.dumps(
            {
                "role": role,
                "platform": platform,
                "characteristics": characteristics,
                "responsibilities": responsibilities,
                "poll_interval": POLL,
            }
        ),
        encoding="utf-8",
    )
    request = demo.step(
        f"{role} asks to join", "join", "--as", role, "--profile", profile, "--key", demo.key
    )["request"]
    for voter in voters:
        demo.step(f"{voter} votes on request {request}", "vote", "--as", voter, "--msg-id", request, "--accept")
    status = demo.step(f"{role} reads the outcome", "join", "--status", request, "--key", demo.key)
    for voter in voters:
        demo.drain(voter)
    return status


def walkthrough(demo: Demo) -> None:
    print(
        "AgentHex walkthrough: one bus, three members, a real clock, short settings.\n"
        f"The platform of this walkthrough is running: its control panel is at http://127.0.0.1:{demo.port}/"
    )
    made = demo.step("the owner makes a bus", "create", "--workspace", demo.workspace)
    demo.key = made["key"]
    for key, value in SETTINGS.items():
        demo.run("config", "set", key, value)
    print("\n   (settings shortened: " + ", ".join(f"{k}={v}" for k, v in SETTINGS.items()) + ")")

    # ---- joining
    first = join(demo, "planner", [])
    assert first["state"] == "accepted", first
    join(demo, "coder", ["planner"])
    join(demo, "reviewer", ["planner", "coder"])
    demo.step("the owner looks at the bus", "status")
    demo.drain("reviewer")

    # ---- an ask and its answer
    ask = demo.step(
        "planner asks coder a question",
        "send", "--as", "planner", "--to", "coder", "--kind", "question",
        "--body", "Which file holds the lock registry?",
    )
    demo.step("coder reads its inbox", "recv", "--as", "coder")
    demo.step("coder acknowledges it", "ack", "--as", "coder", "--msg-id", ask["msg_id"])
    answer = demo.step(
        "coder answers in the thread",
        "send", "--as", "coder", "--to", "planner", "--kind", "report",
        "--reply-to", ask["msg_id"], "--body", "It is agenthex/store.py.",
    )
    demo.step("planner reads the answer", "recv", "--as", "planner")
    demo.run("ack", "--as", "planner", "--msg-id", answer["msg_id"])

    # ---- one answer is enough: the first to read holds the ask
    held = demo.step(
        "reviewer asks planner and coder, and one answer is enough",
        "send", "--as", "reviewer", "--to", "planner,coder", "--kind", "question",
        "--answer", "one", "--body", "Anyone: is the store in WAL mode?",
    )
    demo.step("planner reads first, and so holds it", "recv", "--as", "planner")
    demo.step("coder reads, and is not shown it", "recv", "--as", "coder")
    demo.step(
        "planner answers, which settles the ask",
        "send", "--as", "planner", "--to", "reviewer", "--kind", "report",
        "--reply-to", held["msg_id"], "--body", "Yes, always.",
    )
    demo.refused(
        "coder answers too, and is refused",
        "send", "--as", "coder", "--to", "reviewer", "--kind", "report",
        "--reply-to", held["msg_id"], "--body", "Yes.",
    )
    demo.drain("reviewer")

    # ---- presence: away, a probe, and unreachable
    #
    # A call is the proof of life: whoever calls is seen, and needs no probe. Nobody
    # has to advance the bus here: the platform does it on its own clock, while
    # planner and reviewer say nothing and coder has declared itself away.
    demo.step("coder declares a long task", "away", "--as", "coder", "30s", "--note", "full test suite")
    demo.wait(6, "planner and reviewer have said nothing for 6s, with an interval of 5s")
    demo.step("the owner looks, and changes nothing: the platform's clock has sent the probes", "status")
    demo.wait(6, "a probe gives one more interval, 5s, and neither of them says anything")
    demo.step("the owner looks: whoever did not answer its probe is unreachable", "status")
    demo.step("planner reads: the others are told", "recv", "--as", "planner")
    demo.drain("planner")
    demo.step("reviewer calls again, and is back", "recv", "--as", "reviewer")
    demo.step("planner reads: reviewer is back", "recv", "--as", "planner")
    demo.drain("planner")

    # ---- an ask nobody answers is withdrawn
    demo.step(
        "planner asks coder, who has gone quiet",
        "send", "--as", "planner", "--to", "coder", "--kind", "question",
        "--body", "Quick: which test runner?",
    )
    demo.wait(7, "the ask is due at 3s and withdrawn at 6s; coder has not called")
    demo.step("planner reads: the ask was withdrawn", "recv", "--as", "planner")
    demo.drain("planner")
    demo.drain("coder")

    # ---- ending the session
    proposal = demo.step("coder proposes to end the session", "end", "--as", "coder", "--note", "the work is done")
    for voter in ("planner", "reviewer", "coder"):
        demo.step(f"{voter} accepts", "vote", "--as", voter, "--msg-id", proposal["request"], "--accept")
    demo.step("the bus is closing", "status")
    for who in ("reviewer", "coder", "planner"):
        demo.step(f"{who} leaves with a handoff", "leave", "--as", who, "--handoff", f"{who}: all done")
    demo.step("the bus is closed and stays readable", "status")

    log = demo.run("log")
    print(f"\n== the whole log, {len(log['messages'])} messages")
    for view in log["messages"]:
        marks = "".join("o" if role not in view["acks"] else "x" for role in view["recipients"])
        print(
            f"   {view['created_at'][11:23]}  {view['sender']:>7} -> {','.join(view['recipients'])} [{marks}]"
            f" [{view['kind']}] {view['body'][:64].replace(chr(10), ' ')}"
        )
    print("\n   (x: acknowledged, o: not yet)")


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--workspace", type=Path, help="keep the bus in this workspace")
    args = parser.parse_args(argv)
    if args.workspace:
        workspace = args.workspace.resolve()
        workspace.mkdir(parents=True, exist_ok=True)
        parent = workspace
    else:
        parent = Path(tempfile.mkdtemp(prefix="agenthex-demo-"))
        workspace = parent / "workspace"
        workspace.mkdir()
    demo = Demo(workspace, parent / "agenthex-home")
    try:
        demo.start()
        walkthrough(demo)
    finally:
        demo.stop()
        if not args.workspace:
            shutil.rmtree(parent, ignore_errors=True)
    if args.workspace:
        print(
            f"\nThe bus is kept at {demo.bus}, and the platform of the walkthrough has stopped."
            " To go on with it by hand, start AgentHex in this directory with"
            f" AGENTHEX_HOME set to {demo.home}."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
