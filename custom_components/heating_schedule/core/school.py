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


def _widen(per_day: dict[date, Interval], span: Interval) -> None:
    day = span[0].date()
    if day in per_day:
        per_day[day] = (min(per_day[day][0], span[0]), max(per_day[day][1], span[1]))
    else:
        per_day[day] = span


def kid_absences(
    lessons: list[dict[str, Any]], commute_min: int, cancelled_day_away: bool = True
) -> list[Interval]:
    """Jeden przedział na dzień: od pierwszej do ostatniej lekcji + dojazd.

    Pojedyncze odwołane lekcje są pomijane (krótszy dzień w szkole).
    Dzień, w którym odwołane są WSZYSTKIE lekcje, to zwykle wyjście/wycieczka klasy:
    przy cancelled_day_away=True dziecko jest poza domem w godzinach planu.
    """
    held: dict[date, Interval] = {}
    cancelled: dict[date, Interval] = {}
    for lesson in lessons:
        if not isinstance(lesson, dict):
            continue
        span = _span(lesson)
        if span is None:
            continue
        if str(lesson.get("st", "")).strip().upper() in CANCELLED:
            _widen(cancelled, span)
        else:
            _widen(held, span)
    if cancelled_day_away:
        for day, span in cancelled.items():
            held.setdefault(day, span)
    pad = timedelta(minutes=commute_min)
    return merge([(start - pad, end + pad) for start, end in held.values()])


def room_absences(
    kids_lessons: list[list[dict[str, Any]] | None], commute_min: int,
    cancelled_day_away: bool = True,
) -> list[Interval]:
    """Pokój jest pusty tylko wtedy, gdy WSZYSCY chłopcy są w szkole.

    Brak danych dla któregoś dziecka (None) = zakładamy, że jest w domu.
    """
    if not kids_lessons or any(lessons is None for lessons in kids_lessons):
        return []
    result: list[Interval] | None = None
    for lessons in kids_lessons:
        current = kid_absences(lessons or [], commute_min, cancelled_day_away)
        result = current if result is None else intersect(result, current)
    return result or []
