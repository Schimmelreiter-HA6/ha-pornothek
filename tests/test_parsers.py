"""Parser tests against fixtures modelled on the real pages (Dec 2026)."""

from pathlib import Path

import pytest

from custom_components.pornothek import parsers

FIX = Path(__file__).parent / "fixtures"


def load(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


def test_dates_and_money():
    assert parsers.parse_date("Bestellung vom 3. Juli 2026") == "2026-07-03"
    assert parsers.parse_date("Gemerkt am 11. Dezember 2026") == "2026-12-11"
    assert parsers.parse_date("28.04.2022") == "2022-04-28"
    assert parsers.parse_datetime("13.11.2026 - 09:40") == "2026-11-13T09:40"
    assert parsers.money("1.234,50 €") == 1234.5
    assert parsers.money("2,84\xa0€ günstiger") == 2.84
    assert parsers.money("0.00") is None
    assert parsers.money(8.95) == 8.95


def test_xj_wishlist():
    items, total = parsers.xj_wishlist(load("xj_wishlist_1.html"))
    assert total == 3
    one, two = items
    assert one["id"] == 1625989 and one["available"] and one["min_price"] == 8.95
    assert one["cheaper_by"] is None and one["added"] == "2026-11-13T09:40"
    assert two["cheaper_by"] == 2.51 and two["sale"] and two["ordered_on"] == "2022-04-28"
    assert two["actors"] == "Anna A, Berta B" and two["director"] == "Regie R"
    items, _ = parsers.xj_wishlist(load("xj_wishlist_2.html"))
    assert items[0]["available"] is False and items[0]["min_price"] is None


def test_xj_logged_out():
    with pytest.raises(parsers.NotLoggedIn):
        parsers.xj_wishlist(load("xj_logged_out.html"))


def test_xj_orders():
    rows = {r["transaction"]: r for r in parsers.xj_orders(load("xj_orders.html"))}
    a = rows["31873283"]
    assert a["id"] == 1446800 and a["order_date"] == "2026-07-03"
    assert a["shipped"] and a["shipped_on"] == "2026-07-03" and a["carrier"] == "Hermes"
    assert a["tracking"] == "02184145002650" and a["condition"] == "Neu"
    assert rows["31873284"]["condition"] == "Gebraucht" and rows["31873284"]["price"] == 20
    c = rows["30000001"]
    assert c["cancelled"] and not c["shipped"] and c["carrier"] is None


def test_xj_product():
    p = parsers.xj_product(load("xj_product.html"))
    assert p["id"] == 1625989 and p["runtime"] == "110 Min." and p["release"] == "2008-03-25"
    assert p["images"] == [
        "https://img1.xjuggler.de/600/1625989.jpg",
        "https://img1.xjuggler.de/600/1625989_1.jpg",
    ]
    assert p["actors"] is None and p["text"] == "Titel und Cover sagen alles"


def test_jd_wishlist():
    items, total = parsers.jd_wishlist(load("jd_wishlist_1.html"))
    assert total == 5 and len(items) == 3
    five, six, seven = items
    assert five["min_price"] == 24.9 and five["medium"] == "DVD" and five["label"] == "Ep Video"
    assert six["cheaper_by"] == 2.84 and six["sale"] and six["actors"] == "Judith, Eli"
    assert seven["ordered_on"] == "2024-10-26" and seven["added"] == "2026-12-11"
    items, _ = parsers.jd_wishlist(load("jd_wishlist_2.html"))
    assert items[0]["available"] is False and items[0]["min_price"] is None
    vod = items[1]
    assert vod["key"] == "vod-2858596" and vod["id"] == 2858596 and vod["medium"] == "Stream"
    assert vod["min_price"] == 5.4 and vod["link"].startswith("/stream-download/vod_ms_2858596")
    assert parsers.jd_wishlist(load("jd_wishlist_3.html"))[0] == []
    with pytest.raises(parsers.NotLoggedIn):
        parsers.jd_wishlist(load("jd_logged_out.html"))


def test_jd_orders():
    rows = parsers.jd_orders(load("jd_orders_1.html"))
    assert len(rows) == 2
    r = rows[0]
    assert r["order_no"] == "40000219633" and r["order_date"] == "2026-12-15"
    assert r["order_total"] == 31.8 and r["price"] == 15.9 and r["seller"] == "Lucky-DVD"
    assert r["shipped_on"] == "2026-12-15" and r["carrier"] == "DHL"
    assert r["tracking"] == "00340433970650114758" and "dhl.de" in r["tracking_url"]
    assert r["medium"] == "DVD" and r["condition"] == "Neu"
    rows = {x["transaction"]: x for x in parsers.jd_orders(load("jd_orders_2.html"))}
    assert rows["30655279"]["carrier"] == "Deutsche Post" and rows["30655279"]["tracking"] is None
    assert rows["30655290"]["cancelled"] and not rows["30655290"]["shipped"]


def test_jd_product():
    p = parsers.jd_product(load("jd_product.html"), "https://img1.jeedoo.com")
    assert p["id"] == 1635325 and p["name"] == "Testfilm Fünf"
    assert p["label"] == "ep Video" and p["genre"] == "Klassiker" and p["runtime"] == "60 Min."
    assert p["ean"] == "5703048002474" and p["images"] is None


def loadb(name: str) -> str:
    return (FIX / name).read_bytes().decode("cp1252")


def test_carts():
    rows = parsers.xj_cart(load("xj_cart_full.html"))
    assert [(r["id"], r["name"], r["price"]) for r in rows] == [(1625989, "Testfilm Eins", 8.95)]
    assert parsers.xj_cart(load("xj_cart.html")) == []  # recommendations are not the cart
    rows = parsers.jd_cart(load("jd_cart.html"))
    assert [r["id"] for r in rows] == [1635325]


def test_oe_wishlists():
    com = {r["id"]: r for r in parsers.oe_wishlist(loadb("oe_com_wishlist.html"))}
    one = com[42548]
    assert one["name"] == "Testfilm Eins" and one["label"] == "Label A - Serie"
    assert not one["available"] and one["min_price"] is None and one["price_new"] == 17.99
    assert one["ordered_on"] == "2025-01-02" and one["added"] == "2024-12-27"
    two = com[51000]
    assert two["available"] and two["min_price"] == 12.9 and two["cheaper_by"] == 6.0 and two["sale"]
    de = parsers.oe_wishlist(loadb("oe_de_wishlist.html"))
    assert [(r["id"], r["label"], r["min_price"], r["added"]) for r in de] == [
        (87714, "Magma - Classic Collection", 17.99, "2021-05-17")]
    with pytest.raises(parsers.NotLoggedIn):
        parsers.oe_wishlist(loadb("oe_login.html"))


def test_oe_cart():
    rows = parsers.oe_cart(loadb("oe_de_cart.html"))
    assert [(r["id"], r["qty"], r["price"], r["label"]) for r in rows] == [
        (94885, 1, 17.99, "Magma - Classic Collection"), (87714, 2, 17.99, "Magma - Classic Collection")]
    assert parsers.oe_cart(loadb("oe_com_cart.html")) == []


def test_oe_orders_and_search():
    assert parsers.oe_history(loadb("oe_history.html")) == ["413311"]
    rows = parsers.oe_order(loadb("oe_order_413311.html"), "413311")
    assert [(r["transaction"], r["name"], r["label"], r["qty"], r["price"]) for r in rows] == [
        ("413311-1", "Testfilm Eins", "Label A - Serie", 1, 17.99),
        ("413311-2", "Porn Kalender 2025", "Orion", 2, 5.9),
    ]
    r = rows[0]
    assert r["order_no"] == "AT2502-413311-01" and r["order_date"] == "2025-01-02"
    assert r["shipped"] and r["carrier"] == "DHL" and r["order_total"] == 34.78
    hits = parsers.oe_search(loadb("oe_search.html"))
    assert (42548, "Testfilm Eins", "Label A - Serie") in hits
    assert parsers.oe_search(loadb("oe_search_empty.html")) == []


def test_oe_product():
    p = parsers.oe_product(loadb("oe_product.html"))
    assert p["id"] == 42548 and p["label"] == "Label A" and p["runtime"] == "77 Min."
    assert p["actors"] == "Carole P, Cathy M" and p["genre"] == "Hardcore Spielfilm, Oral"
    assert p["country"] == "Frankreich" and p["text"].startswith("Sam")
    assert p["images"] == ["https://shop.openerotik.com/img/tabu/testfilm-eins-42548cl1.jpg"]
