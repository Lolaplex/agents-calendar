<h1 align="center">agents-calendar</h1>

<p align="center">
  <a href="https://github.com/Lolaplex/agents-calendar/releases"><img src="https://img.shields.io/badge/version-0.2.0-blue.svg?style=flat-square" alt="Version 0.2.0"></a>
  <a href="https://modelcontextprotocol.io"><img src="https://img.shields.io/badge/MCP-Standard-orange.svg?style=flat-square" alt="MCP"></a>
  <a href="https://python.org"><img src="https://img.shields.io/badge/Python-3.10+-3776AB.svg?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+"></a>
  <a href="https://pypi.org/project/agents-calendar/"><img src="https://img.shields.io/pypi/v/agents-calendar.svg?style=flat-square" alt="PyPI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-green.svg?style=flat-square" alt="License"></a>
</p>

<p align="center">
  <strong>A calendar for agents and their people (CLI + MCP + CalDAV).</strong><br>
  A calendar of its own, and the one you already use. Stdlib only. Passwords stay on the host.
</p>

## Quickstart

```bash
pip install agents-calendar && agents-calendar sync --init
```

Merges MCP into host configs. Prints where credentials go. Does not write secrets into `mcp.json`. `init` is the same command.

> [!TIP]
> **🤖 Agent-Driven Setup:**
> Give your coding agent **this repo** (clone or URL), then tell it to **"install and set up agents-calendar."**

Source checkouts can also be installed and managed with [vand](https://github.com/Lolaplex/vand).

---

## What it does

List calendars, list events in a time range, add (also repeated ones), update, delete.

- **Own calendar** ("Klanker"), there without any account. One event is one `.ics` file under `users/<id>/calendars/own/`, in a shared workspace under `<ws>/calendars/own/`.
- **Connected calendar**: one CalDAV account, or a read-only `.ics` feed. Shown together with the own one. When it does not answer, `list` returns `{"events": [...], "unreachable": why}` with the own events.
- **To the outside**: `agents_calendar.outside.serve` answers CalDAV requests for the own calendar, so a phone can read and write it, and serves a link to look only. Both are off until the person switches them on. A web server has to pass `/caldav/` on, klanker does.

Without `calendar`, new events go into the connected calendar, or into the own one if there is none or it cannot be written to.

Writes send `If-None-Match: *` on create and `If-Match` on update and delete, so a stale etag does not clobber. Update and delete act on all dates of a repeated event.

The password is never printed, logged, or returned by a tool.

---

## Window in klanker

[klanker](https://github.com/Lolaplex/klanker) lists this package on its plugin page. Added there, it shows the week, takes new events, deletes them, connects a calendar and gives the own one to other programs. The window talks to `agents-calendar serve --window`. The tools for connecting and sharing exist only there, so no agent is offered a password field.

---

## Credentials

Highest priority first:

1. Process env: `CALDAV_URL`, `CALDAV_USERNAME`, `CALDAV_PASSWORD`, optional `CALDAV_CALENDAR`
2. `<ws>/calendar.json` (mode `0600`)
3. `<ws>/.env` keys `CALDAV_*`

```json
{
  "url": "https://example.com/dav/calendars/user/calendar/",
  "username": "user",
  "password": "app-password",
  "calendar": "Work",
  "timezone": "UTC"
}
```

`calendar` (or `CALDAV_CALENDAR`) is optional: the collection, by display name or URL, that `add` writes to. `list` searches every collection unless `--calendar` names one. Both commands and the MCP tools accept `calendar` per call.

`timezone` is an optional IANA name (`America/New_York`, `Europe/Berlin`, `UTC`, …). `CALDAV_TIMEZONE` overrides it. See [Time zones](#time-zones).

CLI and MCP both read this file, so a desktop host does not need the password in its MCP config. A URL that is only a host or principal is resolved through `calendar-home-set`. `add` writes into a VEVENT collection, not a reminder collection.

---

## Where it runs

**Floor:** any MCP client or a terminal. `python -m agents_calendar serve` is enough. No skills are installed.

| Layer | What you get | Who |
| --- | --- | --- |
| **CLI + MCP** | The five tools below, or the same verbs on the CLI | Any MCP host / any shell |
| **Autowire** | `sync --init` merges `agents-calendar` when the host config directory already exists, and ensures `~/.cursor/mcp.json` | Cursor, Claude Desktop, Zed (`context_servers`), Antigravity / Gemini, Windsurf, Codex, Roo, Cline |

**MCP without autowire:** point the host at `python -m agents_calendar serve`.

---

## MCP tools

Primary surface. They mirror the CLI. Password never appears in the JSON.

| Tool | What it does |
| :--- | :--- |
| `calendar_calendars` | Collections under the configured URL |
| `calendar_list` | VEVENTs between ISO `start` and `end`. Returns UTC and local times |
| `calendar_get` | Get a single VEVENT by `href` with UTC and local times |
| `calendar_add` | Create. `If-None-Match` so an existing UID is not overwritten |
| `calendar_import` | Take over an `.ics` file as it is, without its guests. The same file again changes nothing |
| `calendar_update` | Replace. `href` and `etag` come from `calendar_list` or `calendar_get` |
| `calendar_delete` | Delete. Same `href` + `etag` pair |

Six tools. Pass local wall time; the package applies the IANA zone. See [Time zones](#time-zones).

---

## Time zones

Offsets come from Python `zoneinfo` and the IANA time zone database (`tzdata` is installed with this package). Nothing here hard-codes a region.

The zone for a call is the first one that exists:

1. The `timezone` argument / `--timezone`
2. `CALDAV_TIMEZONE`, or `timezone` in `calendar.json`
3. The calendar collection's CalDAV `calendar-timezone`, when that id is an IANA name
4. The host zone (`TZ`, then the OS database)
5. `UTC`

A naive value such as `2026-10-22T10:00:00` means 10:00 in that zone on that date. Daylight-saving transitions are per date. `2026-10-22T10:00:00Z` or `2026-10-22T10:00:00+02:00` is an absolute instant and is stored as that instant. Do not convert a local wall time to UTC before sending it; a wrong offset stores a different instant.

If the wall time falls in a spring-forward gap, or occurs twice on a fall-back, the call fails and names the zone. Send an explicit offset for the instant you mean. Those ambiguous instants are stored as UTC, because `DTSTART;TZID` cannot represent both occurrences.

Timed events are written with `DTSTART;TZID=…` and a `VTIMEZONE`. The CalDAV server expands `RRULE` in that zone, so a weekly 10:00 stays 10:00 across the change. All-day events are `DTSTART;VALUE=DATE` / `DTEND;VALUE=DATE`. `DTEND` is exclusive: the same start and end date is one day, and a later end date is already exclusive.

Each event returns `dtstart` (UTC, or `YYYY-MM-DD` when `all_day`), `dtstart_local` (offset or date), the same pair for the end, `timezone` (IANA name), and `all_day`.

An update changes only the fields you pass. `RRULE`, alarms, attendees, and other properties stay. `SEQUENCE` increments.

---

## CLI

Machine-readable catalog: `python -m agents_calendar --help-json` (do not scrape `--help`).

| Command | Purpose |
| --- | --- |
| `agents-calendar sync --init` | Merge MCP. Alias: `agents-calendar init` |
| `agents-calendar calendars` | List collections |
| `agents-calendar list --from <ISO> --to <ISO>` | Events in that range with local & UTC times |
| `agents-calendar get --href <href>` | Get event details by href |
| `agents-calendar add --summary "…" --dtstart <ISO> --dtend <ISO>` | Create. Optional `--location`, `--description`, `--timezone`, `--all-day` |
| `agents-calendar update --href <href> --etag <etag> …` | Replace fields you pass |
| `agents-calendar delete --href <href> --etag <etag>` | Delete |
| `agents-calendar serve` | stdio MCP. Not the default |

No subcommand prints help.

---

## ABI

Contract in [`abi/`](abi/):

- [`WHY.md`](abi/WHY.md) — server-side recurrence and etags
- [`LAYOUT.md`](abi/LAYOUT.md) — credential file
- [`MCP.md`](abi/MCP.md) — five tools
- [`CLI.md`](abi/CLI.md) — the same verbs, plus `init`

---

## Tests

```bash
python -m unittest discover tests
```

---

## License

MIT. See [LICENSE](LICENSE).
