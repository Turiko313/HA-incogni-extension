"""Config flow for the Incogni integration."""

from __future__ import annotations

import logging
from typing import Any

import aiohttp
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api import (
    IncogniApiClient,
    IncogniApiError,
    IncogniAuthError,
    IncogniConnectionError,
    IncogniTwoFactorRequired,
)
from .const import CONF_ACCOUNT_NAME, CONF_EMAIL, CONF_PASSWORD, DOMAIN

_LOGGER = logging.getLogger(__name__)

STEP_USER_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_EMAIL): str,
        vol.Required(CONF_PASSWORD): str,
        vol.Optional(CONF_ACCOUNT_NAME, default=""): str,
    }
)


async def _validate_credentials(
    hass: HomeAssistant, data: dict[str, Any]
) -> dict[str, Any]:
    """Validate user credentials against the Incogni API."""
    session = async_create_clientsession(
        hass,
        auto_cleanup=False,
        cookie_jar=aiohttp.CookieJar(unsafe=True),
    )
    client = IncogniApiClient(
        email=data[CONF_EMAIL],
        password=data[CONF_PASSWORD],
        session=session,
    )
    try:
        await client.get_dashboard_data()
    finally:
        session.detach()
    return {}


class IncogniConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle the configuration flow for Incogni."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle the initial step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            email = user_input[CONF_EMAIL].strip().lower()
            password = user_input[CONF_PASSWORD]
            account_name = user_input.get(CONF_ACCOUNT_NAME, "").strip() or email

            # Unique ID per account (based on email)
            await self.async_set_unique_id(email)
            self._abort_if_unique_id_configured()

            try:
                await _validate_credentials(
                    self.hass,
                    {CONF_EMAIL: email, CONF_PASSWORD: password},
                )
            except IncogniTwoFactorRequired:
                errors["base"] = "two_factor_required"
            except IncogniAuthError:
                errors["base"] = "invalid_auth"
            except IncogniConnectionError:
                errors["base"] = "cannot_connect"
            except IncogniApiError:
                errors["base"] = "unknown"
            except Exception:  # pylint: disable=broad-except
                _LOGGER.exception("Unexpected exception during Incogni authentication")
                errors["base"] = "unknown"
            else:
                return self.async_create_entry(
                    title=account_name,
                    data={
                        CONF_EMAIL: email,
                        CONF_PASSWORD: password,
                        CONF_ACCOUNT_NAME: account_name,
                    },
                )

        return self.async_show_form(
            step_id="user",
            data_schema=STEP_USER_DATA_SCHEMA,
            errors=errors,
        )

    async def async_step_reauth(self, _entry_data: dict[str, Any]) -> FlowResult:
        """Handle re-authentication when credentials become invalid."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Confirm re-authentication."""
        errors: dict[str, str] = {}

        reauth_entry = self.hass.config_entries.async_get_entry(
            self.context["entry_id"]
        )
        if reauth_entry is None:
            return self.async_abort(reason="unknown")

        existing_email = reauth_entry.data[CONF_EMAIL].strip().lower()

        if user_input is not None:
            email = user_input[CONF_EMAIL].strip().lower()
            password = user_input[CONF_PASSWORD]

            if email != existing_email:
                errors["base"] = "invalid_auth"
            else:
                try:
                    await _validate_credentials(
                        self.hass,
                        {CONF_EMAIL: email, CONF_PASSWORD: password},
                    )
                except IncogniTwoFactorRequired:
                    errors["base"] = "two_factor_required"
                except IncogniAuthError:
                    errors["base"] = "invalid_auth"
                except IncogniConnectionError:
                    errors["base"] = "cannot_connect"
                except IncogniApiError:
                    errors["base"] = "unknown"
                except Exception:  # pylint: disable=broad-except
                    _LOGGER.exception(
                        "Unexpected error during Incogni re-authentication"
                    )
                    errors["base"] = "unknown"
                else:
                    self.hass.config_entries.async_update_entry(
                        reauth_entry,
                        data={
                            **reauth_entry.data,
                            CONF_EMAIL: email,
                            CONF_PASSWORD: password,
                        },
                    )
                    await self.hass.config_entries.async_reload(reauth_entry.entry_id)
                    return self.async_abort(reason="reauth_successful")

        reauth_schema = vol.Schema(
            {
                vol.Required(CONF_EMAIL, default=existing_email): str,
                vol.Required(CONF_PASSWORD): str,
            }
        )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=reauth_schema,
            errors=errors,
        )
