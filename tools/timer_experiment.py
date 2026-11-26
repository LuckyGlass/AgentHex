"""The timer experiment of plan section 6.4: does a process outlive the call that started it?

Run from an agent's shell on the platform to be tried, in three separate calls:

    python tools/timer_experiment.py spawn --dir <an empty directory>
    ... the call that started it ends; wait a minute ...
    python tools/timer_experiment.py check --dir <the same directory>
    python tools/timer_experiment.py stop  --dir <the same directory>

`spawn` starts a process the way the timer is started, and returns at once. The
process writes its beat to the directory twice a second. `check` tells whether it is
still running and how long it has kept going since the call that started it ended.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agenthex import process  # noqa: E402

BEAT_FILE = "beat.json"
STOP_FILE = "stop"
BEAT_SECONDS = 0.5
LIFE_SECONDS = 30 * 60


def _write(path: Path, text: str) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def child(directory: Path) -> int:
    """Beat until told to stop. This is what stands in for the timer."""
    directory.mkdir(parents=True, exist_ok=True)
    limit = time.monotonic() + LIFE_SECONDS
    beats = 0
    while time.monotonic() < limit:
        if (directory / STOP_FILE).exists():
            return 0
        beats += 1
        _write(
            directory / BEAT_FILE,
            json.dumps({"pid": os.getpid(), "beat": time.time(), "beats": beats}),
        )
        time.sleep(BEAT_SECONDS)
    return 0


def spawn(directory: Path) -> dict[str, object]:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / STOP_FILE).unlink(missing_ok=True)
    (directory / BEAT_FILE).unlink(missing_ok=True)
    args = [sys.executable, str(Path(__file__).resolve()), "child", "--dir", str(directory)]
    pid = process.spawn_detached(args, cwd=str(directory))
    return {"ok": True, "pid": pid, "started": time.time()}


def check(directory: Path) -> dict[str, object]:
    path = directory / BEAT_FILE
    if not path.exists():
        return {"ok": True, "alive": False, "reason": "the process never wrote a beat"}
    state = json.loads(path.read_text(encoding="utf-8"))
    age = time.time() - float(state["beat"])
    alive = process.is_alive(int(state["pid"]))
    return {
        "ok": True,
        "alive": alive,
        "pid": state["pid"],
        "beats": state["beats"],
        "last_beat_ago_s": round(age, 1),
        "kept_running_s": round(float(state["beats"]) * BEAT_SECONDS, 1),
        "verdict": "outlived the call" if alive and age < 5 else "did not outlive the call",
    }


def stop(directory: Path) -> dict[str, object]:
    (directory / STOP_FILE).write_text("", encoding="utf-8")
    return {"ok": True}


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="timer_experiment", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("spawn", "check", "stop", "child"):
        p = sub.add_parser(name)
        p.add_argument("--dir", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "child":
        return child(args.dir)
    result = {"spawn": spawn, "check": check, "stop": stop}[args.command](args.dir)
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
