"""The platform: what runs in the background, and what the owner sees in a browser.

Two things live here (plan sections 5.1 and 6.4, D66, D67):

- **The clock.** AgentHex looks at every open bus about once a second and settles
  whatever is due. It is the same settling a command runs. While it is not running
  a bus is `stopped`: a command that would change something is refused, by the mark
  the platform leaves beside the registry.
- **The pages.** A small HTTP server on the loopback address serves the control
  panel and the panel of one bus, and answers them with JSON. It is the only place
  from which the owner's commands are given across buses.

It is a local program and not a network service: it listens on the loopback address
only, accepts no `Host` header but its own, and changes nothing on a POST that does
not carry the token it gave its own page.
"""

from __future__ import annotations

import io
import json
import os
import secrets
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import webbrowser
from collections.abc import Callable
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, TextIO
from urllib.parse import parse_qs, unquote, urlparse

from agenthex import __version__, busdir, clock as clockmod, identity, registry, settling, store as storemod
from agenthex import rules  # noqa: F401 - importing registers every deadline rule
from agenthex.clock import Clock, SystemClock
from agenthex.errors import HexError
from agenthex.store import CLOSED, Store

DEFAULT_PORT = 7364
HOST = "127.0.0.1"
INTERVAL_S = 1.0
# A beat older than this means the process that wrote it is gone, whatever its id.
STALE_S = 5.0
# How often, and with what pause, the mark is read or written again while contended on Windows.
MARK_READ_TRIES = 12
MARK_READ_WAIT_S = 0.004
MARK_WRITE_TRIES = 20
MARK_WRITE_WAIT_S = 0.01
_MARK_LOCK = threading.Lock()
# The most a request to the pages may carry, and the most that is read of one refused.
BODY_MAX = 64 * 1024
UNREAD_MAX = 1024 * 1024
TOKEN_HEADER = "X-AgentHex-Token"
FOLDER_PICKER_TIMEOUT_S = 300
# Nothing on the page comes from elsewhere, runs inline, or is styled inline.
_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; "
    "img-src 'self' data:; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)
# A test or a script that has no page to read the token from may set it beforehand.
ENV_TOKEN = "AGENTHEX_TOKEN"
# What is read of a request that is refused, before its connection is closed.
UNREAD_MAX = 1024 * 1024
WEB_DIR = Path(__file__).resolve().parent / "web"

MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml"}


# ---- the mark


def _mark_text() -> str | None:
    """The text of the mark, or None when there is none.

    Read again when the file cannot be opened for a moment. On Windows it cannot be
    while the platform is replacing it, which is about once a second; a member's
    call that reached for it at that instant would otherwise be told that AgentHex
    is not running.
    """
    for attempt in range(MARK_READ_TRIES):
        try:
            with _MARK_LOCK:
                return registry.mark_path().read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except OSError:
            if attempt + 1 < MARK_READ_TRIES:
                time.sleep(MARK_READ_WAIT_S)
    return None


def _mark_is_running(mark: dict[str, Any] | None, *, at_s: float | None = None) -> bool:
    if not mark:
        return False
    try:
        beat = float(mark["beat"])
        pid = int(mark["pid"])
    except (ValueError, KeyError, TypeError):
        return False
    if (at_s if at_s is not None else time.time()) - beat > STALE_S:
        return False
    from agenthex import process

    return process.is_alive(pid)


def is_running(*, at_s: float | None = None) -> bool:
    """Whether the platform is running, by its mark. Sound, and not more: two
    platforms cannot share the port, so there is never a second one to mistake. A mark
    that cannot be read, or that names no beat or no process, is no mark."""
    return _mark_is_running(read_mark(), at_s=at_s)


def write_mark(port: int | None = None) -> None:
    path = registry.mark_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    payload = json.dumps({"pid": os.getpid(), "beat": time.time(), "port": port, "version": __version__})
    replaced = False
    last: PermissionError | None = None
    try:
        tmp.write_text(payload, encoding="utf-8")
        for attempt in range(MARK_WRITE_TRIES):
            try:
                with _MARK_LOCK:
                    os.replace(tmp, path)
                replaced = True
                return
            except PermissionError as exc:
                last = exc
                if attempt + 1 < MARK_WRITE_TRIES:
                    time.sleep(MARK_WRITE_WAIT_S)
    finally:
        if not replaced:
            try:
                tmp.unlink()
            except OSError:
                pass
    assert last is not None
    raise last


def read_mark() -> dict[str, Any] | None:
    """The mark as it was written, or None when there is none that can be read."""
    text = _mark_text()
    if text is None:
        return None
    try:
        mark = json.loads(text)
    except ValueError:
        return None
    return mark if isinstance(mark, dict) else None


def clear_mark() -> None:
    try:
        registry.mark_path().unlink()
    except OSError:
        pass


# ---- the clock


class Keeper:
    """Settles every open bus on the clock."""

    def __init__(self, clock: Clock | None = None) -> None:
        self.clock = clock or SystemClock()
        self.settled = 0

    def tick(self) -> int:
        """One look at every bus. Returns how many deadlines were settled."""
        settling.load_rules()
        ran = 0
        for entry in registry.refresh():
            if entry.get("state") == CLOSED:
                continue
            try:
                store = Store.open(entry["bus_dir"], clock=self.clock)
            except (HexError, sqlite3.Error):
                continue
            try:
                ran += settling.settle_due(store, store.now)
            except sqlite3.Error:
                # Another process holds the store for the moment; the next beat looks again.
                pass
            finally:
                store.close()
        self.settled += ran
        return ran

    def loop(self, *, should_stop: threading.Event | None = None, port: int | None = None) -> None:
        """Beat until told to stop. The mark is written every beat, so that a command
        can tell that the platform is alive."""
        while should_stop is None or not should_stop.is_set():
            try:
                write_mark(port)
            except OSError as exc:
                # Every call reads the mark, and on Windows a file cannot be replaced
                # while it is being read. The mark still gives the beat before, and the
                # next beat writes it again. A keeper that stopped here would take the
                # clocks of every bus with it.
                print(f"AgentHex could not write its mark: {exc}", file=sys.stderr)
            try:
                self.tick()
            except Exception:
                # A keeper that dies takes the clocks of every bus with it. What went
                # wrong is written to its standard error, and it beats on.
                import traceback

                traceback.print_exc()
            if should_stop is None:
                time.sleep(INTERVAL_S)
            else:
                should_stop.wait(INTERVAL_S)
        clear_mark()


# ---- what a bus is, for the control panel


def _bus_view(entry: dict[str, Any]) -> dict[str, Any]:
    return {**entry, **registry.members_on(entry.get("bus_dir", ""))}


def _bus_dir_of(workspace: str) -> Path:
    entry = registry.find(workspace)
    if entry is None:
        raise HexError("unknown_bus", f"The registry holds no bus for {workspace}", {"workspace": workspace})
    bus_dir = Path(entry.get("bus_dir", ""))
    if not (bus_dir / storemod.DB_FILE).exists():
        raise HexError("bus_not_found", f"There is no bus at {bus_dir}")
    return bus_dir


OWNER_COMMANDS: dict[str, tuple[tuple[str, ...], ...]] = {
    "config": (("set",),),
    "close": ((),),
    "key": (("rotate",),),
    "admin": (("eject",), ("release",)),
}


def _check_owner_command(args: list[str]) -> None:
    """Only the owner's commands, and only the forms of them that exist."""
    if not args or args[0] not in OWNER_COMMANDS:
        raise HexError("not_owner_command", "That is not one of the owner's commands.", {"args": args})
    forms = OWNER_COMMANDS[args[0]]
    if not any(tuple(args[1 : 1 + len(form)]) == form for form in forms):
        wanted = "; ".join(f"`{args[0]} {' '.join(form)}`".rstrip() for form in forms)
        raise HexError("not_owner_command", f"Given here only as {wanted}", {"args": args})


def run_owner_command(bus_dir: Path, args: list[str], *, clock: Clock | None = None) -> dict[str, Any]:
    """Run one of the owner's commands on a bus, as the command line would, and on the
    platform's clock: there is one time, the keeper's (plan section 6.5)."""
    from agenthex import cli

    _check_owner_command(args)
    out = io.StringIO()
    # The bus is named before the command: an action underneath a command, as `rotate`
    # is underneath `key`, would refuse `--bus` given after it.
    code = cli.run(["--bus", str(bus_dir), *args], clock=clock, out=out, agenthex_running=True)
    lines = out.getvalue().strip().splitlines()
    payload = json.loads(lines[-1]) if lines else {"ok": False, "error": {"code": "no_output", "message": ""}}
    if code != 0 or not payload.get("ok"):
        raise HexError(
            str((payload.get("error") or {}).get("code", "command_failed")),
            str((payload.get("error") or {}).get("message", "the command failed")),
            (payload.get("error") or {}).get("details"),
        )
    return payload


def destroy(workspace: str, *, confirm: bool) -> dict[str, Any]:
    """Remove a closed bus for good (D63). Only what AgentHex made goes."""
    if not confirm:
        raise HexError("confirmation_required", "Destroying a bus needs the second confirmation.")
    bus_dir = _bus_dir_of(workspace)
    store = Store.open(bus_dir)
    try:
        state = store.bus_state()
    finally:
        store.close()
    if state != CLOSED:
        raise HexError("bus_not_closed", f"Only a closed bus can be destroyed; this one is {state}.", {"state": state})
    # The directory is moved aside first, which is one step; then the registry forgets
    # the bus; then what was moved aside goes. A failure between the steps leaves a
    # bus that the registry still knows, and never a half-removed one it points at.
    aside = bus_dir.with_name(f"{bus_dir.name}.destroying-{time.time_ns()}")
    _move_aside(bus_dir, aside)
    try:
        registry.remove(workspace)
    except BaseException:
        os.replace(aside, bus_dir)
        raise
    shutil.rmtree(aside, ignore_errors=True)
    return {"destroyed": str(bus_dir), "workspace": workspace}


def _move_aside(bus_dir: Path, aside: Path) -> None:
    """Rename the directory, trying again: on Windows it cannot be while a reader
    holds a file in it, and the platform's clock opens the store about once a second."""
    last: OSError | None = None
    for attempt in range(20):
        try:
            os.replace(bus_dir, aside)
            return
        except OSError as exc:
            last = exc
            time.sleep(0.05 if attempt < 19 else 0)
    assert last is not None
    raise last


def make_bus(workspace: str, *, clock: Clock | None = None) -> dict[str, Any]:
    bus_dir, key = busdir.create(Path(workspace), clock=clock)
    entry = registry.upsert(str(Path(workspace).resolve()), bus_dir)
    return {"bus": _bus_view(entry), "key": key, "shown_once": True}


# ---- the pages


class Handler(BaseHTTPRequestHandler):
    server_version = "AgentHex"
    platform: "Platform"
    # The page asks twice a second. On one connection kept for its requests there is
    # no new connection for each, and nothing to be cut off in between. Every answer
    # says how long it is, which a kept connection needs.
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002 - the name is the library's
        pass  # A program that runs for days does not log every request.

    # -- plumbing

    @property
    def _port(self) -> int:
        return self.server.server_address[1]

    def _accepted_host(self) -> bool:
        """Only the platform's own name for itself. A page on another site that
        pointed its own name at the loopback address could not read the buses."""
        host = (self.headers.get("Host") or "").split(":")[0].strip("[]").lower()
        return host in (HOST, "localhost")

    def _reply(self, payload: dict[str, Any], status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", _CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _fail(self, error: HexError, status: int = 400) -> None:
        payload: dict[str, Any] = {"code": error.code, "message": error.message}
        if error.details is not None:
            payload["details"] = error.details
        self._reply({"ok": False, "error": payload}, status)

    def _body(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError as exc:
            raise HexError("bad_length", "Content-Length is not a number.") from exc
        if length < 0:
            raise HexError("bad_length", "Content-Length is less than nothing.")
        if length > BODY_MAX:
            self._unread(length)
            raise HexError("body_too_large", "The request is larger than anything the pages send.")
        raw = self.rfile.read(length) if length else b""
        try:
            body = json.loads(raw.decode("utf-8")) if raw else {}
        except (ValueError, UnicodeDecodeError) as exc:
            raise HexError("bad_json", f"The body is not JSON: {exc}") from exc
        if not isinstance(body, dict):
            raise HexError("bad_json", "The body must be a JSON object.")
        return body

    def _unread(self, length: int | None = None) -> None:
        """Read what came with a request that will not be carried out, before the
        connection is closed: one closed with something unread is reset on Windows,
        and the one asking would lose the refusal. At most the first megabyte."""
        if length is None:
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
        while 0 < length <= UNREAD_MAX:
            chunk = self.rfile.read(min(length, 64 * 1024))
            if not chunk:
                return
            length -= len(chunk)

    def _file(self, name: str) -> None:
        path = WEB_DIR / name
        # A name with a slash at its end, or two together, is not the name of a file:
        # `/app.js/` would otherwise be the script.
        whole = name and not name.endswith("/") and "//" not in name and "\\" not in name
        if not whole or not path.is_file() or path.parent != WEB_DIR:
            self.send_response(HTTPStatus.NOT_FOUND)
            self.send_header("Content-Security-Policy", _CSP)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        data = path.read_bytes()
        if name == "index.html":
            data = data.replace(b"__AGENTHEX_TOKEN__", self.platform.token.encode("utf-8"))
        self.send_response(200)
        self.send_header("Content-Type", MIME.get(path.suffix, "application/octet-stream"))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        # The page takes no inline script and no inline style, and none is allowed.
        self.send_header("Content-Security-Policy", _CSP)
        self.end_headers()
        self.wfile.write(data)

    # -- requests

    def do_GET(self) -> None:  # noqa: N802 - the name is the library's
        if not self._accepted_host():
            self._reply({"ok": False, "error": {"code": "bad_host", "message": "This address serves its own pages only."}}, 403)
            return
        url = urlparse(self.path)
        try:
            if url.path == "/api/buses":
                self._reply(self.platform.buses())
            elif url.path == "/api/bus/status":
                self._reply(self.platform.bus_status(_param(url, "w")))
            elif url.path == "/api/bus/metrics":
                self._reply(self.platform.bus_metrics(_param(url, "w")))
            elif url.path == "/api/bus/log":
                query = parse_qs(url.query)
                self._reply(
                    self.platform.bus_log(
                        _param(url, "w"),
                        after=_int_param(query, "after"),
                        limit=_int_param(query, "limit"),
                        msg_id=_int_param(query, "msg_id"),
                        tag=(query.get("tag") or [None])[0],
                    )
                )
            elif url.path == "/api/bus/timeline":
                self._reply(self.platform.bus_timeline(_param(url, "w")))
            elif url.path.startswith("/api/"):
                raise HexError("not_found", f"There is nothing at {url.path}")
            else:
                name = "index.html" if url.path in ("", "/") else url.path.lstrip("/")
                self._file(unquote(name))
        except HexError as exc:
            self._fail(exc, 404 if exc.code in ("unknown_bus", "bus_not_found", "not_found") else 400)
        except sqlite3.Error as exc:
            self._fail(HexError("storage_error", str(exc)), 500)

    def do_POST(self) -> None:  # noqa: N802 - the name is the library's
        if not self._accepted_host():
            self._unread()
            self._reply({"ok": False, "error": {"code": "bad_host", "message": "This address serves its own pages only."}}, 403)
            return
        if self.headers.get(TOKEN_HEADER) != self.platform.token:
            self._unread()
            self._reply({"ok": False, "error": {"code": "bad_token", "message": "Only the platform's own page may change anything."}}, 403)
            return
        url = urlparse(self.path)
        try:
            body = self._body()
            if url.path == "/api/buses":
                self._reply(self.platform.make_bus(str(body.get("workspace") or "")))
            elif url.path == "/api/workspaces/pick":
                self._reply(self.platform.pick_workspace(body.get("path", ""), body.get("language", "en")))
            elif url.path == "/api/buses/destroy":
                self._reply({"ok": True, **self.platform.destroy(str(body.get("workspace") or ""), confirm=body.get("confirm") is True)})
            elif url.path == "/api/bus/command":
                args = body.get("args")
                if not isinstance(args, list) or not all(isinstance(a, str) for a in args):
                    raise HexError("bad_arguments", "`args` is a list of strings: the command and what it is given.")
                self._reply(self.platform.command(str(body.get("w") or ""), [str(a) for a in args]))
            else:
                raise HexError("not_found", f"There is nothing at {url.path}")
        except HexError as exc:
            self._fail(exc, 404 if exc.code in ("unknown_bus", "bus_not_found", "not_found") else 400)
        except sqlite3.Error as exc:
            self._fail(HexError("storage_error", str(exc)), 500)


def _param(url: Any, name: str) -> str:
    values = parse_qs(url.query).get(name)
    if not values:
        raise HexError("missing_parameter", f"The request is missing `{name}`.")
    return values[0]


def _int_param(query: dict[str, list[str]], name: str) -> int | None:
    values = query.get(name)
    if not values:
        return None
    try:
        return int(values[0])
    except ValueError as exc:
        raise HexError("bad_parameter", f"`{name}` must be a whole number.") from exc


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows a reusable address lets a second server share the port. One platform.
    allow_reuse_address = False
    # Connections wait in a queue before a thread takes them. The library's queue
    # holds five; a page that polls, and a test that asks in bursts, overflowed it,
    # and a connection that finds no room is cut off before it is answered.
    request_queue_size = 128


class Platform:
    """What the server answers from: the registry, the buses, and the owner's commands."""

    def __init__(self, *, clock: Clock | None = None, token: str | None = None) -> None:
        self.clock = clock or SystemClock()
        self.token = token or secrets.token_hex(16)
        self._folder_picker_lock = threading.Lock()

    def buses(self) -> dict[str, Any]:
        mark = read_mark()
        return {
            "ok": True,
            "platform": {
                "running": _mark_is_running(mark),
                "pid": os.getpid(),
                "beat": mark.get("beat") if mark else None,
                "version": __version__,
                "skill_path": str(Path(__file__).resolve().with_name("SKILL.md")),
            },
            "buses": [_bus_view(entry) for entry in registry.snapshot()],
        }

    def _read(self, workspace: str) -> Store:
        return Store.open(_bus_dir_of(workspace), clock=self.clock, readonly=True)

    def bus_status(self, workspace: str) -> dict[str, Any]:
        from agenthex import settings as settingsmod
        from agenthex.rules import owner, status

        store = self._read(workspace)
        try:
            return {
                "ok": True,
                **status.status(store, store.now),
                "settings": settingsmod.describe(settingsmod.load(store)),
            }
        finally:
            store.close()

    def bus_log(
        self,
        workspace: str,
        *,
        after: int | None,
        limit: int | None,
        tag: str | None,
        msg_id: int | None = None,
    ) -> dict[str, Any]:
        from agenthex.rules import owner

        store = self._read(workspace)
        try:
            return {
                "ok": True,
                **owner.log(store, store.now, tag=tag, after=after, limit=limit, msg_id=msg_id),
            }
        finally:
            store.close()

    def bus_timeline(self, workspace: str) -> dict[str, Any]:
        """Minimal message events for the panel's timeline (D74, I85)."""
        from agenthex.rules import owner

        store = self._read(workspace)
        try:
            return {
                "ok": True,
                **owner.timeline(store, store.now),
            }
        finally:
            store.close()

    def bus_metrics(self, workspace: str) -> dict[str, Any]:
        """The figures and the advice, for the owner alone (D32, D33)."""
        from agenthex import metrics

        store = self._read(workspace)
        try:
            return {
                "ok": True,
                "figures": metrics.figures(store, store.now),
                "advice": metrics.advice(store, store.now),
            }
        finally:
            store.close()

    def command(self, workspace: str, args: list[str]) -> dict[str, Any]:
        return {"ok": True, **run_owner_command(_bus_dir_of(workspace), args, clock=self.clock)}

    def make_bus(self, workspace: str) -> dict[str, Any]:
        if not workspace.strip():
            raise HexError("no_workspace", "Give the path of the workspace to make the bus in.")
        return {"ok": True, **make_bus(workspace.strip(), clock=self.clock)}

    def pick_workspace(self, path: str, language: str) -> dict[str, Any]:
        """Open a native chooser without blocking the clock or other page requests."""
        if not isinstance(path, str) or language not in ("en", "zh"):
            raise HexError("bad_arguments", "Give a folder path and a supported page language.")
        if not self._folder_picker_lock.acquire(blocking=False):
            raise HexError("folder_picker_busy", "A folder chooser is already open on this machine.")
        try:
            result = subprocess.run(
                [sys.executable, "-m", "agenthex.folder_picker", path, language],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=True,
                timeout=FOLDER_PICKER_TIMEOUT_S,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            data = json.loads(result.stdout)
            if not isinstance(data, dict) or data.get("ok") is not True:
                raise ValueError("No folder chooser is available")
            selected = data.get("path")
            if selected is not None and (not isinstance(selected, str) or not Path(selected).is_absolute() or not Path(selected).is_dir()):
                raise ValueError("The selected folder is unavailable")
            return {"ok": True, "path": selected}
        except subprocess.TimeoutExpired as exc:
            raise HexError("folder_picker_timeout", "The folder chooser timed out. Try again or enter a path.") from exc
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            raise HexError("folder_picker_unavailable", "The system folder chooser is unavailable. Enter the workspace path instead.") from exc
        finally:
            self._folder_picker_lock.release()

    def destroy(self, workspace: str, *, confirm: bool) -> dict[str, Any]:
        return destroy(workspace, confirm=confirm)


_BANNER_UNICODE = "\u2b21\u25cf\u2500\u25cb"
_ANSI = {
    "bold": "1",
    "underline": "4",
    "green": "32",
    "cyan": "36",
    "gray": "90",
}


def _style(text: str, *names: str, color: bool) -> str:
    if not color or not names or not text:
        return text
    codes = ";".join(_ANSI[name] for name in names)
    return f"\x1b[{codes}m{text}\x1b[0m"


def _supports_unicode(stream: TextIO) -> bool:
    encoding = getattr(stream, "encoding", None) or "utf-8"
    try:
        _BANNER_UNICODE.encode(encoding)
    except (LookupError, UnicodeEncodeError):
        return False
    return True


def _resolve_terminal_style(stream: TextIO) -> tuple[bool, Callable[[], None] | None]:
    """Return whether ANSI colour should be used on `stream`, and any Windows console restore."""
    if os.environ.get("NO_COLOR"):
        return False, None
    try:
        is_tty = bool(stream.isatty())
    except Exception:
        is_tty = False
    if not is_tty:
        return False, None
    if os.name == "nt" and stream is sys.stdout:
        from agenthex import monitor

        return monitor._enable_vt()
    return True, None


def format_startup_banner(
    address: str,
    *,
    version: str = __version__,
    open_browser: bool = True,
    color: bool = False,
    unicode: bool = True,
) -> str:
    """Format the startup summary printed to the terminal once the platform is listening."""
    mark = "\u2b21" if unicode else "*"
    rule = "\u2500" * 45 if unicode else "-" * 45
    status_live = "\u25cf running" if unicode else "running"
    browser_text = "opened" if open_browser else "disabled (--no-open)"

    header = (
        f"  {_style(mark, 'bold', 'cyan', color=color)} "
        f"{_style('AgentHex', 'bold', color=color)} "
        f"{_style(f'v{version}', 'gray', color=color)}"
    )
    divider = f"  {_style(rule, 'gray', color=color)}"
    panel_line = (
        f"  {_style('Panel', 'gray', color=color)}    "
        f"{_style(address, 'bold', 'underline', 'cyan', color=color)}"
    )
    status_line = (
        f"  {_style('Status', 'gray', color=color)}   "
        f"{_style(status_live, 'green', color=color)} "
        f"{_style('(loopback only)', 'gray', color=color)}"
    )
    browser_line = (
        f"  {_style('Browser', 'gray', color=color)}  "
        f"{_style(browser_text, 'gray', color=color) if not open_browser else browser_text}"
    )
    hint_line = f"  {_style('Press Ctrl+C to stop.', 'gray', color=color)}"
    return "\n".join(("", header, divider, panel_line, status_line, browser_line, "", hint_line, ""))


_OSC_TITLE_PUSH = "\x1b[22;0t"
_OSC_TITLE_POP = "\x1b[23;0t"


def format_terminal_title(port: int) -> str:
    """Format the concise terminal title shown while the platform is running."""
    return f"AgentHex :{port}"


def _write_terminal(stream: TextIO, sequence: str) -> None:
    try:
        stream.write(sequence)
        stream.flush()
    except OSError:
        pass


def _set_terminal_title(title: str, stream: TextIO, *, vt: bool) -> Callable[[], None] | None:
    """Set the terminal title on an interactive TTY, returning a callback that restores it."""
    try:
        is_tty = bool(stream.isatty())
    except Exception:
        is_tty = False
    if not is_tty:
        return None
    if os.name == "nt":
        previous: str | None = None
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32
            buf = ctypes.create_unicode_buffer(1024)
            length = kernel32.GetConsoleTitleW(buf, len(buf))
            if length > 0:
                previous = buf.value
            kernel32.SetConsoleTitleW(title)
        except OSError:
            pass
        if vt:
            prefix = "" if previous is not None else _OSC_TITLE_PUSH
            _write_terminal(stream, f"{prefix}\x1b]0;{title}\x07")

        def _restore_windows() -> None:
            if previous is not None:
                try:
                    import ctypes

                    ctypes.windll.kernel32.SetConsoleTitleW(previous)
                except OSError:
                    pass
            if vt:
                if previous is not None:
                    _write_terminal(stream, f"\x1b]0;{previous}\x07")
                else:
                    _write_terminal(stream, _OSC_TITLE_POP)

        return _restore_windows

    _write_terminal(stream, f"{_OSC_TITLE_PUSH}\x1b]0;{title}\x07")
    return lambda: _write_terminal(stream, _OSC_TITLE_POP)


def format_shutdown_notice(*, color: bool = False, unicode: bool = True) -> str:
    """Format the single-line notice printed when the platform stops."""
    prefix = "\u25cb " if unicode else ""
    return f"  {_style(f'{prefix}AgentHex stopped.', 'gray', color=color)}"


def serve(
    *,
    port: int = DEFAULT_PORT,
    open_browser: bool = True,
    clock: Clock | None = None,
    token: str | None = None,
) -> int:
    """Run the platform until it is stopped: the clock in one thread, the pages in another.

    Returns the exit code. A second platform cannot share the port, and says so.
    """
    settling.load_rules()
    platform = Platform(clock=clock, token=token or os.environ.get(ENV_TOKEN) or None)
    try:
        server = Server((HOST, port), Handler)
    except OSError:
        message = (
            f"AgentHex is already running, or something else holds port {port}. "
            f"Open http://{HOST}:{port}/ if AgentHex is running there, or give another port with --port."
        )
        print(
            json.dumps({"ok": False, "error": {"code": "port_taken", "message": message, "details": {"port": port}}}),
            file=sys.stderr,
        )
        return 1
    actual_port = int(server.server_address[1])
    server.platform = platform  # type: ignore[attr-defined]
    Handler.platform = platform  # type: ignore[assignment]
    keeper = Keeper(clock or SystemClock())
    stop = threading.Event()
    thread = threading.Thread(
        target=keeper.loop, kwargs={"should_stop": stop, "port": actual_port}, name="agenthex-clock", daemon=True
    )
    thread.start()
    address = f"http://{HOST}:{actual_port}/"
    use_color, restore_console = _resolve_terminal_style(sys.stdout)
    use_unicode = _supports_unicode(sys.stdout)
    restore_title = _set_terminal_title(format_terminal_title(actual_port), sys.stdout, vt=use_color)
    try:
        print(
            format_startup_banner(
                address,
                version=__version__,
                open_browser=open_browser,
                color=use_color,
                unicode=use_unicode,
            ),
            flush=True,
        )
        if open_browser:
            webbrowser.open(address)
        try:
            server.serve_forever(poll_interval=0.2)
        except KeyboardInterrupt:
            pass
    finally:
        stop.set()
        thread.join(timeout=5)
        server.server_close()
        clear_mark()
        print(format_shutdown_notice(color=use_color, unicode=use_unicode), flush=True)
        if restore_title is not None:
            restore_title()
        if restore_console is not None:
            restore_console()
    return 0


def main_serve(argv: list[str] | None = None) -> int:
    """`agenthex serve`, and `agenthex` with no command: start the platform."""
    import argparse

    parser = argparse.ArgumentParser(prog="agenthex serve", description="Run the platform: the clock of every bus, and its pages.")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--no-open", action="store_true", help="do not open the browser")
    args = parser.parse_args(argv)
    return serve(port=args.port, open_browser=not args.no_open)
