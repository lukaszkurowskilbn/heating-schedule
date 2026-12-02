"""Reguły -> odcinki grzania dla strefy."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from .intervals import Interval, subtract
from .model import (
    PRIO_BASE,
    PRIO_DYNAMIC,
    PRIO_PREHEAT,
    SRC_BASE,
    SRC_KIDS,
    SRC_KIDS_NIGHT,
    SRC_PREHEAT,
    SRC_PRESENCE,
    Segment,
    parse_hhmm,
)
from .school import room_absences
from .shifts import KIND_DAY, KIND_SHORT, Shift, absences

SHIFT_NAMES = {"day": "Praca dzień", "short": "Praca krótki", "night": "Praca noc"}


@dataclass
class Context:
    """Dane zewnętrzne potrzebne regułom dynamicznym."""

    shifts: list[Shift] = field(default_factory=list)
    # jedna pozycja na dziecko: lista lekcji albo None, gdy brak danych
    kids_lessons: list[list[dict[str, Any]] | None] = field(default_factory=list)


def _midnight(day: date) -> datetime:
    return datetime(day.year, day.month, day.day)


def _at(day: date, minutes: int) -> datetime:
    return _midnight(day) + timedelta(minutes=minutes)


def _base(zone: dict[str, Any], day: date) -> list[Segment]:
    out: list[Segment] = []
    weekday = day.weekday()
    prev_weekday = (weekday - 1) % 7
    for block in zone["blocks"]:
        start, end = parse_hhmm(block["start"]), parse_hhmm(block["end"])
        spans: list[tuple[int, int]] = []
        if end > start:
            if weekday in block["days"]:
                spans.append((start, end))
        else:  # przez północ
            if weekday in block["days"]:
                spans.append((start, 1440))
            if prev_weekday in block["days"] and end > 0:
                spans.append((0, end))
        for s_min, e_min in spans:
            out.append(Segment(
                _at(day, s_min), _at(day, e_min), block["t_min"], block["t_max"],
                SRC_BASE, "Harmonogram", PRIO_BASE, block["id"],
                tuple(block.get("presence") or ()),
            ))
    return out


def _preheat(cfg: dict[str, Any], zone_id: str, day: date, ctx: Context) -> list[Segment]:
    rule = cfg["rules"]["preheat"]
    if not rule["enabled"] or zone_id not in rule["zones"]:
        return []
    start, end = _at(day, parse_hhmm(rule["start"])), _at(day, parse_hhmm(rule["end"]))
    for shift in ctx.shifts:
        if shift.kind in (KIND_DAY, KIND_SHORT) and shift.start.date() == day and shift.start > start:
            return [Segment(
                start, end, rule["t_min"], rule["t_max"], SRC_PREHEAT,
                f"Magda: {SHIFT_NAMES[shift.kind]}", PRIO_PREHEAT,
            )]
    return []


def _presence(cfg: dict[str, Any], zone_id: str, day: date, ctx: Context) -> list[Segment]:
    rule = cfg["rules"]["presence"]
    if not rule["enabled"] or rule["zone"] != zone_id or day.weekday() not in rule["days"]:
        return []
    window = (_at(day, parse_hhmm(rule["start"])), _at(day, parse_hhmm(rule["end"])))
    away = absences(ctx.shifts, cfg["rules"]["shifts"]["commute_min"])
    return [
        Segment(s, e, rule["t_min"], rule["t_max"], SRC_PRESENCE, "Magda w domu", PRIO_BASE)
        for s, e in subtract(window, away)
    ]


def _kids(cfg: dict[str, Any], zone_id: str, day: date, ctx: Context) -> list[Segment]:
    rule = cfg["rules"]["kids"]
    if not rule["enabled"] or rule["zone"] != zone_id:
        return []
    away = room_absences(ctx.kids_lessons, rule["commute_min"], rule["cancelled_day_away"])
    c_start, c_end = parse_hhmm(rule["comfort_start"]), parse_hhmm(rule["comfort_end"])
    parts: list[tuple[Interval, bool]] = [
        ((_at(day, 0), _at(day, c_start)), False),
        ((_at(day, c_start), _at(day, c_end)), True),
        ((_at(day, c_end), _at(day, 1440)), False),
    ]
    out: list[Segment] = []
    for window, comfort in parts:
        if window[0] >= window[1]:
            continue
        for s, e in subtract(window, away):
            if comfort:
                out.append(Segment(s, e, rule["t_min"], rule["t_max"], SRC_KIDS,
                                   "Chłopcy w domu", PRIO_DYNAMIC))
            else:
                out.append(Segment(s, e, rule["night_min"], rule["night_max"], SRC_KIDS_NIGHT,
                                   "Chłopcy: noc", PRIO_DYNAMIC))
    return out


def day_candidates(cfg: dict[str, Any], zone_id: str, day: date, ctx: Context) -> list[Segment]:
    """Wszystkie odcinki (mogą się nakładać) przycięte do doby `day`."""
    zone = cfg["zones"][zone_id]
    return (
        _base(zone, day)
        + _preheat(cfg, zone_id, day, ctx)
        + _presence(cfg, zone_id, day, ctx)
        + _kids(cfg, zone_id, day, ctx)
    )


def flatten(candidates: list[Segment]) -> list[Segment]:
    """Rozstrzyga nakładanie: wygrywa wyższy priorytet, potem wyższe t_max."""
    points = sorted({p for seg in candidates for p in (seg.start, seg.end)})
    out: list[Segment] = []
    for start, end in zip(points, points[1:]):
        live = [seg for seg in candidates if seg.start <= start and seg.end >= end]
        if not live:
            continue
        best = max(live, key=lambda seg: (seg.priority, seg.t_max, seg.t_min))
        if out and out[-1].end == start and out[-1].key == best.key:
            out[-1] = out[-1].clipped(out[-1].start, end)
        else:
            out.append(best.clipped(start, end))
    return out


def resolve(cfg: dict[str, Any], zone_id: str, first_day: date, days: int, ctx: Context) -> list[Segment]:
    """Rozstrzygnięte, nienakładające się odcinki dla `days` kolejnych dób."""
    candidates: list[Segment] = []
    for offset in range(days):
        candidates += day_candidates(cfg, zone_id, first_day + timedelta(days=offset), ctx)
    return flatten(candidates)


def segment_at(segments: list[Segment], now: datetime) -> Segment | None:
    for seg in segments:
        if seg.start <= now < seg.end:
            return seg
    return None


def next_boundary(segments: list[Segment], now: datetime) -> datetime | None:
    """Najbliższy początek lub koniec odcinka po `now`."""
    points = [p for seg in segments for p in (seg.start, seg.end) if p > now]
    return min(points) if points else None
