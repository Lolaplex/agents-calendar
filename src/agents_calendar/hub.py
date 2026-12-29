"""One view on the own calendar and the connected one."""
from __future__ import annotations

from typing import Any

from . import own
from .client import CaldavClient, CaldavError
from .config import ConfigError, Settings, configured_timezone, has_account, load_settings
from .ics import IcsError


class Calendars:
    """The tools of ``CaldavClient`` over both. The own calendar is always
    there, so an account that does not answer never hides it."""

    def __init__(self) -> None:
        self.own = CaldavClient(Settings(url=own.ADDRESS, timezone=configured_timezone()), own.transport(own.Events()))
        self.other: CaldavClient | None = None
        self.trouble = ""
        if has_account():
            try:
                self.other = CaldavClient(load_settings())
            except ConfigError as exc:
                self.trouble = str(exc)

    def _is_own(self, calendar: str | None) -> bool:
        name = (calendar or "").strip()
        return name.lower() == own.NAME.lower() or name.startswith(own.ADDRESS)

    def _for(self, href: str) -> CaldavClient:
        if self._is_own(href):
            return self.own
        if self.other is None:
            raise ConfigError(self.trouble or "no such event: no other calendar is connected")
        return self.other

    def calendars(self) -> list[dict[str, Any]]:
        rows = self.own.calendars()
        if self.other is not None:
            try:
                rows += self.other.calendars()
            except CaldavError as exc:
                self.trouble = str(exc)
        return rows

    def list_events(self, start: str, end: str, calendar: str | None = None, timezone: str | None = None) -> Any:
        """The events in order. When the connected calendar does not answer:
        ``{"events": …, "unreachable": why}``, so nobody takes it for empty."""
        if calendar:
            return self._for(calendar).list_events(start, end, None if self._is_own(calendar) else calendar, timezone)
        events = [{**event, "calendar": own.NAME} for event in self.own.list_events(start, end, timezone=timezone)]
        if self.other is not None:
            try:
                events += self.other.list_events(start, end, timezone=timezone)
            except (CaldavError, IcsError) as exc:
                self.trouble = str(exc)
        events.sort(key=lambda row: str(row.get("dtstart") or ""))
        return {"events": events, "unreachable": self.trouble} if self.trouble else events

    def add_event(self, *, calendar: str | None = None, **fields: Any) -> dict[str, Any]:
        """Without a name: into the connected calendar, since that is the one a
        person already looks at, else into the own one."""
        if self._is_own(calendar) or (not calendar and (self.other is None or self.other.is_feed)):
            return {**self.own.add_event(**fields), "calendar": own.NAME}
        return self._for(calendar or "").add_event(calendar=calendar, **fields)

    def import_events(self, raw: str, calendar: str | None = None) -> dict[str, int]:
        if self._is_own(calendar) or (not calendar and (self.other is None or self.other.is_feed)):
            return self.own.import_events(raw)
        return self._for(calendar or "").import_events(raw, calendar)

    def get_event(self, href: str, timezone: str | None = None) -> dict[str, Any]:
        return self._for(href).get_event(href, timezone=timezone)

    def update_event(self, href: str, etag: str, **fields: Any) -> dict[str, Any]:
        return self._for(href).update_event(href, etag, **fields)

    def delete_event(self, href: str, etag: str) -> dict[str, str]:
        return self._for(href).delete_event(href, etag)
