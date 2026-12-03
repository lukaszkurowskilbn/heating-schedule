"""Model konfiguracji, wartości domyślne i walidacja."""
from __future__ import annotations

import copy
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

PRIO_BASE = 10
PRIO_DYNAMIC = 20
PRIO_PREHEAT = 30

SRC_BASE = "base"
SRC_PRESENCE = "presence"
SRC_KIDS = "kids"
SRC_KIDS_NIGHT = "kids_night"
SRC_PREHEAT = "preheat"
SRC_MANUAL = "manual"
SRC_LIGHT = "light"


@dataclass(frozen=True)
class Segment:
    """Odcinek czasu, w którym strefa ma trzymać temperaturę t_min..t_max."""

    start: datetime
    end: datetime
    t_min: float
    t_max: float
    source: str
    label: str
    priority: int
    block_id: str | None = None
    # blok działa tylko, gdy któraś z tych encji jest "home"/"on" (pusto = zawsze)
    presence: tuple[str, ...] = ()

    @property
    def key(self) -> tuple:
        """Tożsamość odcinka niezależna od dnia (do wykrywania startu bloku)."""
        return (self.source, self.block_id, self.t_min, self.t_max)

    def clipped(self, start: datetime, end: datetime) -> "Segment":
        return replace(self, start=start, end=end)

    def as_dict(self) -> dict[str, Any]:
        return {
            "start": self.start.isoformat(timespec="minutes"),
            "end": self.end.isoformat(timespec="minutes"),
            "t_min": self.t_min,
            "t_max": self.t_max,
            "source": self.source,
            "label": self.label,
            "block_id": self.block_id,
            "presence": list(self.presence),
        }


def parse_hhmm(value: Any) -> int:
    """'HH:MM' -> minuty od północy. Dopuszcza '24:00'."""
    if not isinstance(value, str):
        raise ValueError(f"godzina musi być tekstem HH:MM, jest: {value!r}")
    parts = value.strip().split(":")
    if len(parts) != 2 or not all(p.isdigit() for p in parts):
        raise ValueError(f"zły format godziny: {value!r}")
    hours, minutes = int(parts[0]), int(parts[1])
    total = hours * 60 + minutes
    if minutes > 59 or total > 1440:
        raise ValueError(f"godzina poza zakresem: {value!r}")
    return total


def fmt_hhmm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


# sposób grzania strefy
METHOD_TRV = "trv"       # tylko głowice
METHOD_AC = "ac"         # tylko klimatyzator
METHOD_BOTH = "both"     # głowice i klimatyzator razem, przez cały czas grzania
METHOD_BOOST = "boost"   # głowice + klimatyzator tylko na rozruch (szybkie dogrzewanie)
METHODS = (METHOD_TRV, METHOD_AC, METHOD_BOTH, METHOD_BOOST)

DEFAULT_CONFIG: dict[str, Any] = {
    "version": 1,
    "dry_run": True,
    "zones": {
        "sypialnia": {
            "name": "Sypialnia / niebieski",
            "enabled": True,
            "trvs": ["climate.niebieski"],
            "sensors": ["sensor.termometr_niebieski_temperatura"],
            "ac": "climate.aux_cloud_1cd1d72b3929_ac",
            "ac_enabled": True,
            "ac_display": "switch.aux_cloud_1cd1d72b3929_scrdisp",
            "manual_min": 21.0,
            "manual_max": 22.0,
            "light_entities": [],
            "light_until": "02:00",
            "blocks": [
                {"id": "syp-dzien", "days": [0, 1, 2, 3, 4], "start": "07:00",
                 "end": "17:00", "t_min": 21.7, "t_max": 22.2},
                {"id": "syp-wieczor", "days": [0, 1, 2, 3, 4, 5, 6], "start": "20:00",
                 "end": "23:00", "t_min": 21.0, "t_max": 22.0},
                {"id": "syp-weekend-rano", "days": [5, 6], "start": "08:00",
                 "end": "10:00", "t_min": 20.7, "t_max": 21.2},
            ],
        },
        "salon_kuchnia": {
            "name": "Salon + kuchnia",
            "enabled": True,
            "trvs": ["climate.salon", "climate.kuchnia"],
            "sensors": [
                "sensor.salon_temperatura",
                "sensor.kuchnia_temperatura",
            ],
            "ac": "climate.lukasz_salon",
            "ac_enabled": True,
            "manual_min": 21.7,
            "manual_max": 22.2,
            "light_entities": [
                "switch.salon_switch_1",
                "switch.salon_switch_2",
                "switch.lampka_switch_1",
            ],
            "light_until": "02:00",
            "blocks": [
                {"id": "sal-robocze", "days": [0, 1, 2, 3, 4], "start": "16:00",
                 "end": "22:00", "t_min": 21.7, "t_max": 22.2},
                {"id": "sal-weekend", "days": [5, 6], "start": "09:00",
                 "end": "24:00", "t_min": 21.7, "t_max": 22.2},
            ],
        },
        "lazienka": {
            "name": "Łazienka",
            "enabled": True,
            "trvs": ["climate.lazienka"],
            "sensors": ["sensor.lazienka_temperatura"],
            "ac": None,
            "ac_enabled": False,
            "manual_min": 21.7,
            "manual_max": 22.2,
            "light_entities": [],
            "light_until": "02:00",
            "blocks": [
                {"id": "laz-wieczor", "days": [0, 1, 2, 3, 4, 5, 6], "start": "17:00",
                 "end": "23:00", "t_min": 21.7, "t_max": 22.2},
            ],
        },
        "zielony": {
            "name": "Zielony / chłopcy",
            "enabled": True,
            "trvs": ["climate.chlopcy_grzejniki"],
            "sensors": ["sensor.salon_express_temperatura"],  # termometr "salon express" wisi u chłopców
            "ac": "climate.aux_cloud_1cd1d72b6079_ac",
            "ac_enabled": True,
            "ac_display": "switch.aux_cloud_1cd1d72b6079_scrdisp",
            "manual_min": 21.0,
            "manual_max": 21.5,
            "light_entities": [],
            "light_until": "02:00",
            "blocks": [],
        },
    },
    "rules": {
        "shifts": {
            "calendar": "calendar.familijne_2",
            "keywords_day": ["praca dzień", "praca dzien"],
            "keywords_short": ["praca krótki", "praca krotki", "praca krótka"],
            "keywords_night": ["praca noc"],
            "day_start": "06:00",
            "day_end": "18:00",
            "short_start": "06:00",
            "short_end": "14:30",
            "night_start": "18:00",
            "night_end": "06:00",
            "commute_min": 40,
            "short_entry_hours": 4,
        },
        "preheat": {
            "enabled": True,
            "zones": ["sypialnia", "salon_kuchnia", "lazienka"],
            "start": "03:00",
            "end": "06:30",
            "t_min": 20.5,
            "t_max": 21.0,
        },
        "presence": {
            "enabled": True,
            "zone": "salon_kuchnia",
            "days": [0, 1, 2, 3, 4],
            "start": "09:00",
            "end": "22:00",
            "t_min": 21.7,
            "t_max": 22.2,
        },
        "kids": {
            "enabled": True,
            "zone": "zielony",
            "kids": [
                {"name": "Adrian", "sensors": [
                    "sensor.vultron_plan_adrian_kurowski_curr",
                    "sensor.vultron_plan_adrian_kurowski_next"]},
                {"name": "Damian", "sensors": [
                    "sensor.vultron_plan_damian_kurowski_curr",
                    "sensor.vultron_plan_damian_kurowski_next"]},
            ],
            "commute_min": 30,
            "cancelled_day_away": True,
            "comfort_start": "06:00",
            "comfort_end": "23:00",
            "t_min": 21.0,
            "t_max": 21.5,
            "night_min": 18.7,
            "night_max": 19.2,
        },
    },
    "control": {
        "boost_temp": 35,
        "min_switch_min": 5,
        "sensor_stale_min": 360,
        "verify_retries": 3,
        "manual_max_hours": 4,
        "ac_delta": 2.0,
        "ac_setpoint": 26,
        "ac_max_min": 60,
        "away_delay_min": 10,
        "quiet_enabled": True,
        "quiet_start": "21:00",
        "quiet_end": "09:00",
    },
}


def default_config() -> dict[str, Any]:
    return copy.deepcopy(DEFAULT_CONFIG)


def _num(value: Any, name: str, lo: float, hi: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name}: wymagana liczba, jest {value!r}")
    if not lo <= value <= hi:
        raise ValueError(f"{name}: {value} poza zakresem {lo}..{hi}")
    return float(value)


def _range(obj: dict, kmin: str, kmax: str, where: str) -> None:
    obj[kmin] = _num(obj.get(kmin), f"{where}.{kmin}", 5, 30)
    obj[kmax] = _num(obj.get(kmax), f"{where}.{kmax}", 5, 30)
    if obj[kmin] >= obj[kmax]:
        raise ValueError(f"{where}: {kmin} musi być mniejsze od {kmax}")


def _days(value: Any, where: str) -> list[int]:
    if not isinstance(value, list) or not value:
        raise ValueError(f"{where}: wybierz co najmniej jeden dzień")
    out = sorted({int(d) for d in value})
    if out[0] < 0 or out[-1] > 6:
        raise ValueError(f"{where}: dni tygodnia to 0..6")
    return out


def _str_list(value: Any, where: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ValueError(f"{where}: wymagana lista tekstów")
    return [v.strip() for v in value if v.strip()]


def _merge_defaults(target: dict, defaults: dict) -> None:
    for key, dval in defaults.items():
        if key not in target:
            target[key] = copy.deepcopy(dval)
        elif isinstance(dval, dict) and isinstance(target[key], dict):
            _merge_defaults(target[key], dval)


def normalize_config(raw: Any) -> dict[str, Any]:
    """Waliduje konfigurację i uzupełnia brakujące parametry domyślnymi.

    Rzuca ValueError z komunikatem po polsku (pokazywanym w panelu).
    """
    if not isinstance(raw, dict):
        raise ValueError("konfiguracja musi być obiektem")
    cfg = copy.deepcopy(raw)
    cfg["version"] = 1
    cfg["dry_run"] = bool(cfg.get("dry_run", True))
    for section in ("rules", "control"):
        if not isinstance(cfg.get(section), dict):
            cfg[section] = {}
        _merge_defaults(cfg[section], DEFAULT_CONFIG[section])

    zones = cfg.get("zones")
    if not isinstance(zones, dict) or not zones:
        raise ValueError("brak stref")
    zone_tpl = {
        "enabled": True, "ac": None, "ac_enabled": False, "manual_min": 21.0,
        "manual_max": 22.0, "light_entities": [], "light_until": "02:00",
        "blocks": [], "sensors": [], "ac_quiet_fan": "silent",
    }
    seen_ids: set[str] = set()
    for zid, zone in zones.items():
        where = f"strefa {zid}"
        if not isinstance(zone, dict):
            raise ValueError(f"{where}: zły format")
        if zone.get("method") not in METHODS:
            # konfiguracja sprzed v0.2.0: zachowaj dotychczasowe zachowanie
            zone["method"] = METHOD_BOOST if zone.get("ac") and zone.get("ac_enabled") else METHOD_TRV
        if "ac_display" not in zone:
            # konfiguracja sprzed v0.1.6: dobierz wyświetlacz, jeśli klimatyzator jest ten sam co domyślny
            default_zone = DEFAULT_CONFIG["zones"].get(zid, {})
            same_ac = zone.get("ac") and zone.get("ac") == default_zone.get("ac")
            zone["ac_display"] = default_zone.get("ac_display") if same_ac else None
        _merge_defaults(zone, zone_tpl)
        zone["name"] = str(zone.get("name") or zid)
        zone["enabled"] = bool(zone["enabled"])
        zone["ac_enabled"] = bool(zone["ac_enabled"])
        zone["trvs"] = _str_list(zone.get("trvs"), f"{where}.trvs")
        if not zone["trvs"]:
            raise ValueError(f"{where}: brak głowic")
        zone["sensors"] = _str_list(zone["sensors"], f"{where}.sensors")
        zone["light_entities"] = _str_list(zone["light_entities"], f"{where}.light_entities")
        if zone["ac"] is not None and not isinstance(zone["ac"], str):
            raise ValueError(f"{where}.ac: wymagane entity_id albo null")
        if zone["ac_display"] is not None and not isinstance(zone["ac_display"], str):
            raise ValueError(f"{where}.ac_display: wymagane entity_id albo null")
        if zone["method"] != METHOD_TRV and not zone["ac"]:
            raise ValueError(f"{where}: wybrany sposób grzania wymaga klimatyzatora, a żaden nie jest przypisany")
        zone["ac_enabled"] = zone["method"] == METHOD_BOOST   # pole pochodne, używane przez szybkie dogrzewanie
        zone["ac_display"] = zone["ac_display"] or None
        zone["ac_quiet_fan"] = str(zone.get("ac_quiet_fan") or "").strip()
        parse_hhmm(zone["light_until"])
        _range(zone, "manual_min", "manual_max", where)
        if not isinstance(zone["blocks"], list):
            raise ValueError(f"{where}.blocks: wymagana lista")
        for idx, block in enumerate(zone["blocks"]):
            bwhere = f"{where}, blok {idx + 1}"
            if not isinstance(block, dict):
                raise ValueError(f"{bwhere}: zły format")
            bid = str(block.get("id") or "")
            if not bid or bid in seen_ids:
                bid = f"{zid}-{idx}"
                while bid in seen_ids:
                    bid += "x"
            block["id"] = bid
            seen_ids.add(bid)
            block["days"] = _days(block.get("days"), bwhere)
            start, end = parse_hhmm(block.get("start")), parse_hhmm(block.get("end"))
            if start == end:
                raise ValueError(f"{bwhere}: początek i koniec są takie same")
            if start == 1440:
                raise ValueError(f"{bwhere}: początek nie może być 24:00")
            block["start"], block["end"] = fmt_hhmm(start), fmt_hhmm(end)
            _range(block, "t_min", "t_max", bwhere)
            block["presence"] = _str_list(block.get("presence") or [], f"{bwhere}.presence")

    rules = cfg["rules"]
    sh = rules["shifts"]
    for key in ("day_start", "day_end", "short_start", "short_end", "night_start", "night_end"):
        parse_hhmm(sh[key])
    for key in ("keywords_day", "keywords_short", "keywords_night"):
        sh[key] = [k.casefold() for k in _str_list(sh[key], f"zmiany.{key}")]
    sh["commute_min"] = int(_num(sh["commute_min"], "zmiany.dojazd", 0, 240))
    sh["short_entry_hours"] = _num(sh["short_entry_hours"], "zmiany.krótki wpis", 0, 12)

    pre = rules["preheat"]
    pre["enabled"] = bool(pre["enabled"])
    pre["zones"] = [z for z in _str_list(pre["zones"], "dogrzewanie.strefy") if z in zones]
    if parse_hhmm(pre["start"]) >= parse_hhmm(pre["end"]):
        raise ValueError("dogrzewanie przed zmianą: początek musi być przed końcem")
    _range(pre, "t_min", "t_max", "dogrzewanie przed zmianą")

    prs = rules["presence"]
    prs["enabled"] = bool(prs["enabled"])
    prs["days"] = _days(prs["days"], "obecność Magdy")
    if parse_hhmm(prs["start"]) >= parse_hhmm(prs["end"]):
        raise ValueError("obecność Magdy: początek musi być przed końcem")
    _range(prs, "t_min", "t_max", "obecność Magdy")

    kids = rules["kids"]
    kids["enabled"] = bool(kids["enabled"])
    kids["cancelled_day_away"] = bool(kids["cancelled_day_away"])
    kids["commute_min"] = int(_num(kids["commute_min"], "dzieci.dojazd", 0, 240))
    if parse_hhmm(kids["comfort_start"]) >= parse_hhmm(kids["comfort_end"]):
        raise ValueError("dzieci: początek komfortu musi być przed końcem")
    _range(kids, "t_min", "t_max", "dzieci (komfort)")
    _range(kids, "night_min", "night_max", "dzieci (noc)")
    if not isinstance(kids["kids"], list):
        raise ValueError("dzieci: zła lista dzieci")
    for kid in kids["kids"]:
        kid["sensors"] = _str_list(kid.get("sensors"), "dzieci.sensors")

    ctl = cfg["control"]
    ctl["boost_temp"] = _num(ctl["boost_temp"], "nastawa grzania", 20, 35)
    ctl["min_switch_min"] = _num(ctl["min_switch_min"], "min. odstęp przełączeń", 0, 60)
    ctl["sensor_stale_min"] = _num(ctl["sensor_stale_min"], "ważność termometru", 10, 1440)
    ctl["verify_retries"] = int(_num(ctl["verify_retries"], "ponowienia", 1, 10))
    ctl["manual_max_hours"] = _num(ctl["manual_max_hours"], "maks. czas ręcznego", 0.5, 24)
    ctl["ac_delta"] = _num(ctl["ac_delta"], "próg klimatyzatora", 0.5, 10)
    ctl["ac_setpoint"] = _num(ctl["ac_setpoint"], "nastawa klimatyzatora", 18, 32)
    ctl["ac_max_min"] = _num(ctl["ac_max_min"], "limit klimatyzatora", 5, 240)
    ctl["away_delay_min"] = _num(ctl["away_delay_min"], "zwłoka nieobecności", 0, 120)
    ctl["quiet_enabled"] = bool(ctl["quiet_enabled"])
    if parse_hhmm(ctl["quiet_start"]) == parse_hhmm(ctl["quiet_end"]):
        raise ValueError("tryb cichy: początek i koniec są takie same")
    return cfg
