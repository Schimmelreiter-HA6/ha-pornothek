"""Dorcel Vision (www.dorcelvision.com): bought films, favourites, search.

Dorcel Vision sells streams and downloads, no discs. The login page sits
behind Cloudflare, so the integration does not log in with a password: it
takes the cookies of a browser session. The site's own session runs out
quickly, but the "stay logged in" cookie of the account server
(www.account-dorcel.com, cookie `rm`) lasts a year and renews it without
any form: a call of the single sign-on address hands back a fresh session.

Titles are keyed 'dc-<movie id>'. The site answers in German; the English
and French titles of each film are read too, because the collection often
names a film by its original title.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from http.cookies import SimpleCookie
from typing import Any
from urllib.parse import quote, urljoin

import aiohttp
from bs4 import BeautifulSoup
from yarl import URL

from . import parsers
from .client import HEADERS, AuthError, SiteError, norm, title_key
from .const import CATALOG_DC, SITE_DORCEL, SITES

_LOGGER = logging.getLogger(__name__)

BASE = "https://www.dorcelvision.com"
ACCOUNT = "https://www.account-dorcel.com"
LANG = "de"
SSO = (ACCOUNT + "/login?s=dorcelvision&lang=de&tp=dark&url="
       + quote(f"{BASE}/{LANG}/account/", safe=""))
DOWNLOADS = "/de/account/download/endlessAjax?page={page}"
FAVOURITES = "/de/account/fmovies"
SEARCH = "/de/search/contentsAjax?query={query}"
RATING = "/de/ratingAjax"
# Largest cover the site serves; list pages use smaller ones of the same file.
COVER = BASE + "/images/coverxs1200/{file}"
MAX_PAGES = 50
# The site shuts out an address that asks too often (connections refused for
# a while), so every request waits this long after the one before.
PAUSE = 4.0
MAX_REDIRECTS = 8
_MOVIE = re.compile(r"^/(?:de|en|fr)/(?:filme|movies|films)/([^/]+)/([^/#?]+)")


def parse_cookies(text: str) -> list[dict[str, str]]:
    """Cookies from a browser export: a JSON list (one or several files
    pasted one after the other) or a 'name=value; …' header for the account
    server. Only what is needed to stay logged in is kept."""
    text = (text or "").strip()
    out: list[dict[str, str]] = []
    if text.startswith("["):
        # Two exports pasted together: "[...]\n[...]".
        for chunk in re.split(r"\]\s*\[", text):
            chunk = chunk.strip()
            if not chunk.startswith("["):
                chunk = "[" + chunk
            if not chunk.endswith("]"):
                chunk += "]"
            try:
                rows = json.loads(chunk)
            except ValueError:
                continue
            for c in rows:
                if isinstance(c, dict) and c.get("name") and c.get("value") is not None:
                    out.append({"name": str(c["name"]), "value": str(c["value"]),
                                "domain": str(c.get("domain") or ""), "path": str(c.get("path") or "/")})
    else:
        for part in text.split(";"):
            name, _, value = part.strip().partition("=")
            if name and value:
                out.append({"name": name, "value": value, "domain": "www.account-dorcel.com", "path": "/"})
    return out


def has_login_cookie(cookies: list[dict[str, str]]) -> bool:
    return any(c["name"] == "rm" and "account-dorcel" in c["domain"] for c in cookies)


def account_id(cookies: list[dict[str, str]]) -> str | None:
    """The account server's user cookie, to tell accounts apart."""
    return next((c["value"] for c in cookies if c["name"] == "u" and "account-dorcel" in c["domain"]), None)


def _bare(url: str) -> str:
    """Address for messages: without query, which may hold a sign-on token."""
    return url.split("?", 1)[0]


def _soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "html.parser")


def _path(href: str | None) -> str | None:
    if not href:
        return None
    m = _MOVIE.match(re.sub(r"^https?://[^/]+", "", href))
    return m.group(0) if m else None


def parse_tiles(html: str) -> list[dict[str, Any]]:
    """Film tiles of list pages (downloads, favourites, search)."""
    soup = _soup(html)
    out: dict[int, dict[str, Any]] = {}
    for a in soup.select("a[data-id]"):
        path = _path(a.get("href"))
        raw = a.get("data-id") or ""
        if not path or not raw.isdigit():
            continue
        pid = int(raw)
        if pid in out:
            continue
        img = a.find("img")
        src = (img.get("data-src") or img.get("src") or "") if img else ""
        file = src.rsplit("/", 1)[-1] if "/images/" in src else None
        if file and re.fullmatch(r"0?\d\.jpg", file):  # lazy-load placeholder
            file = None
        studio = _MOVIE.match(path).group(1)
        out[pid] = {
            "id": pid,
            "name": (img.get("alt") if img else None) or a.get_text(" ", strip=True) or None,
            "link": path,
            "studio_slug": studio,
            "cover_file": file,
        }
    return list(out.values())


def parse_movie(html: str) -> dict[str, Any]:
    """Product page of one film."""
    soup = _soup(html)
    data: dict[str, Any] = {}
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            ld = json.loads(tag.string or "")
        except ValueError:
            continue
        if isinstance(ld, dict) and ld.get("@type") == "Movie":
            data = ld
            break
    h1 = soup.find("h1")
    name = data.get("name") or (h1.get_text(" ", strip=True) if h1 else None)
    if not name:
        raise parsers.ParseError("no film on page")
    infos: dict[str, str] = {}
    box = soup.select_one(".row.informations")
    if box:
        text = box.get_text("\n", strip=True)
        for label, key in (("Studio", "studio"), ("Produktionsjahr", "year"),
                           ("Dauer", "duration"), ("Regie", "director")):
            m = re.search(rf"{label}\s*:\s*\n?([^\n]+)", text)
            if m:
                infos[key] = m.group(1).strip()
    covers = []
    for img in soup.select("img"):
        src = img.get("data-src") or img.get("src") or ""
        m = re.search(r"/images/coverxs1200/([^/?#]+)$", src)
        if m and m.group(1) not in covers:
            covers.append(m.group(1))
    alternates = {
        link.get("hreflang"): link.get("href")
        for link in soup.select("link[rel=alternate][hreflang]")
        if link.get("hreflang") in ("en", "fr") and _path(link.get("href"))
    }
    actors = data.get("actors") or []
    directors = data.get("directors") or ([infos["director"]] if infos.get("director") else [])
    runtime = data.get("duration") or re.sub(r"\D", "", infos.get("duration", "")) or None
    price = (data.get("offers") or {}).get("price") if isinstance(data.get("offers"), dict) else None
    return {
        "name": name.strip(),
        "label": infos.get("studio"),
        "medium": "VOD",
        "actors": ", ".join(actors) if actors else None,
        "director": ", ".join(directors) if directors else None,
        "text": (data.get("description") or "").strip() or None,
        "runtime": f"{runtime} min" if runtime else None,
        "release": str(data.get("datecreated") or infos.get("year") or "") or None,
        "images": [COVER.format(file=f) for f in covers[:1]],
        "alternates": alternates,
        "price": float(price) if price else None,
    }


def slug_title(url: str) -> str | None:
    """Title in another language, read from its address
    ('/fr/films/club-libertin/club-libertin-vol-45' -> 'club libertin vol 45').
    Good enough to match folder names, and costs no request."""
    path = _path(url)
    if not path:
        return None
    return _MOVIE.match(path).group(2).replace("-", " ").strip() or None


class DorcelClient:
    """Same duties as client.SiteClient, for Dorcel Vision."""

    def __init__(self, session: aiohttp.ClientSession, cookies: list[dict[str, str]]) -> None:
        self.session = session
        self.site = SITE_DORCEL
        cfg = SITES[SITE_DORCEL]
        self.catalog = CATALOG_DC
        self.shops: dict[str, str] = cfg["shops"]
        self.main_shop = next(iter(self.shops))
        self.base = BASE
        self.img_base = None
        self._lock = asyncio.Lock()
        self._gate = asyncio.Lock()
        self._last = 0.0
        self._logged_in = False
        self._paths: dict[int, str] = {}
        self._files: dict[int, str] = {}
        self._load_cookies(cookies)

    def _load_cookies(self, cookies: list[dict[str, str]]) -> None:
        for c in cookies:
            host = c["domain"].lstrip(".") or "www.account-dorcel.com"
            jar = SimpleCookie()
            jar[c["name"]] = c["value"]
            jar[c["name"]]["domain"] = c["domain"] or host
            jar[c["name"]]["path"] = c.get("path") or "/"
            self.session.cookie_jar.update_cookies(jar, URL(f"https://{host}/"))

    # ------------------------------------------------------------------ http
    async def _wait(self) -> None:
        async with self._gate:
            loop = asyncio.get_running_loop()
            delay = self._last + PAUSE - loop.time()
            if delay > 0:
                await asyncio.sleep(delay)
            self._last = loop.time()

    async def _request(self, url: str, *, xhr: bool = False, data: str | None = None) -> tuple[int, str]:
        """One request; redirects are followed here, with their addresses
        taken as sent: the sign-on token must not be re-encoded."""
        headers = dict(HEADERS)
        if xhr:
            headers["X-Requested-With"] = "XMLHttpRequest"
        if data is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded; charset=UTF-8"
        method = "POST" if data is not None else "GET"
        for attempt in (1, 2):
            try:
                return await self._follow(url, method, data, headers)
            except SiteError:
                if attempt == 2:
                    raise
                # One slow answer (as right after a restart) is no reason to give up.
                await asyncio.sleep(PAUSE * 3)
        raise SiteError("unreachable")

    async def _follow(self, url: str, method: str, data: str | None, headers: dict[str, str]) -> tuple[int, str]:
        try:
            for _ in range(MAX_REDIRECTS):
                await self._wait()
                async with self.session.request(
                    method, URL(url, encoded=True), data=data, headers=headers,
                    allow_redirects=False, timeout=aiohttp.ClientTimeout(total=60),
                ) as resp:
                    location = resp.headers.get("Location")
                    if resp.status in (301, 302, 303, 307, 308) and location:
                        url = urljoin(str(resp.url), location).split("#", 1)[0]
                        if resp.status in (301, 302, 303):
                            method, data = "GET", None
                        continue
                    text = await resp.text(errors="replace")
                    if resp.status >= 500:
                        raise SiteError(f"{_bare(url)}: HTTP {resp.status}")
                    return resp.status, text
        except (aiohttp.ClientError, TimeoutError) as err:
            raise SiteError(f"{_bare(url)}: {type(err).__name__} {err}".rstrip()) from err
        raise SiteError(f"{_bare(url)}: too many redirects")

    async def login(self, shop: str | None = None) -> None:
        """Fetch a fresh session through the account server."""
        status, _ = await self._request(SSO)
        if status >= 400:
            raise SiteError(f"account server: HTTP {status}")
        status, html = await self._request(BASE + DOWNLOADS.format(page=1), xhr=True)
        if status in (401, 403):
            raise AuthError("Dorcel Vision did not accept the stored cookies")
        if status >= 400:
            raise SiteError(f"Dorcel Vision: HTTP {status}")
        self._logged_in = True

    async def _get(self, path: str, *, xhr: bool = False, account: bool = False) -> str:
        """Page of the site; pages of the account log in again once."""
        url = urljoin(BASE, path)
        for attempt in (1, 2):
            if account and not self._logged_in:
                await self.login()
            status, html = await self._request(url, xhr=xhr)
            if status in (401, 403) and account and attempt == 1:
                self._logged_in = False
                continue
            if status in (401, 403):
                raise AuthError(f"{path}: HTTP {status}")
            if status == 404:
                raise parsers.ParseError(f"{path}: not found")
            if status >= 400:
                raise SiteError(f"{path}: HTTP {status}")
            return html
        raise AuthError("session lost after login")

    def _remember(self, rows: list[dict[str, Any]]) -> None:
        for r in rows:
            self._paths[r["id"]] = r["link"]
            if r.get("cover_file"):
                self._files[r["id"]] = r["cover_file"]

    # ------------------------------------------------------------------ data
    async def wishlist(self) -> list[dict[str, Any]]:
        """The account's favourites."""
        async with self._lock:
            rows = parse_tiles(await self._get(FAVOURITES, account=True))
        self._remember(rows)
        return [{
            "id": r["id"], "key": title_key(self.catalog, r["id"]), "shop": self.main_shop,
            "name": r["name"], "medium": "VOD", "link": r["link"], "available": True,
        } for r in rows]

    async def cart(self) -> list[dict[str, Any]]:
        return []  # films are bought one by one, there is no cart

    async def orders(self, known: dict[str, str] | None = None) -> list[dict[str, Any]]:
        """Bought films, as the download page lists them. The site tells no
        order date or price; the films count as bought, not as on their way."""
        rows: dict[int, dict[str, Any]] = {}
        async with self._lock:
            for page in range(1, MAX_PAGES + 1):
                tiles = parse_tiles(await self._get(DOWNLOADS.format(page=page), xhr=True, account=True))
                new = [t for t in tiles if t["id"] not in rows]
                for t in new:
                    rows[t["id"]] = t
                if not new:
                    break
        self._remember(list(rows.values()))
        return [{
            "transaction": f"dc-{r['id']}", "key": title_key(self.catalog, r["id"]),
            "shop": self.main_shop, "name": r["name"], "medium": "VOD", "link": r["link"],
            "qty": 1, "shipped": True, "status": "Zum Herunterladen",
        } for r in rows.values()]

    async def product(self, pid: int) -> dict[str, Any]:
        path = self._paths.get(pid)
        if not path:
            # Only lists know a film's address; they are read on every scan.
            raise SiteError(f"address of film {pid} not known yet")
        async with self._lock:
            details = parse_movie(await self._get(path))
        own = norm(details["name"])
        names: list[str] = []
        for lang in ("en", "fr"):
            other = slug_title(details["alternates"].get(lang) or "")
            if other and norm(other) != own and norm(other) not in {norm(n) for n in names}:
                names.append(other)
        details["aliases"] = names
        if not details["images"] and pid in self._files:
            details["images"] = [COVER.format(file=self._files[pid])]
        details.pop("alternates", None)
        return details

    # -------------------------------------------------------------- search
    async def search(self, query: str) -> list[dict[str, Any]]:
        query = re.sub(r"\b0+(\d)", r"\1", " ".join(query.split()))
        if len(query) < 2:
            return []
        async with self._lock:
            html = await self._get(SEARCH.format(query=quote(query)), xhr=True)
        rows = [r for r in parse_tiles(html)]
        self._remember(rows)
        out = []
        for r in rows:
            image = COVER.format(file=r["cover_file"]) if r.get("cover_file") else None
            out.append({
                "key": title_key(self.catalog, r["id"]),
                "site": self.site,
                "shop": self.main_shop,
                "name": r["name"],
                "label": None,
                "actors": None,
                "price": None,
                "url": BASE + r["link"],
                "image": image,
                "covers": [("Cover 1 - Front", image)] if image else [],
            })
        return out

    # ------------------------------------------------------------- actions
    def can_remove(self, shop: str) -> bool:
        return shop in self.shops

    async def _favourites(self) -> set[int]:
        return {r["id"] for r in parse_tiles(await self._get(FAVOURITES, account=True))}

    async def _toggle_favourite(self, pid: int, want: bool) -> bool:
        """The site has one switch for both ways: look first, then switch."""
        async with self._lock:
            if (pid in await self._favourites()) == want:
                return True
            if not self._logged_in:
                await self.login()
            status, _ = await self._request(
                BASE + RATING, xhr=True, data=f"model=movie&entry={pid}&type=favorite")
            if status >= 400:
                raise SiteError(f"favourites: HTTP {status}")
            return (pid in await self._favourites()) == want

    async def remove_from_wishlist(self, key: str, shop: str) -> bool:
        catalog, _, raw = key.partition("-")
        if catalog != self.catalog or not raw.isdigit():
            return False
        return await self._toggle_favourite(int(raw), False)

    async def add_to_wishlist(self, key: str, price: float | None = None) -> bool:
        catalog, _, raw = key.partition("-")
        if catalog != self.catalog or not raw.isdigit():
            return False
        return await self._toggle_favourite(int(raw), True)

    async def image(self, url: str) -> bytes | None:
        await self._wait()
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
