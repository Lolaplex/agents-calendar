"""The window for klanker: a person connects a calendar, an agent is not offered that."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import tomllib
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

try:
    from agents_workspace import Host
except ImportError:
    Host = None

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "src" / "agents_calendar" / "klanker_plugin"
LISTING = (ROOT / "tests" / "fixtures" / "propfind.xml").read_bytes()


class Calendar(BaseHTTPRequestHandler):
    def do_PROPFIND(self) -> None:  # noqa: N802
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        good = self.headers.get("Authorization") == "Basic bWU6cGFzcy0xMjM="  # me:pass-123
        body = LISTING if good else b""
        self.send_response(207 if good else 401)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


def _talk(host: Path, calls: list[tuple[str, dict]], *flags: str) -> tuple[set[str], list[dict]]:
    lines = [{"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}},
             {"jsonrpc": "2.0", "method": "notifications/initialized"},
             {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}]
    lines += [{"jsonrpc": "2.0", "id": 2 + i, "method": "tools/call", "params": {"name": name, "arguments": args}} for i, (name, args) in enumerate(calls)]
    env = {key: value for key, value in os.environ.items() if not key.startswith(("CALDAV_", "AGENTS_"))}
    env |= {"AGENTS_HOST_DIR": str(host), "AGENTS_KEYRING": "0", "AGENTS_WORKSPACE": "w", "PYTHONPATH": str(ROOT / "src")}
    run = subprocess.run([sys.executable, "-m", "agents_calendar", "serve", *flags], input="".join(json.dumps(line) + "\n" for line in lines),
                         capture_output=True, text=True, env=env, timeout=60)
    answers = {row["id"]: row["result"] for row in map(json.loads, run.stdout.splitlines()) if "id" in row}
    tools = {tool["name"] for tool in answers[1]["tools"]}
    return tools, [json.loads(answers[2 + i]["content"][0]["text"]) for i in range(len(calls))]


@unittest.skipIf(Host is None, "agents-workspace is not installed")
class WindowTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.host = Path(folder.name) / "host"
        self.host.mkdir()
        Host(self.host).create("w", label="w")

    def address(self) -> str:
        server = ThreadingHTTPServer(("127.0.0.1", 0), Calendar)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        Thread(target=server.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{server.server_port}/dav/"

    def test_connecting_keeps_only_a_calendar_that_answers(self):
        wrong = {"url": self.address(), "username": "me", "password": "nope"}
        right = {**wrong, "password": "pass-123"}
        ask = ("calendar_connected", {})
        _tools, answers = _talk(self.host, [ask, ("calendar_connect", wrong), ask, ("calendar_connect", right), ask, ("calendar_disconnect", {}), ask], "--window")
        assert "login refused" in answers[1]["error"] and "nope" not in json.dumps(answers[1])
        self.assertEqual([answers[n]["connected"] for n in (0, 2, 3, 4, 5, 6)], [False, False, True, True, False, False])

    def test_a_shared_workspace_cannot_be_opened_to_the_outside(self):
        Host(self.host).create("w", sync_policy="shared")
        _tools, answers = _talk(self.host, [("calendar_connected", {}), ("calendar_open", {"what": "link", "on": True})], "--window")
        assert answers[0]["outside"] is None and "error" in answers[1]

    def test_a_password_never_goes_over_an_open_line(self):
        _tools, answers = _talk(self.host, [("calendar_connect", {"url": "http://cal.example/dav/", "username": "me", "password": "x"})], "--window")
        assert "https://" in answers[0]["error"]

    def test_agents_are_not_offered_the_password_tool(self):
        plain, _ = _talk(self.host, [])
        window, _ = _talk(self.host, [], "--window")
        assert window - plain == {"calendar_connected", "calendar_connect", "calendar_disconnect", "calendar_open"}

    def test_the_plugin_folder_is_complete(self):
        manifest = json.loads((FOLDER / "plugin.json").read_text(encoding="utf-8"))
        window, _ = _talk(self.host, [], *manifest["server"]["args"][1:])
        assert {row["tool"] for row in manifest["provides"]} <= window
        assert (FOLDER / manifest["entry"]).is_file()
        project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        assert project["project"]["entry-points"]["klanker.plugins"]["calendar"] == "agents_calendar.klanker_plugin"


if __name__ == "__main__":
    unittest.main()
