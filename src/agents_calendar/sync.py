"""Register the agents-calendar MCP server in the agent apps on this computer."""

from __future__ import annotations

import argparse
import sys
from typing import List

from .config import creds_path


def merge_agent_mcp() -> List[str]:
    """Register agents-calendar in every installed agent app.

    One result line per app: ``OK <app name>`` or ``FAIL <app name>: <error>``.
    An empty list means no installed app was found.
    """
    try:
        from agents_workspace.apps import set_connected
    except ImportError:
        return ["FAIL agents_workspace: the agents_workspace package is needed to register MCP servers"]

    try:
        rows = set_connected("all", True, ("agents-calendar",))
    except KeyError:
        return []

    results: List[str] = []
    for row in rows:
        if row["error"]:
            results.append(f"FAIL {row['name']}: {row['error']}")
        else:
            results.append(f"OK {row['name']}")
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sync agents-calendar MCP server config.")
    parser.add_argument("--init", action="store_true", help="Auto-configure MCP server in all installed IDEs")
    parser.parse_args(argv)

    mcp_results = merge_agent_mcp()
    print(f"Configured MCP servers across {len(mcp_results)} host configs:")
    for r in mcp_results:
        print(f" * {r}")
    print(f"Credentials: {creds_path()} (url, username, password). secrets.json and CALDAV_* env as fallbacks.")
    print("Do not put CALDAV_PASSWORD in mcp.json.")

    return 0


if __name__ == "__main__":
    sys.exit(main())
