"""When repeated events take place."""
from __future__ import annotations

import unittest
from datetime import datetime, timezone

from agents_calendar import ics, recur


def _at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


def _event(*lines: str, start: str = "DTSTART;TZID=Europe/Berlin:20260302T090000", end: str = "DTEND;TZID=Europe/Berlin:20260302T100000") -> str:
    return "\r\n".join(["BEGIN:VEVENT", "UID:x", start, *([end] if end else []), "SUMMARY:S", *lines, "END:VEVENT"])


def _days(*events: str, start: str = "2026-01-01", end: str = "2027-12-31") -> list[str]:
    raw = "\r\n".join(["BEGIN:VCALENDAR", *events, "END:VCALENDAR"])
    return [row["dtstart_local"] for row in recur.occurrences(raw, _at(start), _at(end), "Europe/Berlin")]


class RecurTest(unittest.TestCase):
    def test_the_clock_time_stays_over_summer_time(self):
        rows = _days(_event("RRULE:FREQ=WEEKLY"), start="2026-03-22", end="2026-04-07")
        assert rows == ["2026-03-23T09:00:00+01:00", "2026-03-30T09:00:00+02:00", "2026-04-06T09:00:00+02:00"]

    def test_rules(self):
        for rule, wanted in {
            "FREQ=DAILY;INTERVAL=10;COUNT=3": ["03-02", "03-12", "03-22"],
            "FREQ=WEEKLY;BYDAY=MO,TH;UNTIL=20260309T080000Z": ["03-02", "03-05", "03-09"],
            "FREQ=WEEKLY;INTERVAL=2;BYDAY=SU,MO;WKST=SU;COUNT=3": ["03-02", "03-15", "03-16"],
            "FREQ=MONTHLY;BYDAY=-1FR;COUNT=2": ["03-27", "04-24"],
            "FREQ=MONTHLY;BYDAY=MO,TU,WE,TH,FR;BYSETPOS=-1;COUNT=2": ["03-31", "04-30"],
            "FREQ=MONTHLY;BYMONTHDAY=31;COUNT=3": ["03-31", "05-31", "07-31"],
            "FREQ=YEARLY;BYMONTH=5;BYDAY=2SU;COUNT=1": ["05-10"],
            "FREQ=YEARLY;UNTIL=20270302": ["03-02", "03-02"],
        }.items():
            with self.subTest(rule):
                assert [row[5:10] for row in _days(_event(f"RRULE:{rule}"))] == wanted

    def test_a_moved_and_a_cancelled_date(self):
        series = _event("RRULE:FREQ=WEEKLY;COUNT=4", "EXDATE;TZID=Europe/Berlin:20260309T090000")
        moved = _event("RECURRENCE-ID;TZID=Europe/Berlin:20260316T090000", start="DTSTART;TZID=Europe/Berlin:20260317T120000", end="DTEND;TZID=Europe/Berlin:20260317T130000")
        assert [row[5:16] for row in _days(series, moved)] == ["03-02T09:00", "03-23T09:00", "03-17T12:00"]

    def test_whole_days_and_lengths(self):
        raw = "BEGIN:VCALENDAR\r\n" + _event("RRULE:FREQ=MONTHLY", start="DTSTART;VALUE=DATE:20260305", end="DTEND;VALUE=DATE:20260307") + "\r\nEND:VCALENDAR"
        rows = recur.occurrences(raw, _at("2026-04-06"), _at("2026-04-07"), "Europe/Berlin")
        assert [(row["dtstart"], row["dtend"]) for row in rows] == [("2026-04-05", "2026-04-07")]
        long = ics.parse_vevent(_event("DURATION:PT1H30M", end=""), "Europe/Berlin")
        assert long["dtend_local"] == "2026-03-02T10:30:00+01:00"

    def test_an_alarm_of_the_event_is_not_the_event(self):
        event = _event("RRULE:FREQ=DAILY;COUNT=2", "BEGIN:VALARM", "TRIGGER:-PT5M", "DURATION:PT5M", "REPEAT:2", "END:VALARM")
        assert len(_days(event)) == 2

    def test_unknown_rules_show_the_first_date_and_cannot_be_made(self):
        assert len(_days(_event("RRULE:FREQ=HOURLY"))) == 1
        for bad in ("often", "FREQ=HOURLY", "FREQ=WEEKLY;BYDAY=XX", "FREQ=DAILY\r\nATTACH:x"):
            with self.assertRaises(ics.IcsError):
                recur.rule_of(bad)
        assert _days(_event("RRULE:FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=30")) == []


if __name__ == "__main__":
    unittest.main()
