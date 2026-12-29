"""When a repeated event takes place (RFC 5545, the parts calendar apps write)."""
from __future__ import annotations

import calendar as months
from datetime import date, datetime, timedelta, timezone as dt_timezone
from typing import Any, Iterator
from zoneinfo import ZoneInfo

from . import ics
from .tz import format_date, format_local, format_utc, localize_wall, resolve_timezone, try_zone

_UTC = dt_timezone.utc
_DAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")
_KNOWN = {"FREQ", "INTERVAL", "COUNT", "UNTIL", "BYDAY", "BYMONTHDAY", "BYMONTH", "BYSETPOS", "WKST"}
SIMPLE = {"daily": "FREQ=DAILY", "weekly": "FREQ=WEEKLY", "monthly": "FREQ=MONTHLY", "yearly": "FREQ=YEARLY"}
# A rule that never fits a date (30 February) must not run forever.
_MAX_PERIODS = 20_000


def rule_of(repeat: str) -> str:
    """A rule from a plain word or from RRULE text, checked."""
    raw = repeat.strip()
    text = SIMPLE.get(raw.lower(), raw.upper().removeprefix("RRULE:"))
    if text:
        parts = _parts(text)
        if parts is None:
            raise ics.IcsError(f"cannot repeat like this: {repeat!r}")
        try:
            next(_dates(parts, date(2024, 1, 1)), None)
        except (ValueError, KeyError) as exc:
            raise ics.IcsError(f"cannot repeat like this: {repeat!r}") from exc
    return text


def _parts(text: str) -> dict[str, str] | None:
    rows = [part.partition("=") for part in text.strip().upper().split(";") if part]
    parts = {name: value for name, _, value in rows}
    ok = parts.get("FREQ") in {"DAILY", "WEEKLY", "MONTHLY", "YEARLY"} and set(parts) <= _KNOWN and all(parts.values())
    return parts if ok else None


def _numbers(parts: dict[str, str], name: str) -> list[int]:
    return [int(n) for n in parts[name].split(",")] if name in parts else []


def _weekdays(parts: dict[str, str]) -> list[tuple[int, int]]:
    """``(which one, weekday)``, 0 for every one."""
    out = []
    for item in parts.get("BYDAY", "").split(","):
        if item:
            out.append((int(item[:-2] or 0), _DAYS.index(item[-2:])))
    return out


def _pick(days: list[date], wanted: list[tuple[int, int]]) -> set[date]:
    found: set[date] = set()
    for nth, weekday in wanted:
        same = [day for day in days if day.weekday() == weekday]
        if not nth:
            found.update(same)
        elif -len(same) <= nth <= len(same):
            found.add(same[nth - 1 if nth > 0 else nth])
    return found


def _month_days(year: int, month: int) -> list[date]:
    return [date(year, month, n + 1) for n in range(months.monthrange(year, month)[1])]


def _in_month(year: int, month: int, parts: dict[str, str], first: date) -> set[date]:
    days = _month_days(year, month)
    numbers, wanted = _numbers(parts, "BYMONTHDAY"), _weekdays(parts)
    if not numbers and not wanted:
        numbers = [first.day]
    found = set(days)
    if numbers:
        found &= {days[n - 1 if n > 0 else n] for n in numbers if n and -len(days) <= n <= len(days)}
    if wanted:
        found &= _pick(days, wanted)
    return found


def _dates(parts: dict[str, str], first: date) -> Iterator[date]:
    """Every date the rule names from ``first`` on, in order."""
    every = max(1, int(parts.get("INTERVAL", "1")))
    in_months, wanted, positions = _numbers(parts, "BYMONTH"), _weekdays(parts), _numbers(parts, "BYSETPOS")
    week_start = _DAYS.index(parts.get("WKST", "MO"))
    for period in range(_MAX_PERIODS):
        step = period * every
        if parts["FREQ"] == "DAILY":
            day = first + timedelta(days=step)
            numbers = _numbers(parts, "BYMONTHDAY")
            last = months.monthrange(day.year, day.month)[1]
            fits = (not wanted or any(day.weekday() == w for _, w in wanted)) and (
                not numbers or day.day in numbers or day.day - last - 1 in numbers)
            found = {day} if fits else set()
        elif parts["FREQ"] == "WEEKLY":
            start = first - timedelta(days=(first.weekday() - week_start) % 7) + timedelta(weeks=step)
            week = [start + timedelta(days=n) for n in range(7)]
            found = {day for day in week if (any(day.weekday() == w for _, w in wanted) if wanted else day.weekday() == first.weekday())}
        elif parts["FREQ"] == "MONTHLY":
            number = first.year * 12 + first.month - 1 + step
            found = _in_month(number // 12, number % 12 + 1, parts, first)
        else:
            year = first.year + step
            if wanted and not in_months and "BYMONTHDAY" not in parts:
                found = _pick([day for month in range(1, 13) for day in _month_days(year, month)], wanted)
            else:
                found = set().union(*(_in_month(year, month, parts, first) for month in in_months or [first.month]))
        if in_months:
            found = {day for day in found if day.month in in_months}
        days = sorted(found)
        if positions:
            days = sorted({days[n - 1 if n > 0 else n] for n in positions if n and -len(days) <= n <= len(days)})
        yield from (day for day in days if day >= first)


def _starts(rule: str, first: datetime, zone: ZoneInfo, until_day: date) -> Iterator[datetime]:
    """Starts on the clock of the event, so 9:00 stays 9:00 all year."""
    parts = _parts(rule)
    if parts is None:
        yield first
        return
    count = int(parts["COUNT"]) if "COUNT" in parts else None
    limit = parts.get("UNTIL", "")
    seen = 0
    try:
        for day in _dates(parts, first.date()):
            start = datetime.combine(day, first.time())
            if day > until_day or (count is not None and seen >= count):
                return
            if len(limit) == 8 and day.strftime("%Y%m%d") > limit:
                return
            if len(limit) > 8:
                moment = localize_wall(start, zone, strict=False).astimezone(_UTC) if limit.endswith("Z") else start
                if moment.strftime("%Y%m%dT%H%M%S") > limit.rstrip("Z"):
                    return
            seen += 1
            yield start
    except (OverflowError, ValueError):
        return


def _moments(lines: list[tuple[dict[str, str], str]], zone: ZoneInfo) -> set[str]:
    """Instants of EXDATE, RDATE and RECURRENCE-ID, or dates for whole days."""
    out = set()
    for params, value in lines:
        for item in value.split(","):
            raw = item.strip().partition("/")[0]
            if len(raw) == 8:
                out.add(format_date(datetime.strptime(raw, "%Y%m%d").date()))
            elif raw:
                here = try_zone(params.get("TZID", "")) or zone
                wall = datetime.strptime(raw.rstrip("Z"), "%Y%m%dT%H%M%S")
                moment = wall.replace(tzinfo=_UTC) if raw.endswith("Z") else localize_wall(wall, here, strict=False)
                out.add(format_utc(moment.astimezone(_UTC)))
    return out


def _bounds(event: dict[str, Any], display: ZoneInfo) -> tuple[datetime, datetime]:
    begin = ics.parse_iso(event["dtstart"], display)
    end = ics.parse_iso(event["dtend"], display) if event["dtend"] else begin
    if event["all_day"] and end <= begin:
        end = begin + timedelta(days=1)
    return begin, end


def overlaps(event: dict[str, Any], start: datetime, end: datetime, tz: str | None = None) -> bool:
    if not event["dtstart"]:
        return False
    first, last = _bounds(event, resolve_timezone(tz))
    return first < end and (last > start or first >= start)


def occurrences(raw: str, start: datetime, end: datetime, tz: str | None = None) -> list[dict[str, Any]]:
    """The events of one calendar object, repeated ones once per date between
    ``start`` and ``end``. Single events come back whatever their date is."""
    display = resolve_timezone(tz)
    blocks = [(ics.parse_vevent(block, tz), ics.event_fields(block)) for block in ics.event_blocks(raw)]
    moved: dict[str, set[str]] = {}
    for event, fields in blocks:
        if "RECURRENCE-ID" in fields:
            moved.setdefault(event["uid"], set()).update(_moments(fields["RECURRENCE-ID"], display))
    out = []
    for event, fields in blocks:
        rule = fields.get("RRULE")
        extra = fields.get("RDATE", [])
        if "RECURRENCE-ID" in fields or not (rule or extra) or not event["dtstart"]:
            if "RECURRENCE-ID" in fields:
                event["repeats"] = True
                if not overlaps(event, start, end, tz):
                    continue
            out.append(event)
            continue
        params, value = fields["DTSTART"][0]
        zone = try_zone(params.get("TZID", "")) or (ZoneInfo("UTC") if value.strip().endswith("Z") else display)
        begin, finish = _bounds(event, display)
        length = finish - begin
        whole = event["all_day"]
        days = (date.fromisoformat(event["dtend"]) - date.fromisoformat(event["dtstart"])).days if whole and event["dtend"] else 1
        first = datetime.fromisoformat(event["dtstart"]) if whole else begin.astimezone(zone).replace(tzinfo=None)
        skip = moved.get(event["uid"], set()) | _moments(fields.get("EXDATE", []), zone)
        last_day = (end.astimezone(zone) + timedelta(days=1)).date()
        starts = list(_starts(rule[0][1], first, zone, last_day)) if rule else [first]
        for moment in _moments(extra, zone):
            starts.append(datetime.fromisoformat(moment) if whole else ics.parse_iso(moment).astimezone(zone).replace(tzinfo=None))
        for wall in sorted(set(starts)):
            one = {**event, "repeats": True}
            if whole:
                one["dtstart"] = one["dtstart_local"] = format_date(wall.date())
                one["dtend"] = one["dtend_local"] = format_date(wall.date() + timedelta(days=max(1, days)))
            else:
                here = localize_wall(wall, zone, strict=False).astimezone(_UTC)
                one["dtstart"], one["dtstart_local"] = format_utc(here), format_local(here, display)
                if event["dtend"]:
                    one["dtend"], one["dtend_local"] = format_utc(here + length), format_local(here + length, display)
            if one["dtstart"] not in skip and overlaps(one, start, end, tz):
                out.append(one)
    return out
