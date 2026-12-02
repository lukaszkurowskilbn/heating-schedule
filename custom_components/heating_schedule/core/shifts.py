"""Zmiany Magdy z kalendarza ("Praca dzień", "Praca krótki", "Praca noc")."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo
from typing import Any

from .intervals import Interval
from .model import parse_hhmm

KIND_DAY = "day"
KIND_SHORT = "short"
KIND_NIGHT = "night"


@dataclass(frozen=True)
class Shift:
    kind: str
    start: datetime
    end: datetime


def classify(summary: str | None, rules: dict[str, Any]) -> str | None:
    """Rozpoznaje typ zmiany po nazwie wpisu (bez rozróżniania wielkości liter)."""
    text = (summary or "").casefold()
    for kind, key in (
        (KIND_SHORT, "keywords_short"),
        (KIND_NIGHT, "keywords_night"),
        (KIND_DAY, "keywords_day"),
    ):
        if any(word and word in text for word in rules[key]):
            return kind
    return None


def _default_times(kind: str, day: date, rules: dict[str, Any]) -> Interval:
    start_min = parse_hhmm(rules[f"{kind}_start"])
    end_min = parse_hhmm(rules[f"{kind}_end"])
    midnight = datetime(day.year, day.month, day.day)
    start = midnight + timedelta(minutes=start_min)
    end = midnight + timedelta(minutes=end_min)
    if end <= start:
        end += timedelta(days=1)
    return start, end


def _local(value: str, tz: tzinfo | None) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is not None:
        if tz is not None:
            parsed = parsed.astimezone(tz)
        parsed = parsed.replace(tzinfo=None)
    return parsed


def parse_shifts(
    events: list[dict[str, Any]], rules: dict[str, Any], tz: tzinfo | None = None
) -> list[Shift]:
    """Wpisy kalendarza -> lista zmian w czasie lokalnym (naiwnym).

    Wpis całodniowy dostaje domyślne godziny dla swojego typu, tak samo wpis
    z godzinami krótszy niż `short_entry_hours`. Dłuższy wpis jest brany dosłownie.
    """
    shifts: list[Shift] = []
    for event in events:
        kind = classify(event.get("summary"), rules)
        if kind is None:
            continue
        start_raw, end_raw = str(event.get("start", "")), str(event.get("end", ""))
        try:
            if len(start_raw) == 10:  # całodniowy: YYYY-MM-DD
                first = date.fromisoformat(start_raw)
                last = date.fromisoformat(end_raw) if len(end_raw) == 10 else first + timedelta(days=1)
                day = first
                while day < last or day == first:
                    shifts.append(Shift(kind, *_default_times(kind, day, rules)))
                    day += timedelta(days=1)
                    if day >= last:
                        break
            else:
                start, end = _local(start_raw, tz), _local(end_raw, tz)
                if end <= start:
                    continue
                if (end - start) < timedelta(hours=rules.get("short_entry_hours", 0)):
                    # wpis "na szybko" z domyślną długością: liczy się dzień, nie godziny
                    shifts.append(Shift(kind, *_default_times(kind, start.date(), rules)))
                else:
                    shifts.append(Shift(kind, start, end))
        except ValueError:
            continue
    return sorted(set(shifts), key=lambda s: s.start)


def absences(shifts: list[Shift], commute_min: int) -> list[Interval]:
    """Kiedy Magdy nie ma w domu: zmiana + dojazd w obie strony."""
    pad = timedelta(minutes=commute_min)
    return [(s.start - pad, s.end + pad) for s in shifts]
