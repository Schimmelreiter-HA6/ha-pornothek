"""Constants for the Pornothek integration."""

from __future__ import annotations

DOMAIN = "pornothek"
NAME = "Pornothek"
VERSION = "0.10.0"

CONF_SITE = "site"
CONF_SCAN_HOURS = "scan_hours"
CONF_TRANSIT_DAYS = "transit_days"
CONF_COOKIES = "cookies"

SITE_XJUGGLER = "xjuggler"
SITE_JEEDOO = "jeedoo"
SITE_OPENEROTIK = "openerotik"
SITE_DORCEL = "dorcel"

CATALOG_XJ = "xj"
# jeedoo numbers its products like xjuggler only for older titles; newer ids
# point to different products, so jeedoo has a catalogue of its own.
CATALOG_JD = "jd"
CATALOG_OE = "oe"
CATALOG_DC = "dc"  # Dorcel Vision films (streams and downloads)
CATALOG_VOD = "vod"  # jeedoo stream/download titles (no product page)
VOD_IMG = "https://vod.jeedoo.com"

# A site is what an account belongs to; a shop is one web address of it.
SITES = {
    SITE_XJUGGLER: {
        "name": "xjuggler",
        "catalog": CATALOG_XJ,
        "shops": {"xjuggler": "https://www.xjuggler.de"},
        "img": "https://img1.xjuggler.de",
    },
    SITE_JEEDOO: {
        "name": "jeedoo",
        "catalog": CATALOG_JD,
        "shops": {"jeedoo": "https://de.jeedoo.com"},
        "img": "https://img1.jeedoo.com",
    },
    SITE_OPENEROTIK: {
        "name": "OpenErotik",
        "catalog": CATALOG_OE,
        # First shop is the main one (orders, product pages, search).
        "shops": {
            "openerotik.com": "https://shop.openerotik.com/de",
            "openerotik.de": "https://shop.openerotik.de",
        },
        "img": None,
    },
    # Logs in with browser cookies, not a password (see dorcel.py).
    SITE_DORCEL: {
        "name": "Dorcel Vision",
        "catalog": CATALOG_DC,
        "shops": {"dorcelvision": "https://www.dorcelvision.com"},
        "img": None,
        "cookies": True,
    },
}

SHOP_NAMES = {shop: shop for cfg in SITES.values() for shop in cfg["shops"]}


def site_base(site: str) -> str:
    """Main web address of a site."""
    return next(iter(SITES[site]["shops"].values()))


def shop_base(shop: str) -> str:
    for cfg in SITES.values():
        if shop in cfg["shops"]:
            return cfg["shops"][shop]
    raise KeyError(shop)


DEFAULT_SCAN_HOURS = 6
DEFAULT_TRANSIT_DAYS = 14

# Background work per update cycle, kept gentle towards the sites.
DETAILS_PER_CYCLE = 150
REQUEST_PAUSE = 1.0
IMAGE_PAUSE = 0.3
MIN_IMAGE_BYTES = 2000  # OpenErotik answers missing images with a 1x1 GIF

DATA_DIR = "pornothek"
DB_FILE = "pornothek.db"
COVER_DIR = "covers"

CARD_URL = "/pornothek/pornothek-karten.js"
COVER_URL = "/api/pornothek/cover"

EVENT_UPDATED = "pornothek_updated"
EVENT_WISHLIST = "pornothek_wunschliste"

STATUS_WISH = "wunschliste"
STATUS_CART = "warenkorb"
STATUS_ORDERED = "bestellt"
STATUS_BOUGHT = "gekauft"
STATUS_LOCAL = "lokal"
STATUSES = [STATUS_WISH, STATUS_CART, STATUS_ORDERED, STATUS_BOUGHT, STATUS_LOCAL]

# The film collection, mounted into Home Assistant (see collection.py).
LOCAL_ROOT = "/media/Pornos/Genres"
LOCAL_EXCLUDE = ["Zoophilia"]  # never read
LOCAL_SCAN_HOURS = 24  # a full read takes a quarter of an hour over the share
LOCAL_SCAN_DAYS_WATCHED = 7  # while MediaWizz reports every change, the full read is only a safety net
MEDIAWIZZ_TOPIC = "mediawizz"  # first part of the topics, as set in MediaWizz
LOCAL_COVER_URL = "/api/pornothek/local"
