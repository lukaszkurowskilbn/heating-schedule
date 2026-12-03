"""Silnik: co minutę wylicza cel każdej strefy i steruje głowicami / klimatyzatorami."""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.components import persistent_notification
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import CoreState, Event, HomeAssistant, State, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    BOOT_GRACE_SECONDS,
    CALENDAR_REFRESH_SECONDS,
    CALENDAR_RETRY_SECONDS,
    COMMAND_SETTLE_SECONDS,
    DOMAIN,
    MANUAL_GUARD_SECONDS,
    RETRY_BACKOFF_SECONDS,
    STORAGE_CONFIG,
    STORAGE_RUNTIME,
    STORAGE_VERSION,
    TICK_SECONDS,
    TIMELINE_DAYS,
)
from .core import controller
from .core.model import (
    METHOD_AC,
    METHOD_BOTH,
    SRC_LIGHT,
    SRC_MANUAL,
    default_config,
    fmt_hhmm,
    normalize_config,
    parse_hhmm,
)
from .core.resolver import Context, next_boundary, resolve, segment_at
from .core.shifts import Shift, parse_shifts

_LOGGER = logging.getLogger(__name__)

BAD_STATES = (STATE_UNAVAILABLE, STATE_UNKNOWN, None, "")
MODE_OFF = "off"
Desired = tuple  # ("off",) albo ("heat", temperatura)


@dataclass
class Target:
    t_min: float
    t_max: float
    source: str
    label: str
    until: datetime | None = None
    scheduled: bool = False  # True = blok z harmonogramu/reguły (może uruchomić klimatyzator)


@dataclass
class ZoneRuntime:
    mode: str | None = None            # ostatnia decyzja: heat / idle / self / off
    cur_tmax: float | None = None
    last_switch: datetime | None = None
    prev_target: Target | None = None  # ostatni cel z harmonogramu (dla reguły światła)
    light_ext: dict[str, Any] | None = None
    manual: dict[str, Any] | None = None   # {"kind": "heat"|"off", "until": datetime}
    ac: dict[str, Any] | None = None       # {"since": datetime, "dry": bool}
    night: dict[str, Any] | None = None    # tryb cichy przy grzaniu klimatyzatorem: co przywrócić rano
    desired: dict[str, Desired] = field(default_factory=dict)
    cmd_time: dict[str, datetime] = field(default_factory=dict)
    retries: dict[str, int] = field(default_factory=dict)
    status: dict[str, Any] = field(default_factory=dict)


def _is_on(state: State | None) -> bool:
    return state is not None and state.state not in BAD_STATES and state.state != "off"


def _setpoint(state: State | None) -> float | None:
    if state is None:
        return None
    try:
        return float(state.attributes.get("temperature"))
    except (TypeError, ValueError):
        return None


def trv_matches(state: State | None, desired: Desired) -> bool:
    """Czy głowica jest w stanie, który jej zadaliśmy."""
    if state is None or state.state in BAD_STATES:
        return False
    if desired[0] == "off":
        return state.state == "off"
    if state.state == "off" or _setpoint(state) != float(desired[1]):
        return False
    presets = state.attributes.get("preset_modes") or []
    return "manual" not in presets or state.attributes.get("preset_mode") == "manual"


AC_FOREIGN_MODES = ("cool", "dry", "fan_only", "auto", "heat_cool")


def ac_matches(state: State | None, desired: Desired) -> bool:
    """Czy klimatyzator jest w stanie, który mu zadaliśmy (grzanie z nastawą albo off)."""
    if state is None or state.state in BAD_STATES:
        return False
    if desired[0] == "off":
        return state.state == "off"
    return state.state == "heat" and _setpoint(state) == float(desired[1])


class HeatingEngine:
    """Jedna instancja na Home Assistant."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.config: dict[str, Any] = default_config()
        self._store: Store = Store(hass, STORAGE_VERSION, STORAGE_CONFIG)
        self._rt_store: Store = Store(hass, STORAGE_VERSION, STORAGE_RUNTIME)
        self._zones: dict[str, ZoneRuntime] = {}
        self._shifts: list[Shift] = []
        self._calendar_ok: bool | None = None
        self._calendar_at: datetime | None = None
        self._unsubs: list[Callable[[], None]] = []
        self._state_unsub: Callable[[], None] | None = None
        self._listeners: list[Callable[[], None]] = []
        self._lock = asyncio.Lock()
        self._again = False
        self._notified: set[str] = set()
        self.last_tick: datetime | None = None
        # po starcie HA encje z chmury (Tuya, kalendarz) pojawiają się z opóźnieniem
        self._grace_until: datetime | None = None
        self._away_since: dict[tuple[str, ...], datetime] = {}

    # ------------------------------------------------------------------ lifecycle
    async def async_start(self) -> None:
        stored = await self._store.async_load()
        if stored:
            try:
                self.config = normalize_config(stored)
            except ValueError as err:
                _LOGGER.error("Zapisana konfiguracja jest błędna (%s) - używam domyślnej", err)
                self.config = normalize_config(default_config())
        else:
            self.config = normalize_config(default_config())
            await self._store.async_save(self.config)
        await self._load_runtime()
        self._subscribe_states()
        self._unsubs.append(async_track_time_interval(
            self.hass, self._handle_interval, timedelta(seconds=TICK_SECONDS)))
        if self.hass.state is not CoreState.running:
            self._grace_until = self._now() + timedelta(seconds=BOOT_GRACE_SECONDS)
        self._unsubs.append(async_at_started(self.hass, self._handle_started))

    async def _handle_started(self, _hass: HomeAssistant) -> None:
        """Pierwsze przeliczenie dopiero, gdy HA załadował pozostałe integracje."""
        if self._grace_until is not None:
            self._grace_until = self._now() + timedelta(seconds=BOOT_GRACE_SECONDS)
        await self._refresh_calendar()
        await self.async_tick()

    async def async_stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self._state_unsub:
            self._state_unsub()
            self._state_unsub = None
        self._save_runtime()

    def async_add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    # ------------------------------------------------------------------ public API
    @property
    def zone_ids(self) -> list[str]:
        return list(self.config["zones"])

    def zone_status(self, zone_id: str) -> dict[str, Any]:
        runtime = self._zones.get(zone_id)
        return dict(runtime.status) if runtime else {}

    def status(self) -> dict[str, Any]:
        return {
            "dry_run": self.config["dry_run"],
            "last_tick": self.last_tick.isoformat(timespec="seconds") if self.last_tick else None,
            "calendar_ok": self._calendar_ok,
            "shifts": [
                {"kind": s.kind, "start": s.start.isoformat(timespec="minutes"),
                 "end": s.end.isoformat(timespec="minutes")}
                for s in self._shifts
            ],
            "zones": {zid: self.zone_status(zid) for zid in self.zone_ids},
        }

    async def async_set_config(self, raw: dict[str, Any]) -> dict[str, Any]:
        """Waliduje, zapisuje i od razu stosuje nową konfigurację."""
        new = normalize_config(raw)
        going_live = self.config["dry_run"] and not new["dry_run"]
        calendar_changed = new["rules"]["shifts"] != self.config["rules"]["shifts"]
        zones_changed = list(new["zones"]) != list(self.config["zones"])
        self.config = new
        await self._store.async_save(new)
        for zone_id in list(self._zones):
            if zone_id not in new["zones"]:
                del self._zones[zone_id]
        if going_live:
            # symulowane stany z trybu testowego nie mogą blokować prawdziwych komend
            for runtime in self._zones.values():
                if runtime.ac and runtime.ac["dry"]:
                    runtime.ac = None
                runtime.mode, runtime.cur_tmax = None, None
            self._save_runtime()
        self._subscribe_states()
        if calendar_changed:
            await self._refresh_calendar()
        await self.async_tick()
        if zones_changed:
            for entry in self.hass.config_entries.async_entries(DOMAIN):
                self.hass.config_entries.async_schedule_reload(entry.entry_id)
        return new

    def timeline(self, days: int = TIMELINE_DAYS) -> dict[str, Any]:
        now = self._now()
        ctx = self._context()
        return {
            "start": now.date().isoformat(),
            "days": days,
            "zones": {
                zid: [seg.as_dict() for seg in resolve(self.config, zid, now.date(), days, ctx)]
                for zid in self.zone_ids
            },
        }

    async def async_override(self, zone_id: str, kind: str, hours: float | None = None) -> None:
        """Ręczne wymuszenie z panelu: heat / off / clear."""
        if zone_id not in self.config["zones"]:
            raise ValueError(f"nieznana strefa: {zone_id}")
        runtime = self._runtime(zone_id)
        if kind == "clear":
            runtime.manual = None
        elif kind in ("heat", "off"):
            now = self._now()
            limit = hours if hours else self.config["control"]["manual_max_hours"]
            runtime.manual = {"kind": kind, "until": self._manual_until(zone_id, now, limit)}
        else:
            raise ValueError(f"nieznany tryb: {kind}")
        self._save_runtime()
        await self.async_tick()

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _now() -> datetime:
        return dt_util.now().replace(tzinfo=None, microsecond=0)

    def _runtime(self, zone_id: str) -> ZoneRuntime:
        return self._zones.setdefault(zone_id, ZoneRuntime())

    def _context(self) -> Context:
        kids_lessons: list[list[dict[str, Any]] | None] = []
        for kid in self.config["rules"]["kids"]["kids"]:
            lessons: list[dict[str, Any]] = []
            have_data = False
            for entity_id in kid["sensors"]:
                state = self.hass.states.get(entity_id)
                if state is None or state.state in BAD_STATES:
                    continue
                raw = state.attributes.get("lekcje")
                if isinstance(raw, list):
                    have_data = True
                    lessons.extend(raw)
            kids_lessons.append(lessons if have_data else None)
        return Context(shifts=self._shifts, kids_lessons=kids_lessons)

    def _manual_until(self, zone_id: str, now: datetime, hours: float) -> datetime:
        segments = resolve(self.config, zone_id, now.date() - timedelta(days=1), 3, self._context())
        limit = now + timedelta(hours=hours)
        boundary = next_boundary(segments, now)
        return min(boundary, limit) if boundary else limit

    def _read_temp(self, zone: dict[str, Any]) -> tuple[float | None, str | None]:
        stale = timedelta(minutes=self.config["control"]["sensor_stale_min"])
        now = dt_util.utcnow()
        for entity_id in zone["sensors"]:
            state = self.hass.states.get(entity_id)
            if state is None or state.state in BAD_STATES:
                continue
            try:
                value = float(state.state)
            except ValueError:
                continue
            seen = getattr(state, "last_reported", None) or state.last_updated
            if now - seen > stale:
                continue
            return value, entity_id
        return None, None

    def _presence_ok(self, entities: tuple[str, ...], now: datetime) -> bool:
        """Czy ktoś z listy jest w domu. Brak danych = zakładamy, że jest (grzejemy)."""
        known = [state for entity_id in entities
                 if (state := self.hass.states.get(entity_id)) is not None
                 and state.state not in BAD_STATES]
        if not known or any(state.state in ("home", "on") for state in known):
            self._away_since.pop(entities, None)
            return True
        since = self._away_since.setdefault(entities, now)
        return (now - since).total_seconds() < self.config["control"]["away_delay_min"] * 60

    def _lights_on(self, zone: dict[str, Any]) -> bool:
        return any(
            (state := self.hass.states.get(entity_id)) is not None and state.state == "on"
            for entity_id in zone["light_entities"]
        )

    def _notify(self, key: str, title: str, message: str) -> None:
        if key in self._notified:
            return
        self._notified.add(key)
        _LOGGER.warning("%s: %s", title, message)
        persistent_notification.async_create(
            self.hass, message, title=f"Ogrzewanie: {title}", notification_id=f"{DOMAIN}_{key}")

    def _clear_notify(self, key: str) -> None:
        if key in self._notified:
            self._notified.discard(key)
            persistent_notification.async_dismiss(self.hass, f"{DOMAIN}_{key}")

    # ------------------------------------------------------------------ persistence
    async def _load_runtime(self) -> None:
        data = await self._rt_store.async_load() or {}
        for zone_id, saved in (data.get("zones") or {}).items():
            if zone_id not in self.config["zones"]:
                continue
            runtime = self._runtime(zone_id)
            try:
                if saved.get("manual"):
                    runtime.manual = {
                        "kind": saved["manual"]["kind"],
                        "until": datetime.fromisoformat(saved["manual"]["until"]),
                    }
                if saved.get("ac"):
                    runtime.ac = {
                        "since": datetime.fromisoformat(saved["ac"]["since"]),
                        "dry": bool(saved["ac"].get("dry")),
                        "quiet": bool(saved["ac"].get("quiet")),
                        "prev_fan": saved["ac"].get("prev_fan"),
                        "prev_display": saved["ac"].get("prev_display"),
                    }
                if isinstance(saved.get("night"), dict):
                    runtime.night = saved["night"]
            except (KeyError, ValueError, TypeError):
                _LOGGER.warning("Pomijam uszkodzony stan strefy %s", zone_id)

    def _save_runtime(self) -> None:
        zones: dict[str, Any] = {}
        for zone_id, runtime in self._zones.items():
            item: dict[str, Any] = {}
            if runtime.manual:
                item["manual"] = {"kind": runtime.manual["kind"],
                                  "until": runtime.manual["until"].isoformat()}
            if runtime.ac:
                item["ac"] = {**runtime.ac, "since": runtime.ac["since"].isoformat()}
            if runtime.night is not None:
                item["night"] = runtime.night
            if item:
                zones[zone_id] = item
        self._rt_store.async_delay_save(lambda: {"zones": zones}, 2)

    # ------------------------------------------------------------------ subscriptions
    def _subscribe_states(self) -> None:
        if self._state_unsub:
            self._state_unsub()
        entities: set[str] = set()
        for zone in self.config["zones"].values():
            entities.update(zone["trvs"])
            entities.update(zone["sensors"])
            entities.update(zone["light_entities"])
            if zone["ac"]:
                entities.add(zone["ac"])
            for block in zone["blocks"]:
                entities.update(block.get("presence") or [])
        for kid in self.config["rules"]["kids"]["kids"]:
            entities.update(kid["sensors"])
        self._state_unsub = async_track_state_change_event(
            self.hass, sorted(entities), self._handle_state_event)

    @callback
    def _handle_state_event(self, event: Event) -> None:
        entity_id: str = event.data["entity_id"]
        self._detect_manual(entity_id, event.data.get("old_state"), event.data.get("new_state"))
        self.async_request_tick()

    @callback
    def _detect_manual(self, entity_id: str, old: State | None, new: State | None) -> None:
        """Zmiana na głowicy, której nie zleciliśmy = ręczne sterowanie."""
        if self.config["dry_run"] or old is None or new is None:
            return
        if old.state in BAD_STATES or new.state in BAD_STATES:
            return
        now = self._now()
        for zone_id, zone in self.config["zones"].items():
            is_ac = entity_id == zone["ac"] and zone["method"] in (METHOD_AC, METHOD_BOTH)
            if (entity_id not in zone["trvs"] and not is_ac) or not zone["enabled"]:
                continue
            if is_ac and new.state not in ("heat", "off"):
                return  # chłodzenie, osuszanie itp. to nie jest sterowanie ogrzewaniem
            runtime = self._runtime(zone_id)
            desired = runtime.desired.get(entity_id)
            if desired is None or (ac_matches if is_ac else trv_matches)(new, desired):
                return
            sent = runtime.cmd_time.get(entity_id)
            if sent and (now - sent).total_seconds() < MANUAL_GUARD_SECONDS:
                return
            if _is_on(old) == _is_on(new) and _setpoint(old) == _setpoint(new):
                return
            kind = "heat" if _is_on(new) else "off"
            until = self._manual_until(zone_id, now, self.config["control"]["manual_max_hours"])
            runtime.manual = {"kind": kind, "until": until}
            _LOGGER.info("Strefa %s: wykryto ręczne %s na %s, obowiązuje do %s",
                         zone_id, kind, entity_id, until)
            self._save_runtime()
            return

    @callback
    def _handle_interval(self, _now: datetime) -> None:
        self.async_request_tick()

    @callback
    def async_request_tick(self) -> None:
        if self.hass.state is not CoreState.running:
            return
        if self._lock.locked():
            self._again = True
            return
        self.hass.async_create_task(self.async_tick(), name=f"{DOMAIN}_tick")

    # ------------------------------------------------------------------ calendar
    async def _refresh_calendar(self) -> None:
        rules = self.config["rules"]["shifts"]
        calendar = rules.get("calendar")
        self._calendar_at = self._now()
        if not calendar:
            self._shifts, self._calendar_ok = [], None
            return
        start = dt_util.start_of_local_day() - timedelta(days=2)
        try:
            response = await self.hass.services.async_call(
                "calendar", "get_events",
                {"entity_id": calendar, "start_date_time": start.isoformat(),
                 "end_date_time": (start + timedelta(days=TIMELINE_DAYS + 5)).isoformat()},
                blocking=True, return_response=True)
            events = (response or {}).get(calendar, {}).get("events", [])
        except Exception as err:  # noqa: BLE001 - kalendarz w chmurze, każdy błąd = zostaw stare dane
            _LOGGER.warning("Nie udało się pobrać kalendarza %s: %s", calendar, err)
            first_failure = self._calendar_ok is not False
            self._calendar_ok = False
            if first_failure and self._grace_until is not None and self._now() < self._grace_until:
                return  # tuż po starcie HA kalendarz bywa jeszcze niezaładowany: ponowimy za minutę
            self._notify("calendar", "kalendarz zmian",
                         f"Nie mogę pobrać wpisów z `{calendar}`. Używam ostatnich znanych zmian.")
            return
        self._shifts = parse_shifts(events, rules, dt_util.get_default_time_zone())
        self._calendar_ok = True
        self._clear_notify("calendar")

    # ------------------------------------------------------------------ main loop
    async def async_tick(self) -> None:
        async with self._lock:
            while True:
                self._again = False
                try:
                    await self._tick()
                except Exception:  # noqa: BLE001 - pętla sterowania nie może umrzeć
                    _LOGGER.exception("Błąd w pętli sterowania ogrzewaniem")
                if not self._again:
                    break
        for listener in list(self._listeners):
            listener()

    async def _tick(self) -> None:
        now = self._now()
        refresh = CALENDAR_RETRY_SECONDS if self._calendar_ok is False else CALENDAR_REFRESH_SECONDS
        if self._calendar_at is None or (now - self._calendar_at).total_seconds() >= refresh:
            await self._refresh_calendar()
        ctx = self._context()
        for zone_id, zone in self.config["zones"].items():
            await self._tick_zone(zone_id, zone, now, ctx)
        self.last_tick = now

    def _target(self, zone_id: str, zone: dict[str, Any], runtime: ZoneRuntime,
                now: datetime, ctx: Context) -> tuple[Target | None, str]:
        """Zwraca (cel, opis powodu)."""
        segments = resolve(self.config, zone_id, now.date() - timedelta(days=1), 3, ctx)
        segment = segment_at(segments, now)
        paused = False
        if segment is not None and segment.presence and not self._presence_ok(segment.presence, now):
            segment, paused = None, True

        if runtime.manual and now >= runtime.manual["until"]:
            runtime.manual = None
            self._save_runtime()

        # --- przedłużenie światłem ---
        lights = self._lights_on(zone)
        if segment is not None:
            runtime.light_ext = None
        else:
            if (runtime.light_ext is None and runtime.prev_target is not None and lights):
                cap = datetime.combine(now.date(), datetime.min.time()) + timedelta(
                    minutes=parse_hhmm(zone["light_until"]))
                if cap <= now:
                    cap += timedelta(days=1)
                runtime.light_ext = {"t_min": runtime.prev_target.t_min,
                                     "t_max": runtime.prev_target.t_max, "until": cap}
            if runtime.light_ext and (not lights or now >= runtime.light_ext["until"]):
                runtime.light_ext = None

        scheduled: Target | None = None
        if segment is not None:
            scheduled = Target(segment.t_min, segment.t_max, segment.source, segment.label,
                               segment.end, scheduled=True)
        runtime.prev_target = scheduled

        if runtime.manual:
            until = runtime.manual["until"]
            if runtime.manual["kind"] == "off":
                return None, f"Ręcznie wyłączone do {until:%H:%M}"
            return (Target(zone["manual_min"], zone["manual_max"], SRC_MANUAL, "Ręczne", until),
                    f"Ręczne grzanie do {until:%H:%M}")
        if scheduled is not None:
            return scheduled, f"{scheduled.label} do {fmt_hhmm(segment.end.hour * 60 + segment.end.minute)}"
        if runtime.light_ext:
            ext = runtime.light_ext
            return (Target(ext["t_min"], ext["t_max"], SRC_LIGHT, "Światło zapalone", ext["until"]),
                    f"Światło zapalone (najdalej do {ext['until']:%H:%M})")
        if paused:
            return None, "Blok wstrzymany: nikogo nie ma w domu"
        return None, "Poza harmonogramem"

    async def _tick_zone(self, zone_id: str, zone: dict[str, Any], now: datetime, ctx: Context) -> None:
        runtime = self._runtime(zone_id)
        control = self.config["control"]
        dry = self.config["dry_run"]
        temp, sensor_used = self._read_temp(zone)

        if not zone["enabled"]:
            if runtime.ac:
                await self._ac_stop(zone_id, zone, runtime, "strefa wyłączona")
            runtime.mode, runtime.cur_tmax, runtime.prev_target = None, None, None
            runtime.desired.clear()
            runtime.status = {"enabled": False, "temp": temp, "sensor": sensor_used,
                              "mode": MODE_OFF, "reason": "Automatyka strefy wyłączona",
                              "target": None, "trvs": {}, "ac": None, "manual": None}
            return

        target, reason = self._target(zone_id, zone, runtime, now, ctx)

        kids_rule = self.config["rules"]["kids"]
        plan_missing = (kids_rule["enabled"] and kids_rule["zone"] == zone_id
                        and any(lessons is None for lessons in ctx.kids_lessons))
        if (temp is None or plan_missing) and self._grace_until is not None and now < self._grace_until:
            # świeży start HA: termometr / plan lekcji jeszcze się nie zgłosił, nie ruszamy głowic
            waiting = "termometr" if temp is None else "plan lekcji"
            runtime.status = {"enabled": True, "temp": temp, "sensor": sensor_used,
                              "mode": runtime.mode or MODE_OFF,
                              "reason": f"Start Home Assistant: czekam na {waiting}",
                              "target": None, "trvs": {}, "ac": None, "manual": None}
            return

        # --- decyzja regulatora ---
        block_start = False
        if target is None:
            new_mode = MODE_OFF
        else:
            block_start = (runtime.mode in (None, MODE_OFF)
                           or runtime.cur_tmax is None or target.t_max > runtime.cur_tmax)
            prev = None if block_start else runtime.mode
            new_mode = controller.decide(prev, temp, target.t_min, target.t_max)
            flip = {runtime.mode, new_mode} == {controller.HEAT, controller.IDLE}
            if (flip and not block_start and runtime.last_switch is not None
                    and (now - runtime.last_switch).total_seconds() < control["min_switch_min"] * 60):
                new_mode = runtime.mode
        if new_mode != runtime.mode:
            _LOGGER.info("Strefa %s: %s -> %s (%.1f°C, %s)%s", zone_id, runtime.mode, new_mode,
                         temp if temp is not None else float("nan"), reason,
                         " [TRYB TESTOWY]" if dry else "")
            runtime.mode, runtime.last_switch = new_mode, now
        runtime.cur_tmax = target.t_max if target else None

        if target is not None and temp is None:
            self._notify(f"sensor_{zone_id}", f"brak termometru ({zone['name']})",
                         "Żaden termometr strefy nie podaje aktualnej temperatury. "
                         "Głowica reguluje sama na nastawie bloku (krok 1°C).")
        elif temp is not None:
            self._clear_notify(f"sensor_{zone_id}")

        method, ac_id = zone["method"], zone["ac"]
        ac_primary = method in (METHOD_AC, METHOD_BOTH) and bool(ac_id)

        # --- głowice ---
        if method == METHOD_AC and ac_id:
            desired: Desired = ("off",)      # grzeje sam klimatyzator, zawory zamknięte
        elif new_mode == controller.HEAT:
            desired = ("heat", float(control["boost_temp"]))
        elif new_mode == controller.SELF:
            desired = ("heat", float(round(target.t_max)))
        else:
            desired = ("off",)
        trv_status: dict[str, Any] = {}
        for entity_id in zone["trvs"]:
            trv_status[entity_id] = await self._apply_trv(runtime, entity_id, desired, now, dry)

        # --- klimatyzator ---
        if ac_primary:
            if runtime.ac is not None:       # pozostałość po trybie "szybkie dogrzewanie"
                runtime.ac = None
                self._save_runtime()
            trv_status[ac_id] = await self._apply_ac_primary(zone, runtime, new_mode, target, now, dry)
        else:
            released = runtime.desired.pop(ac_id, None) if ac_id else None
            if released is not None:         # zmieniono sposób grzania: oddajemy klimatyzator wyłączony
                runtime.cmd_time.pop(ac_id, None)
                runtime.retries.pop(ac_id, None)
                if released[0] == "heat" and not dry:
                    await self._send_ac(ac_id, self.hass.states.get(ac_id), ("off",))
            await self._tick_ac(zone_id, zone, runtime, target, temp, block_start, now, dry)

        runtime.status = {
            "enabled": True,
            "temp": temp,
            "sensor": sensor_used,
            "mode": new_mode,
            "reason": reason,
            "target": None if target is None else {
                "t_min": target.t_min, "t_max": target.t_max, "source": target.source,
                "label": target.label,
                "until": target.until.isoformat(timespec="minutes") if target.until else None,
            },
            "trvs": trv_status,
            "ac": None if runtime.ac is None else {
                "since": runtime.ac["since"].isoformat(timespec="minutes"), "dry": runtime.ac["dry"],
                "quiet": bool(runtime.ac.get("quiet"))},
            "manual": None if runtime.manual is None else {
                "kind": runtime.manual["kind"],
                "until": runtime.manual["until"].isoformat(timespec="minutes")},
        }

    async def _apply_trv(self, runtime: ZoneRuntime, entity_id: str, desired: Desired,
                         now: datetime, dry: bool, is_ac: bool = False) -> dict[str, Any]:
        state = self.hass.states.get(entity_id)
        info: dict[str, Any] = {
            "state": state.state if state else None,
            "setpoint": _setpoint(state),
            "desired": list(desired),
            "ok": False,
        }
        if runtime.desired.get(entity_id) != desired:
            runtime.desired[entity_id] = desired
            runtime.retries[entity_id] = 0
            runtime.cmd_time.pop(entity_id, None)
        if (ac_matches if is_ac else trv_matches)(state, desired):
            runtime.retries[entity_id] = 0
            self._clear_notify(f"trv_{entity_id}")
            info["ok"] = True
            return info
        if dry:
            info["dry"] = True
            return info

        retries = runtime.retries.get(entity_id, 0)
        max_retries = self.config["control"]["verify_retries"]
        sent = runtime.cmd_time.get(entity_id)
        wait = RETRY_BACKOFF_SECONDS if retries > max_retries else COMMAND_SETTLE_SECONDS
        if sent is not None and (now - sent).total_seconds() < wait:
            return info
        runtime.cmd_time[entity_id] = now
        runtime.retries[entity_id] = retries + 1
        if retries + 1 > max_retries:
            self._notify(f"trv_{entity_id}", "klimatyzator nie reaguje" if is_ac else "głowica nie reaguje",
                         f"`{entity_id}` nie przyjęła nastawy {desired} po {max_retries} próbach. "
                         "Ponawiam co 10 minut.")
        if state is None or state.state in BAD_STATES:
            return info
        await (self._send_ac if is_ac else self._send_trv)(entity_id, state, desired)
        return info

    async def _send_ac(self, entity_id: str, state: State | None, desired: Desired) -> None:
        calls: list[tuple[str, dict[str, Any]]] = []
        if desired[0] == "off":
            calls.append(("set_hvac_mode", {"hvac_mode": "off"}))
        else:
            if state is None or state.state != "heat":
                calls.append(("set_hvac_mode", {"hvac_mode": "heat"}))
            calls.append(("set_temperature", {"temperature": desired[1]}))
        for service, data in calls:
            try:
                await self.hass.services.async_call(
                    "climate", service, {"entity_id": entity_id, **data}, blocking=True)
            except (HomeAssistantError, ValueError) as err:
                _LOGGER.warning("climate.%s na %s nie powiodło się: %s", service, entity_id, err)
                return

    async def _apply_ac_primary(self, zone: dict[str, Any], runtime: ZoneRuntime, mode: str,
                                target: Target | None, now: datetime, dry: bool) -> dict[str, Any]:
        """Klimatyzator jako źródło ciepła: ta sama histereza co głowice, po termometrze pokojowym."""
        ac_id = zone["ac"]
        state = self.hass.states.get(ac_id)
        if state is not None and state.state in AC_FOREIGN_MODES:
            runtime.desired.pop(ac_id, None)   # ktoś chłodzi/osusza: nie ruszamy
            return {"state": state.state, "setpoint": _setpoint(state), "desired": None,
                    "ok": True, "foreign": True}
        if mode == controller.HEAT:
            desired: Desired = ("heat", float(self.config["control"]["ac_setpoint"]))
        elif mode == controller.SELF:
            desired = ("heat", float(round(target.t_max)))
        else:
            desired = ("off",)
        info = await self._apply_trv(runtime, ac_id, desired, now, dry, is_ac=True)
        if not dry:
            await self._ac_night(zone, runtime, now, heating=desired[0] == "heat")
        return info

    async def _ac_night(self, zone: dict[str, Any], runtime: ZoneRuntime, now: datetime, heating: bool) -> None:
        """Tryb cichy dla grzania klimatyzatorem: cichy bieg + zgaszony wyświetlacz do rana."""
        ac_id, display = zone["ac"], zone["ac_display"]
        state = self.hass.states.get(ac_id)
        quiet = self._is_quiet_time(now)
        try:
            if quiet and heating and runtime.night is None and state is not None and state.state not in BAD_STATES:
                night: dict[str, Any] = {}
                fan = zone["ac_quiet_fan"]
                if fan and fan in (state.attributes.get("fan_modes") or []) and state.attributes.get("fan_mode") != fan:
                    night["prev_fan"] = state.attributes.get("fan_mode")
                    await self.hass.services.async_call(
                        "climate", "set_fan_mode", {"entity_id": ac_id, "fan_mode": fan}, blocking=True)
                display_state = self.hass.states.get(display) if display else None
                if display_state is not None and display_state.state == "on":
                    night["prev_display"] = "on"
                    await self.hass.services.async_call(
                        "homeassistant", "turn_off", {"entity_id": display}, blocking=True)
                runtime.night = night
                self._save_runtime()
            elif not quiet and runtime.night is not None:
                night, runtime.night = runtime.night, None
                self._save_runtime()
                if night.get("prev_fan") and state is not None and state.state == "heat":
                    await self.hass.services.async_call(
                        "climate", "set_fan_mode", {"entity_id": ac_id, "fan_mode": night["prev_fan"]}, blocking=True)
                if night.get("prev_display") == "on" and display:
                    await self.hass.services.async_call(
                        "homeassistant", "turn_on", {"entity_id": display}, blocking=True)
        except (HomeAssistantError, ValueError) as err:
            _LOGGER.warning("Tryb cichy klimatyzatora %s nie powiódł się: %s", ac_id, err)

    async def _send_trv(self, entity_id: str, state: State, desired: Desired) -> None:
        calls: list[tuple[str, dict[str, Any]]] = []
        if desired[0] == "off":
            calls.append(("set_hvac_mode", {"hvac_mode": "off"}))
        else:
            if state.state == "off":
                calls.append(("set_hvac_mode", {"hvac_mode": "heat"}))
            presets = state.attributes.get("preset_modes") or []
            if "manual" in presets and state.attributes.get("preset_mode") != "manual":
                calls.append(("set_preset_mode", {"preset_mode": "manual"}))
            calls.append(("set_temperature", {"temperature": desired[1]}))
        for service, data in calls:
            try:
                await self.hass.services.async_call(
                    "climate", service, {"entity_id": entity_id, **data}, blocking=True)
            except (HomeAssistantError, ValueError) as err:
                _LOGGER.warning("climate.%s na %s nie powiodło się: %s", service, entity_id, err)
                return

    # ------------------------------------------------------------------ AC boost
    async def _tick_ac(self, zone_id: str, zone: dict[str, Any], runtime: ZoneRuntime,
                       target: Target | None, temp: float | None, block_start: bool,
                       now: datetime, dry: bool) -> None:
        control = self.config["control"]
        ac_id = zone["ac"]
        if runtime.ac is not None:
            ac_state = self.hass.states.get(ac_id) if ac_id else None
            elapsed = (now - runtime.ac["since"]).total_seconds()
            if ac_id and zone["ac_enabled"]:
                await self._ac_quiet(zone, runtime, now)   # np. dogrzewanie trwa, a wybiła 21:00
            if not ac_id or not zone["ac_enabled"]:
                await self._ac_stop(zone_id, zone, runtime, "dogrzewanie wyłączone w konfiguracji")
            elif not runtime.ac["dry"] and elapsed > MANUAL_GUARD_SECONDS and (
                    ac_state is None or ac_state.state != "heat"
                    or _setpoint(ac_state) != float(control["ac_setpoint"])):
                # ktoś przestawił klimatyzator: oddajemy go bez dotykania
                _LOGGER.info("Strefa %s: klimatyzator przejęty ręcznie, kończę dogrzewanie", zone_id)
                runtime.ac = None
                self._save_runtime()
            else:
                reason = "koniec bloku" if target is None or not target.scheduled else (
                    controller.ac_should_stop(temp, target.t_min, elapsed / 60, control["ac_max_min"]))
                if reason:
                    if reason == "limit czasu":
                        self._notify(f"ac_{zone_id}", f"dogrzewanie ({zone['name']})",
                                     f"Klimatyzator pracował {control['ac_max_min']:.0f} min i nie "
                                     f"osiągnął {target.t_min}°C. Wyłączam go, dalej grzeje grzejnik.")
                    await self._ac_stop(zone_id, zone, runtime, reason)
            return

        if (not block_start or target is None or not target.scheduled or not ac_id
                or not zone["ac_enabled"]
                or not controller.ac_should_start(temp, target.t_max, control["ac_delta"])):
            return
        ac_state = self.hass.states.get(ac_id)
        if ac_state is None or ac_state.state != "off":
            return  # niedostępny albo już pracuje po Waszemu: nie przejmujemy
        _LOGGER.info("Strefa %s: szybkie dogrzewanie klimatyzatorem (%.1f°C, cel %.1f)%s",
                     zone_id, temp, target.t_max, " [TRYB TESTOWY]" if dry else "")
        runtime.ac = {"since": now, "dry": dry}
        self._clear_notify(f"ac_{zone_id}")
        self._save_runtime()
        if dry:
            return
        try:
            await self.hass.services.async_call(
                "climate", "set_hvac_mode", {"entity_id": ac_id, "hvac_mode": "heat"}, blocking=True)
            await self.hass.services.async_call(
                "climate", "set_temperature",
                {"entity_id": ac_id, "temperature": control["ac_setpoint"]}, blocking=True)
        except (HomeAssistantError, ValueError) as err:
            _LOGGER.warning("Nie udało się włączyć klimatyzatora %s: %s", ac_id, err)
            await self._ac_stop(zone_id, zone, runtime, "błąd włączania")
            return
        await self._ac_quiet(zone, runtime, now)

    def _is_quiet_time(self, now: datetime) -> bool:
        control = self.config["control"]
        return control["quiet_enabled"] and controller.in_window(
            now.hour * 60 + now.minute, parse_hhmm(control["quiet_start"]), parse_hhmm(control["quiet_end"]))

    async def _ac_quiet(self, zone: dict[str, Any], runtime: ZoneRuntime, now: datetime) -> None:
        """W godzinach nocnych: cichy bieg wentylatora i wyłączony wyświetlacz (raz na dogrzewanie)."""
        boost = runtime.ac
        if boost is None or boost["dry"] or boost.get("quiet") or not self._is_quiet_time(now):
            return
        boost["quiet"] = True
        ac_id, fan, display = zone["ac"], zone["ac_quiet_fan"], zone["ac_display"]
        ac_state = self.hass.states.get(ac_id)
        try:
            if fan and ac_state is not None and fan in (ac_state.attributes.get("fan_modes") or []):
                current = ac_state.attributes.get("fan_mode")
                if current != fan:
                    boost["prev_fan"] = current
                    await self.hass.services.async_call(
                        "climate", "set_fan_mode", {"entity_id": ac_id, "fan_mode": fan}, blocking=True)
            display_state = self.hass.states.get(display) if display else None
            if display_state is not None and display_state.state == "on":
                boost["prev_display"] = "on"
                await self.hass.services.async_call(
                    "homeassistant", "turn_off", {"entity_id": display}, blocking=True)
        except (HomeAssistantError, ValueError) as err:
            _LOGGER.warning("Tryb cichy klimatyzatora %s nie powiódł się: %s", ac_id, err)
        self._save_runtime()

    async def _ac_stop(self, zone_id: str, zone: dict[str, Any], runtime: ZoneRuntime, reason: str) -> None:
        boost = runtime.ac or {}
        was_dry = bool(boost.get("dry"))
        runtime.ac = None
        self._save_runtime()
        _LOGGER.info("Strefa %s: koniec dogrzewania klimatyzatorem (%s)", zone_id, reason)
        ac_id = zone["ac"]
        if was_dry or not ac_id:
            return
        try:
            if boost.get("prev_fan"):   # oddajemy klimatyzator z poprzednim biegiem wentylatora
                await self.hass.services.async_call(
                    "climate", "set_fan_mode",
                    {"entity_id": ac_id, "fan_mode": boost["prev_fan"]}, blocking=True)
        except (HomeAssistantError, ValueError) as err:
            _LOGGER.warning("Nie udało się przywrócić wentylatora %s: %s", ac_id, err)
        try:
            await self.hass.services.async_call(
                "climate", "set_hvac_mode", {"entity_id": ac_id, "hvac_mode": "off"}, blocking=True)
            if boost.get("prev_display") == "on" and zone["ac_display"]:
                await self.hass.services.async_call(
                    "homeassistant", "turn_on", {"entity_id": zone["ac_display"]}, blocking=True)
        except (HomeAssistantError, ValueError) as err:
            _LOGGER.error("Nie udało się wyłączyć klimatyzatora %s: %s", ac_id, err)
            self._notify(f"ac_off_{zone_id}", f"klimatyzator ({zone['name']})",
                         f"Nie udało się wyłączyć `{ac_id}` po dogrzewaniu. Wyłącz go ręcznie.")
