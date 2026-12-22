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
    # A part of a film leads to the film; whole genres and climbing paths are not read.
    assert await hub.reread_folders({"Drama/Filme/Beta (Split Scenes)/CD2", "Drama", "../x", "Zoophilia/Filme/Z"}) == 1
    assert await hub.reread_folders({"drama/filme/ALPHA"}) == 1
    assert len(hub.store.local) == 2


async def test_new_and_gone_films(hub, films) -> None:
    import shutil

    (films / "Drama/Filme/New").mkdir()
    (films / "Drama/Filme/New/n.avi").write_bytes(b"x")
    (films / "Zoophilia/Filme/Z").mkdir(parents=True)
    (films / "Zoophilia/Filme/Z/z.avi").write_bytes(b"x")
    assert await hub.reread_folders({"Drama/Filme/New", "Zoophilia/Filme/Z", "Drama/Filme/Nothing"}) == 1
    assert sorted(f["folder"] for f in hub.store.local) == ["Alpha", "Beta (Split Scenes)", "New"]
    # Renamed: the old name goes, the new one comes; MediaWizz reports both.
    (films / "Drama/Filme/New").rename(films / "Drama/Filme/Newer")
    shutil.rmtree(films / "Drama/Filme/Beta (Split Scenes)")
    assert await hub.reread_folders({"Drama/Filme/New", "Drama/Filme/Newer", "Drama/Filme/Beta (Split Scenes)/CD1"}) == 3
    assert sorted(f["folder"] for f in hub.store.local) == ["Alpha", "Newer"]
    again = await hub.run(Store, hub.store.base)
    assert again.local_by_id == hub.store.local_by_id
    await hub.run(again.close)
    # The share drops out: nothing is forgotten.
    hub.local_root = films / "missing"
    assert await hub.reread_folders({"Drama/Filme/Alpha"}) == 0
    assert len(hub.store.local) == 2


async def test_full_read_can_wait(hub) -> None:
    from datetime import datetime
    from datetime import timedelta as delta

    assert not hub.scan_can_wait()  # nobody reports changes
    hub.mediawizz.online.add("pc")
    assert hub.scan_can_wait()
    hub.store.local_scanned = (datetime.now() - delta(days=8)).isoformat(timespec="seconds")  # noqa: DTZ005 - stored as local time
    assert not hub.scan_can_wait()
    hub.store.local_scanned = None
    assert not hub.scan_can_wait()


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


async def test_scan_after_start(hass: HomeAssistant, tmp_path) -> None:
    """Three minutes after the start the collection is read, in the event loop,
    unless MediaWizz reports the changes and the last full read is recent."""
    import threading
    from datetime import timedelta
    from unittest.mock import patch

    from homeassistant.util import dt as dt_util
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    from custom_components.pornothek import _hub

    in_loop: list[bool] = []

    async def scan(self) -> int:
        # Started from a worker thread, the task would run there or not at all.
        in_loop.append(threading.current_thread() is threading.main_thread())
        return 0

    def local(days: int) -> str:
        return (dt_util.now().replace(tzinfo=None) - timedelta(days=days)).isoformat(timespec="seconds")

    hass.config.config_dir = str(tmp_path)
    with patch("custom_components.pornothek.coordinator.Hub.scan_collection", scan):
        hub = await _hub(hass)
        try:
            async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=4))
            await hass.async_block_till_done(wait_background_tasks=True)
            assert in_loop == [True]

            hub.mediawizz.online.add("pc")
            hub.store.local_scanned = local(0)
            async_fire_time_changed(hass, dt_util.utcnow() + timedelta(hours=25))
            await hass.async_block_till_done(wait_background_tasks=True)
            assert in_loop == [True]  # MediaWizz keeps the list up to date

            hub.store.local_scanned = local(8)
            async_fire_time_changed(hass, dt_util.utcnow() + timedelta(hours=50))
            await hass.async_block_till_done(wait_background_tasks=True)
            assert in_loop == [True, True]
        finally:
            await hub.async_stop()
