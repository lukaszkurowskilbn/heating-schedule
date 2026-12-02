"""WebSocket API dla panelu."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback

from .const import DOMAIN, TIMELINE_DAYS, VERSION
from .engine import HeatingEngine


def _engine(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg_id: int) -> HeatingEngine | None:
    engine = hass.data.get(DOMAIN)
    if engine is None:
        connection.send_error(msg_id, "not_loaded", "Integracja nie jest załadowana")
    return engine


@callback
def async_register(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, ws_get)
    websocket_api.async_register_command(hass, ws_set_config)
    websocket_api.async_register_command(hass, ws_override)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/get"})
@callback
def ws_get(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    if (engine := _engine(hass, connection, msg["id"])) is None:
        return
    connection.send_result(msg["id"], {
        "version": VERSION,
        "config": engine.config,
        "status": engine.status(),
        "timeline": engine.timeline(TIMELINE_DAYS),
    })


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/set_config",
    vol.Required("config"): dict,
})
@websocket_api.async_response
async def ws_set_config(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    if (engine := _engine(hass, connection, msg["id"])) is None:
        return
    try:
        config = await engine.async_set_config(msg["config"])
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_config", str(err))
        return
    connection.send_result(msg["id"], {
        "config": config,
        "status": engine.status(),
        "timeline": engine.timeline(TIMELINE_DAYS),
    })


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/override",
    vol.Required("zone"): str,
    vol.Required("kind"): vol.In(["heat", "off", "clear"]),
    vol.Optional("hours"): vol.All(vol.Coerce(float), vol.Range(min=0.25, max=24)),
})
@websocket_api.async_response
async def ws_override(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    if (engine := _engine(hass, connection, msg["id"])) is None:
        return
    try:
        await engine.async_override(msg["zone"], msg["kind"], msg.get("hours"))
    except ValueError as err:
        connection.send_error(msg["id"], "invalid", str(err))
        return
    connection.send_result(msg["id"], {"status": engine.status()})
