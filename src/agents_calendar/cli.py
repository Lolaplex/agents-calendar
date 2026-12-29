"""CLI for agents-calendar."""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from . import __version__
from .client import CaldavError, PreconditionFailed
from .config import ConfigError
from .hub import Calendars
from .ics import IcsError


def _obj(props: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"type": "object", "properties": props}
    if required:
        out["required"] = required
    return out


def help_json() -> dict[str, Any]:
    s = {"type": "string"}
    return {
        "name": "agents-calendar",
        "version": __version__,
        "cordis_expose": True,
        "commands": {
            "calendars": {
                "usage": "agents-calendar calendars",
                "description": "List calendar collections under CALDAV_URL.",
                "side_effects": "read-only",
            },
            "list": {
                "usage": "agents-calendar list [--calendar NAME] --from ISO --to ISO [--timezone TZ]",
                "description": "List VEVENTs in the time range. Naive bounds are wall times in the resolved IANA zone. The server expands recurrence.",
                "side_effects": "read-only",
                "parameters": {
                    **_obj(
                        {
                            "from": {**s, "description": "Range start ISO. Naive = wall time in the resolved zone (DST gap and overlap instants need an explicit offset); Z and numeric offsets stay absolute"},
                            "to": {**s, "description": "Range end ISO. Naive = wall time in the resolved zone (DST gap and overlap instants need an explicit offset); Z and numeric offsets stay absolute"},
                            "calendar": {**s, "description": "Calendar collection name or URL"},
                            "timezone": {**s, "description": "IANA zone for naive bounds and local output. Default: CALDAV_TIMEZONE, calendar-timezone, host zone, UTC"},
                        },
                        ["from", "to"],
                    ),
                    "description": "Each event carries dtstart, dtstart_local, dtend, dtend_local, timezone, all_day, calendar.",
                },
            },
            "get": {
                "usage": "agents-calendar get --href HREF [--timezone TZ]",
                "description": "Get a VEVENT by href with local and UTC times.",
                "side_effects": "read-only",
                "parameters": _obj(
                    {
                        "href": {**s, "description": "Event href"},
                        "timezone": {**s, "description": "IANA zone for local output. Default: CALDAV_TIMEZONE, calendar-timezone, host zone, UTC"},
                    },
                    ["href"],
                ),
            },
            "add": {
                "usage": "agents-calendar add [--calendar NAME] --summary TEXT --dtstart ISO --dtend ISO [--location TEXT] [--description TEXT] [--timezone TZ] [--all-day] [--repeat RULE]",
                "description": "Create a VEVENT (If-None-Match: *). Naive dtstart/dtend are wall times in the resolved IANA zone. Z and numeric offsets are absolute. --all-day or dates write VALUE=DATE with an exclusive DTEND.",
                "side_effects": "mutating",
                "parameters": _obj(
                    {
                        "summary": s,
                        "dtstart": {**s, "description": "Start ISO or YYYY-MM-DD. Naive = wall time in the resolved zone; an explicit offset or Z stays absolute. A DST gap or ambiguous naive instant errors — retry with an explicit offset"},
                        "dtend": {**s, "description": "End ISO or YYYY-MM-DD (exclusive for all-day). Naive = wall time; explicit offset or Z stays absolute"},
                        "calendar": {**s, "description": "Calendar collection name or URL"},
                        "location": s,
                        "description": s,
                        "timezone": {**s, "description": "IANA zone for naive wall times; Z and numeric offsets stay absolute. Default: CALDAV_TIMEZONE, calendar-timezone, host zone, UTC"},
                        "all_day": {"type": "boolean", "description": "All-day event (VALUE=DATE)"},
                        "repeat": {**s, "description": "daily, weekly, monthly, yearly or RRULE text"},
                        "status": {**s, "description": "e.g. CONFIRMED, TENTATIVE"},
                    },
                    ["summary", "dtstart", "dtend"],
                ),
            },
            "update": {
                "usage": "agents-calendar update --href HREF --etag ETAG [--summary TEXT] [--dtstart ISO] [--dtend ISO] [--location TEXT] [--description TEXT] [--timezone TZ]",
                "description": "Replace fields you pass (If-Match etag). RRULE, VALARM, and other omitted properties are kept. SEQUENCE increments.",
                "side_effects": "mutating",
                "parameters": _obj(
                    {
                        "href": {**s, "description": "Event href"},
                        "etag": {**s, "description": "Current etag (If-Match)"},
                        "summary": s,
                        "dtstart": {**s, "description": "Start ISO. Naive = wall time in the resolved zone; an explicit offset or Z stays absolute. A DST gap or ambiguous naive instant errors — retry with an explicit offset"},
                        "dtend": {**s, "description": "End ISO. Naive = wall time; explicit offset or Z stays absolute"},
                        "location": s,
                        "description": s,
                        "timezone": {**s, "description": "IANA zone for naive wall times. Default: CALDAV_TIMEZONE, calendar-timezone, host zone, UTC"},
                        "status": s,
                    },
                    ["href", "etag"],
                ),
            },
            "delete": {
                "usage": "agents-calendar delete --href HREF --etag ETAG",
                "description": "Delete a VEVENT (If-Match etag).",
                "side_effects": "mutating",
                "parameters": _obj(
                    {
                        "href": {**s, "description": "Event href"},
                        "etag": {**s, "description": "Current etag (If-Match)"},
                    },
                    ["href", "etag"],
                ),
            },
            "serve": {
                "usage": "agents-calendar serve",
                "description": "Start FastMCP stdio server.",
                "side_effects": "mutating",
            },
            # init / sync are host install lifecycle: they merge
            # mcpServers.agents-calendar into host IDE configs. They stay CLI
            # commands but are NOT declared here — cordis_expose /
            # commands_from consumers mount every declared command, and agent
            # turns must not mutate host IDE config.
        },
        "flags": ["--help-json"],
        "env": ["CALDAV_URL", "CALDAV_USERNAME", "CALDAV_PASSWORD", "CALDAV_CALENDAR", "CALDAV_TIMEZONE"],
        "file": "<workspace>/calendar.json",
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agents-calendar",
        description="CalDAV calendar feeler. Credentials: <ws>/secrets.json > <ws>/calendar.json > host secrets.json > CALDAV_* env.",
    )
    parser.add_argument("--help-json", action="store_true", help="Emit machine-readable CLI spec as JSON.")
    parser.add_argument("-v", "--version", action="version", version=f"agents-calendar {__version__}")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("calendars", help="List calendar collections")
    serve = sub.add_parser("serve", help="Start FastMCP stdio server")
    serve.add_argument("--window", action="store_true", help="Add the tools a person's window needs to connect a calendar")
    sub.add_parser("init", help="Merge agents-calendar into host MCP configs")
    sync_p = sub.add_parser("sync", help="Merge agents-calendar into host MCP configs")
    sync_p.add_argument("--init", action="store_true", help="Perform initial host IDE registration")

    list_p = sub.add_parser("list", help="List events in a time range")
    list_p.add_argument("--calendar", "-c", default="", help="Calendar collection name or URL")
    list_p.add_argument("--from", dest="start", default="")
    list_p.add_argument("--to", dest="end", default="")
    list_p.add_argument(
        "--timezone",
        default="",
        help="IANA zone for naive bounds and local output. Default: CALDAV_TIMEZONE, calendar-timezone, host zone, UTC",
    )
    list_p.add_argument("start_pos", nargs="?", default="")
    list_p.add_argument("end_pos", nargs="?", default="")

    get_p = sub.add_parser("get", help="Get an event by href")
    get_p.add_argument("--href", default="")
    get_p.add_argument("--timezone", default="")
    get_p.add_argument("href_pos", nargs="?", default="")

    add_p = sub.add_parser("add", help="Create an event")
    add_p.add_argument("--calendar", "-c", default="", help="Calendar collection name or URL")
    add_p.add_argument("--summary", default="")
    add_p.add_argument("--dtstart", default="")
    add_p.add_argument("--dtend", default="")
    add_p.add_argument("--location", default="")
    add_p.add_argument("--description", default="")
    add_p.add_argument(
        "--timezone",
        default="",
        help="IANA zone for naive wall times. Z and numeric offsets stay absolute",
    )
    add_p.add_argument("--all-day", action="store_true", help="Mark as an all-day event")
    add_p.add_argument("--status", default="", help="Status (e.g. CONFIRMED, TENTATIVE)")
    add_p.add_argument("--repeat", default="", help="daily, weekly, monthly, yearly or RRULE text")
    add_p.add_argument("summary_pos", nargs="?", default="")
    add_p.add_argument("dtstart_pos", nargs="?", default="")
    add_p.add_argument("dtend_pos", nargs="?", default="")

    upd_p = sub.add_parser("update", help="Update an event")
    upd_p.add_argument("--href", default="")
    upd_p.add_argument("--etag", default="")
    upd_p.add_argument("--summary", default="")
    upd_p.add_argument("--dtstart", default="")
    upd_p.add_argument("--dtend", default="")
    upd_p.add_argument("--location", default=None)
    upd_p.add_argument("--description", default=None)
    upd_p.add_argument("--timezone", default="")
    upd_p.add_argument("--status", default="")
    upd_p.add_argument("href_pos", nargs="?", default="")
    upd_p.add_argument("etag_pos", nargs="?", default="")

    del_p = sub.add_parser("delete", help="Delete an event")
    del_p.add_argument("--href", default="")
    del_p.add_argument("--etag", default="")
    del_p.add_argument("href_pos", nargs="?", default="")
    del_p.add_argument("etag_pos", nargs="?", default="")
    return parser


def _dump(payload: Any) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _client() -> Calendars:
    return Calendars()


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.help_json:
        print(json.dumps(help_json(), indent=2))
        return 0
    if args.command != "serve":
        try:
            from .updates import check_for_updates

            check_for_updates("agents-calendar", __version__)
        except Exception:
            pass
    if args.command in ("init", "sync"):
        from .sync import main as sync_main

        cmd_argv = ["--init"] if (args.command == "init" or getattr(args, "init", False)) else []
        return sync_main(cmd_argv)
    if args.command == "serve":
        from .mcp_server import add_window_tools, mcp

        if args.window:
            add_window_tools()
        mcp.run()
        return 0
    try:
        if args.command == "calendars":
            _dump(_client().calendars())
            return 0
        if args.command == "list":
            start = args.start or args.start_pos
            end = args.end or args.end_pos
            if not start or not end:
                print("list needs --from and --to (ISO)", file=sys.stderr)
                return 2
            _dump(
                _client().list_events(
                    start, end, calendar=args.calendar or None, timezone=args.timezone or None
                )
            )
            return 0
        if args.command == "get":
            href = args.href or args.href_pos
            if not href:
                print("get needs --href", file=sys.stderr)
                return 2
            _dump(_client().get_event(href, timezone=args.timezone or None))
            return 0
        if args.command == "add":
            summary = args.summary or args.summary_pos
            dtstart = args.dtstart or args.dtstart_pos
            dtend = args.dtend or args.dtend_pos
            if not summary or not dtstart or not dtend:
                print("add needs --summary --dtstart --dtend", file=sys.stderr)
                return 2
            _dump(
                _client().add_event(
                    summary=summary,
                    dtstart=dtstart,
                    dtend=dtend,
                    calendar=args.calendar or None,
                    location=args.location,
                    description=args.description,
                    timezone=args.timezone or None,
                    all_day=args.all_day,
                    status=args.status,
                    repeat=args.repeat,
                )
            )
            return 0
        if args.command == "update":
            href = args.href or args.href_pos
            etag = args.etag or args.etag_pos
            if not href or not etag:
                print("update needs --href and --etag", file=sys.stderr)
                return 2
            _dump(
                _client().update_event(
                    href,
                    etag,
                    summary=args.summary or None,
                    dtstart=args.dtstart or None,
                    dtend=args.dtend or None,
                    location=args.location,
                    description=args.description,
                    timezone=args.timezone or None,
                    status=args.status or None,
                )
            )
            return 0
        if args.command == "delete":
            href = args.href or args.href_pos
            etag = args.etag or args.etag_pos
            if not href or not etag:
                print("delete needs --href and --etag", file=sys.stderr)
                return 2
            _dump(_client().delete_event(href, etag))
            return 0
    except ConfigError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except PreconditionFailed as exc:
        print(str(exc), file=sys.stderr)
        return 3
    except (CaldavError, IcsError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    parser.print_help()
    return 0
