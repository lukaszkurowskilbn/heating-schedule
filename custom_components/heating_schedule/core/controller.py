"""Regulator dwustanowy z histerezą + warunki szybkiego dogrzewania klimatyzatorem."""
from __future__ import annotations

HEAT = "heat"   # głowica otwarta na maksa
IDLE = "idle"   # głowica zamknięta, czekamy aż temperatura spadnie do t_min
SELF = "self"   # brak termometru: głowica reguluje sama na nastawie bloku


def decide(prev: str | None, temp: float | None, t_min: float, t_max: float) -> str:
    """Zwraca HEAT / IDLE / SELF.

    prev=None oznacza start bloku: grzejemy od razu do t_max.
    """
    if temp is None:
        return SELF
    if temp >= t_max:
        return IDLE
    if temp < t_min:
        return HEAT
    if prev == IDLE:
        return IDLE
    return HEAT


def in_window(minute_of_day: int, start_min: int, end_min: int) -> bool:
    """Czy minuta doby mieści się w oknie [start, end); okno może przechodzić przez północ."""
    if start_min < end_min:
        return start_min <= minute_of_day < end_min
    return minute_of_day >= start_min or minute_of_day < end_min


def ac_should_start(temp: float | None, t_max: float, delta: float) -> bool:
    return temp is not None and temp <= t_max - delta


def ac_should_stop(temp: float | None, t_min: float, elapsed_min: float, max_min: float) -> str | None:
    """Powód zatrzymania klimatyzatora albo None."""
    if temp is None:
        return "brak odczytu termometru"
    if temp >= t_min:
        return "osiągnięto dolną granicę zakresu"
    if elapsed_min >= max_min:
        return "limit czasu"
    return None
