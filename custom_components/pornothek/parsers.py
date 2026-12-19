"""Page parsers for xjuggler.de (Next.js data) and jeedoo.com (HTML).

Both sites run on the same catalogue: a product id means the same title on
either site, so everything is keyed by that id.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from typing import Any

from bs4 import BeautifulSoup, Tag

MONTHS = {
    "januar": 1, "jänner": 1, "februar": 2, "märz": 3, "maerz": 3, "april": 4,
    "mai": 5, "juni": 6, "juli": 7, "august": 8, "september": 9, "oktober": 10,
    "november": 11, "dezember": 12,
    "january": 1, "february": 2, "march": 3, "may": 5, "june": 6, "july": 7,
    "october": 10, "december": 12,
}

_NEXT_RE = re.compile(
    r'<script id="__NEXT_DATA__" type="application/json"[^>]*>(.*?)</script>', re.S
)
_ID_RE = re.compile(r"/product/(\d+)")
_MONEY_RE = re.compile(r"(\d{1,3}(?:\.\d{3})*,\d{2}|\d+(?:[.,]\d+)?)")


class NotLoggedIn(Exception):
    """The page was served without a valid session."""


class ParseError(Exception):
    """The page does not look like expected (site changed?)."""


# --------------------------------------------------------------------- helpers
def parse_date(text: str | None) -> str | None:
    """German date text -> ISO date. Handles '3. Juli 2026' and '13.11.2026'."""
    if not text:
        return None
    text = text.strip()
    m = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", text)
    if m:
        d, mo, y = (int(x) for x in m.groups())
        return _iso(y, mo, d)
    m = re.search(r"(\d{1,2})\.?\s+([A-Za-zÄÖÜäöü]+)\s+(\d{4})", text)
    if m:
        mo = MONTHS.get(m.group(2).lower())
        if mo:
            return _iso(int(m.group(3)), mo, int(m.group(1)))
    return None


def _iso(y: int, mo: int, d: int) -> str | None:
    try:
        return date(y, mo, d).isoformat()
    except ValueError:
        return None


def parse_datetime(text: str | None) -> str | None:
    """'13.11.2026 - 09:40' -> '2026-11-13T09:40'."""
    if not text:
        return None
    m = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{4})\D+(\d{1,2}):(\d{2})", text)
    if m:
        d, mo, y, h, mi = (int(x) for x in m.groups())
        try:
            return datetime(y, mo, d, h, mi).isoformat(timespec="minutes")
        except ValueError:
            return None
    return parse_date(text)


def money(value: Any) -> float | None:
    """'1.234,50 €' / '8.95' / 8.95 -> float; 0 or empty -> None."""
    if value is None or value is False:
        return None
    if isinstance(value, (int, float)):
        return float(value) or None
    text = str(value).replace("\xa0", " ")
    m = _MONEY_RE.search(text)
    if not m:
        return None
    raw = m.group(1)
    if "," in raw:
        raw = raw.replace(".", "").replace(",", ".")
    try:
        num = float(raw)
    except ValueError:
        return None
    return num or None


def product_id(href: str | None) -> int | None:
    m = _ID_RE.search(href or "")
    return int(m.group(1)) if m else None


def _txt(el: Tag | None) -> str:
    return " ".join(el.get_text(" ", strip=True).split()) if el else ""


def _clean(value: Any) -> str | None:
    if value in (None, False, "", "0"):
        return None
    text = " ".join(str(value).split())
    return text or None


# ------------------------------------------------------------------- xjuggler
def next_data(html: str) -> dict[str, Any]:
    m = _NEXT_RE.search(html)
    if not m:
        raise ParseError("no __NEXT_DATA__")
    data = json.loads(m.group(1))
    return data.get("props", {}).get("pageProps", {}).get("query", {}) or {}


def xj_logged_in(query: dict[str, Any]) -> bool:
    return bool(query.get("user_logged_in"))


def xj_wishlist(html: str) -> tuple[list[dict[str, Any]], int]:
    """One wishlist page -> (items, total count)."""
    q = next_data(html)
    if not xj_logged_in(q):
        raise NotLoggedIn
    browsing = (q.get("Browsing") or [{}])[0]
    products = browsing.get("products") or {}
    rows = products.get("row") or []
    total = int(browsing.get("total_items") or 0)
    items = []
    for r in rows:
        pid = int(r["id"])
        new = money(r.get("preis_neu"))
        used = money(r.get("preis_gebraucht"))
        best = money(r.get("min_preis"))
        wish = money(r.get("wishlist_preis"))
        bought = r.get("wishlist_bought") or {}
        items.append(
            {
                "id": pid,
                "name": _clean(r.get("products_name")),
                "label": _clean(r.get("products_hersteller")),
                "actors": _clean(r.get("products_darsteller")),
                "director": _clean(r.get("products_regie")),
                "link": r.get("link"),
                "added": parse_datetime(r.get("wishlist_added")),
                "wish_price": wish,
                "price_new": new,
                "price_used": used,
                "min_price": best,
                "available": best is not None,
                "cheaper_by": round(wish - best, 2)
                if wish and best and best < wish
                else None,
                "sale": bool(r.get("aktion")),
                "ordered_on": parse_date(bought.get("date"))
                if isinstance(bought, dict)
                else None,
                "image_count": int(r.get("cover") or 0) or None,
            }
        )
    return items, total


def _seller_ship_dates(status: dict[str, list[str]], order_no: str) -> dict[str, str]:
    """'03.07.2026 13:34 - seller hat 8 Artikel versendet.' -> {seller: date}."""
    out: dict[str, str] = {}
    for line in status.get(order_no) or []:
        m = re.match(r"\s*(\d{1,2}\.\d{1,2}\.\d{4})[^-]*-\s*(.+?) hat \d+ Artikel versendet", line)
        if m:
            seller = m.group(2).strip()
            day = parse_date(m.group(1))
            if day and (seller not in out or day < out[seller]):
                out[seller] = day
    return out


def xj_orders(html: str) -> list[dict[str, Any]]:
    q = next_data(html)
    if not xj_logged_in(q):
        raise NotLoggedIn
    orders = q.get("orders")
    if not isinstance(orders, dict):
        raise ParseError("no orders block")
    overview = orders.get("orderOverview") or {}
    detail = orders.get("orderDetail") or {}
    status = orders.get("orderStatus") or {}
    out = []
    for order_no, items in detail.items():
        head = overview.get(order_no) or {}
        shipped = _seller_ship_dates(status, order_no)
        order_date = parse_date(head.get("orderDate"))
        for it in items or []:
            pid = product_id(it.get("productsUrl"))
            if pid is None or not it.get("transaction"):
                continue
            text = (it.get("status") or "").strip()
            cancelled = "storn" in text.lower()
            sent = bool(it.get("send")) and not cancelled
            seller = it.get("sellerName")
            out.append(
                {
                    "transaction": str(it["transaction"]),
                    "order_no": str(order_no),
                    "order_date": order_date,
                    "order_total": money(head.get("totalPrice")),
                    "invoice_url": head.get("invoiceUrl"),
                    "id": pid,
                    "name": _clean(it.get("productsName")),
                    "medium": _clean(it.get("productsInfo")),
                    "link": it.get("productsUrl"),
                    "condition": {1: "Neu", 2: "Gebraucht"}.get(it.get("condition")),
                    "price": money(it.get("price")),
                    "seller": seller,
                    "status": text or None,
                    "shipped": sent,
                    "shipped_on": shipped.get(seller) if sent else None,
                    "carrier": _clean(it.get("sendWith")) if sent else None,
                    "tracking": _clean(it.get("identcode")),
                    "tracking_url": _clean(it.get("identcodeUrl")),
                    "cancelled": cancelled,
                }
            )
    return out


def xj_product(html: str) -> dict[str, Any]:
    q = next_data(html)
    p = q.get("product")
    if not isinstance(p, dict) or not p.get("id"):
        raise ParseError("no product block")
    images = [e.get("xl") for e in p.get("image_extra") or [] if e.get("xl")]
    if not images and (p.get("image") or {}).get("xl"):
        images = [p["image"]["xl"]]
    runtime = p.get("runtime")
    year = _clean(p.get("year"))
    return {
        "id": int(p["id"]),
        "name": _clean(p.get("name")),
        "label": _clean(p.get("brand")),
        "actors": _clean(p.get("actors")),
        "director": _clean(p.get("director")),
        "text": _clean(p.get("text")),
        "medium": _clean(p.get("medium")),
        "runtime": f"{runtime} Min." if runtime else None,
        "release": parse_date(p.get("release")) or year,
        "ean": _clean(p.get("ean")),
        "language": _clean(p.get("language")),
        "country": _clean(p.get("country")),
        "genre": None,
        "images": images,
    }


# --------------------------------------------------------------------- jeedoo
def _soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "html.parser")


def jd_logged_in(soup: BeautifulSoup) -> bool:
    if soup.select_one('a[href="/logout/"], a[href*="/logout"]'):
        return True
    if soup.select_one('form input[name="userpwd"]'):
        return False
    return bool(soup.select_one('a[href="/mein-konto/bestellungen/bestellungen-anzeigen/"]'))


def jd_wishlist(html: str) -> tuple[list[dict[str, Any]], int | None]:
    soup = _soup(html)
    if not jd_logged_in(soup):
        raise NotLoggedIn
    total = None
    for tab in soup.select("nav.listing-tabs a.listing-tab"):
        if "status=" not in (tab.get("href") or ""):
            num = tab.select_one("span")
            if num and _txt(num).replace(".", "").isdigit():
                total = int(_txt(num).replace(".", ""))
    items = []
    for art in soup.select("article.listing-row[data-listing-row]"):
        raw = art["data-listing-row"]
        vod = re.fullmatch(r"vod_\w*?_?(\d+)", raw)
        if raw.isdigit():
            pid, key = int(raw), None
        elif vod:
            # Stream/download title: own numbering and image server.
            pid, key = int(vod.group(1)), f"vod-{vod.group(1)}"
        else:
            continue
        link = art.select_one("a.listing-row-link")
        facts = [_txt(s) for s in art.select(".listing-row-facts span")]
        cast = _txt(art.select_one(".listing-row-cast"))
        price_el = art.select_one(".listing-row-price")
        best = None
        cheaper_by = None
        sale = False
        if price_el:
            plain = price_el.find(string=re.compile(r"\d"))
            best = money(plain) if plain else None
            for badge in price_el.select(".badge"):
                bt = _txt(badge)
                if "günstiger" in bt:
                    cheaper_by = money(bt)
                elif bt.lower() == "sale":
                    sale = True
        soldout = art.select_one(".listing-row-soldout") is not None
        ordered = art.select_one(".listing-row-ordered")
        note = _txt(art.select_one(".listing-row-note"))
        items.append(
            {
                "id": pid,
                **({"key": key} if key else {}),
                "name": _txt(link) or None,
                "link": link.get("href") if link else None,
                "medium": facts[0] if facts else None,
                "label": facts[1] if len(facts) > 1 else None,
                "actors": re.sub(r"^Mit\s+", "", cast) or None,
                "director": None,
                "added": parse_date(note),
                "wish_price": None,
                "price_new": None,
                "price_used": None,
                "min_price": None if soldout else best,
                "available": (best is not None) and not soldout,
                "cheaper_by": cheaper_by,
                "sale": sale,
                "ordered_on": parse_date(_txt(ordered)) if ordered else None,
                "image_count": None,
            }
        )
    return items, total


def jd_orders(html: str) -> list[dict[str, Any]]:
    soup = _soup(html)
    if not jd_logged_in(soup):
        raise NotLoggedIn
    out = []
    for card in soup.select("section.member-card"):
        head = card.select_one(".member-order-head")
        if not head:
            continue
        head_link = head.select_one("a")
        order_date = parse_date(_txt(head_link))
        meta = _txt(head.select_one("p"))
        m = re.search(r"Nr\.\s*(\d+)", meta)
        if not m:
            continue
        order_no = m.group(1)
        total = money(meta.split("·", 1)[1]) if "·" in meta else None
        invoice = card.select_one('a[href*="rechnung"], a[href*="payment_documents"], a[href$=".pdf"]')
        for block in card.select(".member-order-seller"):
            seller = _txt(block.select_one(".member-order-seller-head a")) or None
            for li in block.select("li.member-item"):
                name_el = li.select_one("a.member-item-name")
                pid = product_id(name_el.get("href") if name_el else None)
                trans = re.search(r"Transaktion\s+(\d+)", _txt(li))
                if pid is None or not trans:
                    continue
                price = money(_txt(name_el.find_next("span"))) if name_el else None
                facts = [_txt(s) for s in li.select(".pp-dotted span")]
                status_p = None
                for p in li.select("p"):
                    t = _txt(p)
                    if re.match(r"(Versendet|Storniert|Bezahlt|Offen|Wartet|Bestellt|Zugestellt)", t):
                        status_p = p
                        break
                status = _txt(status_p.select_one("span")) if status_p else ""
                if not status and status_p:
                    status = _txt(status_p)
                full = _txt(status_p) if status_p else ""
                cancelled = status.lower().startswith("storniert")
                sent = status.lower().startswith("versendet") or status.lower().startswith("zugestellt")
                carrier = None
                cm = re.search(r"·\s*([^·]+?)(?:\s+Sendungsnummer|$)", full)
                if sent and cm:
                    carrier = cm.group(1).strip()
                track_no = _txt(li.select_one(".member-track-no")) or None
                track_link = li.select_one("a.member-track-link")
                out.append(
                    {
                        "transaction": trans.group(1),
                        "order_no": order_no,
                        "order_date": order_date,
                        "order_total": total,
                        "invoice_url": invoice.get("href") if invoice else None,
                        "id": pid,
                        "name": _txt(name_el) or None,
                        "medium": facts[0] if facts else None,
                        "link": name_el.get("href"),
                        "condition": facts[1] if len(facts) > 1 else None,
                        "price": price,
                        "seller": seller,
                        "status": status or None,
                        "shipped": sent,
                        "shipped_on": parse_date(status) if sent else None,
                        "carrier": carrier,
                        "tracking": track_no,
                        "tracking_url": track_link.get("href") if track_link else None,
                        "cancelled": cancelled,
                    }
                )
    return out


def jd_product(html: str, img_base: str) -> dict[str, Any]:
    soup = _soup(html)
    h1 = soup.select_one("h1")
    if h1:
        for sr in h1.select(".sr-only"):
            sr.decompose()
    ld: dict[str, Any] = {}
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            data = json.loads(script.string or "")
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("@type") == "Product":
            ld = data
            break
    pid = ld.get("sku")
    if not pid:
        canon = soup.select_one('link[rel="canonical"]')
        pid = product_id(canon.get("href") if canon else None)
    if not pid:
        raise ParseError("no product id")
    facts: dict[str, str] = {}
    for row in soup.select("dl > div"):
        dt, dd = row.select_one("dt"), row.select_one("dd")
        if dt and dd:
            facts[_txt(dt)] = _txt(dd)
    actors = facts.get("Darsteller") or facts.get("Darstellerinnen")
    brand = ld.get("brand")
    return {
        "id": int(pid),
        "name": _txt(h1) or ld.get("name"),
        "label": facts.get("Studio") or facts.get("Label")
        or (brand.get("name") if isinstance(brand, dict) else None),
        "actors": actors,
        "director": facts.get("Regie"),
        "text": None,
        "medium": facts.get("Format"),
        "runtime": facts.get("Laufzeit"),
        "release": parse_date(facts.get("Erscheinungsdatum") or facts.get("Erschienen")),
        "ean": facts.get("EAN") or ld.get("gtin"),
        "language": facts.get("Sprache"),
        "country": facts.get("Land"),
        "genre": facts.get("Genre"),
        # jeedoo shows only the front; the shared image server is probed later.
        "images": None,
        "img_base": img_base,
    }


# ---------------------------------------------------------------- carts (xj)
_SKIP_KEYS = {"alsoBuyed", "alsoInteresting", "MainMenu", "SEO", "SubMenu", "status", "urls"}


def xj_cart(html: str) -> list[dict[str, Any]]:
    """Cart of xjuggler: collect product entries from the page data."""
    q = next_data(html)
    if not xj_logged_in(q):
        raise NotLoggedIn
    found: dict[int, dict[str, Any]] = {}

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            link = next(
                (v for k, v in node.items()
                 if isinstance(v, str) and k in ("productsUrl", "link", "url", "products_url")
                 and _ID_RE.search(v)),
                None,
            )
            if link:
                pid = product_id(link)
                found.setdefault(pid, {
                    "id": pid,
                    "name": _clean(node.get("productsName") or node.get("products_name") or node.get("name")),
                    "label": _clean(node.get("products_hersteller") or node.get("brand")),
                    "link": link,
                    "price": money(node.get("price") or node.get("products_price")),
                    "qty": int(node.get("quantity") or node.get("qty") or 1),
                })
            for k, v in node.items():
                if k not in _SKIP_KEYS:
                    walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk({k: v for k, v in q.items() if k not in _SKIP_KEYS})
    return list(found.values())


def jd_cart(html: str) -> list[dict[str, Any]]:
    soup = _soup(html)
    if not jd_logged_in(soup):
        raise NotLoggedIn
    main = soup.select_one("main") or soup
    found: dict[int, dict[str, Any]] = {}
    for a in main.select('a[href*="/product/"]'):
        box = a.find_parent(class_=re.compile(r"cart|basket|checkout"))
        if box is None:
            continue
        pid = product_id(a.get("href"))
        if pid is None or (pid in found and found[pid]["name"]):
            continue
        found[pid] = {"id": pid, "name": _txt(a) or None, "label": None,
                      "link": a.get("href"), "price": None, "qty": 1}
    return list(found.values())


# ------------------------------------------------------------- OpenErotik
_OE_ID = re.compile(r"-p-(\d+)\.html")
_OE_BOUGHT = re.compile(r"am (\d{1,2}\.\d{1,2}\.\d{4}) bereits gekauft")
_OE_ADDED = re.compile(r"hinzugef\w+ am (\d{1,2}\.\d{1,2}\.\d{4})")


def oe_logged_in(html: str) -> bool:
    return "logoff.php" in html


def _oe_id(href: str | None) -> int | None:
    m = _OE_ID.search(href or "")
    return int(m.group(1)) if m else None


def split_label(text: str | None) -> tuple[str | None, str | None]:
    """'Name (Label - Serie)' -> ('Name', 'Label - Serie')."""
    if not text:
        return None, None
    text = " ".join(text.split())
    m = re.match(r"^(.*?)\s*\(([^()]*)\)\s*$", text)
    if m and m.group(1):
        return m.group(1).strip(), m.group(2).strip()
    return text, None


def _oe_price(box: Tag) -> float | None:
    new = box.select_one(".product-price-new")
    if new:
        return money(_txt(new))
    el = box.select_one(".product-price, span.price, .price")
    return money(_txt(el)) if el else None


def oe_wishlist(html: str) -> list[dict[str, Any]]:
    """Wishlist of both OpenErotik layouts (.com bootstrap, .de tables)."""
    if not oe_logged_in(html):
        raise NotLoggedIn
    soup = _soup(html)
    items: dict[int, dict[str, Any]] = {}
    for a in soup.select("a.product-link, .itemListingTitle a.itemTitle"):
        pid = _oe_id(a.get("href"))
        if pid is None or pid in items:
            continue
        box = a.find_parent(class_="product") or a.find_parent("tr") or a.parent
        label_el = box.select_one(".product-manufacturer, .itemListingTitle .smallText")
        label = _txt(label_el).strip("() ") or None
        text = _txt(box)
        price = _oe_price(box)
        unavailable = "nicht auf Lager" in text or "nicht lieferbar" in text
        bought = _OE_BOUGHT.search(text)
        added = _OE_ADDED.search(text)
        old = box.select_one(".product-price-old")
        items[pid] = {
            "id": pid,
            "name": _txt(a) or None,
            "label": label,
            "link": a.get("href"),
            "medium": None, "actors": None, "director": None,
            "added": parse_date(added.group(1)) if added else None,
            "wish_price": None,
            "price_new": price,
            "price_used": None,
            "min_price": None if unavailable else price,
            "available": price is not None and not unavailable,
            "cheaper_by": round(money(_txt(old)) - price, 2) if old and price and money(_txt(old)) else None,
            "sale": box.select_one(".product-price-percent") is not None,
            "ordered_on": parse_date(bought.group(1)) if bought else None,
            "image_count": None,
        }
    return list(items.values())


def oe_cart(html: str) -> list[dict[str, Any]]:
    if not oe_logged_in(html):
        raise NotLoggedIn
    soup = _soup(html)
    items: dict[int, dict[str, Any]] = {}
    for inp in soup.select('input[name="products_id[]"]'):
        row = inp.find_parent("tr") or inp.find_parent(class_="row")
        if row is None:
            continue
        link = next((a for a in row.select("a[href]") if _OE_ID.search(a.get("href", ""))), None)
        pid = _oe_id(link.get("href")) if link else None
        if pid is None:
            try:
                pid = int(str(inp.get("value")).split("{")[0])
            except ValueError:
                continue
        label = next((_txt(a) for a in row.select('a[href*="hersteller"], a[href*="-m-"]')), None)
        qty_el = row.select_one('input[name="cart_quantity[]"]')
        prices = [money(_txt(td)) for td in row.select("td") if "€" in _txt(td)]
        items[pid] = {
            "id": pid,
            "name": _txt(link) if link else None,
            "label": label,
            "link": link.get("href") if link else None,
            "price": next((p for p in prices if p), None),
            "qty": int(qty_el.get("value") or 1) if qty_el else 1,
        }
    return list(items.values())


def oe_history(html: str) -> list[str]:
    """Order list -> order ids (for the info pages)."""
    if not oe_logged_in(html):
        raise NotLoggedIn
    ids = re.findall(r"account_history_info\.php\?order_id=(\d+)", html)
    return list(dict.fromkeys(ids))


def oe_order(html: str, order_id: str) -> list[dict[str, Any]]:
    if not oe_logged_in(html):
        raise NotLoggedIn
    soup = _soup(html)
    main = soup.select_one("main") or soup
    text = _txt(main)

    def after(label: str) -> str | None:
        m = re.search(label + r"\s+(\S+(?: \S+)?)", text)
        return m.group(1) if m else None

    order_no = (re.search(r"Bestellnummer\s+([A-Z]{2}[\d-]+)", text) or [None, order_id])[1]
    order_date = parse_date(after("Bestelldatum"))
    status = (re.search(r"aktueller Status\s+(\w+)", text) or [None, None])[1]
    carrier = None
    for p in main.select("p"):
        if _txt(p) == "Versandart":
            nxt = p.find_next_sibling("p")
            carrier = _txt(nxt) or None
            break
    total = re.search(r"Summe:\s*€\s*([\d.,]+)", text)
    shipped = (status or "").lower().startswith(("versendet", "geliefert", "zugestellt"))
    cancelled = (status or "").lower().startswith("storn")
    out = []
    head = next((h for h in main.select("h3, h2") if _txt(h) == "Produkte"), None)
    box = head.find_next_sibling() if head else None
    rows = box.select(":scope > .row") if box else []
    pos = 0
    for row in rows:
        cols = row.find_all("div", recursive=False)
        if len(cols) < 3:
            continue
        qty = re.match(r"(\d+)\s*x", _txt(cols[0]))
        if not qty:
            continue
        pos += 1
        name_col = cols[1]
        for small in name_col.select("small"):
            small.decompose()
        name, label = split_label(_txt(name_col))
        out.append({
            "transaction": f"{order_id}-{pos}",
            "order_no": order_no,
            "order_date": order_date,
            "order_total": money(total.group(1)) if total else None,
            "invoice_url": f"/account_history_file.php?order_id={order_id}",
            "id": None,
            "name": name,
            "label": label,
            "medium": None,
            "link": None,
            "condition": None,
            "qty": int(qty.group(1)),
            "price": money(_txt(cols[2])),
            "seller": None,
            "status": status,
            "shipped": shipped,
            "shipped_on": order_date if shipped else None,
            "carrier": carrier if shipped else None,
            "tracking": None,
            "tracking_url": None,
            "cancelled": cancelled,
        })
    return out


def oe_search(html: str) -> list[tuple[int, str, str | None]]:
    soup = _soup(html)
    out = []
    for a in soup.select("a.itemTitle, a.product-link"):
        pid = _oe_id(a.get("href"))
        if pid is None:
            continue
        name, label = split_label(a.get("title") or "")
        if not name:
            name = _txt(a)
        if not label:
            box = a.find_parent(class_=re.compile("product|row")) or a.parent
            label = _txt(box.select_one(".product-manufacturer")).strip("() ") or None
        out.append((pid, name, label))
    return out


def oe_product(html: str) -> dict[str, Any]:
    soup = _soup(html)
    h1 = soup.select_one('h1[itemprop="name"]') or soup.select_one("h1")
    sku = soup.select_one('[itemprop="sku"]')
    canon = soup.select_one('link[rel="canonical"]')
    pid = _oe_id(canon.get("href") if canon else None)
    if pid is None and sku:
        m = re.search(r"(\d+)", _txt(sku))
        pid = int(m.group(1)) if m else None
    if pid is None or h1 is None:
        raise ParseError("no product")
    facts: dict[str, str] = {}
    for div in soup.select(".product-facts div"):
        strong = div.find("strong", recursive=False)
        if strong and not div.find("div"):
            key = _txt(strong).rstrip(": ").strip()
            facts[key] = _txt(div)[len(_txt(strong)):].strip(" :")
    brand = soup.select_one('[itemprop="brand"] meta[itemprop="name"]')
    desc = soup.select_one('[itemprop="description"]')
    images: list[str] = []
    for img in soup.select("img"):
        src = img.get("src") or img.get("data-src") or ""
        if re.search(r"cs1\.jpg$", src) and str(pid) in src:
            images = [re.sub(r"cs1\.jpg$", "cl1.jpg", src)]
            break
    runtime = facts.get("Laufzeit")
    return {
        "id": pid,
        "name": _txt(h1),
        "label": brand.get("content") if brand else None,
        "actors": facts.get("Darsteller"),
        "director": facts.get("Regie"),
        "text": _txt(desc) or None,
        "medium": facts.get("Format") or facts.get("Medium"),
        "runtime": runtime.replace("min.", "Min.") if runtime else None,
        "release": parse_date(facts.get("Erscheinungsdatum")),
        "ean": facts.get("EAN"),
        "language": facts.get("Sprache"),
        "country": facts.get("Herkunft"),
        "genre": facts.get("Genre"),
        "images": images or None,
    }


# ------------------------------------------------------------------ search
def xj_search(html: str) -> list[dict[str, Any]]:
    """xjuggler search result (Next.js data): one dict per product."""
    q = next_data(html)
    if not xj_logged_in(q):
        raise NotLoggedIn
    rows = (((q.get("Browsing") or [{}])[0]).get("products") or {}).get("row") or []
    out = []
    for r in rows:
        if not str(r.get("id", "")).isdigit():
            continue
        out.append({
            "pid": int(r["id"]),
            "name": " ".join(str(r.get("products_name") or "").split()),
            "label": r.get("products_hersteller") or None,
            "actors": r.get("products_darsteller") or None,
            "price": money(r.get("min_preis")),
            "link": r.get("link"),
            "images": int(r.get("cover") or 0),
        })
    return out


def jd_search(html: str) -> list[dict[str, Any]]:
    """jeedoo search result grid: DVDs and stream/download titles."""
    soup = _soup(html)
    if not jd_logged_in(soup):
        raise NotLoggedIn
    out = []
    for item in soup.select(".listing-grid .item"):
        # Logged in, the link sits inside a div.item (wishlist heart next to it).
        a = item if item.name == "a" else item.find("a", href=True)
        if a is None:
            continue
        href = a.get("href") or ""
        m = re.search(r"/product/(\d+)", href)
        vod = re.search(r"vod_\w*?_?(\d+)", href)
        if not m and not vod:
            continue
        title = a.select_one("span.truncate")
        spans = a.find_all("span", recursive=False)
        name = _txt(title) if title else _txt(spans[1]) if len(spans) > 1 else _txt(a)
        price = a.select_one("strong")
        out.append({
            "pid": int((m or vod).group(1)),
            "vod": bool(vod and not m),
            "name": name,
            "label": None,
            "price": money(_txt(price)) if price else None,
            "link": href,
        })
    return out


def oe_search_hits(html: str) -> list[dict[str, Any]]:
    """OpenErotik search result list with price and cover image."""
    soup = _soup(html)
    out = []
    for box in soup.select("div.product-listing"):
        a = box.select_one("a.itemTitle")
        pid = _oe_id(a.get("href")) if a else None
        if pid is None:
            continue
        name, label = split_label(a.get("title") or "")
        img = box.select_one("img[data-src]")
        out.append({
            "pid": pid,
            "name": name or _txt(a),
            "label": label,
            "price": _oe_price(box),
            "link": a.get("href"),
            "image": img.get("data-src") if img else None,
        })
    return out
