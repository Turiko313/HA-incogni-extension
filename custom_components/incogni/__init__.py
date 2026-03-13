"""The Incogni integration."""
from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import IncogniApiClient, IncogniAuthError, IncogniConnectionError
from .const import CONF_ACCOUNT_NAME, CONF_EMAIL, CONF_PASSWORD, DOMAIN
from .coordinator import IncogniDataUpdateCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Incogni from a config entry."""
    hass.data.setdefault(DOMAIN, {})

    session = async_get_clientsession(hass)
    client = IncogniApiClient(
        email=entry.data[CONF_EMAIL],
        password=entry.data[CONF_PASSWORD],
        session=session,
    )

    try:
        await client.authenticate()
    except IncogniAuthError as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except IncogniConnectionError as err:
        raise ConfigEntryNotReady(str(err)) from err

    account_name = entry.data.get(CONF_ACCOUNT_NAME) or entry.data[CONF_EMAIL]
    coordinator = IncogniDataUpdateCoordinator(hass, client, account_name)
    await coordinator.async_config_entry_first_refresh()

    hass.data[DOMAIN][entry.entry_id] = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)
    return unload_ok
