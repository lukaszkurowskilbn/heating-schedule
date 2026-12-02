"""Obecność chłopców w domu na podstawie planu lekcji z Vultron."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from .intervals import Interval, intersect, merge

CANCELLED = {"ODWOL"}


def _span(lesson: dict[str, Any]) -> Interval | None:
    try:
        day = date.fromisoformat(str(lesson["d"]))
        start_s, end_s = str(lesson["g"]).split("-")
        sh, sm = (int(x) for x in start_s.split(":"))
        eh, em = (int(x) for x in end_s.split(":"))
    except (KeyError, ValueError, TypeError):
        return None
    midnight = datetime(day.year, day.month, day.day)
    start = midnight + timedelta(hours=sh, minutes=sm)
    end = midnight + timedelta(hours=eh, minutes=em)
    return (start, end) if end > start else None


def kid_absences(lessons: list[dict[str, Any]], commute_min: int) -> list[Interval]:
    """Jeden przedział na dzień: od pierwszej do ostatniej nieodwołanej lekcji + dojazd."""
    per_day: dict[date, Interval] = {}
    for lesson in lessons:
        if not isinstance(lesson, dict):
            continue
        if str(lesson.get("st", "")).strip().upper() in CANCELLED:
            continue
        span = _span(lesson)
        if span is None:
            continue
        day = span[0].date()
        if day in per_day:
            per_day[day] = (min(per_day[day][0], span[0]), max(per_day[day][1], span[1]))
        else:
            per_day[day] = span
    pad = timedelta(minutes=commute_min)
    return merge([(start - pad, end + pad) for start, end in per_day.values()])


def room_absences(
    kids_lessons: list[list[dict[str, Any]] | None], commute_min: int
) -> list[Interval]:
    """Pokój jest pusty tylko wtedy, gdy WSZYSCY chłopcy są w szkole.

    Brak danych dla któregoś dziecka (None) = zakładamy, że jest w domu.
    """
    if not kids_lessons or any(lessons is None for lessons in kids_lessons):
        return []
    result: list[Interval] | None = None
    for lessons in kids_lessons:
        current = kid_absences(lessons or [], commute_min)
        result = current if result is None else intersect(result, current)
    return result or []
