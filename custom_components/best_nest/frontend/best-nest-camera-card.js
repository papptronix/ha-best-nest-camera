// Best Nest Camera camera card (custom:best-nest-camera-card): a Nest camera live through Best Nest Camera's go2rtc.
//
// Until the stream starts it shows the camera's last picture (camera.bestnest_<camera>_snapshot) with "Snapshot · 9:41 PM",
// then "● LIVE". Grey or frozen frames are never shown as live: the picture falls back to the snapshot with a spinner, and
// a stream frozen for 12 s reconnects; one on screen 15 s without a live picture (never started, or stuck with nothing coming) reconnects too, again after 30 s, then every minute while it's on screen (Google allows 10 camera starts a minute for the whole home: the add-on queues them, owner 2026-12-07). The card has the shape of the camera's picture from the start (no jump when video
// arrives). It starts WebRTC alone and falls back to MSE only when WebRTC fails, retries after go2rtc errors, has a
// history button (and a tap on the video) that opens the camera's Best Nest Camera history with the live picture carried over,
// and on an iPhone its full-screen button opens an in-page full screen with pinch zoom.
// Underneath is the WebRTC Camera card (AlexxIT/WebRTC, HACS), which streams from go2rtc; without it the card shows Home
// Assistant's own live view of the camera. The behaviour above relies on that card's internals (v3.6): an update of it
// could break parts of it. Only Best Nest Camera's own cards (and the history page's) get it.
//
//   type: custom:best-nest-camera-card
//   camera: front_yard          # the camera's Best Nest Camera name (its go2rtc stream)
//   name: Front yard            # optional
//   history: false              # optional: no history icon
//   shape: 16 / 9               # optional: width / height; default: measured from the snapshot
(() => {
// The LIVE dot's soft breathing ring: two animatable properties (registered once per page; a browser that can't gets
// the plain dot, as an unregistered property would jump rather than breathe).
if (window.__bnRing === undefined) {
  try {
    CSS.registerProperty({ name: "--bn-r", syntax: "<length>", inherits: false, initialValue: "0px" });
    CSS.registerProperty({ name: "--bn-a", syntax: "<number>", inherits: false, initialValue: "0" });
    window.__bnRing = true;
  } catch (e) { window.__bnRing = !!(e && e.name === "InvalidModificationError"); }   // (already registered: fine)
}
const BN_STYLE = ".player { background-color: black; background-position: center; background-size: cover; background-repeat: no-repeat; background-image: ${(() => { const q = String.fromCharCode(39); const p = states['camera.bestnest_STREAM_snapshot']; if (!p) return 'none'; const u = p.attributes.entity_picture + '&v=' + (p.attributes.snapshot_time || 0); const m = window.__snapUrls || (window.__snapUrls = {}); const e = m['STREAM'] || (m['STREAM'] = {}); if (e.want !== u) { e.want = u; if (!e.shown) { e.shown = u; } else { const i = new Image(); i.onload = () => { if (e.want === u) { e.shown = u; } }; i.src = u; } } return 'url(' + q + e.shown + q + ')'; })()}; } .screenshot { display: none; } .mode { display: none; } .status { text-shadow: 0 1px 3px rgba(0,0,0,.7); } .controls { left: 10px; right: 10px; bottom: 10px; gap: 10px; align-items: center; } .controls .space { flex: 1; } .controls { z-index: 2; } .controls ha-icon { box-sizing: content-box; width: 22px; height: 22px; padding: 8px; line-height: 0; --mdc-icon-size: 22px; border-radius: 50%; background: rgba(0,0,0,.26); box-shadow: inset 0 0 0 .5px rgba(255,255,255,.25); -webkit-backdrop-filter: blur(16px) saturate(1.6); backdrop-filter: blur(16px) saturate(1.6); } .player::after { content: ''; position: absolute; left: 0; right: 0; bottom: 0; height: 38%; z-index: 1; pointer-events: none; background: linear-gradient(transparent, rgba(0,0,0,.36)); } .header { top: 10px; left: 10px; right: auto; max-width: calc(100% - 20px); width: max-content; box-sizing: border-box; justify-content: flex-start; align-items: center; gap: 9px; z-index: 2; padding: 6px 12px; border-radius: 999px; background: rgba(0,0,0,.28); box-shadow: inset 0 0 0 .5px rgba(255,255,255,.22); -webkit-backdrop-filter: blur(16px) saturate(1.6); backdrop-filter: blur(16px) saturate(1.6); } .status { display: none !important; } .header::after { color: #fff; font-size: 12px; font-weight: 600; letter-spacing: .03em; padding: 5px 10px; border-radius: 999px; white-space: nowrap; -webkit-backdrop-filter: blur(6px); backdrop-filter: blur(6px); } ${(() => { const c = this; const v = c.video; if (v && !c.__liveHook) { c.__liveHook = 1; const redraw = () => c.onhass.forEach(f => f()); const real = () => { try { const cv = c.__cv || (c.__cv = document.createElement('canvas')); cv.width = 16; cv.height = 16; const x = cv.getContext('2d', {willReadFrequently: true}); x.drawImage(v, 0, 0, 16, 16); const p = x.getImageData(0, 0, 16, 16).data; let lo = 255, hi = 0, tint = 0, solid = 0; for (let i = 0; i < p.length; i += 4) { const y = (p[i] + p[i + 1] + p[i + 2]) / 3; lo = Math.min(lo, y); hi = Math.max(hi, y); tint = Math.max(tint, Math.abs(p[i] - p[i + 1]), Math.abs(p[i + 1] - p[i + 2])); solid = Math.max(solid, p[i + 3]); } return solid > 0 && (hi - lo > 16 || tint > 12); } catch (e) { return true; } }; c.__rx = Date.now(); c.__shown = Date.now(); const vfc = 'requestVideoFrameCallback' in v; const limit = () => !(vfc && c.__seen) ? 3000 : (v.videoWidth && v.videoWidth < 900 ? 3500 : 2000); const shot = () => { const t = Date.now(); if (t - c.__rx > 500) { c.__run = t; } c.__rx = t; c.__seen = 1; c.__frames = (c.__frames || 0) + 1; c.__vfc = v.requestVideoFrameCallback(shot); if (!c.__good && t - (c.__ev || 0) > 100) { c.__ev = t; evalNow(); } if (c.__stale && t - c.__run >= 500) { c.__stale = false; redraw(); } }; if (vfc) { c.__vfc = v.requestVideoFrameCallback(shot); } v.addEventListener('emptied', () => { c.__started = 0; }); if ('IntersectionObserver' in window) { new IntersectionObserver(es => es.forEach(e => { c.__on = e.isIntersecting; if (e.isIntersecting) { c.__shown = Date.now(); c.__rx = Math.max(c.__rx, Date.now() - limit() + 500); } })).observe(c); } document.addEventListener('visibilitychange', () => { if (!document.hidden) { c.__shown = Date.now(); } }); const fresh = () => { const n = Date.now(); if (c.pc && c.pcState === 1) { c.pc.getStats().then(r => { let seen = 0; r.forEach(s => { if (s.type === 'inbound-rtp' && (s.kind || s.mediaType) === 'video') { seen = 1; const k = s.framesDecoded !== undefined ? s.framesDecoded : s.bytesReceived; if (k === undefined || k !== c.__rxN) { c.__rxN = k; c.__rx = Date.now(); } } }); if (!seen) { c.__rx = Date.now(); } }).catch(() => { c.__rx = Date.now(); }); } else if (v.buffered && v.buffered.length && !v.paused) { const t = v.currentTime; if (t !== c.__rxT && v.buffered.end(v.buffered.length - 1) - t < 3) { c.__rx = n; } c.__rxT = t; } else { c.__rx = n; } }; const evalNow = () => { if (c.isConnected) { c.__tick = (c.__tick || 0) + 1; if (!(vfc && c.__seen)) { if (c.__tick % 3 === 0) { fresh(); } } else if (c.__tick % 10 === 0 && Date.now() - c.__rx > 1000) { v.cancelVideoFrameCallback(c.__vfc); c.__vfc = v.requestVideoFrameCallback(shot); } const now = Date.now(); const vis = c.__on !== false && !document.hidden; const good = !v.paused && v.readyState > 1 && (vis ? ((!c.__good || c.__tick % 3 === 0) ? real() : true) : !!c.__good); if (good) { if (!c.__good) { c.__rx = Math.max(c.__rx, now - limit() + 1000); c.__run = now - 500; } c.__started = 1; c.__cold = 0; } if (good && c.pc && c.__jb !== c.pc) { c.__jb = c.pc; try { c.pc.getReceivers().forEach(r => { if (r.track && r.track.kind === 'video' && 'jitterBufferTarget' in r) { r.jitterBufferTarget = 900; } }); } catch (e) {} } const age = now - c.__rx; const onscreen = c.__on !== false && !document.hidden; if (onscreen && c.__started && age > 12000 && now - c.__shown > 3000 && now - (c.__kick || 0) > 20000) { c.__kick = now; c.__kicks = (c.__kicks || 0) + 1; c.__rx = now; c.ondisconnect(); setTimeout(() => c.onconnect(), 100); } if (good) { c.__bad = 0; } else if (!c.__bad) { c.__bad = now; } if (onscreen && !good && now - Math.max(c.__bad, c.__shown, c.__kick || 0) > ([15000, 30000][c.__cold || 0] || 60000)) { c.__cold = (c.__cold || 0) + 1; c.__kick = now; c.__spin = 0; c.__rx = now; c.ondisconnect(); const md = c.querySelector('.mode'); if (md && md.innerText === 'Loading..') { md.innerText = ''; } setTimeout(() => c.onconnect(), 100); } const stale = onscreen && (age >= limit() || (!!c.__stale && vfc && !!c.__seen && now - (c.__run || 0) < 500)); const md0 = c.querySelector('.mode'); const ld = !!md0 && /^Loading/.test(md0.innerText); if (good !== !!c.__good || stale !== !!c.__stale || ld !== !!c.__ld) { c.__good = good; c.__stale = stale; c.__ld = ld; redraw(); } } }; const check = () => { if (c.isConnected) { c.__everOn = 1; } else if (c.__camZoomLayer && c.__everOn) { return; } evalNow(); setTimeout(check, c.isConnected ? 300 : 2000); }; check(); ['playing', 'waiting', 'pause', 'emptied', 'loadeddata', 'canplay'].forEach(e => v.addEventListener(e, redraw)); } const live = !!v && !v.paused && v.readyState > 2 && !!c.__good && !c.__stale; const s = states['camera.bestnest_STREAM_snapshot']; const t = s ? (s.attributes.snapshot_time || 0) : 0; const d = new Date(t * 1000); const today = d.toDateString() === new Date().toDateString(); const when = t ? (today ? '' : d.toLocaleDateString([], {month: 'short', day: 'numeric'}) + ' ') + d.toLocaleTimeString([], {hour: 'numeric', minute: '2-digit'}) : ''; const q = String.fromCharCode(39); const label = live ? 'LIVE' : c.__good ? 'Buffering' : (when ? 'Snapshot ' + when : 'Loading'); const ring = live && window.__bnRing; const look = 'background: radial-gradient(circle at 7px 50%, ' + (live ? '#e53935' : '#c4c4c4') + ' 3.5px, ' + (ring ? 'rgba(229,57,53,var(--bn-a)) 3.6px, transparent calc(3.6px + var(--bn-r))' : 'transparent 4px') + ') no-repeat;' + (ring ? ' animation: bnLive 2.4s ease-out infinite;' : '') + ' padding: 1px 0 1px 15px; border-radius: 0; text-shadow: none; -webkit-backdrop-filter: none;' + ' backdrop-filter: none; font-size: 11px; letter-spacing: .06em;'; const now = Date.now(); if (live) { c.__spin = 0; } else if (!c.__spin) { c.__spin = now; } const spin = !live && (!!c.__ld || now - Math.max(c.__spin, c.connectTS || 0, c.__bnBack || 0) < 20000) ? '.player::before { content: ' + q + q + '; position: absolute; z-index: 1; top: 50%; left: 50%; width: 30px;' + ' height: 30px; margin: -18px 0 0 -18px; border-radius: 50%; border: 3px solid rgba(255,255,255,.25);' + ' border-top-color: #fff; animation: g2spin .8s linear infinite; pointer-events: none; }' + ' @keyframes g2spin { to { transform: rotate(360deg); } }' : '.player::before { display: none; }'; const vid = (c.__good ? 'video { opacity: 1; transition: opacity .35s ease; }' : 'video { opacity: 0; }') + ' @keyframes bnLive { 0% { --bn-r: 0px; --bn-a: .55; } 75%, 100% { --bn-r: 6px; --bn-a: 0; } } @media (prefers-reduced-motion: reduce) { .header::after { animation: none !important; } }'; const nm = String((c.config && c.config.title) || '').replace(/[^A-Za-z0-9 ._,&()-]/g, ''); const name = nm ? '.header::before { content: ' + q + nm + q + '; color: #fff; font-size: 13.5px; font-weight: 600; text-shadow: none; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0; }' : '.header::before { display: none; }'; return name + ' .header::after { content: ' + q + label + q + '; ' + look + ' } ' + spin + ' ' + vid; })()} .player { aspect-ratio: var(--bn-shape, 16 / 9); } video { width: 100%; height: 100%; object-fit: contain; } :host(:fullscreen) .player { aspect-ratio: auto; background-size: contain; } :host(:-webkit-full-screen) .player { aspect-ratio: auto; background-size: contain; }";

// The card's `style` option with ${...} templates: WebRTC Camera before 3.7.0 JSON-parsed the rendered text, so it had to be
// JSON-encoded; 3.7.0 uses the text as it is (JSON-encoded there, the whole stylesheet became one CSS string: no pill, no
// LIVE/Snapshot label). startLiveIndicator is new in 3.7.0.
function bnStyleOption(css) {
  const C = customElements.get("webrtc-camera");
  return C && !("startLiveIndicator" in C.prototype) ? JSON.stringify(css) : css;
}
window.bnStyleOption = bnStyleOption;

function bestNestCameraConfig(camera, name) {
  return { url: camera, title: name || "", poster: `camera.bestnest_${camera}_snapshot`, muted: true, intersection: 0,
           ui: true, style: bnStyleOption(BN_STYLE.replace(/STREAM/g, camera)),
           // Zoom only on purpose (owner 2026-12-06: the Front Yard camera "just zoomed in"): no tap-then-drag zoom (a tap
           // and the start of a scroll did it) or scroll-wheel zoom (scrolling the page over a camera zoomed it), and
           // nothing remembered: every camera opens at 1x. Pinch still zooms; drag moves a zoomed picture.
           digital_ptz: { touch_tap_drag_zoom: false, mouse_wheel_zoom: false, persist: false } };
}
// for other cards that open a camera (e.g. a floor plan)
window.bestNestCameraConfig = (camera, name) => ({ ...bestNestCameraConfig(camera, name), want: "opened" });

// How much a camera is wanted. Google allows only 10 stream starts a minute for the whole home, and the add-on's go2rtc
// starts the most wanted first: "opened" (the one somebody opened: it also gets the turns kept free for that), then
// recordings and everything that says nothing, then "page" (one of several cameras on a page). Said on the card's own
// connection, also while it waits; another go2rtc ignores it.
function want(el, how) {
  if (!el) return;
  el.__bnWant = how;
  if (el.ws && el.ws.readyState === 1 && el.send) el.send({ type: "want", value: how });
}
window.bestNestWant = want;

// Diagnostics, only when asked for (open a page with "bndebug=1" in its address): every camera card's video state goes
// to Home Assistant as best_nest_debug events every 2 s for 3 minutes, to see on a phone what a desktop can't show.
const BN_CARDS = window.__bnCards || (window.__bnCards = new Set());
if (/[?&]bndebug=1/.test(location.search) && !window.__bnDebug) {
  window.__bnDebug = Date.now();
  const play = HTMLMediaElement.prototype.play;
  HTMLMediaElement.prototype.play = function () {
    const r = play.call(this);
    if (r && r.catch) r.catch((e) => { this.__playErr = `${e.name}: ${e.message}`.slice(0, 120); });
    return r;
  };
  const tick = () => {
    const cards = [...BN_CARDS].filter((c) => c.isConnected), hass = cards.map((c) => c._hass).find(Boolean);
    if (hass) {
      const rows = cards.map((n) => { const c = n._inner || {}, v = c.video || {};
        return { cam: n.c && n.c.camera, paused: v.paused, rs: v.readyState, ns: v.networkState, w: v.videoWidth, t: Math.round((v.currentTime || 0) * 10) / 10,
                 frames: c.__frames || 0, good: !!c.__good, stale: !!c.__stale, on: c.__on, pc: c.pcState, ws: c.ws ? c.ws.readyState : null,
                 kicks: c.__kicks || 0, cold: c.__cold || 0, err: v.__playErr || null, err2: v.error ? v.error.code : null,
                 src: v.srcObject ? "stream" : v.src ? "src" : "none", vis: getComputedStyle(n).visibility }; });
      hass.connection.sendMessagePromise({ type: "fire_event", event_type: "best_nest_debug",
        event_data: { at: Math.round((Date.now() - window.__bnDebug) / 1000), hidden: document.hidden, ua: navigator.userAgent.slice(0, 120), cards: rows } })
        .then(() => { window.__bnDebugErr = null; }, (e) => { window.__bnDebugErr = JSON.stringify(e).slice(0, 200); });
    }
    if (Date.now() - window.__bnDebug < 180000) setTimeout(tick, 2000);
  };
  setTimeout(tick, 1000);
}

class BestNestCameraCard extends HTMLElement {
  setConfig(c) {
    if (!c || !/^[a-z0-9_]+$/.test(String(c.camera || ""))) throw new Error("camera: the Best Nest Camera camera, e.g. front_yard");
    const same = this.c && this.c.camera === c.camera && this.c.name === c.name;
    this.c = { ...c };
    this._shape();
    if (!same) { this._inner = null; this._built = false; if (this.isConnected) this._build(); }
  }
  static getStubConfig(hass) {
    const cam = Object.keys(hass.states).find((e) => /^camera\.bestnest_.+_snapshot$/.test(e));
    return { camera: cam ? cam.slice(16, -9) : "front_yard" };
  }
  getCardSize() { return 4; }
  getGridOptions() { return { columns: 12, min_columns: 6 }; }
  connectedCallback() {
    this.style.display = "block";
    // a finger that rests on the picture or the camera's name selects nothing (the inner card inherits it)
    this.style.setProperty("-webkit-user-select", "none"); this.style.setProperty("user-select", "none"); this.style.setProperty("-webkit-touch-callout", "none");
    BN_CARDS.add(this);
    if (!this._built) this._build();
  }
  disconnectedCallback() { BN_CARDS.delete(this); }
  set hass(h) {
    this._hass = h;
    if (!this._built && this.isConnected) this._build();
    if (this._inner) this._inner.hass = h;
    if (!this.c.shape && !this._measured) this._measure();
  }
  // For a page of several cameras. want: see above. wait(): show the last picture, start nothing yet. start(): go.
  // leave(): out of sight; a camera that plays plays on, one that is still connecting stops asking.
  set want(how) { this._want = how; want(this._inner, how); }
  wait() {
    const el = this._inner;
    this._waits = true;
    if (el && el.localName === "webrtc-camera" && !el.ws && !el.pc) el.onconnect = () => false;
  }
  start() {
    const el = this._inner;
    this._waits = false;
    if (!el || !Object.prototype.hasOwnProperty.call(el, "onconnect")) return;
    delete el.onconnect;
    const m = el.querySelector(".mode");
    if (m && m.innerText === "Loading..") m.innerText = "";   // (a start that was broken off: the card would refuse a new one)
    el.__bnBack = el.__shown = Date.now();   // the spinner from now on
    el.onconnect();
  }
  leave() {
    const el = this._inner;
    if (!el || el.localName !== "webrtc-camera" || el.__good) return;
    if (el.ws || el.pc) el.ondisconnect();
    this.wait();
  }
  _shape() {
    let s = this.c.shape;
    if (!s) { try { s = localStorage.getItem(`bestnest_shape_${this.c.camera}`); } catch (e) { s = null; } }
    this.style.setProperty("--bn-shape", s || "16 / 9");
  }
  _measure() {
    const p = this._hass && this._hass.states[`camera.bestnest_${this.c.camera}_snapshot`];
    if (!p || !p.attributes.entity_picture) return;
    this._measured = true;
    const img = new Image();
    img.onload = () => {
      if (!img.naturalWidth || !img.naturalHeight) return;
      const s = `${img.naturalWidth} / ${img.naturalHeight}`;
      try { localStorage.setItem(`bestnest_shape_${this.c.camera}`, s); } catch (e) { /* private mode */ }
      if (!this.c.shape) this.style.setProperty("--bn-shape", s);
    };
    img.src = p.attributes.entity_picture;
  }
  async _build() {
    this._built = true;
    this.innerHTML = "";
    if (customElements.get("webrtc-camera") || (await Promise.race([customElements.whenDefined("webrtc-camera").then(() => true),
                                                                     new Promise((r) => setTimeout(() => r(false), 3000))]))) {
      const el = document.createElement("webrtc-camera");
      el.__bestnest = true;
      if (this.c.history === false) el.__noHistory = true;   // e.g. on the history page itself
      el.setConfig(bestNestCameraConfig(this.c.camera, this.c.name));
      this._inner = el;
      if (this._want) want(el, this._want);
      if (this._waits) this.wait();
    } else {
      // No WebRTC Camera card: Home Assistant's own live view of the Nest camera (via its device)
      const helpers = await window.loadCardHelpers();
      let entity = `camera.bestnest_${this.c.camera}_snapshot`;
      try {
        const r = await this._hass.connection.sendMessagePromise({ type: "best_nest/config" });
        entity = (r.entities || {})[this.c.camera] || entity;
      } catch (e) { /* older Best Nest Camera */ }
      this._inner = helpers.createCardElement({ type: "picture-entity", entity, camera_view: "live", name: this.c.name,
                                                show_state: false, show_name: !!this.c.name });
    }
    if (this._hass) this._inner.hass = this._hass;
    this.appendChild(this._inner);
  }
}
if (!customElements.get("best-nest-camera-card")) customElements.define("best-nest-camera-card", BestNestCameraCard);
window.customCards = window.customCards || [];
if (!window.customCards.some((c) => c.type === "best-nest-camera-card")) {
  window.customCards.push({ type: "best-nest-camera-card", name: "Best Nest Camera camera",
    description: "A Nest camera live: its last picture until the stream starts, fast start, history, pinch zoom." });
}
})();

// ---- the WebRTC Camera card's Best Nest Camera behaviour (only cards with __bestnest) ----
(async () => {
  await customElements.whenDefined("webrtc-camera");
  const Card = customElements.get("webrtc-camera");
  const P = Card.prototype;
  if (P.__camZoom) return;
  P.__camZoom = true;

  // ---- History icon, on every device ----
  const HISTORY_URL = "/best-nest";   // Best Nest Camera's history page (2026-12-03; was /camera-history/history)
  const goHistory = (stream, card) => {
    const z = document.getElementById("cam-zoom-layer");
    if (z && z.__shut) z.__shut();
    // Hand the playing card over: Camera history moves this very element onto its page, so the picture carries on with
    // the same stream instead of buffering a new one. A card keeps its stream 5 s after leaving the
    // page (video-rtc.js DISCONNECT_TIMEOUT), plenty for the history page to open. Not the full-screen layer's copy
    // (it only borrows the small card's tracks).
    // Only a card that is showing its picture: one still connecting starts afresh on the history page instead (owner
    // 2026-12-07: a Front Yard tapped while loading, away from home, stayed on its snapshot there).
    window.__camHandoff = card && !card.__camZoomLayer && card.video && card.__good
      ? { stream, card, parent: card.parentNode, next: card.nextSibling, t: Date.now() } : null;
    history.pushState(null, "", `${HISTORY_URL}?camera=${encodeURIComponent(stream)}`);
    window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
  };
  const addHistory = (card) => {
    if (!card.__bestnest || card.__camHist || card.__noHistory) return;
    const cfg = card.__camZoomConfig || card.config || {};
    const stream = String(cfg.url || "").replace(/_mjpeg$/, "");
    const controls = card.querySelector && card.querySelector(".controls");
    if (!stream || !/^[a-z0-9_]+$/.test(stream) || !controls) return;
    card.__camHist = true;
    const ic = document.createElement("ha-icon");
    ic.className = "history";
    ic.setAttribute("icon", "mdi:history");
    ic.setAttribute("title", "History");
    ic.setAttribute("aria-label", "History");
    ic.style.cursor = "pointer";
    ic.addEventListener("click", (e) => { e.stopPropagation(); goHistory(stream, card); });
    controls.insertBefore(ic, controls.querySelector(".space"));
    if (!card.__camZoomLayer) {
      card.addEventListener("click", (e) => {
        if (card.__adopted) return;   // already on its history page
        const path = e.composedPath();
        if (path.some((el) => el && el.classList && (el.classList.contains("controls") || el.classList.contains("shortcuts")
            || el.classList.contains("stream")) || (el && el.tagName === "HA-ICON"))) return;   // the card's own buttons
        window.dispatchEvent(new CustomEvent("haptic", { detail: "light" }));   // a light tap from the phone (HA app)
        goHistory(stream, card);
      });
      card.style.cursor = "pointer";
    }
  };
  // WebRTC Camera 3.7.1 turned the play button into a play/pause button that is always there; on Best Nest's cards it
  // shows only while the video is paused, as before (a live camera has nothing to pause).
  const playOnlyPaused = (card) => {
    const v = card.__bestnest && card.video;
    if (!v) return;
    const upd = () => { const b = card.querySelector && card.querySelector(".controls .play"); if (b) b.style.display = v.paused ? "block" : "none"; };
    if (!v.__bnPlay) { v.__bnPlay = true; ["play", "playing", "pause", "emptied"].forEach((e) => v.addEventListener(e, upd)); }
    upd();
  };
  const renderUI0 = P.renderCustomUI;
  P.renderCustomUI = function () { const r = renderUI0.apply(this, arguments); try { addHistory(this); playOnlyPaused(this); } catch (e) {} return r; };
  // Cards drawn before this module loaded (on every device; the iPhone part below walks them again for its zoom).
  const walkHist = (root) => root.querySelectorAll("*").forEach((el) => {
    if (el.tagName === "WEBRTC-CAMERA") { try { addHistory(el); playOnlyPaused(el); } catch (e) {} }
    if (el.shadowRoot) walkHist(el.shadowRoot);
  });
  walkHist(document);

  // ---- WebRTC first, on every device (2026-11-24 camera review) ----
  // The card starts MSE (relayed by HA core) and WebRTC side by side, then drops MSE when WebRTC's video arrives: a
  // second decoder and a source swap on every card start, and the ~33/day video-rtc.js:452 InvalidStateError. Here a
  // card starts WebRTC alone and starts MSE on the still-open WebSocket only on a real failure: the peer connection
  // failing, go2rtc answering the offer with an error, or ICE not connected 3 s after the answer (away from home the
  // direct connection usually can't be made). After an ICE time-out this browser uses the card's own side-by-side
  // start for 30 min (no 3 s wait on every card while away); a WebRTC success clears that.
  // Also: a card whose stream fails with a go2rtc error (a Nest error, a rate limit) used to stay on the error until
  // the view was reopened; now it closes its WebSocket, so the card's own reconnect tries again 15 s later (10 times).
  const WS_OPEN = 1, WS_CLOSED = 3;
  const MSE_KEY = "g2rtc_mse_until";
  const mseFirst = () => { try { return Date.now() < Number(localStorage.getItem(MSE_KEY) || 0); } catch (e) { return false; } };
  const remember = (on) => { try { if (on) localStorage.setItem(MSE_KEY, String(Date.now() + 30 * 60000)); else localStorage.removeItem(MSE_KEY); } catch (e) {} };
  const playing = (c) => c.pcState === WS_OPEN || (c.video && !c.video.paused && c.video.readyState > 1);
  const toMse = (c, why) => {
    if (c.__g2fb || !c.ws || c.wsState !== WS_OPEN || c.pcState === WS_OPEN) return;
    c.__g2fb = why;
    if (c.pc) { try { c.pc.close(); } catch (e) {} c.pc = null; c.pcState = WS_CLOSED; }
    if (c.mode.indexOf("mse") >= 0 && ("MediaSource" in window || "ManagedMediaSource" in window)) c.onmse();
    else if (c.mode.indexOf("mjpeg") >= 0) c.onmjpeg();
  };
  const onopen0 = P.onopen;
  P.onopen = function () {
    if (!this.__bestnest) return onopen0.apply(this, arguments);
    this.__g2fb = "";
    const how = this.__bnWant || (this.config && this.config.want);
    if (how) this.send({ type: "want", value: how });   // before the offer, so it starts in its place
    const solo = this.mode.indexOf("webrtc") >= 0 && "RTCPeerConnection" in window && !mseFirst();
    const saved = this.mode;
    if (solo) {
      this.mode = saved.split(",").filter((m) => m.indexOf("webrtc") === 0).join(",");
      // onpcvideo keeps MSE if mseCodecs looks better than WebRTC's tracks: stale codecs from an earlier fallback
      // would make it drop a working WebRTC with no MSE running.
      this.mseCodecs = "";
    }
    let result;
    try { result = onopen0.apply(this, arguments); } finally { this.mode = saved; }
    const pc = this.pc;
    if (pc) {
      pc.addEventListener("connectionstatechange", () => {
        if (pc.connectionState === "connected") { this.__g2errs = 0; if (solo || this.pcState === WS_OPEN) remember(false); }
        else if (solo && ["failed", "disconnected", "closed"].indexOf(pc.connectionState) >= 0 && this.pcState !== WS_OPEN) toMse(this, "webrtc " + pc.connectionState);
      });
    }
    this.onmessage["g2first"] = (msg) => {
      if (solo && msg.type === "webrtc/answer" && pc) {
        setTimeout(() => {
          if (this.pc === pc && pc.connectionState !== "connected" && this.pcState !== WS_OPEN) { remember(true); toMse(this, "ice timeout"); }
        }, 3000);
      } else if (msg.type === "error") {
        if (solo && !this.__g2fb && String(msg.value).indexOf("webrtc") === 0) { toMse(this, "webrtc error"); return; }
        if (playing(this) || (this.__g2errs || 0) >= 10) return;
        this.__g2errs = (this.__g2errs || 0) + 1;
        const ws = this.ws;
        setTimeout(() => { if (this.ws === ws && ws && !playing(this)) ws.close(); }, 1000); // the card's onclose retries
      }
    };
    return result;
  };
  if (P.onpcvideo) {
    const onpcvideo0 = P.onpcvideo;
    P.onpcvideo = function () { const r = onpcvideo0.apply(this, arguments); if (this.pcState === WS_OPEN) { remember(false); this.__g2errs = 0; } return r; };
  }

  // ---- Picture in picture plays on with the app in the background (iPhone) ----
  // iOS lets a page keep playing in the background only while it plays sound: a muted camera in picture in picture
  // froze as soon as the app went to the background (owner 2026-12-15). While a Best Nest camera is in picture in
  // picture, a silent sound plays beside it. It starts from the tap on the picture-in-picture button (iOS plays sound
  // only from a tap) and stops when the last one closes.
  const inPip = (c) => !!(c.video && (document.pictureInPictureElement === c.video
    || c.video.webkitPresentationMode === "picture-in-picture"));
  let keepAlive = null;
  const silence = () => {
    const n = 8000, buf = new ArrayBuffer(44 + n), v = new DataView(buf);
    const w = (o, t) => { for (let i = 0; i < t.length; i++) v.setUint8(o + i, t.charCodeAt(i)); };
    w(0, "RIFF"); v.setUint32(4, 36 + n, true); w(8, "WAVE"); w(12, "fmt "); v.setUint32(16, 16, true);
    v.setUint16(20, 1, true); v.setUint16(22, 1, true); v.setUint32(24, 8000, true); v.setUint32(28, 8000, true);
    v.setUint16(32, 1, true); v.setUint16(34, 8, true); w(36, "data"); v.setUint32(40, n, true);
    new Uint8Array(buf, 44).fill(128);   // 1 s of silence, 8-bit mono
    return URL.createObjectURL(new Blob([buf], { type: "audio/wav" }));
  };
  const keepPlaying = () => {
    try {
      if (!keepAlive) { keepAlive = new Audio(silence()); keepAlive.loop = true; keepAlive.setAttribute("playsinline", ""); }
      const p = keepAlive.play(); if (p && p.catch) p.catch(() => {});
    } catch (e) {}
  };
  const stopPlaying = () => {
    setTimeout(() => { if (keepAlive && !bnCams().some(inPip)) keepAlive.pause(); }, 300);
  };
  const pipOf = (e) => {
    const b = e.target && e.target.closest && e.target.closest(".pictureinpicture");
    const cam = b && b.closest("webrtc-camera");
    return cam && cam.__bestnest ? cam : null;
  };
  // the tap: start the sound inside it (only on the way into picture in picture)
  document.addEventListener("click", (e) => { const c = pipOf(e); if (c && !inPip(c)) keepPlaying(); }, true);
  const watchPip = (c) => {
    const v = c.__bestnest && c.video;
    if (!v || v.__bnPip) return;
    v.__bnPip = true;
    v.addEventListener("enterpictureinpicture", () => { keepPlaying(); armHold(c); pipping.add(c); });
    v.addEventListener("leavepictureinpicture", stopPlaying);
    v.addEventListener("webkitpresentationmodechanged", () => {
      if (inPip(c)) { keepPlaying(); armHold(c); pipping.add(c); } else { stopPlaying(); setTimeout(() => release(c), 0); }
    });
    v.addEventListener("leavepictureinpicture", () => setTimeout(() => release(c), 0));
  };
  // A camera in picture in picture outlives its page (owner 2026-12-15: it went black on leaving the page, the app still
  // open). Leaving a page takes its cards out of the document, and a video out of the document stops. So a card in
  // picture in picture that is being taken out moves into a holder on the page (behind everything) and plays on there;
  // back on its page it returns to its place (still in picture in picture); closing picture in picture with its page
  // gone ends it like any card that leaves.
  let pipHold = null;
  const holder = () => {
    if (!pipHold || !pipHold.isConnected) {
      pipHold = document.createElement("div");
      pipHold.id = "bn-pip-hold";
      pipHold.style.cssText = "position:fixed;left:0;top:0;width:320px;height:180px;overflow:hidden;z-index:-1;pointer-events:none;opacity:0.01;";
      document.body.appendChild(pipHold);
    }
    return pipHold;
  };
  const putBack = (c) => {
    const h = c.__bnHeld;
    if (!h || !h.parent || !h.parent.isConnected) return false;
    c.__bnHeld = null;
    h.parent.insertBefore(c, h.next && h.next.parentNode === h.parent ? h.next : null);
    return true;
  };
  const release = (c) => {
    if (!c.__bnHeld || inPip(c)) return;
    if (!putBack(c)) { c.__bnHeld = null; c.remove(); }   // its page is gone: it leaves (and its stream stops)
  };
  const hold = (c) => {
    if (c.__bnHeld || !document.body) return;
    c.__bnHeld = { parent: c.parentNode, next: c.nextSibling };
    holder().appendChild(c);   // straight back into the document: the video keeps playing
    if (c.video && c.video.paused) { const p = c.video.play(); if (p && p.catch) p.catch(() => {}); }
  };
  // The card's own "taken out of the page" step reads its `background` flag first thing (custom elements fix their
  // lifecycle steps when defined, so they can't be patched): while in picture in picture that read is the cue.
  const armHold = (c) => {
    if (c.__bnArmed) return;
    c.__bnArmed = true;
    let bg = c.background;
    Object.defineProperty(c, "background", {
      configurable: true,
      get() { if (!this.isConnected && inPip(this)) hold(this); return bg; },
      set(v) { bg = v; },
    });
  };
  const pipping = new Set();
  setInterval(() => {
    pipping.forEach((c) => {
      if (!inPip(c)) { pipping.delete(c); release(c); return; }
      if (!c.isConnected) hold(c);   // taken out without the cue: catch it here
      else if (c.__bnHeld) putBack(c);   // back on its page while still in picture in picture: home again
    });
  }, 1000);
  const renderUI1 = P.renderCustomUI;
  P.renderCustomUI = function () { const r = renderUI1.apply(this, arguments); try { watchPip(this); } catch (e) {} return r; };

  // ---- Back in the app (iPhone) ----
  // iOS freezes the app in the background and kills its connections, but the card still holds its dead peer
  // connection, and its own "visible again" connect does nothing while it holds one: the picture stayed on the
  // snapshot (12-15, Front Yard: 3 minutes). Away 5 s or more: each Best Nest camera that hasn't started over by itself
  // starts a fresh connection. A card whose stream-link sign-in never answered (sent on a socket that died) stays
  // "Loading.." and refuses to connect again: after 6 s it is cleared and the card tries again.
  const bnCams = () => {
    const out = [];
    const w = (root) => root.querySelectorAll("*").forEach((el) => {
      if (el.tagName === "WEBRTC-CAMERA" && el.__bestnest && el.isConnected) out.push(el);
      if (el.shadowRoot) w(el.shadowRoot);
    });
    w(document);
    return out;
  };
  bnCams().forEach((c) => { try { watchPip(c); } catch (e) {} });   // cards drawn before this module loaded
  // The spinner shows from this moment (its 20 s window could have run out while the app was away)
  const spinNow = (c) => { c.__bnBack = Date.now(); try { (c.onhass || []).forEach((f) => f()); } catch (e) {} };
  const restart = (c) => {
    spinNow(c);
    const m = c.querySelector(".mode");
    if (m && m.innerText === "Loading..") m.innerText = "";
    c.__bnLoading = 0;
    try { c.ondisconnect(); } catch (e) {}
    setTimeout(() => { if (c.isConnected) c.onconnect(); }, 100);
  };
  let bnHiddenAt = 0;
  const backInApp = () => {
    if (document.hidden) return;
    const away = bnHiddenAt ? Date.now() - bnHiddenAt : 0;
    bnHiddenAt = 0;
    if (away < 5000) return;
    const back = Date.now();
    bnCams().filter((c) => !inPip(c)).forEach(spinNow);
    setTimeout(() => bnCams().forEach((c) => {
      if (inPip(c)) return;   // picture in picture: it kept playing (restarting would close it)
      if ((c.connectTS || 0) >= back) return;   // it started over by itself
      const m = c.querySelector(".mode");
      if (m && m.innerText === "Loading..") return;   // its own new start is signing in: the guard below watches it
      restart(c);
    }), 400);
  };
  document.addEventListener("visibilitychange", () => { if (document.hidden) bnHiddenAt = Date.now(); else backInApp(); });
  window.addEventListener("pagehide", () => { bnHiddenAt = Date.now(); });
  window.addEventListener("pageshow", backInApp);
  setInterval(() => {
    if (document.hidden) return;
    bnCams().forEach((c) => {
      const m = c.querySelector(".mode");
      if (!m || m.innerText !== "Loading..") { c.__bnLoading = 0; return; }
      if (!c.__bnLoading) { c.__bnLoading = Date.now(); return; }
      if (Date.now() - c.__bnLoading > 6000) restart(c);
    });
  }, 1000);

  if (Element.prototype.requestFullscreen) return; // real full screen exists here: the zoom layer is iPhone-only

  // .player: the snapshot behind the video is "cover" on the 16:9 card; here it must letterbox like the video (contain),
  // or the still image would show above and below the live picture in portrait.
  const STYLE_EXTRA = " .player { background-size: contain !important; aspect-ratio: auto !important; } ha-card { border-radius: 0 !important; border: none !important; box-shadow: none !important;"
    + " background: #000 !important; } .controls .fullscreen { display: none !important; }"
    + " .controls { bottom: calc(env(safe-area-inset-bottom) + 10px) !important; }"
    + " .header { top: calc(env(safe-area-inset-top) + 10px) !important; }";

  function withExtraStyle(style) {
    if (typeof style !== "string") return bnStyleOption(STYLE_EXTRA);
    let css = style;   // JSON-encoded for WebRTC Camera before 3.7.0 (bnStyleOption), plain CSS for 3.7.0 and later
    try { const t = JSON.parse(style); if (typeof t === "string") css = t; } catch (e) { /* plain CSS */ }
    return bnStyleOption(css + STYLE_EXTRA);
  }

  function open(card) {
    if (document.getElementById("cam-zoom-layer")) return;
    const raw = card.__camZoomConfig || { url: card.config && card.config.url };
    const layer = document.createElement("div");
    layer.id = "cam-zoom-layer";
    layer.style.cssText = "position:fixed;inset:0;z-index:2147483000;background:#000;touch-action:none;"
      + "overscroll-behavior:contain;-webkit-user-select:none;user-select:none;";
    const big = document.createElement("webrtc-camera");
    big.__camZoomLayer = true;
    big.__bestnest = true;
    big.style.cssText = "display:block;width:100%;height:100%;";
    big.setConfig(Object.assign({}, raw, {
      style: withExtraStyle(raw.style),
      intersection: 0,
      digital_ptz: Object.assign({}, raw.digital_ptz, { persist: false }), // opens at 1x every time
    }));
    big.hass = card.hass;
    // Reuse the stream already playing : the layer used to start a second connection of the same camera
    // (0.7-1.5 s to a picture, 2 more Nest keyframes). Over WebRTC the small card's video is a MediaStream: the layer
    // shows the same tracks at once. After a reconnect, or if there's no MediaStream (MSE away from home), the layer
    // connects on its own as before.
    big.onconnect = function () {
      const s = card.video && card.video.srcObject;
      if (!this.__shared && this.video && typeof MediaStream !== "undefined" && s instanceof MediaStream
          && s.getVideoTracks().some((t) => t.readyState === "live")) {
        this.__shared = 1;
        this.video.srcObject = new MediaStream(s.getTracks());
        this.play();
        try { this.setStatus("RTC", this.config.title || ""); } catch (e) {}
        return true;
      }
      delete this.onconnect; // its own stream from now on
      return this.onconnect();
    };
    const close = document.createElement("div");
    close.textContent = "✕";
    close.setAttribute("role", "button");
    close.setAttribute("aria-label", "Close");
    close.style.cssText = "position:absolute;top:calc(env(safe-area-inset-top) + 10px);right:calc(env(safe-area-inset-right) + 10px);"
      + "width:38px;height:38px;border-radius:50%;background:rgba(0,0,0,.45);-webkit-backdrop-filter:blur(6px);"
      + "backdrop-filter:blur(6px);color:#fff;font:600 18px/38px -apple-system,system-ui,sans-serif;text-align:center;"
      + "z-index:2;cursor:pointer;";
    const hint = document.createElement("div");
    hint.textContent = "Pinch to zoom · drag to move";
    hint.style.cssText = "position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);padding:8px 14px;"
      + "border-radius:999px;background:rgba(0,0,0,.55);color:#fff;font:500 14px -apple-system,system-ui,sans-serif;"
      + "pointer-events:none;transition:opacity .6s;z-index:2;white-space:nowrap;";
    setTimeout(() => { hint.style.opacity = "0"; }, 1800);
    const bodyOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const shut = (ev) => {
      if (ev) { ev.preventDefault(); ev.stopPropagation(); }
      document.body.style.overflow = bodyOverflow;
      layer.remove();
    };
    close.addEventListener("click", shut);
    close.addEventListener("touchend", shut);
    layer.__shut = () => shut();   // the history icon closes the layer before leaving
    layer.append(big, close, hint);
    document.body.appendChild(layer);
  }

  const patch = (card) => {
    if (!card.__bestnest || card.__camZoomLayer) return;
    // WebRTC Camera before 3.7.0 put its iPhone full screen on the card itself
    if (Object.prototype.hasOwnProperty.call(card, "requestFullscreen")) {
      card.requestFullscreen = () => { open(card); return Promise.resolve(); };
    }
    // 3.7.0 and later call the video's own full screen (the bare iOS player: no name, no LIVE, no ✕)
    const v = card.video;
    if (v && v.webkitEnterFullscreen && !v.__bnZoom) {
      v.__bnZoom = 1;
      v.webkitEnterFullscreen = () => open(card);
    }
  };

  const setConfig = P.setConfig;
  P.setConfig = function (config) { this.__camZoomConfig = config; return setConfig.call(this, config); };
  const renderCustomUI = P.renderCustomUI;
  P.renderCustomUI = function () { const r = renderCustomUI.apply(this, arguments); patch(this); return r; };

  // Cards drawn before this module loaded: patch them too (their config is still in this.config).
  const walk = (root) => root.querySelectorAll("*").forEach((el) => {
    if (el.tagName === "WEBRTC-CAMERA") {
      if (!el.__camZoomConfig && el.config) {
        el.__camZoomConfig = Object.assign({}, el.config, { streams: undefined, mode: undefined, media: undefined });
        delete el.__camZoomConfig.streams; delete el.__camZoomConfig.mode; delete el.__camZoomConfig.media;
      }
      patch(el);
      try { addHistory(el); } catch (e) {}
    }
    if (el.shadowRoot) walk(el.shadowRoot);
  });
  walk(document);
})();
