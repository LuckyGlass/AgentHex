"""Diagnostics for the timer experiment: why a started process does or does not survive.

    python tools/timer_experiment.py probe

Reads what can be read about this process, and tries the two ways of starting a
detached child without keeping it. Prints JSON; changes nothing that lasts.
"""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
from ctypes import wintypes


def probe() -> dict[str, object]:
    out: dict[str, object] = {"os": os.name, "pid": os.getpid()}
    if os.name != "nt":
        out["note"] = "the job object is a Windows thing"
        return out
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.IsProcessInJob.argtypes = [wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL)]
    in_job = wintypes.BOOL()
    kernel32.IsProcessInJob(kernel32.GetCurrentProcess(), None, ctypes.byref(in_job))
    out["this_process_in_a_job"] = bool(in_job.value)

    silent = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    out["has_breakaway_flag"] = hasattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB")
    for name, flags in (
        ("with_breakaway", silent | subprocess.CREATE_BREAKAWAY_FROM_JOB),
        ("without_breakaway", silent),
    ):
        try:
            child = subprocess.Popen(
                [sys.executable, "-c", "import time; time.sleep(30)"],
                creationflags=flags,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
            )
        except OSError as exc:
            out[name] = {"started": False, "error": f"{type(exc).__name__}: {exc}"}
            continue
        flags_out = wintypes.DWORD()
        kernel32.IsProcessInJob.argtypes = [wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL)]
        child_in_job = wintypes.BOOL()
        kernel32.IsProcessInJob(wintypes.HANDLE(int(child._handle)), None, ctypes.byref(child_in_job))
        out[name] = {
            "started": True,
            "pid": child.pid,
            "child_in_a_job": bool(child_in_job.value),
        }
        child.kill()
        child.wait(timeout=10)
    return out


if __name__ == "__main__":
    print(json.dumps(probe()))
