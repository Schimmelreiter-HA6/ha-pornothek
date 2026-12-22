"""Tests for the link to MediaWizz over MQTT."""

import json
from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    async_fire_mqtt_message,
    async_fire_time_changed,
)

from custom_components.pornothek import _hub, collection
from custom_components.pornothek.const import DOMAIN
from custom_components.pornothek.coordinator import Hub
from custom_components.pornothek.mediawizz import APART, GATHER, MediaWizzError
from custom_components.pornothek.store import Store


@pytest.fixture
def films(tmp_path):
    root = tmp_path / "Genres"
    for rel in ("Drama/Filme/Alpha/a.avi", "Drama/Filme/Beta (Split Scenes)/CD1/b1.avi",
                "Drama/Filme/Beta (Split Scenes)/CD2/b2.avi"):
        file = root / rel
        file.parent.mkdir(parents=True)
        file.write_bytes(b"x" * 1000)
    return root


@pytest.fixture
async def hub(hass: HomeAssistant, tmp_path, films):
    store = await hass.async_add_executor_job(Store, tmp_path / "data")
    hub = Hub(hass, store)
    hub.local_root = films
    await hub.run(store.save_local, await hub.run(collection.scan, films))
    yield hub
    await hub.async_stop()


async def test_reread_only_what_changed(hub, films) -> None:
    assert len(hub.store.local) == 2
    assert await hub.reread_folders({"Drama/Filme/Alpha"}) == 0
    (films / "Drama/Filme/Alpha/a.avi").write_bytes(b"x" * 5000)
    (films / "Drama/Filme/Beta (Split Scenes)/CD2/b2.avi").write_bytes(b"x" * 6000)
    (films / "Drama/Filme/New").mkdir()
    (films / "Drama/Filme/New/n.avi").write_bytes(b"x")
    # A part of a film leads to the film; unknown, foreign and climbing paths to nothing.
    assert await hub.reread_folders({"Drama/Filme/Beta (Split Scenes)/CD2", "Drama/Filme/New", "Drama", "../x"}) == 1
    assert await hub.reread_folders({"drama/filme/ALPHA"}) == 1
    assert len(hub.store.local) == 2
    again = await hub.run(Store, hub.store.base)
    assert again.local_by_id == hub.store.local_by_id
    await hub.run(again.close)


async def test_without_mqtt(hass: HomeAssistant, hub) -> None:
    await hub.mediawizz.async_start()
    with pytest.raises(MediaWizzError, match="nicht erreichbar"):
        await hub.mediawizz.check("Drama")


async def test_check_and_results(hass: HomeAssistant, mqtt_mock, hub, hass_ws_client, hass_read_only_access_token) -> None:
    await hub.mediawizz.async_start()
    hass.data[DOMAIN] = hub
    from custom_components.pornothek.views import async_register_websocket
    async_register_websocket(hass)
    async_fire_mqtt_message(hass, "mediawizz/media_pc/available", "online")
    async_fire_mqtt_message(hass, "mediawizz/media_pc/folder", "not json")
    async_fire_mqtt_message(hass, "mediawizz/media_pc/folder", "[1]")
    await hass.async_block_till_done()
    answer = {"ok": True, "count": 2}

    async def reply(topic, payload, qos, retain, *_):
        if topic == "mediawizz/media_pc/command":
            assert not retain
            sent = json.loads(payload)
            asked.append(sent["path"])
            async_fire_mqtt_message(hass, "mediawizz/media_pc/result", json.dumps({**answer, "id": sent["id"]}))

    asked = []
    mqtt_mock.async_publish.side_effect = reply
    beta = next(f for f in hub.store.local if "Beta" in f["path"])
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "pornothek/check_film", "film": beta["id"]})
    assert (await ws.receive_json())["result"] == {"files": 2}
    assert asked == ["Drama/Filme/Beta (Split Scenes)"]
    answer = {"ok": False, "error": "Nichts zu tun"}
    await ws.send_json({"id": 2, "type": "pornothek/check_film", "film": beta["id"]})
    assert (await ws.receive_json())["error"]["message"] == "Nichts zu tun"
    await ws.send_json({"id": 3, "type": "pornothek/check_film", "film": "nope"})
    assert (await ws.receive_json())["error"]["code"] == "not_found"
    reader = await hass_ws_client(hass, hass_read_only_access_token)
    await reader.send_json({"id": 1, "type": "pornothek/check_film", "film": beta["id"]})
    assert (await reader.receive_json())["error"]["code"] == "unauthorized"

    with patch.object(hub, "reread_folders") as reread:
        async_fire_mqtt_message(hass, "mediawizz/media_pc/folder", json.dumps({"root": "E:", "folder": "A/B"}))
        async_fire_mqtt_message(hass, "mediawizz/media_pc/folder", json.dumps({"root": "E:", "folder": "A/C"}))
        await hass.async_block_till_done()
        reread.assert_not_called()
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=GATHER + 1))
        await hass.async_block_till_done()
        reread.assert_awaited_once_with({"A/B", "A/C"})
        # While results keep coming, the index is not rebuilt every minute.
        async_fire_mqtt_message(hass, "mediawizz/media_pc/folder", json.dumps({"root": "E:", "folder": "A/D"}))
        await hass.async_block_till_done()
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=2 * GATHER + 5))
        await hass.async_block_till_done()
        reread.assert_awaited_once()
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=APART + GATHER + 5))
        await hass.async_block_till_done()
        assert reread.await_count == 2

    async_fire_mqtt_message(hass, "mediawizz/media_pc/available", "offline")
    await hass.async_block_till_done()
    assert not hub.mediawizz.online


async def test_hub_starts_the_link(hass: HomeAssistant, mqtt_mock) -> None:
    hub = await _hub(hass)
    async_fire_mqtt_message(hass, "mediawizz/pc/available", "online")
    await hass.async_block_till_done(wait_background_tasks=True)
    async_fire_mqtt_message(hass, "mediawizz/pc/available", "online")
    await hass.async_block_till_done()
    assert hub.mediawizz.online == {"pc"}
    for unsub in hub.unsubs:
        unsub()
    await hub.async_stop()


async def test_rebuilds_are_shared(hass: HomeAssistant, hub) -> None:
    import asyncio

    calls = []
    real = hub.store.rebuild_index

    def slow(days):
        calls.append(days)
        real(days)

    with patch.object(hub.store, "rebuild_index", slow):
        await asyncio.gather(*(hub.rebuild() for _ in range(6)))
    assert len(calls) == 2  # the one running and one for all that came meanwhile
