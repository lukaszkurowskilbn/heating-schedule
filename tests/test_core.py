"""Scenariusze z prawdziwego kalendarza i planu lekcji (grudzień 2026)."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from hs_core import controller
from hs_core.intervals import intersect, subtract
from hs_core.model import default_config, normalize_config, parse_hhmm
from hs_core.resolver import Context, next_boundary, resolve, segment_at
from hs_core.school import kid_absences, room_absences
from hs_core.shifts import absences, classify, parse_shifts

TZ = ZoneInfo("Europe/Warsaw")
CFG = normalize_config(default_config())
RULES = CFG["rules"]["shifts"]

EVENTS = [
    {"start": "2026-11-30T06:30:00+01:00", "end": "2026-11-30T18:30:00+01:00", "summary": "Praca dzień"},
    {"start": "2026-12-01", "end": "2026-12-02", "summary": "Praca dzień"},
    {"start": "2026-12-02", "end": "2026-12-03", "summary": "Praca noc"},
    {"start": "2026-12-03T10:00:00+01:00", "end": "2026-12-03T11:00:00+01:00", "summary": "Dentysta"},
    {"start": "2026-12-05", "end": "2026-12-06", "summary": "Praca dzień"},
    {"start": "2026-12-09", "end": "2026-12-10", "summary": "Praca krótki"},
]
SHIFTS = parse_shifts(EVENTS, RULES, TZ)


def dt(day, hhmm):
    h, m = hhmm.split(":")
    return datetime(2026, 12, day, int(h), int(m))


def spans(cfg, zone, day, ctx, days=1):
    return [
        (s.start.strftime("%d %H:%M"), s.end.strftime("%d %H:%M"), s.t_max, s.source)
        for s in resolve(cfg, zone, date(2026, 12, day), days, ctx)
    ]


# ---------- model ----------
def test_parse_hhmm():
    assert parse_hhmm("00:00") == 0
    assert parse_hhmm("24:00") == 1440
    for bad in ("25:00", "12:60", "x", 12, "24:01"):
        with pytest.raises(ValueError):
            parse_hhmm(bad)


def test_normalize_fills_defaults_and_rejects_bad_ranges():
    cfg = default_config()
    del cfg["control"]["ac_delta"]
    del cfg["rules"]["kids"]
    out = normalize_config(cfg)
    assert out["control"]["ac_delta"] == 2.0
    assert out["rules"]["kids"]["night_max"] == 19.2
    cfg = default_config()
    cfg["zones"]["lazienka"]["blocks"][0]["t_min"] = 23
    with pytest.raises(ValueError, match="t_min"):
        normalize_config(cfg)
    cfg = default_config()
    cfg["zones"]["lazienka"]["trvs"] = []
    with pytest.raises(ValueError, match="brak głowic"):
        normalize_config(cfg)


def test_normalize_assigns_unique_block_ids():
    cfg = default_config()
    blocks = cfg["zones"]["sypialnia"]["blocks"]
    blocks.append({"days": [0], "start": "10:00", "end": "11:00", "t_min": 20, "t_max": 21})
    blocks.append({"id": "syp-dzien", "days": [0], "start": "12:00", "end": "13:00", "t_min": 20, "t_max": 21})
    ids = [b["id"] for b in normalize_config(cfg)["zones"]["sypialnia"]["blocks"]]
    assert len(ids) == len(set(ids)) == 5


# ---------- zmiany ----------
def test_classify():
    assert classify("Praca dzień", RULES) == "day"
    assert classify("PRACA DZIEN ", RULES) == "day"
    assert classify("Praca krótki", RULES) == "short"
    assert classify("Praca noc", RULES) == "night"
    assert classify("Dentysta", RULES) is None
    assert classify(None, RULES) is None


def test_parse_shifts_allday_and_timed():
    by_start = {s.start: s for s in SHIFTS}
    assert len(SHIFTS) == 5
    assert by_start[datetime(2026, 11, 30, 6, 30)].end == datetime(2026, 11, 30, 18, 30)
    assert by_start[dt(1, "06:00")].end == dt(1, "18:00")
    night = by_start[dt(2, "18:00")]
    assert night.kind == "night" and night.end == dt(3, "06:00")
    assert by_start[dt(9, "06:00")].end == dt(9, "14:30")


def test_short_timed_entry_means_whole_shift():
    # 3.12.2026: "Praca dzień" wpisana jako 09:00-10:00 (domyślna godzina w kalendarzu)
    ev = [{"start": "2026-12-03T09:00:00+01:00", "end": "2026-12-03T10:00:00+01:00", "summary": "Praca dzień"},
          {"start": "2026-12-04T19:00:00+01:00", "end": "2026-12-04T19:30:00+01:00", "summary": "praca noc"}]
    out = parse_shifts(ev, RULES, TZ)
    assert [(s.kind, s.start, s.end) for s in out] == [
        ("day", dt(3, "06:00"), dt(3, "18:00")), ("night", dt(4, "18:00"), dt(5, "06:00"))]
    ctx = Context(shifts=out, kids_lessons=[])
    assert spans(CFG, "salon_kuchnia", 3, ctx) == [
        ("03 03:00", "03 06:30", 21.0, "preheat"), ("03 16:00", "03 22:00", 22.2, "base")]
    literal = parse_shifts(ev, {**RULES, "short_entry_hours": 0}, TZ)
    assert literal[0].start == dt(3, "09:00")


def test_parse_shifts_multiday_allday():
    out = parse_shifts([{"start": "2026-12-05", "end": "2026-12-07", "summary": "praca dzień"}], RULES, TZ)
    assert [s.start for s in out] == [dt(5, "06:00"), dt(6, "06:00")]


def test_absences_add_commute():
    away = absences([s for s in SHIFTS if s.kind == "night"], 40)
    assert away == [(dt(2, "17:20"), dt(3, "06:40"))]


# ---------- przedziały ----------
def test_subtract_and_intersect():
    w = (dt(1, "09:00"), dt(1, "22:00"))
    assert subtract(w, [(dt(1, "05:00"), dt(1, "18:40"))]) == [(dt(1, "18:40"), dt(1, "22:00"))]
    assert subtract(w, [(dt(1, "10:00"), dt(1, "11:00"))]) == [
        (dt(1, "09:00"), dt(1, "10:00")), (dt(1, "11:00"), dt(1, "22:00"))]
    assert subtract(w, [(dt(1, "08:00"), dt(1, "23:00"))]) == []
    assert intersect([(dt(1, "08:00"), dt(1, "14:00"))], [(dt(1, "11:00"), dt(1, "15:00"))]) == [
        (dt(1, "11:00"), dt(1, "14:00"))]


# ---------- szkoła ----------
ADRIAN = [
    {"d": "2026-12-01", "g": "08:00-08:45", "st": ""},
    {"d": "2026-12-01", "g": "12:30-13:15", "st": ""},
    {"d": "2026-12-01", "g": "13:35-14:20", "st": "ODWOL"},
    {"d": "2026-12-01", "g": "14:25-15:10", "st": "ODWOL"},
    {"d": "2026-12-02", "g": "08:00-08:45", "st": "ZAST"},
    {"d": "2026-12-02", "g": "10:35-11:20", "st": ""},
    {"d": "bad", "g": "??", "st": ""},
]
DAMIAN = [
    {"d": "2026-12-01", "g": "11:25-12:10", "st": ""},
    {"d": "2026-12-01", "g": "14:25-15:10", "st": ""},
]


def test_kid_absences_skip_cancelled_and_garbage():
    assert kid_absences(ADRIAN, 30) == [
        (dt(1, "07:30"), dt(1, "13:45")),
        (dt(2, "07:30"), dt(2, "11:50")),
    ]


def test_fully_cancelled_day_means_class_outing():
    # Damian 2.12.2026: wszystkie lekcje ODWOL, a dziecka nie ma w domu
    lessons = [{"d": "2026-12-02", "g": g, "st": "ODWOL"}
               for g in ("08:00-08:45", "08:50-09:35", "11:25-12:10")]
    assert kid_absences(lessons, 30) == [(dt(2, "07:30"), dt(2, "12:40"))]
    assert kid_absences(lessons, 30, cancelled_day_away=False) == []
    # częściowo odwołane: liczą się tylko lekcje, które się odbyły
    mixed = lessons + [{"d": "2026-12-02", "g": "09:45-10:30", "st": ""}]
    assert kid_absences(mixed, 30) == [(dt(2, "09:15"), dt(2, "11:00"))]
    adrian = [{"d": "2026-12-02", "g": "08:00-15:10", "st": ""}]
    assert room_absences([adrian, lessons], 30) == [(dt(2, "07:30"), dt(2, "12:40"))]


def test_room_empty_only_when_all_kids_away():
    # 1.12: Adrian 07:30-13:45, Damian 10:55-15:40 -> pusty 10:55-13:45
    assert room_absences([ADRIAN, DAMIAN], 30) == [(dt(1, "10:55"), dt(1, "13:45"))]
    # brak danych jednego dziecka -> nigdy pusty
    assert room_absences([ADRIAN, None], 30) == []
    assert room_absences([], 30) == []


# ---------- resolver: scenariusze użytkownika ----------
CTX = Context(shifts=SHIFTS, kids_lessons=[ADRIAN, DAMIAN])


def test_sypialnia_workday_plain():
    # czw 3.12: brak zmiany dziennej -> tylko bloki bazowe
    assert spans(CFG, "sypialnia", 3, CTX) == [
        ("03 07:00", "03 17:00", 22.2, "base"),
        ("03 20:00", "03 23:00", 22.0, "base"),
    ]


def test_sypialnia_preheat_on_day_shift():
    # wt 1.12 "Praca dzień" -> 03:00-06:30 do 21
    assert spans(CFG, "sypialnia", 1, CTX)[0] == ("01 03:00", "01 06:30", 21.0, "preheat")


def test_preheat_also_short_shift_and_weekend_and_other_zones():
    assert spans(CFG, "lazienka", 9, CTX) == [
        ("09 03:00", "09 06:30", 21.0, "preheat"),
        ("09 17:00", "09 23:00", 22.2, "base"),
    ]
    # sob 5.12 "Praca dzień": sypialnia w weekend = preheat + wieczór
    assert spans(CFG, "sypialnia", 5, CTX) == [
        ("05 03:00", "05 06:30", 21.0, "preheat"),
        ("05 08:00", "05 10:00", 21.2, "base"),
        ("05 20:00", "05 23:00", 22.0, "base"),
    ]
    assert spans(CFG, "zielony", 5, Context(shifts=SHIFTS, kids_lessons=[]))[0][3] != "preheat"


def test_no_preheat_on_night_shift():
    assert all(s[3] != "preheat" for s in spans(CFG, "sypialnia", 2, CTX))


def test_salon_day_shift_starts_at_16():
    # wt 1.12 "Praca dzień": Magda wraca 18:40 -> salon od 16 (blok bazowy) do 22
    assert spans(CFG, "salon_kuchnia", 1, CTX) == [
        ("01 03:00", "01 06:30", 21.0, "preheat"),
        ("01 16:00", "01 22:00", 22.2, "base"),
    ]


def test_salon_night_shift_day_from_9():
    # śr 2.12 "Praca noc": Magda w domu do 17:20 -> 9:00-22:00 ciągiem
    out = spans(CFG, "salon_kuchnia", 2, CTX)
    assert out[0][0] == "02 09:00" and out[-1][1] == "02 22:00"
    assert all(a[1] == b[0] for a, b in zip(out, out[1:]))
    assert {s[2] for s in out} == {22.2}


def test_salon_day_after_night_and_free_day():
    # czw 3.12: powrót 06:40 -> od 9:00
    out = spans(CFG, "salon_kuchnia", 3, CTX)
    assert out[0][0] == "03 09:00" and out[-1][1] == "03 22:00"


def test_salon_short_shift_from_1510():
    # śr 9.12 "Praca krótki" 06:00-14:30 + 40 min -> 15:10
    out = spans(CFG, "salon_kuchnia", 9, CTX)
    assert out[0] == ("09 03:00", "09 06:30", 21.0, "preheat")
    assert out[1][0] == "09 15:10" and out[-1][1] == "09 22:00"


def test_salon_weekend_9_to_24():
    # ndz 6.12 bez zmiany
    assert spans(CFG, "salon_kuchnia", 6, CTX) == [("06 09:00", "07 00:00", 22.2, "base")]


def test_lazienka_daily():
    assert spans(CFG, "lazienka", 3, CTX) == [("03 17:00", "03 23:00", 22.2, "base")]


def test_zielony_follows_school():
    # wt 1.12: pusty 10:55-13:45; noc 19, komfort 6-23
    assert spans(CFG, "zielony", 1, CTX) == [
        ("01 00:00", "01 06:00", 19.2, "kids_night"),
        ("01 06:00", "01 10:55", 21.5, "kids"),
        ("01 13:45", "01 23:00", 21.5, "kids"),
        ("01 23:00", "02 00:00", 19.2, "kids_night"),
    ]


def test_block_over_midnight_and_merge_across_days():
    cfg = default_config()
    cfg["zones"]["lazienka"]["blocks"] = [
        {"id": "n", "days": [4], "start": "22:00", "end": "02:00", "t_min": 20, "t_max": 21}]
    cfg = normalize_config(cfg)
    # pt 4.12 22:00 -> sob 5.12 02:00 jako jeden odcinek (preheat 5.12 od 03:00 osobno)
    out = spans(cfg, "lazienka", 4, CTX, days=2)
    assert out[0] == ("04 22:00", "05 02:00", 21.0, "base")
    # sam 5.12 (sobota nie jest na liście dni) nadal ma ogon z piątku
    assert spans(cfg, "lazienka", 5, CTX)[0] == ("05 00:00", "05 02:00", 21.0, "base")


def test_segment_at_and_next_boundary():
    segs = resolve(CFG, "sypialnia", date(2026, 12, 3), 2, CTX)
    assert segment_at(segs, dt(3, "06:59")) is None
    assert segment_at(segs, dt(3, "07:00")).block_id == "syp-dzien"
    assert segment_at(segs, dt(3, "17:00")) is None
    assert next_boundary(segs, dt(3, "12:00")) == dt(3, "17:00")
    assert next_boundary(segs, dt(3, "18:00")) == dt(3, "20:00")
    assert next_boundary(segs, datetime(2027, 1, 1)) is None


def test_disabled_rules():
    cfg = default_config()
    cfg["rules"]["preheat"]["enabled"] = False
    cfg["rules"]["presence"]["enabled"] = False
    cfg["rules"]["kids"]["enabled"] = False
    cfg = normalize_config(cfg)
    assert spans(cfg, "salon_kuchnia", 2, CTX) == [("02 16:00", "02 22:00", 22.2, "base")]
    assert spans(cfg, "zielony", 2, CTX) == []


# ---------- regulator ----------
def test_hysteresis():
    d = controller.decide
    assert d(None, 21.8, 21.7, 22.2) == "heat"       # start bloku: do t_max
    assert d("heat", 22.1, 21.7, 22.2) == "heat"
    assert d("heat", 22.2, 21.7, 22.2) == "idle"
    assert d("idle", 21.9, 21.7, 22.2) == "idle"     # w paśmie: bez zmian
    assert d("idle", 21.6, 21.7, 22.2) == "heat"
    assert d("heat", None, 21.7, 22.2) == "self"
    assert d("self", 21.9, 21.7, 22.2) == "heat"


def test_ac_rules():
    assert controller.ac_should_start(20.0, 22.2, 2.0)
    assert not controller.ac_should_start(20.3, 22.2, 2.0)
    assert not controller.ac_should_start(None, 22.2, 2.0)
    assert controller.ac_should_stop(21.7, 21.7, 5, 60)
    assert controller.ac_should_stop(20.0, 21.7, 60, 60) == "limit czasu"
    assert controller.ac_should_stop(None, 21.7, 5, 60)
    assert controller.ac_should_stop(20.0, 21.7, 59, 60) is None


def test_in_window_wraps_midnight():
    w = controller.in_window
    assert w(21 * 60, 21 * 60, 9 * 60) and w(3 * 60, 21 * 60, 9 * 60) and w(8 * 60 + 59, 21 * 60, 9 * 60)
    assert not w(9 * 60, 21 * 60, 9 * 60) and not w(20 * 60 + 59, 21 * 60, 9 * 60)
    assert w(10 * 60, 9 * 60, 21 * 60) and not w(22 * 60, 9 * 60, 21 * 60)


def test_old_config_gets_display_for_default_ac_only():
    cfg = default_config()
    for zone in cfg["zones"].values():
        zone.pop("ac_display", None)
        zone.pop("ac_quiet_fan", None)
    cfg["zones"]["zielony"]["ac"] = "climate.inny"
    out = normalize_config(cfg)
    assert out["zones"]["sypialnia"]["ac_display"] == "switch.aux_cloud_1cd1d72b3929_scrdisp"
    assert out["zones"]["sypialnia"]["ac_quiet_fan"] == "silent"
    assert out["zones"]["zielony"]["ac_display"] is None
    assert out["zones"]["lazienka"]["ac_display"] is None


def test_method_migration_and_validation():
    cfg = default_config()
    for zone in cfg["zones"].values():
        zone.pop("method", None)
    out = normalize_config(cfg)
    assert {z: out["zones"][z]["method"] for z in out["zones"]} == {
        "sypialnia": "boost", "salon_kuchnia": "boost", "lazienka": "trv", "zielony": "boost"}
    assert out["zones"]["sypialnia"]["ac_enabled"] is True and out["zones"]["lazienka"]["ac_enabled"] is False
    out["zones"]["sypialnia"]["method"] = "ac"
    assert normalize_config(out)["zones"]["sypialnia"]["ac_enabled"] is False
    out["zones"]["lazienka"]["method"] = "ac"
    with pytest.raises(ValueError, match="wymaga klimatyzatora"):
        normalize_config(out)
