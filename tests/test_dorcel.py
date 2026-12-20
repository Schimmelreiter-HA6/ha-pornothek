"""Dorcel Vision: cookies, list and product pages, config flow, full cycle."""

import json
import re
from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.pornothek import collection as col
from custom_components.pornothek import dorcel
from custom_components.pornothek.const import DOMAIN
from custom_components.pornothek.store import Store

FIX = Path(__file__).parent / "fixtures"
DV = "https://www.dorcelvision.com"
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 3000
EXPORT = [
    {"domain": ".account-dorcel.com", "name": "ld", "value": "1", "path": "/"},
    {"domain": "www.account-dorcel.com", "name": "rm", "value": "remember", "path": "/"},
    {"domain": "www.account-dorcel.com", "name": "u", "value": "user42", "path": "/"},
]


def fx(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


@pytest.fixture(autouse=True)
def own_config_dir(hass, tmp_path):
    hass.config.config_dir = str(tmp_path)


@pytest.fixture(autouse=True)
def flow_session(hass, aioclient_mock):
    with patch(
        "custom_components.pornothek.config_flow.aiohttp.ClientSession",
        side_effect=lambda **kw: aioclient_mock.create_session(hass.loop),
    ):
        yield


@pytest.fixture(autouse=True)
def no_pause():
    with (
        patch("custom_components.pornothek.coordinator.REQUEST_PAUSE", 0),
        patch("custom_components.pornothek.coordinator.IMAGE_PAUSE", 0),
        patch("custom_components.pornothek.dorcel.PAUSE", 0),
    ):
        yield


def mock_dc(aioclient_mock, downloads_status: int = 200) -> None:
    aioclient_mock.get(re.compile(r"account-dorcel\.com/login"), text="<html>Konto</html>")
    aioclient_mock.get(f"{DV}/de/account/download/endlessAjax?page=1", text=fx("dc_downloads_1.html"),
                       status=downloads_status)
    aioclient_mock.get(re.compile(r"dorcelvision\.com/de/account/download/endlessAjax\?page="), text="")
    aioclient_mock.get(f"{DV}/de/account/fmovies", text=fx("dc_favourites.html"))
    aioclient_mock.get(f"{DV}/de/filme/club-libertin/swinger-club-vol-45", text=fx("dc_movie.html"))
    aioclient_mock.get(re.compile(r"dorcelvision\.com/de/search/contentsAjax"), text=fx("dc_search.html"))
    aioclient_mock.get(re.compile(r"dorcelvision\.com/images/coverxs1200/1300100\.jpg"), content=JPEG,
                       headers={"Content-Type": "image/jpeg"})
    aioclient_mock.get(re.compile(r"dorcelvision\.com/(de|en|fr)/"), status=404)
    aioclient_mock.get(re.compile(r"dorcelvision\.com/images/"), status=404)


def test_parse_cookies():
    two = json.dumps(EXPORT) + "\n" + json.dumps([{"domain": ".dorcelvision.com", "name": "vsnrC", "value": "x"}])
    cookies = dorcel.parse_cookies(two)
    assert {c["name"] for c in cookies} == {"ld", "rm", "u", "vsnrC"}
    assert dorcel.has_login_cookie(cookies)
    assert dorcel.account_id(cookies) == "user42"
    header = dorcel.parse_cookies("rm=abc; u=7")
    assert dorcel.has_login_cookie(header) and dorcel.account_id(header) == "7"
    assert not dorcel.has_login_cookie(dorcel.parse_cookies('[{"domain": ".dorcelvision.com", "name": "x", "value": "1"}]'))


def test_parse_pages():
    tiles = dorcel.parse_tiles(fx("dc_downloads_1.html"))
    assert [t["id"] for t in tiles] == [65644, 68446]
    assert tiles[0] == {"id": 65644, "name": "Swinger-Club Vol.45",
                        "link": "/de/filme/club-libertin/swinger-club-vol-45",
                        "studio_slug": "club-libertin", "cover_file": "1300100.jpg"}
    # Actresses and other links of the search answer are no films.
    hits = dorcel.parse_tiles(fx("dc_search.html"))
    assert [h["id"] for h in hits] == [65644, 66218]
    assert hits[1]["cover_file"] == "1300200-swinger-club-vol-46.jpg"
    movie = dorcel.parse_movie(fx("dc_movie.html"))
    assert movie["name"] == "Swinger-Club Vol.45"
    assert movie["label"] == "Club Libertin"
    assert movie["runtime"] == "118 min" and movie["release"] == "2023"
    assert movie["actors"] == "Anna A, Bert B" and movie["director"] == "Carl C"
    assert movie["images"] == [f"{DV}/images/coverxs1200/1300100.jpg"]
    assert set(movie["alternates"]) == {"en", "fr"}


async def test_config_flow_cookies(hass: HomeAssistant, aioclient_mock) -> None:
    mock_dc(aioclient_mock)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"site": "dorcel"})
    assert result["step_id"] == "cookies"
    # Without the login cookie the export is refused before asking the site.
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"cookie_export": '[{"domain": ".dorcelvision.com", "name": "x", "value": "1"}]'}
    )
    assert result["errors"] == {"base": "no_login_cookie"}
    with patch("custom_components.pornothek.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"cookie_export": json.dumps(EXPORT)}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == "dorcel:user42"
    assert result["data"]["cookies"][1]["name"] == "rm"


async def test_config_flow_cookies_refused(hass: HomeAssistant, aioclient_mock) -> None:
    mock_dc(aioclient_mock, downloads_status=401)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"site": "dorcel"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"cookie_export": json.dumps(EXPORT)}
    )
    assert result["errors"] == {"base": "invalid_cookies"}


async def test_full_cycle(hass: HomeAssistant, aioclient_mock, hass_ws_client) -> None:
    mock_dc(aioclient_mock)
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id="dorcel:user42", title="Dorcel Vision",
        data={"site": "dorcel", "username": "", "password": "", "cookies": EXPORT},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    states = {s.entity_id: s.state for s in hass.states.async_all("sensor")}
    assert states["sensor.dorcel_vision_bought_titles"] == "2", states
    assert states["sensor.dorcel_vision_ordered"] == "0"  # streams are never on their way
    assert states["sensor.dorcel_vision_wishlist"] == "1"

    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "pornothek/titles", "limit": 100})
    items = {i["id"]: i for i in (await ws.receive_json())["result"]["items"]}
    film = items["dc-65644"]
    assert film["status"] == ["gekauft"] and film["sites"] == ["dorcel"]
    assert film["label"] == "Club Libertin"
    # Other languages come from the addresses of the page, not from more requests.
    assert film["aliases"] == ["swinger s club vol 45", "club libertin vol 45"]
    assert film["images"] == 1
    assert items["dc-57431"]["status"] == ["wunschliste"]

    await ws.send_json({"id": 2, "type": "pornothek/title", "title_key": "dc-65644"})
    detail = (await ws.receive_json())["result"]
    assert detail["links"]["dorcelvision"] == f"{DV}/de/filme/club-libertin/swinger-club-vol-45"
    assert detail["purchases"][0]["medium"] == "VOD"

    await ws.send_json({"id": 3, "type": "pornothek/search", "query": "Swinger-Club 045 (2023)"})
    hits = (await ws.receive_json())["result"]["hits"]
    assert [h["key"] for h in hits] == ["dc-65644", "dc-66218"]
    # The year is not part of the words sent to the shop.
    searched = [str(c[1]) for c in aioclient_mock.mock_calls if "contentsAjax" in str(c[1])]
    assert searched and "2023" not in searched[-1] and "Swinger-Club%2045" in searched[-1]
    assert hits[0]["status"] == ["gekauft"] and hits[0]["can_cover"]
    assert hits[1]["image"] == f"{DV}/images/coverxs1200/1300200-swinger-club-vol-46.jpg"


def test_aliases_match_the_collection(tmp_path: Path):
    """The collection names this film by its French title."""
    root = tmp_path / "Genres"
    folder = root / "Hobbynutten" / "Filme" / "Club Libertin" / "Club Libertin 045 (WebRip)"
    folder.mkdir(parents=True)
    (folder / "Club Libertin 045.mp4").write_bytes(b"v" * 100)
    store = Store(tmp_path / "db")
    store.save_purchases("dorcel", "dorcel:user42", [{
        "transaction": "dc-65644", "key": "dc-65644", "shop": "dorcelvision", "name": "Swinger-Club Vol.45",
        "medium": "VOD", "link": "/de/filme/club-libertin/swinger-club-vol-45", "shipped": True,
    }])
    store.save_details("dc-65644", {"name": "Swinger-Club Vol.45", "label": "Club Libertin",
                                    "aliases": ["Swinger's Club vol.45", "Club libertin vol.45"]}, "dorcel")
    store.save_local(col.scan(root, []))
    store.rebuild_index(14)
    entry = store.entry("dc-65644")
    assert [f["folder"] for f in entry["local"]] == ["Club Libertin 045 (WebRip)"]
    assert entry["status"] == ["gekauft", "lokal"]
    store.close()


async def test_retry_and_no_token_in_messages(hass: HomeAssistant, aioclient_mock) -> None:
    """A request that times out is tried once more; messages hold no query."""
    from homeassistant.helpers.aiohttp_client import async_get_clientsession
    from custom_components.pornothek.client import SiteError

    aioclient_mock.get(re.compile(r"dorcelvision\.com/de/account/\?auth_token="), exc=TimeoutError())
    client = dorcel.DorcelClient(async_get_clientsession(hass), [])
    with pytest.raises(SiteError) as err:
        await client._request(f"{DV}/de/account/?auth_token=SECRET")
    assert "SECRET" not in str(err.value) and "TimeoutError" in str(err.value)
    assert aioclient_mock.call_count == 2
