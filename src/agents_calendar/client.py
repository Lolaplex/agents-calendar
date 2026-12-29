"""Generic CalDAV and live ICS feed HTTP client. Stdlib urllib + ElementTree."""
from __future__ import annotations

import hashlib
import base64
import xml.etree.ElementTree as ET
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

from . import ics, recur
from .config import Settings, is_ics_feed_url, normalize_calendar_url
from .tz import iana_from_calendar_timezone, try_zone, zone_key

DAV = "DAV:"
CALDAV = "urn:ietf:params:xml:ns:caldav"
_REDIRECTS = frozenset({301, 302, 303, 307, 308})
Transport = Callable[[str, str, bytes | None, dict[str, str]], tuple[int, dict[str, str], bytes]]


class CaldavError(RuntimeError):
    """CalDAV request failed."""


class PreconditionFailed(CaldavError):
    """HTTP 412 — missing/stale If-Match or colliding If-None-Match."""


def _tag(ns: str, name: str) -> str:
    return f"{{{ns}}}{name}"


def _child_text(el: ET.Element, ns: str, name: str) -> str:
    found = el.find(f".//{_tag(ns, name)}")
    if found is None or found.text is None:
        return ""
    return found.text.strip()


def _local(el: ET.Element) -> str:
    if "}" in el.tag:
        return el.tag.rsplit("}", 1)[1]
    return el.tag


def _error_detail(payload: bytes) -> str:
    text = " ".join(payload.decode("utf-8", errors="replace").split())
    if not text:
        return ""
    if len(text) > 160:
        text = text[:160] + "..."
    return f": {text}"


def _components(node: ET.Element) -> list[str]:
    names: list[str] = []
    for el in node.iter():
        if _local(el) != "comp":
            continue
        name = (el.attrib.get("name") or "").strip().upper()
        if name:
            names.append(name)
    return names


class CaldavClient:
    def __init__(self, settings: Settings, transport: Transport | None = None) -> None:
        self.settings = settings
        self.is_feed = is_ics_feed_url(settings.url)
        normalized = normalize_calendar_url(settings.url)
        self.feed_url = normalized
        self.base = normalized if self.is_feed else normalized.rstrip("/") + "/"
        self._home: str | None = None
        self._transport = transport or self._http
        self._cal_tz: dict[str, str] = {}
        self._tz_checked: set[str] = set()

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        headers: dict[str, str] = {
            "User-Agent": "agents-calendar/0.0.1",
        }
        if self.settings.username or self.settings.password:
            token = base64.b64encode(
                f"{self.settings.username}:{self.settings.password}".encode("utf-8")
            ).decode("ascii")
            headers["Authorization"] = f"Basic {token}"
        if extra:
            headers.update(extra)
        return headers

    def _http(
        self, method: str, url: str, body: bytes | None, headers: dict[str, str]
    ) -> tuple[int, dict[str, str], bytes]:
        req = Request(url, data=body, method=method, headers=headers)
        try:
            with urlopen(req, timeout=30) as resp:
                return int(resp.status), {k.lower(): v for k, v in resp.headers.items()}, resp.read()
        except HTTPError as exc:
            payload = exc.read() if exc.fp is not None else b""
            return int(exc.code), {k.lower(): v for k, v in exc.headers.items()}, payload
        except URLError as exc:
            raise CaldavError(f"CalDAV request failed: {exc.reason}") from exc

    def _call(
        self,
        method: str,
        url: str,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        url_now = url
        status, hdrs, payload = 0, {}, b""
        for _ in range(5):
            status, hdrs, payload = self._transport(method, url_now, body, self._headers(headers))
            if status not in _REDIRECTS:
                return status, hdrs, payload
            loc = (hdrs.get("location") or "").strip()
            if not loc:
                return status, hdrs, payload
            nxt = self.resolve_href(loc, url_now)
            if nxt == url_now:
                return status, hdrs, payload
            url_now = nxt
        return status, hdrs, payload

    def request(
        self,
        method: str,
        url: str,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        status, hdrs, payload = self._call(method, url, body, headers)
        if status == 412:
            raise PreconditionFailed("precondition failed (etag mismatch or event exists)")
        if status >= 400:
            raise CaldavError(f"CalDAV {method} {status}{_error_detail(payload)}")
        return status, hdrs, payload

    def resolve_href(self, href: str, base: str | None = None) -> str:
        raw = normalize_calendar_url(href)
        if not raw:
            raise CaldavError("empty href")
        parsed = urlparse(raw)
        if parsed.scheme:
            return raw
        return urljoin(base or self._home or self.base, raw)

    def _origin(self) -> str:
        parsed = urlparse(normalize_calendar_url(self.settings.url))
        return f"{parsed.scheme}://{parsed.netloc}"

    def _propfind(self, url: str, depth: str, body: bytes) -> tuple[int, bytes]:
        status, _hdrs, payload = self._call(
            "PROPFIND",
            url,
            body,
            {"Content-Type": "application/xml; charset=utf-8", "Depth": depth},
        )
        if b"calendar-timezone" in body and status < 400 and payload.strip():
            self._absorb_calendar_timezones(payload, url)
        return status, payload

    def _tz_key(self, href: str, base: str | None = None) -> str:
        try:
            return self.resolve_href(href, base).rstrip("/")
        except CaldavError:
            return href.strip().rstrip("/")

    def _absorb_calendar_timezones(self, payload: bytes, base: str) -> None:
        try:
            root = ET.fromstring(payload)
        except ET.ParseError:
            return
        for resp in root.iter():
            if _local(resp) != "response":
                continue
            href = _child_text(resp, DAV, "href")
            if not href:
                continue
            rtype = resp.find(f".//{_tag(DAV, 'resourcetype')}")
            is_cal = rtype is not None and any(_local(child) == "calendar" for child in list(rtype))
            tzid = _child_text(resp, CALDAV, "calendar-timezone-id").strip()
            zone = try_zone(tzid)
            if zone is None:
                zone = try_zone(iana_from_calendar_timezone(_child_text(resp, CALDAV, "calendar-timezone")) or "")
            key = self._tz_key(href, base)
            if is_cal or zone is not None:
                self._tz_checked.add(key)
            if zone is not None:
                self._cal_tz[key] = zone_key(zone)

    def _timezone_body(self) -> bytes:
        return (
            '<?xml version="1.0" encoding="utf-8"?>'
            f'<d:propfind xmlns:d="{DAV}" xmlns:c="{CALDAV}">'
            "<d:prop><c:calendar-timezone/><c:calendar-timezone-id/></d:prop>"
            "</d:propfind>"
        ).encode("utf-8")

    def _ensure_calendar_tz(self, url: str) -> str | None:
        key = url.rstrip("/")
        if key in self._tz_checked:
            return self._cal_tz.get(key)
        try:
            status, _payload = self._propfind(url, "0", self._timezone_body())
        except CaldavError:
            self._tz_checked.add(key)
            return None
        self._tz_checked.add(key)
        if status >= 400:
            return None
        return self._cal_tz.get(key)

    def _resolve_zone(self, explicit: str | None, calendar_url: str | None):
        explicit_name = (explicit or "").strip()
        configured = self.settings.timezone.strip()
        calendar_tz = None
        if not explicit_name and not configured and calendar_url:
            calendar_tz = self._ensure_calendar_tz(calendar_url)
        return ics.resolve_timezone(
            explicit_name or None,
            calendar_tz=calendar_tz,
            configured=configured,
        )

    def _collection_url(self, href: str) -> str:
        url = self.resolve_href(href)
        if url.endswith("/"):
            return url
        parent, _slash, _name = url.rpartition("/")
        return parent + "/" if parent else url

    def _href_under(self, node: ET.Element, ns: str, name: str, base: str) -> str:
        parent = node.find(f".//{_tag(ns, name)}")
        if parent is None:
            return ""
        href_el = parent.find(f".//{_tag(DAV, 'href')}")
        if href_el is None or not (href_el.text or "").strip():
            return ""
        return self.resolve_href(href_el.text.strip(), base)

    def _href_under_root(self, payload: bytes, ns: str, name: str, base: str) -> str:
        if not payload.strip():
            return ""
        try:
            root = ET.fromstring(payload)
        except ET.ParseError:
            return ""
        return self._href_under(root, ns, name, base)

    def _discover_home(self) -> str:
        if self._home:
            return self._home
        body = (
            '<?xml version="1.0" encoding="utf-8"?>'
            f'<d:propfind xmlns:d="{DAV}" xmlns:c="{CALDAV}">'
            "<d:prop><d:current-user-principal/><c:calendar-home-set/><d:resourcetype/></d:prop>"
            "</d:propfind>"
        ).encode("utf-8")
        origin = self._origin()
        queue = [self.base, f"{origin}/.well-known/caldav"]
        seen: set[str] = set()
        refused = False
        while queue:
            url = queue.pop(0)
            key = url.rstrip("/")
            if key in seen:
                continue
            seen.add(key)
            status, payload = self._propfind(url, "0", body)
            refused = refused or status in (401, 403)
            if status >= 400:
                continue
            home = self._href_under_root(payload, CALDAV, "calendar-home-set", url)
            if home:
                self._home = home.rstrip("/") + "/"
                return self._home
            principal = self._href_under_root(payload, DAV, "current-user-principal", url)
            if principal:
                queue.insert(0, principal.rstrip("/") + "/")
        if refused:
            raise CaldavError("login refused, check the user name and password")
        raise CaldavError("CalDAV calendar-home-set not found")

    def _list_body(self) -> bytes:
        return (
            '<?xml version="1.0" encoding="utf-8"?>'
            f'<d:propfind xmlns:d="{DAV}" xmlns:c="{CALDAV}">'
            "<d:prop><d:displayname/><d:resourcetype/><d:getetag/>"
            "<c:supported-calendar-component-set/><c:calendar-timezone/><c:calendar-timezone-id/></d:prop>"
            "</d:propfind>"
        ).encode("utf-8")

    def _parse_calendars(self, payload: bytes, base: str) -> list[dict[str, Any]]:
        rows = []
        for href, etag, node in self._responses(payload):
            rtype = node.find(f".//{_tag(DAV, 'resourcetype')}")
            is_cal = False
            if rtype is not None:
                is_cal = any(_local(child) == "calendar" for child in list(rtype))
            if not is_cal:
                continue
            rows.append(
                {
                    "href": self.resolve_href(href, base),
                    "etag": etag,
                    "displayname": _child_text(node, DAV, "displayname") or href,
                    "components": _components(node),
                }
            )
        return rows

    def calendars(self) -> list[dict[str, Any]]:
        if self.is_feed:
            return [
                {
                    "href": self.feed_url,
                    "etag": "",
                    "displayname": self.settings.calendar or "Subscribed ICS Feed",
                    "components": ["VEVENT"],
                }
            ]
        body = self._list_body()
        status, payload = self._propfind(self.base, "1", body)
        if status < 400:
            rows = self._parse_calendars(payload, self.base)
            if rows:
                return rows
        home = self._discover_home()
        status, payload = self._propfind(home, "1", body)
        if status >= 400:
            raise CaldavError(f"CalDAV PROPFIND {status}")
        return self._parse_calendars(payload, home)

    def _query_body(self, start: str, end: str, tz: str | None = None) -> bytes:
        start_c = ics.to_caldav_utc(start, default_tz=tz)
        end_c = ics.to_caldav_utc(end, default_tz=tz)
        return (
            '<?xml version="1.0" encoding="utf-8"?>'
            f'<c:calendar-query xmlns:d="{DAV}" xmlns:c="{CALDAV}">'
            "<d:prop><d:getetag/><c:calendar-data/></d:prop>"
            "<c:filter><c:comp-filter name=\"VCALENDAR\">"
            "<c:comp-filter name=\"VEVENT\">"
            f'<c:time-range start="{start_c}" end="{end_c}"/>'
            "</c:comp-filter></c:comp-filter></c:filter>"
            "</c:calendar-query>"
        ).encode("utf-8")

    def _events_from(
        self, payload: bytes, span: tuple[str, str], calendar_name: str = "", tz: str | None = None
    ) -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        start, end = (ics.parse_iso(value, default_tz=tz) for value in span)
        for href, etag, node in self._responses(payload):
            data = _child_text(node, CALDAV, "calendar-data")
            if not data:
                continue
            for parsed in recur.occurrences(data, start, end, tz):
                parsed["href"] = href
                parsed["etag"] = etag
                if calendar_name:
                    parsed["calendar"] = calendar_name
                events.append(parsed)
        return events

    def _report(
        self, url: str, body: bytes, span: tuple[str, str], calendar_name: str = "", tz: str | None = None
    ) -> tuple[int, list[dict[str, Any]]]:
        status, _hdrs, payload = self._call(
            "REPORT",
            url,
            body,
            {"Content-Type": "application/xml; charset=utf-8", "Depth": "1"},
        )
        if status >= 400:
            return status, []
        return status, self._events_from(payload, span, calendar_name=calendar_name, tz=tz)

    def _list_from_feed(
        self,
        feed_url: str,
        start: str,
        end: str,
        calendar_name: str = "",
        tz: str | None = None,
    ) -> list[dict[str, Any]]:
        url = normalize_calendar_url(feed_url)
        _status, hdrs, payload = self.request("GET", url)
        raw = payload.decode("utf-8", errors="replace")
        etag = hdrs.get("etag", "")
        start_dt = ics.parse_iso(start, default_tz=tz)
        end_dt = ics.parse_iso(end, default_tz=tz)
        cal_label = calendar_name or self.settings.calendar or "Subscribed ICS Feed"
        out: list[dict[str, Any]] = []
        for ev in recur.occurrences(raw, start_dt, end_dt, tz):
            ev_start_raw = str(ev.get("dtstart") or "")
            ev_end_raw = str(ev.get("dtend") or ev_start_raw)
            if ev_start_raw:
                ev_start = ics.parse_iso(ev_start_raw, default_tz=tz)
                ev_end = ics.parse_iso(ev_end_raw, default_tz=tz) if ev_end_raw else ev_start
                if ev_end <= start_dt and ev_start < start_dt:
                    continue
                if ev_start >= end_dt:
                    continue
            ev["href"] = url
            ev["etag"] = etag
            ev["calendar"] = cal_label
            out.append(ev)
        out.sort(key=lambda row: str(row.get("dtstart") or ""))
        return out

    def _calendar_name(self, target: str | None) -> str:
        if not target:
            return ""
        try:
            for row in self.calendars():
                if (row.get("displayname") or "").strip().lower() == target.strip().lower():
                    return str(row.get("displayname"))
                if str(row.get("href") or "").rstrip("/").endswith(target.strip("/").lower()):
                    return str(row.get("displayname") or target)
        except Exception:
            pass
        return target

    def _calendar_name_from_href(self, href: str) -> str:
        parts = [p for p in href.split("/") if p]
        return parts[-1] if parts else ""

    def list_events(
        self,
        start: str,
        end: str,
        calendar: str | None = None,
        timezone: str | None = None,
    ) -> list[dict[str, Any]]:
        target_tz = timezone or self.settings.timezone or None
        if self.is_feed:
            return self._list_from_feed(
                self.feed_url,
                start,
                end,
                calendar_name=calendar or self.settings.calendar,
                tz=target_tz,
            )
        if calendar and is_ics_feed_url(calendar):
            return self._list_from_feed(calendar, start, end, tz=target_tz)
        if calendar:
            target_col = self._event_collection(calendar)
            zone = self._resolve_zone(timezone, target_col)
            zone_name = zone_key(zone)
            body = self._query_body(start, end, tz=zone_name)
            cal_name = self._calendar_name(calendar) or calendar
            status, events = self._report(target_col, body, (start, end), calendar_name=cal_name, tz=zone_name)
            if status >= 400:
                raise CaldavError(f"CalDAV REPORT {status}")
            events.sort(key=lambda row: str(row.get("dtstart") or ""))
            return events
        zone = self._resolve_zone(timezone, self.base)
        zone_name = zone_key(zone)
        body = self._query_body(start, end, tz=zone_name)
        status, events = self._report(self.base, body, (start, end), tz=zone_name)
        if status < 400:
            events.sort(key=lambda row: str(row.get("dtstart") or ""))
            return events

        events = []
        last_status = status
        cals: list[dict[str, Any]] = []
        try:
            cals = self.calendars()
        except CaldavError:
            pass
        targets = [self.resolve_href(row["href"]) for row in cals]
        if not targets and self._home:
            targets = [self._home]
        for idx, target in enumerate(targets):
            url = target if target.endswith("/") else target + "/"
            cal_name = cals[idx].get("displayname") or "" if idx < len(cals) else ""
            row_zone = zone_key(self._resolve_zone(timezone, url))
            row_body = self._query_body(start, end, tz=row_zone)
            st, rows = self._report(url, row_body, (start, end), calendar_name=cal_name, tz=row_zone)
            last_status = st
            if st < 400:
                events.extend(rows)
        if not events and last_status >= 400 and not cals:
            raise CaldavError(f"CalDAV REPORT {last_status}")
        events.sort(key=lambda row: str(row.get("dtstart") or ""))
        return events

    def _event_collection(self, target: str | None = None) -> str:
        """Collection that accepts VEVENT. The configured URL wins when it is one."""
        desired = (target or "").strip() or self.settings.calendar.strip()
        if desired:
            try:
                rows = self.calendars()
            except CaldavError:
                rows = []

            desired_lower = desired.lower()
            for row in rows:
                if (row.get("displayname") or "").strip().lower() == desired_lower:
                    if row.get("components") and "VEVENT" not in row["components"]:
                        raise CaldavError(f"Calendar '{desired}' does not support VEVENT")
                    href = str(row["href"])
                    return href if href.endswith("/") else href + "/"

            for row in rows:
                row_href = str(row.get("href") or "").rstrip("/")
                row_slug = urlparse(row_href).path.rstrip("/").split("/")[-1].lower()
                target_slug = urlparse(desired).path.rstrip("/").split("/")[-1].lower()
                if row_href == desired.rstrip("/") or row_slug == target_slug:
                    if row.get("components") and "VEVENT" not in row["components"]:
                        raise CaldavError(f"Calendar '{desired}' does not support VEVENT")
                    return row_href + "/"

            if desired.startswith("http://") or desired.startswith("https://") or desired.startswith("/"):
                direct_url = self.resolve_href(desired)
                if self._is_event_calendar(direct_url):
                    return direct_url if direct_url.endswith("/") else direct_url + "/"

            names = [r.get("displayname") or r.get("href") for r in rows]
            raise CaldavError(f"Calendar '{desired}' not found. Available: {', '.join(str(n) for n in names)}")

        if self._is_event_calendar(self.base):
            return self.base
        try:
            rows = self.calendars()
        except CaldavError:
            return self.base
        vevent = [row for row in rows if not row.get("components") or "VEVENT" in row["components"]]
        if not vevent:
            return self.base
        href = str(vevent[0]["href"])
        return href if href.endswith("/") else href + "/"

    def _is_event_calendar(self, url: str) -> bool:
        status, payload = self._propfind(url, "0", self._list_body())
        if status >= 400 or not payload.strip():
            return False
        try:
            responses = self._responses(payload)
        except CaldavError:
            return False
        for _href, _etag, node in responses:
            rtype = node.find(f".//{_tag(DAV, 'resourcetype')}")
            if rtype is None or not any(_local(child) == "calendar" for child in list(rtype)):
                continue
            comps = _components(node)
            if not comps or "VEVENT" in comps:
                return True
        return False

    def add_event(
        self,
        *,
        summary: str,
        dtstart: str,
        dtend: str,
        calendar: str | None = None,
        location: str = "",
        description: str = "",
        uid: str | None = None,
        timezone: str | None = None,
        all_day: bool = False,
        status: str = "",
        repeat: str = "",
    ) -> dict[str, Any]:
        rule = recur.rule_of(repeat)
        if self.is_feed:
            raise CaldavError("Cannot add events to a read-only ICS feed URL")
        event_uid = uid or ics.new_uid()
        cal_col = self._event_collection(calendar)
        zone_name = zone_key(self._resolve_zone(timezone, cal_col))
        payload = ics.emit_vevent(
            uid=event_uid,
            summary=summary,
            dtstart=dtstart,
            dtend=dtend,
            location=location,
            description=description,
            timezone=zone_name,
            all_day=all_day,
            status=status,
            rule=rule,
        )
        cal_name = self._calendar_name(calendar) if calendar else self._calendar_name_from_href(cal_col)
        href = urljoin(cal_col, f"{event_uid}.ics")
        status_code, hdrs, _body = self.request(
            "PUT",
            href,
            payload.encode("utf-8"),
            {
                "Content-Type": "text/calendar; charset=utf-8",
                "If-None-Match": "*",
            },
        )
        if status_code not in (200, 201, 204):
            raise CaldavError(f"CalDAV PUT {status_code}")
        parsed = ics.parse_vevent(payload, tz=zone_name)
        parsed["href"] = href
        parsed["etag"] = hdrs.get("etag", "")
        if cal_name:
            parsed["calendar"] = cal_name
        return parsed

    def import_events(self, raw: str, calendar: str | None = None) -> dict[str, int]:
        """Take over the events of an ``.ics`` file as they are. The same event
        again replaces the one from before."""
        if self.is_feed:
            raise CaldavError("Cannot add events to a read-only ICS feed URL")
        events = ics.split_events(raw)
        for payload in events.values():
            ics.parse_vevents(payload)  # all or nothing: a broken file is refused before the first write
        target = self._event_collection(calendar) if events else ""
        refused = 0
        for uid, payload in events.items():
            name = hashlib.sha256(uid.encode("utf-8")).hexdigest()[:32]
            status, _headers, _body = self.request(
                "PUT", urljoin(target, f"{name}.ics"), payload.encode("utf-8"), {"Content-Type": "text/calendar; charset=utf-8"}
            )
            refused += status not in (200, 201, 204)
        return {"imported": len(events) - refused, "refused": refused}

    def get_event_raw(self, href: str) -> tuple[str, str]:
        url = self.resolve_href(href)
        _status, hdrs, payload = self.request("GET", url)
        return hdrs.get("etag", ""), payload.decode("utf-8")

    def get_event(self, href: str, timezone: str | None = None) -> dict[str, Any]:
        zone_name = zone_key(self._resolve_zone(timezone, self._collection_url(href)))
        etag, raw = self.get_event_raw(href)
        parsed = ics.parse_vevent(raw, tz=zone_name)
        resolved_href = self.resolve_href(href)
        parsed["href"] = resolved_href
        parsed["etag"] = etag
        cal_slug = urlparse(resolved_href).path.rsplit("/", 2)[-2]
        if cal_slug:
            parsed["calendar"] = self._calendar_name(cal_slug) or cal_slug
        return parsed

    def update_event(
        self,
        href: str,
        etag: str,
        *,
        summary: str | None = None,
        dtstart: str | None = None,
        dtend: str | None = None,
        location: str | None = None,
        description: str | None = None,
        timezone: str | None = None,
        all_day: bool | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        if self.is_feed:
            raise CaldavError("Cannot update events on a read-only ICS feed URL")
        if not etag.strip():
            raise CaldavError("etag required for update")
        url = self.resolve_href(href)
        zone_name = zone_key(self._resolve_zone(timezone, self._collection_url(href)))
        _old_etag, raw = self.get_event_raw(href)
        patched = ics.patch_vevent(
            raw,
            summary=summary,
            dtstart=dtstart,
            dtend=dtend,
            location=location,
            description=description,
            timezone=zone_name if (dtstart or dtend or all_day is not None or timezone) else None,
            all_day=all_day,
            status=status,
        )
        status_code, hdrs, _body = self.request(
            "PUT",
            url,
            patched.encode("utf-8"),
            {
                "Content-Type": "text/calendar; charset=utf-8",
                "If-Match": etag,
            },
        )
        if status_code not in (200, 201, 204):
            raise CaldavError(f"CalDAV PUT {status_code}")
        parsed = ics.parse_vevent(patched, tz=zone_name)
        parsed["href"] = href
        parsed["etag"] = hdrs.get("etag", "")
        cal_slug = urlparse(url).path.rsplit("/", 2)[-2]
        if cal_slug:
            parsed["calendar"] = self._calendar_name(cal_slug) or cal_slug
        return parsed

    def delete_event(self, href: str, etag: str) -> dict[str, str]:
        if self.is_feed:
            raise CaldavError("Cannot delete events on a read-only ICS feed URL")
        if not etag.strip():
            raise CaldavError("etag required for delete")
        url = self.resolve_href(href)
        status, _hdrs, _body = self.request(
            "DELETE",
            url,
            None,
            {"If-Match": etag},
        )
        if status not in (200, 204):
            raise CaldavError(f"CalDAV DELETE {status}")
        return {"href": href, "deleted": "true"}

    def _responses(self, payload: bytes) -> list[tuple[str, str, ET.Element]]:
        if not payload.strip():
            return []
        try:
            root = ET.fromstring(payload)
        except ET.ParseError as exc:
            raise CaldavError("CalDAV XML parse failed") from exc
        rows: list[tuple[str, str, ET.Element]] = []
        for resp in root.iter():
            if _local(resp) != "response":
                continue
            href = _child_text(resp, DAV, "href")
            etag = _child_text(resp, DAV, "getetag")
            rows.append((href, etag, resp))
        return rows
