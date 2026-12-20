"""Config flow: one entry per account on xjuggler, jeedoo, OpenErotik or Dorcel Vision."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import aiohttp
import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .client import AuthError, SiteClient, SiteError
from .const import (
    CONF_COOKIES,
    CONF_SCAN_HOURS,
    CONF_SITE,
    CONF_TRANSIT_DAYS,
    DEFAULT_SCAN_HOURS,
    DEFAULT_TRANSIT_DAYS,
    DOMAIN,
    SITE_DORCEL,
    SITES,
)
from .dorcel import DorcelClient, account_id, has_login_cookie, parse_cookies

COOKIE_FIELD = "cookie_export"


async def _validate(hass, site: str, username: str, password: str) -> str | None:
    # Own short-lived session: Home Assistant's managed sessions must not be closed.
    session = aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar())
    try:
        await SiteClient(session, site, username, password).login()
    except AuthError:
        return "invalid_auth"
    except SiteError:
        return "cannot_connect"
    finally:
        await session.close()
    return None


async def _validate_cookies(cookies: list[dict[str, str]]) -> str | None:
    if not has_login_cookie(cookies):
        return "no_login_cookie"
    session = aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar())
    try:
        await DorcelClient(session, cookies).login()
    except AuthError:
        return "invalid_cookies"
    except SiteError:
        return "cannot_connect"
    finally:
        await session.close()
    return None


def _cookie_schema() -> vol.Schema:
    return vol.Schema({vol.Required(COOKIE_FIELD): TextSelector(TextSelectorConfig(multiline=True))})


class PtConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._site = user_input[CONF_SITE]
            if self._site == SITE_DORCEL:
                return await self.async_step_cookies()
            return await self.async_step_account()
        schema = vol.Schema(
            {
                vol.Required(CONF_SITE): SelectSelector(
                    SelectSelectorConfig(options=list(SITES), translation_key="site")
                ),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema)

    async def async_step_cookies(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Dorcel Vision: the cookies of a logged-in browser instead of a password."""
        errors: dict[str, str] = {}
        if user_input is not None:
            cookies = parse_cookies(user_input[COOKIE_FIELD])
            uid = account_id(cookies) or "account"
            await self.async_set_unique_id(f"{SITE_DORCEL}:{uid}")
            self._abort_if_unique_id_configured()
            error = await _validate_cookies(cookies)
            if error:
                errors["base"] = error
            else:
                return self.async_create_entry(
                    title=SITES[SITE_DORCEL]["name"],
                    data={CONF_SITE: SITE_DORCEL, CONF_USERNAME: "", CONF_PASSWORD: "",
                          CONF_COOKIES: cookies},
                )
        return self.async_show_form(step_id="cookies", data_schema=_cookie_schema(), errors=errors)

    async def async_step_account(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            site = self._site
            username = user_input[CONF_USERNAME].strip()
            await self.async_set_unique_id(f"{site}:{username.casefold()}")
            self._abort_if_unique_id_configured()
            error = await _validate(self.hass, site, username, user_input[CONF_PASSWORD])
            if error:
                errors["base"] = error
            else:
                return self.async_create_entry(
                    title=f"{SITES[site]['name']} – {username}",
                    data={CONF_SITE: site, CONF_USERNAME: username,
                          CONF_PASSWORD: user_input[CONF_PASSWORD]},
                )
        schema = vol.Schema(
            {
                vol.Required(CONF_USERNAME): TextSelector(),
                vol.Required(CONF_PASSWORD): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
            }
        )
        return self.async_show_form(
            step_id="account", data_schema=schema, errors=errors,
            description_placeholders={"site": SITES[self._site]["name"]},
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        if entry_data.get(CONF_SITE) == SITE_DORCEL:
            return await self.async_step_reauth_cookies()
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_cookies(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            cookies = parse_cookies(user_input[COOKIE_FIELD])
            error = await _validate_cookies(cookies)
            if error:
                errors["base"] = error
            else:
                return self.async_update_reload_and_abort(
                    entry, data={**entry.data, CONF_COOKIES: cookies}
                )
        return self.async_show_form(
            step_id="reauth_cookies", data_schema=_cookie_schema(), errors=errors,
            description_placeholders={"account": entry.title},
        )

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            error = await _validate(
                self.hass, entry.data[CONF_SITE], entry.data[CONF_USERNAME], user_input[CONF_PASSWORD]
            )
            if error:
                errors["base"] = error
            else:
                return self.async_update_reload_and_abort(
                    entry, data={**entry.data, CONF_PASSWORD: user_input[CONF_PASSWORD]}
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {vol.Required(CONF_PASSWORD): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD))}
            ),
            errors=errors,
            description_placeholders={"account": entry.title},
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return PtOptionsFlow()


class PtOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                data={k: int(v) for k, v in user_input.items()}
            )
        opts = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Required(CONF_SCAN_HOURS, default=opts.get(CONF_SCAN_HOURS, DEFAULT_SCAN_HOURS)):
                    NumberSelector(NumberSelectorConfig(min=1, max=48, step=1, unit_of_measurement="h")),
                vol.Required(CONF_TRANSIT_DAYS, default=opts.get(CONF_TRANSIT_DAYS, DEFAULT_TRANSIT_DAYS)):
                    NumberSelector(NumberSelectorConfig(min=1, max=60, step=1, unit_of_measurement="d")),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
