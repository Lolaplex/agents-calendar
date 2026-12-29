"""The calendar a person has without any account, from inside and outside."""
from __future__ import annotations

import base64
import json
import os
import tempfile
import unittest
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest import mock

from agents_workspace import Host

from agents_calendar import hub, outside, own
from agents_calendar.client import CaldavClient, CaldavError, PreconditionFailed
from agents_calendar.config import Settings, calendars_dir

SPAN = ("2026-03-01", "2026-04-01")
LUNCH = {"summary": "Lunch", "dtstart": "2026-03-02T12:00:00", "dtend": "2026-03-02T13:00:00", "timezone": "Europe/Berlin"}


class OwnTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        host = Path(folder.name) / "host"
        host.mkdir()
        env = {key: value for key, value in os.environ.items() if not key.startswith(("CALDAV_", "AGENTS_"))}
        patch = mock.patch.dict(os.environ, {**env, "AGENTS_HOST_DIR": str(host), "AGENTS_KEYRING": "0", "AGENTS_WORKSPACE": "w"}, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.host = Host(host)
        self.host.create("w", label="w")
        self.host.create("team", label="team", sync_policy="shared")

    def test_events_without_an_account(self):
        mine = hub.Calendars()
        assert mine.list_events(*SPAN) == []
        made = mine.add_event(**LUNCH, repeat="weekly")
        rows = mine.list_events(*SPAN, timezone="Europe/Berlin")
        assert [row["dtstart_local"][:16] for row in rows] == [f"2026-03-{day}T12:00" for day in ("02", "09", "16", "23", "30")]
        assert {row["calendar"] for row in rows} == {"Klanker"}
        changed = mine.update_event(made["href"], rows[0]["etag"], summary="Late lunch")
        with self.assertRaises(PreconditionFailed):
            mine.update_event(made["href"], rows[0]["etag"], summary="Too late")
        assert mine.get_event(made["href"])["summary"] == "Late lunch"
        mine.delete_event(made["href"], changed["etag"])
        assert mine.list_events(*SPAN) == []
        assert [row["displayname"] for row in mine.calendars()] == ["Klanker"]

    def test_a_shared_workspace_has_a_calendar_of_its_own(self):
        hub.Calendars().add_event(**LUNCH)
        with mock.patch.dict(os.environ, {"AGENTS_WORKSPACE": "team"}):
            assert calendars_dir().parent.samefile(self.host.workspace("team").dir)
            assert hub.Calendars().list_events(*SPAN) == []

    def test_what_another_computer_sent_can_be_changed_and_deleted(self):
        mine = hub.Calendars()
        made = mine.add_event(**LUNCH)
        root = calendars_dir()
        name = made["href"].rpartition("/")[2]
        data = (root / "own" / name).read_bytes()
        (root / "own" / name).unlink()
        copy = root / "projection" / "own" / name
        copy.parent.mkdir(parents=True)
        copy.write_bytes(data)
        ahead = 4_000_000_000_000  # its clock is far ahead
        row = {"ord": "x", "ms": ahead, "deleted": False, "host": "other", "size": len(data), "mtime_ms": ahead, "encoding": "utf-8", "sha256": "0" * 64}
        (root / "projection" / "index.json").write_text(json.dumps({"version": 1, "files": {f"own/{name}": row}}))
        (event,) = mine.list_events(*SPAN)
        event = mine.update_event(event["href"], event["etag"], summary="Changed here")
        assert mine.list_events(*SPAN)[0]["summary"] == "Changed here"
        mine.delete_event(event["href"], event["etag"])
        assert mine.list_events(*SPAN) == []

    def test_an_account_that_does_not_answer_hides_nothing(self):
        hub.Calendars().add_event(**LUNCH)
        with mock.patch.dict(os.environ, {"CALDAV_URL": "http://127.0.0.1:9/", "CALDAV_USERNAME": "u", "CALDAV_PASSWORD": "p"}):
            answer = hub.Calendars().list_events(*SPAN)
        assert [row["summary"] for row in answer["events"]] == ["Lunch"]
        assert answer["unreachable"]
        with mock.patch.dict(os.environ, {"CALDAV_URL": "http://127.0.0.1:9/"}):
            assert "CALDAV_PASSWORD" in hub.Calendars().list_events(*SPAN)["unreachable"]

    def test_a_phone_reads_and_writes_with_its_password(self):
        hub.Calendars().add_event(**LUNCH)
        person = calendars_dir().parent

        class Handler(BaseHTTPRequestHandler):
            def answer(self) -> None:
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if self.path.startswith("/.well-known/"):
                    status, headers, out = 301, {"location": outside.BASE}, b""
                else:
                    status, headers, out = outside.serve(person, self.command, self.path, dict(self.headers), body)
                self.send_response(status)
                for name, value in {**headers, "content-length": str(len(out))}.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(out)

            do_GET = do_PUT = do_DELETE = do_PROPFIND = do_REPORT = answer

            def log_message(self, *args: object) -> None:
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        Thread(target=server.serve_forever, daemon=True).start()
        address = f"http://127.0.0.1:{server.server_port}/"

        def phone(password: str) -> CaldavClient:
            return CaldavClient(Settings(url=address, username="klanker", password=password))

        with self.assertRaises(CaldavError):
            phone("").calendars()
        first = outside.open_account()["password"]
        assert [row["displayname"] for row in phone(first).calendars()] == ["Klanker"]
        assert [row["summary"] for row in phone(first).list_events(*SPAN)] == ["Lunch"]
        phone(first).add_event(summary="From the phone", dtstart="2026-03-03", dtend="2026-03-03")
        assert [row["summary"] for row in hub.Calendars().list_events(*SPAN)] == ["Lunch", "From the phone"]
        second = outside.open_account()["password"]
        with self.assertRaises(CaldavError):
            phone(first).calendars()
        assert second not in (person / "calendar-share.json").read_text()
        outside.close("password")
        with self.assertRaises(CaldavError):
            phone(second).calendars()

    def test_a_link_only_shows(self):
        hub.Calendars().add_event(**LUNCH)
        person = calendars_dir().parent
        assert outside.serve(person, "GET", "/caldav/link/.ics", {}, b"")[0] == 404
        outside.open_link()
        link = str(outside.status()["link"])
        status, _headers, body = outside.serve(person, "GET", link, {}, b"")
        assert status == 200 and body.count(b"BEGIN:VEVENT") == 1 and body.count(b"BEGIN:VTIMEZONE") == 1
        assert outside.serve(person, "PUT", link, {}, body)[0] == 404
        outside.close("link")
        assert outside.serve(person, "GET", link, {}, b"")[0] == 404

    def test_the_server_refuses_what_is_no_event(self):
        events = own.Events()
        place = own.ADDRESS + "calendars/own/"
        for name, body in (("a.ics", b"hello"), ("a.txt", b"BEGIN:VCALENDAR"), ("..%2Fa.ics", b"x"), ("a.ics", b"BEGIN:VCALENDAR\r\nBEGIN:VTODO\r\nUID:1\r\nEND:VTODO\r\nEND:VCALENDAR")):
            assert own.serve(events, "PUT", place + name, {}, body)[0] == 403
        bomb = b'<!DOCTYPE x [<!ENTITY a "b">]><d:propfind xmlns:d="DAV:"/>'
        assert own.serve(events, "PROPFIND", place, {}, bomb)[0] == 400
        assert not events.root.exists()

    def test_the_state_changes_with_the_events_and_unknown_questions_are_answered(self):
        events = own.Events()
        ask = b'<d:propfind xmlns:d="DAV:" xmlns:cs="http://calendarserver.org/ns/"><d:prop><cs:getctag/><d:quota/></d:prop></d:propfind>'

        def state() -> str:
            status, _headers, body = own.serve(events, "PROPFIND", own.ADDRESS + "calendars/own/", {"Depth": "0"}, ask)
            assert status == 207 and b"404 Not Found" in body
            return ET.fromstring(body).findtext(".//{http://calendarserver.org/ns/}getctag") or ""

        before = state()
        hub.Calendars().add_event(**LUNCH)
        assert before and state() not in ("", before)

    def test_basic_login_needs_the_right_name(self):
        password = outside.open_account()["password"]
        token = base64.b64encode(f"other:{password}".encode()).decode()
        assert outside.serve(calendars_dir().parent, "PROPFIND", "/caldav/", {"Authorization": f"Basic {token}"}, b"")[0] == 401

    def test_a_file_is_taken_over_as_it_is(self):
        rows = [
            "BEGIN:VCALENDAR", "VERSION:2.0", "METHOD:REQUEST",
            "BEGIN:VEVENT", "UID:call", "SUMMARY:Call", "ORGANIZER:mailto:boss@example.test", "ATTENDEE;CN=Me:mailto:me@example.test",
            "DTSTART;TZID=America/New_York:20260302T090000", "DURATION:PT45M", "RRULE:FREQ=WEEKLY;COUNT=3", "EXDATE;TZID=America/New_York:20260309T090000", "END:VEVENT",
            "BEGIN:VEVENT", "UID:call", "RECURRENCE-ID;TZID=America/New_York:20260316T090000", "SUMMARY:Call moved",
            "DTSTART;TZID=America/New_York:20260317T090000", "DTEND;TZID=America/New_York:20260317T093000", "END:VEVENT",
            "BEGIN:VEVENT", "SUMMARY:Fair", "DTSTART;VALUE=DATE:20260320", "DTEND;VALUE=DATE:20260322", "END:VEVENT",
            "END:VCALENDAR", "",
        ]
        text = "\r\n".join(rows)
        mine = hub.Calendars()
        for _again in range(2):
            assert mine.import_events(text) == {"imported": 2, "refused": 0}
        found = [(row["summary"], row["dtstart_local"][:16], row["dtend_local"][:16]) for row in mine.list_events(*SPAN, timezone="Europe/Berlin")]
        assert found == [
            ("Call", "2026-03-02T15:00", "2026-03-02T15:45"),
            ("Call moved", "2026-03-17T14:00", "2026-03-17T14:30"),
            ("Fair", "2026-03-20", "2026-03-22"),
        ]
        stored = b"".join(own.Events().all().values())
        assert b"example.test" not in stored and b"METHOD" not in stored

    def test_a_broken_file_changes_nothing(self):
        good = "BEGIN:VEVENT\nUID:a\nSUMMARY:A\nDTSTART:20260302T090000Z\nEND:VEVENT\n"
        bad = "BEGIN:VEVENT\nUID:b\nSUMMARY:B\nDTSTART:nonsense\nEND:VEVENT\n"
        with self.assertRaises(ValueError):
            hub.Calendars().import_events(f"BEGIN:VCALENDAR\n{good}{bad}END:VCALENDAR\n")
        assert own.Events().all() == {}


if __name__ == "__main__":
    unittest.main()
