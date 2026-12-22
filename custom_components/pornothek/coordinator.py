"""Update logic: one coordinator per account, one shared hub for storage."""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from . import collection, parsers
from .client import AuthError, SiteClient, SiteError
from .const import (
    CATALOG_DC,
    CATALOG_OE,
    CATALOG_VOD,
    CONF_SCAN_HOURS,
    CONF_TRANSIT_DAYS,
    DEFAULT_SCAN_HOURS,
    DEFAULT_TRANSIT_DAYS,
    DETAILS_PER_CYCLE,
    DOMAIN,
    EVENT_UPDATED,
    EVENT_WISHLIST,
    IMAGE_PAUSE,
    LOCAL_EXCLUDE,
    LOCAL_ROOT,
    LOCAL_SCAN_DAYS_WATCHED,
    MIN_IMAGE_BYTES,
    REQUEST_PAUSE,
    SITE_JEEDOO,
    SITE_XJUGGLER,
    SITES,
    VOD_IMG,
)
from .dorcel import DorcelClient
from .mediawizz import MediaWizz
from .store import Store

_LOGGER = logging.getLogger(__name__)
MAX_IMAGES = 8


def _find_folder(root: Path, relative: str) -> Path | None:
    """The folder below root, whatever the case of its name was when reported."""
    here = root
    for part in relative.split("/"):
        step = here / part
        if not step.is_dir():
            try:
                step = next((e for e in here.iterdir() if e.name.casefold() == part.casefold() and e.is_dir()), None)
            except OSError:
                return None
            if step is None:
                return None
        here = step
    return here


class Hub:
    """Shared store and background downloader for all accounts."""

    def __init__(self, hass: HomeAssistant, store: Store) -> None:
        self.hass = hass
        self.store = store
        self.coordinators: dict[str, PtCoordinator] = {}
        self._task: asyncio.Task | None = None
        self._scan: asyncio.Task | None = None
        self.transit_days = DEFAULT_TRANSIT_DAYS
        self.local_root = Path(LOCAL_ROOT)
        self.mediawizz = MediaWizz(hass, self)
        self._rebuilding = asyncio.Lock()
        self._rebuild_wanted = False

    def scan_can_wait(self) -> bool:
        """True while MediaWizz reports what changes and the last full read is recent."""
        last = self.store.local_scanned
        if not self.mediawizz.online or not last:
            return False
        try:
            age = datetime.now() - datetime.fromisoformat(last)  # noqa: DTZ005 - stored as local time
        except ValueError:
            return False
        return age < timedelta(days=LOCAL_SCAN_DAYS_WATCHED)

    async def scan_collection(self) -> int | None:
        """Read the film collection; None when the share is not mounted."""
        if self._scan and not self._scan.done():
            return await asyncio.shield(self._scan)
        self._scan = self.hass.async_create_background_task(
            self._do_scan(), f"{DOMAIN}_collection"
        )
        return await asyncio.shield(self._scan)

    async def _do_scan(self) -> int | None:
        if not await self.run(self.local_root.is_dir):
            _LOGGER.debug("Collection %s not mounted, not scanned", self.local_root)
            return None
        try:
            films = await self.run(collection.scan, self.local_root, LOCAL_EXCLUDE)
        except Exception:  # noqa: BLE001 - a broken share must not take the shop data down
            _LOGGER.exception("Reading the collection failed")
            return None
        if not films and self.store.local:
            # An empty result next to a full collection before means the share
            # dropped out (an enclosure reset); keep what we had.
            _LOGGER.warning("Collection %s looks empty, keeping the last scan", self.local_root)
            return None
        await self.run(self.store.save_local, films)
        await self.rebuild()
        _LOGGER.info("Collection read: %s films", len(films))
        return len(films)

    async def reread_folders(self, folders: set[str]) -> int:
        """Read the entries again that these folders (relative paths) belong to."""
        if self._scan and not self._scan.done():
            await asyncio.shield(self._scan)
        changed = await self.run(self._reread, folders)
        if changed:
            await self.rebuild()
        return changed

    def _reread(self, folders: set[str]) -> int:
        """Bring the entries of these folders up to date: changed results, new
        films, and films that are gone. Returns how many entries changed."""
        root = self.local_root
        if not root.is_dir():
            return 0  # the share dropped out: nothing is known, so nothing is removed
        skip = {e.casefold() for e in LOCAL_EXCLUDE}
        starts: dict[str, str] = {}
        for folder in folders:
            parts = [p for p in folder.split("/") if p]
            if not parts or ".." in parts or parts[0].casefold() in skip:
                continue
            # A film in several parts is read from its own folder down.
            split = next((n for n, p in enumerate(parts) if collection.SPLIT_RE.search(p)), None)
            if split is not None:
                parts = parts[:split + 1]
            elif parts[-1].casefold() in collection.DISC_DIRS and len(parts) > 1:
                parts = parts[:-1]
            if len(parts) > 1 or split is not None:
                starts["/".join(parts).casefold()] = "/".join(parts)
        # A folder inside another one that is read anyway needs no reading of its own.
        keys = sorted(starts)
        tops = [k for n, k in enumerate(keys) if not any(k.startswith(o + "/") for o in keys[:n])]
        fresh: list[dict[str, Any]] = []
        gone: set[str] = set()
        for key in tops:
            start = _find_folder(root, starts[key])
            found = collection.scan(root, LOCAL_EXCLUDE, start) if start else []
            if not found and not root.is_dir():
                return 0
            fresh += found
            ids = {f["id"] for f in found}
            for film in self.store.local:
                path = film.get("dir", film["path"]).casefold()
                if (path == key or path.startswith(key + "/")) and film["id"] not in ids:
                    gone.add(film["id"])
        return self.store.update_local(fresh, gone)

    async def search(self, query: str) -> list[dict[str, Any]]:
        """Search all shops at once; a shop that fails is left out.
        Years are left out of the words: shops rarely carry them in titles."""
        query = " ".join(re.sub(r"\(?\b(?:19|20)\d{2}\b\)?", " ", query).split()) or query
        clients = {c.client.site: c.client for c in self.coordinators.values()}
        results = await asyncio.gather(
            *(c.search(query) for c in clients.values()), return_exceptions=True
        )
        hits: list[dict[str, Any]] = []
        for site, res in zip(clients, results, strict=True):
            if isinstance(res, BaseException):
                _LOGGER.warning("Search on %s failed: %s", site, res)
                continue
            hits += res
        return hits

    async def add_to_wishlist(self, key: str, price: float | None = None) -> bool:
        """Put a shop title on the wishlist of its shop and read that account again."""
        catalog = key.split("-", 1)[0]
        site = SITE_JEEDOO if catalog == CATALOG_VOD else next(
            (s for s, cfg in SITES.items() if cfg["catalog"] == catalog), None)
        coord = next((c for c in self.coordinators.values() if c.client.site == site), None)
        if coord is None:
            return False
        try:
            ok = await coord.client.add_to_wishlist(key, price)
        except (SiteError, AuthError) as err:
            _LOGGER.warning("Adding %s to the %s wishlist failed: %s", key, site, err)
            return False
        if ok:
            self.hass.async_create_task(coord.async_request_refresh())
        return ok

    async def cover_plan(self, fid: str, key: str) -> list[dict[str, Any]] | None:
        """Cover pictures shop title `key` offers for a collection entry, each
        with the file it would go to and whether that file exists already.
        Blocking work in the executor; None when the entry or title is unknown."""
        film = self.store.local_by_id.get(fid)
        catalog, _, raw = key.partition("-")
        client = self._client_for(catalog)
        if (film is None or client is None or not raw.isdigit() or catalog == CATALOG_VOD
                or film.get("dir", film["path"]) != film["path"]):
            return None
        pid = int(raw)
        if catalog == CATALOG_OE:
            details = await client.product(pid)
            urls = details.get("images") or []
            covers = [("Covers", urls[0])] if urls else []
        elif catalog == CATALOG_DC:
            # A stream has a front cover only.
            details = await client.product(pid)
            urls = details.get("images") or []
            covers = [("Cover 1 - Front", urls[0])] if urls else []
        else:
            img = client.img_base
            covers = [("Cover 1 - Front", f"{img}/600/{pid}.jpg"),
                      ("Cover 2 - Back", f"{img}/600/{pid}_1.jpg")]
        folder = self.local_root / film["path"]
        names = await self.run(_image_names, folder)
        title = re.sub(r'[\\/:*?"<>|]', "_", film["title"]).strip(" .")
        plan = []
        for role, url in covers:
            # An existing scan of the same side, whatever title it was named with.
            existing = next((n for n in names if n.casefold().endswith(f" - {role}.jpg".casefold())), None)
            plan.append({"role": role, "url": url, "file": existing or f"{title} - {role}.jpg",
                         "existing": existing})
        return plan

    async def fetch_covers(self, fid: str, key: str, roles: list[str] | None = None) -> list[str]:
        """Store the cover pictures of shop title `key` in the folder of a
        collection entry, named like the owner's own scans. Without `roles`
        only missing pictures are added; roles listed replace existing ones."""
        plan = await self.cover_plan(fid, key)
        if not plan:
            return []
        catalog = key.split("-", 1)[0]
        client = self._client_for(catalog)
        folder = self.local_root / self.store.local_by_id[fid]["path"]
        written = []
        for item in plan:
            if roles is None and item["existing"]:
                continue
            if roles is not None and item["role"] not in roles:
                continue
            data = await client.image(item["url"])
            if not data or len(data) < MIN_IMAGE_BYTES or (
                    catalog == CATALOG_OE and await self.run(is_placeholder, data)):
                continue
            await self.run(_write, folder / item["file"], data)
            written.append(item["file"])
        if written:
            await self.run(self.store.refresh_covers, self.local_root, fid)
            await self.rebuild()
        return written

    async def set_quality(self, fid: str, value: str | None) -> bool:
        ok = await self.run(self.store.set_override, fid, value)
        if ok:
            await self.rebuild()
        return ok

    async def run(self, func, *args):
        return await self.hass.async_add_executor_job(func, *args)

    async def rebuild(self) -> None:
        """Build the index anew. It takes seconds, so callers that arrive
        while one is waiting share that one instead of queueing up."""
        if self._rebuild_wanted:
            async with self._rebuilding:
                return
        self._rebuild_wanted = True
        async with self._rebuilding:
            self._rebuild_wanted = False  # changes from here on need another round
            days = [c.transit_days for c in self.coordinators.values()] or [DEFAULT_TRANSIT_DAYS]
            self.transit_days = max(days)
            await self.run(self.store.rebuild_index, self.transit_days)
            self.hass.bus.async_fire(EVENT_UPDATED, {"version": self.store.version})

    async def remove_from_wishlist(self, key: str, shop: str) -> bool:
        """Remove a title from one shop's wishlist and from the store."""
        coord = next((c for c in self.coordinators.values() if shop in c.client.shops), None)
        if coord is None or not coord.client.can_remove(shop):
            return False
        try:
            ok = await coord.client.remove_from_wishlist(key, shop)
        except (SiteError, AuthError) as err:
            _LOGGER.warning("Removing %s from the %s wishlist failed: %s", key, shop, err)
            return False
        if ok:
            await self.run(self.store.delete_wish, shop, key)
            await self.rebuild()
            self.hass.async_create_task(coord.async_request_refresh())
        return ok

    def _client_for(self, catalog: str) -> SiteClient | None:
        """Client that reads product pages of a catalogue; xjuggler first,
        because it delivers the richer product data."""
        if catalog == CATALOG_VOD:
            catalog, only = None, SITE_JEEDOO
        else:
            only = None
        clients = [c.client for c in self.coordinators.values()
                   if c.client.catalog == catalog or c.client.site == only]
        clients.sort(key=lambda c: c.site != SITE_XJUGGLER)
        return clients[0] if clients else None

    @callback
    def schedule_background(self) -> None:
        if self._task and not self._task.done():
            return
        self._task = self.hass.async_create_background_task(
            self._background(), f"{DOMAIN}_background"
        )

    async def _background(self) -> None:
        """Product pages first, then cover images; batches until done."""
        try:
            while True:
                did = 0
                catalogs = {c.client.catalog for c in self.coordinators.values()}
                if any(c.client.site == SITE_JEEDOO for c in self.coordinators.values()):
                    catalogs.add(CATALOG_VOD)
                for catalog in sorted(catalogs):
                    did += await self._details_batch(catalog)
                    did += await self._images_batch(catalog)
                if not did:
                    return
                await self.rebuild()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - background must never die loudly
            _LOGGER.exception("Background download stopped")

    async def _details_batch(self, catalog: str) -> int:
        client = self._client_for(catalog)
        if client is None:
            return 0
        todo = await self.run(self.store.titles_without_details, catalog, DETAILS_PER_CYCLE)
        done = 0
        for key, pid in todo:
            try:
                details = await client.product(pid)
                await self.run(self.store.save_details, key, details, client.site)
            except parsers.ParseError as err:
                # Page exists but holds no product (removed title): don't retry.
                _LOGGER.debug("Product %s not readable on %s: %s", key, client.site, err)
                await self.run(self.store.mark_details_failed, key, client.site)
            except (SiteError, AuthError) as err:
                _LOGGER.debug("Product pages paused: %s", err)
                return done
            except Exception:  # noqa: BLE001 - one odd page must not stop the rest
                _LOGGER.warning("Product page of %s could not be read", key, exc_info=True)
                await self.run(self.store.mark_details_failed, key, client.site)
            done += 1
            await asyncio.sleep(REQUEST_PAUSE)
        return done

    def _candidates(self, catalog: str, pid: int, urls: list[str] | None) -> tuple[list[list[str]], bool]:
        """Image URLs to try: known list, or probing by file name."""
        if catalog == CATALOG_VOD:
            return [[f"{VOD_IMG}/600/{pid}_{n}.jpg"] for n in range(1, MAX_IMAGES + 1)], True
        if catalog == CATALOG_OE:
            if not urls:
                return [], False
            first = urls[0]
            return [[first]] + [[first.replace("cl1.jpg", f"cl{n}.jpg")] for n in range(2, MAX_IMAGES + 1)], True
        if urls:
            return [[u] for u in urls], False
        hosts = [cfg["img"] for cfg in SITES.values() if cfg["catalog"] == catalog and cfg["img"]]
        names = [f"{pid}.jpg"] + [f"{pid}_{n}.jpg" for n in range(1, MAX_IMAGES)]
        return [[f"{h}/600/{name}" for h in hosts] for name in names], True

    async def _images_batch(self, catalog: str) -> int:
        client = self._client_for(catalog)
        if client is None:
            return 0
        todo = await self.run(self.store.titles_without_images, catalog, 50)
        done = 0
        for key, pid, urls in todo:
            count = 0
            candidates, probing = self._candidates(catalog, pid, urls)
            try:
                for options in candidates:
                    data = None
                    for url in options:
                        data = await client.image(url)
                        if data and len(data) >= MIN_IMAGE_BYTES and not (
                            catalog == CATALOG_OE and await self.run(is_placeholder, data)
                        ):
                            break
                        data = None
                    if not data:
                        if probing:  # first gap ends the list
                            break
                        continue
                    await self.run(_write, self.store.cover_path(key, count), data)
                    count += 1
                    await asyncio.sleep(IMAGE_PAUSE)
            except SiteError as err:
                _LOGGER.debug("Images of %s not loaded: %s", key, err)
                continue  # try again next cycle
            await self.run(self.store.set_image_files, key, count)
            done += 1
        return done  # 0 while the image server is down: stop, retry next cycle

    async def async_stop(self) -> None:
        self.mediawizz.async_stop()
        for task in (self._task, self._scan):
            if task:
                task.cancel()
        await self.run(self.store.close)


def is_placeholder(data: bytes) -> bool:
    """OpenErotik answers a missing scene image with a white 750x500 page
    showing its logo. Real covers and scenes are far from mostly white."""
    try:
        from io import BytesIO

        from PIL import Image

        with Image.open(BytesIO(data)) as im:
            hist = im.convert("L").resize((150, 100)).histogram()
    except Exception:  # noqa: BLE001 - not an image we can judge: keep it
        return False
    total = sum(hist)
    return total > 0 and sum(hist[230:]) / total > 0.6


def _image_names(folder) -> list[str]:
    return [p.name for p in folder.iterdir() if p.is_file() and p.suffix.casefold() in (".jpg", ".jpeg", ".png", ".webp")]


def _write(path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


class PtCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Reads wishlist and orders of one account."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, hub: Hub, client: SiteClient | DorcelClient
    ) -> None:
        hours = entry.options.get(CONF_SCAN_HOURS, DEFAULT_SCAN_HOURS)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.title}",
            update_interval=timedelta(hours=hours),
        )
        self.hub = hub
        self.client = client
        self.site = client.site
        self.account = entry.unique_id or entry.entry_id
        self.transit_days = entry.options.get(CONF_TRANSIT_DAYS, DEFAULT_TRANSIT_DAYS)

    async def _async_update_data(self) -> dict[str, Any]:
        store = self.hub.store
        try:
            wish = await self.client.wishlist()
            await asyncio.sleep(REQUEST_PAUSE)
            cart = await self.client.cart()
            await asyncio.sleep(REQUEST_PAUSE)
            known = await self.hub.run(store.known_transactions, self.site, self.account)
            orders = await self.client.orders(known)
        except AuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except (SiteError, parsers.ParseError) as err:
            raise UpdateFailed(str(err)) from err

        events = await self.hub.run(store.save_wishlist, self.site, self.account, wish)
        await self.hub.run(store.save_cart, self.site, self.account, cart)
        await self.hub.run(store.save_purchases, self.site, self.account, orders)
        await self.hub.rebuild()
        for ev in events:
            t = store.entry(ev["key"]) or {}
            self.hass.bus.async_fire(
                EVENT_WISHLIST,
                {**ev, "id": t.get("id", ev["key"]), "name": t.get("name"),
                 "label": t.get("label"), "medium": t.get("medium")},
            )
        self.hub.schedule_background()
        return await self.hub.run(store.counts, self.site, self.account, self.transit_days)
