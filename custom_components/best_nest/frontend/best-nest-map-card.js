// Best Nest Camera map card: who your cameras saw, on a picture of your home.
//
// A camera that saw someone in the last minutes (a person or a ring on the timeline, or a quick look of someone on the
// street) gets a bubble where the camera is, playing that moment's moving picture, zoomed in on what moved, with the
// time. After that the last person each camera saw stays as a smaller, dimmed bubble with the time (the timeline's
// `last_person`: it empties when someone gets home, on "Mark as seen", or when a night starts with people home).
// Tap a bubble: the recording with the yellow box following what moved (or the moving picture when there is no
// recording); tap a camera: the camera live. Without an image, the bubbles sit in a row and the card shows only when
// a camera has something to show.
//
//   type: custom:best-nest-map-card
//   image: /local/my-house.png        # optional: a floor plan, a drawing, an aerial photo
//   cameras:                          # where each camera is, in % of the picture (x from the left, y from the top)
//     doorbell:   {x: 48, y: 88}
//     front_yard: {x: 30, y: 95, name: Front}
//   minutes: 10                       # optional: how long a new bubble stays big
//   max: 8                            # optional: at most this many bubbles

const TIMELINE = "sensor.bestnest_timeline";
const ROOT = "bestnest";
const PEOPLE = ["person", "ring"];
const FILE_RE = /^(\d{6}\.[a-z0-9_]+\.[a-z,]+\.[A-Za-z0-9,-]+\.\d+\.\d+\.m[01])\.(mp4|nest\.mp4|webp|jpg|boxes\.svg|nest\.boxes\.svg)$/;

const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const clock = (ms) => new Date(ms).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
const ago = (ms) => {
  const m = Math.round((Date.now() - ms) / 60000);
  return m < 1 ? "now" : m < 60 ? `${m} min ago` : clock(ms);
};

// The box at time t of a clip, from its moments [[t, x1, y1, x2, y2], ...] (as the history card draws it).
function boxAt(b, t) {
  let lo = null, hi = null;
  for (const m of b) { if (m[0] <= t) lo = m; else { hi = m; break; } }
  if (lo && hi && hi[0] - lo[0] <= 0.75) { const u = (t - lo[0]) / (hi[0] - lo[0]); return lo.map((v, k) => v + u * (hi[k] - v)); }
  if (lo && t - lo[0] <= 0.5) return lo;
  if (hi && hi[0] - t <= 0.125) return hi;
  return null;
}
function boxSpan(b, t) {
  const p = boxAt(b, t - 0.06), q = boxAt(b, t + 0.06);
  if (!p || !q) return p || q;
  return [t, Math.min(p[1], q[1]), Math.min(p[2], q[2]), Math.max(p[3], q[3]), Math.max(p[4], q[4])];
}

const signed = new Map();   // path -> {url, exp}
async function sign(hass, path) {
  const c = signed.get(path);
  if (c && c.exp > Date.now() + 120000) return c.url;
  const r = await hass.callWS({ type: "auth/sign_path", path, expires: 3600 });
  signed.set(path, { url: r.path, exp: Date.now() + 3600000 });
  return r.path;
}
let cfgLoad = null;   // best_nest/config, once: camera names and camera entities
const config = (hass) => cfgLoad || (cfgLoad = hass.callWS({ type: "best_nest/config" }).catch(() => ({ cameras: {}, entities: {} })));

class BestNestMapCard extends HTMLElement {
  setConfig(c) {
    if (!c || (c.cameras && typeof c.cameras !== "object")) throw new Error("cameras: {camera: {x, y}}");
    this.c = { minutes: 10, max: 8, ...c, cameras: c.cameras || {} };
    this._built = false;
    if (this._hass) this._render();
  }

  set hass(h) {
    const old = this._hass;
    this._hass = h;
    if (!this._names) config(h).then((d) => { this._names = d.cameras || {}; this._ents = d.entities || {}; this._render(); });
    if (this._live) this._live.hass = h;
    if (!old || old.states[TIMELINE] !== h.states[TIMELINE] || !this._built) this._render();
  }

  connectedCallback() { this._tick = setInterval(() => this._render(), 30000); }
  disconnectedCallback() { clearInterval(this._tick); }
  getCardSize() { return this.c && this.c.image ? 6 : 2; }
  static getStubConfig() { return { cameras: { doorbell: { x: 50, y: 90 } } }; }

  _name(s) {
    const c = this.c.cameras[s];
    return (c && c.name) || (this._names && this._names[s]) || s.replace(/_/g, " ");
  }

  _build() {
    const R = this.shadowRoot || this.attachShadow({ mode: "open" });
    const img = this.c.image;
    R.innerHTML = `<style>
      :host { display: block; -webkit-user-select: none; user-select: none; -webkit-touch-callout: none; }
      ha-card { overflow: hidden; }
      .map { position: relative; }
      .map img.bg { display: block; width: 100%; height: auto; }
      .strip { display: flex; gap: 14px; padding: 14px 16px; overflow-x: auto; }
      .cam { position: absolute; width: 26px; height: 26px; margin: -13px 0 0 -13px; border-radius: 50%; border: 0; padding: 0;
             background: var(--card-background-color, #fff); color: var(--primary-text-color); cursor: pointer; display: grid;
             place-items: center; box-shadow: 0 1px 4px rgba(0,0,0,.35); z-index: 1; }
      .cam ha-icon { --mdc-icon-size: 16px; }
      .bub { position: absolute; transform: translate(-50%, calc(-100% - 18px)); z-index: 2; cursor: pointer; text-align: center;
             transition: opacity .3s; }
      .strip .bub { position: static; transform: none; flex: 0 0 auto; }
      .bub .ph { position: relative; width: 92px; height: 92px; border-radius: 22px; overflow: hidden; background: #111;
                 box-shadow: 0 0 0 3px #fff, 0 6px 18px rgba(0,0,0,.45); }
      .bub img { width: 100%; height: 100%; object-fit: cover; display: block; }
      .bub span { display: inline-block; margin-top: 6px; font-size: 12px; font-weight: 600; padding: 2px 8px; border-radius: 999px;
                  background: rgba(0,0,0,.62); color: #fff; white-space: nowrap; }
      .bub.old { opacity: .72; }
      .bub.old .ph { width: 58px; height: 58px; border-radius: 16px; filter: saturate(.55); }
      .bub.old span { font-weight: 500; }
      .empty { display: none; }
      /* Motion (none with Reduce Motion): a new bubble pops up from its spot, a bubble growing old shrinks smoothly,
         one that goes fades away; a camera presses in a little. */
      .bub { -webkit-tap-highlight-color: transparent; }
      .bub .ph { transform-origin: 50% 100%; transition: width .35s cubic-bezier(.2,.8,.2,1), height .35s cubic-bezier(.2,.8,.2,1),
                 border-radius .35s, filter .35s, transform .15s; }
      .bub.in .ph, .bub.in span { animation: bnPop .38s cubic-bezier(.2,.8,.2,1) backwards; }
      .bub.in span { animation-delay: .08s; }
      .bub.out { opacity: 0 !important; pointer-events: none; }
      .bub:active .ph { transform: scale(.95); }
      .cam { transition: transform .15s; }
      .cam:active { transform: scale(.9); }
      @keyframes bnPop { from { opacity: 0; transform: scale(.4) translateY(8px); } 70% { transform: scale(1.04); } }
      @media (prefers-reduced-motion: reduce) { *, *::before, *::after { animation: none !important; transition: none !important; } }
    </style>
    <ha-card>${img ? `<div class="map"><img class="bg" alt="" src="${esc(img)}"><div id="pins"></div></div>` : `<div class="strip" id="pins"></div>`}</ha-card>`;
    this.$pins = R.getElementById("pins");
    this._bubs = {};
    if (img) {
      for (const [s, p] of Object.entries(this.c.cameras)) {
        const b = document.createElement("button");
        b.className = "cam"; b.title = `${this._name(s)} live`;
        b.style.left = `${+p.x}%`; b.style.top = `${+p.y}%`;
        b.innerHTML = `<ha-icon icon="mdi:cctv"></ha-icon>`;
        b.addEventListener("click", (e) => { e.stopPropagation(); this._open({ live: s }); });
        this.$pins.appendChild(b);
      }
    }
    this._built = true;
  }

  // What each camera has to show: a new bubble (seen in the last `minutes`) or its last person (dimmed).
  _want() {
    const st = this._hass && this._hass.states[TIMELINE];
    if (!st) return [];
    const a = st.attributes, now = Date.now(), seen = (a.seen_at || 0) * 1000, fresh = this.c.minutes * 60000;
    const cams = Object.keys(this.c.cameras).length ? Object.keys(this.c.cameras) : Object.keys((this._names || {}));
    const out = [];
    for (const s of cams) {
      let best = null;
      for (const e of a.entries || []) {
        if (e.s !== s || !(e.k || []).some((k) => PEOPLE.includes(k)) || !(e.b || e.look)) continue;
        if (!best || e.t > best.t) best = { t: e.t, b: e.b, d: e.d, look: e.look, c: e.c, k: e.k };
      }
      for (const l of a.looks || []) if (l.s === s && l.n && (!best || l.t > best.t)) best = { t: l.t, look: l.n, z: l.z };
      if (best && best.t * 1000 > seen && now - best.t * 1000 < fresh && best.t * 1000 < now + 60000) { out.push({ s, ...best, ms: best.t * 1000 }); continue; }
      const lp = (a.last_person || {})[s];
      if (lp && lp.t && lp.t * 1000 > seen) {
        const e = (a.entries || []).find((x) => x.s === s && Math.abs(x.t - lp.t) < 90 && x.b);
        out.push({ s, t: lp.t, ms: lp.t * 1000, old: true, b: e && e.b, d: e && e.d, c: e && e.c, f: lp.f, pic: `camera.bestnest_${s}_last_person` });
      }
    }
    return out.sort((x, y) => (!!x.old - !!y.old) || y.ms - x.ms).slice(0, this.c.max);
  }

  async _picture(w) {
    const h = this._hass;
    if (w.b && w.d) return sign(h, `/media/local/${ROOT}/${w.d}/${w.b}.webp`);
    if (w.f && !w.f.includes("/")) return sign(h, `/media/local/${ROOT}/.looks/${w.f}`);
    if (w.old && h.states[w.pic] && h.states[w.pic].attributes.entity_picture) return h.states[w.pic].attributes.entity_picture;
    if (w.look) return sign(h, `/media/local/${ROOT}/.looks/${w.look}.webp`);
    return null;
  }

  _render() {
    if (!this.c || !this._hass) return;
    if (!this._built) this._build();
    const want = this._want(), keep = new Set();
    for (const w of want) {
      const id = w.s;
      keep.add(id);
      let b = this._bubs[id];
      if (!b) {
        const el = document.createElement("div");
        el.className = "bub in"; el.innerHTML = `<div class="ph"><img alt=""></div><span></span>`;
        setTimeout(() => el.classList.remove("in"), 700);
        el.addEventListener("click", () => this._open(el._w));
        this.$pins.appendChild(el);
        b = this._bubs[id] = { el };
      }
      b.el._w = w;
      b.el.classList.toggle("old", !!w.old);
      const p = this.c.cameras[w.s];
      if (p && this.c.image) { b.el.style.left = `${+p.x}%`; b.el.style.top = `${+p.y}%`; }
      b.el.querySelector("span").textContent = this.c.image ? (w.old ? clock(w.ms) : ago(w.ms)) : `${this._name(w.s)} · ${w.old ? clock(w.ms) : ago(w.ms)}`;
      b.el.title = `${this._name(w.s)}${w.c ? `: ${w.c}` : ""}`;
      const key = `${w.b || w.look || ""}|${w.old ? "o" : "n"}|${w.t}`;
      if (b.key !== key) {
        b.key = key;
        const im = b.el.querySelector("img");
        this._picture(w).then((u) => {
          if (!u || b.key !== key) return;
          im.onerror = w.b && w.d && !w.old ? () => { im.onerror = null; sign(this._hass, `/media/local/${ROOT}/${w.d}/${w.b}.jpg`).then((j) => { im.src = j; }); } : null;
          im.src = u;
        }).catch(() => {});
      }
    }
    for (const id of Object.keys(this._bubs)) if (!keep.has(id)) {
      const el = this._bubs[id].el;   // fades away (the bubble's opacity transition), then goes
      el.classList.add("out"); setTimeout(() => el.remove(), 350);
      delete this._bubs[id];
    }
    // No picture of the home: the card shows only while there is something to show.
    if (!this.c.image) this.style.display = want.length ? "" : "none";
  }

  // ---------- the pop-up: a recording with the yellow box, a moving picture, or the camera live ----------
  async _open(w) {
    if (!w) return;
    this._close();
    const h = this._hass;
    const host = document.createElement("div");
    const R = host.attachShadow({ mode: "open" });
    R.innerHTML = `<style>
      .bg { -webkit-user-select: none; user-select: none; -webkit-touch-callout: none; }
      .bg { position: fixed; inset: 0; z-index: 9999; background: rgba(0,0,0,.6); display: flex; align-items: center; justify-content: center; padding: 16px;
            animation: bnBg .22s ease; }
      .box { animation: bnBox .3s cubic-bezier(.2,.8,.2,1); }
      @keyframes bnBg { from { background: rgba(0,0,0,0); } }
      @keyframes bnBox { from { opacity: 0; transform: scale(.94) translateY(10px); } }
      @media (prefers-reduced-motion: reduce) { .bg, .box { animation: none !important; } }
      .box { width: min(720px, 100%, calc((100vh - 120px) * var(--arn, 1.78))); background: var(--card-background-color, #1c1c1e); color: var(--primary-text-color, #fff);
             border-radius: 22px; overflow: hidden; box-shadow: 0 20px 60px rgba(0,0,0,.5); font-family: var(--paper-font-body1_-_font-family, system-ui); }
      .fr { position: relative; background: #000; aspect-ratio: var(--ar, 16 / 9); max-height: calc(100vh - 120px); width: 100%; }
      .fr video, .fr img, .fr webrtc-camera, .fr .pe { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: contain; display: block; }
      .mbox { position: absolute; left: 0; top: 0; box-sizing: border-box; border: 2px solid #ffd60a; border-radius: 5px;
              box-shadow: 0 0 0 1px rgba(0,0,0,.45), inset 0 0 0 1px rgba(0,0,0,.3); pointer-events: none; }
      .mbox[hidden] { display: none; }
      .bar { display: flex; align-items: center; gap: 10px; padding: 12px 16px; }
      .bar b { font-size: 15px; } .bar small { display: block; opacity: .7; font-size: 13px; margin-top: 2px; }
      .bar .sp { flex: 1; }
      button { border: 0; border-radius: 999px; padding: 8px 14px; font-size: 14px; font-weight: 600; cursor: pointer;
               background: var(--secondary-background-color, #333); color: inherit; }
    </style>
    <div class="bg"><div class="box"><div class="fr"></div>
      <div class="bar"><div><b></b><small></small></div><div class="sp"></div><button class="lv" hidden>Live</button><button class="x">Close</button></div></div></div>`;
    document.body.appendChild(host);
    this._pop = host;
    const $ = (q) => R.querySelector(q);
    $(".bg").addEventListener("click", (e) => { if (e.target === $(".bg")) this._close(); });
    $(".x").addEventListener("click", () => this._close());
    const fr = $(".fr"), s = w.live || w.s, name = this._name(s);
    if (/doorbell/.test(s)) { fr.style.setProperty("--ar", "3 / 4"); $(".box").style.setProperty("--arn", "0.75"); }
    $(".bar b").textContent = w.live ? `${name} live` : `${name} · ${clock(w.ms)}`;
    $(".bar small").textContent = w.live ? "" : (w.c || "");
    if (!w.live) { $(".lv").hidden = false; $(".lv").addEventListener("click", () => this._open({ live: s })); }

    if (w.live) {
      let el;
      if (customElements.get("webrtc-camera") && window.bestNestCameraConfig) {
        el = document.createElement("webrtc-camera");
        el.__bestnest = true; el.__noHistory = true;
        el.setConfig(window.bestNestCameraConfig(s, ""));
      } else {
        const helpers = await window.loadCardHelpers();
        const ent = (this._ents || {})[s];
        if (!ent) { $(".bar small").textContent = "No live view for this camera"; return; }
        el = helpers.createCardElement({ type: "picture-entity", entity: ent, camera_view: "live", show_name: false, show_state: false });
        el.className = "pe";
      }
      el.hass = h;
      fr.appendChild(el);
      this._live = el;
      return;
    }
    if (w.b && w.d) {
      // The day's files for this event: Nest's own clip first (if any), then the recording, each with its box.
      let files = [];
      try {
        const r = await h.callWS({ type: "media_source/browse_media", media_content_id: `media-source://media_source/local/${ROOT}/${w.d}` });
        files = (r.children || []).map((c) => c.title).filter((f) => f.startsWith(`${w.b}.`));
      } catch (e) { /* none */ }
      const has = (ext) => files.includes(`${w.b}.${ext}`);
      const parts = [has("nest.mp4") && { f: "nest.mp4", bx: has("nest.boxes.svg") && "nest.boxes.svg" }, has("mp4") && { f: "mp4", bx: has("boxes.svg") && "boxes.svg" }].filter(Boolean);
      if (parts.length) { this._play(fr, w, parts); return; }
    }
    const img = document.createElement("img");
    fr.style.setProperty("--ar", "1 / 1"); $(".box").style.setProperty("--arn", "1");
    fr.appendChild(img);
    this._picture({ ...w, old: false }).then((u) => { if (u) img.src = u; });
  }

  _play(fr, w, parts) {
    const h = this._hass, v = document.createElement("video"), box = document.createElement("div");
    v.muted = true; v.playsInline = true; v.autoplay = true; v.controls = true; v.setAttribute("playsinline", "");
    box.className = "mbox"; box.hidden = true;
    fr.append(v, box);
    let part = -1, track = null, raf = 0;
    const draw = () => {
      const r = track && v.videoWidth && fr.isConnected ? boxSpan(track, v.currentTime) : null;
      if (!r) { box.hidden = true; return; }
      const fw = fr.clientWidth, fh = fr.clientHeight, sc = Math.min(fw / v.videoWidth, fh / v.videoHeight);
      const cw = v.videoWidth * sc, ch = v.videoHeight * sc;
      let x1 = r[1] * cw, y1 = r[2] * ch, x2 = r[3] * cw, y2 = r[4] * ch;
      const px = 0.08 * (x2 - x1) + 4, py = 0.08 * (y2 - y1) + 4;
      x1 = Math.max(0, x1 - px); y1 = Math.max(0, y1 - py); x2 = Math.min(cw, x2 + px); y2 = Math.min(ch, y2 + py);
      box.style.transform = `translate(${((fw - cw) / 2 + x1).toFixed(1)}px, ${((fh - ch) / 2 + y1).toFixed(1)}px)`;
      box.style.width = `${(x2 - x1).toFixed(1)}px`; box.style.height = `${(y2 - y1).toFixed(1)}px`;
      box.hidden = false;
    };
    const loop = () => { cancelAnimationFrame(raf); const step = () => { draw(); if (!v.paused && !v.ended && fr.isConnected) raf = requestAnimationFrame(step); }; step(); };
    const next = async () => {
      part = (part + 1) % parts.length;
      const p = parts[part];
      track = null; box.hidden = true;
      v.src = await sign(h, `/media/local/${ROOT}/${w.d}/${w.b}.${p.f}`);
      v.play().catch(() => {});
      if (p.bx) {
        try {
          const txt = await (await fetch(await sign(h, `/media/local/${ROOT}/${w.d}/${w.b}.${p.bx}`))).text();
          const m = /<desc>([\s\S]*?)<\/desc>/.exec(txt), d = m ? JSON.parse(m[1]) : null;
          if (parts[part] === p && d && Array.isArray(d.b)) { track = d.b; draw(); }
        } catch (e) { /* no box */ }
      }
    };
    v.addEventListener("playing", loop);
    for (const ev of ["seeked", "timeupdate", "pause", "loadedmetadata"]) v.addEventListener(ev, draw);
    v.addEventListener("ended", next);
    next();
  }

  _close() {
    if (this._pop) { this._pop.remove(); this._pop = null; }
    this._live = null;
  }
}

if (!customElements.get("best-nest-map-card")) customElements.define("best-nest-map-card", BestNestMapCard);
window.customCards = window.customCards || [];
if (!window.customCards.some((c) => c.type === "best-nest-map-card")) {
  window.customCards.push({ type: "best-nest-map-card", name: "Best Nest Camera map",
    description: "Who your cameras saw, as bubbles on a picture of your home", preview: false });
}
