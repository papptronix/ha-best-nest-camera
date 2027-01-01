// Best Nest Camera history card: the Nest camera events Best Nest Camera recorded, with their clips, laid out like the Nest app's event
// list: the clip on top, a "Today" day picker and a filter button under it, then one rounded card per event (square
// picture, "Person · <zone>", "3:06 PM · 17 sec"; on a day with more than one camera the camera comes first).
// The square picture moves: the add-on's preview.sh makes a 1.5 s loop of the moment with the most movement, cropped to
// a square that follows it (the still when nothing moved). While a clip plays, a yellow box follows what moved in it
// (the add-on's boxes.sh saves where things moved 4 times a second, .boxes.svg; the card draws the box every frame).
// Files: the media folder local/<root>/<YYYY-MM-DD>/, named
//   <HHMMSS>.<stream>.<kinds>.<zones>.<late s>.<length s>.<m1|m0>.{jpg,mp4,nest.mp4,webp,boxes.svg,nest.boxes.svg}
// A day is one media_source/browse_media call; pictures and clips load through signed paths (behind Home Assistant's
// login). <sensor> changes whenever the add-on adds a file, and the card refreshes that day; its `recording` says what is
// being recorded right now: listed at once ("Recording…"), until its files are there. A tap on it shows that camera live.
// A camera's own timeline: with a camera picked (its chip, or <url_path>?camera=<stream>) the player shows that camera
// live (when the WebRTC Camera card is installed) until an event is tapped. &day=<YYYY-MM-DD>&event=<file base> opens
// one event.
// Config (all optional; the Best Nest Camera integration supplies them, best_nest/config): root, sensor, keep_days, cameras
// {stream: name} (filter order), zones {file slug: Nest's zone name} (filter order), live {stream: webrtc-camera card
// config}, fill (the card fills the screen, the list scrolls), scope (when it records, shown under the list),
// url_path (the page the card lives on, for links).

// The address the app opened at: a camera opened straight from a notification has nothing before it to go back to.
const BN_FIRST_URL = location.href;
const FILE_RE = /^(\d{2})(\d{2})(\d{2})\.([a-z0-9_]+)\.([a-z,]+)\.([A-Za-z0-9,-]+)\.(\d+)\.(\d+)\.(m[01])\.(jpg|mp4|nest\.mp4|webp|boxes\.svg|nest\.boxes\.svg)$/;
const DAY_RE = /^\d{4}-\d{2}-\d{2}$/;
const PRIORITY = ["ring", "person", "open", "unlock", "motion", "sound", "test"];
const GROUP = { ring: "ring", person: "person", open: "door", unlock: "door", motion: "other", sound: "other", test: "other" };
const GROUP_ORDER = ["person", "ring", "door", "other"];
const GROUP_LABEL = { person: "People", ring: "Doorbell", door: "Doors", other: "Motion & sound" };
const signed = new Map();   // media path -> {path, exp}; kept for the app session, so pictures come from the browser cache
const dayCache = new Map(); // "<root>/<day>" -> items

// The WebRTC Camera card (a dashboard resource, from HACS) loaded on pages that aren't dashboards. Resolves either way,
// within 6 s; once per app session.
let rtcLoad = null;
const loadWebrtcCard = (hass) => rtcLoad || (rtcLoad = (async () => {
  if (customElements.get("webrtc-camera")) return true;
  try {
    const res = await hass.callWS({ type: "lovelace/resources" });
    const r = (res || []).find((x) => /webrtc-camera\.js/.test(x.url || ""));
    if (!r) return false;
    const url = new URL(r.url, location.origin).href;
    if (r.type === "js") {
      await new Promise((ok) => { const el = document.createElement("script"); el.src = url; el.onload = el.onerror = ok; document.head.appendChild(el); });
    } else {
      await import(url);
    }
    await Promise.race([customElements.whenDefined("webrtc-camera"), new Promise((ok) => setTimeout(ok, 6000))]);
  } catch (e) { /* no resources (YAML dashboards) or not loadable: Home Assistant's own player */ }
  return !!customElements.get("webrtc-camera");
})());

const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const words = (slug) => slug.replace(/-/g, " ");
const dur = (s) => (s >= 60 ? `${Math.floor(s / 60)} min${s % 60 ? ` ${s % 60} sec` : ""}` : `${s} sec`);
const timeOf = (d, sec) => d.toLocaleTimeString([], sec ? { hour: "numeric", minute: "2-digit", second: "2-digit" } : { hour: "numeric", minute: "2-digit" });
const NOZONE = "-";   // the zone filter's "outside every zone"
const EXT_KEY = { "nest.mp4": "nest", "boxes.svg": "boxes", "nest.boxes.svg": "nestboxes" };

// The box at time t of a clip, from its moments [[t, x1, y1, x2, y2], ...] (fractions of the picture): between two
// moments at most 0.75 s apart, interpolated; held 0.5 s after the last one; from 1/8 s before the first. Drawn as the
// span from 0.06 s before to 0.06 s after (boxSpan), so it stretches along the movement (as follow.sh's box_filters).
function boxSpan(b, t) {
  const p = boxAt(b, t - 0.06), q = boxAt(b, t + 0.06);
  if (!p || !q) return p || q;
  return [t, Math.min(p[1], q[1]), Math.min(p[2], q[2]), Math.max(p[3], q[3]), Math.max(p[4], q[4])];
}

function boxAt(b, t) {
  let lo = null, hi = null;
  for (const m of b) { if (m[0] <= t) lo = m; else { hi = m; break; } }
  if (lo && hi && hi[0] - lo[0] <= 0.75) { const u = (t - lo[0]) / (hi[0] - lo[0]); return lo.map((v, k) => v + u * (hi[k] - v)); }
  if (lo && t - lo[0] <= 0.5) return lo;
  if (hi && hi[0] - t <= 0.125) return hi;
  return null;
}

const ymd = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

function parse(day, files) {
  const by = new Map();
  for (const f of files) {
    const m = FILE_RE.exec(f);
    if (!m) continue;
    const base = f.slice(0, f.length - m[10].length - 1);
    let it = by.get(base);
    if (!it) {
      const kinds = m[5].split(",").filter(Boolean);
      const zs = m[6] === "-" ? [] : m[6].split(",").filter(Boolean);
      const kind = PRIORITY.find((k) => kinds.includes(k)) || kinds[0] || "test";
      it = {
        base, day, kinds, kind, group: GROUP[kind] || "other",
        t: new Date(`${day}T${m[1]}:${m[2]}:${m[3]}`), s: m[4],
        doors: zs.filter((z) => z.startsWith("D-")).map((z) => words(z.slice(2))),
        zones: zs.filter((z) => !z.startsWith("D-")),   // slugs (Front-Close); names via _zoneName
        late: +m[7], len: +m[8], moving: m[9] === "m1", jpg: null, mp4: null, nest: null, webp: null, boxes: null, nestboxes: null,
      };
      by.set(base, it);
    }
    it[EXT_KEY[m[10]] || m[10]] = f;
  }
  for (const it of by.values()) it.missed = missedOf(it);
  return [...by.values()].filter((i) => i.jpg || i.mp4).sort((a, b) => b.t - a.t);
}

// A recording that caught nothing: it starts only once Nest's event reaches HA and the stream is up (4-6 s after Nest
// saw someone, sometimes 16+ s), and a passer-by is gone by then. No moving picture (nothing moved, the learned masks
// aside) and no Nest clip of its own: its row is dimmed and says so.
function missedOf(it) {
  return !!it.mp4 && !it.nest && !it.webp && it.kinds.some((k) => ["person", "ring", "motion", "sound"].includes(k));
}
const missedText = (it) => (it.kinds.includes("person") || it.kinds.includes("ring") ? "gone before recording" : "nothing moving by then");

// What is being recorded right now (the sensor's `recording`), as events of the list. Its base is what its files' names
// will start with (<HHMMSS>.<stream>).
function recordingNow(st) {
  const l = st && Array.isArray(st.attributes.recording) ? st.attributes.recording : [];
  return l.flatMap((r) => parse(r.day, [`${r.time}.${r.stream}.${(r.kinds || []).join(",")}.${(r.zones || []).join(",") || "-"}.0.0.m0.jpg`]))
    .map((i) => ({ ...i, rec: true, base: shortBase(i.base), jpg: null, missed: false }));
}
const shortBase = (b) => b.split(".", 2).join(".");

// A light tap from the phone (the Home Assistant app plays it; nothing happens in a browser), as Home Assistant's own
// controls do: "selection" for picking a tab, chip or day, "light" for opening something.
const buzz = (kind) => window.dispatchEvent(new CustomEvent("haptic", { detail: kind || "light" }));

function title(it) {
  const door = it.doors[0] || "Door";
  const name = { ring: "Doorbell", person: "Person", open: `${door} opened`, unlock: `${door} unlocked`,
                 motion: "Motion", sound: "Sound", test: "Test" };
  return PRIORITY.filter((k) => it.kinds.includes(k)).slice(0, 2).map((k) => name[k]).join(" · ");
}

const SIDE_BAR = 72, SIDE_LIST = 240;   // px kept for the buttons under a picture that stands beside the events, and for the events (_side)

class BestNestHistoryCard extends HTMLElement {
  setConfig(c) {
    this._own = { ...c };   // what the dashboard set; the rest comes from the integration
    this.c = { root: "bestnest", sensor: "sensor.bestnest_last_event", keep_days: 14, cameras: {}, zones: {}, fill: true,
               url_path: "best-nest", ...c };
    this.toggleAttribute("fill", !!this.c.fill);
    this.toggleAttribute("page", !!this.c.page);
    if (this.c.page && !this._fit) {
      // From the card's top to the screen's bottom edge (the panel's own height isn't set): measured, and again on a
      // resize or a turn of the phone.
      this._fit = () => {
        if (!this.isConnected) return;
        const top = Math.max(0, this.getBoundingClientRect().top + (window.scrollY || 0));
        this.style.setProperty("--page-h", `${Math.round(window.innerHeight - top)}px`);
        this._side();
      };
      window.addEventListener("resize", this._fit);
      requestAnimationFrame(this._fit);
    }
    this._cam = null;   // camera filter (null = all)
    this._kind = null;  // event type filter (a GROUP, null = all)
    this._zone = null;  // zone filter (a slug, NOZONE = outside every zone, null = all)
    this._onLoc = () => this._fromUrl();
  }

  connectedCallback() {
    if (this._fit) requestAnimationFrame(this._fit);
    this._watchBar();
    window.addEventListener("location-changed", this._onLoc);
    window.addEventListener("popstate", this._onLoc);
    if (this._hass) { this._fromUrl(); this._render(); }
  }

  disconnectedCallback() {
    window.removeEventListener("location-changed", this._onLoc);
    window.removeEventListener("popstate", this._onLoc);
    if (this._barRO) { this._barRO.disconnect(); this._barRO = null; }
    if (this._swipeReset) this._swipeReset();
    this._hideLive();   // leaving the page stops the live stream (a handed-over card goes home)
    this._src = null;
    this._urlKey = null;  // coming back through a camera's history icon applies that camera again
  }

  // ?camera=<stream>[&day=<YYYY-MM-DD>&event=<file base>]: that camera's timeline (live on top), or one of its events.
  _fromUrl() {
    if (!location.pathname.includes(`/${this.c.url_path || "best-nest"}`)) return;
    const q = new URLSearchParams(location.search), key = location.search;
    if (key === this._urlKey) return;
    this._urlKey = key;
    // The page opening: its events just appear (only ones that arrive later slide in)
    this._quietUntil = performance.now() + 2000;
    const cam = (q.get("camera") || "").toLowerCase();
    if (!/^[a-z0-9_]+$/.test(cam)) {
      // Opened plainly (the sidebar) after a camera's timeline: all cameras again.
      if (this._fromNav) {
        this._fromNav = false; this._cam = null; this._picked = false; this._recCam = null; this._openFilters = false;
        if (this.$filters) this.$filters.hidden = true;   // every camera's history opens with the filter closed
        this._backVis();
        if (this._days) this._render();
      }
      return;
    }
    this._cam = cam; this._kind = null; this._zone = null; this._picked = false; this._recCam = null;
    this._fromNav = true;
    if (this.$sbox) this._endSearch();
    // A camera's timeline opens with its filter closed: the filter button shows them (owner 2026-12-08; open 12-06 to 12-08)
    this._openFilters = false;
    if (this.$filters) this.$filters.hidden = true;
    const day = q.get("day"), ev = q.get("event");
    if (day && DAY_RE.test(day)) {
      this._pendingEvent = ev || null;
      if (this._days && day !== this._day) { this._day = day; this._span = 1; this._collect(); this._loadDay(day, true); }
      else if (!this._days) this._day = day;
    }
    this._backVis();
    if (this._days) { this._render(); this._openPending(); }
  }

  // Back, to where the camera was opened from; not on a page tab that is just this one camera (the page sets noback).
  _backVis() { if (this.$back) { this.$back.hidden = !this._fromNav || this.hasAttribute("noback"); this._fitBar(); } }

  // The bar's width changes (rotate, panel resize, fonts loading): refit Respond.
  _watchBar() {
    if (!this.$resp || this._barRO || !window.ResizeObserver) return;
    this._barRO = new ResizeObserver(() => { this._side(); this._fitBar(); }); this._barRO.observe(this.$resp.parentElement); this._barRO.observe(this);   // (the page gets wider without the window: Home Assistant's sidebar folds away)
  }

  // "Respond" shows just its icon when the bar has no room for its word.
  // A tall picture (a doorbell) on a page that is wide for its height (an unfolded phone or a tablet held sideways, any
  // phone on its side) stands beside the events instead of over them, and takes the height there is (owner 2026-12-26,
  // unfolded and sideways: "still too small, it should be bigger"). Only where it gets larger that way, and on a camera's
  // own page: among all cameras' events the page would turn over with each one that is opened.
  _side() {
    const w = this.$wrap;
    if (!w) return;
    const page = parseFloat(this.style.getPropertyValue("--page-h")) || window.innerHeight, over = window.innerHeight > 500 ? Math.max(page * .5, Math.min(page * .56, page - 320)) : window.innerHeight * .36;
    const tall = Math.floor(Math.min(page - 8 - SIDE_BAR, (this.clientWidth - 12 - SIDE_LIST) * 4 / 3));
    const on = this.hasAttribute("page") && !!this._cam && !this.$player.hidden && this.$frame.classList.contains("portrait") && tall > over * 1.08;
    if (on) w.style.setProperty("--tall", `${tall}px`);
    if (w.classList.contains("side") !== on) { w.classList.toggle("side", on); this._fitBar(); }
  }

  _fitBar() {
    const bar = this.$resp && this.$resp.parentElement;
    if (!bar) return;
    bar.classList.remove("tight");
    // (under a picture that stands beside the events the bar is as wide as it needs to be: no wider than the picture, if that can be)
    const side = this.$wrap.classList.contains("side"), room = side ? parseFloat(this.$wrap.style.getPropertyValue("--tall")) * .75 + 12 : bar.clientWidth;
    if (!this.$resp.hidden && (side ? bar.offsetWidth : bar.scrollWidth) > room + 1) bar.classList.add("tight");
  }

  _openPending() {
    const ev = this._pendingEvent;
    if (ev && (this._items || []).some((i) => i.base === ev)) { this._pendingEvent = null; this._open(ev); }
  }

  getCardSize() { return 12; }

  set hass(h) {
    const first = !this._hass;
    this._hass = h;
    if (!this._root) this._build();
    this.toggleAttribute("dark", !!(h.themes && h.themes.darkMode));
    if (this._liveEl) this._liveEl.hass = h;
    if (first) {
      // Camera names, zone names, how long clips are kept: from the Best Nest Camera integration (anything the dashboard set wins).
      this._ws({ type: "best_nest/config" }).then((r) => {
        for (const [k, v] of Object.entries(r || {})) if (!(k in this._own)) this.c[k] = v;
        if (this._days) this._render();
      }).catch(() => {}).finally(() => { this._fromUrl(); this._loadDays(); });
    }
    const st = h.states[this.c.sensor];
    const sig = st ? `${st.state}|${st.attributes.day || ""}` : "";
    if (this._sig !== undefined && sig !== this._sig) this._changed(st);
    this._sig = sig;
    this._recording(st);
  }

  // ---------- skeleton ----------
  _build() {
    const r = (this._root = this.attachShadow({ mode: "open" }));
    r.innerHTML = `<style>
      /* a finger that rests on a word or a picture selects nothing, as in an app; the search field must stay typable (Safari) */
      :host { -webkit-user-select: none; user-select: none; -webkit-touch-callout: none; }
      input { -webkit-user-select: text; user-select: text; }
      :host { display: block; --bg: rgba(255,255,255,.62); --bg-sel: rgba(255,255,255,.95); --blur: blur(18px) saturate(1.4); }
      :host([dark]) { --bg: rgba(255,255,255,.08); --bg-sel: rgba(255,255,255,.2); }
      /* Own frosted backgrounds: in a panel view HA makes --ha-card-background transparent. */
      .wrap { display: flex; flex-direction: column; max-width: 720px; margin: 0 auto; }
      :host([fill]) .wrap { height: calc(100dvh - var(--header-height, 56px) - 8px - env(safe-area-inset-bottom, 0px)); }
      /* a swipe down to leave: the picture follows the finger, the rest fades */
      .wrap.swipe { transform-origin: 50% 0; will-change: transform; }
      .wrap.swipe > :not(.player) { opacity: calc(1 - var(--sw, 0) * 1.3); }
      .wrap.swipe.settle { transition: transform .26s cubic-bezier(.2,.8,.2,1); }
      .wrap.swipe.settle > :not(.player) { transition: opacity .26s; }
      /* the sidebar page: the card fills the page to the bottom edge; the list scrolls clear of the home bar */
      :host([page]) { display: block; }
      :host([page]) .wrap { height: var(--page-h, calc(100dvh - 8px)); }
      :host([page]) .list { padding-bottom: calc(16px + env(safe-area-inset-bottom, 0px)); }
      button { font: inherit; color: inherit; }
      ha-icon { --mdc-icon-size: 20px; display: inline-flex; }

      .player { position: relative; padding: 8px 12px 0; flex: 0 0 auto; }
      /* the picture's own colours glow softly behind it (a blurred copy of the camera's latest picture or the event's) */
      .player::before { content: ""; position: absolute; inset: 8px 12px -36px; border-radius: 30px; pointer-events: none;
                        background: var(--glow, none) center / cover no-repeat; filter: blur(38px) saturate(1.7); opacity: .45;
                        transition: opacity .6s ease; }
      :host([dark]) .player::before { opacity: .75; }
      .player.noglow::before { opacity: 0; }
      .player[hidden] { display: none; }
      /* the camera card inside takes the frame's rounding (a theme's 28 px card corners showed black inside it) */
      .frame { position: relative; z-index: 1; background: #000; border-radius: 18px; overflow: hidden; aspect-ratio: 16 / 9;
               --ha-card-border-radius: 18px;
               max-height: 42vh; margin: 0 auto; }
      .frame.portrait { aspect-ratio: 3 / 4; }
      /* a camera's page, as the Nest app's (owner 2026-12-08): the picture (inset, rounded: not edge to edge, owner), the
         day and buttons below it apart from it, and one plain colour from there down (no glow) */
      :host([page]) .frame { max-height: 36vh; }
      /* a tall picture (a doorbell) at that height was a narrow strip, half the page's width (owner 2026-12-26: "too
         small"): it gets about half the page, up to 56 % where more than two events still show under it. Not on a phone
         held sideways, and not while the AI search is open (its field stays above the keyboard, its answers get the room). */
      @media (min-height: 501px) {
        :host([page]) .frame.portrait { --ph: var(--page-h, 100dvh);
          max-height: max(calc(var(--ph) * .5), min(calc(var(--ph) * .56), calc(var(--ph) - 320px))); }
        :host([page]) .wrap:not(.side):has(> .sbox:not([hidden])) .frame.portrait { max-height: 36vh; }
      }
      /* a wide picture too, where the page is wide enough for more than that height: up to the page's own width */
      @media (min-height: 501px) { :host([page]) .frame:not(.portrait) { max-height: max(36vh, min(calc(var(--page-h, 100dvh) * .5), calc(var(--page-h, 100dvh) - 320px))); } }
      /* the tall picture beside the events (_side): it and its buttons on the left, the search and the events on the right */
      .wrap.side { display: grid; grid-template-columns: auto minmax(0, 1fr); grid-template-rows: auto auto minmax(0, 1fr); max-width: 1180px; }
      .wrap.side > * { grid-column: 2; }
      .wrap.side > .player, .wrap.side > .bar { grid-column: 1; grid-row: 1 / 4; align-self: start; }
      .wrap.side > .player { padding: 8px 0 0 12px; }
      :host([page]) .wrap.side .frame.portrait { height: var(--tall); width: calc(var(--tall) * .75); max-height: none; }
      :host([page]) .wrap.side > .bar { margin-top: calc(var(--tall) + 8px); padding: 12px 0 0 12px; box-shadow: none; box-sizing: border-box;
        min-width: calc(var(--tall) * .75 + 12px); gap: 7px; } /* (a little wider than a small picture, before its buttons are squeezed) */
      .wrap.side .round { flex: none; } .wrap.side .daybtn { padding: 0 15px 0 12px; gap: 8px; }
      .wrap.side .t1, .wrap.side .t2 { white-space: normal; } /* (a narrow list: in two lines, not cut short) */
      .wrap.side .menu { top: auto; bottom: 52px; transform-origin: 24px 100%; }
      :host([page]) .wrap.side > .list { padding-top: 8px; }
      :host([page]) .player::before { display: none; }
      :host([page]) .bar { padding-bottom: 12px; box-shadow: inset 0 -.5px 0 rgba(127,127,127,.3); }
      :host([page]) .list { padding-top: 10px; }
      /* the AI search: a field under the day, and a line over what it found */
      .sbox { display: flex; align-items: center; gap: 8px; margin: 10px 12px 2px; padding: 0 6px 0 14px; height: 44px;
              border-radius: 22px; background: var(--bg); flex: 0 0 auto; color: var(--secondary-text-color); }
      .sbox[hidden] { display: none; }
      .sbox input { flex: 1; min-width: 0; border: 0; outline: none; background: none; color: var(--primary-text-color);
                    font: inherit; font-size: 16px; }
      .sbox input::-webkit-search-cancel-button { display: none; }
      .sbox .sx { width: 34px; height: 34px; border: 0; border-radius: 50%; background: none; color: inherit; cursor: pointer;
                  display: inline-flex; align-items: center; justify-content: center; }
      .sres { display: flex; align-items: center; gap: 10px; padding: 8px 10px 4px; font-size: 14px; color: var(--secondary-text-color); }
      .sres .spin { width: 16px; height: 16px; border-radius: 50%; flex: none; animation: ptrspin .8s linear infinite;
                    border: 2px solid color-mix(in srgb, var(--primary-text-color) 15%, transparent); border-top-color: var(--primary-text-color); }
      .row .why { color: var(--secondary-text-color); font-size: 13px; margin-top: 2px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
      .frame video, .frame img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: contain; display: block; }
      .frame img { object-fit: cover; }
      .frame img:not(.ok) { visibility: hidden; }
      .frame [hidden] { display: none; }
      .mbox { position: absolute; left: 0; top: 0; box-sizing: border-box; border: 2px solid #ffd60a; border-radius: 5px;
              box-shadow: 0 0 0 1px rgba(0,0,0,.45), inset 0 0 0 1px rgba(0,0,0,.3); pointer-events: none; will-change: transform; }
      .pill { position: absolute; left: 12px; top: 12px; font-size: 13px; color: #fff; background: rgba(0,0,0,.45);
              border-radius: 14px; padding: 4px 11px; pointer-events: none; -webkit-backdrop-filter: blur(8px);
              backdrop-filter: blur(8px); }
      .pill:empty { display: none; }
      /* one line, cut short with "…" (narrow portrait doorbell frames), clear of "Back to live" */
      .pill { box-sizing: border-box; max-width: calc(100% - 24px); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
      .frame:has(.livebtn:not([hidden])) .pill { max-width: calc(100% - 150px); }
      .frame webrtc-camera, .frame .bncard { position: absolute; inset: 0; display: block; }
      .frame .bnlive { position: absolute; inset: 0; display: block; overflow: hidden; }
      .livebtn { position: absolute; right: 12px; top: 12px; z-index: 3; border: 0; font-size: 13px; font-weight: 600; color: #fff;
                 background: rgba(0,0,0,.45); border-radius: 14px; padding: 5px 12px; cursor: pointer; -webkit-backdrop-filter: blur(8px);
                 backdrop-filter: blur(8px); }
      .livebtn[hidden] { display: none; }
      /* Our labels fade with the browser's own video controls. The browser doesn't say when its controls fade, so _ctl* re-runs WebKit's own rules
         (modern-media-controls auto-hide-controller.js); on iPhone/iPad they sit just below its top buttons. */
      .pill { z-index: 3; }
      .pill, .livebtn { transition: opacity .25s, top .2s, left .2s, right .2s; }
      .frame.faded .pill, .frame.faded .livebtn { opacity: 0; pointer-events: none; }
      /* iPhone/iPad: top left, and just below the native top buttons only while they're on screen (the video showing) */
      .frame.ios:has(> video:not([hidden])) .pill, .frame.ios:has(> video:not([hidden])) .livebtn { top: 36px; }
      /* ...and out to the same edges as WebKit's own controls (its InsideMargin: 6 px) */
      .frame.ios:has(> video:not([hidden])) .pill { left: 6px; }
      .frame.ios:has(> video:not([hidden])) .livebtn { right: 6px; }
      .frame.ios:has(> video:not([hidden])):has(.livebtn:not([hidden])) .pill { max-width: calc(100% - 138px); }
      .play { position: absolute; left: 50%; top: 50%; transform: translate(-50%, -50%); width: 60px; height: 60px;
              border-radius: 50%; border: 0; background: rgba(255,255,255,.22); color: #fff; cursor: pointer; display: flex;
              align-items: center; justify-content: center; -webkit-backdrop-filter: blur(8px); backdrop-filter: blur(8px); }
      .play svg { width: 34px; height: 34px; fill: currentColor; }

      .bar { position: relative; display: flex; align-items: center; gap: 10px; padding: 12px 12px 8px; flex: 0 0 auto; }
      .sp { flex: 1; }
      .daybtn { display: inline-flex; align-items: center; gap: 10px; height: 44px; padding: 0 20px 0 16px; border: 0;
                border-radius: 22px; background: var(--bg); color: var(--primary-text-color); font-size: 16px; cursor: pointer;
                white-space: nowrap; flex: 0 0 auto;   /* never squeezed onto 3 lines: Respond gives way instead (_fitBar) */
                -webkit-backdrop-filter: var(--blur); backdrop-filter: var(--blur); }
      .round { width: 44px; height: 44px; border-radius: 50%; border: 0; background: var(--bg); color: var(--primary-text-color);
               display: inline-flex; align-items: center; justify-content: center; cursor: pointer;
               -webkit-backdrop-filter: var(--blur); backdrop-filter: var(--blur); }
      .round.on { background: var(--primary-text-color); color: var(--card-background-color, #fff); }
      .round.dot { position: relative; }
      .round.dot::after { content: ""; position: absolute; top: 9px; right: 9px; width: 8px; height: 8px; border-radius: 50%;
                          background: var(--primary-color, #03a9f4); }
      /* taps on the controls and events never select their text (owner 2026-12-06: tapping a chip highlighted it) */
      button, .row, .bar, .filters, .chips { -webkit-user-select: none; user-select: none; -webkit-touch-callout: none;
               -webkit-tap-highlight-color: transparent; }
      .round[hidden] { display: none; }
      /* A doorbell's "Respond" (owner 2026-12-12): opens the Google Home app, where its Quick Responses are (Google's camera
         API takes no audio in). Just the icon when the bar is short of room. */
      .respond { display: inline-flex; align-items: center; gap: 8px; height: 44px; padding: 0 18px 0 14px; border-radius: 22px;
                 background: var(--primary-color, #03a9f4); color: var(--text-primary-color, #fff); font-size: 16px;
                 text-decoration: none; white-space: nowrap; flex: 0 0 auto; -webkit-tap-highlight-color: transparent; }
      .respond[hidden] { display: none; }
      .bar.tight .respond { width: 44px; padding: 0; justify-content: center; }
      .bar.tight .respond span { display: none; }
      .menu { position: absolute; left: 12px; top: 58px; z-index: 5; min-width: 220px; max-height: 50vh; overflow-y: auto;
              background: var(--bg-sel); border-radius: 18px; padding: 6px; box-shadow: 0 10px 30px rgba(0,0,0,.25);
              -webkit-backdrop-filter: blur(24px) saturate(1.4); backdrop-filter: blur(24px) saturate(1.4); }
      .menu[hidden] { display: none; }
      .mi { display: flex; width: 100%; justify-content: space-between; gap: 16px; border: 0; background: transparent;
            padding: 11px 14px; border-radius: 12px; font-size: 15px; color: var(--primary-text-color); cursor: pointer; text-align: left; }
      .mi.on { background: rgba(127,127,127,.16); font-weight: 500; }
      .mi .n { color: var(--secondary-text-color); font-variant-numeric: tabular-nums; }

      .filters { padding: 0 0 8px; flex: 0 0 auto; }
      .filters[hidden] { display: none; }
      .chips { display: flex; gap: 6px; overflow-x: auto; padding: 4px 0; scrollbar-width: none; }
      .chips::-webkit-scrollbar { display: none; }
      .chips:empty { display: none; }
      .chip { flex: 0 0 auto; border: 0; background: var(--bg); color: var(--primary-text-color); border-radius: 16px;
              padding: 7px 14px; font-size: 14px; cursor: pointer; white-space: nowrap;
              -webkit-backdrop-filter: var(--blur); backdrop-filter: var(--blur); }
      .chip.on { background: var(--primary-text-color); color: var(--card-background-color, #fff); }
      .chip .n { opacity: .6; margin-left: 6px; font-variant-numeric: tabular-nums; }
      .chip.zero:not(.on) { opacity: .6; }

      .list { flex: 1 1 auto; overflow-y: auto; padding: 4px 12px 16px; min-height: 120px; -webkit-overflow-scrolling: touch;
              overscroll-behavior: contain; display: flex; flex-direction: column; gap: 0; }
      :host(:not([fill])) .list { overflow: visible; }
      /* pull to refresh: a gold ring that follows the finger, then spins while the day reloads */
      .ptr { height: 0; overflow: hidden; display: flex; align-items: center; justify-content: center; flex: none; }
      .ptr.back { transition: height .25s ease; }
      .ptr-spin { width: 26px; height: 26px; border-radius: 50%; border: 3px solid color-mix(in srgb, var(--primary-text-color) 15%, transparent);
                  border-top-color: var(--primary-color, #c8922a); transform: rotate(calc(var(--pull, 0) * 300deg)); opacity: var(--pullo, 0); }
      .ptr.go .ptr-spin { opacity: 1; animation: ptrspin .8s linear infinite; }
      @keyframes ptrspin { to { transform: rotate(360deg); } }
      /* each day's events are one rounded block with thin lines between them, as in the iPhone's Settings */
      .row { display: flex; align-items: center; gap: 14px; padding: 10px 12px; border-radius: 0; background: var(--bg);
             cursor: pointer; outline: none; flex: 0 0 auto; -webkit-tap-highlight-color: transparent;
             -webkit-backdrop-filter: var(--blur); backdrop-filter: var(--blur); transition: background .15s; }
      .row:focus-visible { box-shadow: inset 0 0 0 2px var(--primary-text-color); }
      .row + .row { box-shadow: inset 0 .5px 0 rgba(127,127,127,.28); }
      .list > .row:first-child, .filters + .row, .ptr + .row, .dh + .row { border-top-left-radius: 18px; border-top-right-radius: 18px; }
      .row:has(+ .dh), .row:has(+ .foot), .row:last-child { border-bottom-left-radius: 18px; border-bottom-right-radius: 18px; }
      .row.sel { background: color-mix(in srgb, var(--primary-color, #03a9f4) 16%, var(--bg-sel)); }
      .row.missed:not(.sel) .th, .row.missed:not(.sel) .tx { opacity: .55; }
      .th { position: relative; flex: 0 0 66px; width: 66px; height: 66px; border-radius: 13px; background: rgba(127,127,127,.18); }
      /* being recorded: a red dot that breathes, where its picture will be */
      .row.rec .th::after { content: ""; position: absolute; left: 50%; top: 50%; width: 12px; height: 12px; margin: -6px; border-radius: 50%;
                            background: #e5484d; animation: bnRec 1.6s ease-in-out infinite; }
      @keyframes bnRec { 50% { opacity: .35; } }
      .th img { width: 100%; height: 100%; object-fit: cover; display: block; opacity: 0; transition: opacity .2s; border-radius: 13px; }
      .th img.ok { opacity: 1; }
      .tx { min-width: 0; }
      .t1 { font-size: 16px; font-weight: 600; letter-spacing: -.01em; color: var(--primary-text-color); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
      .t2 { margin-top: 3px; font-size: 14px; color: var(--secondary-text-color); white-space: nowrap; overflow: hidden;
            text-overflow: ellipsis; }
      .foot { text-align: center; font-size: 12px; color: var(--secondary-text-color); padding: 10px 0 2px; flex: 0 0 auto; }
      .empty { padding: 36px 16px; text-align: center; font-size: 15px; color: var(--secondary-text-color); }
      .dh { padding: 18px 10px 7px; font-size: 13px; font-weight: 600; text-transform: uppercase; letter-spacing: .05em;
            color: var(--secondary-text-color); flex: 0 0 auto; }
      /* on the page the day stays at the top while you scroll through it */
      /* No box of its own (owner 2026-12-08: the page-coloured one was a dark block over the picture's glow): only while
         events scroll under it, a frosted band across the whole width. */
      :host([fill]) .dh { position: sticky; top: -4px; z-index: 3; margin: 0 -12px; padding-left: 22px; padding-right: 22px;
                          transition: background-color .2s ease; }
      /* pinned: solid, and reaching up over the list's top padding, so no event shows above or through it (owner
         2026-12-08: "list under the day banner") */
      :host([fill]) .dh.stuck { background-color: var(--primary-background-color); box-shadow: 0 -16px 0 var(--primary-background-color); }
      .row.none { cursor: default; }
      .th.ico { display: flex; align-items: center; justify-content: center; color: var(--secondary-text-color); --mdc-icon-size: 36px; }

      /* Motion: short and soft, as on the iPhone (none with Reduce Motion). New events slide in, one after another the
         first time; buttons, chips and events press in a little; the filters and the day menu drop in; the event
         playing glows softly; a recording fades in over its picture. */
      .row, .dh { --e: cubic-bezier(.2,.8,.2,1); }
      .row { transition: background .2s; }
      .row:not(.none):active { background: var(--bg-sel); }

      .row.in, .dh.in { animation: bnRise .32s var(--e) backwards; }
      .chip, .round, .daybtn, .mi, .livebtn { transition: background .2s, color .2s, transform .15s; }
      .chip:active, .round:active, .daybtn:active { transform: scale(.94); }
      .mi:active { background: rgba(127,127,127,.22); }
      .play { transition: transform .15s, background .2s; }
      .play:active { transform: translate(-50%, -50%) scale(.9); }
      .filters:not([hidden]) { animation: bnDrop .22s cubic-bezier(.2,.8,.2,1); }
      .menu:not([hidden]) { animation: bnMenu .2s cubic-bezier(.2,.8,.2,1); transform-origin: 24px 0; }
      .frame video:not([hidden]) { animation: bnFade .3s ease; }
      .th img { transition: opacity .3s; }
      @keyframes bnRise { from { opacity: 0; transform: translateY(10px); } }
      @keyframes bnDrop { from { opacity: 0; transform: translateY(-6px); } }
      @keyframes bnMenu { from { opacity: 0; transform: scale(.94) translateY(-4px); } }
      @keyframes bnFade { from { opacity: 0; } }
      @media (prefers-reduced-motion: reduce) { *, *::before, *::after { animation: none !important; transition: none !important; } }
    </style>
    <div class="wrap">
      <div class="player" id="player" hidden>
        <div class="frame" id="frame">
          <img id="still" alt="">
          <video id="video" playsinline muted controls preload="auto" hidden></video>
          <div class="mbox" id="mbox" hidden></div>
          <button class="play" id="play" aria-label="Play"><svg viewBox="0 0 24 24" aria-hidden="true"><path transform="translate(-1.3 0)" d="M8 5.14v13.72a1 1 0 0 0 1.52.85l10.6-6.86a1 1 0 0 0 0-1.7L9.52 4.29A1 1 0 0 0 8 5.14z"/></svg></button>
          <div class="pill" id="pill"></div>
          <button class="livebtn" id="livebtn" aria-label="Back to the live picture" hidden>Back to live</button>
        </div>
      </div>
      <div class="bar">
        <button class="round" id="back" aria-label="Back" hidden><ha-icon icon="mdi:arrow-left"></ha-icon></button>
        <button class="daybtn" id="daybtn" aria-haspopup="listbox" aria-expanded="false">
          <ha-icon icon="mdi:calendar-blank-outline"></ha-icon><span id="daylabel">Today</span></button>
        <div class="sp"></div>
        <a class="respond" id="resp" target="_blank" rel="noopener" aria-label="Respond in the Google Home app" hidden><ha-icon icon="mdi:message-reply-text-outline"></ha-icon><span>Respond</span></a>
        <button class="round" id="filt" aria-label="Filter events" aria-expanded="false"><ha-icon icon="mdi:filter-variant"></ha-icon></button>
        <button class="round" id="sbtn" aria-label="Search events" hidden><svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true"><circle cx="10" cy="11.5" r="5.6" fill="none" stroke="currentColor" stroke-width="2"/><path d="M14.3 15.8 19.5 21" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/><path fill="currentColor" d="M18.5 1.8l.95 2.25 2.25.95-2.25.95-.95 2.25-.95-2.25-2.25-.95 2.25-.95z"/></svg></button>
        <div class="menu" id="daymenu" role="listbox" aria-label="Day" hidden></div>
      </div>
      <form class="sbox" id="sbox" hidden><ha-icon icon="mdi:magnify"></ha-icon>
        <input id="sq" type="search" enterkeyhint="search" autocomplete="off" placeholder="Find, e.g. a delivery, a white car" aria-label="Search events">
        <button type="button" class="sx" id="sx" aria-label="Close search"><ha-icon icon="mdi:close"></ha-icon></button></form>
      <div class="ptr" id="ptr" aria-hidden="true"><div class="ptr-spin"></div></div>
      <div class="list" id="list"><div class="filters" id="filters" hidden>
        <div class="chips" id="cams" aria-label="Camera"></div>
        <div class="chips" id="kinds" aria-label="Event type"></div>
        <div class="chips" id="zones" aria-label="Zone"></div>
      </div></div>
    </div>`;
    const $ = (id) => r.getElementById(id);
    Object.assign(this, { $player: $("player"), $frame: $("frame"), $video: $("video"), $box: $("mbox"), $still: $("still"), $play: $("play"),
      $pill: $("pill"), $daybtn: $("daybtn"), $daylabel: $("daylabel"), $menu: $("daymenu"), $filt: $("filt"),
      $filters: $("filters"), $cams: $("cams"), $kinds: $("kinds"), $zones: $("zones"), $list: $("list"),
      $wrap: r.querySelector(".wrap"), $back: $("back"), $livebtn: $("livebtn"), $sbtn: $("sbtn"), $sbox: $("sbox"), $sq: $("sq"), $resp: $("resp") });
    this._watchBar();
    // The AI search (owner 2026-12-08): what you ask for, among the camera picked's events (or every camera's), the
    // filters left aside
    this.$sbtn.addEventListener("click", () => {
      if (this.$sbox.hidden) { this._sized(() => { this.$sbox.hidden = false; }); this.$sbtn.classList.add("on"); this.$sq.focus(); }
      else this._endSearch();
    });
    r.getElementById("sx").addEventListener("click", () => this._endSearch());
    this.$sbox.addEventListener("submit", (e) => { e.preventDefault(); this.$sq.blur(); this._runSearch(this.$sq.value); });
    this._backVis();
    this._goBack = () => {
      // Opened straight at a camera (a notification, a link from outside): nothing in the app to go back to, so the
      // page's cameras. Else back; if that went nowhere (the first page after all), the page's cameras too.
      const cameras = () => {
        history.replaceState(null, "", `/${this.c.url_path || "best-nest"}`);
        window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: true } }));
      };
      if (location.href === BN_FIRST_URL) return cameras();
      const before = location.href;
      history.back();
      setTimeout(() => { if (location.href === before) cameras(); }, 400);
    };
    this.$back.addEventListener("click", this._goBack);
    this.$livebtn.addEventListener("click", () => { this._picked = false; this._render(); });
    this.$daybtn.addEventListener("click", (e) => { e.stopPropagation(); this._menu(this.$menu.hidden); });
    this.$menu.addEventListener("click", (e) => { const b = e.target.closest("[data-day]"); if (!b) return;
      this._menu(false); this._pickDay(b.dataset.day); });
    r.addEventListener("click", (e) => { if (!this.$menu.hidden && !e.composedPath().includes(this.$menu)) this._menu(false); });
    this.$filt.addEventListener("click", () => {
      this.$filters.hidden = !this.$filters.hidden; this._filtOn(); this._chipsToOn();
      if (!this.$filters.hidden && this.$list.scrollTop > 0) this.$list.scrollTo({ top: 0, behavior: calm() ? "auto" : "smooth" });   // (at the list's top)
    });
    this.$cams.addEventListener("click", (e) => { const b = e.target.closest("[data-cam]"); if (!b) return;
      this._cam = b.dataset.cam || null; this._picked = false; this._recCam = null;
      // A type or zone this camera never had is let go (owner 2026-12-06: Sidewalk/Street stayed on for the doorbell)
      const all = this._allItems();
      if (this._kind && !all.some((i) => this._match(i, { kind: false }) && i.group === this._kind)) this._kind = null;
      if (this._zone && !all.some((i) => this._match(i, { zone: false }) && this._inZone(i, this._zone))) this._zone = null;
      if (this._search && this._search.cam !== (this._cam || null)) { this._runSearch(this._search.q); return; }
      this._render(); });
    this.$kinds.addEventListener("click", (e) => { const b = e.target.closest("[data-kind]"); if (!b) return;
      this._kind = b.dataset.kind || null; this._render(); });
    this.$zones.addEventListener("click", (e) => { const b = e.target.closest("[data-zone]"); if (!b) return;
      this._zone = b.dataset.zone || null; this._render(); });
    this.$list.addEventListener("click", (e) => { const row = e.target.closest(".row[data-b]"); if (row) { buzz(); this._open(row.dataset.b); } });
    r.addEventListener("click", (e) => { const b = e.target.closest(".chip, .mi, .round, .daybtn, .livebtn, .play, #back"); if (b) buzz(b.matches(".chip, .mi") ? "selection" : "light"); });
    this.$list.addEventListener("scroll", () => this._onListScroll(), { passive: true });
    this.$list.addEventListener("keydown", (e) => { if (e.key !== "Enter" && e.key !== " ") return;
      const row = e.target.closest(".row[data-b]"); if (row) { e.preventDefault(); this._open(row.dataset.b); } });
    this.$play.addEventListener("click", () => this._play());
    this.$still.addEventListener("load", () => this.$still.classList.add("ok"));
    this.$video.addEventListener("ended", () => { this.$box.hidden = true; this._nextPart(); });
    this.$video.addEventListener("play", () => this._boxLoop());
    this._ctlInit();
    this._ptrInit();
    this._swipeInit();
    for (const ev of ["seeked", "timeupdate", "pause", "loadedmetadata"]) this.$video.addEventListener(ev, () => this._drawBox());
    window.addEventListener("resize", () => this._drawBox());
    this.$video.addEventListener("loadedmetadata", () => { this.$frame.classList.toggle("portrait", this.$video.videoHeight > this.$video.videoWidth); this._side(); });
  }

  // ---------- pull to refresh ----------
  // A pull down on the list while it's at the top (or the page, when the card doesn't fill the screen) reloads the days
  // and the day shown: the clips recorded since the page opened. The pull is kept from the app (iOS would reload all of
  // Home Assistant).
  _ptrInit() {
    const list = this.$list, ptr = this.shadowRoot.getElementById("ptr"), SHOW = 64, GO = 60;
    const atTop = () => (this.c.fill ? list.scrollTop <= 0 : (document.scrollingElement || document.documentElement).scrollTop <= 0);
    let p = null;
    const set = (h) => {
      ptr.style.height = `${h}px`;
      ptr.style.setProperty("--pull", String(h / SHOW));
      ptr.style.setProperty("--pullo", String(Math.min(1, h / GO)));
    };
    list.addEventListener("touchstart", (e) => {
      if (this._ptrBusy || e.touches.length !== 1 || !atTop()) { p = null; return; }
      p = { y0: e.touches[0].clientY, h: 0 };
      ptr.classList.remove("back");
    }, { passive: true });
    list.addEventListener("touchmove", (e) => {
      if (!p) return;
      const dy = e.touches[0].clientY - p.y0;
      if (dy <= 0 || !atTop()) { if (p.h) set(0); p.h = 0; return; }
      e.preventDefault();
      p.h = Math.min(SHOW + 16, dy * 0.5);
      set(p.h);
    }, { passive: false });
    const end = async () => {
      const g = p; p = null;
      if (!g || !g.h) return;
      ptr.classList.add("back");
      if (g.h < GO) { set(0); return; }
      set(SHOW - 18); ptr.classList.add("go"); this._ptrBusy = true;
      const t0 = Date.now();
      try { await this._loadDays(); } catch (e) { /* the list stays as it was */ }
      await new Promise((r) => setTimeout(r, Math.max(0, 500 - (Date.now() - t0))));   // long enough to be seen
      ptr.classList.remove("go"); set(0); this._ptrBusy = false;
    };
    list.addEventListener("touchend", end);
    list.addEventListener("touchcancel", end);
  }

  // ---------- swipe down to leave ----------
  // On a camera's page, a swipe down that starts on the picture or on the buttons under it does what Back does: the page
  // follows the finger, and let go far enough down (or flicked) the picture shrinks from there into its place among the
  // cameras. Let go sooner, it springs back. The event list keeps its own pull to refresh. Only where there's a Back.
  _swipeInit() {
    const w = this.shadowRoot.querySelector(".wrap"), SLOP = 6, GO = 110;
    let p = null, noClick = 0, timer = 0;
    const set = (h) => {
      const q = Math.min(1, h / 320);
      w.style.transform = h ? `translateY(${(h * 0.9).toFixed(1)}px) scale(${(1 - 0.14 * q).toFixed(4)})` : "";
      w.style.setProperty("--sw", String(q));
    };
    this._swipeReset = () => { clearTimeout(timer); p = null; this._leaving = false; w.classList.remove("swipe", "settle"); set(0); };
    const settle = () => {
      w.classList.add("settle"); set(0);
      clearTimeout(timer); timer = setTimeout(this._swipeReset, 300);
    };
    const start = (e) => {
      if (p && p.on) { p = null; settle(); return; }   // a second finger: not a swipe
      p = null;
      if (this._leaving || e.touches.length !== 1 || !this.c.page || this.$back.hidden || !this.$menu.hidden) return;
      const t = e.touches[0];
      // a clip's own controls (its scrubber) keep the finger while they show
      if (!this.$video.hidden && !this._faded && this.$player.contains(e.target) && this._inControls(t.clientX, t.clientY)) return;
      p = { x: t.clientX, y: t.clientY, h: 0, on: false, ly: t.clientY, lt: e.timeStamp, v: 0 };
    };
    const move = (e) => {
      if (!p) return;
      const t = e.touches[0], dx = t.clientX - p.x, dy = t.clientY - p.y;
      if (!p.on) {
        if (Math.hypot(dx, dy) < SLOP) return;
        if (dy < Math.abs(dx) * 1.2) { p = null; return; }   // up or sideways
        p.on = true;
        clearTimeout(timer); w.classList.remove("settle"); w.classList.add("swipe");
      }
      e.preventDefault();   // (else the app would pull to reload)
      const dt = e.timeStamp - p.lt;
      if (dt > 0) { p.v = 0.6 * ((t.clientY - p.ly) / dt) + 0.4 * p.v; p.ly = t.clientY; p.lt = e.timeStamp; }
      const h = Math.max(0, dy - SLOP);
      if (h >= GO && p.h < GO) buzz("light");
      p.h = h;
      set(h);
    };
    const end = (e) => {
      const g = p; p = null;
      if (!g || !g.on) return;
      noClick = Date.now() + 350;
      const flick = g.v > 0.5 && g.h > 30 && e.timeStamp - g.lt < 100;
      if (e.type === "touchcancel" || !(flick || (g.h >= GO && g.v > -0.3))) return settle();
      // It stays where the finger left it until the page changes (disconnectedCallback puts it right for next time).
      this._leaving = true;
      clearTimeout(timer); timer = setTimeout(settle, 1500);
      this._goBack();
    };
    for (const el of [this.$player, this.$back.parentElement]) {
      el.addEventListener("touchstart", start, { passive: true });
      el.addEventListener("touchmove", move, { passive: false });
      el.addEventListener("touchend", end);
      el.addEventListener("touchcancel", end);
    }
    // a swipe that began on a button or the picture isn't a tap on it
    this.shadowRoot.addEventListener("click", (e) => { if (Date.now() < noClick) { e.stopPropagation(); e.preventDefault(); } }, true);
  }

  // ---------- our labels in step with the native video controls ----------
  // A copy of WebKit's rules (Source/WebCore/Modules/modern-media-controls: auto-hide-controller.js, media-controls.js,
  // controls-visibility-support.js): controls may fade only while the video plays; they fade 4 s after the last
  // pointer-up (a held finger or a mouse over the controls keeps them); a tap fades them if they were showing and it
  // wasn't on a control, else shows them; a mouse move shows them, the mouse leaving fades them; pausing shows them.
  // Where the controls are (iOS inline layout: top-left and top-right button bars, the centre play/skip row, the
  // bottom scrubber bar) is approximated by rectangles. Chrome's own controls work alike (mouse: 2.5 s).
  _ctlInit() {
    const v = this.$video, f = this.$frame;
    this._ios = /iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
    f.classList.toggle("ios", this._ios);
    this._faded = false; this._down = new Set(); this._hover = new Set();
    const ours = (e) => e.composedPath().includes(this.$livebtn);
    for (const ev of ["play", "pause", "ended", "emptied"]) v.addEventListener(ev, () => this._ctlIdle());
    f.addEventListener("pointerdown", (e) => {
      if (v.hidden || ours(e)) return;
      this._tapCanFade = !this._faded;
      this._tap = { id: e.pointerId, x: e.clientX, y: e.clientY, t: performance.now() };
      this._down.add(e.pointerId);
      if (e.pointerType === "mouse") this._ctlFaded(false);
      clearTimeout(this._ctlT);
    });
    f.addEventListener("pointerup", (e) => {
      if (v.hidden || ours(e)) return;
      this._down.delete(e.pointerId); this._hover.delete(e.pointerId);
      const t = this._tap;
      this._tap = null;
      // WebKit's TapGestureRecognizer: one finger, lifted soon, hardly moved.
      if (t && t.id === e.pointerId && e.pointerType !== "mouse" && performance.now() - t.t < 750 &&
          Math.hypot(e.clientX - t.x, e.clientY - t.y) < 12) {
        this._ctlFaded(this._tapCanFade && !this._inControls(e.clientX, e.clientY));
      }
      this._ctlTimer();
    });
    f.addEventListener("pointercancel", (e) => { this._down.delete(e.pointerId); this._tap = null; this._ctlTimer(); });
    f.addEventListener("pointermove", (e) => {
      if (v.hidden || e.pointerType !== "mouse") return;
      this._ctlFaded(false);
      if (this._inControls(e.clientX, e.clientY)) { this._hover.add(e.pointerId); clearTimeout(this._ctlT); }
      else { this._hover.delete(e.pointerId); this._ctlTimer(); }
    });
    f.addEventListener("pointerleave", (e) => {
      this._down.delete(e.pointerId); this._hover.delete(e.pointerId);
      if (e.pointerType === "mouse") this._ctlFire();
      this._ctlTimer();
    });
  }

  _ctlCanFade() { const v = this.$video; return !v.hidden && !v.paused && !v.ended; }

  // fadesWhileIdle changed (play / pause / end): not playing = shown.
  _ctlIdle() { if (!this._ctlCanFade()) this._ctlFaded(false); this._ctlTimer(); }

  _ctlFaded(flag) {
    if (this._faded === flag) return;
    this._faded = flag;
    this.$frame.classList.toggle("faded", flag);
    this._ctlTimer();
  }

  _ctlTimer() {
    clearTimeout(this._ctlT);
    if (this._faded || !this._ctlCanFade()) return;
    this._ctlT = setTimeout(() => this._ctlFire(), this._ios ? 4000 : 2500);
  }

  _ctlFire() { this._ctlFaded(this._ctlCanFade() && !this._down.size && !this._hover.size); }

  // Is this point on one of the native controls (iOS inline layout, measured on an iPhone 12-01)?
  _inControls(cx, cy) {
    const r = this.$frame.getBoundingClientRect(), x = cx - r.left, y = cy - r.top, w = r.width, h = r.height;
    if (y > h - 44) return true;                                         // scrubber bar
    if (Math.abs(x - w / 2) < 120 && Math.abs(y - h / 2) < 36) return true;  // -10 / play-pause / +10
    if (this._ios && y < 34 && (x < 88 || x > w - 56)) return true;         // full screen + PiP / volume
    return false;
  }

  _menu(open) {
    if (open) this._renderMenu();
    this.$menu.hidden = !open;
    this.$daybtn.setAttribute("aria-expanded", String(open));
  }

  // ---------- data ----------
  _ws(msg) { return this._hass.callWS(msg); }

  // Signed paths stay relative: they load from wherever this page came from (home address or the outside one).
  async _sign(day, file, fresh) {
    const path = `/media/local/${this.c.root}/${day}/${file}`;
    const now = Date.now();
    const c = signed.get(path);
    if (!fresh && c && c.exp > now + 120000) return c.path;
    const r = await this._ws({ type: "auth/sign_path", path, expires: 3600 });
    signed.set(path, { path: r.path, exp: now + 3600000 });
    return r.path;
  }

  async _loadDays() {
    try {
      const r = await this._ws({ type: "media_source/browse_media", media_content_id: `media-source://media_source/local/${this.c.root}` });
      this._days = (r.children || []).filter((c) => c.can_expand && DAY_RE.test(c.title)).map((c) => c.title).sort().reverse();
    } catch (e) {
      this._days = [];
    }
    // The list starts today (as the Nest app: "No events recorded" when nothing was), or at a ?day= that has a folder.
    if (!this._day || !this._days.includes(this._day)) this._day = this._allDays()[0] || null;
    this._span = this._span || 1;
    this._collect();
    this._render();
    for (const d of this._shownDays()) if (this._days.includes(d)) await this._loadDay(d, true);
    // The other days in the background: their counts in the day menu, and switching is instant.
    let more = false;
    for (const d of this._days) if (!dayCache.has(`${this.c.root}/${d}`)) { more = true; await this._loadDay(d).catch(() => {}); }
    if (more) this._render();   // the filter counts cover every day once they're all in
  }

  async _loadDay(day, force) {
    const key = `${this.c.root}/${day}`;
    if (!force && dayCache.has(key)) return dayCache.get(key);
    const old = dayCache.get(key) || [];
    let items = [];
    try {
      const r = await this._ws({ type: "media_source/browse_media", media_content_id: `media-source://media_source/local/${key}` });
      items = parse(day, (r.children || []).map((c) => c.title));
    } catch (e) { items = []; }
    // Nest's clip arriving later replaces the pictures under the same names: forget their signed URLs so they reload.
    const had = new Map(old.map((i) => [i.base, i]));
    for (const i of items) {
      const o = had.get(i.base);
      if (o && !o.nest && i.nest) for (const f of [i.jpg, i.webp]) if (f) signed.delete(`/media/local/${key}/${f}`);
    }
    dayCache.set(key, items);
    if (this._shownDays().includes(day)) { this._collect(); this._render(); this._openPending(); }
    return items;
  }

  // What is being recorded now. One that ended stays in the list until its files are found there (_dayItems), so it turns
  // into the finished event in its place instead of going and coming back.
  _recording(st) {
    const l = (st && st.attributes.recording) || [];
    if (l === this._recRaw) return;
    this._recRaw = l;
    const sig = JSON.stringify(l);
    if (sig === (this._recSig || "[]")) return;
    this._recSig = sig;
    const now = recordingNow(st), is = new Set(now.map((i) => `${i.day}/${i.base}`));
    this._recs = [...now, ...(this._recs || []).filter((i) => !is.has(`${i.day}/${i.base}`)).map((i) => ({ ...i, over: true }))];
    if (this._recs.some((i) => i.over)) { clearTimeout(this._recT); this._recT = setTimeout(() => this._recOver(), 6000); }   // (should its day never be read)
    if (this._days) { this._collect(); this._render(); }
  }

  _recOver() {
    this._recs = (this._recs || []).filter((i) => !i.over);
    if (this._days) { this._collect(); this._render(); }
  }

  // A day's events: what is being recorded first (without what is saved already), then its files.
  _dayItems(d) {
    const l = dayCache.get(`${this.c.root}/${d}`) || [], r = (this._recs || []).filter((i) => i.day === d);
    if (!r.length) return l;
    const have = new Set(l.map((i) => shortBase(i.base)));
    return [...r.filter((i) => !have.has(i.base)), ...l].sort((a, b) => b.t - a.t);
  }

  _changed(st) {
    clearTimeout(this._upd);
    this._upd = setTimeout(async () => {
      const day = (st && st.attributes.day) || ymd(new Date());
      if (!this._days || !this._days.includes(day)) { await this._loadDays(); return; }
      await this._loadDay(day, true);
    }, 800);
  }

  _pickDay(day) {
    if (day === this._day && this._span === 1) { this.$list.scrollTop = 0; return; }
    this._day = day; this._span = 1;   // the list starts at the picked day; older days follow as you scroll
    this._picked = false;
    this._collect();
    this._render();
    this.$list.scrollTop = 0;
    if (this._days.includes(day)) this._loadDay(day, true);
  }

  // ---------- days: one list running from the top day into older ones as you scroll (owner 2026-12-06, the Nest
  // app's way: "Today" ... "Yesterday" ... instead of one day at a time) ----------
  _allDays() {
    const today = ymd(new Date());
    return [...new Set([today, ...(this._days || [])])].sort().reverse();
  }

  _shownDays() {
    const all = this._allDays(), k = Math.max(0, all.indexOf(this._day));
    return this._day ? all.slice(k, k + (this._span || 1)) : [];
  }

  _collect() {
    this._items = this._shownDays().flatMap((d) => this._dayItems(d));
  }

  _moreDays() {
    if (this._search) return false;   // a search's results are every kept day's already
    const all = this._allDays(), shown = this._shownDays();
    return shown.length && all.indexOf(shown[shown.length - 1]) < all.length - 1;
  }

  // The next older day, when the list is scrolled near its end (or doesn't fill the screen).
  async _more() {
    if (this._extending || !this._moreDays()) return;
    this._extending = true;
    try {
      this._span = (this._span || 1) + 1;
      const shown = this._shownDays(), d = shown[shown.length - 1];
      if (!dayCache.has(`${this.c.root}/${d}`) && this._days.includes(d)) await this._loadDay(d).catch(() => {});
      this._collect();
      this._render();
    } finally { this._extending = false; }
  }

  _onListScroll() {
    this._labelDay();
    const l = this.$list;
    if (l.scrollTop + l.clientHeight > l.scrollHeight - 600) this._more();
  }

  // The day button says which day is at the top of the list.
  _labelDay() {
    let d = this._shownDays()[0] || this._day;
    const top = this.$list.scrollTop + 12;
    let cur = null;
    for (const h of this.$list.querySelectorAll(".dh[data-day]")) if (h.offsetTop - this.$list.offsetTop <= top) { d = h.dataset.day; cur = h; }
    // the day at the top has its band only while events pass under it (the list scrolled)
    for (const h of this.$list.querySelectorAll(".dh.stuck")) if (h !== cur) h.classList.remove("stuck");
    if (cur) cur.classList.toggle("stuck", this.$list.scrollTop > 2);
    this._viewDay = d;
    const label = d ? this._dayLabel(d) : "Today";
    if (this.$daylabel.textContent !== label) { this.$daylabel.textContent = label; this._fitBar(); }   // "Thu, Dec 3" is wider than "Today"
  }

  _inZone(i, z) { return z === NOZONE ? !i.zones.length : i.zones.includes(z); }

  // Does an event pass the filters? skip: {cam|kind|zone: false} leaves one out (for that row's chip counts).
  _match(i, skip = {}) {
    return (skip.cam === false || !this._cam || i.s === this._cam) && (skip.kind === false || !this._kind || i.group === this._kind)
      && (skip.zone === false || !this._zone || this._inZone(i, this._zone));
  }

  _filtered() { return !!(this._cam || this._kind || this._zone); }

  // Every kept day's events (the chips count these: the same numbers however far the list is scrolled).
  _allItems() { return this._allDays().flatMap((d) => this._dayItems(d)); }

  _visible() {
    const f = this._search && this._search.found;
    if (f) return this._allItems().filter((i) => (!this._cam || i.s === this._cam) && f.has(`${i.day}/${i.base}`)).sort((a, b) => b.t - a.t);
    return (this._items || []).filter((i) => this._match(i));
  }

  async _runSearch(q) {
    q = (q || "").trim();
    if (!q) return;
    const run = this._search = { q, busy: true, cam: this._cam || null };
    this._render(); this.$list.scrollTop = 0;
    let r;
    try { r = await this._ws({ type: "best_nest/search", query: q, camera: this._cam || null }); }
    catch (e) { r = { error: "ai_failed" }; }
    if (this._search !== run) return;   // closed, or another search since
    run.busy = false;
    run.error = r.error || null;
    run.why = new Map((r.matches || []).map((m) => [`${m.day}/${m.base}`, m.why || ""]));
    run.found = run.error ? null : new Set(run.why.keys());
    // days the list hadn't loaded yet
    for (const d of new Set((r.matches || []).map((m) => m.day))) if (!dayCache.has(`${this.c.root}/${d}`)) await this._loadDay(d).catch(() => {});
    if (this._search !== run) return;
    this._picked = false;
    this._render(); this.$list.scrollTop = 0;
  }

  _endSearch() {
    if (!this._search && this.$sbox.hidden) return;
    this._search = null;
    this._sized(() => { this.$sbox.hidden = true; }); this.$sq.value = ""; this.$sbtn.classList.remove("on");
    if (this._root) this._render();
  }

  _zoneName(z) { return z === NOZONE ? "No zone" : (this.c.zones || {})[z] || words(z); }

  // The event's zones for its row: ours before the street, at most two.
  _zoneLabel(i) {
    const order = Object.keys(this.c.zones || {});
    return [...i.zones].sort((a, b) => (order.indexOf(a) + 1 || 50) - (order.indexOf(b) + 1 || 50)).slice(0, 2)
      .map((z) => this._zoneName(z)).join(", ");
  }

  // The filter button is a toggle: filled while its chips are open (owner 2026-12-06: it looked "always selected"
  // when it also filled for any filter on). Closed with a filter narrowing the list, it shows a dot; a camera's own
  // page (opened for that camera) doesn't count its camera as a filter.
  _filtOn() {
    const open = !this.$filters.hidden;
    const narrowed = !!(this._kind || this._zone || (this._cam && !this._fromNav));
    this.$filt.classList.toggle("on", open);
    this.$filt.classList.toggle("dot", !open && narrowed);
    this.$filt.setAttribute("aria-expanded", String(open));
  }

  // Each chip row scrolls so its picked chip is in sight (owner 2026-12-06: with every camera listed, a picked camera
  // near the end sat off-screen, the row showing "All cameras" not lit, so you couldn't tell what was filtered).
  // Rows have no width while the panel is closed: run again when it opens.
  _chipsToOn() {
    if (this.$filters.hidden) return;
    for (const row of [this.$cams, this.$kinds, this.$zones]) {
      const on = row.querySelector(".chip.on");
      if (!on || row.scrollWidth <= row.clientWidth) continue;
      const left = on.offsetLeft - row.offsetLeft, right = left + on.offsetWidth;
      if (left < row.scrollLeft || right > row.scrollLeft + row.clientWidth)
        row.scrollLeft = Math.max(0, left - (row.clientWidth - on.offsetWidth) / 2);
    }
  }

  _camName(s) { return this.c.cameras[s] || words(s.replace(/_/g, "-")).replace(/^./, (c) => c.toUpperCase()); }

  _dayLabel(d) {
    const y = new Date(); y.setDate(y.getDate() - 1);
    return d === ymd(new Date()) ? "Today" : d === ymd(y) ? "Yesterday"
      : new Date(`${d}T12:00:00`).toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" });
  }

  // ---------- drawing ----------
  _render() {
    if (!this._root || !this._days) return;
    const items = this._allItems();
    this._labelDay();
    if (!this.$menu.hidden) this._renderMenu();
    // Filters over every kept day. Each chip's count is what that chip would show with the other two filters kept
    // (owner 2026-12-06: with the doorbell picked, "People 124" still counted every camera).
    const order = Object.keys(this.c.cameras);
    // Every camera is listed, events or not (owner 2026-12-06: from the sidebar a day where only one camera recorded
    // had no camera chips): a chip opens that camera's timeline with live on top.
    const cams = [...new Set(order.concat(items.map((i) => i.s), this._cam ? [this._cam] : []))]
      .sort((a, b) => (order.indexOf(a) + 1 || 99) - (order.indexOf(b) + 1 || 99));
    // A camera's own page (opened from that camera) has no camera row: another camera's timeline is picked from the
    // page before (owner 2026-12-15: the row only swapped the camera on top). The History list keeps it. Its type and
    // zone rows offer only what that camera has (not another camera's "Door 0").
    const camPage = !!(this._cam && this._fromNav);
    const own = camPage ? items.filter((i) => i.s === this._cam) : items;
    const groups = GROUP_ORDER.filter((g) => own.some((i) => i.group === g));
    if (this._kind && !groups.includes(this._kind)) this._kind = null;
    const zorder = Object.keys(this.c.zones || {});
    const zones = [...new Set(own.flatMap((i) => (i.zones.length ? i.zones : [NOZONE])))]
      .sort((a, b) => (a === NOZONE) - (b === NOZONE) || (zorder.indexOf(a) + 1 || 50) - (zorder.indexOf(b) + 1 || 50) || a.localeCompare(b));
    if (this._zone && !zones.includes(this._zone)) this._zone = null;
    const forCam = items.filter((i) => this._match(i, { cam: false }));
    const forKind = items.filter((i) => this._match(i, { kind: false }));
    const forZone = items.filter((i) => this._match(i, { zone: false }));
    const chip = (attr, val, label, on, n) => `<button class="chip${on ? " on" : ""}${n === 0 ? " zero" : ""}" data-${attr}="${esc(val)}" aria-pressed="${on}">` +
      `${esc(label)}${n === undefined ? "" : `<span class="n">${n}</span>`}</button>`;
    this.$cams.innerHTML = !camPage && cams.length > 1 ? [chip("cam", "", "All cameras", !this._cam)]
      .concat(cams.map((s) => chip("cam", s, this._camName(s), this._cam === s, forCam.filter((i) => i.s === s).length))).join("") : "";
    this.$kinds.innerHTML = groups.length > 1 ? [chip("kind", "", "All events", !this._kind)]
      .concat(groups.map((g) => chip("kind", g, GROUP_LABEL[g], this._kind === g, forKind.filter((i) => i.group === g).length))).join("") : "";
    const inZone = (z) => forZone.filter((i) => this._inZone(i, z)).length;
    this.$zones.innerHTML = zones.length > 1 ? [chip("zone", "", "All zones", !this._zone)]
      .concat(zones.map((z) => chip("zone", z, this._zoneName(z), this._zone === z, inZone(z)))).join("") : "";
    this.$filt.hidden = (camPage || cams.length < 2) && groups.length < 2 && zones.length < 2;
    this.$sbtn.hidden = !this.c.ai;
    const rs = this.c.respond || {};
    const respond = !!(rs.url && this._cam && (rs.cameras || []).includes(this._cam));
    this.$resp.hidden = !respond;
    if (respond && this.$resp.getAttribute("href") !== rs.url) this.$resp.setAttribute("href", rs.url);
    this._side();
    this._fitBar();
    if (this.$filt.hidden) this.$filters.hidden = true;
    else if (this._openFilters) this.$filters.hidden = false;
    if (this._days && this._items) this._openFilters = false;
    this._filtOn();
    this._chipsToOn();
    const vis = this._visible();
    // On top: an event that was picked; else with one camera picked, that camera live; else the newest event (shown
    // as a picture until Play).
    if (this._picked && !vis.some((i) => i.base === this._sel)) this._picked = false;
    const live = this._cam || this._recCam;   // (_recCam: a recording in progress was tapped in the list of all cameras)
    if (!this._picked && live && this._showLive(live)) { /* live */ }
    else if (!this._picked) {
      this._hideLive();
      const newest = vis.find((i) => !i.rec);
      if (newest) { if (newest.base !== this._sel) this._cue(newest); } else this._stop();
    }
    this.$livebtn.hidden = !(this._cam && !this._liveEl && !this._rtcWait && this._canLive(this._cam));
    this._renderList(vis);
  }

  _renderMenu() {
    this.$menu.innerHTML = this._allDays().map((d) => {
      const c = dayCache.get(`${this.c.root}/${d}`);
      const on = d === (this._viewDay || this._day);
      return `<button class="mi${on ? " on" : ""}" role="option" aria-selected="${on}" data-day="${d}">` +
        `<span>${esc(this._dayLabel(d))}</span><span class="n">${c ? c.length : ""}</span></button>`;
    }).join("") || `<div class="mi">Nothing recorded yet</div>`;
  }

  // The list's events, after the filter rows: those are the top of the list, so they scroll away with it (owner
  // 2026-12-08: no room for events). They stay in place (taken out, a chip row would lose its sideways scroll).
  _setList(html) {
    for (const n of [...this.$list.childNodes]) if (n !== this.$filters) n.remove();
    this.$list.insertAdjacentHTML("beforeend", html);
  }

  _renderList(vis) {
    const keep = this.$list.scrollTop;
    const scope = this.c.scope ? ` (${this.c.scope})` : "";
    if (!this._day) { this._setList(`<div class="empty">Nothing recorded yet. Camera events show up here as they happen${esc(scope)}.</div>`); return; }
    const filtered = !!(this._kind || this._zone);
    const S = this._search;
    const multi = (S || new Set((this._items || []).map((i) => i.s)).size > 1) && !this._cam;
    const row = (i) => {
      const l2 = [timeOf(i.t), i.rec ? "Recording…" : i.missed ? missedText(i) : i.mp4 || i.nest ? dur(i.len) : "no video"];
      if (multi) l2.unshift(this._camName(i.s));
      if (multi && i.rec) l2.splice(1, 1);   // (its time is now, and a long camera name needs the room)
      const why = S && S.why && S.why.get(`${i.day}/${i.base}`);
      return `<div class="row${i.base === this._sel ? " sel" : ""}${i.missed ? " missed" : ""}${i.rec ? " rec" : ""}" data-b="${esc(i.base)}" role="button" tabindex="0">` +
        `<div class="th">${i.rec ? "" : `<img alt="" decoding="async" data-day="${i.day}" data-f="${esc(i.webp || i.jpg || "")}">`}</div>` +
        `<div class="tx"><div class="t1">${esc([title(i), this._zoneLabel(i)].filter(Boolean).join(" · "))}</div>` +
        `<div class="t2">${esc(l2.join(" · "))}</div>${why ? `<div class="why">${esc(why)}</div>` : ""}</div></div>`;
    };
    const byDay = new Map();
    for (const i of vis) { if (!byDay.has(i.day)) byDay.set(i.day, []); byDay.get(i.day).push(i); }
    let h = "";
    if (S) {
      // A search: what it found, newest first, each day headed (it may span all of them)
      const n = this._allItems().filter((i) => !this._cam || i.s === this._cam).length;
      if (S.busy) h = `<div class="sres"><div class="spin"></div>Looking through ${n} events for “${esc(S.q)}”…</div>`;
      else if (S.error === "no_ai") h = `<div class="sres">To search, choose an AI task in Best Nest Camera's options.</div>`;
      else if (S.error) h = `<div class="sres">The search didn't work. Try again.</div>`;
      else {
        h = `<div class="sres">${vis.length ? `${vis.length} ${vis.length === 1 ? "event matches" : "events match"}` : "Nothing matches"} “${esc(S.q)}”</div>`;
        for (const [d, rows] of byDay) h += `<div class="dh" data-day="${d}">${esc(this._dayLabel(d))}</div>` + rows.map(row).join("");
      }
    } else this._shownDays().forEach((d, k) => {
      const rows = byDay.get(d) || [];
      if (!rows.length && this._filtered()) return;   // a filtered list only has the days with something in it
      // A heading for each day but the top one (the day button names it), as in the Nest app; a top day with nothing
      // that passes the filter is left out, so the next day's heading is the first thing in the list.
      if (k) h += `<div class="dh" data-day="${d}">${esc(this._dayLabel(d))}</div>`;
      if (!rows.length) {
        h += `<div class="row none" data-day="${d}"><div class="th ico"><ha-icon icon="mdi:cancel"></ha-icon></div>` +
          `<div class="tx"><div class="t1">${filtered ? "No events match the filter" : "No events recorded"}</div></div></div>`;
        return;
      }
      for (const i of rows) h += row(i);
    });
    if (!S && !vis.length && !this._moreDays())
      h += `<div class="row none"><div class="th ico"><ha-icon icon="mdi:cancel"></ha-icon></div><div class="tx"><div class="t1">` +
        `${this._kind || this._zone ? "No events match the filter" : `Nothing from the ${esc(this._camName(this._cam || "").toLowerCase())} camera in the last ${esc(String(this.c.keep_days))} days`}</div></div></div>`;
    if (!S && !this._moreDays())
      h += `<div class="foot">${esc([this.c.scope && this.c.scope.replace(/^./, (c) => c.toUpperCase()), `kept ${this.c.keep_days} days`].filter(Boolean).join(" · "))}</div>`;
    this._setList(h);
    this.$list.scrollTop = keep;
    // New events (and day headings) slide in, one after another; ones already shown stay still when the list redraws.
    // The list often redraws a few times as it loads: a row still sliding in carries on from where it was. Rows there
    // when the page opens don't move (owner 2026-12-07: opening a camera should be only its picture growing).
    const seen = this._seenRows || (this._seenRows = new Map()), now = performance.now();
    const quiet = now < (this._quietUntil || 0);
    let k = 0;
    for (const el of this.$list.querySelectorAll(".row[data-b], .dh")) {
      const key = el.dataset.b || `day ${el.dataset.day}`;
      let s = seen.get(key);
      if (!s && el.dataset.b && (s = seen.get(shortBase(key)))) seen.set(key, s);   // it was there while it was being recorded
      if (!s) seen.set(key, s = { t: quiet ? -1e9 : now, d: quiet ? 0 : Math.min(k++, 10) * 35 });
      const late = now - s.t;
      if (late > s.d + 340) continue;
      el.style.animationDelay = `${s.d - late}ms`;
      el.classList.add("in");
    }
    this._labelDay();
    // Pictures: ~15 KB stills / ~30-80 KB moving ones. The first screenful loads now; the rest are signed only as they come
    // near the screen. (2026-12-08: lazy pictures signed up front loaded an hour later on a scroll, with expired signatures,
    // and five of those at once got the phone banned by Home Assistant: "Offline".)
    const imgs = [...this.$list.querySelectorAll("img[data-f]")].filter((img) => img.dataset.f);
    const io = this._thumbIO();
    if (io) io.disconnect();   // this pass covers every picture in the list; forget rows the render removed
    imgs.forEach((img, k) => { if (k < 9 || !io) this._thumb(img); else io.observe(img); });
    // A short list (a quiet day, a filter): the next day too, until the screen is full.
    if (this.$list.scrollHeight <= this.$list.clientHeight + 200 && this._moreDays()) setTimeout(() => this._more(), 0);
  }

  // One observer per list scroller: the list itself when it scrolls (fill), else the page.
  _thumbIO() {
    if (!window.IntersectionObserver) return null;
    const root = getComputedStyle(this.$list).overflowY === "visible" ? null : this.$list;
    if (this._io && this._ioRoot === root) return this._io;
    if (this._io) this._io.disconnect();
    this._ioRoot = root;
    this._io = new IntersectionObserver((es) => {
      for (const e of es) if (e.isIntersecting) { this._io.unobserve(e.target); if (e.target.isConnected) this._thumb(e.target); }
    }, { root, rootMargin: "600px 0px" });
    return this._io;
  }

  async _thumb(img, retry) {
    try {
      const url = await this._sign(img.dataset.day, img.dataset.f, retry);
      img.onload = () => img.classList.add("ok");
      img.onerror = () => { if (!retry) this._thumb(img, true); else img.dataset.err = "1"; };
      img.src = url;
    } catch (e) { img.dataset.err = "1"; /* the file went (pruned) */ }
  }

  // ---------- the player ----------
  // Shows an event's picture with a Play button (the newest event when the page opens).
  async _cue(i) {
    const shown = !this.$player.hidden;
    this._hideLive();
    this._sel = i.base;
    this._cur = i;
    this._parts = null;
    this.$player.hidden = false;
    for (const r of this.$list.querySelectorAll(".row")) r.classList.toggle("sel", r.dataset.b === i.base);
    this.$video.pause(); this.$video.removeAttribute("src"); this.$video.load(); this.$video.hidden = true;
    this._track = null; this.$box.hidden = true;
    const tall = () => { this.$frame.classList.toggle("portrait", /doorbell/.test(i.s)); this._side(); };   // doorbells are tall (3:4)
    if (shown) this._sized(tall); else tall();
    this.$pill.textContent = `${timeOf(i.t)} · ${this._camName(i.s)}`;
    this.$play.hidden = !(i.mp4 || i.nest);
    if (this.$livebtn) this.$livebtn.hidden = !(this._cam && this._canLive(this._cam));
    this.$still.classList.remove("ok");
    this.$still.removeAttribute("src");
    this.$still.hidden = false;
    if (i.jpg) {
      const url = await this._sign(i.day, i.jpg).catch(() => "");
      if (url && this._cur === i) { this.$still.src = url; this._glow(url); }
    }
  }

  // A change that gives the picture another size: it grows or shrinks into it, and the list goes along.
  _sized(change) {
    const from = calm() ? null : this.$frame.getBoundingClientRect();
    change();
    if (from) resize(this.$frame, from, this.$frame.getBoundingClientRect());
  }

  // The glow behind the player: the picture it shows (the camera's latest, or the event's).
  _glow(url) {
    if (!this.$player) return;
    if (url) this.$player.style.setProperty("--glow", `url("${String(url).replace(/"/g, "%22")}")`);
    this.$player.classList.toggle("noglow", !url);
  }
  _snapUrl(s) {
    const st = this._hass && this._hass.states[`camera.bestnest_${s}_snapshot`];
    return st && st.attributes.entity_picture ? `${st.attributes.entity_picture}&v=${st.attributes.snapshot_time || 0}` : "";
  }

  async _open(base) {
    const i = this._visible().find((x) => x.base === base) || (this._items || []).find((x) => x.base === base);
    if (!i) return;
    if (i.rec) {   // still being recorded: its camera, live
      this._picked = false;
      this._recCam = i.s;
      this._render();
      this.$player.scrollIntoView({ block: "nearest", behavior: "smooth" });
      return;
    }
    this._recCam = null;
    this._picked = true;
    await this._cue(i);
    this._play();
    this.$player.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }

  _play() {
    const i = this._cur;
    if (!i) return;
    this._parts = [];
    if (i.nest) this._parts.push({ f: i.nest, label: "Nest's clip", bx: i.nestboxes });
    if (i.mp4) this._parts.push({ f: i.mp4, label: "", bx: i.boxes });
    if (!this._parts.length) return;
    this._picked = true;
    this.$play.hidden = true;
    this.$still.hidden = true;
    this.$video.hidden = false;
    this._part = -1;
    this._nextPart();
  }

  async _nextPart() {
    const i = this._cur;
    if (!i || !this._parts) return;
    if (this._part + 1 >= this._parts.length) { this.$play.hidden = false; return; } // played through: Play replays it
    this._part += 1;
    const p = this._parts[this._part];
    this.$pill.textContent = [timeOf(i.t), this._camName(i.s), p.label].filter(Boolean).join(" · ");
    this._loadTrack(i, p);
    try {
      const url = await this._sign(i.day, p.f);
      if (this._cur !== i) return;
      this.$video.src = url;
      const pr = this.$video.play();
      if (pr && pr.catch) pr.catch(() => {});
    } catch (e) { this.$pill.textContent = "This clip is gone"; }
  }

  // ---------- the yellow box over the playing clip ----------
  async _loadTrack(i, p) {
    this._track = null;
    this.$box.hidden = true;
    if (!p.bx) return;
    try {
      const url = await this._sign(i.day, p.bx);
      const txt = await (await fetch(url)).text();
      const m = /<desc>([\s\S]*?)<\/desc>/.exec(txt);
      const d = m ? JSON.parse(m[1]) : null;
      if (this._cur === i && this._parts && this._parts[this._part] === p && d && Array.isArray(d.b)) { this._track = d.b; this._drawBox(); }
    } catch (e) { /* no box for this clip */ }
  }

  _drawBox() {
    const v = this.$video, b = this.$box;
    if (!b) return;
    const r = this._track && !v.hidden && v.videoWidth ? boxSpan(this._track, v.currentTime) : null;
    if (!r) { b.hidden = true; return; }
    // The picture inside the frame (object-fit: contain), then the box a little padded (8% of its size + 4 px).
    const fw = this.$frame.clientWidth, fh = this.$frame.clientHeight;
    const sc = Math.min(fw / v.videoWidth, fh / v.videoHeight), cw = v.videoWidth * sc, ch = v.videoHeight * sc;
    let x1 = r[1] * cw, y1 = r[2] * ch, x2 = r[3] * cw, y2 = r[4] * ch;
    const px = 0.08 * (x2 - x1) + 4, py = 0.08 * (y2 - y1) + 4;
    x1 = Math.max(0, x1 - px); y1 = Math.max(0, y1 - py); x2 = Math.min(cw, x2 + px); y2 = Math.min(ch, y2 + py);
    b.style.transform = `translate(${((fw - cw) / 2 + x1).toFixed(1)}px, ${((fh - ch) / 2 + y1).toFixed(1)}px)`;
    b.style.width = `${(x2 - x1).toFixed(1)}px`;
    b.style.height = `${(y2 - y1).toFixed(1)}px`;
    b.hidden = false;
  }

  _boxLoop() {
    cancelAnimationFrame(this._raf);
    const step = () => { this._drawBox(); if (!this.$video.paused && !this.$video.ended) this._raf = requestAnimationFrame(step); };
    step();
  }

  // ---------- live ----------
  // The picked camera live on top (its Cameras dashboard card: same look, "● LIVE" label, controls), until an event is
  // tapped. False if the WebRTC Camera card isn't loaded (then the newest event shows as before).
  // Live: the WebRTC Camera card when it's installed (go2rtc's stream, shared with the recordings); otherwise Home
  // Assistant's own camera player on the Nest camera (a picture-entity card in live view; config `entities`).
  _canLive(s) {
    const e = (this.c.entities || {})[s];
    return !!s && (!!customElements.get("webrtc-camera") || !!(e && this._hass && this._hass.states[e]));
  }

  _showLive(s) {
    if (!this._canLive(s)) return false;
    // The sidebar page isn't a dashboard, so Home Assistant doesn't load the dashboards' resources there: load the
    // WebRTC Camera card from them first (once), so live looks like the camera cards ("● LIVE", controls).
    if (!customElements.get("webrtc-camera") && this._hass && !this._rtcTried) {
      this._rtcTried = true; this._rtcWait = true;
      loadWebrtcCard(this._hass).then(() => { this._rtcWait = false; if (this.$list) this._render(); });
      return true;
    }
    const rtc = !!customElements.get("webrtc-camera");
    if (!rtc && !this._helpers) {
      window.loadCardHelpers().then((h) => { this._helpers = h; if (this._cam === s) this._showLive(s); });
      return true;
    }
    // (Home Assistant's own player gives way to the WebRTC card once that has loaded)
    if (this._liveEl && this._liveS === s && !(rtc && this._liveEl.classList.contains("bnlive"))) return true;
    this._hideLive();
    // The card that was already playing this camera (a camera card elsewhere on the page can hand itself over:
    // window.__camHandoff; or the same one again after "Back to live"): moved here as it is, so the picture carries on
    // without a new stream or buffering.
    const ho = this._src && this._src.stream === s ? this._src
      : window.__camHandoff && window.__camHandoff.stream === s && Date.now() - window.__camHandoff.t < 20000 ? window.__camHandoff : null;
    this._sel = null; this._cur = null; this._parts = null; this._track = null;
    this.$video.pause(); this.$video.removeAttribute("src"); this.$video.load(); this.$video.hidden = true;
    this.$still.hidden = true; this.$play.hidden = true; this.$box.hidden = true;
    this.$player.hidden = false;
    this.$frame.classList.toggle("portrait", /doorbell/.test(s));
    this._side();
    this.$pill.textContent = "";
    this._glow(this._snapUrl(s));
    let el;
    if (ho && ho.card) {
      window.__camHandoff = null;
      this._src = ho;
      el = ho.card;
      // Its shape lives on the camera card it came from (--bn-shape): taken along, or the player falls back to 16:9
      // (owner 2026-12-06: the 3:4 doorbell from the Outside tab showed 630 px wide in a 266 px frame, "zoomed in").
      const shape = ho.parent && ho.parent.nodeType === 1 ? getComputedStyle(ho.parent).getPropertyValue("--bn-shape").trim() : "";
      if (shape && !el.style.getPropertyValue("--bn-shape")) el.style.setProperty("--bn-shape", shape);
      el.__adopted = true;   // its tap no longer opens history; its history icon hidden while here
      ho.want = el.__bnWant || "viewer";
      if (window.bestNestWant) window.bestNestWant(el, "opened");   // if it has to start again, it goes first
      const ic = el.querySelector && el.querySelector(".controls .history");
      if (ic) ic.style.display = "none";
    } else if (customElements.get("best-nest-camera-card")) {
      // The camera card itself (the one every dashboard uses): the same picture, name and ● LIVE pill, controls and
      // pinch zoom everywhere. No history icon here: this is the history.
      el = document.createElement("best-nest-camera-card");
      el.classList.add("bncard");
      el.setConfig({ camera: s, name: this._camName(s), history: false });
      el.want = "opened";   // it starts before any other camera
    } else if (!rtc) {
      el = this._helpers.createCardElement({ type: "picture-entity", entity: this.c.entities[s], camera_view: "live",
                                             show_name: false, show_state: false, tap_action: { action: "none" } });
      el.classList.add("bnlive");
    } else {
      el = document.createElement("webrtc-camera");
      el.__noHistory = true;   // no history icon on the live picture of the history page itself
      el.__bestnest = true;    // Best Nest Camera's camera behaviour (best-nest-camera-card.js: WebRTC first, ...)
      const base = window.bestNestCameraConfig ? window.bestNestCameraConfig(s, this._camName(s)) : { url: s, muted: true, ui: true, intersection: 0 };
      el.setConfig(Object.assign(base, (this.c.live || {})[s] || {}));
    }
    el.hass = this._hass;
    this.$frame.insertBefore(el, this.$pill);
    this._liveEl = el; this._liveS = s;
    for (const r of this.$list.querySelectorAll(".row.sel")) r.classList.remove("sel");
    return true;
  }

  _hideLive() {
    if (!this._liveEl) return;
    const el = this._liveEl;
    if (this._src && el === this._src.card) {
      // A handed-over card goes back to its place on the page it came from. Off screen it stops 5 s later; back on
      // that page within the 5 s, it never stopped.
      el.__adopted = false;
      if (window.bestNestWant) window.bestNestWant(el, this._src.want || "viewer");
      const ic = el.querySelector && el.querySelector(".controls .history");
      if (ic) ic.style.display = "";
      const { parent, next } = this._src;
      if (parent) parent.insertBefore(el, next && next.parentNode === parent ? next : null); else el.remove();
    } else el.remove();   // removing our own card closes its stream
    this._liveEl = null; this._liveS = null;
  }

  _stop() {
    this._hideLive();
    this._sel = null; this._cur = null; this._parts = null; this._track = null;
    if (this.$box) this.$box.hidden = true;
    if (!this.$player) return;
    this.$player.hidden = true;
    this.$video.pause(); this.$video.removeAttribute("src"); this.$video.load();
  }
}

if (!customElements.get("best-nest-history-card")) customElements.define("best-nest-history-card", BestNestHistoryCard);
window.customCards = window.customCards || [];
window.customCards.push({ type: "best-nest-history-card", name: "Best Nest Camera history",
  description: "Your Nest cameras' recorded events, Nest-app style, with moving thumbnails and a box that follows motion." });

// The sidebar page (the integration registers it). A header (menu button, title) and tabs: the camera tabs (option
// camera_tabs; default "Cameras" + "Doorbell") show a grid of live cameras with each one's last event, and "History"
// shows every camera's events. A camera (tapped in the grid, or ?camera=<stream> from anywhere) opens its timeline:
// live on top, its events below, the filter showing. A tab of one camera opens straight into that camera (owner
// 2026-12-06: "incorporate the camera view I have today, with the cameras on different tabs").
// URL: ?tab=<tab slug>|history, ?camera=<stream> (+ the history card's &day=&event=).
const HISTORY_TAB = "history";
const KEEP_GRID_MS = 30000;
// A tab starts the cameras you can see at once, and the others when they come into view or you have stayed this long.
// Google allows 10 starts a minute for the whole home: going through the tabs to one camera used them all up on cameras
// nobody looked at, and the one that was opened then waited a minute.
const STAY_MS = 4000;
// Motion: short and soft, as on the iPhone; none at all with the system's Reduce Motion.
const EASE = "cubic-bezier(.2,.8,.2,1)";
const calm = () => !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
// Moves el from where `from` was to where it is now (`to`), as one smooth grow or shrink. No fill: nothing stays on it.
function grow(el, from, to) {
  if (!from || !to || !from.width || !to.width || !el.animate) return false;
  const dx = from.left - to.left, dy = from.top - to.top, sx = from.width / to.width, sy = from.height / to.height;
  if (Math.abs(dx) < 2 && Math.abs(dy) < 2 && Math.abs(sx - 1) < .02) return false;
  el.animate([{ transformOrigin: "0 0", transform: `translate(${dx}px, ${dy}px) scale(${sx}, ${sy})` },
              { transformOrigin: "0 0", transform: "none" }], { duration: 340, easing: EASE });
  return true;
}   // a tab's cameras keep playing this long while you look at one camera's timeline
// The player's frame resized from where `from` was to where it is now (`to`): its real width and height change, so
// the picture's label and buttons stay their size (a scale() made them swell, then shrink: owner 2026-12-07 "flash of
// the frame"). The frame is centred in its row, so the start offset allows for that.
function resize(el, from, to) {
  if (!from || !to || !from.width || !to.width || !el.animate) return false;
  const dx = from.left - (to.left + (to.width - from.width) / 2), dy = from.top - to.top;
  if (Math.abs(dx) < 2 && Math.abs(dy) < 2 && Math.abs(from.width - to.width) < 2 && Math.abs(from.height - to.height) < 2) return false;
  el.animate([{ width: `${from.width}px`, height: `${from.height}px`, maxHeight: `${from.height}px`, transform: `translate(${dx}px, ${dy}px)` },
              { width: `${to.width}px`, height: `${to.height}px`, maxHeight: `${to.height}px`, transform: "none" }],
             { duration: 340, easing: EASE });
  return true;
}
const slug = (t) => String(t).toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "tab";
const EVENT_KIND = { camera_person: "Person", camera_motion: "Motion", camera_sound: "Sound", ring: "Doorbell", chime: "Doorbell" };

class BestNestPanel extends HTMLElement {
  constructor() {
    super();
    this._onLoc = () => this._route();
  }

  connectedCallback() {
    window.addEventListener("location-changed", this._onLoc);
    window.addEventListener("popstate", this._onLoc);
    if (this._cfg) this._route();
  }

  disconnectedCallback() {
    window.removeEventListener("location-changed", this._onLoc);
    window.removeEventListener("popstate", this._onLoc);
    this._startRest(false);
    this._lockScroll(false);   // other pages scroll as ever
  }

  // The window's own scrolling off (a camera's page) or back as it was.
  _lockScroll(on) {
    const el = document.documentElement;
    if (on && !this._locked) { this._locked = { v: el.style.overflow }; el.style.overflow = "hidden"; }
    else if (!on && this._locked) { el.style.overflow = this._locked.v; this._locked = null; }
  }

  set narrow(n) { this._narrow = n; if (this._menuBtn) this._menuBtn.narrow = n; }
  // The page's name: the integration's "Title" option (the sidebar shows the same), default "Best Nest Camera"
  set panel(p) { this._panel = p; this._setTitle(); }
  _setTitle() {
    const t = (this._panel && this._panel.config && this._panel.config.title) || "Best Nest Camera";
    if (this.$title) this.$title.textContent = t;
  }

  set hass(h) {
    const first = !this._hass;
    this._hass = h;
    if (!this._root) this._build();
    this.toggleAttribute("dark", !!(h.themes && h.themes.darkMode));
    if (this._menuBtn) this._menuBtn.hass = h;
    // The timeline is made up front (its settings and days load while you look at the grid), so a camera tapped in the
    // grid has its player ready at once and can grow straight into it.
    this._historyCard().hass = h;
    for (const c of this._tiles || []) c.card.hass = h;
    if (this._tiles) this._captions();
    if (first) {
      h.connection.sendMessagePromise({ type: "best_nest/config" })
        .then((r) => { this._cfg = r || {}; }).catch(() => { this._cfg = {}; })
        .finally(() => { this._tabsRow(); this._route(); });
    }
  }

  _build() {
    const r = this._root = this.attachShadow({ mode: "open" });
    r.innerHTML = `<style>
      :host { -webkit-user-select: none; user-select: none; -webkit-touch-callout: none; }
      :host { display: flex; flex-direction: column; height: 100%; background: var(--primary-background-color);
              color: var(--primary-text-color); }
      /* the header is part of the page, as in the iPhone's own apps (no coloured bar) */
      .hdr { flex: 0 0 auto; background: var(--primary-background-color); color: var(--primary-text-color); }
      /* a camera's page is the whole screen, as Nest's: no title or tabs, its own Back arrow (owner 2026-12-08) */
      :host([incam]) .hdr { display: none; }
      /* no safe-area padding here: Home Assistant already puts a custom panel below the status bar (owner 2026-12-06:
         a second status bar's worth of blank space above the header on the iPhone) */
      .bar { display: flex; align-items: center; height: var(--header-height, 56px); padding: 0 4px 0 4px; gap: 4px; }
      .title { font-size: 22px; font-weight: 700; letter-spacing: -.02em; margin-left: 12px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
      /* the tabs: one rounded bar with a raised pill on the open tab, which slides to the tab you pick */
      .tabs { position: relative; display: flex; gap: 2px; overflow-x: auto; scrollbar-width: none; margin: 0 12px 10px; padding: 3px;
              border-radius: 11px; background: rgba(127,127,127,.16); }
      .tabs::-webkit-scrollbar { display: none; }
      .tab { position: relative; z-index: 1; flex: 1 0 auto; border: 0; background: none; color: inherit; font: inherit; font-size: 13.5px;
             font-weight: 600; padding: 7px 14px; border-radius: 8px; cursor: pointer; opacity: .75;
             -webkit-user-select: none; user-select: none; -webkit-tap-highlight-color: transparent; transition: opacity .2s; }
      .tab.on { opacity: 1; }
      .tab:active { opacity: .45; }
      /* the tab underline slides to the tab you pick */
      .ink { position: absolute; left: 0; top: 3px; bottom: 3px; width: 0; border-radius: 8px; background: var(--card-background-color, #fff);
             box-shadow: 0 1px 3px rgba(0,0,0,.12), 0 1px 1px rgba(0,0,0,.06);
             pointer-events: none; transition: transform .3s cubic-bezier(.2,.8,.2,1), width .3s cubic-bezier(.2,.8,.2,1); }
      .ink.now { transition: none; }
      :host([dark]) .ink { background: rgba(255,255,255,.17); box-shadow: 0 1px 4px rgba(0,0,0,.3); }
      .body { position: relative; flex: 1 1 auto; min-height: 0; overflow-y: auto; -webkit-overflow-scrolling: touch; }
      /* the grid kept behind a camera's page: inside the screen, so it doesn't make the page scroll (owner 2026-12-07: a
         swipe on a camera's page moved the whole page up over an empty space) */
      .body > .behind { position: absolute; inset: 0; overflow: hidden; visibility: hidden; opacity: 0; pointer-events: none; z-index: -1; }
      /* opening a camera: a still of its picture where it was, fading out while the player grows from there (owner
         2026-12-08: the grid's picture "popped away"; an iPhone kept drawing the hidden grid's videos until the end) */
      .ghost { position: fixed; z-index: 10; border-radius: 22px; overflow: hidden; pointer-events: none; background: #000; }
      .ghost canvas { width: 100%; height: 100%; display: block; }
      .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 380px), 1fr)); gap: 18px;
              padding: 6px 12px calc(16px + env(safe-area-inset-bottom, 0px)); max-width: 1600px; margin: 0 auto; }
      .cam { min-width: 0; }
      .cam > best-nest-camera-card { border-radius: 22px; overflow: hidden; --ha-card-border-radius: 22px;
             box-shadow: 0 10px 30px rgba(0,0,0,.16); }
      :host([dark]) .cam > best-nest-camera-card { box-shadow: 0 12px 32px rgba(0,0,0,.4); }
      .cap { display: flex; align-items: center; gap: 6px; padding: 8px 6px 2px; font-size: 14px;
             color: var(--secondary-text-color); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
      .cap b { color: var(--primary-text-color); font-weight: 500; }
      .cap ha-icon { --mdc-icon-size: 18px; flex: none; }
      .none { padding: 24px; text-align: center; color: var(--secondary-text-color); }
      /* a tab's cameras rise in one after another; back from a camera, the others fade in (fill "backwards" only: no
         transform stays on a camera afterwards, which would break the iPhone zoom layer's fixed position) */
      .grid.enter > .cam { animation: bnRise .32s cubic-bezier(.2,.8,.2,1) backwards; animation-delay: calc(var(--i, 0) * 45ms); }
      .grid.back > .cam:not(.open) { animation: bnFade .25s ease backwards; }
      @keyframes bnRise { from { opacity: 0; transform: translateY(10px); } }
      @keyframes bnFade { from { opacity: 0; } }
      @media (prefers-reduced-motion: reduce) { *, *::before, *::after { animation: none !important; transition: none !important; } }
    </style>
    <div class="hdr"><div class="bar"><div id="menu"></div><div class="title" id="title"></div></div>
      <div class="tabs" id="tabs" role="tablist"></div></div>
    <div class="body" id="body"></div>`;
    this.$tabs = r.getElementById("tabs");
    this.$body = r.getElementById("body");
    this.$title = r.getElementById("title"); this._setTitle();
    // HA's own menu button: opens the sidebar on a phone, nothing to show where the sidebar is always there.
    this._menuBtn = document.createElement("ha-menu-button");
    this._menuBtn.hass = this._hass; this._menuBtn.narrow = this._narrow;
    r.getElementById("menu").appendChild(this._menuBtn);
    this.$tabs.addEventListener("click", (e) => {
      const b = e.target.closest("[data-tab]");
      if (b && !b.classList.contains("on")) buzz("selection");
      if (b) this._go(`?tab=${b.dataset.tab}`);
    });
  }

  _tabs() { return (this._cfg && this._cfg.tabs) || []; }

  _tabsRow() {
    const tabs = this._tabs().map((t) => ({ id: slug(t.name), name: t.name })).concat([{ id: HISTORY_TAB, name: "History" }]);
    this.$tabs.innerHTML = tabs.map((t) => `<button class="tab" role="tab" data-tab="${t.id}">${esc(t.name)}</button>`).join("") +
      `<div class="ink now" aria-hidden="true"></div>`;
  }

  // The underline under the open tab: slides there (the first time it's just put there).
  _ink() {
    const ink = this.$tabs.querySelector(".ink"), on = this.$tabs.querySelector(".tab.on");
    if (!ink) return;
    if (!on || !on.offsetWidth) { ink.style.width = "0"; return; }
    ink.style.width = `${on.offsetWidth}px`;
    ink.style.transform = `translateX(${on.offsetLeft}px)`;
    if (ink.classList.contains("now")) requestAnimationFrame(() => requestAnimationFrame(() => ink.classList.remove("now")));
  }

  _go(search) {
    history.pushState(null, "", `/${(this._cfg && this._cfg.url_path) || "best-nest"}${search}`);
    window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
  }

  // What the URL asks for: a camera's timeline, the History tab, or a camera tab (the first one by default).
  _route() {
    if (!this._cfg || !this._root) return;
    if (!location.pathname.includes(`/${this._cfg.url_path || "best-nest"}`)) return;
    const q = new URLSearchParams(location.search), tabs = this._tabs();
    const cam = (q.get("camera") || "").toLowerCase();
    let tab = q.get("tab") || "";
    if (!tab) tab = cam ? (slug((tabs.find((t) => t.cameras.includes(cam)) || {}).name || HISTORY_TAB)) : (tabs[0] ? slug(tabs[0].name) : HISTORY_TAB);
    const t = tabs.find((x) => slug(x.name) === tab);
    // A tab of one camera is that camera's timeline, without a Back button.
    if (t && t.cameras.length === 1 && !cam) {
      history.replaceState(null, "", `${location.pathname}?tab=${tab}&camera=${t.cameras[0]}`);
      return this._route();
    }
    for (const b of this.$tabs.querySelectorAll(".tab")) b.classList.toggle("on", b.dataset.tab === tab);
    this._ink(); requestAnimationFrame(() => this._ink());   // (again once laid out: the first time the tabs have no width yet)
    const on = this.$tabs.querySelector(".tab.on");
    if (on && (on.offsetLeft < this.$tabs.scrollLeft || on.offsetLeft + on.offsetWidth > this.$tabs.scrollLeft + this.$tabs.clientWidth))
      this.$tabs.scrollLeft = on.offsetLeft - 8;
    if (cam || tab === HISTORY_TAB || !t) this._showHistory(!!(t && t.cameras.length === 1 && cam === t.cameras[0]), cam);
    else this._showGrid(t);
  }

  // A camera's timeline or History. A camera already playing in the grid is handed over (the same player moves to the
  // timeline: no second stream). The grid stays in the page, hidden, for KEEP_GRID_MS, so going back finds the other
  // cameras still playing; after that it's taken out and they stop (owner 2026-12-06: reuse the streams).
  _showHistory(noback, cam) {
    const tile = cam && (this._tiles || []).find((t) => t.s === cam);
    const inner = tile && tile.card._inner;
    const from = tile && !calm() ? tile.card.getBoundingClientRect() : null;   // where the camera was, to grow from
    const ghost = from ? this._ghost(inner, from) : null;
    this._openCam = cam || null;
    // (only one that is showing its picture: a camera still connecting starts afresh there, see goHistory)
    if (inner && inner.video && inner.__good && !window.__camHandoff)
      window.__camHandoff = { stream: cam, card: inner, parent: inner.parentNode, next: inner.nextSibling, t: Date.now() };
    this._historyCard();
    this._card.toggleAttribute("noback", noback);
    this.toggleAttribute("incam", !!cam && !noback);   // a tab of one camera keeps the tabs (it has no Back)
    // Hidden but still laid out where it was (display: none made the players drop and reconnect their streams); the
    // grid's scroll position is kept for coming back.
    for (const n of [...this.$body.children]) {
      if (n === this._card) continue;
      if (!n.classList.contains("behind")) n._scroll = [this.$body.scrollTop, window.scrollY || 0];   // (the window scrolls on a phone)
      n.classList.add("behind");
      for (const t of n._tiles || []) t.card.leave();   // (those still connecting stop asking: this camera first)
    }
    this._startRest(false);
    if (this._card.parentNode !== this.$body) this.$body.appendChild(this._card);
    this._gridTab = null; this._tiles = null;
    clearTimeout(this._dropTimer);
    this._dropTimer = setTimeout(() => {
      for (const n of [...this.$body.children]) if (n !== this._card && n.classList.contains("behind")) n.remove();
    }, KEEP_GRID_MS);
    this._card.hass = this._hass;
    // A camera's page starts at the top of the screen, whatever the grid was scrolled to (that's kept for Back), and
    // the window stays put while it's open: on the iPhone app Home Assistant leaves ~25 px of room around the panel,
    // enough to drag the page under the status bar (owner 2026-12-08). Only its event list scrolls.
    if (cam && window.scrollY) window.scrollTo(0, 0);
    this._lockScroll(!!cam);
    if (this._card._fit) this._card._fit();   // its height, now the header is gone (or back)
    if (this._card._backVis) this._card._backVis();
    if (calm()) return;
    // Opened from a camera in the grid: its picture grows from there into the player, and that's all (owner
    // 2026-12-07: just a resize, as going back is; no fading). The player shows a few frames later, once the timeline
    // has its camera (longer on a phone): until then the frame waits, out of sight, so it can't flash in at full size.
    if (!from) return;
    const card = this._card;
    let tries = 0;
    const fade = () => {
      if (!ghost || ghost._gone) return;
      ghost._gone = true;
      if (!ghost.animate) { ghost.remove(); return; }
      ghost.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 300, easing: "ease-out", fill: "forwards" }).onfinish = () => ghost.remove();
    };
    setTimeout(fade, 1500);   // whatever happens, it never stays
    const go = () => {
      const frame = card.$frame, player = card.$player;
      if (!frame || !player) return fade();
      if (player.hidden || !frame.offsetWidth) {
        if (++tries < 45) { frame.style.visibility = "hidden"; return requestAnimationFrame(go); }
        frame.style.visibility = ""; return fade();
      }
      frame.style.visibility = "";
      resize(frame, from, frame.getBoundingClientRect());
      fade();
    };
    go();
  }

  // A still of a camera's picture at its place in the grid (its live frame, else its snapshot), on top of everything.
  _ghost(inner, r) {
    const g = document.createElement("div");
    g.className = "ghost";
    Object.assign(g.style, { left: `${r.left}px`, top: `${r.top}px`, width: `${r.width}px`, height: `${r.height}px` });
    const v = inner && inner.video;
    try {
      if (!v || !v.videoWidth) return null;
      const c = document.createElement("canvas"), d = Math.min(2, window.devicePixelRatio || 1);
      c.width = Math.round(r.width * d); c.height = Math.round(r.height * d);
      const s = Math.max(c.width / v.videoWidth, c.height / v.videoHeight), w = v.videoWidth * s, h = v.videoHeight * s;
      c.getContext("2d").drawImage(v, (c.width - w) / 2, (c.height - h) / 2, w, h);
      g.appendChild(c);
    } catch (e) { return null; }
    this.shadowRoot.appendChild(g);
    return g;
  }

  _historyCard() {
    if (!this._card) {
      this._card = document.createElement("best-nest-history-card");
      this._card.setConfig({ fill: true, page: true });
    }
    return this._card;
  }

  _showGrid(t) {
    // The camera cards draw with the WebRTC Camera card, which only dashboards load: load it first (as the timeline's
    // live view does), else they'd fall back to Home Assistant's plain camera picture.
    if (!this._rtcDone) {
      if (!this._rtcP) this._rtcP = loadWebrtcCard(this._hass).finally(() => { this._rtcDone = true; this._route(); });
      return;
    }
    clearTimeout(this._dropTimer);
    // Back from a camera: its picture shrinks from the player back into its place (below), the others fade in.
    const openCam = this._openCam, frame = this._card && this._card.parentNode && this._card.$frame;
    const from = openCam && frame && !calm() ? frame.getBoundingClientRect() : null;
    this._openCam = null;
    this.removeAttribute("incam");
    this._lockScroll(false);   // (before the grid's scroll comes back)
    if (this._card && this._card.parentNode) this._card.remove();   // first: a camera on the timeline goes home
    const show = (grid) => {
      for (const n of [...this.$body.children]) {   // other tabs' grids stop
        if (n === grid) continue;
        for (const t of n._tiles || []) t.card.leave();
        n.remove();
      }
      for (const t of grid._tiles || []) t.card.wait();
      if (grid.parentNode !== this.$body) this.$body.appendChild(grid);
      grid.classList.remove("behind");
      if (grid._scroll) { this.$body.scrollTop = grid._scroll[0]; if (grid._scroll[1]) window.scrollTo(0, grid._scroll[1]); grid._scroll = null; }
      // Coming in: back from a camera (it shrinks home), or a tab opening (its cameras rise in one after another).
      const tile = from && (grid._tiles || []).find((x) => x.s === openCam);
      const cams = [...grid.children].filter((n) => n.classList.contains("cam"));
      cams.forEach((n, i) => { n.style.setProperty("--i", Math.min(i, 8)); n.classList.toggle("open", !!tile && n === tile.card.parentNode); });
      grid.classList.remove("enter", "back");
      void grid.offsetWidth;   // restart the animation
      grid.classList.add(tile ? "back" : "enter");
      clearTimeout(grid._animT);
      grid._animT = setTimeout(() => grid.classList.remove("enter", "back"), 900);
      if (tile) requestAnimationFrame(() => grow(tile.card, from, tile.card.getBoundingClientRect()));
      this._startSeen(grid);
    };
    // Each tab's grid is kept, so coming back finds its cards where they were (a camera handed over to the
    // timeline goes back into its own place).
    const kept = (this._grids || (this._grids = {}))[t.name];
    if (kept) {
      this._gridTab = t.name; this._tiles = kept.tiles;
      show(kept.grid);
      for (const c of this._tiles) c.card.hass = this._hass;
      this._captions();
      return;
    }
    this._gridTab = t.name;
    const grid = document.createElement("div");
    grid.className = "grid";
    this._tiles = t.cameras.map((cs) => {
      const wrap = document.createElement("div");
      wrap.className = "cam";
      const card = document.createElement("best-nest-camera-card");
      card.setConfig({ camera: cs, name: (this._cfg.cameras || {})[cs] || cs });
      card.want = "page";
      card.hass = this._hass;
      const cap = document.createElement("div");
      cap.className = "cap";
      wrap.append(card, cap);
      grid.appendChild(wrap);
      return { s: cs, card, cap };
    });
    grid._tiles = this._tiles;
    if (!this._tiles.length) grid.innerHTML = `<div class="none">No cameras on this tab.</div>`;
    this._grids[t.name] = { grid, tiles: this._tiles };
    show(grid);
    this.$body.scrollTop = 0;
    this._captions();
  }

  // The cameras in view start now, the others as they come into view, or all once the tab has been open for STAY_MS.
  _startSeen(grid) {
    this._startRest(false);
    const cards = (grid._tiles || []).map((t) => t.card);
    if (!("IntersectionObserver" in window)) { for (const c of cards) c.start(); return; }
    const seen = new Set();
    let first = true;
    const go = (c) => { if (this._seenIo === io && seen.has(c)) { io.unobserve(c); c.start(); } };
    const io = this._seenIo = new IntersectionObserver((es) => {
      for (const e of es) {
        if (!e.isIntersecting) { seen.delete(e.target); continue; }
        seen.add(e.target);
        if (first) go(e.target); else setTimeout(go, 250, e.target);   // (not those a flick only passes)
      }
      first = false;
    });
    for (const c of cards) io.observe(c);
    this._seenGrid = grid;
    this._seenT = setTimeout(() => this._startRest(true), STAY_MS);
  }

  _startRest(go) {
    clearTimeout(this._seenT);
    if (this._seenIo) this._seenIo.disconnect();
    if (go && this._seenGrid) for (const t of this._seenGrid._tiles || []) t.card.start();
    this._seenIo = this._seenGrid = null;
  }

  // Under each camera: its latest Nest event (person / motion / sound / ring) and when, as on the camera cards.
  _captions() {
    const h = this._hass, now = new Date();
    for (const { s, cap } of this._tiles || []) {
      let best = null;
      for (const e of (this._cfg.events || {})[s] || []) {
        const st = h.states[e];
        const t = st && Date.parse(st.state);
        if (t && (!best || t > best.t)) best = { t, type: st.attributes.event_type };
      }
      let html;
      if (!best) html = `<ha-icon icon="mdi:history"></ha-icon>No activity reported yet`;
      else {
        const d = new Date(best.t), mins = Math.max(0, Math.round((now - d) / 60000));
        const ago = mins < 1 ? "just now" : mins < 60 ? `${mins} min ago` : mins < 1440 ? `${Math.round(mins / 60)} h ago` : `${Math.round(mins / 1440)} d ago`;
        const day = d.toDateString() === now.toDateString() ? "" : ` ${d.toLocaleDateString([], { weekday: "short" })}`;
        const kind = EVENT_KIND[best.type] || String(best.type || "Event").replace(/^camera_/, "").replace(/^./, (c) => c.toUpperCase());
        html = `<ha-icon icon="mdi:history"></ha-icon>Last: <b>${esc(kind)}</b> · ${d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}${day} · ${ago}`;
      }
      if (cap.__html !== html) { cap.__html = html; cap.innerHTML = html; }
    }
  }
}
if (!customElements.get("best-nest-panel")) customElements.define("best-nest-panel", BestNestPanel);

// ---------- the timeline card ----------
// Best Nest Camera timeline: the latest events across all cameras (sensor.bestnest_timeline's entries, newest first): a moving
// thumbnail, "Front Yard · Person", the AI caption when there is one, the time. New since "Mark as seen" get a dot.
// A tap opens that event on the Best Nest Camera page. Config: entity, max (rows, default 6), title.
const TL_KIND = { ring: "Doorbell", package: "Package", person: "Person", motion: "Motion", sound: "Sound", test: "Test", open: "Door opened", unlock: "Door unlocked" };
const tlSigned = new Map();
class BestNestTimelineCard extends HTMLElement {
  setConfig(c) { this.c = { entity: "sensor.bestnest_timeline", max: 6, title: "Camera timeline", ...c }; }
  getCardSize() { return 2 + Math.min(this.c.max, 6); }
  set hass(h) {
    this._hass = h;
    if (!this.shadowRoot) this._build();
    if (!this._zones) {
      this._zones = {};
      h.connection.sendMessagePromise({ type: "best_nest/config" }).then((r) => { this._zones = r.zones || {}; this._sig = null; this._render(); }).catch(() => {});
    }
    this._render();
  }
  _build() {
    const r = this.attachShadow({ mode: "open" });
    r.innerHTML = `<style>
      :host { -webkit-user-select: none; user-select: none; -webkit-touch-callout: none; }
      ha-card { padding: 12px 14px 8px; }
      .hd { display: flex; align-items: center; gap: 8px; margin-bottom: 6px; }
      .hd b { font-size: 16px; flex: 1; }
      .hd .n { font-size: 12px; font-weight: 700; color: var(--text-primary-color, #fff); background: var(--primary-color); border-radius: 999px; padding: 1px 8px; }
      .hd button { all: unset; cursor: pointer; font-size: 13px; color: var(--primary-color); font-weight: 600; }
      .row { display: flex; gap: 12px; align-items: center; padding: 7px 0; cursor: pointer; border-top: 1px solid var(--divider-color, rgba(0,0,0,.08)); }
      .row:first-of-type { border-top: 0; }
      .pic { width: 56px; height: 56px; border-radius: 12px; object-fit: cover; flex: none; background: rgba(127,127,127,.15); }
      .tx { flex: 1; min-width: 0; }
      .t1 { font-size: 14px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
      .t2 { font-size: 13px; color: var(--secondary-text-color); margin-top: 2px; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
      .new { width: 8px; height: 8px; border-radius: 50%; background: var(--primary-color); flex: none; }
      .empty { color: var(--secondary-text-color); font-size: 14px; padding: 8px 0; }
      /* new events slide in at the top (one after another the first time); a row presses in a little */
      .row { transition: opacity .15s; -webkit-tap-highlight-color: transparent; }
      .row:active { opacity: .6; }
      .row.in { animation: bnRise .34s cubic-bezier(.2,.8,.2,1) backwards; animation-delay: calc(var(--i, 0) * 40ms); }
      .pic { transition: opacity .3s; }
      .pic:not([src]) { opacity: 0; }
      @keyframes bnRise { from { opacity: 0; transform: translateY(-8px); } }
      @media (prefers-reduced-motion: reduce) { *, *::before, *::after { animation: none !important; transition: none !important; } }
    </style><ha-card><div class="hd"><b></b><span class="n" hidden></span><button hidden>Mark as seen</button></div><div class="list"></div></ha-card>`;
    r.querySelector(".hd button").addEventListener("click", (e) => {
      e.stopPropagation();
      this._hass.connection.sendMessagePromise({ type: "best_nest/timeline_seen" }).catch(() => {});
    });
    r.querySelector(".list").addEventListener("click", (e) => {
      const row = e.target.closest(".row");
      if (!row) return;
      // A recording: that event in the history; a quick look or a door without one: the camera's history (live on top).
      const url = row.dataset.b ? `/best-nest?camera=${row.dataset.s}&day=${row.dataset.d}&event=${encodeURIComponent(row.dataset.b)}`
        : row.dataset.s ? `/best-nest?camera=${row.dataset.s}` : "/best-nest";
      history.pushState(null, "", url);
      window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
    });
  }
  async _pic(img, d, b, moved, look) {
    const get = async (path) => {
      const hit = tlSigned.get(path);
      if (hit && hit.exp > Date.now()) return hit.url;
      const r = await this._hass.connection.sendMessagePromise({ type: "auth/sign_path", path, expires: 3600 });
      const url = this._hass.hassUrl ? this._hass.hassUrl(r.path) : r.path;
      tlSigned.set(path, { url, exp: Date.now() + 3000 * 1000 });
      return url;
    };
    const base = `/media/local/bestnest/${d}/${b}`;
    try {
      if (look) { img.src = await get(`/media/local/bestnest/.looks/${look}.webp`); return; }   // the quick look (moving)
      if (!b) return;
      if (moved) { img.onerror = async () => { img.onerror = null; img.src = await get(`${base}.jpg`); }; img.src = await get(`${base}.webp`); }
      else img.src = await get(`${base}.jpg`);
    } catch (e) { /* no picture */ }
  }
  _render() {
    const st = this._hass && this._hass.states[this.c.entity];
    if (!st || !this.shadowRoot) return;
    const sig = `${st.state}|${st.last_updated}|${Object.keys(this._zones || {}).length}`;
    if (sig === this._sig) return;
    this._sig = sig;
    const R = this.shadowRoot, seen = (st.attributes.seen_at || 0);
    const items = (st.attributes.entries || []).slice(0, this.c.max);
    R.querySelector(".hd b").textContent = this.c.title;
    const n = +st.state || 0, badge = R.querySelector(".hd .n");
    badge.hidden = !n; badge.textContent = n;
    // the unread count pops when it goes up
    const calmTl = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (n > (this._n || 0) && this._n !== undefined && badge.animate && !calmTl)
      badge.animate([{ transform: "scale(.5)", opacity: 0 }, { transform: "scale(1.12)", opacity: 1, offset: .6 }, { transform: "scale(1)" }],
        { duration: 360, easing: "cubic-bezier(.2,.8,.2,1)" });
    this._n = n;
    R.querySelector(".hd button").hidden = !n;
    const list = R.querySelector(".list");
    if (!items.length) { list.innerHTML = `<div class="empty">No camera events yet.</div>`; return; }
    list.innerHTML = items.map((e) => {
      const kind = TL_KIND[["ring", "package", "person", "open", "unlock", "motion", "sound", "test"].find((k) => e.k.includes(k)) || "motion"];
      const zone = e.z && e.z !== "-" ? (this._zones[e.z] || e.z.replace(/-/g, " ")) : "";
      const when = new Date(e.t * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
      const day = new Date(e.t * 1000).toDateString() === new Date().toDateString() ? "" : new Date(e.t * 1000).toLocaleDateString([], { weekday: "short" }) + " ";
      const title = e.text && (e.k.includes("open") || e.k.includes("unlock") || e.k.includes("close") || e.k.includes("lock"))
        ? esc(e.text) : `${esc(e.n || e.s)} · ${esc(kind)}${zone ? ` · ${esc(zone)}` : ""}`;
      return `<div class="row" data-k="${esc(`${e.t}|${e.s || ""}|${e.b || e.look || ""}`)}" data-s="${esc(e.s || "")}" data-d="${esc(e.d || "")}" data-b="${esc(e.b || "")}">
        <img class="pic" alt="" data-d="${esc(e.d || "")}" data-b="${esc(e.b || "")}" data-m="${e.m ? 1 : 0}" data-l="${esc(e.look || "")}">
        <div class="tx"><div class="t1">${title}</div>
        <div class="t2">${e.c ? esc(e.c) + " · " : ""}${esc(day + when)}</div></div>
        ${e.t > seen ? '<span class="new"></span>' : ""}</div>`;
    }).join("");
    for (const img of list.querySelectorAll("img.pic")) this._pic(img, img.dataset.d, img.dataset.b, img.dataset.m === "1", img.dataset.l);
    // New events slide in (all of them, one after another, the first time); the ones already shown stay still.
    const shown = this._seen || (this._seen = new Set());
    let k = 0;
    for (const row of list.querySelectorAll(".row[data-k]")) {
      if (shown.has(row.dataset.k)) continue;
      shown.add(row.dataset.k);
      row.style.setProperty("--i", Math.min(k++, 8));
      row.classList.add("in");
    }
  }
}
if (!customElements.get("best-nest-timeline-card")) customElements.define("best-nest-timeline-card", BestNestTimelineCard);
window.customCards.push({ type: "best-nest-timeline-card", name: "Best Nest Camera timeline",
  description: "The latest camera events across all your Nest cameras, with optional AI captions." });
