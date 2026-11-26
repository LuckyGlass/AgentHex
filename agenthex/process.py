"""Starting and watching detached processes: what the timer and its experiment share.

The timer has to outlive the call that starts it. That is one call on a platform's
shell, which may be a sandbox: the child may be killed when the call ends, or may
not be allowed to leave the sandbox at all. So starting is done in one place, and
plan section 6.4 has the experiment that tries it on each platform.
"""

from __future__ import annotations

import os
import subprocess
import sys

# On Windows, a call that asks whether a process is alive must not use os.kill: with
# a signal other than a control event it terminates the process.
if os.name == "nt":  # pragma: no branch - one platform per run
    import ctypes
    from ctypes import wintypes

    _SYNCHRONIZE = 0x00100000
    _WAIT_TIMEOUT = 0x102
    _ERROR_ACCESS_DENIED = 5

    def is_alive(pid: int) -> bool:
        """Whether a process with this id is still running.

        When it cannot be told, because the process belongs to something that refuses
        the question, the answer is that it is: a second timer does no harm (plan
        section 6.4), and a missing one loses time.
        """
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel32.OpenProcess(_SYNCHRONIZE, False, pid)
        if not handle:
            return ctypes.get_last_error() == _ERROR_ACCESS_DENIED
        try:
            return kernel32.WaitForSingleObject(handle, 0) == _WAIT_TIMEOUT
        finally:
            kernel32.CloseHandle(handle)

else:  # pragma: no cover - not the platform this was built on

    def is_alive(pid: int) -> bool:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True


def interpreter_command(args: list[str]) -> list[str]:
    """The command that runs this program with these arguments, as `agenthex <args>`.

    From a checkout that is `python -m agenthex <args>`; from the single executable
    it is the executable itself.
    """
    if getattr(sys, "frozen", False):
        return [sys.executable, *args]
    return [sys.executable, "-m", "agenthex", *args]


def spawn_detached(args: list[str], *, cwd: str | None = None) -> int:
    """Start a process that outlives this one, with nothing tied to this one.

    It gets no stdin, and its output is dropped: there is nobody to show it to. What
    it has to say goes into the bus directory. Returns the id of the process started.
    """
    common: dict[str, object] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
        "cwd": cwd,
    }
    if os.name == "nt":
        detached = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        # A sandbox often keeps its processes in a job and kills the job when the
        # call ends. Leaving the job is asked for first; where that is refused, the
        # process is started inside it all the same and lives as long as the job does.
        try:
            return subprocess.Popen(
                args, creationflags=detached | subprocess.CREATE_BREAKAWAY_FROM_JOB, **common
            ).pid
        except PermissionError:
            pass
        return subprocess.Popen(args, creationflags=detached, **common).pid
    return subprocess.Popen(args, start_new_session=True, **common).pid
