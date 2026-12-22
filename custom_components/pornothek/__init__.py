"""Pornothek: wishlists, orders and bought titles of adult film shops with cover cards."""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta
from pathlib import Path

import aiohttp
from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.helpers.typing import ConfigType

from .client import SiteClient
from .const import (
    CARD_URL,
    CONF_COOKIES,
    CONF_SITE,
    DATA_DIR,
    DOMAIN,
    LOCAL_SCAN_HOURS,
    SITE_DORCEL,
    VERSION,
)
from .coordinator import Hub, PtCoordinator
from .dorcel import DorcelClient
from .store import Store
from .views import CoverView, LocalCoverView, async_register_websocket

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.SENSOR]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Serve the card once, independent of entries."""
    path = Path(__file__).parent / "frontend" / "pornothek-karten.js"
    await hass.http.async_register_static_paths(
        [StaticPathConfig(CARD_URL, str(path), cache_headers=False)]
    )
    if "frontend" in hass.config.components:
        add_extra_js_url(hass, f"{CARD_URL}?v={VERSION}")
    hass.http.register_view(CoverView(hass))
    hass.http.register_view(LocalCoverView(hass))
    async_register_websocket(hass)

    async def scan_collection(call: ServiceCall) -> dict:
        hub = hass.data.get(DOMAIN)
        films = await hub.scan_collection() if hub else None
        return {"films": films}

    hass.services.async_register(
        DOMAIN, "scan_collection", scan_collection, supports_response=SupportsResponse.OPTIONAL
    )
    return True


async def _hub(hass: HomeAssistant) -> Hub:
    """The one shared hub. Entries are set up in parallel, so creating it is
    guarded by a lock; otherwise each entry could get a hub of its own and the
    card would read an index that the background downloads never update."""
    lock = hass.data.setdefault(f"{DOMAIN}_lock", asyncio.Lock())
    async with lock:
        hub = hass.data.get(DOMAIN)
        if hub is None:
            base = Path(hass.config.path(DATA_DIR))
            store = await hass.async_add_executor_job(Store, base)
            hub = Hub(hass, store)
            hass.data[DOMAIN] = hub

            @callback
            def _scan(_now=None) -> None:
                # Also after a start: Home Assistant may start several times a day, and a
                # full read keeps all drives busy for a quarter of an hour.
                if hub.scan_can_wait():
                    return
                # A background task: reading the share takes a while and must
                # not hold up the end of Home Assistant's start.
                hass.async_create_background_task(hub.scan_collection(), f"{DOMAIN}_scan")

            hass.async_create_background_task(hub.mediawizz.async_start(), f"{DOMAIN}_mediawizz")
            # The collection is read a while after start and then once a day, unless
            # MediaWizz reports what changes. Both get the callback itself: wrapped in
            # a lambda it would run in a worker thread, where no task can be started.
            hub.unsubs = [
                async_call_later(hass, timedelta(minutes=3), _scan),
                async_track_time_interval(hass, _scan, timedelta(hours=LOCAL_SCAN_HOURS)),
            ]
    return hub


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    hub = await _hub(hass)
    session = async_create_clientsession(
        hass, cookie_jar=aiohttp.CookieJar(), auto_cleanup=True
    )
    if entry.data[CONF_SITE] == SITE_DORCEL:
        client = DorcelClient(session, entry.data[CONF_COOKIES])
    else:
        client = SiteClient(
            session, entry.data[CONF_SITE], entry.data[CONF_USERNAME], entry.data[CONF_PASSWORD]
        )
    coordinator = PtCoordinator(hass, entry, hub, client)
    hub.coordinators[entry.entry_id] = coordinator
    entry.runtime_data = coordinator
    # Show what is stored right away; a full scan takes a minute and must
    # not hold up Home Assistant's start once data exists.
    await hub.rebuild()
    counts = await hub.run(
        hub.store.counts, coordinator.site, coordinator.account, coordinator.transit_days
    )
    try:
        if counts["wishlist"] or counts["bought"] or counts["ordered"]:
            coordinator.async_set_updated_data(counts)
            entry.async_create_background_task(
                hass, coordinator.async_refresh(), f"{DOMAIN}_first_refresh"
            )
        else:
            await coordinator.async_config_entry_first_refresh()
    except Exception:
        hub.coordinators.pop(entry.entry_id, None)
        raise
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_reload))
    return True


async def _reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    hub: Hub | None = hass.data.get(DOMAIN)
    if ok and hub:
        hub.coordinators.pop(entry.entry_id, None)
        if not hub.coordinators:
            for unsub in getattr(hub, "unsubs", []):
                unsub()
            await hub.async_stop()
            hass.data.pop(DOMAIN, None)
    return ok
