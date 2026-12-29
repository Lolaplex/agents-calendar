"""The calendar a person has without any account.

Every event is one ``.ics`` file in the person's folder (in a shared workspace
in the one of the workspace). klanker carries these files to the person's other
computers. What arrived from there lies in the generated ``projection`` folder,
so events are looked up through ``agents_workspace.fileoverlay``.

``serve`` speaks CalDAV on top of it: to our own client inside the process, and
to phones and other programs through a web server (``outside``).
"""
from __future__ import annotations

import hashlib
import os
import threading
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from agents_workspace.fileoverlay import effective_entries, read_projection_manifest

from . import ics, recur
from .config import calendars_dir

NAME = "Klanker"
# Never leaves the process: names of our own events for agents and the window.
ADDRESS = "http://own.calendar.invalid/"
MAX_BYTES = 900_000
_FOLDER = "own"
_LOCK = threading.RLock()
_DAV, _CAL, _CS, _APPLE = "DAV:", "urn:ietf:params:xml:ns:caldav", "http://calendarserver.org/ns/", "http://apple.com/ns/ical/"
for _prefix, _uri in (("d", _DAV), ("c", _CAL), ("cs", _CS), ("a", _APPLE)):
    ET.register_namespace(_prefix, _uri)

Answer = tuple[int, dict[str, str], bytes]


class Events:
    """The files of one calendar."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = root or calendars_dir()

    def all(self) -> dict[str, bytes]:
        out = {}
        for rel, entry in effective_entries(self.root).items():
            folder, _, name = rel.partition("/")
            if folder == _FOLDER and name.endswith(".ics") and "/" not in name:
                try:
                    data = entry.path.read_bytes()
                except OSError:
                    continue
                if data:  # an empty file stands for a deleted event
                    out[name] = data
        return out

    def write(self, name: str, data: bytes) -> None:
        """Also against a version from a computer whose clock is ahead."""
        path = self.root / _FOLDER / name
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{os.getpid()}-{threading.get_ident()}.tmp")
        tmp.write_bytes(data)
        os.replace(tmp, path)
        row = read_projection_manifest(self.root).get(f"{_FOLDER}/{name}")
        if row and row["ms"] >= path.stat().st_mtime_ns // 1_000_000:
            os.utime(path, ns=((row["ms"] + 1) * 1_000_000,) * 2)

    def delete(self, name: str) -> None:
        # The event may live on another computer only, so it cannot just be unlinked.
        self.write(name, b"")


def etag(data: bytes) -> str:
    return f'"{hashlib.sha256(data).hexdigest()[:32]}"'


def feed(events: Events) -> bytes:
    """All events as one subscription."""
    zones: dict[str, str] = {}
    blocks: list[str] = []
    for _name, data in sorted(events.all().items()):
        part: list[str] = []
        kind = ""
        for line in data.decode("utf-8", errors="replace").splitlines():
            head = line.strip().upper()
            if not kind and head in ("BEGIN:VTIMEZONE", "BEGIN:VEVENT"):
                kind, part = head[6:], []
            if kind:
                part.append(line)
            if kind and head == f"END:{kind}":
                text = "\r\n".join(part)
                if kind == "VEVENT":
                    blocks.append(text)
                else:
                    zones.setdefault(next((row for row in part if row.upper().startswith("TZID")), text), text)
                kind = ""
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Lolaplex//agents-calendar//EN", f"X-WR-CALNAME:{NAME}", *zones.values(), *blocks, "END:VCALENDAR", ""]
    return "\r\n".join(lines).encode("utf-8")


def _el(ns: str, tag: str, *children: ET.Element | str, **attrs: str) -> ET.Element:
    node = ET.Element(f"{{{ns}}}{tag}", attrs)
    for child in children:
        if isinstance(child, str):
            node.text = child
        else:
            node.append(child)
    return node


def _href(url: str) -> ET.Element:
    return _el(_DAV, "href", url)


class _Server:
    def __init__(self, events: Events, base: str) -> None:
        self.events = events
        self.root = base.rstrip("/") + "/"
        self.home = f"{self.root}calendars/"
        self.calendar = f"{self.home}{_FOLDER}/"

    def _common(self) -> dict[str, ET.Element]:
        """What a client may ask of every place to find its way."""
        return {
            f"{{{_DAV}}}current-user-principal": _el(_DAV, "current-user-principal", _href(self.root)),
            f"{{{_DAV}}}principal-URL": _el(_DAV, "principal-URL", _href(self.root)),
            f"{{{_DAV}}}owner": _el(_DAV, "owner", _href(self.root)),
            f"{{{_CAL}}}calendar-home-set": _el(_CAL, "calendar-home-set", _href(self.home)),
            f"{{{_DAV}}}displayname": _el(_DAV, "displayname", NAME),
            f"{{{_DAV}}}current-user-privilege-set": _el(
                _DAV, "current-user-privilege-set", *(_el(_DAV, "privilege", _el(_DAV, name)) for name in ("read", "write", "write-content", "bind", "unbind"))),
        }

    def _place(self, url: str) -> dict[str, ET.Element]:
        props = self._common()
        kinds = [_el(_DAV, "collection")]
        if url == self.root:
            kinds.append(_el(_DAV, "principal"))
        if url == self.calendar:
            kinds.append(_el(_CAL, "calendar"))
            state = hashlib.sha256("".join(name + etag(data) for name, data in sorted(self.events.all().items())).encode()).hexdigest()
            props[f"{{{_CS}}}getctag"] = _el(_CS, "getctag", state)
            props[f"{{{_CAL}}}supported-calendar-component-set"] = _el(_CAL, "supported-calendar-component-set", _el(_CAL, "comp", name="VEVENT"))
            props[f"{{{_CAL}}}max-resource-size"] = _el(_CAL, "max-resource-size", str(MAX_BYTES))
            props[f"{{{_DAV}}}supported-report-set"] = _el(_DAV, "supported-report-set", *(
                _el(_DAV, "supported-report", _el(_DAV, "report", _el(_CAL, name))) for name in ("calendar-query", "calendar-multiget")))
        props[f"{{{_DAV}}}resourcetype"] = _el(_DAV, "resourcetype", *kinds)
        return props

    @staticmethod
    def _event(data: bytes, whole: bool = False) -> dict[str, ET.Element]:
        props = {
            f"{{{_DAV}}}getetag": _el(_DAV, "getetag", etag(data)),
            f"{{{_DAV}}}getcontenttype": _el(_DAV, "getcontenttype", "text/calendar; charset=utf-8; component=vevent"),
            f"{{{_DAV}}}getcontentlength": _el(_DAV, "getcontentlength", str(len(data))),
            f"{{{_DAV}}}resourcetype": _el(_DAV, "resourcetype"),
        }
        if whole:
            props[f"{{{_CAL}}}calendar-data"] = _el(_CAL, "calendar-data", data.decode("utf-8", errors="replace"))
        return props

    def _row(self, url: str, props: dict[str, ET.Element] | None, asked: list[str]) -> ET.Element:
        row = _el(_DAV, "response", _href(url))
        if props is None:
            row.append(_el(_DAV, "status", "HTTP/1.1 404 Not Found"))
            return row
        names = asked or list(props)
        for status, found in (("200 OK", [props[name] for name in names if name in props]),
                              ("404 Not Found", [ET.Element(name) for name in names if name not in props])):
            if found:
                row.append(_el(_DAV, "propstat", _el(_DAV, "prop", *found), _el(_DAV, "status", f"HTTP/1.1 {status}")))
        return row

    @staticmethod
    def _multistatus(rows: list[ET.Element]) -> Answer:
        body = ET.tostring(_el(_DAV, "multistatus", *rows), encoding="utf-8", xml_declaration=True)
        return 207, {"content-type": "application/xml; charset=utf-8"}, body

    def _object(self, name: str) -> str:
        return self.calendar + quote(name, safe="@")

    def propfind(self, url: str, name: str, asked: list[str], deep: bool) -> Answer:
        if name:
            data = self.events.all().get(name)
            return (404, {}, b"") if data is None else self._multistatus([self._row(url, self._event(data), asked)])
        rows = [self._row(url, self._place(url), asked)]
        if deep:
            below = {self.root: self.home, self.home: self.calendar}.get(url)
            if below:
                rows.append(self._row(below, self._place(below), asked))
            else:
                rows += [self._row(self._object(one), self._event(data), asked) for one, data in sorted(self.events.all().items())]
        return self._multistatus(rows)

    def report(self, tree: ET.Element, asked: list[str]) -> Answer:
        have = self.events.all()
        if tree.tag == f"{{{_CAL}}}calendar-multiget":
            rows = []
            for node in tree.iter(f"{{{_DAV}}}href"):
                url = (node.text or "").strip()
                data = have.get(unquote(urlsplit(url).path.rpartition("/")[2]))
                rows.append(self._row(url, self._event(data, True) if data is not None else None, asked))
            return self._multistatus(rows)
        if tree.tag != f"{{{_CAL}}}calendar-query":
            return 403, {}, b""
        if any(node.get("name") not in ("VCALENDAR", "VEVENT") for node in tree.iter(f"{{{_CAL}}}comp-filter")):
            return self._multistatus([])
        span = tree.find(f".//{{{_CAL}}}time-range")
        rows = []
        for name, data in sorted(have.items()):
            if span is None or _within(data, span.get("start"), span.get("end")):
                rows.append(self._row(self._object(name), self._event(data, True), asked))
        return self._multistatus(rows)

    def put(self, name: str, headers: dict[str, str], body: bytes) -> Answer:
        if not name.endswith(".ics") or name.startswith(".") or "/" in name or "\\" in name or ":" in name or len(name) > 200:
            return 403, {}, b"the name of an event ends in .ics"
        if len(body) > MAX_BYTES:
            return 413, {}, b""
        try:
            raw = body.decode("utf-8")
            if not raw.lstrip("\ufeff").lstrip().upper().startswith("BEGIN:VCALENDAR") or not ics.parse_vevents(raw):
                raise ics.IcsError("no event")
        except (UnicodeDecodeError, ics.IcsError, ValueError):
            return 403, {}, b"only events can be stored here"
        with _LOCK:
            old = self.events.all().get(name)
            if not _allowed(headers, old):
                return 412, {}, b""
            self.events.write(name, body)
        return (201 if old is None else 204), {"etag": etag(body)}, b""

    def delete(self, name: str, headers: dict[str, str]) -> Answer:
        with _LOCK:
            old = self.events.all().get(name)
            if old is None:
                return 404, {}, b""
            if not _allowed(headers, old):
                return 412, {}, b""
            self.events.delete(name)
        return 204, {}, b""


def _allowed(headers: dict[str, str], old: bytes | None) -> bool:
    match, none = headers.get("if-match", "").strip(), headers.get("if-none-match", "").strip()
    now = etag(old) if old is not None else ""
    if match and (not now or (match != "*" and now not in [part.strip().removeprefix("W/") for part in match.split(",")])):
        return False
    return not (none and now and (none == "*" or now in none))


def _within(data: bytes, start: str | None, end: str | None) -> bool:
    first = _instant(start) or datetime(1, 1, 2, tzinfo=timezone.utc)
    last = _instant(end) or datetime(9998, 12, 31, tzinfo=timezone.utc)
    if end is None and first.year < 9000:  # endless repeats need a horizon
        last = first.replace(year=max(first.year, 1970) + 10, day=min(first.day, 28))
    try:
        return any(recur.overlaps(event, first, last) for event in recur.occurrences(data.decode("utf-8", errors="replace"), first, last))
    except (ics.IcsError, ValueError):
        return True  # better shown than lost


def _instant(value: str | None) -> datetime | None:
    try:
        return datetime.strptime(value or "", "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def serve(events: Events, method: str, url: str, headers: dict[str, str], body: bytes | None, base: str = ADDRESS) -> Answer:
    """Answer one CalDAV request. ``url`` starts with ``base``."""
    server = _Server(events, base)
    headers = {name.lower(): value for name, value in headers.items()}
    if url.rstrip("/") + "/" in (server.root, server.home, server.calendar):
        url, name = url.rstrip("/") + "/", ""
    elif url.startswith(server.calendar):
        name = unquote(url[len(server.calendar):])
    else:
        return 404, {}, b""
    if method == "OPTIONS":
        return 200, {"dav": "1, 3, calendar-access", "allow": "OPTIONS, GET, HEAD, PUT, DELETE, PROPFIND, REPORT"}, b""
    if method in ("PROPFIND", "PROPPATCH", "REPORT"):
        try:
            if b"<!DOCTYPE" in (body or b"") or b"<!ENTITY" in (body or b""):
                raise ET.ParseError("no document types")
            tree = ET.fromstring(body) if body and body.strip() else _el(_DAV, "propfind")
        except ET.ParseError:
            return 400, {}, b""
        prop = tree.find(f".//{{{_DAV}}}prop")
        asked = [node.tag for node in prop] if prop is not None else []
        if method == "PROPFIND":
            return server.propfind(url, name, asked, headers.get("depth", "0") != "0")
        if method == "REPORT":
            return server.report(tree, asked)
        # Colour and order are the business of the program that shows them.
        row = _el(_DAV, "response", _href(url), _el(_DAV, "propstat", _el(_DAV, "prop", *(ET.Element(tag) for tag in asked)), _el(_DAV, "status", "HTTP/1.1 403 Forbidden")))
        return server._multistatus([row])
    if not name:
        return (200, {"content-type": "text/calendar; charset=utf-8"}, feed(events)) if method in ("GET", "HEAD") else (405, {}, b"")
    if method in ("GET", "HEAD"):
        data = events.all().get(name)
        if data is None:
            return 404, {}, b""
        return 200, {"content-type": "text/calendar; charset=utf-8", "etag": etag(data)}, data
    if method == "PUT":
        return server.put(name, headers, body or b"")
    if method == "DELETE":
        return server.delete(name, headers)
    return 405, {}, b""


def transport(events: Events):
    """For our own client: the same protocol without a network."""

    def call(method: str, url: str, body: bytes | None, headers: dict[str, str]) -> Answer:
        return serve(events, method, url, headers, body)

    return call
