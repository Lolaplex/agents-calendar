"""Other programs on the calendar of a person: a phone that reads and writes
with a password of its own, or a secret link somebody subscribes to.

A web server passes requests on to ``serve``. Nothing is open until the person
asks for it in the calendar window. The password is stored as a hash.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
from pathlib import Path

from . import own
from .config import calendars_dir

BASE = "/caldav/"
USER = "klanker"
_FILE = "calendar-share.json"


def _path(person: Path | None) -> Path:
    return (person or calendars_dir().parent) / _FILE


def _read(person: Path | None = None) -> dict[str, str]:
    try:
        data = json.loads(_path(person).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write(data: dict[str, str]) -> None:
    path = _path(None)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.touch(mode=0o600)
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(tmp, path)


def _hash(password: str) -> str:
    # 100 random bits need no slow hash.
    return hashlib.sha256(password.replace("-", "").lower().encode()).hexdigest()


def status() -> dict[str, object]:
    data = _read()
    return {"account": bool(data.get("password")), "link": f"{BASE}link/{data['link']}.ics" if data.get("link") else ""}


def open_account() -> dict[str, str]:
    """A fresh password. It is shown once, an earlier one stops working."""
    letters = "abcdefghjkmnpqrstuvwxyz23456789"
    password = "-".join("".join(secrets.choice(letters) for _ in range(5)) for _ in range(4))
    _write({**_read(), "password": _hash(password)})
    return {"user": USER, "password": password}


def open_link() -> None:
    _write({**_read(), "link": secrets.token_urlsafe(24)})


def close(what: str) -> None:
    _write({name: value for name, value in _read().items() if name != what})


def serve(person: Path, method: str, path: str, headers: dict[str, str], body: bytes) -> own.Answer:
    """Answer one request below ``BASE`` for the person with this folder."""
    share = _read(person)
    events = own.Events(person / "calendars")
    if path.startswith(f"{BASE}link/"):
        token = path[len(f"{BASE}link/"):].removesuffix(".ics")
        if method not in ("GET", "HEAD") or not share.get("link") or not hmac.compare_digest(token.encode(), share["link"].encode()):
            return 404, {}, b""
        return 200, {"content-type": "text/calendar; charset=utf-8", "cache-control": "no-store"}, own.feed(events)
    given = headers.get("authorization") or headers.get("Authorization") or ""
    try:
        user, _, password = base64.b64decode(given.removeprefix("Basic ").strip(), validate=True).decode("utf-8").partition(":")
    except ValueError:
        user, password = "", ""
    if not share.get("password") or user.strip().lower() != USER or not hmac.compare_digest(_hash(password), share["password"]):
        return 401, {"www-authenticate": 'Basic realm="Calendar", charset="UTF-8"'}, b""
    return own.serve(events, method, path, headers, body, BASE)
