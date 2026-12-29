"""FastMCP server. Tools mirror the CLI. Password never in responses."""
from __future__ import annotations

import json

try:
    # Zero-dep stdlib shim (wave-24): preferred when agents-workspace>=0.3 is present.
    from agents_workspace.mcpserve import MCPServer as FastMCP
except ImportError:  # pragma: no cover - legacy fallback
    from mcp.server.fastmcp import FastMCP

from .client import CaldavClient, CaldavError, PreconditionFailed
from . import outside, own
from .config import ConfigError, Settings, calendars_dir, forget_settings, has_account, is_local_url, load_settings, normalize_calendar_url, save_settings, workspace_dir
from .hub import Calendars
from .ics import IcsError

mcp = FastMCP("agents-calendar")
try:
    from . import __version__
    from .updates import attach_mcp_update_notice

    attach_mcp_update_notice(mcp, "agents-calendar", __version__)
except Exception:
    pass


def _client() -> Calendars:
    return Calendars()


def _ok(payload: object) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2)


def _err(exc: Exception) -> str:
    return json.dumps({"error": str(exc)}, ensure_ascii=False)


@mcp.tool()
def calendar_calendars() -> str:
    """List the calendars: the own one ("Klanker"), and those of a connected account."""
    try:
        return _ok(_client().calendars())
    except (ConfigError, CaldavError, IcsError) as exc:
        return _err(exc)


@mcp.tool()
def calendar_list(start: str, end: str, calendar: str = "", timezone: str = "") -> str:
    """List events between start and end, of the own calendar and the connected one.

    A repeated event comes once per date, with "repeats": true. When the connected
    calendar does not answer, the result is {"events": [...], "unreachable": why}:
    say so instead of taking its days for free.

    Pass start and end as local wall time (2026-10-22T10:00:00) or as absolute
    instants (Z or a numeric offset). A date (2026-10-22) is 00:00 in the resolved
    zone. timezone is an IANA name. When it is empty the zone is CALDAV_TIMEZONE
    or timezone in the credentials file, else the calendar's calendar-timezone,
    else the host zone, else UTC. Naive values use that zone's offset on that
    date, including daylight-saving transitions.

    Each event has dtstart/dtend in UTC (or YYYY-MM-DD when all_day), dtstart_local
    and dtend_local with a numeric offset or a date, timezone (IANA name), all_day,
    and the calendar name. href and etag are required for update and delete.
    """
    try:
        return _ok(
            _client().list_events(
                start, end, calendar=calendar or None, timezone=timezone or None
            )
        )
    except (ConfigError, CaldavError, IcsError, ValueError) as exc:
        return _err(exc)


@mcp.tool()
def calendar_get(href: str, timezone: str = "") -> str:
    """Get one VEVENT by href.

    timezone is the IANA display zone for dtstart_local/dtend_local. Empty uses
    the same resolution order as calendar_list. all_day events return civil dates.
    Timed dtstart/dtend are UTC. The local fields include a numeric offset.
    """
    try:
        return _ok(_client().get_event(href, timezone=timezone or None))
    except (ConfigError, CaldavError, IcsError, ValueError) as exc:
        return _err(exc)


@mcp.tool()
def calendar_add(
    summary: str,
    dtstart: str,
    dtend: str,
    calendar: str = "",
    location: str = "",
    description: str = "",
    timezone: str = "",
    all_day: bool = False,
    status: str = "",
    repeat: str = "",
) -> str:
    """Create an event. calendar names one from calendar_calendars. Without it the
    event goes into the connected calendar, or into the own one if there is none.

    repeat: daily, weekly, monthly, yearly, or RRULE text such as
    FREQ=WEEKLY;BYDAY=MO,TH;UNTIL=20270630.

    Pass dtstart and dtend as local wall time, for example 2026-11-29T16:00:00
    or 2026-11-29 16:00. Do not convert that wall time to UTC first. timezone is
    an IANA name; when empty, resolution is CALDAV_TIMEZONE / credentials file,
    then the calendar's calendar-timezone, then the host zone, then UTC.
    The offset is the IANA offset for that date, so daylight-saving transitions
    are correct. A value with Z or a numeric offset is that absolute instant.

    If the wall time does not exist (spring forward) or happens twice (fall back),
    the tool returns an error. Send an explicit offset for that instant instead.

    all_day=true, or date-only values such as 2026-11-29, stores VALUE=DATE.
    dtend is exclusive. The same date as dtstart means one civil day.

    Timed events are stored with TZID and VTIMEZONE so a weekly RRULE stays on
    the same wall clock across DST. The response includes UTC dtstart/dtend
    (civil dates when all_day), local fields with an offset, timezone, and all_day.
    """
    try:
        return _ok(
            _client().add_event(
                summary=summary,
                dtstart=dtstart,
                dtend=dtend,
                calendar=calendar or None,
                location=location,
                description=description,
                timezone=timezone or None,
                all_day=all_day,
                status=status,
                repeat=repeat,
            )
        )
    except (ConfigError, CaldavError, PreconditionFailed, IcsError, ValueError) as exc:
        return _err(exc)


@mcp.tool()
def calendar_update(
    href: str,
    etag: str,
    summary: str = "",
    dtstart: str = "",
    dtend: str = "",
    location: str = "",
    description: str = "",
    timezone: str = "",
    all_day: bool | None = None,
    status: str = "",
) -> str:
    """Update an event, all dates of a repeated one. href and etag come from calendar_list or calendar_get. If-Match is required.

    Empty strings leave that field unchanged. Naive dtstart/dtend are wall times
    in timezone, same rules as calendar_add. RRULE, EXDATE, VALARM, ATTENDEE,
    UID, and X- properties are preserved. SEQUENCE increments. Changing only one
    bound keeps the other instant when the span stays positive; if the edit would
    reverse the span, the previous duration is kept.
    """
    try:
        return _ok(
            _client().update_event(
                href,
                etag,
                summary=summary or None,
                dtstart=dtstart or None,
                dtend=dtend or None,
                location=location or None,
                description=description or None,
                timezone=timezone or None,
                all_day=all_day,
                status=status or None,
            )
        )
    except (ConfigError, CaldavError, PreconditionFailed, IcsError, ValueError) as exc:
        return _err(exc)


@mcp.tool()
def calendar_delete(href: str, etag: str) -> str:
    """Delete an event, all dates of a repeated one. href and etag come from calendar_list or calendar_get. If-Match is required."""
    try:
        return _ok(_client().delete_event(href, etag))
    except (ConfigError, CaldavError, PreconditionFailed, IcsError, ValueError) as exc:
        return _err(exc)


@mcp.tool()
def calendar_import(ics_text: str, calendar: str = "") -> str:
    """Take over all events of an .ics file, given as its text. Time zones,
    repeats, exceptions and alarms stay, guests are left out so nobody gets a
    mail. The same file again changes nothing. calendar as in calendar_add."""
    try:
        return _ok(_client().import_events(ics_text, calendar or None))
    except (ConfigError, CaldavError, IcsError, ValueError) as exc:
        return _err(exc)


def add_window_tools() -> None:
    """Tools only a person's window gets (``serve --window``).

    They take a password, which has no place in the tool list of an agent."""

    @mcp.tool()
    def calendar_connected() -> str:
        """The own calendar, whether another one is connected, and who may look from outside."""
        problem = ""
        try:
            other = has_account()
            if other:
                load_settings()
        except ConfigError as exc:
            other, problem = True, str(exc)
        shared = calendars_dir().parent == workspace_dir()
        return _ok({"connected": other, "problem": problem, "own": own.NAME, "outside": None if shared else outside.status()})

    @mcp.tool()
    def calendar_disconnect() -> str:
        """Forget the connected calendar. Its events stay where they are."""
        try:
            forget_settings()
        except (ConfigError, OSError, RuntimeError) as exc:
            return _err(exc)
        return _ok({"connected": False})

    @mcp.tool()
    def calendar_open(what: str, on: bool) -> str:
        """Let programs of the person in ("password"), or anybody with a link ("link")."""
        if what not in ("password", "link") or calendars_dir().parent == workspace_dir():
            return _err(ConfigError("this calendar cannot be shared that way"))
        fresh = {}
        if not on:
            outside.close(what)
        elif what == "link":
            outside.open_link()
        else:
            fresh = outside.open_account()
        return _ok({"outside": outside.status(), **fresh})

    @mcp.tool()
    def calendar_connect(url: str, username: str = "", password: str = "") -> str:
        """Try a calendar and keep it when it answers."""
        settings = Settings(url=normalize_calendar_url(url), username=username.strip(), password=password.strip())
        if not settings.url.startswith("https://") and not is_local_url(settings.url):
            return _err(ConfigError("the address must start with https://"))
        try:
            client = CaldavClient(settings)
            if client.is_feed:
                client.list_events("2000-01-01", "2000-01-02")
            else:
                client.calendars()
            save_settings(settings)
        except (ConfigError, CaldavError, IcsError, ValueError, OSError, RuntimeError) as exc:
            return _err(exc)
        return _ok({"connected": True})
