"""The native folder chooser, run in its own process and GUI main thread."""

from __future__ import annotations

import json
import sys
from pathlib import Path


def _enable_high_dpi() -> None:
    """Set awareness in the chooser process before Tk can create an HWND."""
    if sys.platform != "win32":
        return
    import ctypes

    try:
        set_context = ctypes.windll.user32.SetProcessDpiAwarenessContext
    except AttributeError:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)  # Per monitor (Windows 8.1).
        except (AttributeError, OSError):
            ctypes.windll.user32.SetProcessDPIAware()  # System DPI (older Windows).
    else:
        set_context.argtypes = [ctypes.c_void_p]
        set_context.restype = ctypes.c_int
        # The pseudo-handle must be pointer-sized, including on 64-bit Python.
        # A failure also means the executable already established its awareness;
        # Windows does not allow that process default to be set a second time.
        set_context(ctypes.c_void_p(-4))  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2.


def choose(initial: str, language: str) -> str | None:
    _enable_high_dpi()
    import tkinter
    from tkinter import filedialog

    try:
        start = Path(initial) if initial else Path.home()
        if not start.is_absolute() or not start.is_dir():
            start = Path.home()
    except (OSError, ValueError):
        start = Path.home()
    root = tkinter.Tk()
    try:
        root.withdraw()
        root.attributes("-topmost", True)
        selected = filedialog.askdirectory(
            parent=root,
            title="选取工作区文件夹" if language == "zh" else "Select workspace folder",
            initialdir=str(start),
            mustexist=True,
        )
        return str(Path(selected).resolve()) if selected else None
    finally:
        root.destroy()


def main() -> None:
    try:
        selected = choose(sys.argv[1], sys.argv[2])
    except Exception:
        # No toolkit or desktop: the page keeps manual path entry available.
        print(json.dumps({"ok": False}))
        return
    print(json.dumps({"ok": True, "path": selected}))


if __name__ == "__main__":
    main()
