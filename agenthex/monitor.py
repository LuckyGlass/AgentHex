"""The terminal monitor: a read-only view of one bus, in the terminal (plan section 16).

It is for the owner who wants the bus in a terminal rather than in a browser. It
opens the store so that it cannot write, settles nothing, and shows what AgentHex
has recorded and what the System has issued: it infers nothing.

**This file is an interface.** `main` is called by the command line (`agenthex
monitor ...`) with the arguments after `monitor` and the directory of the bus; how
they are parsed is decided here. The body is to be written. Until then the command
says that the monitor is not built, in the contract's own form, and exits 1.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any


def main(argv: list[str], *, bus_dir: Path) -> int:
    """`agenthex monitor [options] --bus DIR`: the live view, until it is quit.

    `argv` holds what came after `monitor`; `bus_dir` is where the bus is. The
    arguments are parsed here, so that the command line need not know them. What
    the predecessor's monitor took is the starting point: a live view with
    single-key control (quit, older, newer, pause, refresh), and `--once`, `--json`,
    `--locks`, `--show` for whole bodies with their threads, with `--wp` and
    `--role` narrowing the message flow. Here a package is narrowed with its id.

    Returns the exit code. It prints text, not JSON: it is the one command that is
    a view and not a call. It must restore the console mode and leave the cursor
    visible on every way out, and it must never write to the bus.
    """
    import sys

    print("The terminal monitor is not built yet.", file=sys.stderr)
    return 1


def frame(data: dict[str, Any], *, width: int, height: int, color: bool) -> list[str]:
    """The lines of one screen, from what `status` and `log` give.

    A pure function of its input, so that it is tested without a terminal. No line
    is wider than `width` terminal cells, Chinese text counted as two, and colour
    codes never break the layout. There are at most `height` lines; when the
    essential lines do not fit, the last one says how many are hidden.
    """
    raise NotImplementedError
