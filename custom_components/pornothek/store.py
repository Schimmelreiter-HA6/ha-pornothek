"""SQLite storage shared by all accounts, plus an in-memory index for the card.

Titles are keyed '<catalog>-<product id>' (xjuggler and jeedoo share the
catalogue 'xj', OpenErotik is 'oe'). Titles of different catalogues are
shown as one card when title and main label match.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
from collections.abc import Iterable
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from . import collection
from .client import norm, norm_label
from .const import STATUS_BOUGHT, STATUS_CART, STATUS_LOCAL, STATUS_ORDERED, STATUS_WISH

SCHEMA = """
CREATE TABLE IF NOT EXISTS titles (
    key TEXT PRIMARY KEY,
    catalog TEXT, pid INTEGER,
    name TEXT, label TEXT, medium TEXT, actors TEXT, director TEXT,
    text TEXT, runtime TEXT, release TEXT, ean TEXT, language TEXT,
    country TEXT, genre TEXT,
    images TEXT,              -- JSON list of source URLs (largest size)
    image_files INTEGER,      -- number of images stored locally, NULL = not yet
    details_at TEXT,          -- when the product page was read
    details_site TEXT,
    first_seen TEXT,
    aliases TEXT              -- JSON list of the title in other languages
);
CREATE TABLE IF NOT EXISTS wishlist (
    site TEXT, account TEXT, shop TEXT, title_key TEXT,
    link TEXT, added TEXT, wish_price REAL, price_new REAL, price_used REAL,
    min_price REAL, available INTEGER, cheaper_by REAL, sale INTEGER,
    ordered_on TEXT, first_price REAL, seen_at TEXT,
    PRIMARY KEY (site, account, shop, title_key)
);
CREATE TABLE IF NOT EXISTS cart (
    site TEXT, account TEXT, shop TEXT, title_key TEXT,
    link TEXT, price REAL, qty INTEGER, seen_at TEXT,
    PRIMARY KEY (site, account, shop, title_key)
);
CREATE TABLE IF NOT EXISTS purchases (
    site TEXT, account TEXT, shop TEXT, transaction_id TEXT,
    order_no TEXT, order_date TEXT, order_total REAL, invoice_url TEXT,
    title_key TEXT, link TEXT, medium TEXT, condition TEXT, price REAL, qty INTEGER,
    seller TEXT, status TEXT, shipped INTEGER, shipped_on TEXT, carrier TEXT,
    tracking TEXT, tracking_url TEXT, cancelled INTEGER, seen_at TEXT,
    PRIMARY KEY (site, transaction_id)
);
CREATE INDEX IF NOT EXISTS purchases_title ON purchases(title_key);
CREATE INDEX IF NOT EXISTS wishlist_title ON wishlist(title_key);
CREATE INDEX IF NOT EXISTS cart_title ON cart(title_key);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS local_films (id TEXT PRIMARY KEY, data TEXT);
CREATE TABLE IF NOT EXISTS local_override (id TEXT PRIMARY KEY, signature TEXT, value TEXT);
"""

TITLE_FIELDS = (
    "name", "label", "medium", "actors", "director", "text", "runtime",
    "release", "ean", "language", "country", "genre",
)
_KEY_RE = re.compile(r"^[a-z]+-x?[0-9a-f]+$")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def valid_key(key: str) -> bool:
    return bool(_KEY_RE.match(key or ""))


class Store:
    """Thread-safe SQLite access. All methods are blocking (run in executor)."""

    def __init__(self, base: Path) -> None:
        self.base = base
        self.covers = base / "covers"
        self.covers.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(base / "pornothek.db", check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(SCHEMA)
        self._migrate()
        self._lock = threading.RLock()
        self._index_lock = threading.Lock()
        self.index: list[dict[str, Any]] = []
        self._by_key: dict[str, dict[str, Any]] = {}
        self.version = 0
        self.local: list[dict[str, Any]] = [
            json.loads(r[0]) for r in self._db.execute("SELECT data FROM local_films")
        ]
        self.local_by_id: dict[str, dict[str, Any]] = {f["id"]: f for f in self.local}
        self._rated: list[tuple[dict[str, Any], dict[str, Any], set[str]]] | None = None
        self.local_scanned: str | None = self._meta("local_scanned")

    def _migrate(self) -> None:
        """Schema 2: jeedoo titles move from catalogue 'xj' to 'jd'.

        Up to 0.2.x jeedoo rows used xjuggler's keys, but newer product ids
        differ between the sites. Rows are re-keyed; titles get rebuilt from
        the next scan and their product pages and covers are fetched again.
        """
        cols = {r[1] for r in self._db.execute("PRAGMA table_info(titles)")}
        if "aliases" not in cols:
            with self._db:
                self._db.execute("ALTER TABLE titles ADD COLUMN aliases TEXT")
        row = self._db.execute("SELECT value FROM meta WHERE key='schema'").fetchone()
        version = int(row[0]) if row else 1
        if version >= 2:
            return
        with self._db:
            for table in ("wishlist", "cart", "purchases"):
                self._db.execute(
                    f"UPDATE {table} SET title_key='jd-' || substr(title_key, 4)"
                    " WHERE site='jeedoo' AND title_key LIKE 'xj-%'"
                )
            used = {r[0] for t in ("wishlist", "cart", "purchases")
                    for r in self._db.execute(f"SELECT DISTINCT title_key FROM {t}")}
            orphans = [r[0] for r in self._db.execute("SELECT key FROM titles WHERE catalog='xj'")
                       if r[0] not in used]
            for key in orphans:
                self._db.execute("DELETE FROM titles WHERE key=?", (key,))
                folder = self.covers / key
                if folder.is_dir():
                    for f in folder.glob("*"):
                        f.unlink()
                    folder.rmdir()
            self._db.execute("INSERT OR REPLACE INTO meta VALUES ('schema', '2')")

    def _meta(self, key: str) -> str | None:
        row = self._db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    # ------------------------------------------------------------ collection
    def save_local(self, films: list[dict[str, Any]]) -> None:
        with self._lock, self._db:
            self._db.execute("DELETE FROM local_films")
            self._db.executemany(
                "INSERT OR REPLACE INTO local_films VALUES (?, ?)",
                [(f["id"], json.dumps(f, ensure_ascii=False)) for f in films],
            )
            self.local_scanned = _now()
            self._db.execute("INSERT OR REPLACE INTO meta VALUES ('local_scanned', ?)",
                             (self.local_scanned,))
            self.local = films
            self.local_by_id = {f["id"]: f for f in films}
            self._rated = None

    def update_local(self, films: list[dict[str, Any]], gone: Iterable[str] = ()) -> int:
        """Put single entries in place of their old state, add new ones and
        remove those in `gone`. Returns how many entries changed."""
        films = json.loads(json.dumps(films))  # as they come back from the database
        with self._lock:
            new = {f["id"]: f for f in films if self.local_by_id.get(f["id"]) != f}
            away = {fid for fid in gone if fid in self.local_by_id and fid not in new}
            if not new and not away:
                return 0
            with self._db:
                self._db.executemany(
                    "INSERT OR REPLACE INTO local_films VALUES (?, ?)",
                    [(fid, json.dumps(f, ensure_ascii=False)) for fid, f in new.items()],
                )
                self._db.executemany("DELETE FROM local_films WHERE id=?", [(fid,) for fid in away])
            added = [f for fid, f in new.items() if fid not in self.local_by_id]
            self.local = [new.get(f["id"], f) for f in self.local if f["id"] not in away] + added
            self.local_by_id = {f["id"]: f for f in self.local}
            self._rated = None
            return len(new) + len(away)

    def set_override(self, fid: str, value: str | None) -> bool:
        film = self.local_by_id.get(fid)
        if film is None:
            return False
        with self._lock, self._db:
            if value in (collection.GOOD, collection.WEAK):
                self._db.execute("INSERT OR REPLACE INTO local_override VALUES (?,?,?)",
                                 (fid, collection.signature(film), value))
            else:
                self._db.execute("DELETE FROM local_override WHERE id=?", (fid,))
            self._rated = None
        return True

    def page_of(self, fid: str, n: int) -> int | None:
        film = self.local_by_id.get(fid)
        if film is None or not 0 <= n < len(film["covers"]):
            return None
        name = film["covers"][n]
        return int(name[len(collection.PAGE_MARK):]) if name.startswith(collection.PAGE_MARK) else None

    def refresh_covers(self, root: Path, fid: str) -> None:
        """Read the pictures of one entry's folder again (after adding covers)."""
        film = self.local_by_id.get(fid)
        if film is None or film.get("kind") not in (None, collection.KIND_FILM, collection.KIND_MAG):
            return
        if film.get("dir", film["path"]) != film["path"]:
            return  # a single file (PDF): its pages are its covers
        folder = root / film.get("dir", film["path"])
        names = [p.name for p in folder.iterdir()
                 if p.is_file() and p.suffix.casefold() in collection.IMAGE_EXT]
        names.sort(key=collection.cover_order)
        film["covers"] = names[: collection.MAX_IMAGES]
        film["pictures"] = len(names)
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO local_films VALUES (?, ?)",
                             (fid, json.dumps(film, ensure_ascii=False)))
            self._rated = None

    def local_cover(self, root: Path, fid: str, n: int) -> Path | None:
        """File of cover `n`; for a PDF/EPUB that is the file (see page_of)."""
        film = self.local_by_id.get(fid)
        if film is None or not 0 <= n < len(film["covers"]):
            return None
        name = film["covers"][n]
        if name.startswith(collection.PAGE_MARK):
            return root / film["path"]  # a page of the file itself
        return root / film.get("dir", film["path"]) / name

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # ---------------------------------------------------------------- titles
    def _upsert_title(self, item: dict[str, Any], now: str) -> None:
        """Insert a title or fill gaps; list data never overwrites page details."""
        key = item["key"]
        cur = self._db.execute("SELECT * FROM titles WHERE key=?", (key,)).fetchone()
        if cur is None:
            catalog, _, rest = key.partition("-")
            pid = int(rest) if rest.isdigit() else None
            unresolved = pid is None
            no_page = catalog == "vod"  # list data is all there is; images still probed
            self._db.execute(
                "INSERT INTO titles (key, catalog, pid, name, label, medium, actors, director,"
                " first_seen, details_at, details_site, image_files) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (key, catalog, pid, item.get("name"), item.get("label"), item.get("medium"),
                 item.get("actors"), item.get("director"), now,
                 now if unresolved or no_page else None,
                 "unresolved" if unresolved else ("list" if no_page else None),
                 0 if unresolved else None),
            )
            return
        updates = {
            k: item[k]
            for k in ("name", "label", "medium", "actors", "director")
            if item.get(k) and not cur[k]
        }
        if updates:
            sets = ", ".join(f"{k}=?" for k in updates)
            self._db.execute(f"UPDATE titles SET {sets} WHERE key=?", (*updates.values(), key))

    def save_details(self, key: str, details: dict[str, Any], site: str) -> None:
        with self._lock, self._db:
            self._upsert_title({**details, "key": key}, _now())
            vals = {k: details.get(k) for k in TITLE_FIELDS if details.get(k)}
            vals["details_at"] = _now()
            vals["details_site"] = site
            if details.get("images"):
                vals["images"] = json.dumps(details["images"])
            if details.get("aliases"):
                vals["aliases"] = json.dumps(details["aliases"], ensure_ascii=False)
            sets = ", ".join(f"{k}=?" for k in vals)
            self._db.execute(f"UPDATE titles SET {sets} WHERE key=?", (*vals.values(), key))

    def mark_details_failed(self, key: str, site: str) -> None:
        with self._lock, self._db:
            self._db.execute(
                "UPDATE titles SET details_at=?, details_site=? WHERE key=?",
                (_now(), f"{site}:failed", key),
            )

    def titles_without_details(self, catalog: str, limit: int) -> list[tuple[str, int]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT key, pid FROM titles WHERE details_at IS NULL AND catalog=? AND pid IS NOT NULL"
                " ORDER BY first_seen DESC LIMIT ?",
                (catalog, limit),
            ).fetchall()
        return [(r["key"], r["pid"]) for r in rows]

    def titles_without_images(self, catalog: str, limit: int) -> list[tuple[str, int, list[str] | None]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT key, pid, images FROM titles WHERE image_files IS NULL AND details_at IS NOT NULL"
                " AND catalog=? ORDER BY first_seen DESC LIMIT ?",
                (catalog, limit),
            ).fetchall()
        return [(r["key"], r["pid"], json.loads(r["images"]) if r["images"] else None) for r in rows]

    def set_image_files(self, key: str, count: int) -> None:
        with self._lock, self._db:
            self._db.execute("UPDATE titles SET image_files=? WHERE key=?", (count, key))

    def cover_path(self, key: str, n: int) -> Path:
        return self.covers / key / f"{n}.jpg"

    def known_transactions(self, site: str, account: str) -> dict[str, str]:
        with self._lock:
            return {
                r["transaction_id"]: r["title_key"]
                for r in self._db.execute(
                    "SELECT transaction_id, title_key FROM purchases WHERE site=? AND account=?",
                    (site, account),
                )
            }

    # -------------------------------------------------------------- wishlist
    def save_wishlist(
        self, site: str, account: str, items: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Replace the wishlist of one account. Returns change events
        (new, newly available or cheaper than before)."""
        now = _now()
        events: list[dict[str, Any]] = []
        with self._lock, self._db:
            old = {
                (r["shop"], r["title_key"]): r
                for r in self._db.execute(
                    "SELECT * FROM wishlist WHERE site=? AND account=?", (site, account)
                )
            }
            had_any = bool(old)
            seen = set()
            for it in items:
                ident = (it["shop"], it["key"])
                seen.add(ident)
                self._upsert_title(it, now)
                prev = old.get(ident)
                first_price = prev["first_price"] if prev and prev["first_price"] else it.get("min_price")
                cheaper_by = it.get("cheaper_by")
                if cheaper_by is None and first_price and it.get("min_price") and it["min_price"] < first_price:
                    cheaper_by = round(first_price - it["min_price"], 2)
                ev = {"key": it["key"], "shop": it["shop"], "price": it.get("min_price")}
                if prev is not None:
                    if it.get("available") and not prev["available"]:
                        events.append({"kind": "verfuegbar", **ev})
                    elif (
                        it.get("available") and prev["min_price"] and it.get("min_price")
                        and it["min_price"] < prev["min_price"] - 0.005
                    ):
                        events.append({"kind": "guenstiger", **ev, "before": prev["min_price"]})
                elif had_any:
                    events.append({"kind": "neu", **ev})
                self._db.execute(
                    "INSERT OR REPLACE INTO wishlist VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (site, account, it["shop"], it["key"], it.get("link"), it.get("added"),
                     it.get("wish_price"), it.get("price_new"), it.get("price_used"), it.get("min_price"),
                     int(bool(it.get("available"))), cheaper_by, int(bool(it.get("sale"))),
                     it.get("ordered_on"), first_price, now),
                )
            for shop, key in set(old) - seen:
                self._db.execute(
                    "DELETE FROM wishlist WHERE site=? AND account=? AND shop=? AND title_key=?",
                    (site, account, shop, key),
                )
        for ev in events:
            ev["site"] = site
            ev["account"] = account
        return events

    def delete_wish(self, shop: str, key: str) -> int:
        with self._lock, self._db:
            cur = self._db.execute("DELETE FROM wishlist WHERE shop=? AND title_key=?", (shop, key))
            return cur.rowcount

    def save_cart(self, site: str, account: str, items: list[dict[str, Any]]) -> None:
        now = _now()
        with self._lock, self._db:
            self._db.execute("DELETE FROM cart WHERE site=? AND account=?", (site, account))
            for it in items:
                self._upsert_title(it, now)
                self._db.execute(
                    "INSERT OR REPLACE INTO cart VALUES (?,?,?,?,?,?,?,?)",
                    (site, account, it["shop"], it["key"], it.get("link"), it.get("price"),
                     it.get("qty") or 1, now),
                )

    # ------------------------------------------------------------- purchases
    def save_purchases(self, site: str, account: str, items: list[dict[str, Any]]) -> None:
        now = _now()
        with self._lock, self._db:
            for it in items:
                self._upsert_title(it, now)
                self._db.execute(
                    "INSERT OR REPLACE INTO purchases VALUES"
                    " (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (site, account, it.get("shop"), it["transaction"], it.get("order_no"),
                     it.get("order_date"), it.get("order_total"), it.get("invoice_url"), it["key"],
                     it.get("link"), it.get("medium"), it.get("condition"), it.get("price"),
                     it.get("qty") or 1, it.get("seller"), it.get("status"),
                     int(bool(it.get("shipped"))), it.get("shipped_on"), it.get("carrier"),
                     it.get("tracking"), it.get("tracking_url"), int(bool(it.get("cancelled"))), now),
                )

    # ----------------------------------------------------------------- index
    def rebuild_index(self, transit_days: int) -> None:
        """One summary per card: titles on a wishlist, in a cart or ordered.
        Several accounts finish reading at the same time; one rebuild after the other."""
        with self._index_lock:
            self._rebuild_index(transit_days)

    def _rebuild_index(self, transit_days: int) -> None:
        limit = (date.today() - timedelta(days=transit_days)).isoformat()
        with self._lock:
            titles = {r["key"]: dict(r) for r in self._db.execute("SELECT * FROM titles")}
            rows: dict[str, dict[str, list[dict]]] = {}
            for table, kind in (("wishlist", "w"), ("cart", "c"),
                                ("purchases WHERE cancelled=0", "b")):
                for r in self._db.execute(f"SELECT * FROM {table}"):
                    rows.setdefault(r["title_key"], {"w": [], "c": [], "b": []})[kind].append(dict(r))

        # Group keys: same catalogue never merges, different catalogues merge
        # when normalised title and main label are equal.
        groups: dict[str, list[str]] = {}
        by_sig: dict[str, list[str]] = {}
        for key in rows:
            t = titles.get(key, {})
            sig = f"{norm(t.get('name'))}|{norm_label(t.get('label'))}"
            target = None
            if norm(t.get("name")) and norm_label(t.get("label")):
                cat = key.split("-", 1)[0]
                for other in by_sig.get(sig, []):
                    if all(k.split("-", 1)[0] != cat for k in groups[other]):
                        target = other
                        break
            if target:
                groups[target].append(key)
            else:
                groups[key] = [key]
                by_sig.setdefault(sig, []).append(key)

        index = []
        by_key: dict[str, dict[str, Any]] = {}
        for keys in groups.values():
            # The title with stored images and details leads the card.
            keys.sort(key=lambda k: (-(titles.get(k, {}).get("image_files") or 0),
                                     titles.get(k, {}).get("details_at") is None))
            lead = keys[0]
            t = titles.get(lead) or {}
            w = [x for k in keys for x in rows[k]["w"]]
            c = [x for k in keys for x in rows[k]["c"]]
            b = [x for k in keys for x in rows[k]["b"]]
            status = set()
            if w:
                status.add(STATUS_WISH)
            if c:
                status.add(STATUS_CART)
            # Streams and downloads are there at once: never on their way.
            open_buys = [x for x in b if x["medium"] != "VOD" and (
                not x["shipped"] or (x["shipped_on"] or "9999") >= limit)]
            if open_buys:
                status.add(STATUS_ORDERED)
            if any(x not in open_buys for x in b):
                status.add(STATUS_BOUGHT)
            prices = [x["min_price"] for x in w if x["min_price"]]
            cheaper = [x["cheaper_by"] for x in w if x["cheaper_by"] and x["available"]]
            dates = ([x["added"] for x in w if x["added"]] + [x["seen_at"] for x in c if x["seen_at"]]
                     + [x["order_date"] for x in b if x["order_date"]])
            def pick(f: str, t=t, keys=keys) -> Any:
                return t.get(f) or next(
                    (titles[k][f] for k in keys if titles.get(k, {}).get(f)), None)
            aliases: list[str] = []
            for k in keys:
                for a in json.loads(titles.get(k, {}).get("aliases") or "[]"):
                    if a not in aliases:
                        aliases.append(a)
            entry = {
                "id": lead,
                "keys": keys,
                "name": pick("name") or lead,
                "aliases": aliases,
                "label": pick("label"),
                "medium": pick("medium"),
                "actors": pick("actors"),
                "director": pick("director"),
                "status": sorted(status),
                "sites": sorted({x["site"] for x in w + c + b}),
                "wish_shops": sorted({x["shop"] for x in w}),
                "wish_rows": sorted({(x["shop"], x["title_key"]) for x in w}),
                "cart_shops": sorted({x["shop"] for x in c}),
                "buy_shops": sorted({x["shop"] for x in b if x["shop"]}),
                "available": any(x["available"] for x in w),
                "waiting": bool(w) and not any(x["available"] for x in w),
                "min_price": min(prices) if prices else None,
                "cart_price": min([x["price"] for x in c if x["price"]], default=None),
                "cheaper_by": max(cheaper) if cheaper else None,
                "sale": any(x["sale"] for x in w),
                "ordered_on": max([x["ordered_on"] for x in w if x["ordered_on"]], default=None),
                "added": max([x["added"] for x in w if x["added"]], default=None),
                "bought_on": max([x["order_date"] for x in b if x["order_date"]], default=None),
                "in_transit": [
                    {"carrier": x["carrier"], "tracking": x["tracking"], "url": x["tracking_url"],
                     "shipped_on": x["shipped_on"], "shop": x["shop"]}
                    for x in open_buys
                ],
                "date": max(dates) if dates else (t.get("first_seen") or ""),
                "images": t.get("image_files") or 0,
            }
            entry["duplicate"] = bool(
                status & {STATUS_BOUGHT, STATUS_ORDERED} and status & {STATUS_WISH, STATUS_CART}
            )
            entry["dup_reason"] = "gekauft" if entry["duplicate"] else None
            entry["local"] = []
            entry["genres"] = []
            entry["local_quality"] = None
            entry["local_images"] = None
            entry["kinds"] = []
            entry["local_cover"] = False
            index.append(entry)
            for k in keys:
                by_key[k] = entry
        self._attach_local(index, by_key)
        index.sort(key=lambda x: x["date"] or "", reverse=True)
        self.index = index
        self._by_key = by_key
        self.version += 1

    def _attach_local(self, index: list[dict[str, Any]], by_key: dict[str, dict[str, Any]]) -> None:
        """Hang the films of the collection onto matching shop cards; films
        without a shop title get a card of their own."""
        # A local name: another thread may throw the ratings away at any moment.
        with self._lock:
            rated, films = self._rated, self.local
            overrides = None if rated is not None else {
                r["id"]: (r["signature"], r["value"])
                for r in self._db.execute("SELECT * FROM local_override")}
        if rated is None:
            rated = []
            for film in films:
                sig, value = overrides.get(film["id"], (None, None))
                rating = collection.rate(film, value if sig == collection.signature(film) else None)
                rated.append((film, collection.summary(film, rating), collection.tokens(film["title"])))
            with self._lock:
                if self.local is films and self._rated is None:  # unchanged meanwhile
                    self._rated = rated
        shop = []
        by_token: dict[str, list[int]] = {}
        for i, e in enumerate(index):
            # Titles in other languages count like the shop's own title.
            variants = []
            for name in [e["name"], *e.get("aliases", ())]:
                more = collection.shop_variants(name)
                variants += more
                for t in more[0]:
                    by_token.setdefault(t, []).append(i)
            label = collection.tokens(e["label"]) | collection.tokens(norm_label(e["label"]))
            shop.append((variants, label))
            for t in label:  # a folder may carry the label in front of the title
                by_token.setdefault(t, []).append(i)
        rank = {q: n for n, q in enumerate(
            [collection.BROKEN, collection.WEAK, collection.UNKNOWN, collection.GOOD])}
        own: dict[str, dict[str, Any]] = {}  # cards of films without shop title
        for film, summ, toks in rated:
            rating = summ
            hits: list[int] = []
            keys = [t for t in toks if t not in collection.STOP_WORDS]
            kind = film.get("kind", collection.KIND_FILM)
            if (film["genre"].casefold() in collection.NO_MATCH_GENRES
                    or kind not in (collection.KIND_FILM, collection.KIND_MAG)):
                keys = []
            if keys:
                rarest = min(keys, key=lambda t: len(by_token.get(t, ())))
                hits = [i for i in dict.fromkeys(by_token.get(rarest, ()))
                        if collection.matches(toks, shop[i][0], shop[i][1])]
            targets = [index[i] for i in hits]
            new_entries = False
            group = norm(film["title"]) if kind == collection.KIND_FILM else film["id"]
            if not targets and group in own:
                targets = [own[group]]
            elif not targets:
                entry = {
                    "id": film["id"], "keys": [film["id"]], "name": film["title"], "aliases": [],
                    "label": film["sub"] or None, "medium": None, "actors": None,
                    "director": None, "status": [], "sites": [], "wish_shops": [],
                    "wish_rows": [], "cart_shops": [], "buy_shops": [], "available": False,
                    "waiting": False, "min_price": None, "cart_price": None,
                    "cheaper_by": None, "sale": False, "ordered_on": None, "added": None,
                    "bought_on": None, "in_transit": [], "date": "", "images": 0,
                    "duplicate": False, "dup_reason": None, "local": [], "genres": [],
                    "local_quality": None, "local_images": None, "year": film["year"],
                    "kinds": [], "local_cover": False,
                }
                targets = [entry]
                own[group] = entry
                new_entries = True
            for e in targets:
                by_key.setdefault(film["id"], e)
                e["local"].append(summ)
                if STATUS_LOCAL not in e["status"]:
                    e["status"] = sorted([*e["status"], STATUS_LOCAL])
                if film["genre"] and film["genre"] not in e["genres"]:
                    e["genres"] = sorted([*e["genres"], film["genre"]])
                if summ["has_cover"]:
                    e["local_cover"] = True
                if kind not in e["kinds"]:
                    e["kinds"] = sorted([*e["kinds"], kind])
                if rating["quality"] and (
                        e["local_quality"] is None or rank[rating["quality"]] > rank[e["local_quality"]]):
                    e["local_quality"] = rating["quality"]
                if e["local_images"] is None and film["covers"]:
                    e["local_images"] = [film["id"], len(film["covers"])]
                owned = e["local_quality"] == collection.GOOD or kind == collection.KIND_MAG
                if (owned and not e["duplicate"]
                        and set(e["status"]) & {STATUS_WISH, STATUS_CART}):
                    e["duplicate"] = True
                    e["dup_reason"] = "lokal"
            if new_entries:
                index.append(targets[0])

    def entry(self, key: str) -> dict[str, Any] | None:
        return self._by_key.get(key)

    def title_detail(self, key: str) -> dict[str, Any] | None:
        entry = self._by_key.get(key)
        keys = entry["keys"] if entry else [key]
        with self._lock:
            ts = {r["key"]: dict(r) for r in self._db.execute(
                f"SELECT * FROM titles WHERE key IN ({','.join('?' * len(keys))})", keys)}
            if not ts:
                return None
            marks = ",".join("?" * len(keys))
            wish = [dict(r) for r in self._db.execute(
                f"SELECT * FROM wishlist WHERE title_key IN ({marks}) ORDER BY shop", keys)]
            cart = [dict(r) for r in self._db.execute(
                f"SELECT * FROM cart WHERE title_key IN ({marks}) ORDER BY shop", keys)]
            buys = [dict(r) for r in self._db.execute(
                f"SELECT * FROM purchases WHERE title_key IN ({marks}) ORDER BY order_date DESC", keys)]
        lead = ts.get(keys[0]) or next(iter(ts.values()))
        out = dict(lead)
        for f in TITLE_FIELDS:
            if not out.get(f):
                out[f] = next((t[f] for t in ts.values() if t.get(f)), None)
        out.pop("images", None)
        out["aliases"] = [a for t in ts.values() for a in json.loads(t.get("aliases") or "[]")]
        out["keys"] = [k for k in keys if k in ts]
        out["titles"] = {k: {"pid": t["pid"], "catalog": t["catalog"]} for k, t in ts.items()}
        out["wishlist"] = wish
        out["cart"] = cart
        out["purchases"] = buys
        return out

    def counts(self, site: str, account: str, transit_days: int) -> dict[str, int]:
        limit = (date.today() - timedelta(days=transit_days)).isoformat()
        with self._lock:
            q = self._db.execute
            wish = q("SELECT COUNT(DISTINCT title_key), COUNT(DISTINCT CASE WHEN available THEN title_key END),"
                     " COUNT(DISTINCT CASE WHEN available AND cheaper_by IS NOT NULL THEN title_key END)"
                     " FROM wishlist WHERE site=? AND account=?", (site, account)).fetchone()
            cart = q("SELECT COUNT(*) FROM cart WHERE site=? AND account=?", (site, account)).fetchone()
            open_ = q("SELECT COUNT(*) FROM purchases WHERE site=? AND account=? AND cancelled=0"
                      " AND (shipped=0 OR shipped_on>=?)", (site, account, limit)).fetchone()
            bought = q("SELECT COUNT(DISTINCT title_key) FROM purchases WHERE site=? AND account=?"
                       " AND cancelled=0", (site, account)).fetchone()
            pending = q("SELECT COUNT(*) FROM titles WHERE image_files IS NULL").fetchone()
        return {
            "wishlist": wish[0] or 0,
            "available": wish[1] or 0,
            "cheaper": wish[2] or 0,
            "cart": cart[0] or 0,
            "ordered": open_[0] or 0,
            "bought": bought[0] or 0,
            "covers_pending": pending[0] or 0,
        }
