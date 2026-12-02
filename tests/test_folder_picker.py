"""Windows DPI regression checks in a fresh chooser process, without showing UI."""

from __future__ import annotations

import subprocess
import sys

import pytest


@pytest.mark.skipif(
    sys.platform != "win32" or sys.getwindowsversion().build < 15063,
    reason="Per Monitor v2 requires Windows 10 build 15063 or later",
)
def test_chooser_process_uses_per_monitor_v2_before_creating_windows() -> None:
    result = subprocess.run(
        [sys.executable, "-c", """
import ctypes
from agenthex.folder_picker import _enable_high_dpi

_enable_high_dpi()
user32 = ctypes.windll.user32
user32.GetThreadDpiAwarenessContext.restype = ctypes.c_void_p
user32.AreDpiAwarenessContextsEqual.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
context = user32.GetThreadDpiAwarenessContext()
assert user32.AreDpiAwarenessContextsEqual(context, ctypes.c_void_p(-4))

# An executable or an earlier call may have already established this default.
_enable_high_dpi()
assert user32.AreDpiAwarenessContextsEqual(user32.GetThreadDpiAwarenessContext(), context)
"""],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
