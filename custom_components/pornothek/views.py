"""Cover images over HTTP and the WebSocket API used by the card."""

from __future__ import annotations

import logging
import threading
import time
from datetime import timedelta
from pathlib import Path
from typing import Any

import voluptuous as vol
from aiohttp import web
from homeassistant.components import websocket_api
from homeassistant.components.http import HomeAssistantView
from homeassistant.components.http.auth import async_sign_path
from homeassistant.core import HomeAssistant, callback

from . import collection
from .const import (
    COVER_URL,
    DOMAIN,
    LOCAL_COVER_URL,
    SITES,
    STATUS_WISH,
    STATUSES,
    shop_base,
)
from .mediawizz import MediaWizzError
from .store import valid_key

SIGN_FOR = timedelta(hours=24)
_LOGGER = logging.getLogger(__name__)


class CoverView(HomeAssistantView):
    """Serves stored cover images; requests carry a signed path."""

    url = COVER_URL + "/{key}/{num}"
    name = "api:pornothek:cover"
    requires_auth = True

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def get(self, request: web.Request, key: str, num: str) -> web.StreamResponse:
        hub = self.hass.data.get(DOMAIN)
        if hub is None or not valid_key(key) or not num.isdigit():
            raise web.HTTPNotFound
        path = hub.store.cover_path(key, int(num))
        if not await self.hass.async_add_executor_job(path.is_file):
            raise web.HTTPNotFound
        return web.FileResponse(
            path, headers={"Cache-Control": "private, max-age=604800", "Content-Type": "image/jpeg"}
        )


class LocalCoverView(HomeAssistantView):
    """Serves cover scans lying next to the films of the collection."""

    url = LOCAL_COVER_URL + "/{fid}/{num}"
    name = "api:pornothek:local"
    requires_auth = True

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def get(self, request: web.Request, fid: str, num: str) -> web.StreamResponse:
        hub = self.hass.data.get(DOMAIN)
        if hub is None or not valid_key(fid) or not num.isdigit():
            raise web.HTTPNotFound
        path = hub.store.local_cover(hub.local_root, fid, int(num))
        if path is None or not await self.hass.async_add_executor_job(path.is_file):
            raise web.HTTPNotFound
        page = hub.store.page_of(fid, int(num))
        if page is None:
            return web.FileResponse(path, headers={"Cache-Control": "private, max-age=86400"})
        data = await self.hass.async_add_executor_job(_page_image, path, fid, page)
        if data is None:
            raise web.HTTPNotFound
        return web.Response(body=data, content_type="image/jpeg",
                            headers={"Cache-Control": "private, max-age=604800"})


PAGE_CACHE = Path("/tmp/pornothek-seiten")  # not in backups, rebuilt after a restart


def _page_image(path: Path, fid: str, page: int) -> bytes | None:
    """Rendered page of a PDF/EPUB, cached by file size and time."""
    st = path.stat()
    cached = PAGE_CACHE / f"{fid}-{page}-{st.st_size}-{int(st.st_mtime)}.jpg"
    if cached.is_file():
        return cached.read_bytes()
    try:
        data = collection.render_page(path, page)
    except Exception:  # noqa: BLE001 - a broken file shows no picture
        _LOGGER.debug("Page %s of %s not rendered", page, path, exc_info=True)
        return None
    if data:
        PAGE_CACHE.mkdir(parents=True, exist_ok=True)
        # Whole or not at all: a second request may read while this one writes.
        tmp = cached.with_suffix(f".{threading.get_ident()}.tmp")
        tmp.write_bytes(data)
        tmp.replace(cached)
        _forget_old_pages()
    return data


_pages_cleaned = 0.0


def _forget_old_pages() -> None:
    """Once a day: pages nobody has asked for in a month."""
    global _pages_cleaned
    now = time.time()
    if now - _pages_cleaned < 86400:
        return
    _pages_cleaned = now
    for file in PAGE_CACHE.iterdir():
        try:
            if now - file.stat().st_atime > 30 * 86400 and now - file.stat().st_mtime > 30 * 86400:
                file.unlink()
        except OSError:
            continue


def _sign(hass: HomeAssistant, connection, key: str, count: int, base: str = COVER_URL) -> list[str]:
    return [
        async_sign_path(
            hass,
            f"{base}/{key}/{n}",
            SIGN_FOR,
            refresh_token_id=connection.refresh_token_id,
        )
        for n in range(count)
    ]


def _images(hass: HomeAssistant, connection, entry: dict[str, Any]) -> list[str]:
    """Shop covers; the collection's scans when the shop has none."""
    if entry.get("images"):
        return _sign(hass, connection, entry["id"], entry["images"])
    if entry.get("local_images"):
        fid, count = entry["local_images"]
        return _sign(hass, connection, fid, count, LOCAL_COVER_URL)
    return []


def _match(item: dict[str, Any], msg: dict[str, Any]) -> bool:
    status = msg.get("status") or []
    if status and not set(status) & set(item["status"]):
        return False
    avail = msg.get("availability", "all")
    if avail != "all":
        if STATUS_WISH not in item["status"]:
            return False
        if avail == "available" and not item["available"]:
            return False
        if avail == "cheaper" and not (item["available"] and item["cheaper_by"]):
            return False
        if avail == "waiting" and not item["waiting"]:
            return False
    if msg.get("duplicates") and not item.get("duplicate"):
        return False
    genre = msg.get("genre", "all")
    if genre != "all" and genre not in item.get("genres", ()):
        return False
    kinds = msg.get("kinds") or []
    if kinds and not set(kinds) & set(item.get("kinds", ())):
        return False
    cover = msg.get("cover", "all")
    if cover != "all" and (not item.get("local") or bool(item.get("local_cover")) != (cover == "with")):
        return False
    quality = msg.get("quality", "all")
    if quality != "all" and item.get("local_quality") != quality:
        return False
    site = msg.get("site", "all")
    if site != "all" and site not in item["sites"]:
        return False
    search = (msg.get("search") or "").casefold().strip()
    if search:
        hay = " ".join(
            str(item.get(k) or "") for k in ("name", "label", "actors", "director", "medium")
        ).casefold() + " " + " ".join(item.get("aliases", ())).casefold() + " " + " ".join(
            f["folder"] + " " + f["sub"] for f in item.get("local", ())).casefold()
        if not all(word in hay for word in search.split()):
            return False
    return True


SORTS = {
    "date": (lambda x: x["date"] or "", True),
    "name": (lambda x: (x["name"] or "").casefold(), False),
    "price_asc": (lambda x: (x["min_price"] is None, x["min_price"] or 0), False),
    "price_desc": (lambda x: x["min_price"] or 0, True),
    "cheaper": (lambda x: x["cheaper_by"] or 0, True),
}


@callback
def async_register_websocket(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, ws_titles)
    websocket_api.async_register_command(hass, ws_title)
    websocket_api.async_register_command(hass, ws_remove_wish)
    websocket_api.async_register_command(hass, ws_local_quality)
    websocket_api.async_register_command(hass, ws_search)
    websocket_api.async_register_command(hass, ws_fetch_covers)
    websocket_api.async_register_command(hass, ws_cover_preview)
    websocket_api.async_register_command(hass, ws_add_wish)
    websocket_api.async_register_command(hass, ws_check_film)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/titles",
        vol.Optional("status", default=[]): [vol.In(STATUSES)],
        vol.Optional("availability", default="all"): vol.In(
            ["all", "available", "cheaper", "waiting"]
        ),
        vol.Optional("site", default="all"): vol.In(["all", *SITES]),
        vol.Optional("search", default=""): str,
        vol.Optional("duplicates", default=False): bool,
        vol.Optional("genre", default="all"): str,
        vol.Optional("kinds", default=[]): [vol.In(collection.KINDS)],
        vol.Optional("cover", default="all"): vol.In(["all", "with", "without"]),
        vol.Optional("quality", default="all"): vol.In(["all", *collection.QUALITIES]),
        vol.Optional("sort", default="date"): vol.In(list(SORTS)),
        vol.Optional("offset", default=0): vol.All(int, vol.Range(min=0)),
        vol.Optional("limit", default=40): vol.All(int, vol.Range(min=1, max=200)),
    }
)
@callback
def ws_titles(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    hub = hass.data.get(DOMAIN)
    if hub is None:
        connection.send_result(msg["id"], {"version": 0, "total": 0, "items": [], "counts": {}})
        return
    index = hub.store.index
    # Counts for the filter chips, each ignoring its own filter.
    base = {**msg, "status": [], "availability": "all", "duplicates": False,
            "genre": "all", "quality": "all", "kinds": [], "cover": "all"}
    pool = [x for x in index if _match(x, base)]
    counts = {"all": len(pool), "doppelt": sum(bool(x.get("duplicate")) for x in pool)}
    for st in STATUSES:
        counts[st] = sum(st in x["status"] for x in pool)
    wish_pool = [x for x in index if _match(x, {**msg, "availability": "all"})
                 and STATUS_WISH in x["status"]]
    counts["available"] = sum(x["available"] for x in wish_pool)
    counts["cheaper"] = sum(bool(x["available"] and x["cheaper_by"]) for x in wish_pool)
    counts["waiting"] = sum(x["waiting"] for x in wish_pool)
    counts["wish_all"] = len(wish_pool)
    # Genres and ratings of the collection, for the 'Lokal' view.
    local_pool = [x for x in index if x.get("local")
                  and _match(x, {**msg, "genre": "all", "quality": "all", "kinds": [], "cover": "all"})]
    kind_pool = [x for x in local_pool if _match(x, {**msg, "quality": "all", "kinds": []})]
    cover_pool = [x for x in local_pool if _match(x, {**msg, "cover": "all"})]
    counts["cover"] = {"all": len(cover_pool), "with": sum(bool(x.get("local_cover")) for x in cover_pool)}
    counts["cover"]["without"] = counts["cover"]["all"] - counts["cover"]["with"]
    counts["kinds"] = {k: sum(k in x["kinds"] for x in kind_pool) for k in collection.KINDS}
    local_pool = [x for x in local_pool if _match(x, {**msg, "genre": "all", "quality": "all"})]
    genres: dict[str, int] = {}
    for x in local_pool:
        for g in x["genres"]:
            genres[g] = genres.get(g, 0) + 1
    counts["genres"] = dict(sorted(genres.items(), key=lambda kv: kv[0].casefold()))
    q_pool = [x for x in local_pool if _match(x, {**msg, "quality": "all"})]
    counts["quality"] = {q: sum(x["local_quality"] == q for x in q_pool) for q in collection.QUALITIES}
    counts["quality"]["all"] = len(q_pool)

    hits = [x for x in index if _match(x, msg)]
    key, reverse = SORTS[msg["sort"]]
    hits.sort(key=key, reverse=reverse)
    page = hits[msg["offset"] : msg["offset"] + msg["limit"]]
    items = [
        {**x, "image_urls": _images(hass, connection, x),
         "local": [_lean(f) for f in x.get("local", ())],
         "removable": [list(r) for r in x["wish_rows"] if _can_remove(hub, r[0])]}
        for x in page
    ]
    connection.send_result(
        msg["id"],
        {"version": hub.store.version, "total": len(hits), "items": items, "counts": counts,
         "local_scanned": hub.store.local_scanned},
    )


def _lean(f: dict[str, Any]) -> dict[str, Any]:
    """Collection entry for the list: without the per-file details."""
    out = {k: v for k, v in f.items() if k != "videos"}
    out["video_count"] = len(f.get("videos", ()))
    return out


def _can_remove(hub, shop: str) -> bool:
    return any(c.client.can_remove(shop) for c in hub.coordinators.values())


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/remove_wish",
        vol.Required("title_key"): str,
        vol.Required("shop"): str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_remove_wish(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    hub = hass.data.get(DOMAIN)
    if hub is None or not valid_key(msg["title_key"]):
        connection.send_error(msg["id"], "not_found", "Titel nicht gefunden")
        return
    ok = await hub.remove_from_wishlist(msg["title_key"], msg["shop"])
    if not ok:
        connection.send_error(msg["id"], "failed", "Der Shop hat das Entfernen nicht bestätigt")
        return
    connection.send_result(msg["id"], {"removed": True})


def _abs(shop: str | None, link: str | None) -> str | None:
    if not link:
        return None
    if link.startswith("http"):
        return link
    try:
        return shop_base(shop).rstrip("/") + link if shop else None
    except KeyError:
        return None


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/title", vol.Required("title_key"): str}
)
@websocket_api.async_response
async def ws_title(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    hub = hass.data.get(DOMAIN)
    key = msg["title_key"]
    detail = (
        await hass.async_add_executor_job(hub.store.title_detail, key)
        if hub and valid_key(key) else None
    )
    entry = hub.store.entry(key) if hub and valid_key(key) else None
    if detail is None and entry and entry.get("local"):
        # A film of the collection without shop title.
        detail = {"name": entry["name"], "label": entry["label"], "keys": entry["keys"],
                  "titles": {}, "wishlist": [], "cart": [], "purchases": []}
    if detail is None:
        connection.send_error(msg["id"], "not_found", "Titel nicht gefunden")
        return
    links: dict[str, str] = {}
    for row in detail["wishlist"] + detail["cart"] + detail["purchases"]:
        url = _abs(row.get("shop"), row.get("link"))
        if url and row.get("shop") and row["shop"] not in links:
            links[row["shop"]] = url
    for t in detail["titles"].values():
        if t["pid"] is None or t["catalog"] == "dc":  # Dorcel: only the lists know the address
            continue
        for cfg in SITES.values():
            if cfg["catalog"] != t["catalog"]:
                continue
            for shop, base in cfg["shops"].items():
                path = (f"/product_info.php?products_id={t['pid']}" if t["catalog"] == "oe"
                        else f"/product/{t['pid']}/")
                links.setdefault(shop, base + path)
    for row in detail["purchases"]:
        row["invoice_url"] = _abs(row.get("shop"), row.get("invoice_url"))
    for row in detail["wishlist"]:
        row["removable"] = _can_remove(hub, row["shop"])
    detail["links"] = links
    detail["id"] = entry["id"] if entry else key
    detail["status"] = entry["status"] if entry else []
    detail["local"] = entry.get("local", []) if entry else []
    detail["local_quality"] = entry.get("local_quality") if entry else None
    detail["image_urls"] = _images(hass, connection, entry) if entry else []
    # Cover scans of the collection follow the shop's images.
    if entry and entry.get("images"):
        for f in detail["local"]:
            film = hub.store.local_by_id.get(f["id"])
            if film and film["covers"]:
                detail["image_urls"] += _sign(hass, connection, f["id"], len(film["covers"]), LOCAL_COVER_URL)
                break

    connection.send_result(msg["id"], detail)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/local_quality",
        vol.Required("film"): str,
        vol.Required("value"): vol.In(["auto", collection.GOOD, collection.WEAK]),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_local_quality(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Owner's verdict on a film of the collection; 'auto' returns to the rating."""
    hub = hass.data.get(DOMAIN)
    value = None if msg["value"] == "auto" else msg["value"]
    if hub is None or not valid_key(msg["film"]) or not await hub.set_quality(msg["film"], value):
        connection.send_error(msg["id"], "not_found", "Film nicht gefunden")
        return
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/search", vol.Required("query"): vol.All(str, vol.Length(min=2, max=200))}
)
@websocket_api.async_response
async def ws_search(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Search the shops, e.g. for a better copy or for covers of a local film."""
    hub = hass.data.get(DOMAIN)
    if hub is None:
        connection.send_result(msg["id"], {"hits": []})
        return
    hits = await hub.search(msg["query"])
    for h in hits:
        entry = hub.store.entry(h["key"])
        h["status"] = [s for s in entry["status"] if s != "lokal"] if entry else []
        h["local_quality"] = entry.get("local_quality") if entry else None
        h["can_cover"] = bool(h.pop("covers"))
    connection.send_result(msg["id"], {"hits": hits})


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/cover_preview", vol.Required("film"): str, vol.Required("key"): str}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_cover_preview(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """What 'take the covers' would do: shop picture next to the scan it replaces."""
    hub = hass.data.get(DOMAIN)
    plan = (await hub.cover_plan(msg["film"], msg["key"])
            if hub and valid_key(msg["film"]) and valid_key(msg["key"]) else None)
    if plan is None:
        connection.send_error(msg["id"], "not_found", "Film oder Titel nicht gefunden")
        return
    covers = hub.store.local_by_id[msg["film"]]["covers"]
    for item in plan:
        n = covers.index(item["existing"]) if item["existing"] in covers else None
        item["existing_url"] = (
            _sign(hass, connection, msg["film"], n + 1, LOCAL_COVER_URL)[n] if n is not None else None
        )
    connection.send_result(msg["id"], {"covers": plan})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/fetch_covers",
        vol.Required("film"): str,
        vol.Required("key"): str,
        vol.Optional("roles"): [str],
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_fetch_covers(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Save the covers of a shop title into the folder of a local film."""
    hub = hass.data.get(DOMAIN)
    if hub is None or not valid_key(msg["film"]) or not valid_key(msg["key"]):
        connection.send_error(msg["id"], "not_found", "Film nicht gefunden")
        return
    try:
        written = await hub.fetch_covers(msg["film"], msg["key"], msg.get("roles"))
    except OSError as err:
        connection.send_error(msg["id"], "write_failed", f"Speichern im Filmordner fehlgeschlagen: {err}")
        return
    connection.send_result(msg["id"], {"written": written})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/add_wish",
        vol.Required("key"): str,
        vol.Optional("price"): vol.Any(None, vol.Coerce(float)),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_add_wish(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Put a search hit on the wishlist of its shop."""
    hub = hass.data.get(DOMAIN)
    if hub is None or not valid_key(msg["key"]):
        connection.send_error(msg["id"], "not_found", "Titel nicht gefunden")
        return
    if not await hub.add_to_wishlist(msg["key"], msg.get("price")):
        connection.send_error(msg["id"], "failed", "Der Shop hat das Merken nicht bestätigt")
        return
    connection.send_result(msg["id"], {"added": True})


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/check_film", vol.Required("film"): str}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_check_film(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Have MediaWizz check the videos of a local film next."""
    hub = hass.data.get(DOMAIN)
    film = hub.store.local_by_id.get(msg["film"]) if hub else None
    if film is None or not film.get("videos"):
        connection.send_error(msg["id"], "not_found", "Film nicht gefunden")
        return
    try:
        files = await hub.mediawizz.check(film["path"])
    except MediaWizzError as err:
        connection.send_error(msg["id"], "failed", str(err))
        return
    connection.send_result(msg["id"], {"files": files})
