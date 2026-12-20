"""Integration tests: config flow, scan, storage, WebSocket API, covers, events."""

import re
from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.pornothek.const import DOMAIN, EVENT_WISHLIST

FIX = Path(__file__).parent / "fixtures"
XJ = "https://www.xjuggler.de"
JD = "https://de.jeedoo.com"
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 3000
GIF = b"GIF89a" + b"0" * 30


def _logo_page() -> bytes:
    """White 750x500 page with a small logo, like OpenErotik's placeholder."""
    import io
    import random

    from PIL import Image, ImageDraw

    im = Image.new("RGB", (750, 500), "white")
    d = ImageDraw.Draw(im)
    d.rectangle([300, 220, 450, 280], fill=(200, 30, 60))
    rnd = random.Random(1)
    for _ in range(3000):
        x, y = rnd.randrange(750), rnd.randrange(500)
        d.point((x, y), fill=(rnd.randrange(200, 256),) * 3)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=95)
    return buf.getvalue()


LOGO = _logo_page()
OE = "https://shop.openerotik.com/de"
OED = "https://shop.openerotik.de"


def fx(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


@pytest.fixture(autouse=True)
def own_config_dir(hass, tmp_path):
    """Keep the database out of the shared testing_config folder."""
    hass.config.config_dir = str(tmp_path)


@pytest.fixture(autouse=True)
def flow_session(hass, aioclient_mock):
    """The config flow opens its own session; route it through the mock."""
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
        patch("custom_components.pornothek.client.REQUEST_PAUSE", 0),
    ):
        yield


def mock_xj(aioclient_mock, wish2: str | None = None):
    aioclient_mock.get(f"{XJ}/login/", text="<html></html>")
    aioclient_mock.post(f"{XJ}/login/", text="")
    aioclient_mock.get(f"{XJ}/mein-konto/bestellungen/bestellungen-anzeigen/?orderFilter=all", text=fx("xj_orders.html"))
    aioclient_mock.get(f"{XJ}/mein-konto/wunschliste/seite/2/?show=wishlist", text=wish2 or fx("xj_wishlist_2.html"))
    aioclient_mock.get(f"{XJ}/mein-konto/wunschliste/", text=fx("xj_wishlist_1.html"))
    aioclient_mock.get(f"{XJ}/warenkorb/", text=fx("xj_cart_full.html"))
    aioclient_mock.get(f"{XJ}/product/1625989/", text=fx("xj_product.html"))
    aioclient_mock.get(re.compile(r"xjuggler\.de/product/\d+/"), text=fx("xj_wishlist_2.html"))
    aioclient_mock.get(re.compile(r"img1\.xjuggler\.de/600/1625989(_1)?\.jpg"), content=JPEG,
                       headers={"Content-Type": "image/jpeg"})
    aioclient_mock.get(re.compile(r"img1\.(xjuggler\.de|jeedoo\.com)/600/1446800\.jpg"), content=JPEG,
                       headers={"Content-Type": "image/jpeg"})
    aioclient_mock.get(re.compile(r"vod\.jeedoo\.com/600/2858596_1\.jpg"), content=JPEG,
                       headers={"Content-Type": "image/jpeg"})
    aioclient_mock.get(re.compile(r"vod\.jeedoo\.com/"), status=404)
    aioclient_mock.get(re.compile(r"img1\.(xjuggler\.de|jeedoo\.com)/"), status=404)


def mock_jd(aioclient_mock):
    aioclient_mock.get(f"{JD}/login/", text=fx("jd_logged_out.html"))
    aioclient_mock.post(f"{JD}/login/", text="")
    aioclient_mock.get(f"{JD}/mein-konto/", text=fx("jd_wishlist_3.html"))
    aioclient_mock.get(f"{JD}/shopping-cart/", text=fx("jd_cart.html"))
    for n in (1, 2, 3):
        aioclient_mock.get(f"{JD}/mein-konto/bestellungen/ihre-wunschliste/?page={n}", text=fx(f"jd_wishlist_{n}.html"))
        aioclient_mock.get(f"{JD}/mein-konto/bestellungen/bestellungen-anzeigen/?page={n}", text=fx(f"jd_orders_{n}.html"))
    aioclient_mock.get(f"{JD}/product/1635325/", text=fx("jd_product.html"))
    aioclient_mock.get(re.compile(r"de\.jeedoo\.com/product/\d+/"), text=fx("jd_wishlist_3.html"))


def fxb(name: str) -> bytes:
    return (FIX / name).read_bytes()


def mock_oe(aioclient_mock):
    latin = {"Content-Type": "text/html; charset=iso-8859-1"}
    for base, wish, cart in ((OE, "oe_com_wishlist.html", "oe_com_cart.html"),
                             (OED, "oe_de_wishlist.html", "oe_de_cart.html")):
        aioclient_mock.get(f"{base}/login.php", content=fxb("oe_login.html"), headers=latin)
        aioclient_mock.post(f"{base}/login.php?action=process", text="")
        aioclient_mock.get(f"{base}/account_history.php", content=fxb("oe_history.html"), headers=latin)
        aioclient_mock.get(f"{base}/wishlist.php", content=fxb(wish), headers=latin)
        aioclient_mock.get(f"{base}/shopping_cart.php", content=fxb(cart), headers=latin)
    aioclient_mock.get(f"{OE}/account_history_info.php?order_id=413311", content=fxb("oe_order_413311.html"), headers=latin)
    aioclient_mock.get(re.compile(r"advanced_search_result\.php\?keywords=Testfilm"), content=fxb("oe_search.html"), headers=latin)
    aioclient_mock.get(re.compile(r"advanced_search_result\.php"), content=fxb("oe_search_empty.html"), headers=latin)
    aioclient_mock.get(f"{OE}/product_info.php?products_id=42548", content=fxb("oe_product.html"), headers=latin)
    aioclient_mock.get(re.compile(r"product_info\.php"), content=fxb("oe_search_empty.html"), headers=latin)
    aioclient_mock.get(re.compile(r"42548cl[12]\.jpg"), content=JPEG, headers={"Content-Type": "image/jpeg"})
    aioclient_mock.get(re.compile(r"42548cl3\.jpg"), content=LOGO, headers={"Content-Type": "image/jpeg"})
    aioclient_mock.get(re.compile(r"42548cl\d\.jpg"), content=GIF, headers={"Content-Type": "image/gif"})


async def setup_entry(hass, site="xjuggler", user="tester"):
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id=f"{site}:{user}", title=f"{site} – {user}",
        data={"site": site, "username": user, "password": "pw"},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry


async def test_config_flow(hass: HomeAssistant, aioclient_mock) -> None:
    mock_xj(aioclient_mock)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"site": "xjuggler"})
    assert result["step_id"] == "account"
    with patch("custom_components.pornothek.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"username": "Tester", "password": "pw"}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == "xjuggler:tester"
    login = [c for c in aioclient_mock.mock_calls if c[0] == "POST"]
    assert login and login[0][2]["username"] == "Tester" and login[0][2]["login_hit"] == "true"


async def test_config_flow_bad_login(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(f"{XJ}/login/", text="<html></html>")
    aioclient_mock.post(f"{XJ}/login/", text="")
    aioclient_mock.get(f"{XJ}/mein-konto/bestellungen/bestellungen-anzeigen/?orderFilter=all",
                       text=fx("xj_logged_out.html"))
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"site": "xjuggler"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"username": "x", "password": "y"}
    )
    assert result["errors"] == {"base": "invalid_auth"}


async def test_full_cycle(hass: HomeAssistant, aioclient_mock, hass_ws_client, hass_client) -> None:
    mock_xj(aioclient_mock)
    mock_jd(aioclient_mock)
    mock_oe(aioclient_mock)
    xj = await setup_entry(hass)
    await setup_entry(hass, "jeedoo", "tester")
    await setup_entry(hass, "openerotik", "tester@example.org")

    states = {s.entity_id: s.state for s in hass.states.async_all("sensor")}
    assert states["sensor.xjuggler_tester_wishlist"] == "3", states
    assert states["sensor.jeedoo_tester_wishlist"] == "5"
    assert states["sensor.jeedoo_tester_ordered"] == "2"
    assert states["sensor.xjuggler_tester_cart"] == "1"
    oe = "sensor.openerotik_tester_example_org_"
    assert states[oe + "wishlist"] == "3" and states[oe + "cart"] == "2"
    assert states[oe + "bought_titles"] == "2", states

    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "pornothek/titles", "limit": 100})
    res = (await ws.receive_json())["result"]
    by_key = {k: x for x in res["items"] for k in x["keys"]}
    one = by_key["xj-1625989"]
    # On the xjuggler and jeedoo wishlists, in the xjuggler cart, and on OpenErotik
    # (same title and main label 'Label A'): one card for all three catalogues.
    assert set(one["keys"]) == {"xj-1625989", "jd-1625989", "oe-42548"}
    assert one["wish_shops"] == ["jeedoo", "openerotik.com", "xjuggler"] and one["available"]
    assert one["cart_shops"] == ["xjuggler"] and one["buy_shops"] == ["openerotik.com"]
    assert set(one["status"]) == {"wunschliste", "warenkorb", "gekauft"}
    assert one["name"] == "Testfilm Eins" and len(one["image_urls"]) == 2
    assert by_key["xj-2137570"]["status"] == ["wunschliste"]  # its order was cancelled
    assert by_key["xj-1816074"]["status"] == ["gekauft", "wunschliste"]
    assert by_key["jd-2137777"]["status"] == ["bestellt"]
    assert by_key["jd-2137777"]["in_transit"][0]["carrier"] == "DHL"
    assert by_key["jd-1635325"]["status"] == ["gekauft", "warenkorb", "wunschliste"]
    # Same number on xjuggler and jeedoo, different titles: two cards.
    assert by_key["jd-1816074"] is not by_key["xj-1816074"]
    assert by_key["jd-1816074"]["name"] == "Testfilm Neun"
    assert by_key["jd-1816074"]["status"] == ["bestellt"]
    assert by_key["oe-87714"]["status"] == ["warenkorb", "wunschliste"]
    assert by_key["oe-87714"]["wish_shops"] == ["openerotik.de"]
    vod = by_key["vod-2858596"]
    assert vod["status"] == ["wunschliste"] and vod["images"] == 1 and vod["medium"] == "Stream"
    kal = next(x for x in res["items"] if x["name"] == "Porn Kalender 2025")
    assert kal["keys"][0].startswith("oe-x") and kal["status"] == ["gekauft"] and kal["images"] == 0
    assert res["counts"]["cheaper"] >= 2 and res["counts"]["warenkorb"] == 4

    await ws.send_json({"id": 2, "type": "pornothek/titles", "availability": "waiting"})
    res = (await ws.receive_json())["result"]
    assert {x["id"] for x in res["items"]} == {"xj-1816074"}

    await ws.send_json({"id": 3, "type": "pornothek/titles", "search": "judith", "site": "jeedoo"})
    res = (await ws.receive_json())["result"]
    assert [x["id"] for x in res["items"]] == ["jd-2186342"]

    await ws.send_json({"id": 4, "type": "pornothek/title", "title_key": "oe-42548"})
    det = (await ws.receive_json())["result"]
    assert det["runtime"] and len(det["wishlist"]) == 3 and len(det["cart"]) == 1
    assert det["links"]["jeedoo"].startswith(JD + "/product/1625989")
    assert det["links"]["xjuggler"].startswith(XJ + "/product/1625989")
    assert det["links"]["openerotik.com"].endswith("-p-42548.html")
    assert det["links"]["openerotik.de"].endswith("products_id=42548")
    assert det["purchases"][0]["invoice_url"] == OE + "/account_history_file.php?order_id=413311"
    client = await hass_client()
    resp = await client.get(det["image_urls"][1])
    assert resp.status == 200 and (await resp.read()) == JPEG

    # A product page without product data is not retried, its images are probed.
    await ws.send_json({"id": 5, "type": "pornothek/title", "title_key": "xj-1446800"})
    det = (await ws.receive_json())["result"]
    assert det["image_files"] == 1 and det["details_site"] == "xjuggler:failed"

    # OpenErotik images: cl1, cl2 stored; the white logo page for cl3 ends the list.
    assert len(LOGO) > 2000
    hub = hass.data[DOMAIN]
    assert hub.store.cover_path("oe-42548", 1).is_file()
    assert not hub.store.cover_path("oe-42548", 2).exists()

    # Doppelt: bought or ordered and still on a wishlist or in a cart.
    await ws.send_json({"id": 20, "type": "pornothek/titles", "duplicates": True, "limit": 100})
    res = (await ws.receive_json())["result"]
    dups = {k for x in res["items"] for k in x["keys"]}
    assert {"xj-1816074", "jd-1635325", "xj-1625989"} <= dups
    assert "xj-2137570" not in dups  # cancelled order only
    assert res["counts"]["doppelt"] == res["total"]
    item = next(x for x in res["items"] if "xj-1816074" in x["keys"])
    assert item["removable"] == [["xjuggler", "xj-1816074"]]

    # Remove from the xjuggler wishlist: JSON answer with Success.
    aioclient_mock.post(f"{XJ}/", json={"Success": "Entfernt"})
    await ws.send_json({"id": 21, "type": "pornothek/remove_wish", "title_key": "xj-1816074", "shop": "xjuggler"})
    assert (await ws.receive_json())["success"]
    body = [c for c in aioclient_mock.mock_calls if c[0] == "POST" and str(c[1]) == f"{XJ}/"][-1][2]
    assert "to_wishlist_delete]=true&products_id=1816074" in body and "fromFrontend=true" in body
    await ws.send_json({"id": 22, "type": "pornothek/titles", "duplicates": True, "limit": 100})
    res = (await ws.receive_json())["result"]
    assert "xj-1816074" not in {k for x in res["items"] for k in x["keys"]}

    # jeedoo: no JSON; success is checked on the product page (no active wish button).
    aioclient_mock.post(f"{JD}/", text="<html></html>")
    await ws.send_json({"id": 23, "type": "pornothek/remove_wish", "title_key": "jd-1635325", "shop": "jeedoo"})
    assert (await ws.receive_json())["success"]

    # OpenErotik.com via ajax.php; OpenErotik.de is not supported.
    aioclient_mock.post(f"{OE}/ajax.php?type=delwish&pID=42548", json={"message": "done"})
    await ws.send_json({"id": 24, "type": "pornothek/remove_wish", "title_key": "oe-42548", "shop": "openerotik.com"})
    assert (await ws.receive_json())["success"]
    # OpenErotik.de: plain link; the answer must no longer list the title.
    aioclient_mock.get(f"{OED}/wishlist.php?delwish=87714", content=fxb("oe_com_cart.html"),
                       headers={"Content-Type": "text/html; charset=iso-8859-1"})
    await ws.send_json({"id": 25, "type": "pornothek/remove_wish", "title_key": "oe-87714", "shop": "openerotik.de"})
    assert (await ws.receive_json())["success"]
    assert any(str(c[1]).endswith("wishlist.php?delwish=87714") for c in aioclient_mock.mock_calls)
    await ws.send_json({"id": 26, "type": "pornothek/title", "title_key": "oe-87714"})
    det = (await ws.receive_json())["result"]
    # The follow-up scan of the (mocked, unchanged) wishlist lists it again.
    assert [w["removable"] for w in det["wishlist"]] == [True]
    await hass.async_block_till_done()

    # Second scan: the waiting title got an offer -> event.
    events = []
    hass.bus.async_listen(EVENT_WISHLIST, lambda e: events.append(e.data))
    aioclient_mock.clear_requests()
    w2 = fx("xj_wishlist_2.html").replace('"min_preis": "0.00"', '"min_preis": "19.00"')
    assert w2 != fx("xj_wishlist_2.html")
    mock_xj(aioclient_mock, wish2=w2)
    mock_jd(aioclient_mock)
    mock_oe(aioclient_mock)
    await xj.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert [(e["kind"], e["key"], e["price"]) for e in events] == [("verfuegbar", "xj-1816074", 19.0)]
    assert events[0]["name"] == "Testheft Drei"

    # Unload both: storage closes cleanly.
    for entry in hass.config_entries.async_entries(DOMAIN):
        assert await hass.config_entries.async_unload(entry.entry_id)
    assert DOMAIN not in hass.data


async def test_cover_needs_auth(hass: HomeAssistant, aioclient_mock, hass_client_no_auth) -> None:
    mock_xj(aioclient_mock)
    await setup_entry(hass)
    client = await hass_client_no_auth()
    resp = await client.get("/api/pornothek/cover/xj-1625989/0")
    assert resp.status == 401


async def test_card_served(hass: HomeAssistant, aioclient_mock, hass_client) -> None:
    mock_xj(aioclient_mock)
    await setup_entry(hass)
    client = await hass_client()
    resp = await client.get("/pornothek/pornothek-karten.js")
    assert resp.status == 200 and "pornothek-karten" in await resp.text()


async def test_parallel_setup_shares_one_hub(hass: HomeAssistant) -> None:
    """Entries start in parallel; they must all get the same hub."""
    import asyncio

    from custom_components.pornothek import _hub

    hubs = await asyncio.gather(_hub(hass), _hub(hass), _hub(hass))
    assert hubs[0] is hubs[1] is hubs[2]
    await hubs[0].async_stop()


async def test_remove_needs_admin(hass: HomeAssistant, aioclient_mock, hass_ws_client, hass_read_only_access_token) -> None:
    mock_xj(aioclient_mock)
    await setup_entry(hass)
    ws = await hass_ws_client(hass, hass_read_only_access_token)
    await ws.send_json({"id": 1, "type": "pornothek/remove_wish", "title_key": "xj-1625989", "shop": "xjuggler"})
    res = await ws.receive_json()
    assert not res["success"] and res["error"]["code"] == "unauthorized"


async def test_collection_api(hass: HomeAssistant, aioclient_mock, hass_ws_client, hass_client, tmp_path) -> None:
    from tests.test_collection import _film, _probe

    mock_xj(aioclient_mock)
    await setup_entry(hass)
    root = tmp_path / "Genres"
    _film(root, "Amateure/Filme/Nur hier", "n.mp4", _probe("h264", 3000),
          covers=("Nur hier - Cover 1 - Front.jpg",))
    _film(root, "Klassiker/Filme/Alt", "a.avi", _probe("mpeg4", 900))
    hub = hass.data[DOMAIN]
    hub.local_root = root
    res = await hass.services.async_call(DOMAIN, "scan_collection", {}, blocking=True, return_response=True)
    assert res == {"films": 2}

    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "pornothek/titles", "status": ["lokal"], "genre": "Amateure"})
    res = (await ws.receive_json())["result"]
    assert res["total"] == 1 and res["counts"]["genres"] == {"Amateure": 1, "Klassiker": 1}
    assert res["counts"]["kinds"] == {"film": 1, "clip": 0, "bilder": 0, "magazin": 0}
    assert "videos" not in res["items"][0]["local"][0]
    assert res["counts"]["cover"] == {"all": 1, "with": 1, "without": 0}
    await ws.send_json({"id": 11, "type": "pornothek/titles", "status": ["lokal"], "cover": "without"})
    nocover = (await ws.receive_json())["result"]
    assert [x["name"] for x in nocover["items"]] == ["Alt"]
    assert res["counts"]["quality"]["gut"] == 1 and res["counts"]["quality"]["schwach"] == 0  # within the genre
    item = res["items"][0]
    assert item["local_quality"] == "gut" and item["image_urls"][0].startswith("/api/pornothek/local/")
    client = await hass_client()
    resp = await client.get(item["image_urls"][0])
    assert resp.status == 200

    await ws.send_json({"id": 22, "type": "pornothek/titles", "status": ["lokal"], "quality": "schwach"})
    weak = (await ws.receive_json())["result"]["items"][0]
    await ws.send_json({"id": 23, "type": "pornothek/local_quality", "film": weak["local"][0]["id"], "value": "gut"})
    assert (await ws.receive_json())["success"]
    await ws.send_json({"id": 24, "type": "pornothek/title", "title_key": weak["id"]})
    detail = (await ws.receive_json())["result"]
    assert detail["local_quality"] == "gut" and detail["local"][0]["override"] == "gut"
    for entry in hass.config_entries.async_entries(DOMAIN):
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_search_and_fetch_covers(hass: HomeAssistant, aioclient_mock, hass_ws_client, tmp_path) -> None:
    from tests.test_collection import _film, _probe

    mock_xj(aioclient_mock)
    await setup_entry(hass)
    root = tmp_path / "Genres"
    folder = _film(root, "Sahnetausch/Filme/Load Sharing/Load Sharing 2", "a.avi", _probe("mpeg4", 900))
    hub = hass.data[DOMAIN]
    hub.local_root = root
    await hub.scan_collection()
    film = hub.store.local[0]
    aioclient_mock.get(f"{XJ}/pornofilme/?search=Load+Sharing+2", text=fx("xj_wishlist_1.html"))
    aioclient_mock.get(re.compile(r"img1\.xjuggler\.de/600/\d+\.jpg"), content=JPEG, headers={"Content-Type": "image/jpeg"})
    aioclient_mock.get(re.compile(r"img1\.xjuggler\.de/600/\d+_1\.jpg"), content=JPEG, headers={"Content-Type": "image/jpeg"})

    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "pornothek/search", "query": "Load Sharing 2"})
    hits = (await ws.receive_json())["result"]["hits"]
    assert hits and hits[0]["key"].startswith("xj-") and hits[0]["can_cover"] and "covers" not in hits[0]
    await ws.send_json({"id": 2, "type": "pornothek/fetch_covers", "film": film["id"], "key": hits[0]["key"]})
    res = (await ws.receive_json())["result"]
    assert res["written"] == ["Load Sharing 2 - Cover 1 - Front.jpg", "Load Sharing 2 - Cover 2 - Back.jpg"]
    assert (folder / "Load Sharing 2 - Cover 1 - Front.jpg").read_bytes() == JPEG
    assert hub.store.local_by_id[film["id"]]["covers"][0] == "Load Sharing 2 - Cover 1 - Front.jpg"
    # Nothing is overwritten unless asked for.
    await ws.send_json({"id": 3, "type": "pornothek/fetch_covers", "film": film["id"], "key": hits[0]["key"]})
    assert (await ws.receive_json())["result"]["written"] == []
    # An own scan under another title: offered side by side, replaced only on request.
    (folder / "Load Sharing 2 - Cover 1 - Front.jpg").unlink()
    (folder / "LS2 (1999) - Cover 1 - Front.jpg").write_bytes(b"own scan")
    await hub.run(hub.store.refresh_covers, root, film["id"])
    await ws.send_json({"id": 4, "type": "pornothek/cover_preview", "film": film["id"], "key": hits[0]["key"]})
    plan = (await ws.receive_json())["result"]["covers"]
    assert [(c["role"], c["existing"]) for c in plan] == [
        ("Cover 1 - Front", "LS2 (1999) - Cover 1 - Front.jpg"),
        ("Cover 2 - Back", "Load Sharing 2 - Cover 2 - Back.jpg"),
    ]
    assert plan[0]["existing_url"].startswith("/api/pornothek/local/") and plan[0]["url"].endswith(".jpg")
    await ws.send_json({"id": 5, "type": "pornothek/fetch_covers", "film": film["id"], "key": hits[0]["key"],
                        "roles": ["Cover 1 - Front"]})
    assert (await ws.receive_json())["result"]["written"] == ["LS2 (1999) - Cover 1 - Front.jpg"]
    assert (folder / "LS2 (1999) - Cover 1 - Front.jpg").read_bytes() == JPEG
    for entry in hass.config_entries.async_entries(DOMAIN):
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_add_wish(hass: HomeAssistant, aioclient_mock, hass_ws_client) -> None:
    mock_xj(aioclient_mock)
    await setup_entry(hass)
    aioclient_mock.post(f"{XJ}/", json={"Success": "Der Artikel wurde in Deiner Wunschliste gespeichert."})
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "pornothek/add_wish", "key": "xj-2217718", "price": 17.9})
    res = await ws.receive_json()
    assert res["success"], res
    body = [c for c in aioclient_mock.mock_calls if c[0] == "POST" and str(c[1]) == f"{XJ}/"][-1][2]
    assert "to_wishlist_save" in body and "products_id=2217718" in body and "price=%E2%82%AC+17%2C90" in body
    for entry in hass.config_entries.async_entries(DOMAIN):
        assert await hass.config_entries.async_unload(entry.entry_id)
