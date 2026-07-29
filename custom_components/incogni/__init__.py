"""The Incogni integration."""

from __future__ import annotations

import logging

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api import IncogniApiClient
from .const import CONF_ACCOUNT_NAME, CONF_EMAIL, CONF_PASSWORD, DOMAIN
from .coordinator import IncogniDataUpdateCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Incogni from a config entry."""
    hass.data.setdefault(DOMAIN, {})

    # Incogni authentication is cookie-based, so cookies must remain isolated
    # per configured account instead of using Home Assistant's shared session.
    session = async_create_clientsession(
        hass,
        cookie_jar=aiohttp.CookieJar(unsafe=True),
    )

    client = IncogniApiClient(
        email=entry.data[CONF_EMAIL],
        password=entry.data[CONF_PASSWORD],
        session=session,
    )

    account_name = entry.data.get(CONF_ACCOUNT_NAME) or entry.data[CONF_EMAIL]
    coordinator = IncogniDataUpdateCoordinator(hass, client, account_name)
    try:
        await coordinator.async_config_entry_first_refresh()
    except Exception:
        session.detach()
        raise

    hass.data[DOMAIN][entry.entry_id] = {
        "coordinator": coordinator,
        "session": session,
    }

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        entry_data = hass.data[DOMAIN].pop(entry.entry_id, {})
        session = entry_data.get("session") if isinstance(entry_data, dict) else None
        if session is not None:
            session.detach()
    return unload_ok
