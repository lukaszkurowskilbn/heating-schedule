"""Testy silnika na prawdziwym rdzeniu Home Assistant (bez sieci)."""
from datetime import datetime
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.heating_schedule.const import DOMAIN
from custom_components.heating_schedule.core.model import default_config
from custom_components.heating_schedule.engine import HeatingEngine

TRV_ATTRS = {"temperature": 16.0, "preset_modes": ["auto", "manual"], "preset_mode": "auto",
             "hvac_modes": ["off", "heat"]}
EVENTS = [{"start": "2026-12-01", "end": "2026-12-02", "summary": "Praca dzień"}]


def local(day, hour, minute=0):
    return datetime(2026, 12, day, hour, minute, tzinfo=dt_util.get_default_time_zone())


@pytest.fixture
async def env(hass: HomeAssistant):
    await hass.config.async_set_time_zone("Europe/Warsaw")
    for trv in ("niebieski", "salon", "kuchnia", "lazienka", "chlopcy_grzejniki"):
        hass.states.async_set(f"climate.{trv}", "off", TRV_ATTRS)
    hass.states.async_set("sensor.termometr_niebieski_temperatura", "20.0")
    hass.states.async_set("sensor.salon_temperatura", "18.1")
    hass.states.async_set("sensor.lazienka_temperatura", "17.6")
    hass.states.async_set("sensor.chlopcy_termometr_temperatura", "unavailable")
    hass.states.async_set("climate.aux_cloud_1cd1d72b3929_ac", "off", {"temperature": 23})
    hass.states.async_set("climate.aux_cloud_1cd1d72b6079_ac", "off", {"temperature": 25})
    hass.states.async_set("climate.lukasz_salon", "off", {"temperature": 21})
    hass.states.async_set("switch.salon_switch_1", "off")

    calls = {name: async_mock_service(hass, "climate", name)
             for name in ("set_hvac_mode", "set_temperature", "set_preset_mode")}

    async def get_events(call: ServiceCall):
        return {call.data["entity_id"]: {"events": EVENTS}}

    hass.services.async_register("calendar", "get_events", get_events,
                                 supports_response=SupportsResponse.ONLY)
    return calls


async def start(hass, when, dry=False, mutate=None):
    cfg = default_config()
    cfg["dry_run"] = dry
    if mutate:
        mutate(cfg)
    with patch("homeassistant.helpers.storage.Store.async_load", return_value=cfg), \
         patch("custom_components.heating_schedule.engine.dt_util.now", return_value=when):
        engine = HeatingEngine(hass)
        await engine.async_start()
        await hass.async_block_till_done()
    return engine


def sent(calls, service, entity):
    return [c.data for c in calls[service] if c.data["entity_id"] == entity]


async def test_dry_run_sends_nothing(hass, env):
    engine = await start(hass, local(3, 10), dry=True)
    status = engine.status()
    assert status["dry_run"] is True and status["calendar_ok"] is True
    syp = status["zones"]["sypialnia"]
    assert syp["mode"] == "heat" and syp["target"]["t_max"] == 22.2 and syp["temp"] == 20.0
    assert syp["trvs"]["climate.niebieski"]["dry"] is True
    assert syp["ac"]["dry"] is True            # 20.0 <= 22.2 - 2.0 -> dogrzewanie (symulowane)
    assert all(not c for c in env.values())
    await engine.async_stop()


async def test_live_heats_trv_and_ac(hass, env):
    engine = await start(hass, local(3, 10))
    assert sent(env, "set_hvac_mode", "climate.niebieski") == [
        {"entity_id": "climate.niebieski", "hvac_mode": "heat"}]
    assert sent(env, "set_preset_mode", "climate.niebieski")[0]["preset_mode"] == "manual"
    assert sent(env, "set_temperature", "climate.niebieski")[0]["temperature"] == 35.0
    assert sent(env, "set_hvac_mode", "climate.aux_cloud_1cd1d72b3929_ac")[0]["hvac_mode"] == "heat"
    assert sent(env, "set_temperature", "climate.aux_cloud_1cd1d72b3929_ac")[0]["temperature"] == 26
    # łazienka o 10:00 poza harmonogramem i już off -> żadnej komendy
    assert not sent(env, "set_hvac_mode", "climate.lazienka")
    # salon czw 3.12: Magda w domu (brak zmiany) -> grzeje oba grzejniki
    for trv in ("climate.salon", "climate.kuchnia"):
        assert sent(env, "set_temperature", trv)[0]["temperature"] == 35.0
    await engine.async_stop()


async def test_ac_not_taken_over_when_already_running(hass, env):
    hass.states.async_set("climate.aux_cloud_1cd1d72b3929_ac", "heat", {"temperature": 23})
    engine = await start(hass, local(3, 10))
    assert not sent(env, "set_hvac_mode", "climate.aux_cloud_1cd1d72b3929_ac")
    assert engine.status()["zones"]["sypialnia"]["ac"] is None
    await engine.async_stop()


async def test_missing_sensor_falls_back_to_trv_self_regulation(hass, env):
    hass.states.async_set("sensor.salon_express_temperatura", "unavailable")
    engine = await start(hass, local(3, 18))   # chłopcy w domu, termometr unavailable
    zielony = engine.status()["zones"]["zielony"]
    assert zielony["mode"] == "self" and zielony["temp"] is None
    assert sent(env, "set_temperature", "climate.chlopcy_grzejniki")[0]["temperature"] == 22.0
    assert not sent(env, "set_hvac_mode", "climate.aux_cloud_1cd1d72b6079_ac")
    await engine.async_stop()


async def test_preheat_at_3am_on_day_shift(hass, env):
    engine = await start(hass, local(1, 3, 5))
    zones = engine.status()["zones"]
    for zone in ("sypialnia", "salon_kuchnia", "lazienka"):
        assert zones[zone]["target"]["source"] == "preheat", zone
        assert zones[zone]["mode"] == "heat"
    assert zones["zielony"]["target"]["source"] == "kids_night"
    await engine.async_stop()


async def test_hysteresis_stops_at_max_and_ac_stops_at_min(hass, env):
    engine = await start(hass, local(3, 10))
    hass.states.async_set("climate.niebieski", "heat", {**TRV_ATTRS, "temperature": 35.0, "preset_mode": "manual"})
    hass.states.async_set("climate.aux_cloud_1cd1d72b3929_ac", "heat", {"temperature": 26})
    with patch("custom_components.heating_schedule.engine.dt_util.now", return_value=local(3, 10, 20)):
        hass.states.async_set("sensor.termometr_niebieski_temperatura", "21.8")
        await hass.async_block_till_done()
        assert engine.status()["zones"]["sypialnia"]["ac"] is None
        assert sent(env, "set_hvac_mode", "climate.aux_cloud_1cd1d72b3929_ac")[-1]["hvac_mode"] == "off"
        assert engine.status()["zones"]["sypialnia"]["mode"] == "heat"
        hass.states.async_set("sensor.termometr_niebieski_temperatura", "22.3")
        await hass.async_block_till_done()
    assert engine.status()["zones"]["sypialnia"]["mode"] == "idle"
    assert sent(env, "set_hvac_mode", "climate.niebieski")[-1]["hvac_mode"] == "off"
    await engine.async_stop()


async def test_manual_on_detected_outside_schedule(hass, env):
    engine = await start(hass, local(1, 12))   # wt, Praca dzień: salon dopiero od 16
    assert engine.status()["zones"]["salon_kuchnia"]["mode"] == "off"
    with patch("custom_components.heating_schedule.engine.dt_util.now", return_value=local(1, 12, 30)):
        hass.states.async_set("climate.salon", "heat", {**TRV_ATTRS, "temperature": 24.0})
        await hass.async_block_till_done()
        zone = engine.status()["zones"]["salon_kuchnia"]
    assert zone["manual"] == {"kind": "heat", "until": "2026-12-01T16:00"}
    assert zone["target"]["source"] == "manual" and zone["mode"] == "heat"
    assert sent(env, "set_temperature", "climate.kuchnia")[-1]["temperature"] == 35.0
    await engine.async_stop()


async def test_light_extends_salon_past_22(hass, env):
    hass.states.async_set("sensor.salon_temperatura", "21.0")
    engine = await start(hass, local(3, 21, 59))
    assert engine.status()["zones"]["salon_kuchnia"]["target"]["source"] in ("base", "presence")
    hass.states.async_set("switch.salon_switch_1", "on")
    with patch("custom_components.heating_schedule.engine.dt_util.now", return_value=local(3, 22, 1)):
        await engine.async_tick()
        zone = engine.status()["zones"]["salon_kuchnia"]
        assert zone["target"]["source"] == "light" and zone["target"]["until"] == "2026-12-04T02:00"
        hass.states.async_set("switch.salon_switch_1", "off")
        await hass.async_block_till_done()
        assert engine.status()["zones"]["salon_kuchnia"]["mode"] == "off"
    await engine.async_stop()


async def test_retry_then_notify_when_trv_ignores_command(hass, env):
    engine = await start(hass, local(3, 17, 30))
    n0 = len(sent(env, "set_temperature", "climate.lazienka"))
    assert n0 == 1
    for minute in range(31, 37):
        with patch("custom_components.heating_schedule.engine.dt_util.now", return_value=local(3, 17, minute)):
            await engine.async_tick()
    assert len(sent(env, "set_temperature", "climate.lazienka")) == 4      # 1 + 3 ponowienia, potem backoff
    assert "trv_climate.lazienka" in engine._notified
    await engine.async_stop()


async def test_setup_entry_ws_and_sensors(hass, env, hass_ws_client):
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    with patch("custom_components.heating_schedule.engine.dt_util.now", return_value=local(3, 10)):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        client = await hass_ws_client(hass)
        await client.send_json({"id": 1, "type": "heating_schedule/get"})
        msg = await client.receive_json()
        assert msg["success"], msg
        assert msg["result"]["config"]["dry_run"] is True
        assert len(msg["result"]["timeline"]["zones"]["lazienka"]) == 7
        assert hass.states.get("sensor.harmonogram_ogrzewania_lazienka").state == "off"

        cfg = msg["result"]["config"]
        cfg["zones"]["lazienka"]["blocks"][0]["t_min"] = 30
        await client.send_json({"id": 2, "type": "heating_schedule/set_config", "config": cfg})
        msg = await client.receive_json()
        assert not msg["success"] and "t_min" in msg["error"]["message"]

        cfg["zones"]["lazienka"]["blocks"][0].update(t_min=20.0, t_max=21.0, start="09:00")
        cfg["zones"]["lazienka"]["sensors"] = ["sensor.salon_temperatura"]
        await client.send_json({"id": 3, "type": "heating_schedule/set_config", "config": cfg})
        msg = await client.receive_json()
        assert msg["success"], msg
        laz = msg["result"]["status"]["zones"]["lazienka"]
        assert laz["sensor"] == "sensor.salon_temperatura" and laz["target"]["t_max"] == 21.0

        await client.send_json({"id": 4, "type": "heating_schedule/override", "zone": "lazienka", "kind": "off"})
        msg = await client.receive_json()
        assert msg["result"]["status"]["zones"]["lazienka"]["manual"]["kind"] == "off"

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_zielony_uses_moved_thermometer(hass, env):
    hass.states.async_set("sensor.salon_express_temperatura", "18.3")
    engine = await start(hass, local(3, 18))
    zielony = engine.status()["zones"]["zielony"]
    assert zielony["sensor"] == "sensor.salon_express_temperatura" and zielony["mode"] == "heat"
    assert zielony["target"]["t_min"] == 21.0 and zielony["target"]["t_max"] == 21.5
    assert sent(env, "set_temperature", "climate.chlopcy_grzejniki")[0]["temperature"] == 35.0
    # 18.3 <= 21.5 - 2.0 -> klimatyzator dogrzewa
    assert sent(env, "set_hvac_mode", "climate.aux_cloud_1cd1d72b6079_ac")[0]["hvac_mode"] == "heat"
    assert engine.status()["zones"]["salon_kuchnia"]["sensor"] == "sensor.salon_temperatura"
    await engine.async_stop()


async def test_calendar_failure_is_retried_after_a_minute(hass, env):
    from homeassistant.exceptions import ServiceNotFound
    real = hass.services.async_call
    state = {"fail": True}

    async def flaky(domain, service, *args, **kwargs):
        if (domain, service) == ("calendar", "get_events") and state["fail"]:
            raise ServiceNotFound(domain, service)
        return await real(domain, service, *args, **kwargs)

    with patch.object(type(hass.services), "async_call", side_effect=flaky):
        engine = await start(hass, local(1, 3, 5))
        assert engine.status()["calendar_ok"] is False
        assert engine.status()["zones"]["sypialnia"]["mode"] == "off"      # bez zmian nie ma dogrzewania
        state["fail"] = False
        with patch("custom_components.heating_schedule.engine.dt_util.now", return_value=local(1, 3, 6)):
            await engine.async_tick()
        assert engine.status()["calendar_ok"] is True
        assert engine.status()["zones"]["sypialnia"]["target"]["source"] == "preheat"
    await engine.async_stop()


async def test_boot_grace_does_not_touch_trvs_without_thermometer(hass, env):
    from homeassistant.core import CoreState
    hass.states.async_set("sensor.termometr_niebieski_temperatura", "unavailable")
    hass.set_state(CoreState.starting)
    engine = await start(hass, local(3, 10))
    assert engine.last_tick is None                                       # czeka na start HA
    with patch("custom_components.heating_schedule.engine.dt_util.now", return_value=local(3, 10, 1)):
        hass.set_state(CoreState.running)
        await engine._handle_started(hass)
        syp = engine.status()["zones"]["sypialnia"]
        assert "czekam na termometr" in syp["reason"]
        assert not sent(env, "set_temperature", "climate.niebieski")
        assert "sensor_sypialnia" not in engine._notified
    with patch("custom_components.heating_schedule.engine.dt_util.now", return_value=local(3, 10, 5)):
        await engine.async_tick()                                         # po okresie ochronnym: tryb awaryjny
        assert engine.status()["zones"]["sypialnia"]["mode"] == "self"
        assert "sensor_sypialnia" in engine._notified
    await engine.async_stop()


async def test_boot_grace_waits_for_school_plan(hass, env):
    from homeassistant.core import CoreState
    hass.states.async_set("sensor.salon_express_temperatura", "18.8")
    hass.set_state(CoreState.starting)
    engine = await start(hass, local(3, 10))          # czw 10:00, sensory Vultron jeszcze nie istnieją
    with patch("custom_components.heating_schedule.engine.dt_util.now", return_value=local(3, 10, 1)):
        hass.set_state(CoreState.running)
        await engine._handle_started(hass)
        assert "czekam na plan lekcji" in engine.status()["zones"]["zielony"]["reason"]
        assert not sent(env, "set_temperature", "climate.chlopcy_grzejniki")
        assert not sent(env, "set_hvac_mode", "climate.aux_cloud_1cd1d72b6079_ac")
        lessons = {"lekcje": [{"d": "2026-12-03", "g": "08:00-14:20", "st": ""}]}
        for kid in ("adrian", "damian"):
            for week in ("curr", "next"):
                hass.states.async_set(f"sensor.vultron_plan_{kid}_kurowski_{week}", "5", lessons)
        await hass.async_block_till_done()
        assert engine.status()["zones"]["zielony"]["reason"] == "Poza harmonogramem"
    await engine.async_stop()


def _presence_block(cfg):
    cfg["zones"]["sypialnia"]["blocks"][0]["presence"] = ["device_tracker.kiui_moto"]


async def test_block_paused_when_phone_away_after_delay(hass, env):
    hass.states.async_set("device_tracker.kiui_moto", "not_home")
    engine = await start(hass, local(3, 10), mutate=_presence_block)
    assert engine.status()["zones"]["sypialnia"]["mode"] == "heat"        # zwłoka 10 min: jeszcze grzeje
    with patch("custom_components.heating_schedule.engine.dt_util.now", return_value=local(3, 10, 11)):
        await engine.async_tick()
        syp = engine.status()["zones"]["sypialnia"]
        assert syp["mode"] == "off" and "nikogo nie ma" in syp["reason"]
        hass.states.async_set("device_tracker.kiui_moto", "home")
        await hass.async_block_till_done()
        assert engine.status()["zones"]["sypialnia"]["mode"] == "heat"    # powrót: od razu grzeje
        # wieczorny blok bez warunku działa niezależnie od telefonu
    hass.states.async_set("device_tracker.kiui_moto", "not_home")
    with patch("custom_components.heating_schedule.engine.dt_util.now", return_value=local(3, 21)):
        await engine.async_tick()
        assert engine.status()["zones"]["sypialnia"]["target"]["t_max"] == 22.0
    await engine.async_stop()


async def test_presence_unknown_tracker_keeps_heating(hass, env):
    hass.states.async_set("device_tracker.kiui_moto", "unknown")
    engine = await start(hass, local(3, 10), mutate=_presence_block)
    with patch("custom_components.heating_schedule.engine.dt_util.now", return_value=local(3, 11)):
        await engine.async_tick()
        assert engine.status()["zones"]["sypialnia"]["mode"] == "heat"
    await engine.async_stop()


async def test_going_live_drops_simulated_ac_and_starts_real_one(hass, env):
    engine = await start(hass, local(3, 10), dry=True)
    assert engine.status()["zones"]["sypialnia"]["ac"]["dry"] is True
    cfg = dict(engine.config, dry_run=False)
    with patch("custom_components.heating_schedule.engine.dt_util.now", return_value=local(3, 10, 5)):
        await engine.async_set_config(cfg)
    assert engine.status()["zones"]["sypialnia"]["ac"]["dry"] is False
    assert sent(env, "set_hvac_mode", "climate.aux_cloud_1cd1d72b3929_ac")[0]["hvac_mode"] == "heat"
    await engine.async_stop()


AC_ATTRS = {"temperature": 23, "fan_mode": "low", "fan_modes": ["auto", "low", "silent"]}


async def _quiet_env(hass):
    hass.states.async_set("climate.aux_cloud_1cd1d72b3929_ac", "off", AC_ATTRS)
    hass.states.async_set("switch.aux_cloud_1cd1d72b3929_scrdisp", "on")
    hass.states.async_set("sensor.termometr_niebieski_temperatura", "18.0")
    return {
        "fan": async_mock_service(hass, "climate", "set_fan_mode"),
        "off": async_mock_service(hass, "homeassistant", "turn_off"),
        "on": async_mock_service(hass, "homeassistant", "turn_on"),
    }


async def test_night_boost_is_silent_with_display_off_and_restores(hass, env):
    calls = await _quiet_env(hass)
    engine = await start(hass, local(3, 21, 30))             # czw 21:30, blok wieczorny 21-22, brakuje 4°C
    assert engine.status()["zones"]["sypialnia"]["ac"] == {"since": "2026-12-03T21:30", "dry": False, "quiet": True}
    assert [c.data for c in calls["fan"]] == [{"entity_id": "climate.aux_cloud_1cd1d72b3929_ac", "fan_mode": "silent"}]
    assert [c.data["entity_id"] for c in calls["off"]] == ["switch.aux_cloud_1cd1d72b3929_scrdisp"]
    hass.states.async_set("climate.aux_cloud_1cd1d72b3929_ac", "heat", {**AC_ATTRS, "temperature": 26, "fan_mode": "silent"})
    with patch("custom_components.heating_schedule.engine.dt_util.now", return_value=local(3, 21, 50)):
        hass.states.async_set("sensor.termometr_niebieski_temperatura", "21.2")   # dolna granica osiągnięta
        await hass.async_block_till_done()
    assert engine.status()["zones"]["sypialnia"]["ac"] is None
    assert calls["fan"][-1].data["fan_mode"] == "low"                             # poprzedni bieg wraca
    assert sent(env, "set_hvac_mode", "climate.aux_cloud_1cd1d72b3929_ac")[-1]["hvac_mode"] == "off"
    assert [c.data["entity_id"] for c in calls["on"]] == ["switch.aux_cloud_1cd1d72b3929_scrdisp"]
    await engine.async_stop()


async def test_day_boost_keeps_fan_and_display(hass, env):
    calls = await _quiet_env(hass)
    engine = await start(hass, local(3, 10))                 # 10:00, poza trybem cichym
    assert engine.status()["zones"]["sypialnia"]["ac"]["quiet"] is False
    assert not calls["fan"] and not calls["off"]
    await engine.async_stop()


async def test_boost_running_at_21_switches_to_quiet(hass, env):
    calls = await _quiet_env(hass)
    engine = await start(hass, local(3, 20, 30))             # start 20:30, jeszcze głośno
    assert not calls["fan"]
    hass.states.async_set("climate.aux_cloud_1cd1d72b3929_ac", "heat", {**AC_ATTRS, "temperature": 26})
    with patch("custom_components.heating_schedule.engine.dt_util.now", return_value=local(3, 21, 0)):
        await engine.async_tick()
    assert calls["fan"][-1].data["fan_mode"] == "silent" and len(calls["off"]) == 1
    assert engine.status()["zones"]["sypialnia"]["ac"]["quiet"] is True
    await engine.async_stop()


async def test_quiet_mode_can_be_disabled(hass, env):
    calls = await _quiet_env(hass)
    engine = await start(hass, local(3, 21, 30), mutate=lambda c: c["control"].update(quiet_enabled=False))
    assert engine.status()["zones"]["sypialnia"]["ac"]["quiet"] is False and not calls["fan"]
    await engine.async_stop()


def _method(zone, value):
    return lambda cfg: cfg["zones"][zone].update(method=value)


SYP_AC = "climate.aux_cloud_1cd1d72b3929_ac"


async def test_method_ac_heats_with_ac_only_and_stops_at_max(hass, env):
    engine = await start(hass, local(3, 10), mutate=_method("sypialnia", "ac"))     # 20.0°C, blok 21.7-22.2
    assert sent(env, "set_hvac_mode", SYP_AC)[0]["hvac_mode"] == "heat"
    assert sent(env, "set_temperature", SYP_AC)[0]["temperature"] == 26.0
    assert not sent(env, "set_temperature", "climate.niebieski")                   # głowica zostaje zamknięta
    assert engine.status()["zones"]["sypialnia"]["ac"] is None                     # to nie "szybkie dogrzewanie"
    hass.states.async_set(SYP_AC, "heat", {"temperature": 26.0})
    with patch("custom_components.heating_schedule.engine.dt_util.now", return_value=local(3, 10, 30)):
        hass.states.async_set("sensor.termometr_niebieski_temperatura", "22.3")
        await hass.async_block_till_done()
    assert engine.status()["zones"]["sypialnia"]["mode"] == "idle"
    assert sent(env, "set_hvac_mode", SYP_AC)[-1]["hvac_mode"] == "off"
    await engine.async_stop()


async def test_method_both_runs_trv_and_ac_together(hass, env):
    engine = await start(hass, local(3, 10), mutate=_method("sypialnia", "both"))
    assert sent(env, "set_temperature", "climate.niebieski")[0]["temperature"] == 35.0
    assert sent(env, "set_temperature", SYP_AC)[0]["temperature"] == 26.0
    trvs = engine.status()["zones"]["sypialnia"]["trvs"]
    assert set(trvs) == {"climate.niebieski", SYP_AC}
    await engine.async_stop()


async def test_method_trv_never_touches_ac(hass, env):
    engine = await start(hass, local(3, 10), mutate=_method("sypialnia", "trv"))
    assert not sent(env, "set_hvac_mode", SYP_AC) and engine.status()["zones"]["sypialnia"]["ac"] is None
    await engine.async_stop()


async def test_method_ac_leaves_cooling_alone(hass, env):
    hass.states.async_set(SYP_AC, "cool", {"temperature": 22})
    engine = await start(hass, local(3, 10), mutate=_method("sypialnia", "ac"))
    assert not sent(env, "set_hvac_mode", SYP_AC)
    assert engine.status()["zones"]["sypialnia"]["trvs"][SYP_AC]["foreign"] is True
    await engine.async_stop()


async def test_switching_method_from_ac_to_trv_turns_ac_off(hass, env):
    engine = await start(hass, local(3, 10), mutate=_method("sypialnia", "ac"))
    hass.states.async_set(SYP_AC, "heat", {"temperature": 26.0})
    cfg = engine.config
    cfg["zones"]["sypialnia"]["method"] = "trv"
    with patch("custom_components.heating_schedule.engine.dt_util.now", return_value=local(3, 10, 10)):
        await engine.async_set_config(cfg)
    assert sent(env, "set_hvac_mode", SYP_AC)[-1]["hvac_mode"] == "off"
    assert sent(env, "set_temperature", "climate.niebieski")[-1]["temperature"] == 35.0
    await engine.async_stop()


async def test_method_ac_manual_off_on_ac_pauses_zone(hass, env):
    engine = await start(hass, local(3, 10), mutate=_method("sypialnia", "ac"))
    hass.states.async_set(SYP_AC, "heat", {"temperature": 26.0})
    await hass.async_block_till_done()
    with patch("custom_components.heating_schedule.engine.dt_util.now", return_value=local(3, 10, 30)):
        hass.states.async_set(SYP_AC, "off", {"temperature": 26.0})                # ktoś zgasił pilotem
        await hass.async_block_till_done()
        zone = engine.status()["zones"]["sypialnia"]
    assert zone["manual"] == {"kind": "off", "until": "2026-12-03T14:30"} and zone["mode"] == "off"   # limit 4 h
    await engine.async_stop()


async def test_method_ac_night_is_silent_and_restored_in_the_morning(hass, env):
    calls = await _quiet_env(hass)
    engine = await start(hass, local(3, 21, 30), mutate=_method("sypialnia", "ac"))
    assert [c.data["fan_mode"] for c in calls["fan"]] == ["silent"]
    assert [c.data["entity_id"] for c in calls["off"]] == ["switch.aux_cloud_1cd1d72b3929_scrdisp"]
    hass.states.async_set(SYP_AC, "heat", {**AC_ATTRS, "temperature": 26.0, "fan_mode": "silent"})
    with patch("custom_components.heating_schedule.engine.dt_util.now", return_value=local(3, 22, 0)):
        await engine.async_tick()
    assert len(calls["fan"]) == 1 and len(calls["off"]) == 1                        # raz na noc, bez powtarzania
    with patch("custom_components.heating_schedule.engine.dt_util.now", return_value=local(4, 9, 0)):
        await engine.async_tick()                                                    # pt 9:00, blok dzienny, koniec ciszy
    assert calls["fan"][-1].data["fan_mode"] == "low"
    assert [c.data["entity_id"] for c in calls["on"]] == ["switch.aux_cloud_1cd1d72b3929_scrdisp"]
    await engine.async_stop()
