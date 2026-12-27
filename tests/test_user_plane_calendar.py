"""User-plane calendar routing: solo fallback, shared privacy gate."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

_SRC = str(Path(__file__).resolve().parent.parent / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from agents_calendar.config import Settings, _load_file, save_settings

_ENV_KEYS = (
    "AGENTS_HOST_DIR",
    "AGENTS_WORKSPACE",
    "AGENTS_USER",
    "AGENTS_USER_DIR",
    "CALDAV_URL",
    "CALDAV_USERNAME",
    "CALDAV_PASSWORD",
    "CALDAV_CALENDAR",
    "CALDAV_TIMEZONE",
)


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


class UserPlaneCalendarCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.host_dir = self.root / ".agents"
        self.host_dir.mkdir(parents=True)
        from agents_workspace import Host

        self.host = Host(self.host_dir)
        self._env_patch = patch.dict(os.environ, {}, clear=False)
        self._env_patch.start()
        self.addCleanup(self._env_patch.stop)
        for key in _ENV_KEYS:
            os.environ.pop(key, None)
        os.environ["AGENTS_HOST_DIR"] = str(self.host_dir)

    def make_ws(self, ws_id: str = "demo", *, shared: bool = False):
        ws = self.host.create(ws_id, env=os.environ)
        if shared:
            ws = self.host.update_workspace(ws_id, sync_policy="shared")
        os.environ["AGENTS_WORKSPACE"] = ws_id
        return self.host.workspace(ws_id)

    def make_user(self):
        return self.host.ensure_owner_user(env=os.environ)


class TestSoloUserCalendar(UserPlaneCalendarCase):
    def test_falls_back_to_user_calendar(self):
        user = self.make_user()
        _write_json(
            user.calendar,
            {"url": "https://cal.example.com/user", "username": "felix"},
        )
        self.make_ws()
        vals = _load_file()
        self.assertEqual(vals.get("url"), "https://cal.example.com/user")
        self.assertEqual(vals.get("username"), "felix")

    def test_ws_calendar_overrides_user(self):
        user = self.make_user()
        _write_json(user.calendar, {"url": "https://cal.example.com/user"})
        ws = self.make_ws()
        _write_json(
            ws.dir / "calendar.json", {"url": "https://cal.example.com/team"}
        )
        vals = _load_file()
        self.assertEqual(vals.get("url"), "https://cal.example.com/team")

    def test_save_settings_user_scope(self):
        self.make_user()
        self.make_ws()
        out = save_settings(
            Settings(
                url="https://cal.example.com/personal",
                username="felix",
                password="secret-pw",
            ),
            scope="user",
        )
        uid = self.host.owner_user_id(create=False, env=os.environ)
        self.assertEqual(out, self.host.users_dir / uid / "calendar.json")
        data = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(data["url"], "https://cal.example.com/personal")
        self.assertNotIn("password", data)
        # password vaulted at host level, never inside the user plane
        from agents_workspace import resolve_secret

        pw = resolve_secret(
            "CALDAV_PASSWORD", ws=None, scope="host",
            env={"AGENTS_HOST_DIR": str(self.host_dir)},
        )
        self.assertEqual(pw, "secret-pw")
        self.assertFalse((self.host.users_dir / uid / "secrets.json").exists())


    def test_save_settings_defaults_to_the_user(self):
        user = self.make_user()
        ws = self.make_ws()
        out = save_settings(Settings(url="https://cal.example.com/mine"))
        self.assertEqual(out, user.calendar)
        self.assertEqual(_load_file().get("url"), "https://cal.example.com/mine")

        _write_json(ws.dir / "calendar.json", {"url": "https://cal.example.com/team"})
        out = save_settings(Settings(url="https://cal.example.com/team2"))
        self.assertEqual(out, ws.dir / "calendar.json")

    def test_save_settings_default_stays_in_a_shared_workspace(self):
        user = self.make_user()
        ws = self.make_ws(shared=True)
        out = save_settings(Settings(url="https://cal.example.com/team"))
        self.assertEqual(out, ws.dir / "calendar.json")
        self.assertFalse(user.calendar.exists())


class TestSharedWorkspaceGate(UserPlaneCalendarCase):
    def test_shared_ignores_user_calendar(self):
        user = self.make_user()
        _write_json(
            user.calendar,
            {"url": "https://cal.example.com/private", "username": "owner"},
        )
        ws = self.make_ws(shared=True)
        _write_json(ws.dir / "calendar.json", {"url": "https://cal.example.com/team"})
        vals = _load_file()
        self.assertEqual(vals.get("url"), "https://cal.example.com/team")
        self.assertNotEqual(vals.get("username"), "owner")

    def test_shared_no_user_calendar_at_all(self):
        user = self.make_user()
        _write_json(user.calendar, {"url": "https://cal.example.com/private"})
        self.make_ws(shared=True)
        vals = _load_file()
        self.assertFalse(vals.get("url"))

    def test_save_settings_user_scope_raises_shared(self):
        self.make_user()
        self.make_ws(shared=True)
        with self.assertRaises(PermissionError):
            save_settings(
                Settings(url="https://cal.example.com/x"), scope="user"
            )


if __name__ == "__main__":
    unittest.main()
