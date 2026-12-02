"""Sensor stanu na strefę (historia i diagnostyka)."""
from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .engine import HeatingEngine


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    engine: HeatingEngine = hass.data[DOMAIN]
    async_add_entities(ZoneSensor(engine, entry, zone_id) for zone_id in engine.zone_ids)


class ZoneSensor(SensorEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["heat", "idle", "self", "off"]
    _attr_translation_key = "zone"
    _attr_icon = "mdi:radiator"

    def __init__(self, engine: HeatingEngine, entry: ConfigEntry, zone_id: str) -> None:
        self._engine = engine
        self._zone_id = zone_id
        self._attr_unique_id = f"{entry.entry_id}_{zone_id}"
        self._attr_name = engine.config["zones"][zone_id]["name"]
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Harmonogram ogrzewania",
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._engine.async_add_listener(self._updated))

    @callback
    def _updated(self) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self) -> str | None:
        return self._engine.zone_status(self._zone_id).get("mode")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        status = self._engine.zone_status(self._zone_id)
        target = status.get("target") or {}
        return {
            "temperatura": status.get("temp"),
            "termometr": status.get("sensor"),
            "cel_min": target.get("t_min"),
            "cel_max": target.get("t_max"),
            "zrodlo": target.get("source"),
            "powod": status.get("reason"),
            "klimatyzator": status.get("ac") is not None,
            "tryb_testowy": self._engine.config["dry_run"],
        }
