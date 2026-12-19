"""HTTP clients, one per account (xjuggler, jeedoo or OpenErotik)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from typing import Any
from urllib.parse import quote_plus, urljoin

import aiohttp

from . import parsers
from .const import (
    CATALOG_VOD,
    REQUEST_PAUSE,
    SITE_JEEDOO,
    SITE_OPENEROTIK,
    SITE_XJUGGLER,
    SITES,
    VOD_IMG,
)

_LOGGER = logging.getLogger(__name__)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "de-DE,de;q=0.9",
}

XJ_WISH = "/mein-konto/wunschliste/"
XJ_WISH_PAGE = "/mein-konto/wunschliste/seite/{page}/?show=wishlist"
XJ_ORDERS = "/mein-konto/bestellungen/bestellungen-anzeigen/?orderFilter=all"
XJ_CART = "/warenkorb/"
JD_WISH = "/mein-konto/bestellungen/ihre-wunschliste/?page={page}"
JD_ORDERS = "/mein-konto/bestellungen/bestellungen-anzeigen/?page={page}"
JD_CART = "/shopping-cart/"
MAX_PAGES = 200


class AuthError(Exception):
    """Login refused."""


class SiteError(Exception):
    """Site unreachable or answered unexpectedly."""


def title_key(catalog: str, pid: int | str) -> str:
    return f"{catalog}-{pid}"


def unresolved_key(catalog: str, name: str | None, label: str | None) -> str:
    """Key for an ordered article that could not be found in the shop."""
    raw = f"{norm(name)}|{norm(label)}".encode()
    return f"{catalog}-x{hashlib.sha1(raw).hexdigest()[:12]}"


def norm(text: str | None) -> str:
    """Compare-friendly form of a title or label."""
    if not text:
        return ""
    t = text.casefold()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss"), ("&", "und")):
        t = t.replace(a, b)
    t = re.sub(r"[^a-z0-9]+", " ", t)
    return " ".join(t.split())


def norm_label(text: str | None) -> str:
    """Main label: 'Tabu - Pornoklassiker' and 'Tabu' compare equal."""
    if not text:
        return ""
    return norm(re.split(r"\s+-\s+", text.strip("() "), maxsplit=1)[0])


class SiteClient:
    """Fetches wishlist, cart, orders and product data of one account."""

    def __init__(
        self, session: aiohttp.ClientSession, site: str, username: str, password: str
    ) -> None:
        self.session = session
        self.site = site
        cfg = SITES[site]
        self.catalog = cfg["catalog"]
        self.shops: dict[str, str] = cfg["shops"]
        self.main_shop = next(iter(self.shops))
        self.base = self.shops[self.main_shop]
        self.img_base = cfg["img"]
        self._username = username
        self._password = password
        self._lock = asyncio.Lock()
        self._logged_in: set[str] = set()

    # ------------------------------------------------------------------ http
    def _url(self, path: str, shop: str | None = None) -> str:
        if path.startswith("http"):
            return path
        return self.shops[shop or self.main_shop] + path

    async def _get(self, url: str) -> str:
        try:
            async with self.session.get(
                url, headers=HEADERS, timeout=aiohttp.ClientTimeout(total=60)
            ) as resp:
                if resp.status >= 500:
                    raise SiteError(f"{url}: HTTP {resp.status}")
                charset = (resp.charset or "").lower()
                if charset in ("iso-8859-1", "latin-1", "latin1") or (
                    self.site == SITE_OPENEROTIK and not charset
                ):
                    text = (await resp.read()).decode("cp1252", errors="replace")
                else:
                    text = await resp.text(errors="replace")
                if "/login" in str(resp.url) and "/login" not in url:
                    raise parsers.NotLoggedIn
                return text
        except (aiohttp.ClientError, TimeoutError) as err:
            raise SiteError(f"{url}: {err}") from err

    async def _post(self, url: str, form: dict[str, str], referer: str) -> None:
        try:
            async with self.session.post(
                url, data=form,
                headers={**HEADERS, "Referer": referer, "Origin": re.sub(r"(https://[^/]+).*", r"\1", url)},
                timeout=aiohttp.ClientTimeout(total=60),
            ) as resp:
                await resp.read()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise SiteError(f"login: {err}") from err

    async def login(self, shop: str | None = None) -> None:
        """Log in on one shop (default: all shops of the site)."""
        for name in [shop] if shop else list(self.shops):
            await self._login_shop(name)

    async def _login_shop(self, shop: str) -> None:
        login_url = self._url("/login.php" if self.site == SITE_OPENEROTIK else "/login/", shop)
        page = await self._get(login_url)
        if self.site == SITE_OPENEROTIK:
            hidden = dict(re.findall(r'<input[^>]*type="hidden"[^>]*name="([^"]+)"[^>]*value="([^"]*)"', page))
            form = {**hidden, "email_address": self._username, "password": self._password}
            form.setdefault("loguwx", "")
            await self._post(self._url("/login.php?action=process", shop), form, login_url)
        else:
            hit = re.search(r'name="login_hit"[^>]*value="([^"]*)"', page) or re.search(
                r'value="([^"]*)"[^>]*name="login_hit"', page
            )
            form = {
                "username": self._username,
                "userpwd": self._password,
                "login_hit": hit.group(1) if hit else "true",
            }
            if self.site == SITE_JEEDOO:
                form["stay_logged_in"] = "1"
            await self._post(login_url, form, login_url)
        if not await self._check_session(shop):
            raise AuthError(f"login refused on {shop}")
        self._logged_in.add(shop)

    async def _check_session(self, shop: str) -> bool:
        try:
            if self.site == SITE_XJUGGLER:
                html = await self._get(self._url(XJ_ORDERS, shop))
                return parsers.xj_logged_in(parsers.next_data(html))
            if self.site == SITE_JEEDOO:
                html = await self._get(self._url("/mein-konto/", shop))
                return parsers.jd_logged_in(parsers._soup(html))
            html = await self._get(self._url("/account_history.php", shop))
            return parsers.oe_logged_in(html)
        except (parsers.NotLoggedIn, parsers.ParseError):
            return False

    async def _page(self, path: str, parse, shop: str | None = None):
        """Fetch and parse; log in again once when the session ran out."""
        shop = shop or self.main_shop
        for attempt in (1, 2):
            if shop not in self._logged_in:
                await self.login(shop)
            try:
                return parse(await self._get(self._url(path, shop)))
            except parsers.NotLoggedIn:
                self._logged_in.discard(shop)
                if attempt == 2:
                    raise AuthError("session lost after login") from None
        raise AuthError("unreachable")

    def _keyed(self, items: list[dict[str, Any]], shop: str) -> list[dict[str, Any]]:
        for it in items:
            if it.get("id") is not None and not it.get("key"):
                it["key"] = title_key(self.catalog, it["id"])
            it["shop"] = shop
        return items

    # ------------------------------------------------------------------ data
    async def wishlist(self) -> list[dict[str, Any]]:
        async with self._lock:
            if self.site == SITE_OPENEROTIK:
                out = []
                for shop in self.shops:
                    rows = await self._page("/wishlist.php", parsers.oe_wishlist, shop)
                    out += self._keyed(rows, shop)
                    await asyncio.sleep(REQUEST_PAUSE)
                return out
            items: dict[int, dict[str, Any]] = {}
            total: int | None = None
            for page in range(1, MAX_PAGES + 1):
                if self.site == SITE_XJUGGLER:
                    path = XJ_WISH if page == 1 else XJ_WISH_PAGE.format(page=page)
                    rows, total = await self._page(path, parsers.xj_wishlist)
                else:
                    rows, tot = await self._page(JD_WISH.format(page=page), parsers.jd_wishlist)
                    total = tot if tot is not None else total
                new = [r for r in rows if r["id"] not in items]
                for r in rows:
                    items.setdefault(r["id"], r)
                if not new or (total is not None and len(items) >= total):
                    break
                await asyncio.sleep(REQUEST_PAUSE)
            if total is not None and len(items) < total:
                # Incomplete scan: signal it, so nothing gets removed.
                raise SiteError(f"wishlist incomplete: {len(items)} of {total}")
            return self._keyed(list(items.values()), self.main_shop)

    async def cart(self) -> list[dict[str, Any]]:
        async with self._lock:
            if self.site == SITE_OPENEROTIK:
                out = []
                for shop in self.shops:
                    rows = await self._page("/shopping_cart.php", parsers.oe_cart, shop)
                    out += self._keyed(rows, shop)
                    await asyncio.sleep(REQUEST_PAUSE)
                return out
            if self.site == SITE_XJUGGLER:
                return self._keyed(await self._page(XJ_CART, parsers.xj_cart), self.main_shop)
            return self._keyed(await self._page(JD_CART, parsers.jd_cart), self.main_shop)

    async def orders(self, known: dict[str, str] | None = None) -> list[dict[str, Any]]:
        """All ordered articles. `known` maps transaction -> title key of
        earlier scans, so OpenErotik articles are only searched once."""
        async with self._lock:
            if self.site == SITE_XJUGGLER:
                return self._keyed(await self._page(XJ_ORDERS, parsers.xj_orders), self.main_shop)
            if self.site == SITE_JEEDOO:
                seen: dict[str, dict[str, Any]] = {}
                for page in range(1, MAX_PAGES + 1):
                    rows = await self._page(JD_ORDERS.format(page=page), parsers.jd_orders)
                    new = [r for r in rows if r["transaction"] not in seen]
                    for r in rows:
                        seen.setdefault(r["transaction"], r)
                    if not new:
                        break
                    await asyncio.sleep(REQUEST_PAUSE)
                return self._keyed(list(seen.values()), self.main_shop)
            return await self._oe_orders(known or {})

    async def _oe_orders(self, known: dict[str, str]) -> list[dict[str, Any]]:
        ids = await self._page("/account_history.php", parsers.oe_history)
        out: list[dict[str, Any]] = []
        for oid in ids:
            await asyncio.sleep(REQUEST_PAUSE)
            rows = await self._page(
                f"/account_history_info.php?order_id={oid}",
                lambda html, oid=oid: parsers.oe_order(html, oid),
            )
            for r in rows:
                r["shop"] = self.main_shop
                key = known.get(r["transaction"])
                if key and not key.startswith(f"{self.catalog}-x"):
                    r["key"] = key
                    continue
                pid = await self._oe_find(r["name"], r["label"])
                r["key"] = (
                    title_key(self.catalog, pid) if pid
                    else unresolved_key(self.catalog, r["name"], r["label"])
                )
                if pid:
                    r["id"] = pid
            out += rows
        return out

    async def _oe_find(self, name: str | None, label: str | None) -> int | None:
        """Shop search; only an exact title match (and label, if given) counts."""
        if not name:
            return None
        await asyncio.sleep(REQUEST_PAUSE)
        query = quote_plus(name, encoding="cp1252", errors="replace")
        try:
            hits = await self._page(
                f"/advanced_search_result.php?keywords={query}", parsers.oe_search
            )
        except parsers.ParseError:
            return None
        want, want_label = norm(name), norm_label(label)
        for pid, hit_name, hit_label in hits:
            if norm(hit_name) == want and (
                not want_label or not hit_label or norm_label(hit_label) == want_label
            ):
                return pid
        return None

    async def product(self, pid: int) -> dict[str, Any]:
        async with self._lock:
            if self.site == SITE_XJUGGLER:
                return await self._page(f"/product/{pid}/", parsers.xj_product)
            if self.site == SITE_JEEDOO:
                return await self._page(
                    f"/product/{pid}/", lambda html: parsers.jd_product(html, self.img_base)
                )
            details = await self._page(f"/product_info.php?products_id={pid}", parsers.oe_product)
            details["images"] = [urljoin(self.base + "/", u) for u in details.get("images") or []]
            return details

    # -------------------------------------------------------------- search
    async def search(self, query: str) -> list[dict[str, Any]]:
        """Titles of the shop matching `query`, with the images to fetch as covers."""
        # Episode numbers are padded in the collection ('110% Natural 09'), not in the shops.
        query = re.sub(r"\b0+(\d)", r"\1", " ".join(query.split()))
        if len(query) < 2:
            return []
        async with self._lock:
            if self.site == SITE_XJUGGLER:
                rows = await self._page(f"/pornofilme/?search={quote_plus(query)}", parsers.xj_search)
            elif self.site == SITE_JEEDOO:
                rows = await self._page(f"/?search={quote_plus(query)}&show_no_offer=1", parsers.jd_search)
            else:
                rows = await self._page(
                    "/advanced_search_result.php?keywords="
                    + quote_plus(query, encoding="cp1252", errors="replace"),
                    parsers.oe_search_hits,
                )
        out = []
        for r in rows:
            pid = r["pid"]
            if r.get("vod"):
                key = title_key(CATALOG_VOD, pid)
                image = f"{VOD_IMG}/600/{pid}_1.jpg"
                covers: list[tuple[str, str]] = []  # scene stills, not covers
            elif self.site == SITE_OPENEROTIK:
                key = title_key(self.catalog, pid)
                small = urljoin(self.base + "/", r.get("image") or "") if r.get("image") else None
                image = small
                # The large picture is the whole folded cover (back, spine, front).
                covers = [("Covers", re.sub(r"c[fs]1\.jpg$", "cl1.jpg", small))] if small else []
            else:
                key = title_key(self.catalog, pid)
                image = f"{self.img_base}/600/{pid}.jpg"
                covers = [("Cover 1 - Front", image), ("Cover 2 - Back", f"{self.img_base}/600/{pid}_1.jpg")]
            out.append({
                "key": key,
                "site": self.site,
                "shop": self.main_shop,
                "name": r.get("name"),
                "label": r.get("label"),
                "actors": r.get("actors"),
                "price": r.get("price"),
                "url": urljoin(self.base + "/", r.get("link") or ""),
                "image": image,
                "covers": covers,
            })
        return out

    # ------------------------------------------------------------- actions
    def can_remove(self, shop: str) -> bool:
        """Shops whose wishlist entries can be removed from Home Assistant."""
        return shop in self.shops

    async def remove_from_wishlist(self, key: str, shop: str) -> bool:
        """Remove one title from the wishlist of `shop`. True on success."""
        catalog, _, raw = key.partition("-")
        if not raw.isdigit() or not self.can_remove(shop):
            return False
        async with self._lock:
            if shop not in self._logged_in:
                await self.login(shop)
            if shop == "openerotik.de":
                # Old layout: a plain link; the answer is the wishlist without the title.
                html = await self._get(self._url(f"/wishlist.php?delwish={raw}", shop))
                return parsers.oe_logged_in(html) and f"delwish={raw}" not in html
            if self.site == SITE_OPENEROTIK:
                url = self._url(f"/ajax.php?type=delwish&pID={raw}", shop)
                data = await self._post_json(url, None)
                return isinstance(data, dict) and data.get("message") == "done"
            if catalog == "vod":
                body = f"member[downloads][del_watchlist]=true&vod_id={raw}&quiet=1&ajax_request=true"
            else:
                body = f"member[allgemein][to_wishlist_delete]=true&products_id={raw}&quiet=1&ajax_request=true"
            if self.site == SITE_XJUGGLER:
                data = await self._post_json(self._url("/", shop), body + "&fromFrontend=true")
                return isinstance(data, dict) and bool(data.get("Removed") or data.get("Success"))
            await self._post_json(self._url("/", shop), body)
            if catalog == "vod":
                return True  # no product page to check; the next scan confirms it
            html = await self._get(self._url(f"/product/{raw}/", shop))
            return not re.search(
                rf'data-wish-id="{raw}"[^>]*aria-pressed="true"|aria-pressed="true"[^>]*data-wish-id="{raw}"',
                html,
            )

    async def add_to_wishlist(self, key: str, price: float | None = None) -> bool:
        """Put one title on the wishlist of the main shop. True on success.
        xjuggler also takes a wish price: the current lowest price."""
        catalog, _, raw = key.partition("-")
        if not raw.isdigit():
            return False
        shop = self.main_shop
        async with self._lock:
            if shop not in self._logged_in:
                await self.login(shop)
            if self.site == SITE_OPENEROTIK:
                data = await self._post_json(self._url(f"/ajax.php?type=addwish&pID={raw}", shop), None)
                return isinstance(data, dict) and data.get("message") == "done"
            if catalog == CATALOG_VOD:
                body = f"member[downloads][to_watchlist]=true&vod_id={raw}&quiet=1&ajax_request=true"
            else:
                body = f"member[allgemein][to_wishlist_save]=true&products_id={raw}&quiet=1&ajax_request=true"
            if self.site == SITE_XJUGGLER:
                wish = f"€ {price:.2f}".replace(".", ",") if price else ""
                body += "&condition=0&price=" + quote_plus(wish) + "&fromFrontend=true"
                data = await self._post_json(self._url("/", shop), body)
                return isinstance(data, dict) and bool(data.get("Success"))
            await self._post_json(self._url("/", shop), body)
            if catalog == CATALOG_VOD:
                return True  # the next scan confirms it
            html = await self._get(self._url(f"/product/{raw}/", shop))
            return bool(re.search(
                rf'data-wish-id="{raw}"[^>]*aria-pressed="true"|aria-pressed="true"[^>]*data-wish-id="{raw}"',
                html,
            ))

    async def _post_json(self, url: str, body: str | None) -> Any:
        try:
            async with self.session.post(
                url,
                data=body,
                headers={
                    **HEADERS,
                    "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                    "X-Requested-With": "XMLHttpRequest",
                    "Accept": "application/json, text/javascript, */*; q=0.01",
                },
                timeout=aiohttp.ClientTimeout(total=60),
            ) as resp:
                if resp.status >= 400:
                    raise SiteError(f"{url}: HTTP {resp.status}")
                raw = await resp.read()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise SiteError(f"{url}: {err}") from err
        try:
            return json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError:
            return raw.decode("utf-8", errors="replace")

    async def image(self, url: str) -> bytes | None:
        """Download one image; None when it does not exist."""
        try:
            async with self.session.get(
                url, headers=HEADERS, timeout=aiohttp.ClientTimeout(total=60)
            ) as resp:
                if resp.status == 404:
                    return None
                if resp.status != 200:
                    raise SiteError(f"{url}: HTTP {resp.status}")
                if not resp.headers.get("Content-Type", "").startswith("image/"):
                    return None
                return await resp.read()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise SiteError(f"{url}: {err}") from err
