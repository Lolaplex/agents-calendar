# CLI

Installed command: `agents-calendar`. No subcommand prints help. It does not start the MCP server.

- `agents-calendar sync --init` — merge `mcpServers.agents-calendar` into host configs whose directories exist, and ensure `~/.cursor/mcp.json`. Prints the credentials path. Does not write secrets. Alias: `agents-calendar init`.
- `agents-calendar calendars` — JSON list of collections.
- `agents-calendar list [--calendar NAME] --from ISO --to ISO [--timezone TZ]` — JSON events with local and UTC times. Both bounds required.
- `agents-calendar get --href HREF [--timezone TZ]` — JSON event by href.
- `agents-calendar add [--calendar NAME] --summary TEXT --dtstart ISO --dtend ISO [--location TEXT] [--description TEXT] [--timezone TZ] [--all-day] [--status STATUS] [--repeat RULE]` — create. `RULE` is daily, weekly, monthly, yearly or RRULE text. Without `--calendar`: the connected calendar, else the own one ("Klanker").
- `agents-calendar update --href HREF --etag ETAG [--summary TEXT] [--dtstart ISO] [--dtend ISO] [--location TEXT] [--description TEXT] [--timezone TZ] [--status STATUS]` — replace. `href` and `etag` required.
- `agents-calendar delete --href HREF --etag ETAG` — delete.
- `agents-calendar serve` — FastMCP stdio.

`--timezone` is an IANA name. Naive `--from`, `--to`, `--dtstart`, and `--dtend` values are wall times in the resolved zone (see `abi/MCP.md`). `Z` and numeric offsets are absolute. `--all-day`, or a date-only start and end, writes `VALUE=DATE` with an exclusive end. Exit 1 includes a spring-forward gap or a fall-back overlap that was sent without an offset.

Exit 2: missing config or missing required flags. Exit 3: precondition failed (etag). Exit 1: other CalDAV or iCalendar error.

`python -m agents_calendar --help-json` prints the machine catalog.
