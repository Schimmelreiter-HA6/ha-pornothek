"""Cover images over HTTP and the WebSocket API used by the card."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import voluptuous as vol
from aiohttp import web
from homeassistant.components import websocket_api
from homeassistant.components.http import HomeAssistantView
from homeassistant.components.http.auth import async_sign_path
from homeassistant.core import HomeAssistant, callback

from .const import (
    COVER_URL,
    DOMAIN,
    SITES,
    STATUS_WISH,
    STATUSES,
    shop_base,
)
from .store import valid_key

SIGN_FOR = timedelta(hours=24)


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


def _sign(hass: HomeAssistant, connection, key: str, count: int) -> list[str]:
    return [
        async_sign_path(
            hass,
            f"{COVER_URL}/{key}/{n}",
            SIGN_FOR,
            refresh_token_id=connection.refresh_token_id,
        )
        for n in range(count)
    ]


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
    site = msg.get("site", "all")
    if site != "all" and site not in item["sites"]:
        return False
    search = (msg.get("search") or "").casefold().strip()
    if search:
        hay = " ".join(
            str(item.get(k) or "") for k in ("name", "label", "actors", "director", "medium")
        ).casefold()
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
    base = {**msg, "status": [], "availability": "all", "duplicates": False}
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

    hits = [x for x in index if _match(x, msg)]
    key, reverse = SORTS[msg["sort"]]
    hits.sort(key=key, reverse=reverse)
    page = hits[msg["offset"] : msg["offset"] + msg["limit"]]
    items = [
        {**x, "image_urls": _sign(hass, connection, x["id"], x["images"]),
         "removable": [list(r) for r in x["wish_rows"] if _can_remove(hub, r[0])]}
        for x in page
    ]
    connection.send_result(
        msg["id"],
        {"version": hub.store.version, "total": len(hits), "items": items, "counts": counts},
    )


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
    if detail is None:
        connection.send_error(msg["id"], "not_found", "Titel nicht gefunden")
        return
    links: dict[str, str] = {}
    for row in detail["wishlist"] + detail["cart"] + detail["purchases"]:
        url = _abs(row.get("shop"), row.get("link"))
        if url and row.get("shop") and row["shop"] not in links:
            links[row["shop"]] = url
    for t in detail["titles"].values():
        if t["pid"] is None:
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
    entry = hub.store.entry(key)
    detail["id"] = entry["id"] if entry else key
    detail["status"] = entry["status"] if entry else []
    lead = entry["id"] if entry else key
    detail["image_urls"] = _sign(hass, connection, lead, entry["images"] if entry else 0)
    connection.send_result(msg["id"], detail)
