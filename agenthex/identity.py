"""Credentials: who a call is made as (plan sections 8.3 and 14.1).

A member's credential is a random token. Its hash is what the bus keeps; the token
is kept in a file under the bus directory, named after the role, so that a later
call needs only `--as <role>`. It exists for lifecycle and not for secrecy: on one
machine there is no security boundary (plan section 18.4).
"""

from __future__ import annotations

import hashlib
import re
import secrets
from pathlib import Path

from agenthex.errors import BadArgument

CREDENTIAL_DIR = "credentials"
CREDENTIAL_SUFFIX = ".token"

# A role is a file name on every platform, so it keeps to what every file system
# writes the same way.
ROLE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
# `all` is how a sender addresses everybody: it can never be somebody's name.
RESERVED = {"system", "all"}


def new_token() -> str:
    """A token that is safe anywhere on a command line: hex, so it never starts with `-`.

    A key is passed as `--key <key>`, and a value that starts with a dash is read
    as an option and never as the key.
    """
    return secrets.token_hex(32)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def fold(role: str) -> str:
    """Roles that differ only in case are one role: their files would be."""
    return role.casefold()


def credential_path(bus_dir: Path | str, role: str) -> Path:
    return Path(bus_dir) / CREDENTIAL_DIR / f"{role}{CREDENTIAL_SUFFIX}"


def save_credential(bus_dir: Path | str, role: str, token: str) -> Path:
    path = credential_path(bus_dir, role)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(token, encoding="utf-8")
    return path


def read_credential(bus_dir: Path | str, role: str) -> str | None:
    path = credential_path(bus_dir, role)
    try:
        token = path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return token or None


def check_role_name(role: str) -> str:
    """Refuse a role that cannot be one. What the role says about its holder is for
    the members to judge (D05); this is only structure."""
    if not ROLE.match(role):
        raise BadArgument(
            "a role is 1 to 64 characters: letters, digits, '.', '_' or '-', "
            "and it starts with a letter or a digit",
            {"role": role},
        )
    if fold(role) in RESERVED:
        raise BadArgument(f"{role!r} is a name the bus itself uses, and no member takes it", {"role": role})
    return role


def role_is_taken(store, role: str, *, among_live: bool = True) -> bool:
    """Whether a member with this role is on the bus, in any spelling of its case."""
    wanted = fold(role)
    for member in store.live_members() if among_live else store.members():
        if fold(member["role"]) == wanted:
            return True
    return False


def token_file(bus_dir: Path | str, role: str) -> Path | None:
    path = credential_path(bus_dir, role)
    return path if path.exists() else None
