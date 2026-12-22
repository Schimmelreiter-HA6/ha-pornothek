/* pornothek-karten – cover cards for wishlists, orders and bought titles. */
const VERSION = "0.8.1";
const SHOP_NAMES = { xjuggler: "xjuggler", jeedoo: "jeedoo", "openerotik.com": "OpenErotik.com", "openerotik.de": "OpenErotik.de", dorcelvision: "Dorcel Vision" };
const SITE_NAMES = { xjuggler: "xjuggler", jeedoo: "jeedoo", openerotik: "OpenErotik", dorcel: "Dorcel Vision" };
const STATUS_LABEL = { wunschliste: "Wunschliste", warenkorb: "Warenkorb", bestellt: "Bestellt", gekauft: "Gekauft", doppelt: "Doppelt", lokal: "Lokal" };
const KINDS = { film: "Filme", clip: "Clips", bilder: "Bilder", magazin: "Magazine" };
const KIND_ONE = { film: "Film", clip: "Clips", bilder: "Bilder", magazin: "Magazin" };
// Where the collection lies below the drive letter on every PC (QUATTRO E:, others S:);
// the pornothek:// handler installed on each PC picks the drive.
const WIN_BASE = "\\Dateien\\Porn\\Genres";
const winPath = (rel) => `${WIN_BASE}\\${rel.replace(/\//g, "\\")}`;
const openUrl = (rel) => `pornothek://open/${encodeURIComponent(winPath(rel))}`;
const QUALITY = { gut: "gut", schwach: "schwach", defekt: "defekt", unbekannt: "ungeprüft" };
const OE_DE_WISHLIST = "https://shop.openerotik.de/wishlist.php";
const SORTS = [
  ["date", "Neueste zuerst"],
  ["name", "Titel A–Z"],
  ["price_asc", "Preis aufsteigend"],
  ["price_desc", "Preis absteigend"],
  ["cheaper", "Am meisten gesunken"],
];

const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const eur = (v) => (v == null ? "" : v.toLocaleString("de-DE", { style: "currency", currency: "EUR" }));
const day = (iso) => {
  if (!iso) return "";
  const d = new Date(iso.length === 10 ? iso + "T12:00:00" : iso);
  return isNaN(d) ? esc(iso) : d.toLocaleDateString("de-DE", { day: "2-digit", month: "2-digit", year: "numeric" });
};
const shops = (list) => list.map((s) => SHOP_NAMES[s] || s).join(", ");

const STYLE = `
:host { display:block; --pt-img-h: 360px; }
.bar { display:flex; flex-wrap:wrap; gap:8px; align-items:center; margin:0 0 12px; }
.chips { display:flex; flex-wrap:wrap; gap:6px; }
.chip { border:1px solid var(--divider-color); background:var(--card-background-color); color:var(--primary-text-color);
  border-radius:16px; padding:5px 12px; font:inherit; font-size:14px; cursor:pointer; white-space:nowrap; }
.chip.on { background:var(--primary-color); border-color:var(--primary-color); color:var(--text-primary-color, #fff); }
.chip .n { opacity:.7; margin-left:4px; font-variant-numeric:tabular-nums; }
.grow { flex:1 1 200px; }
input, select { font:inherit; font-size:14px; padding:6px 10px; border-radius:8px; border:1px solid var(--divider-color);
  background:var(--card-background-color); color:var(--primary-text-color); }
input { width:100%; box-sizing:border-box; }
.info { color:var(--secondary-text-color); font-size:13px; margin:0 0 10px; }
.grid { display:grid; grid-template-columns:repeat(auto-fill, minmax(250px, 1fr)); gap:12px; }
.card { background:var(--card-background-color); border-radius:var(--ha-card-border-radius, 12px);
  box-shadow:var(--ha-card-box-shadow, 0 1px 3px rgba(0,0,0,.25)); border:var(--ha-card-border-width,1px) solid var(--ha-card-border-color, var(--divider-color));
  overflow:hidden; display:flex; flex-direction:column; cursor:pointer; }
.pics { position:relative; height:var(--pt-img-h); background:rgba(127,127,127,.12); display:flex; align-items:center; justify-content:center; }
.pics img { max-width:100%; max-height:100%; object-fit:contain; display:block; }
.nopic { color:var(--secondary-text-color); font-size:13px; padding:12px; text-align:center; }
.arrow { position:absolute; top:50%; transform:translateY(-50%); width:34px; height:34px; border-radius:50%; border:0;
  background:rgba(0,0,0,.45); color:#fff; font-size:20px; line-height:34px; cursor:pointer; padding:0; }
.arrow.l { left:6px; } .arrow.r { right:6px; }
.count { text-align:center; font-size:12px; color:var(--secondary-text-color); padding:4px 0 0; min-height:16px; }
.body { padding:8px 14px 14px; display:flex; flex-direction:column; gap:5px; }
.name { font-weight:600; font-size:15px; line-height:1.3; }
.meta { color:var(--secondary-text-color); font-size:13px; }
.badges { display:flex; flex-wrap:wrap; gap:5px; }
.b { font-size:12px; border-radius:10px; padding:2px 8px; background:rgba(127,127,127,.18); white-space:nowrap; }
.b.wish { background:rgba(233,30,99,.18); }
.b.ord { background:rgba(255,152,0,.22); }
.b.cart { background:rgba(33,150,243,.25); }
.b.buy { background:rgba(76,175,80,.22); }
.b.down { background:rgba(76,175,80,.35); font-weight:600; }
.b.sale { background:rgba(244,67,54,.3); font-weight:600; }
.b.dup { background:rgba(244,67,54,.55); font-weight:600; }
.b.q-gut { background:rgba(0,150,136,.35); }
.b.q-schwach { background:rgba(255,193,7,.35); }
.b.q-defekt { background:rgba(121,85,72,.5); }
.b.q-unbekannt { background:rgba(127,127,127,.25); }
.path { font-family:monospace; font-size:12px; word-break:break-all; margin:4px 0; }
.path a { margin-right:8px; }
.copy { font:inherit; font-size:12px; border:1px solid var(--divider-color); color:var(--primary-text-color); background:transparent; border-radius:10px; padding:2px 8px; cursor:pointer; }
.hits { display:grid; grid-template-columns:repeat(auto-fill, minmax(150px, 1fr)); gap:10px; margin:8px 0; }
.hit { border:1px solid var(--divider-color); border-radius:8px; padding:6px; font-size:12px; display:flex; flex-direction:column; gap:3px; }
.hit img { width:100%; aspect-ratio:5/7; object-fit:contain; background:rgba(127,127,127,.12); border-radius:4px; }
.hit .nm { font-weight:600; font-size:13px; line-height:1.25; }
.cmp { border:1px solid var(--primary-color); border-radius:8px; padding:10px; margin:8px 0; }
.crow { display:flex; flex-wrap:wrap; gap:12px; align-items:flex-start; padding:6px 0; border-bottom:1px solid var(--divider-color); }
.crow:last-of-type { border-bottom:0; }
.crow figure { margin:0; width:180px; font-size:12px; }
.crow figure img { width:100%; max-height:260px; object-fit:contain; background:rgba(127,127,127,.12); border-radius:4px; }
.crow .opts input { width:auto; margin-right:6px; }
.crow .opts label { display:flex; align-items:center; }
.crow .opts { display:flex; flex-direction:column; gap:4px; font-size:13px; min-width:200px; }
.sbar { display:flex; gap:6px; margin-top:8px; }
.sbar input { flex:1; }
.qbtn { display:flex; flex-wrap:wrap; gap:6px; margin-top:6px; }
.small { font-size:12px; color:var(--secondary-text-color); }
.rm { font:inherit; font-size:12px; border:1px solid rgba(244,67,54,.6); color:var(--primary-text-color); background:transparent; border-radius:10px; padding:3px 9px; cursor:pointer; }
.rm:hover { background:rgba(244,67,54,.2); }
.rm[disabled] { opacity:.5; cursor:wait; }
.actions { display:flex; flex-wrap:wrap; gap:5px; margin-top:4px; }
.price { font-size:14px; }
.more { display:block; margin:14px auto; }
.more[hidden] { display:none; }
.sentinel { height:1px; }
.bar[hidden] { display:none; }
/* dialog */
.dlg { position:fixed; inset:0; background:rgba(0,0,0,.6); z-index:9; display:flex; align-items:flex-start; justify-content:center; overflow:auto; }
.win { background:var(--card-background-color); color:var(--primary-text-color); width:min(1100px, 96vw); margin:2vh 0; border-radius:12px; padding:16px 20px 22px; box-sizing:border-box; }
.head { display:flex; gap:12px; align-items:flex-start; }
.head h2 { margin:0; font-size:22px; flex:1; }
.x { border:0; background:none; color:var(--primary-text-color); font-size:26px; cursor:pointer; line-height:1; }
.big { position:relative; height:70vh; margin:12px 0 0; display:flex; align-items:center; justify-content:center; background:rgba(127,127,127,.1); border-radius:8px; }
.big img { max-width:100%; max-height:100%; object-fit:contain; cursor:zoom-in; }
.col { max-width:760px; margin:0 auto; }
table { border-collapse:collapse; width:100%; font-size:14px; margin:6px 0 4px; }
td { padding:5px 8px 5px 0; vertical-align:top; border-bottom:1px solid var(--divider-color); }
td:first-child { color:var(--secondary-text-color); width:9.5em; }
h3 { margin:18px 0 6px; font-size:16px; }
.row { padding:8px 0; border-bottom:1px solid var(--divider-color); font-size:14px; line-height:1.45; }
.row:last-child { border-bottom:0; }
a { color:var(--primary-color); }
.links { display:flex; flex-wrap:wrap; gap:14px; margin-top:16px; }
.text { white-space:pre-line; font-size:14px; margin:8px 0; }
.full { position:fixed; inset:0; background:#000; z-index:10; display:flex; align-items:center; justify-content:center; }
.full img { max-width:100vw; max-height:100vh; object-fit:contain; cursor:zoom-out; }
`;

class PornothekKarten extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._f = { status: "", availability: "all", site: "all", search: "", sort: "date", genre: "all", quality: "all", kinds: [], cover: "all" };
    this._items = [];
    this._total = 0;
    this._counts = {};
    this._busy = false;
    this._ready = false;
    this._seq = 0;
  }

  setConfig(config) {
    this._config = { page_size: 40, image_height: 360, ...config };
    if (config.status) this._f.status = config.status;
    if (config.sort) this._f.sort = config.sort;
    if (config.genre) this._f.genre = config.genre;
    if (["with", "without"].includes(config.cover)) this._f.cover = config.cover;
    if (Array.isArray(config.kinds)) this._f.kinds = config.kinds.filter((k) => k in KINDS);
    this.style.setProperty("--pt-img-h", `${this._config.image_height}px`);
  }

  getCardSize() {
    return 12;
  }

  static getStubConfig() {
    return {};
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) {
      this._build();
      this._reload();
      hass.connection
        .subscribeEvents(() => this._reload(true), "pornothek_updated")
        .then((unsub) => (this._unsub = unsub))
        .catch(() => {});
    }
  }

  disconnectedCallback() {
    if (this._unsub) this._unsub();
    this._unsub = null;
    this._hass = null; // re-subscribe when attached again
    if (this._io) this._io.disconnect();
  }

  _build() {
    const root = this.shadowRoot;
    root.innerHTML = `<style>${STYLE}</style>
      <div class="bar"><div class="chips" id="status"></div></div>
      <div class="bar"><div class="chips" id="avail"></div></div>
      <div class="bar" id="localbar"><div class="chips" id="kinds"></div><select id="genre"></select><div class="chips" id="quality"></div><div class="chips" id="cover"></div></div>
      <div class="bar">
        <div class="grow"><input id="search" type="search" placeholder="Titel, Label, Darsteller suchen"></div>
        <select id="site"><option value="all">Alle Shops</option>${Object.entries(SITE_NAMES).map(([k, v]) => `<option value="${k}">${v}</option>`).join("")}</select>
        <select id="sort">${SORTS.map(([k, v]) => `<option value="${k}">${v}</option>`).join("")}</select>
      </div>
      <p class="info" id="info"></p>
      <div class="grid" id="grid"></div>
      <div class="sentinel" id="sentinel"></div>
      <button class="chip more" id="more" hidden>Weitere laden</button>
      <div id="overlay"></div>`;
    const $ = (id) => root.getElementById(id);
    $("site").value = this._f.site;
    $("sort").value = this._f.sort;
    let timer;
    $("search").addEventListener("input", (e) => {
      clearTimeout(timer);
      // Read the value now: inside a shadow root the event's target is cleared
      // once dispatch is over, so it is gone when the timer fires.
      const value = e.target.value;
      timer = setTimeout(() => this._set({ search: value }), 300);
    });
    $("site").addEventListener("change", (e) => this._set({ site: e.target.value }));
    $("sort").addEventListener("change", (e) => this._set({ sort: e.target.value }));
    $("genre").addEventListener("change", (e) => this._set({ genre: e.target.value }));
    $("more").addEventListener("click", () => this._load());
    this._io = new IntersectionObserver((entries) => {
      if (entries.some((e) => e.isIntersecting)) this._load();
    }, { rootMargin: "600px" });
    this._io.observe($("sentinel"));
    this._ready = true;
  }

  _set(change) {
    Object.assign(this._f, change);
    if (change.status !== undefined && !["", "wunschliste"].includes(change.status)) this._f.availability = "all";
    if (change.status !== undefined && change.status !== "lokal") Object.assign(this._f, { genre: "all", quality: "all", cover: "all" });
    this._reload();
  }

  _query(offset, limit) {
    const f = this._f;
    return this._hass.connection.sendMessagePromise({
      type: "pornothek/titles",
      status: f.status && f.status !== "doppelt" ? [f.status] : [],
      duplicates: f.status === "doppelt",
      availability: f.availability,
      site: f.site,
      search: f.search,
      genre: f.genre,
      kinds: f.status === "lokal" ? f.kinds : [],
      quality: f.quality,
      cover: f.status === "lokal" ? f.cover : "all",
      sort: f.sort,
      offset,
      limit,
    });
  }

  async _reload(keep = false) {
    if (!this._hass || !this._ready) return;
    const seq = ++this._seq;
    const limit = keep ? Math.max(this._items.length, this._config.page_size) : this._config.page_size;
    try {
      const res = await this._query(0, Math.min(limit, 200));
      if (seq !== this._seq) return;
      this._items = res.items;
      this._total = res.total;
      this._counts = res.counts;
      this._renderBars();
      const grid = this.shadowRoot.getElementById("grid");
      grid.innerHTML = "";
      res.items.forEach((it) => grid.appendChild(this._card(it)));
      this._after();
    } catch (err) {
      this.shadowRoot.getElementById("info").textContent = `Fehler: ${err.message || err.code || err}`;
    }
  }

  async _load() {
    if (this._busy || !this._hass || this._items.length >= this._total) return;
    this._busy = true;
    const seq = this._seq;
    try {
      const res = await this._query(this._items.length, this._config.page_size);
      if (seq !== this._seq) return;
      const grid = this.shadowRoot.getElementById("grid");
      res.items.forEach((it) => grid.appendChild(this._card(it)));
      this._items = this._items.concat(res.items);
      this._total = res.total;
      this._after();
    } finally {
      this._busy = false;
    }
  }

  _after() {
    const r = this.shadowRoot;
    r.getElementById("info").textContent = this._total
      ? `${this._total} Titel${this._items.length < this._total ? ` · ${this._items.length} angezeigt` : ""}`
      : "Keine Titel gefunden.";
    r.getElementById("more").hidden = this._items.length >= this._total;
  }

  _renderBars() {
    const r = this.shadowRoot;
    const c = this._counts || {};
    const chip = (group, val, label, n) =>
      `<button class="chip ${this._f[group] === val ? "on" : ""}" data-g="${group}" data-v="${val}">${label}<span class="n">${n ?? ""}</span></button>`;
    r.getElementById("status").innerHTML =
      chip("status", "", "Alle", c.all) +
      chip("status", "wunschliste", "Wunschliste", c.wunschliste) +
      chip("status", "warenkorb", "Warenkorb", c.warenkorb) +
      chip("status", "bestellt", "Bestellt", c.bestellt) +
      chip("status", "gekauft", "Gekauft", c.gekauft) +
      chip("status", "doppelt", "Doppelt", c.doppelt) +
      chip("status", "lokal", "Lokal", c.lokal);
    const lb = r.getElementById("localbar");
    lb.hidden = this._f.status !== "lokal";
    if (!lb.hidden) {
      const g = c.genres || {};
      const sel = r.getElementById("genre");
      sel.innerHTML = `<option value="all">Alle Genres</option>` +
        Object.entries(g).map(([k, n]) => `<option value="${esc(k)}">${esc(k)} (${n})</option>`).join("");
      if (this._f.genre !== "all" && !(this._f.genre in g))
        sel.insertAdjacentHTML("beforeend", `<option value="${esc(this._f.genre)}">${esc(this._f.genre)} (0)</option>`);
      sel.value = this._f.genre;
      const kc = c.kinds || {};
      r.getElementById("kinds").innerHTML = Object.entries(KINDS).map(([k, v]) =>
        `<button class="chip ${this._f.kinds.includes(k) ? "on" : ""}" data-kind="${k}">${v}<span class="n">${kc[k] ?? ""}</span></button>`).join("");
      r.querySelectorAll(".chip[data-kind]").forEach((b) =>
        b.addEventListener("click", () => {
          const k = b.dataset.kind;
          const on = this._f.kinds.includes(k) ? this._f.kinds.filter((x) => x !== k) : [...this._f.kinds, k];
          this._set({ kinds: on });
        })
      );
      const cv = c.cover || {};
      r.getElementById("cover").innerHTML =
        chip("cover", "all", "Cover egal", cv.all) + chip("cover", "with", "Mit Cover", cv.with) + chip("cover", "without", "Ohne Cover", cv.without);
      const q = c.quality || {};
      r.getElementById("quality").innerHTML =
        chip("quality", "all", "Jede Qualität", q.all) +
        Object.entries(QUALITY).map(([k, v]) => chip("quality", k, v[0].toUpperCase() + v.slice(1), q[k])).join("");
    }
    const showAvail = ["", "wunschliste"].includes(this._f.status);
    const av = r.getElementById("avail");
    av.parentElement.hidden = !showAvail;
    av.innerHTML = showAvail
      ? chip("availability", "all", this._f.status ? "Alle" : "Wunschliste: alle", c.wish_all) +
        chip("availability", "available", "Zu haben", c.available) +
        chip("availability", "cheaper", "Günstiger", c.cheaper) +
        chip("availability", "waiting", "Ohne Angebot", c.waiting)
      : "";
    r.querySelectorAll(".chip[data-g]").forEach((b) =>
      b.addEventListener("click", () => this._set({ [b.dataset.g]: b.dataset.v }))
    );
  }

  _slideshow(box, urls, counter, onClick) {
    let i = 0;
    const show = () => {
      box.querySelector("img").src = urls[i];
      if (counter) counter.textContent = urls.length > 1 ? `${i + 1} / ${urls.length}` : "";
    };
    box.innerHTML = `<img alt="" loading="lazy">`;
    if (urls.length > 1) {
      for (const [cls, step, sym] of [["l", -1, "‹"], ["r", 1, "›"]]) {
        const b = document.createElement("button");
        b.className = `arrow ${cls}`;
        b.textContent = sym;
        b.addEventListener("click", (e) => {
          e.stopPropagation();
          i = (i + step + urls.length) % urls.length;
          show();
        });
        box.appendChild(b);
      }
      let x0 = null;
      box.addEventListener("touchstart", (e) => (x0 = e.touches[0].clientX), { passive: true });
      box.addEventListener("touchend", (e) => {
        if (x0 === null) return;
        const dx = e.changedTouches[0].clientX - x0;
        x0 = null;
        if (Math.abs(dx) > 40) {
          i = (i + (dx < 0 ? 1 : -1) + urls.length) % urls.length;
          show();
        }
      });
    }
    if (onClick) box.querySelector("img").addEventListener("click", (e) => { e.stopPropagation(); onClick(i); });
    show();
    return { get index() { return i; }, go(n) { i = (n + urls.length) % urls.length; show(); } };
  }

  _badges(it) {
    const out = [];
    if (it.duplicate) out.push(`<span class="b dup">${it.dup_reason === "lokal" ? "Doppelt · schon lokal" : "Doppelt"}</span>`);
    if (it.local_quality) out.push(`<span class="b q-${it.local_quality}">Lokal · ${QUALITY[it.local_quality]}</span>`);
    (it.kinds || []).filter((k) => k !== "film").forEach((k) => out.push(`<span class="b">${KIND_ONE[k]}</span>`));
    if (it.status.includes("wunschliste")) {
      out.push(`<span class="b wish">♥ ${esc(shops(it.wish_shops))}</span>`);
      if (it.cheaper_by && it.available) out.push(`<span class="b down">−${eur(it.cheaper_by)}</span>`);
      if (it.sale && it.available) out.push(`<span class="b sale">Sale</span>`);
    }
    if (it.status.includes("warenkorb")) out.push(`<span class="b cart">Warenkorb${it.cart_shops.length ? " · " + esc(shops(it.cart_shops)) : ""}</span>`);
    if (it.status.includes("bestellt")) {
      const t = it.in_transit.find((x) => x.shipped_on);
      out.push(
        t
          ? `<span class="b ord">Versendet ${day(t.shipped_on)}${t.carrier ? " · " + esc(t.carrier) : ""}</span>`
          : `<span class="b ord">Bestellt</span>`
      );
    }
    if (it.status.includes("gekauft")) out.push(`<span class="b buy">Gekauft ${day(it.bought_on)}${it.buy_shops.length ? " · " + esc(shops(it.buy_shops)) : ""}</span>`);
    else if (it.ordered_on && !it.status.includes("bestellt")) out.push(`<span class="b buy">Schon bestellt ${day(it.ordered_on)}</span>`);
    return out.join("");
  }

  _card(it) {
    const el = document.createElement("div");
    el.className = "card";
    const price = it.status.includes("wunschliste")
      ? it.available
        ? `ab ${eur(it.min_price)}`
        : "Zurzeit kein Angebot"
      : it.status.includes("warenkorb") && it.cart_price
        ? eur(it.cart_price)
        : "";
    el.innerHTML = `
      <div class="pics"></div><div class="count"></div>
      <div class="body">
        <div class="name">${esc(it.name)}</div>
        <div class="meta">${esc([it.label, it.medium].filter(Boolean).join(" · "))}</div>
        ${(it.genres || []).length ? `<div class="meta">${esc(it.genres.join(", "))}${it.year ? " · " + esc(it.year) : ""}</div>` : ""}
        ${it.actors ? `<div class="meta">${esc(it.actors)}</div>` : ""}
        ${price ? `<div class="price">${price}</div>` : ""}
        <div class="badges">${this._badges(it)}</div>
        ${it.duplicate && (it.removable || []).length ? `<div class="actions">${it.removable.map(([shop, key]) =>
          `<button class="rm" data-shop="${esc(shop)}" data-key="${esc(key)}">♥ entfernen · ${esc(SHOP_NAMES[shop] || shop)}</button>`).join("")}</div>` : ""}
      </div>`;
    const pics = el.querySelector(".pics");
    if (it.image_urls.length) this._slideshow(pics, it.image_urls, el.querySelector(".count"));
    else pics.innerHTML = it.status.length === 1 && it.status[0] === "lokal"
      ? `<div class="nopic">Kein Cover im Ordner</div>`
      : `<div class="nopic">${esc(it.medium || "")}<br>Cover wird noch geladen</div>`;
    if (!it.image_urls.length && it.status.length === 1 && (it.kinds || []).includes("clip")) pics.innerHTML = `<div class="nopic">Clips ohne Vorschaubild</div>`;
    el.querySelectorAll(".rm").forEach((b) =>
      b.addEventListener("click", (e) => {
        e.stopPropagation();
        this._remove(it.name, b.dataset.key, b.dataset.shop, b);
      })
    );
    el.addEventListener("click", () => this._open(it.id));
    return el;
  }

  async _remove(name, key, shop, btn) {
    const where = SHOP_NAMES[shop] || shop;
    if (!window.confirm(`„${name}“ von der Wunschliste bei ${where} entfernen?`)) return false;
    btn.disabled = true;
    try {
      await this._hass.connection.sendMessagePromise({ type: "pornothek/remove_wish", title_key: key, shop });
      this._reload(true);
      return true;
    } catch (err) {
      btn.disabled = false;
      window.alert(`Entfernen bei ${where} hat nicht geklappt: ${err.message || err.code || err}`);
      return false;
    }
  }

  _localRow(f) {
    const mins = (s) => (s ? `${Math.round(s / 60)} min` : "");
    const all = f.videos || [];
    const vids = all.slice(0, 40).map((v) => {
      const facts = v.checked
        ? [v.width && v.height ? `${v.width}×${v.height}` : "", v.codec, v.kbps ? `${v.kbps} kbit/s` : "", mins(v.duration),
           v.decoded ? (v.decode_errors ? `${v.decode_errors} Fehler` : "fehlerfrei") : "Fehlerprüfung ausstehend"]
        : ["noch nicht geprüft"];
      return `<div class="small">${esc(v.file)}${v.upscaled ? " (KI-Hochskalierung)" : ""}: ${esc(facts.filter(Boolean).join(" · "))}
        ${(v.decode_sample || []).length ? `<br>${v.decode_sample.map(esc).join("<br>")}` : ""}</div>`;
    }).join("") + (all.length > 40 ? `<div class="small">… und ${all.length - 40} weitere</div>` : "") +
      (f.pictures ? `<div class="small">${f.pictures} Bilder</div>` : "");
    const admin = this._hass.user && this._hass.user.is_admin;
    const btn = (v, label) => `<button class="rm qset" data-film="${esc(f.id)}" data-v="${v}">${label}</button>`;
    return `<div class="row">${f.kind && f.kind !== "film" ? esc(KIND_ONE[f.kind]) + " · " : ""}<b>${esc(f.genre)}</b>${f.sub ? " · " + esc(f.sub) : ""} · ${esc(f.folder)}<br>
      ${f.quality ? `<span class="b q-${f.quality}">${QUALITY[f.quality]}</span> ${esc(f.reason || "")}` : `<span class="b">${KIND_ONE[f.kind] || ""}</span>`}
      ${f.override ? ` · von dir festgelegt (automatisch: ${QUALITY[f.auto_quality]})` : ""}
      ${f.scenes ? ` · in ${f.video_count || (f.videos || []).length} Szenen zerlegt` : ""}
      ${f.decode_pending ? ` · Fehlerprüfung ausstehend` : ""}
      ${f.path ? `<div class="path"><a href="${esc(openUrl(f.path))}" title="Im Explorer öffnen">📂 ${esc(winPath(f.path))}</a><button class="copy" data-path="${esc(winPath(f.path))}">Pfad kopieren</button></div>` : ""}
      ${vids}
      <div class="qbtn"><button class="copy srch" data-film="${esc(f.id)}" data-q="${esc(f.title || f.folder)}">In den Shops suchen</button>${
        admin && !f.single_file && ["film", "magazin"].includes(f.kind || "film")
          ? `<button class="copy srch" data-film="${esc(f.id)}" data-q="${esc(f.title || f.folder)}" data-cover="1">Cover aus Shop holen</button>` : ""}${
        admin && all.length ? `<button class="copy chk" data-film="${esc(f.id)}" title="MediaWizz spielt den Film als Nächstes vollständig durch und sucht Fehler">Fehlerprüfung</button>` : ""}</div>
      <div class="search" data-film="${esc(f.id)}"></div>
      ${admin && f.quality ? `<div class="qbtn">${f.override !== "gut" ? btn("gut", "Fassung genügt") : ""}${f.override !== "schwach" ? btn("schwach", "Bessere Fassung gesucht") : ""}${f.override ? btn("auto", "Automatisch bewerten") : ""}</div>` : ""}</div>`;
  }

  _searchPanel(box, film, query, coverMode, done) {
    const admin = this._hass.user && this._hass.user.is_admin;
    const canCover = admin && !film.single_file && ["film", "magazin"].includes(film.kind || "film");
    box.innerHTML = `<div class="sbar"><input type="search" value="${esc(query)}"><button class="copy go">Suchen</button></div>
      <div class="small info"></div><div class="hits"></div>`;
    const input = box.querySelector("input");
    const info = box.querySelector(".info");
    const list = box.querySelector(".hits");
    const run = async () => {
      info.textContent = "Suche in den Shops …";
      list.innerHTML = "";
      let res;
      try {
        res = await this._hass.connection.sendMessagePromise({ type: "pornothek/search", query: input.value });
      } catch (err) {
        info.textContent = `Suche fehlgeschlagen: ${err.message || err.code || err}`;
        return;
      }
      const hits = coverMode ? res.hits.filter((h) => h.can_cover) : res.hits;
      info.textContent = hits.length
        ? `${hits.length} Treffer${coverMode ? " mit Cover" : ""}`
        : "Keine Treffer – Suchbegriff kürzen oder anders schreiben.";
      list.innerHTML = hits.map((h, i) => `<div class="hit">
          ${h.image ? `<img src="${esc(h.image)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : ""}
          <div class="nm">${esc(h.name)}</div>
          <div>${esc([SHOP_NAMES[h.shop] || h.shop, h.label].filter(Boolean).join(" · "))}</div>
          ${h.price ? `<div>ab ${eur(h.price)}</div>` : ""}
          ${h.status.length ? `<div>${h.status.map((s) => `<span class="b">${esc(STATUS_LABEL[s] || s)}</span>`).join(" ")}</div>` : ""}
          <a href="${esc(h.url)}" target="_blank" rel="noopener">Im Shop öffnen</a>
          ${admin && !h.status.includes("wunschliste") ? `<button class="copy wish" data-i="${i}">♥ Auf die Wunschliste</button>` : ""}
          ${canCover && h.can_cover ? `<button class="copy take" data-i="${i}">Cover übernehmen</button>` : ""}
        </div>`).join("");
      list.querySelectorAll(".wish").forEach((b) =>
        b.addEventListener("click", async () => {
          const h = hits[+b.dataset.i];
          b.disabled = true;
          try {
            await this._hass.connection.sendMessagePromise({ type: "pornothek/add_wish", key: h.key, price: h.price });
            b.textContent = "♥ Gemerkt";
          } catch (err) {
            b.disabled = false;
            window.alert(`Merken bei ${SHOP_NAMES[h.shop] || h.shop} hat nicht geklappt: ${err.message || err.code || err}`);
          }
        })
      );
      list.querySelectorAll(".take").forEach((b) =>
        b.addEventListener("click", async () => {
          const h = hits[+b.dataset.i];
          b.disabled = true;
          let plan;
          try {
            plan = (await this._hass.connection.sendMessagePromise({ type: "pornothek/cover_preview", film: film.id, key: h.key })).covers;
          } catch (err) {
            b.disabled = false;
            window.alert(`Cover aus ${SHOP_NAMES[h.shop] || h.shop} nicht verfügbar: ${err.message || err.code || err}`);
            return;
          }
          b.disabled = false;
          this._coverCompare(box, film, h, plan, done);
        })
      );
    };
    box.querySelector(".go").addEventListener("click", run);
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") run(); });
    run();
  }

  _coverCompare(box, film, hit, plan, done) {
    box.querySelector(".cmp")?.remove();
    const cmp = document.createElement("div");
    cmp.className = "cmp";
    cmp.innerHTML = `<b>Cover von ${esc(SHOP_NAMES[hit.shop] || hit.shop)}: ${esc(hit.name)}</b>` +
      plan.map((c, i) => `<div class="crow">
        <figure><img src="${esc(c.url)}" alt="" referrerpolicy="no-referrer"><figcaption>Shop · ${esc(c.role)}</figcaption></figure>
        ${c.existing ? `<figure>${c.existing_url ? `<img src="${esc(c.existing_url)}" alt="">` : ""}<figcaption>Vorhanden · ${esc(c.existing)}</figcaption></figure>` : ""}
        <div class="opts">${c.existing
          ? `<label><input type="radio" name="c${i}" value="keep" checked> Vorhandenes behalten</label>
             <label><input type="radio" name="c${i}" value="shop"> Durch Shop-Bild ersetzen</label>`
          : `<label><input type="checkbox" name="c${i}" checked> Übernehmen als „${esc(c.file)}“</label>`}</div></div>`).join("") +
      `<div class="qbtn"><button class="copy save">Speichern</button><button class="copy cancel">Abbrechen</button></div>`;
    box.insertBefore(cmp, box.querySelector(".hits"));
    cmp.scrollIntoView({ block: "nearest" });
    cmp.querySelector(".cancel").addEventListener("click", () => cmp.remove());
    cmp.querySelector(".save").addEventListener("click", async (e) => {
      const roles = plan.filter((c, i) => {
        const el = c.existing ? cmp.querySelector(`input[name="c${i}"]:checked`) : cmp.querySelector(`input[name="c${i}"]`);
        return c.existing ? el && el.value === "shop" : el && el.checked;
      }).map((c) => c.role);
      if (!roles.length) {
        cmp.remove();
        return;
      }
      e.target.disabled = true;
      try {
        const r = await this._hass.connection.sendMessagePromise({ type: "pornothek/fetch_covers", film: film.id, key: hit.key, roles });
        window.alert(r.written.length ? `Im Filmordner gespeichert:\n${r.written.join("\n")}` : "Kein Bild geladen.");
        if (r.written.length) done();
      } catch (err) {
        e.target.disabled = false;
        window.alert(`Cover holen hat nicht geklappt: ${err.message || err.code || err}`);
      }
    });
  }

  async _open(id) {
    let d;
    try {
      d = await this._hass.connection.sendMessagePromise({ type: "pornothek/title", title_key: id });
    } catch (err) {
      return;
    }
    const ov = this.shadowRoot.getElementById("overlay");
    const facts = [
      ["Label", d.label], ["Auch als", (d.aliases || []).join(" · ")], ["Format", d.medium], ["Darsteller", d.actors], ["Regie", d.director],
      ["Laufzeit", d.runtime], ["Erschienen", d.release && /^\d{4}-\d{2}-\d{2}$/.test(d.release) ? day(d.release) : d.release],
      ["Genre", d.genre], ["Sprache", d.language], ["Land", d.country], ["EAN", d.ean],
    ].filter(([, v]) => v);
    const wish = d.wishlist.map((w) => `<div class="row"><b>${esc(SHOP_NAMES[w.shop] || w.shop)}</b> · gemerkt ${day(w.added)}<br>
        ${w.available ? `ab <b>${eur(w.min_price)}</b>${w.price_new ? ` · neu ${eur(w.price_new)}` : ""}${w.price_used ? ` · gebraucht ${eur(w.price_used)}` : ""}` : "Zurzeit kein Angebot"}
        ${w.cheaper_by && w.available ? ` · <b>${eur(w.cheaper_by)} günstiger</b>` : ""}
        ${w.wish_price ? ` · Wunschpreis ${eur(w.wish_price)}` : ""}
        ${w.ordered_on ? `<br>Schon bestellt am ${day(w.ordered_on)}` : ""}
        <div class="actions">${w.removable
          ? `<button class="rm" data-shop="${esc(w.shop)}" data-key="${esc(w.title_key)}">Von dieser Wunschliste entfernen</button>`
          : w.shop === "openerotik.de" ? `<a href="${OE_DE_WISHLIST}" target="_blank" rel="noopener">Auf OpenErotik.de entfernen</a>` : ""}</div></div>`).join("");
    const cart = d.cart.map((c) => `<div class="row"><b>${esc(SHOP_NAMES[c.shop] || c.shop)}</b> · ${c.qty > 1 ? c.qty + " × " : ""}${eur(c.price)}</div>`).join("");
    const buys = d.purchases.map((p) => p.medium === "VOD" ? `<div class="row"><b>${esc(SHOP_NAMES[p.shop] || SITE_NAMES[p.site] || p.site)}</b> · gekauft, ${esc(p.status || "zum Herunterladen")}</div>` : `<div class="row"><b>${esc(SHOP_NAMES[p.shop] || SITE_NAMES[p.site] || p.site)}</b> · Bestellung ${esc(p.order_no)} vom ${day(p.order_date)}
        ${p.invoice_url ? ` · <a href="${esc(p.invoice_url)}" target="_blank" rel="noopener">Rechnung</a>` : ""}<br>
        ${p.qty > 1 ? p.qty + " × " : ""}${eur(p.price)}${p.condition ? " · " + esc(p.condition) : ""}${p.seller ? " · " + esc(p.seller) : ""}<br>
        ${p.cancelled ? "Storniert" : p.shipped ? `Versendet${p.shipped_on ? " am " + day(p.shipped_on) : ""}${p.carrier ? " · " + esc(p.carrier) : ""}` : esc(p.status || "Offen")}
        ${p.tracking ? ` · ${p.tracking_url ? `<a href="${esc(p.tracking_url)}" target="_blank" rel="noopener">${esc(p.tracking)}</a>` : esc(p.tracking)}` : ""}</div>`).join("");
    ov.innerHTML = `<div class="dlg"><div class="win">
        <div class="head"><h2>${esc(d.name || "#" + d.id)}</h2><button class="x" title="Schließen">×</button></div>
        ${d.image_urls.length ? `<div class="big"></div><div class="count"></div>` : ""}
        <div class="col">
          ${facts.length ? `<table>${facts.map(([k, v]) => `<tr><td>${k}</td><td>${esc(v)}</td></tr>`).join("")}</table>` : ""}
          ${d.text ? `<div class="text">${esc(d.text)}</div>` : ""}
          ${wish ? `<h3>Wunschliste</h3>${wish}` : ""}
          ${cart ? `<h3>Warenkorb</h3>${cart}` : ""}
          ${buys ? `<h3>Bestellungen</h3>${buys}` : ""}
          ${(d.local || []).length ? `<h3>In der Sammlung</h3>${d.local.map((f) => this._localRow(f)).join("")}` : ""}
          <div class="links">${Object.entries(d.links).map(([s, u]) => `<a href="${esc(u)}" target="_blank" rel="noopener">Auf ${esc(SHOP_NAMES[s] || s)} ansehen</a>`).join("")}</div>
        </div></div></div>`;
    const close = () => {
      ov.innerHTML = "";
      document.removeEventListener("keydown", onKey);
    };
    let show = null;
    const full = (start) => {
      const fs = document.createElement("div");
      fs.className = "full";
      fs.innerHTML = `<img alt="">`;
      let i = start;
      const img = fs.querySelector("img");
      const draw = () => (img.src = d.image_urls[i]);
      fs.addEventListener("click", () => fs.remove());
      fs._step = (n) => { i = (i + n + d.image_urls.length) % d.image_urls.length; draw(); };
      let x0 = null;
      fs.addEventListener("touchstart", (e) => (x0 = e.touches[0].clientX), { passive: true });
      fs.addEventListener("touchend", (e) => {
        if (x0 === null) return;
        const dx = e.changedTouches[0].clientX - x0;
        x0 = null;
        if (Math.abs(dx) > 40) { e.preventDefault(); fs._step(dx < 0 ? 1 : -1); }
      });
      draw();
      ov.appendChild(fs);
    };
    const onKey = (e) => {
      const fs = ov.querySelector(".full");
      if (e.key === "Escape") (fs ? fs.remove() : close());
      else if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
        const n = e.key === "ArrowRight" ? 1 : -1;
        if (fs) fs._step(n);
        else if (show) show.go(show.index + n);
      }
    };
    document.addEventListener("keydown", onKey);
    ov.querySelector(".x").addEventListener("click", close);
    ov.querySelector(".dlg").addEventListener("click", (e) => { if (e.target.classList.contains("dlg")) close(); });
    ov.querySelectorAll(".win .srch").forEach((btn) =>
      btn.addEventListener("click", () => {
        const box = ov.querySelector(`.search[data-film="${btn.dataset.film}"]`);
        const film = (d.local || []).find((f) => f.id === btn.dataset.film) || {};
        this._searchPanel(box, film, btn.dataset.q, !!btn.dataset.cover, () => { close(); this._open(id); this._reload(true); });
      })
    );
    ov.querySelectorAll(".win .copy:not(.srch):not(.chk)").forEach((btn) =>
      btn.addEventListener("click", async () => {
        const text = btn.dataset.path;
        try {
          await navigator.clipboard.writeText(text);
        } catch (err) {
          const ta = document.createElement("textarea");
          ta.value = text;
          ov.appendChild(ta);
          ta.select();
          document.execCommand("copy");
          ta.remove();
        }
        btn.textContent = "Kopiert";
        setTimeout(() => (btn.textContent = "Pfad kopieren"), 1500);
      })
    );
    ov.querySelectorAll(".win .chk").forEach((btn) =>
      btn.addEventListener("click", async () => {
        btn.disabled = true;
        btn.textContent = "Wird angemeldet …";
        try {
          const r = await this._hass.connection.sendMessagePromise({ type: "pornothek/check_film", film: btn.dataset.film });
          btn.textContent = r.files === 1 ? "Wird als Nächstes geprüft" : `${r.files} Dateien werden als Nächstes geprüft`;
        } catch (err) {
          btn.disabled = false;
          btn.textContent = "Fehlerprüfung";
          window.alert(`Die Prüfung ließ sich nicht anmelden: ${err.message || err.code || err}`);
        }
      })
    );
    ov.querySelectorAll(".win .qset").forEach((btn) =>
      btn.addEventListener("click", async () => {
        btn.disabled = true;
        try {
          await this._hass.connection.sendMessagePromise({ type: "pornothek/local_quality", film: btn.dataset.film, value: btn.dataset.v });
          close();
          this._open(id);
          this._reload(true);
        } catch (err) {
          btn.disabled = false;
          window.alert(`Speichern hat nicht geklappt: ${err.message || err.code || err}`);
        }
      })
    );
    ov.querySelectorAll(".win .rm").forEach((btn) =>
      btn.addEventListener("click", async () => {
        if (await this._remove(d.name, btn.dataset.key, btn.dataset.shop, btn)) {
          close();
          this._open(id);
        }
      })
    );
    const big = ov.querySelector(".big");
    if (big) show = this._slideshow(big, d.image_urls, ov.querySelector(".win > .count"), (i) => full(i));
  }
}

if (!customElements.get("pornothek-karten")) {
  customElements.define("pornothek-karten", PornothekKarten);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "pornothek-karten",
    name: "Pornothek",
    description: "Wunschliste, Warenkorb, Bestellungen, gekaufte Titel und die eigene Filmsammlung mit Covern",
  });
  console.info(`%c PORNOTHEK-KARTEN ${VERSION} `, "background:#c2185b;color:#fff");
}
