from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agents_calendar.sync import merge_agent_mcp


class MergeAgentMcpTests(unittest.TestCase):
    def test_registers_package_in_temporary_home(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            home = Path(tmpdir)
            (home / ".cursor").mkdir()
            with patch.object(Path, "home", classmethod(lambda cls: home)):
                results = merge_agent_mcp()
            self.assertIn("OK Cursor", results)
            data = json.loads((home / ".cursor" / "mcp.json").read_text(encoding="utf-8"))
            self.assertEqual(
                data["mcpServers"]["agents-calendar"]["args"],
                ["-m", "agents_calendar", "serve"],
            )
            self.assertNotIn("CALDAV_PASSWORD", json.dumps(data))
