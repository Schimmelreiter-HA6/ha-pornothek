"""Link to MediaWizz, the Windows service that checks the film collection.

MediaWizz reports over MQTT which folder has new results and takes requests to
check a film. Everything here is optional: without MQTT or without MediaWizz
the collection is simply read once a day as before.
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_call_later

from .const import MEDIAWIZZ_TOPIC

if TYPE_CHECKING:
    from .coordinator import Hub

_LOGGER = logging.getLogger(__name__)
ANSWER_WITHIN = 15
GATHER = 60  # seconds; results arrive folder by folder, reading them makes no sense one at a time
# While MediaWizz works through the whole collection, results arrive for weeks.
# Every reading rebuilds the index and reloads the open cards, so not more often than this.
APART = 600


class MediaWizzError(Exception):
    """The request did not reach MediaWizz or was refused; the text is for the user."""


class MediaWizz:
    """Follows the MediaWizz services that announce themselves over MQTT."""

    def __init__(self, hass: HomeAssistant, hub: Hub) -> None:
        self.hass = hass
        self.hub = hub
        self.online: set[str] = set()
        self._answers: dict[str, asyncio.Future] = {}
        self._folders: set[str] = set()
        self._timer = None
        self._unsub = None
        self._last_read: float | None = None

    async def async_start(self) -> None:
        if "mqtt" not in self.hass.config.components:
            return
        from homeassistant.components import mqtt

        if await mqtt.async_wait_for_mqtt_client(self.hass):
            self._unsub = await mqtt.async_subscribe(
                self.hass, f"{MEDIAWIZZ_TOPIC}/+/+", self._message, 1)

    @callback
    def async_stop(self) -> None:
        if self._unsub:
            self._unsub()
            self._unsub = None
        if self._timer:
            self._timer()
            self._timer = None

    @callback
    def _message(self, msg) -> None:
        host, kind = msg.topic.removeprefix(f"{MEDIAWIZZ_TOPIC}/").split("/", 1)
        if kind == "available":
            (self.online.add if msg.payload == "online" else self.online.discard)(host)
            return
        if kind not in ("result", "folder"):
            return
        try:
            data = json.loads(msg.payload)
        except ValueError:
            return
        if not isinstance(data, dict):
            return
        if kind == "result":
            answer = self._answers.get(str(data.get("id")))
            if answer and not answer.done():
                answer.set_result(data)
        elif isinstance(data.get("folder"), str):
            self._folders.add(data["folder"])
            if self._timer is None:
                wait = GATHER if self._last_read is None else max(
                    GATHER, self._last_read + APART - self.hass.loop.time())
                self._timer = async_call_later(self.hass, wait, self._read)

    async def _read(self, _now) -> None:
        self._timer = None
        self._last_read = self.hass.loop.time()
        folders, self._folders = self._folders, set()
        try:
            await self.hub.reread_folders(folders)
        except Exception:  # the daily scan finds the results as well
            _LOGGER.exception("Reading new check results failed")

    async def check(self, path: str) -> int:
        """Ask for a check of a folder (relative to the collection). Returns the number of files."""
        from homeassistant.components import mqtt

        if not self.online:
            raise MediaWizzError("MediaWizz ist über MQTT nicht erreichbar")
        error = "MediaWizz hat nicht geantwortet"
        for host in sorted(self.online):
            ident = uuid.uuid4().hex
            answer = self._answers[ident] = self.hass.loop.create_future()
            try:
                await mqtt.async_publish(
                    self.hass, f"{MEDIAWIZZ_TOPIC}/{host}/command",
                    json.dumps({"command": "check", "path": path, "id": ident}), 1, False)
                data: dict[str, Any] = await asyncio.wait_for(answer, ANSWER_WITHIN)
            except TimeoutError:
                continue
            finally:
                self._answers.pop(ident, None)
            if data.get("ok"):
                return int(data.get("count") or 0)
            error = data.get("error") or error
        raise MediaWizzError(error)
