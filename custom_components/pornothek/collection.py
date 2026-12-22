"""The local film collection: scan, quality rating and matching to shop titles.

The collection lies on a share mounted into Home Assistant (read only is
enough). Every folder that holds a video file directly is one film; folders
called "Clips" or "Bilder" are skipped. MediaWizz on the file server writes a
hidden ".movie.yaml" per folder with the technical data of its videos and, once
fully decoded, the errors found. Files of the older check script
("<video>.pornothek.json") still count where MediaWizz has nothing yet. This
module only reads.

Quality is rated per film:
  defekt     a file could not be read or had decode errors
  schwach    folder marked (LQ)/(TV-Rip) or the video bitrate is below the
             limit for its codec (bitrate matters more than resolution: an
             analogue master shows its grain as detail)
  gut        otherwise
  unbekannt  not checked yet
AI upscales (e.g. "_Allgemeines Wiederherstellungsmodell_2048x1536") are
ignored when the folder holds the source too: the source counts.
The owner can override the rating per film; the override is dropped when the
video files change (new digitisation).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import yaml

from .client import norm

VIDEO_EXT = {
    ".avi", ".mp4", ".mkv", ".wmv", ".mpg", ".mpeg", ".m4v", ".mov", ".vob", ".ts",
    ".m2ts", ".flv", ".divx", ".asf", ".webm", ".3gp",
}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp"}
BOOK_EXT = {".pdf", ".cbz", ".cbr", ".epub", ".djvu"}
PAGE_EXT = {".pdf", ".cbz", ".epub"}  # first pages can be shown
PAGE_MARK = "#seite"
MAG_PAGES = 2  # a magazine shows its first two pages
MAX_IMAGES = 12  # pictures kept per entry for the slideshow

# What an entry is, from the folders above it.
KIND_FILM = "film"
KIND_CLIP = "clip"
KIND_PICS = "bilder"
KIND_MAG = "magazin"
KINDS = [KIND_FILM, KIND_CLIP, KIND_PICS, KIND_MAG]
# Site rips and unsorted downloads are clips too.
_KIND_DIRS = [({"ebooks", "magazine", "comics"}, KIND_MAG), ({"clips", "sites", "unsortiert"}, KIND_CLIP),
              ({"bilder"}, KIND_PICS)]
# A folder with this many separate videos is a clip collection, not a film
# (a film has one file, or a few parts next to an upscale).
CLIP_FOLDER_VIDEOS = 5
# Folders never read: SyncBack Pro keeps older versions of backed-up files in
# "$SBV$"; the current files lie one level up.
IGNORED_DIRS = {"$sbv$"}
# A film cut into scenes: "Load Sharing 2 (Split Scenes)", "… - Split Scenes",
# "(HD Split Scenes)", "(WEB-DL, SPLIT SCENES)"; one entry for all its scenes,
# also when every scene lies in a folder of its own.
_DISC_LABEL = re.compile(r"[A-Z0-9_\- ]+")  # volume labels are written in capitals
DISC_DIRS = {"bdmv", "video_ts"}  # a copied disc: one film, its main stream counts
SPLIT_RE = re.compile(r"split[ _-]?scenes", re.IGNORECASE)


# Genres whose films lie directly in the genre folder (no "Filme" folder);
# in the owner's "Filme" tree they are linked to the genre folder itself.
FILM_ROOT_GENRES = {"ggg - 666 - jt - sexbox"}


def film_place(parts: tuple[str, ...]) -> bool:
    """A film lies directly in a "Filme" folder, or one level deeper as an
    episode of a series (Filme/Teeny-Exzesse/<episode>). Videos anywhere
    else are clips, e.g. scene variants in a performer's folder."""
    low = [p.casefold() for p in parts]
    if len(low) >= 2 and low[-2] == "filme":
        return True
    if len(low) >= 3 and low[-3] == "filme":
        return True
    # A series within a series: Filme/Barely Legal/Barely Legal POV/Barely Legal POV 14.
    # The episode carries the name of its series; a folder named like its parent
    # (Massive Boobs 03/Massive Boobs 03) or an odd one (Sex Hospital 1/x) does not count.
    if len(low) >= 4 and low[-4] == "filme" and low[-1] != low[-2] and low[-1].startswith(low[-2]):
        return True
    return low[0] in FILM_ROOT_GENRES and len(low) in (2, 3)


def kind_of(parts: tuple[str, ...]) -> str:
    low = {p.casefold() for p in parts}
    for names, kind in _KIND_DIRS:
        if low & names:
            return kind
    return KIND_FILM
FOLDER_FILE = ".movie.yaml"  # MediaWizz, one per folder
SIDECAR = ".pornothek.json"  # the older check script, one per video

# The C loader reads a large clip folder about ten times as fast.
_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)

GOOD = "gut"
WEAK = "schwach"
BROKEN = "defekt"
UNKNOWN = "unbekannt"
QUALITIES = [GOOD, WEAK, BROKEN, UNKNOWN]
_RANK = {BROKEN: 0, WEAK: 1, UNKNOWN: 2, GOOD: 3}

# Folder tags that always mean a poor copy.
WEAK_TAGS = {"lq", "lq english dub", "tv-rip", "tv rip"}
_TAG_RE = re.compile(
    r"^(lq.*|bd|dvd|blu-?ray|tv-?rip|web-?rip|fr web-?rip|webrip|dvd-?rip|hd|wmv|"
    r"alternative version( \d+)?|english dub|german dub|.*split[ _-]?scenes.*)$",
    re.IGNORECASE,
)
_UPSCALE_RE = re.compile(r"wiederherstellungsmodell|upscale|_\d{3,4}x\d{3,4}$", re.IGNORECASE)

# Minimum video bitrate (kbit/s) for a copy to count as good, by codec family.
# Provisional values, to be calibrated against the collection.
BITRATE_LIMITS = {
    "mpeg1video": 3000, "mpeg2video": 3000,
    "mpeg4": 1500, "msmpeg4v1": 1500, "msmpeg4v2": 1500, "msmpeg4v3": 1500,
    "wmv1": 1500, "wmv2": 1500, "wmv3": 1500, "vc1": 1500, "flv1": 1500, "h263": 1500,
    "rv10": 1500, "rv20": 1500, "rv30": 1500, "rv40": 1500, "theora": 1500, "vp6f": 1500,
    "h264": 1000, "vp8": 1000,
    "hevc": 700, "vp9": 700, "av1": 700,
}
DEFAULT_LIMIT = 1500

# Genres whose folders are scenes ripped from web sites; their often generic
# names ("gang bang") are not matched against shop titles.
NO_MATCH_GENRES = {"sites"}

# Words a shop title may carry beyond the folder name without being a
# different film ("Color Climax Bestsellers Video 236" = "Bestsellers 236").
STOP_WORDS = {"video", "videos", "vol", "volume", "nr", "no", "dvd", "film", "movie", "the", "xxx",
              "uncut", "edition", "remastered", "classic", "classics",
              # series brands shops put in front of the title, whatever the label
              "color", "climax", "blue", "ccc"}
# '&' becomes 'und'; shops write 'and' or 'et' as well.
SAME_WORDS = {"und": "and", "et": "and"}


def film_id(path: str) -> str:
    return "lo-" + hashlib.sha1(path.encode("utf-8")).hexdigest()[:16]


def parse_folder(name: str) -> tuple[str, str | None, list[str]]:
    """'Bestsellers 236 (1979) (LQ)' -> ('Bestsellers 236', '1979', ['LQ'])."""
    title, year, tags = name.strip(), None, []
    m = re.search(r"\s+-\s+((?:\w+\s+)?split[ _-]?scenes)$", title, re.IGNORECASE)
    if m:
        tags.append(m.group(1))
        title = title[: m.start()].rstrip()
    while True:
        m = re.search(r"\s*\(([^()]*)\)\s*$", title)
        if not m:
            break
        inner = m.group(1).strip()
        if re.fullmatch(r"(19|20)\d\d", inner) and year is None:
            year = inner
        elif _TAG_RE.match(inner):
            tags.insert(0, inner)
        else:
            break
        title = title[: m.start()].rstrip()
    return title or name, year, tags


def natural_key(name: str) -> list:
    """'seite_2' before 'seite_10': numbers compare as numbers."""
    return [(0, int(t), "") if t.isdigit() else (1, 0, t) for t in re.split(r"(\d+)", name.casefold()) if t]


def render_page(path: Path, n: int, max_side: int = 900) -> bytes | None:
    """Page `n` (from 1) of a PDF, or picture `n` of an EPUB/CBZ, as JPEG."""
    from io import BytesIO

    from PIL import Image

    ext = path.suffix.casefold()
    if ext == ".pdf":
        import pypdfium2 as pdfium

        pdf = pdfium.PdfDocument(str(path))
        try:
            if n > len(pdf):
                return None
            page = pdf[n - 1]
            w, h = page.get_size()
            img = page.render(scale=max_side / max(w, h, 1)).to_pil()
        finally:
            pdf.close()
    else:
        import zipfile

        with zipfile.ZipFile(path) as z:
            names = [i for i in z.namelist() if os.path.splitext(i)[1].casefold() in IMAGE_EXT]
            cover = [i for i in names if "cover" in i.casefold()]
            names = cover[:1] + sorted((i for i in names if i not in cover[:1]), key=natural_key)
            if n > len(names):
                return None
            img = Image.open(BytesIO(z.read(names[n - 1])))
            img.load()
        img.thumbnail((max_side, max_side))
    buf = BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=85)
    return buf.getvalue()


def cover_order(name: str) -> tuple[int, str]:
    low = name.casefold()
    for i, word in enumerate(("front", "cover 1", "back", "cover 2", "covers", "cover")):
        if word in low:
            return i, low
    return 9, low


def _read_sidecar(path: Path, size: int) -> dict[str, Any] | None:
    try:
        rec = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    if not isinstance(rec, dict) or rec.get("size") != size:
        return None  # belongs to an older file of that name
    return rec


def _read_folder_file(folder: Path, names: set[str]) -> dict[str, dict[str, Any]]:
    """Reports of MediaWizz by file name (case-folded)."""
    if FOLDER_FILE not in names:
        return {}
    try:
        text = (folder / FOLDER_FILE).read_text(encoding="utf-8-sig")
        data = yaml.load(text, Loader=_LOADER)  # noqa: S506 - a safe loader
    except (OSError, ValueError, yaml.YAMLError):
        return {}
    if not isinstance(data, dict) or data.get("version") != 1:
        return {}
    return {str(f["name"]).casefold(): f for f in data.get("files") or []
            if isinstance(f, dict) and f.get("name") and f.get("measured")}


def _from_report(out: dict[str, Any], rec: dict[str, Any]) -> dict[str, Any]:
    video = rec.get("video") or {}
    check = rec.get("check")
    out.update(
        checked=True,
        probe_ok=not rec.get("error"),
        probe_error=str(rec.get("error") or "")[:300] or None,
        container=rec.get("container"),
        duration=rec.get("duration"),
        codec=video.get("codec"),
        width=video.get("width"),
        height=video.get("height"),
        fps=video.get("fps"),
        kbps=video.get("bitrate_kbit"),
        audio=[a.get("codec") for a in rec.get("audio") or [] if a.get("codec")],
        decoded=bool(check),
    )
    if rec.get("crc_problem") == "corrupt":
        out["corrupt"] = True
    if check:
        # MediaWizz weighs the errors: a few short faults ("minor") leave a film watchable.
        broken = check.get("result") in ("damaged", "unplayable")
        out.update(
            play_state=check.get("result"),
            ends_early=bool(check.get("ends_early")),
            decode_errors=max(1, int(check.get("spots") or 0)) if broken else 0,
            decode_sample=[str(e)[:200] for e in (check.get("messages") or [])[:5]],
        )
    return out


def _video(entry: os.DirEntry, has_sidecar: bool,
           reports: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    st = entry.stat()
    report = (reports or {}).get(entry.name.casefold())
    if report and report.get("size") == st.st_size:
        return _from_report({
            "file": entry.name,
            "size": st.st_size,
            "upscaled": bool(_UPSCALE_RE.search(Path(entry.name).stem)),
        }, report)
    rec = _read_sidecar(Path(entry.path + SIDECAR), st.st_size) if has_sidecar else None
    stem = Path(entry.name).stem
    out: dict[str, Any] = {
        "file": entry.name,
        "size": st.st_size,
        "upscaled": bool(rec.get("upscaled")) if rec else bool(_UPSCALE_RE.search(stem)),
        "checked": rec is not None,
    }
    if rec:
        probe = rec.get("probe") or {}
        video = probe.get("video") or {}
        out.update(
            probe_ok=bool(probe.get("ok")),
            probe_error=(probe.get("error") or "")[:300] or None,
            container=probe.get("container"),
            duration=probe.get("duration_s"),
            codec=video.get("codec"),
            width=video.get("width"),
            height=video.get("height"),
            fps=video.get("fps"),
            kbps=round((video.get("bitrate") or 0) / 1000) or None,
            audio=[a.get("codec") for a in probe.get("audio") or [] if a.get("codec")],
        )
        decode = rec.get("decode")
        if decode:
            errors = decode.get("errors") or []
            out.update(
                decoded=True,
                decode_errors=int(decode.get("error_count") or 0),
                decode_sample=[str(e)[:200] for e in errors[:5]],
            )
        else:
            out["decoded"] = False
    return out


def scan(root: Path, exclude: Iterable[str] = (), start: Path | None = None) -> list[dict[str, Any]]:
    """Walk the collection; blocking, run in an executor.

    Films and clips: one entry per folder holding videos. Pictures: one entry
    per folder holding images. Magazines: one entry per folder of page scans
    and one per PDF/comic file. With `start` only that folder and what is
    below it is read.
    """
    skip_top = {e.casefold() for e in exclude}
    out: list[dict[str, Any]] = []
    seen: set[tuple[int, int]] = set()
    stack = [start or root]
    while stack:
        folder = stack.pop()
        try:
            st = folder.stat()
            ident = (st.st_dev, st.st_ino)
            if ident in seen:  # junction loop
                continue
            seen.add(ident)
            entries = list(os.scandir(folder))
        except OSError:
            continue
        names = {e.name for e in entries}
        videos, images, books, subdirs = [], [], [], []
        for e in entries:
            if e.name.startswith("."):
                continue
            try:
                if e.is_dir():
                    subdirs.append(e)
                    continue
            except OSError:
                continue
            ext = os.path.splitext(e.name)[1].casefold()
            if ext in VIDEO_EXT:
                videos.append(e)
            elif ext in IMAGE_EXT:
                images.append(e.name)
            elif ext in BOOK_EXT:
                books.append(e)
        rel = folder.relative_to(root)
        disc = any(d.name.casefold() in DISC_DIRS for d in subdirs)
        if rel.parts and (disc or SPLIT_RE.search(rel.parts[-1])):
            split = _split_film(folder, rel, videos, images, subdirs, disc)
            if split:
                out.append(split)
                continue
        for d in subdirs:
            if not rel.parts and d.name.casefold() in skip_top:
                continue
            if d.name.casefold() in IGNORED_DIRS:
                continue
            stack.append(Path(d.path))
        if not rel.parts:
            continue
        kind = kind_of(rel.parts)
        images.sort(key=cover_order if kind in (KIND_FILM, KIND_CLIP) else natural_key)
        base = {
            "genre": rel.parts[0],
            "sub": " / ".join(p for p in rel.parts[1:-1] if p.casefold() not in ("filme", "clips", "bilder")),
            "kind": kind,
        }
        if videos and kind in (KIND_FILM, KIND_CLIP):
            vids = []
            reports = _read_folder_file(folder, names)
            for v in sorted(videos, key=lambda e: e.name.casefold()):
                try:
                    vids.append(_video(v, v.name + SIDECAR in names, reports))
                except OSError:
                    continue
            if kind == KIND_FILM and (not film_place(rel.parts)
                                      or sum(not v["upscaled"] for v in vids) >= CLIP_FOLDER_VIDEOS):
                base = {**base, "kind": KIND_CLIP}
            if vids:
                out.append(_entry(rel, rel.parts[-1], base, vids, images))
        elif kind == KIND_PICS and images:
            out.append(_entry(rel, rel.parts[-1], base, [], images))
        elif kind == KIND_MAG:
            if images:
                mag = _entry(rel, rel.parts[-1], base, [], images)
                mag["covers"] = images[:MAG_PAGES]  # the pages with the lowest numbers
                out.append(mag)
            for b in books:
                book = _entry(rel / b.name, Path(b.name).stem, {**base, "sub": " / ".join(
                    p for p in rel.parts[1:]) if len(rel.parts) > 1 else ""}, [], [], b.name)
                if os.path.splitext(b.name)[1].casefold() in PAGE_EXT:
                    # First pages, rendered from the file when the card asks for them.
                    book["covers"] = [f"{PAGE_MARK}{n}" for n in range(1, MAG_PAGES + 1)]
                    book["pictures"] = MAG_PAGES
                out.append(book)
    return out


def _split_film(folder: Path, rel: Path, videos: list, images: list[str],
                subdirs: list, disc: bool = False) -> dict[str, Any] | None:
    """All scenes below a split-scenes folder as one film; likewise the
    streams of a DVD or Blu-ray copied with its VIDEO_TS/BDMV folder."""
    found: list[tuple[str, os.DirEntry, bool, dict]] = []
    pics = list(images)
    if videos:
        top = {e.name for e in os.scandir(folder)}
        reports = _read_folder_file(folder, top)
        found += [(v.name, v, v.name + SIDECAR in top, reports) for v in videos]
    todo = [Path(d.path) for d in subdirs if d.name.casefold() not in IGNORED_DIRS]
    while todo:
        d = todo.pop()
        try:
            entries = list(os.scandir(d))
        except OSError:
            continue
        names = {e.name for e in entries}
        reports = _read_folder_file(d, names)
        for e in entries:
            try:
                if e.is_dir():
                    if e.name.casefold() not in IGNORED_DIRS:
                        todo.append(Path(e.path))
                    continue
            except OSError:
                continue
            ext = os.path.splitext(e.name)[1].casefold()
            sub = Path(e.path).relative_to(folder).as_posix()
            if ext in VIDEO_EXT:
                found.append((sub, e, e.name + SIDECAR in names, reports))
            elif ext in IMAGE_EXT:
                pics.append(sub)
    if not found:
        return None
    vids = []
    for sub, e, has, reports in sorted(found, key=lambda x: x[0].casefold()):
        try:
            v = _video(e, has, reports)
        except OSError:
            continue
        v["file"] = sub
        vids.append(v)
    if not vids:
        return None
    pics.sort(key=cover_order)
    kind = kind_of(rel.parts)
    name, place = rel.parts[-1], film_place(rel.parts)
    if disc and len(rel.parts) > 2 and _DISC_LABEL.fullmatch(name) and film_place(rel.parts[:-1]):
        # A disc label folder (DCUM07, PPG47, BRIDESMAIDS_BD, CD1) below the film.
        name = rel.parts[-2]
    elif disc and not place:
        # Disc copies often sit in a folder of their own below the film
        # (Cum On My Face 7/DCUM07/VIDEO_TS): the film is the nearest folder above.
        for k in range(len(rel.parts) - 1, 1, -1):
            if film_place(rel.parts[:k]):
                name, place = rel.parts[k - 1], True
                break
    base = {
        "genre": rel.parts[0],
        "sub": " / ".join(p for p in rel.parts[1:-1] if p.casefold() not in ("filme", "clips", "bilder")),
        "kind": KIND_FILM if kind == KIND_FILM and place else KIND_CLIP,
    }
    entry = _entry(rel, name, base, vids, pics)
    entry["scenes"] = not disc
    entry["disc"] = disc
    return entry


def _entry(rel: Path, name: str, base: dict[str, Any], vids: list, images: list[str],
           file: str | None = None) -> dict[str, Any]:
    if file is None and name.casefold() in ("clips", "bilder", "filme") and len(rel.parts) > 1:
        name = f"{rel.parts[-2]} – {name}"  # loose files in a kind folder
    title, year, tags = parse_folder(name)
    path = rel.as_posix()
    folder = path if file is None else rel.parent.as_posix()
    return {
        "id": film_id(path),
        "path": path,
        "dir": folder,
        **base,
        "folder": name if file is None else file,
        "title": title,
        "year": year,
        "tags": tags,
        "covers": images[:MAX_IMAGES],
        "pictures": len(images),
        "videos": vids,
    }


def signature(film: dict[str, Any]) -> str:
    """Changes when the video files change; ends an override."""
    return ";".join(f"{v['file']}:{v['size']}" for v in film["videos"])


def _rate_video(v: dict[str, Any]) -> tuple[str, str]:
    if not v.get("checked"):
        return UNKNOWN, "noch nicht geprüft"
    if not v.get("probe_ok"):
        return BROKEN, "nicht lesbar" + (f": {v['probe_error']}" if v.get("probe_error") else "")
    if v.get("corrupt"):
        return BROKEN, "Inhalt hat sich von selbst verändert"
    if v.get("play_state") == "unplayable":
        return BROKEN, "nicht abspielbar"
    if v.get("play_state") == "damaged":
        return BROKEN, "endet vorzeitig" if v.get("ends_early") else f"Fehler an {v['decode_errors']} Stellen"
    if v.get("decode_errors"):
        return BROKEN, f"{v['decode_errors']} Dekodierfehler"
    if not v.get("codec"):
        return BROKEN, "keine Videospur"
    limit = BITRATE_LIMITS.get(v["codec"], DEFAULT_LIMIT)
    kbps = v.get("kbps") or 0
    res = f"{v.get('width')}×{v.get('height')} {v['codec']} {kbps} kbit/s"
    if kbps and kbps < limit:
        return WEAK, f"{res} (unter {limit} kbit/s)"
    return GOOD, res


def rate(film: dict[str, Any], override: str | None = None) -> dict[str, Any]:
    """Rating of a film from its (non-upscaled) videos; worst part counts.
    A clip folder gets the rating most of its clips have."""
    if not film["videos"]:  # pictures and magazines have no rating
        return {"quality": None, "auto_quality": None, "override": None, "decode_pending": False,
                "reason": f"{film.get('pictures', 0)} Bilder" if film.get("pictures") else "Datei"}
    vids = [v for v in film["videos"] if not v.get("upscaled")] or film["videos"]
    if film.get("disc"):  # menus and extras do not count, the main stream does
        vids = [max(vids, key=lambda v: v.get("size") or 0)]
    rated = [_rate_video(v) for v in vids]
    if film.get("kind") == KIND_CLIP and len(rated) > 1:
        tally = {q: sum(r[0] == q for r in rated) for q in QUALITIES}
        level = max(tally, key=lambda q: (tally[q], _RANK[q]))
        reason = ", ".join(f"{n} {q}" for q, n in tally.items() if n) + f" ({len(rated)} Clips)"
    else:
        level, reason = min(rated, key=lambda r: _RANK[r[0]])
    if level in (GOOD, UNKNOWN) and any(t.casefold() in WEAK_TAGS for t in film["tags"]):
        level, reason = WEAK, "als " + ", ".join(film["tags"]) + " markiert"
    auto = level
    if override in (GOOD, WEAK):
        level = override
    pending = level != BROKEN and any(v.get("checked") and not v.get("decoded") for v in vids)
    return {"quality": level, "auto_quality": auto, "reason": reason, "override": override,
            "decode_pending": pending}


def tokens(text: str | None) -> set[str]:
    """Words of a title; leading zeros of numbers do not count ('09' = '9'),
    and a number written onto a word stands apart ('41jährige' = '41 jährige')."""
    text = re.sub(r"(\d)([a-z])", r"\1 \2", norm(text))
    return {t.lstrip("0") or "0" if t.isdigit() else SAME_WORDS.get(t, t) for t in text.split()}


def shop_variants(name: str | None) -> list[set[str]]:
    """Words of a shop title, and of each part between ' - ' ('Color Climax
    Bestsellers No.239 - Der Original Kult-Porno')."""
    out = [tokens(name)]
    parts = [p for p in re.split(r"\s+-\s+", name or "") if p.strip()]
    if len(parts) > 1:
        out += [tokens(p) for p in parts]
    return out


def matches(local: set[str], shop: set[str] | list[set[str]], allowed: set[str]) -> bool:
    """Folder words all in the shop title; the shop title adds only label or
    filler words. The folder may add words of the label ('Blacked Baddies 007'
    for 'Baddies Vol. 7' by Blacked.com), but the rest must still name the
    film. A one-word folder name without number must match exactly."""
    if not local - STOP_WORDS:
        return False
    variants = shop if isinstance(shop, list) else [shop]
    for words in variants:
        missing = local - words
        if missing - allowed:
            continue
        own = local - missing
        core = own - STOP_WORDS - (allowed if missing else set())
        if not core:
            continue
        generic = len(core) == 1 and not any(t.isdigit() for t in core)
        extra = words - own
        if generic and extra - STOP_WORDS:
            continue
        if extra <= allowed | STOP_WORDS:
            return True
    return False


def summary(film: dict[str, Any], rating: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": film["id"],
        "kind": film.get("kind", KIND_FILM),
        "path": film["path"],
        "genre": film["genre"],
        "sub": film["sub"],
        "folder": film["folder"],
        "title": film["title"],
        "year": film["year"],
        "tags": film["tags"],
        **rating,
        "pictures": film.get("pictures", 0),
        "single_file": film.get("dir", film["path"]) != film["path"],
        # Picture files in the folder; pages rendered from a PDF do not count.
        "has_cover": any(not c.startswith(PAGE_MARK) for c in film.get("covers", ())),
        "scenes": film.get("scenes", False),
        "videos": film["videos"],
    }
