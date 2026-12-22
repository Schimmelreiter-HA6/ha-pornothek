"""The film collection: folder names, quality rating, matching, store and API."""

import json
from pathlib import Path

from custom_components.pornothek import collection as col
from custom_components.pornothek.store import Store

CCC = "Klassiker (CCC)/Filme/Bestsellers"


def _film(root: Path, rel: str, video: str, probe: dict | None, decode: dict | None = None,
          size: int = 1000, covers: tuple[str, ...] = ()) -> Path:
    folder = root / rel
    folder.mkdir(parents=True, exist_ok=True)
    (folder / video).write_bytes(b"v" * size)
    for c in covers:
        (folder / c).write_bytes(b"\xff\xd8jpeg")
    if probe is not None:
        rec = {"schema": 1, "file": video, "size": size, "upscaled": "Wiederherstellungsmodell" in video,
               "probe": probe, "decode": decode}
        (folder / (video + col.SIDECAR)).write_text(json.dumps(rec), encoding="utf-8-sig")
    return folder


def _probe(codec: str, kbps: int, w: int = 512, h: int = 384) -> dict:
    return {"ok": True, "container": "avi", "duration_s": 3600,
            "video": {"codec": codec, "width": w, "height": h, "bitrate": kbps * 1000}, "audio": []}


def test_parse_folder():
    assert col.parse_folder("Bestsellers 236") == ("Bestsellers 236", None, [])
    assert col.parse_folder("Lolita 12 (1979) (LQ English Dub)") == ("Lolita 12", "1979", ["LQ English Dub"])
    assert col.parse_folder("Film (Alternative Version 2)") == ("Film", None, ["Alternative Version 2"])
    # Parentheses that belong to the title stay.
    assert col.parse_folder("Sex (in Paris) (DVD-Rip)") == ("Sex (in Paris)", None, ["DVD-Rip"])


def test_matching_rules():
    allowed = col.tokens("Color Climax")
    shop = col.tokens("Color Climax Bestsellers Video 236")
    assert col.matches(col.tokens("Bestsellers 236"), shop, allowed)
    assert not col.matches(col.tokens("Bestsellers 23"), shop, allowed)
    # 'Teenage' is not a filler word: a different series.
    assert not col.matches(col.tokens("Bestsellers 236"), col.tokens("Color Climax Teenage Bestsellers 236"), allowed)
    assert not col.matches(col.tokens("Video"), shop, allowed)


def test_matching_label_in_folder_and_numbers():
    blacked = col.tokens("Blacked.com")
    # The folder may carry the label the shop keeps apart ...
    assert col.matches(col.tokens("Blacked Baddies 007"), col.tokens("Baddies Vol. 7"), blacked)
    assert col.matches(col.tokens("Blacked Black & White 012"), col.tokens("Black and white vol.12"), blacked)
    # ... but the label alone, or another film of the label, is no match.
    assert not col.matches(col.tokens("Blacked"), col.tokens("Baddies Vol. 7"), blacked)
    assert not col.matches(col.tokens("Blacked Baddies 008"), col.tokens("Baddies Vol. 7"), blacked)
    assert not col.matches(col.tokens("Tushy Baddies 007"), col.tokens("Baddies Vol. 7"), blacked)
    # A number written onto a word.
    assert col.tokens("41jährige Ehefrau") == col.tokens("41 jährige Ehefrau")


def test_scan_and_rating(tmp_path):
    root = tmp_path / "Genres"
    _film(root, f"{CCC}/Bestsellers 236", "Bestsellers 236.avi", _probe("mpeg4", 1300),
          covers=("Bestsellers 236 - Cover 2 - Back.jpg", "Bestsellers 236 - Cover 1 - Front.jpg"))
    # Upscale next to its source: the 512x384 source decides.
    f = _film(root, f"{CCC}/Bestsellers 245", "Bestsellers 245.avi", _probe("mpeg4", 1200))
    (f / "Bestsellers 245_Allgemeines Wiederherstellungsmodell_2048x1536.mp4").write_bytes(b"u" * 10)
    _film(root, f"{CCC}/Bestsellers 231", "Bestsellers 231.mp4", _probe("h264", 3000, 640, 480),
          decode={"error_count": 0, "errors": []})
    _film(root, f"{CCC}/Bestsellers 257", "Bestsellers 257.mpg", _probe("mpeg1video", 5000),
          decode={"error_count": 3, "errors": ["[mp2] Header missing"]})
    _film(root, "Klassiker (CCC)/Filme/Bestsellers/Bestsellers 300 (TV-Rip)", "x.mp4", _probe("h264", 4000))
    _film(root, "Neu/Filme/Ungeprüft", "u.mkv", None)
    _film(root, "Klassiker (CCC)/Clips/Clip 1", "c.mp4", _probe("h264", 4000))
    _film(root, "Zoophilia/Filme/X", "z.mp4", _probe("h264", 4000))

    found = col.scan(root, ["Zoophilia"])
    films = {f["title"]: f for f in found if f["kind"] == "film"}
    assert {f["title"]: f["kind"] for f in found if f["kind"] != "film"} == {"Clip 1": "clip"}
    assert set(films) == {"Bestsellers 236", "Bestsellers 245", "Bestsellers 231", "Bestsellers 257",
                          "Bestsellers 300", "Ungeprüft"}
    b236 = films["Bestsellers 236"]
    assert b236["genre"] == "Klassiker (CCC)" and b236["sub"] == "Bestsellers"
    assert b236["covers"][0].endswith("Front.jpg")
    q = {t: col.rate(f)["quality"] for t, f in films.items()}
    assert q == {"Bestsellers 236": "schwach", "Bestsellers 245": "schwach", "Bestsellers 231": "gut",
                 "Bestsellers 257": "defekt", "Bestsellers 300": "schwach", "Ungeprüft": "unbekannt"}
    assert col.rate(films["Bestsellers 236"], "gut")["quality"] == "gut"
    assert col.rate(films["Bestsellers 300"])["decode_pending"]


def test_store_marks_local_duplicates(tmp_path):
    root = tmp_path / "Genres"
    _film(root, f"{CCC}/Bestsellers 236", "b.avi", _probe("mpeg4", 1300))
    _film(root, f"{CCC}/Bestsellers 231", "b.mp4", _probe("h264", 3000))
    _film(root, "Amateure/Filme/Nur hier", "n.mp4", _probe("h264", 3000), covers=("Nur hier - Cover 1 - Front.jpg",))
    store = Store(tmp_path / "data")
    items = [
        {"key": "xj-236", "shop": "xjuggler", "name": "Color Climax Bestsellers Video 236", "label": "Color Climax"},
        {"key": "xj-231", "shop": "xjuggler", "name": "Color Climax Bestsellers Video 231", "label": "Color Climax"},
    ]
    store.save_wishlist("xjuggler", "a", items)
    store.save_local(col.scan(root))
    store.rebuild_index(14)
    by = {e["id"]: e for e in store.index}
    # Only a poor copy at home: still worth buying.
    assert "lokal" in by["xj-236"]["status"] and not by["xj-236"]["duplicate"]
    assert by["xj-231"]["duplicate"] and by["xj-231"]["dup_reason"] == "lokal"
    own = next(e for e in store.index if e["name"] == "Nur hier")
    assert own["status"] == ["lokal"] and own["genres"] == ["Amateure"] and own["local_images"][1] == 1

    # The owner accepts the poor copy; a new digitisation ends that verdict.
    fid = by["xj-236"]["local"][0]["id"]
    assert store.set_override(fid, "gut")
    store.rebuild_index(14)
    assert store.entry("xj-236")["duplicate"]
    (root / CCC / "Bestsellers 236" / "b.avi").write_bytes(b"new" * 999)
    store.save_local(col.scan(root))
    store.rebuild_index(14)
    assert not store.entry("xj-236")["duplicate"]
    store.close()
    # Films survive a restart.
    again = Store(tmp_path / "data")
    assert len(again.local) == 3
    again.close()


def test_matching_with_brand_and_subtitle():
    belrose = col.tokens("Belrose")
    assert col.matches(col.tokens("Bestsellers 239"), col.shop_variants("Color Climax Bestsellers Video 239"), belrose)
    assert col.matches(col.tokens("Bestsellers 239"),
                       col.shop_variants("Color Climax Bestsellers No.239 - Der Original Kult-Porno"), col.tokens("EP Video"))
    assert col.matches(col.tokens("Teenage Bestsellers 259"),
                       col.shop_variants("Blue Climax Video - Teenage Bestsellers 259"), belrose)
    assert not col.matches(col.tokens("Bestsellers 259"),
                           col.shop_variants("Blue Climax Video - Teenage Bestsellers 259"), belrose)
    # A one-word name only matches that word.
    assert col.matches(col.tokens("Hardcore"), col.shop_variants("Hardcore"), set())
    assert not col.matches(col.tokens("Hardcore"), col.shop_variants("Hardcore Teens"), col.tokens("Hardcore Teens"))


def test_kinds(tmp_path):
    root = tmp_path / "Genres"
    _film(root, "Dicke Titten/Filme/Film A", "a.mp4", _probe("h264", 3000))
    clips = _film(root, "Dicke Titten/Clips", "c1.mp4", _probe("h264", 3000))
    (clips / "c2.wmv").write_bytes(b"x")
    pics = root / "Dicke Titten" / "Bilder"
    pics.mkdir(parents=True)
    for n in range(20):
        (pics / f"{n:03}.jpg").write_bytes(b"j")
    mag = root / "eBooks" / "Klassiker" / "Supersex" / "Supersex 105"
    mag.mkdir(parents=True)
    (mag / "supersex_01.jpg").write_bytes(b"j")
    (root / "eBooks" / "Katalog - Cumshots.pdf").write_bytes(b"%PDF")
    found = {(f["kind"], f["title"]): f for f in col.scan(root)}
    assert set(found) == {("film", "Film A"), ("clip", "Dicke Titten – Clips"), ("bilder", "Dicke Titten – Bilder"),
                          ("magazin", "Supersex 105"), ("magazin", "Katalog - Cumshots")}
    clip = found[("clip", "Dicke Titten – Clips")]
    assert len(clip["videos"]) == 2 and col.rate(clip)["quality"] in ("gut", "unbekannt")
    p = found[("bilder", "Dicke Titten – Bilder")]
    assert p["pictures"] == 20 and len(p["covers"]) == col.MAX_IMAGES and col.rate(p)["quality"] is None
    assert found[("magazin", "Supersex 105")]["sub"] == "Klassiker / Supersex"

    store = Store(tmp_path / "data")
    store.save_wishlist("xjuggler", "a", [{"key": "xj-9", "shop": "xjuggler", "name": "Supersex Nr. 105", "label": "Silwa"}])
    store.save_local(list(found.values()))
    store.rebuild_index(14)
    e = store.entry("xj-9")
    assert e["kinds"] == ["magazin"] and e["duplicate"] and e["dup_reason"] == "lokal"
    assert store.local_cover(root, p["id"], 0) == pics / "000.jpg"
    store.close()


def test_site_rips_and_collections_are_clips(tmp_path):
    root = tmp_path / "Genres"
    _film(root, "Sites/xHamster/users/-gregory", "a.mp4", _probe("h264", 3000))
    _film(root, "Gesichtsbesamung/Sites/SpermCocktail", "s.mp4", _probe("h264", 3000))
    many = _film(root, "Fettes Fickfleisch/Sammlung", "1.wmv", _probe("wmv3", 2000))
    for n in range(2, 6):
        (many / f"{n}.wmv").write_bytes(b"x")
    _film(root, "Fettes Fickfleisch/unsortiert", "u.wmv", _probe("wmv3", 2000))
    _film(root, "Star-Nutten/Vivian Schmitt/Von Lust getrieben", "v.avi", _probe("mpeg4", 2000))
    _film(root, "Star-Nutten/Annette Schwarz/Filme/Der Film", "f.avi", _probe("mpeg4", 2000))
    _film(root, "Klassiker (DE 1990)/Filme/Teeny-Exzesse/Teeny-Exzesse 12", "t.avi", _probe("mpeg4", 2000))
    _film(root, "Klassiker (DE 1990)/Filme/Teeny-Exzesse/Teeny-Exzesse 12/Extras", "e.avi", _probe("mpeg4", 2000))
    _film(root, "Jungfotzen/Filme/Barely Legal/Barely Legal POV/Barely Legal POV 14", "b.avi", _probe("mpeg4", 2000))
    _film(root, "Dicke Titten/Filme/Massive Boobs/Massive Boobs 03/Massive Boobs 03", "m.mp4", _probe("h264", 2000))
    kinds = {f["path"]: f["kind"] for f in col.scan(root)}
    assert kinds == {
        "Sites/xHamster/users/-gregory": "clip",
        "Gesichtsbesamung/Sites/SpermCocktail": "clip",
        "Fettes Fickfleisch/Sammlung": "clip",
        "Fettes Fickfleisch/unsortiert": "clip",
        "Star-Nutten/Vivian Schmitt/Von Lust getrieben": "clip",  # scene variants of a performer
        "Star-Nutten/Annette Schwarz/Filme/Der Film": "film",
        "Klassiker (DE 1990)/Filme/Teeny-Exzesse/Teeny-Exzesse 12": "film",  # episode of a series
        "Klassiker (DE 1990)/Filme/Teeny-Exzesse/Teeny-Exzesse 12/Extras": "clip",
        "Jungfotzen/Filme/Barely Legal/Barely Legal POV/Barely Legal POV 14": "film",  # series in a series
        "Dicke Titten/Filme/Massive Boobs/Massive Boobs 03/Massive Boobs 03": "clip",  # copying slip
    }


def test_split_scenes_are_one_film(tmp_path):
    root = tmp_path / "Genres"
    base = "Sahnetausch/Filme/Load Sharing/Load Sharing 2 (Split Scenes)"
    for n, who in enumerate(("Gianna Michaels_Avy Scott", "Keeani Lei_Thea Marie", "Sativa Rose_Lela Star",
                             "Chayse Evans_Kristina Rose", "London Keys_Yuki Mori", "Lexi Love_Sisi Sins"), 1):
        _film(root, f"{base}/{n:03}_{who}", f"scene{n}.mp4", _probe("h264", 3000 if n != 4 else 800))
    flat = _film(root, "Sahnetausch/Filme/Cum Swapping Sluts/Cum Swapping Sluts 02 - Split Scenes", "s1.wmv",
                 _probe("wmv3", 2500), covers=("Cover - Front.jpg",))
    for n in range(2, 7):
        (flat / f"s{n}.wmv").write_bytes(b"x")
    found = {f["title"]: f for f in col.scan(root)}
    assert set(found) == {"Load Sharing 2", "Cum Swapping Sluts 02"}
    ls = found["Load Sharing 2"]
    assert ls["kind"] == "film" and len(ls["videos"]) == 6 and ls["tags"] == ["Split Scenes"]
    assert ls["videos"][0]["file"] == "001_Gianna Michaels_Avy Scott/scene1.mp4"
    assert col.rate(ls)["quality"] == "schwach"  # one weak scene counts for the film
    cs = found["Cum Swapping Sluts 02"]
    assert cs["kind"] == "film" and len(cs["videos"]) == 6 and cs["covers"] == ["Cover - Front.jpg"]
    assert col.parse_folder("DP Me 1 (HD Split Scenes)") == ("DP Me 1", None, ["HD Split Scenes"])


def test_syncback_versions_ignored(tmp_path):
    root = tmp_path / "Genres"
    _film(root, "GGG - 666 - JT - SexBox/GGG - 321 Sperma ist meins", "a.avi", _probe("mpeg4", 2000))
    _film(root, "GGG - 666 - JT - SexBox/GGG - 321 Sperma ist meins/$SBV$", "a.avi", _probe("mpeg4", 2000))
    _film(root, "X/Filme/Y (Split Scenes)/01", "s.mp4", _probe("h264", 3000))
    _film(root, "X/Filme/Y (Split Scenes)/01/$SBV$", "s.mp4", _probe("h264", 3000))
    found = col.scan(root)
    assert sorted(f["title"] for f in found) == ["GGG - 321 Sperma ist meins", "Y"]
    assert len(next(f for f in found if f["title"] == "Y")["videos"]) == 1


def test_magazine_pages(tmp_path):
    import io
    import zipfile

    from PIL import Image

    root = tmp_path / "Genres"
    mag = root / "eBooks" / "Klassiker" / "Supersex" / "Supersex 105"
    mag.mkdir(parents=True)
    for n in (10, 2, 1, 3):
        (mag / f"supersex_{n}.jpg").write_bytes(b"j")
    pages = [Image.new("RGB", (400, 600), c) for c in ("red", "green", "blue")]
    pdf = root / "eBooks" / "Heft.pdf"
    pages[0].save(pdf, "PDF", save_all=True, append_images=pages[1:])
    cbz = root / "eBooks" / "Comic.cbz"
    with zipfile.ZipFile(cbz, "w") as z:
        for n, im in ((2, pages[1]), (10, pages[2]), (1, pages[0])):
            buf = io.BytesIO()
            im.save(buf, "JPEG")
            z.writestr(f"p{n}.jpg", buf.getvalue())
    found = {f["title"]: f for f in col.scan(root)}
    assert found["Supersex 105"]["covers"] == ["supersex_1.jpg", "supersex_2.jpg"]
    assert found["Supersex 105"]["pictures"] == 4
    assert found["Heft"]["covers"] == ["#seite1", "#seite2"]
    first = Image.open(io.BytesIO(col.render_page(pdf, 1)))
    assert max(first.size) == 900 and first.getpixel((10, 10))[0] > 200  # red
    assert col.render_page(pdf, 4) is None
    second = Image.open(io.BytesIO(col.render_page(cbz, 2)))
    assert second.getpixel((10, 10))[1] > 100  # p2 is green

    store = Store(tmp_path / "data")
    store.save_local(list(found.values()))
    fid = found["Heft"]["id"]
    assert store.local_cover(root, fid, 1) == pdf and store.page_of(fid, 1) == 2
    store.close()


def test_copied_discs_are_one_film(tmp_path):
    root = tmp_path / "Genres"
    base = "Normale Fickerei/Filme/Like Sister Like Slut (BD)"
    _film(root, f"{base}/BDMV/STREAM", "00001.m2ts", _probe("h264", 20000), size=5000)
    _film(root, f"{base}/BDMV/STREAM", "00002.m2ts", _probe("h264", 300), size=100)
    _film(root, "X/Filme/DVD-Film/VIDEO_TS", "VTS_01_1.VOB", _probe("mpeg2video", 6000))
    _film(root, "Y/Filme/Cum On My Face 7/DCUM07/VIDEO_TS", "VTS_01_1.VOB", _probe("mpeg2video", 6000))
    found = {f["path"]: f for f in col.scan(root)}
    assert set(found) == {base, "X/Filme/DVD-Film", "Y/Filme/Cum On My Face 7/DCUM07"}
    wrapped = found["Y/Filme/Cum On My Face 7/DCUM07"]
    assert wrapped["kind"] == "film" and wrapped["title"] == "Cum On My Face 7"
    bd = found[base]
    assert bd["kind"] == "film" and bd["disc"] and len(bd["videos"]) == 2
    assert bd["title"] == "Like Sister Like Slut" and col.rate(bd)["quality"] == "gut"


def test_leading_zeros_do_not_count():
    assert col.matches(col.tokens("110% Natural 09"), col.shop_variants("110% Natural 9"), set())
    assert col.matches(col.tokens("Flesh Film 008"), col.shop_variants("Flesh Film No. 8"), set())
    assert not col.matches(col.tokens("Flesh Film 08"), col.shop_variants("Flesh Film No. 80"), set())


def test_mediawizz_folder_file(tmp_path):
    folder = tmp_path / "Genre" / "Filme" / "Ein Film"
    folder.mkdir(parents=True)
    for name, size in (("Gut.avi", 10), ("Defekt.avi", 20), ("Neu.avi", 30), ("Leer.avi", 40)):
        (folder / name).write_bytes(b"x" * size)
    (folder / ("Neu.avi" + col.SIDECAR)).write_text(json.dumps(
        {"schema": 1, "size": 30, "probe": _probe("h264", 1500), "decode": None}), encoding="utf-8")
    (folder / col.FOLDER_FILE).write_text("""# Written by MediaWizz
version: 1
files:
- name: "Defekt.avi"
  size: 20
  measured: "2026-12-22T12:00:00Z"
  video:
    codec: "h264"
    bitrate_kbit: 2000
  check:
    time: "2026-12-22T13:00:00Z"
    result: "damaged"
    errors: 200
    spots: 7
    messages:
    - "error: \\"bad\\" block"
- name: "GUT.avi"
  size: 10
  measured: "2026-12-22T12:00:00Z"
  duration: 60.5
  video:
    codec: "mpeg4"
    width: 640
    height: 480
    bitrate_kbit: 1800
  audio:
  - codec: "mp3"
  check:
    result: "minor"
    errors: 3
    spots: 1
- name: "Leer.avi"
  size: 40
  measured: "2026-12-22T12:00:00Z"
  error: "not a known media format"
- name: "Neu.avi"
  size: 29
  measured: "2026-12-22T12:00:00Z"
""", encoding="utf-8")
    film = col.scan(tmp_path)[0]
    vids = {v["file"]: v for v in film["videos"]}
    assert col._rate_video(vids["Gut.avi"])[0] == col.GOOD
    assert vids["Gut.avi"]["kbps"] == 1800 and vids["Gut.avi"]["audio"] == ["mp3"] and vids["Gut.avi"]["decoded"]
    assert col._rate_video(vids["Defekt.avi"]) == (col.BROKEN, "Fehler an 7 Stellen")
    assert vids["Defekt.avi"]["decode_sample"] == ['error: "bad" block']
    assert col._rate_video(vids["Leer.avi"])[0] == col.BROKEN
    assert vids["Neu.avi"]["codec"] == "h264"  # changed since: the older file still fits
    (folder / col.FOLDER_FILE).write_text("version: [", encoding="utf-8")
    assert not {v["file"]: v for v in col.scan(tmp_path)[0]["videos"]}["Gut.avi"]["checked"]


def test_mediawizz_verdicts():
    base = {"checked": True, "probe_ok": True, "codec": "h264", "kbps": 5000}
    assert col._rate_video({**base, "play_state": "ok"})[0] == col.GOOD
    assert col._rate_video({**base, "play_state": "unplayable"}) == (col.BROKEN, "nicht abspielbar")
    assert col._rate_video({**base, "play_state": "damaged", "ends_early": True, "decode_errors": 1})[1] == "endet vorzeitig"
    assert col._rate_video({**base, "corrupt": True})[0] == col.BROKEN
