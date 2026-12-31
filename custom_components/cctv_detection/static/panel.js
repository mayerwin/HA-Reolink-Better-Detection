/* "Camera detection": Live, Visits, Faces, Settings, and one visit full screen (class Visit). Part of the cctv_detection component; everything comes from /api/cctv_detection/*. */
const API = "/api/cctv_detection";
/* which cameras there are: the detection says it (trigger/house.py). The last answer is remembered, so nothing waits for it */
let CAMS = [], WIDE = new Set(), FACES = [], VEHICLES = [], PHONES, GROUP, FIXED = [], E = {}; // E: the entities this home has for "who decides", the alarm's mode and so on (options.py)
const OWN_PHONES = "input_text.cctv_message_phones", OWN_GROUP = "input_boolean.cctv_message_group"; // the helpers of a home that sends the messages by itself (then they count)
const house = (d) => { E = d.entities ?? {}; PHONES = Array.isArray(d.phones) ? d.phones : undefined; GROUP = d.group; FIXED = d.yaml ?? []; VEHICLES = d.cameras.filter((c) => c.vehicles).map((c) => c.name); CAMS = d.cameras.map((c) => c.name); WIDE = new Set(d.cameras.filter((c) => c.wide).map((c) => c.name)); FACES = d.cameras.filter((c) => c.faces).map((c) => c.name); };
try { house(JSON.parse(localStorage.getItem("cctv-house"))); } catch {}
const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
const two = (n) => String(n).padStart(2, "0");
const clock = (t, sec = true) => { const d = new Date(t * 1000); return `${two(d.getHours())}:${two(d.getMinutes())}${sec ? ":" + two(d.getSeconds()) : ""}`; };
const dayName = (t) => { const d = new Date(t * 1000), n = new Date(), y = new Date(n - 864e5); return d.toDateString() === n.toDateString() ? "Today" : d.toDateString() === y.toDateString() ? "Yesterday" : d.toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" }); };
const el = (tag, props = {}, ...kids) => { const e = document.createElement(tag); for (const [k, v] of Object.entries(props)) k in e ? (e[k] = v) : e.setAttribute(k, v); e.append(...kids.filter((x) => x != null)); return e; };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const CSS = `
:host{display:block;min-height:100%;background:var(--primary-background-color);color:var(--primary-text-color);font-family:var(--ha-font-family-body,Roboto,sans-serif);font-size:14px;line-height:1.45}
*{box-sizing:border-box}[hidden]{display:none!important}
header{position:sticky;top:0;z-index:5;display:flex;align-items:center;gap:4px;min-height:56px;padding:0 12px;background:var(--app-header-background-color,var(--primary-color));color:var(--app-header-text-color,#fff);border-bottom:var(--app-header-border-bottom,none)}
header h1{font-size:20px;font-weight:400;margin:0 16px 0 8px;white-space:nowrap}
header button{font:500 14px/56px inherit;font-family:inherit;color:inherit;background:none;border:0;border-bottom:2px solid transparent;padding:0 14px;height:56px;cursor:pointer;opacity:.75}
header button[aria-selected=true]{opacity:1;border-color:currentColor}
button:focus-visible,input:focus-visible,.tile:focus-visible{outline:2px solid var(--primary-color);outline-offset:2px}
.charge{display:flex;flex-wrap:wrap;align-items:center;gap:8px 16px;max-width:1500px;margin:0 auto;padding:14px 16px 0;color:var(--secondary-text-color)}.seg{display:inline-flex;border:1px solid var(--divider-color);border-radius:20px;overflow:hidden;background:var(--card-background-color)}.seg button{font:500 14px var(--ha-font-family-body,Roboto,sans-serif);min-height:38px;padding:0 18px;border:0;background:none;color:var(--primary-text-color);cursor:pointer}.seg.on2{border:0;border-radius:0;background:none;gap:8px}.seg.on2 button{border:1px solid var(--divider-color);border-radius:20px;background:var(--card-background-color)}.seg button[aria-checked=true]{background:var(--primary-color);color:var(--text-primary-color,#fff)}
main{max-width:1500px;margin:0 auto;padding:16px}
h2{font-size:18px;font-weight:500;margin:28px 0 4px}h2:first-child{margin-top:4px}
p{margin:0 0 12px;color:var(--secondary-text-color);max-width:75ch}
.status{display:flex;flex-wrap:wrap;gap:4px 24px;margin-bottom:14px}.status b{font-weight:500}.bad{color:var(--error-color)}
.grid{display:grid;gap:12px;grid-template-columns:repeat(12,1fr)}
.tile{position:relative;grid-column:span 3;background:#000;border-radius:var(--ha-card-border-radius,12px);overflow:hidden;cursor:pointer;aspect-ratio:7/4;border:0;padding:0;display:block;width:100%}
.tile.wide{grid-column:span 6;aspect-ratio:8/3}.tile.big{grid-column:1/-1;aspect-ratio:7/4;max-height:82vh}.tile.wide.big{aspect-ratio:8/3}
.tile canvas{width:100%;height:100%;object-fit:contain;display:block}
.tag{position:absolute;left:8px;bottom:8px;background:rgba(0,0,0,.65);color:#fff;border-radius:6px;padding:3px 9px;font-size:13px}.tag i{font-style:normal;opacity:.75;margin-left:6px}
.card{background:var(--card-background-color);border:1px solid var(--divider-color);border-radius:var(--ha-card-border-radius,12px);padding:16px}
.strip{display:grid;grid-template-columns:76px 1fr;align-items:center;gap:6px 10px}.strip svg{width:100%;height:20px;display:block;border-radius:3px}.strip .axis{height:16px}.strip text{fill:var(--secondary-text-color);font-size:11px}
.key{display:flex;flex-wrap:wrap;gap:4px 18px;margin-top:12px;color:var(--secondary-text-color);font-size:13px}.key i{display:inline-block;width:12px;height:12px;border-radius:2px;margin-right:6px;vertical-align:-1px}
.visits{display:grid;gap:12px;grid-template-columns:repeat(auto-fill,minmax(290px,1fr))}
.visit{padding:0;overflow:hidden}.visit img{width:100%;aspect-ratio:2;object-fit:cover;display:block;background:var(--secondary-background-color)}.visit div{padding:10px 14px 12px}.visit b{font-weight:500;font-size:15px}.visit span{display:block;color:var(--secondary-text-color)}
.faces{display:grid;gap:10px;grid-template-columns:repeat(auto-fill,minmax(124px,1fr))}
.face{position:relative;border:2px solid transparent;border-radius:10px;padding:0;background:var(--card-background-color);color:inherit;font:inherit;font-size:12px;cursor:pointer;overflow:hidden;text-align:left}
.face .under b{color:var(--primary-text-color);font-weight:500;display:block}
.act{position:sticky;bottom:12px;margin-top:16px;display:flex;flex-wrap:wrap;gap:8px;align-items:center;box-shadow:0 4px 18px rgba(0,0,0,.35);z-index:4}
.act button,.more{font:500 14px inherit;font-family:inherit;min-height:40px;padding:0 16px;border-radius:20px;border:1px solid var(--divider-color);background:var(--secondary-background-color);color:var(--primary-text-color);cursor:pointer}
.act input{font:inherit;min-height:40px;width:150px;padding:0 12px;border-radius:8px;border:1px solid var(--divider-color);background:var(--primary-background-color);color:inherit}
.subs,.chips{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 14px}
.subs button,.chips button,.row button,.toast button,.full button{font:500 14px var(--ha-font-family-body,Roboto,sans-serif);min-height:38px;padding:0 14px;border-radius:19px;border:1px solid var(--divider-color);background:var(--card-background-color);color:var(--primary-text-color);cursor:pointer}
.subs button[aria-selected=true],.chips button[aria-pressed=true],.row button.main{background:var(--primary-color);border-color:var(--primary-color);color:var(--text-primary-color,#fff)}
.subs i{font-style:normal;margin-left:8px;opacity:.75}button.bad{border-color:var(--error-color)}
button:focus-visible,.face:focus-visible,.face1:focus-visible,input:focus-visible{outline:2px solid var(--primary-color);outline-offset:2px}
.cards{display:grid;gap:12px;grid-template-columns:repeat(auto-fill,minmax(230px,1fr))}.cards>p{grid-column:1/-1}
.face1{padding:0;display:flex;flex-direction:column;transition:opacity .17s,transform .17s}.leaving{opacity:0;transform:scale(.96);pointer-events:none}
.thumb{position:relative;background:var(--secondary-background-color);overflow:hidden}.thumb img{width:100%;aspect-ratio:1;object-fit:contain;display:block}
.face1>.thumb{border-radius:11px 11px 0 0}.thumb .tag{left:6px;bottom:6px;font-size:12px;padding:2px 7px}
.zoom,.more1{position:absolute;top:6px;right:6px;width:36px;height:36px;padding:0;border:0;border-radius:18px;background:rgba(0,0,0,.6);color:#fff;cursor:pointer;display:grid;place-items:center;font:500 14px var(--ha-font-family-body,Roboto,sans-serif)}.more1{right:auto;left:6px}.zoom ha-icon{--mdc-icon-size:20px}
.rest{display:grid;grid-template-columns:repeat(3,1fr);gap:4px;padding:4px}.rest[hidden]{display:none}.rest .tag{display:none}.rest .zoom{width:26px;height:26px;top:2px;right:2px}
.face1 .text{padding:10px 12px 0;flex:1}.face1 .text b{font-weight:500;display:block}.face1 .text span{display:block;color:var(--secondary-text-color);font-size:13px}
.face1 .combo{margin:10px 12px 0}.face1 .row{padding:8px 12px 12px}.row{display:flex;flex-wrap:wrap;gap:8px;align-items:center}.row .main{flex:1}.row .icon{width:38px;padding:0;display:grid;place-items:center}.row.head{margin-bottom:14px}.row.head h2{margin:0 auto 0 4px}
.combo{position:relative}.combo input,.sets input[type=number]{width:100%;min-height:38px;padding:0 12px;font:inherit;border-radius:8px;border:1px solid var(--divider-color);background:var(--primary-background-color);color:inherit}
.opts{position:absolute;z-index:6;left:0;right:0;top:100%;max-height:230px;overflow:auto;background:var(--card-background-color);border:1px solid var(--divider-color);border-radius:8px;box-shadow:0 6px 20px rgba(0,0,0,.35)}.opts div{padding:9px 12px;cursor:pointer}.opts .on,.opts div:hover{background:var(--secondary-background-color)}
.wide2{grid-template-columns:repeat(auto-fill,minmax(min(100%,340px),1fr))}.pair{display:grid;grid-template-columns:1fr 1fr;gap:4px}.pair .rest{grid-template-columns:repeat(2,1fr);padding:0;align-content:start}.group .pair>.thumb{border-radius:11px 0 0 0}.group .rest .thumb img{aspect-ratio:3/2}.row.head .text{margin-right:auto}.row.head .text b{display:block;font-weight:500}.row.head .text span{color:var(--secondary-text-color);margin-right:10px}.row.head .combo{width:200px}
.who1{padding:0 0 12px;overflow:hidden;text-align:left;font:inherit;color:inherit;cursor:pointer}.who1 img{width:100%;aspect-ratio:1;object-fit:cover;display:block}.who1 b,.who1 span{display:block;padding:0 14px}.who1 b{font-weight:500;font-size:16px;padding-top:10px}.who1 span{color:var(--secondary-text-color)}
.face[aria-checked=true]{border-color:var(--primary-color)}.face .under{display:block;padding:5px 8px 6px;color:var(--secondary-text-color)}.face .thumb .zoom{width:30px;height:30px}
.sets{display:grid;gap:12px;max-width:760px}.sets .t{display:flex;justify-content:space-between;align-items:center;gap:12px;font-weight:500}.sets input[type=range]{width:100%;margin:12px 0 6px;accent-color:var(--primary-color)}.sets input[type=checkbox]{width:18px;height:18px;vertical-align:-3px;accent-color:var(--primary-color)}.sets input[type=number]{width:84px}.sets p{margin:6px 0 0}
.toast{position:fixed;z-index:9;left:50%;bottom:20px;transform:translateX(-50%);display:flex;gap:14px;align-items:center;background:var(--primary-text-color);color:var(--primary-background-color);padding:8px 10px 8px 18px;border-radius:24px;min-height:44px;max-width:92vw}.toast.bad{background:var(--error-color);color:#fff}
.full{position:fixed;inset:0;z-index:10;background:rgba(0,0,0,.88);display:flex;flex-direction:column;align-items:center;justify-content:center;gap:12px;padding:14px;color:#fff;outline:0}.full canvas{max-width:100%;max-height:82vh}
.note{color:var(--secondary-text-color)}
main .charge{max-width:none;margin:0 0 10px;padding:14px 16px;background:var(--card-background-color);border:1px solid var(--divider-color);border-radius:var(--ha-card-border-radius,12px)}main .charge>span{flex:1 1 280px}main .charge>span:first-child{flex:0 0 auto;color:var(--primary-text-color);font-weight:500}main .charge>.seg:first-child+span{flex:1 1 280px}
.paint{position:relative;background:#000;border-radius:var(--ha-card-border-radius,12px);overflow:hidden;line-height:0}.paint canvas{width:100%;display:block}.paint canvas+canvas{position:absolute;inset:0;height:100%;touch-action:none;cursor:crosshair}
.tools{display:flex;flex-wrap:wrap;gap:8px 14px;align-items:center;margin:12px 0}.tools label{display:inline-flex;align-items:center;gap:8px;color:var(--secondary-text-color)}.tools input[type=range]{width:120px;accent-color:var(--primary-color)}.tools input[type=checkbox]{width:18px;height:18px;accent-color:var(--primary-color)}
.tools button:disabled{opacity:.45;cursor:default}.row button.main:disabled{opacity:.45;cursor:default}.tools .row .main{flex:0 0 auto}
.old{display:grid;gap:8px;max-width:760px}.old .card{display:flex;align-items:center;gap:12px;padding:8px 10px 8px 16px}.old span{flex:1}
.visit[role=button]{cursor:pointer}
@media(max-width:900px){.tile{grid-column:span 6}.tile.wide{grid-column:1/-1}}
@media(max-width:600px){header h1{display:none}header button{padding:0 12px}main{padding:10px}.act{bottom:6px}}
`;

/* ---------- one visit, full screen: the picture at once, then the recording straight from the recorder, or live ---------- */
const VCSS = `
.one{position:fixed;inset:0;z-index:20;background:#000;color:#fff;overflow:hidden;outline:0;font:14px/1.4 var(--ha-font-family-body,Roboto,sans-serif);user-select:none;-webkit-user-select:none}
.one *{box-sizing:border-box}.one [hidden]{display:none!important}
.stage{position:absolute;inset:0}
@media(orientation:portrait){.stage.turn{inset:auto;top:0;left:100%;width:100vh;width:100dvh;height:100vw;transform-origin:0 0;transform:rotate(90deg)}}
@media(orientation:landscape){.rot{display:none!important}}
.stage canvas,.stage video{position:absolute;inset:0;width:100%;height:100%;object-fit:contain}
.stage video{opacity:0;background:#000}.stage.on video{opacity:1}
.top,.low{position:absolute;left:0;right:0;display:flex;align-items:center;gap:8px;padding:10px 14px;transition:opacity .2s}
.top{top:0;background:linear-gradient(#000b,#0000)}.low{bottom:0;flex-wrap:wrap;background:linear-gradient(#0000,#000c)}
.quiet .top,.quiet .low{opacity:0;pointer-events:none}
.top b{font-weight:500;font-size:16px;flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.one button{font:500 14px var(--ha-font-family-body,Roboto,sans-serif);min-width:44px;height:44px;padding:0 14px;border:0;border-radius:22px;background:#0009;color:#fff;cursor:pointer;display:inline-flex;align-items:center;justify-content:center;gap:6px;white-space:nowrap}
.one button[aria-pressed=true]{background:#fff;color:#000}.one button.live[aria-pressed=true]{background:#E53935;color:#fff}.one button.off{background:#E53935}
.one button:focus-visible,.one input:focus-visible{outline:2px solid #fff;outline-offset:2px}
.low input{flex:1 1 100%;margin:0;height:24px;accent-color:#fff;cursor:pointer}.low .gap{flex:1}
.word{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);display:flex;flex-direction:column;align-items:center;gap:12px;text-align:center;text-shadow:0 1px 4px #000;pointer-events:none}.word>div{pointer-events:auto;display:flex;gap:10px}.word button{background:#000a;border:1px solid #fff6}
.load{position:absolute;left:0;top:0;height:3px;width:30%;background:#fff;animation:load 1.1s linear infinite}@keyframes load{from{left:-30%}to{left:100%}}
`;
const BEFORE = 5, AFTER = 20; // s around the moment the detection saw it
const H265 = 'video/mp4; codecs="hvc1.1.6.L153.B0"';

class Visit {
  static fits(id) { return /^[a-z]+-\d{9,11}(-[a-z]+)?$/.test(id); }
  constructor(panel, id, message) {
    this.panel = panel; this.id = id; this.message = message;
    const [cam, t, kind] = id.split("-");
    this.cam = cam; this.t = +t; this.kind = kind; this.from = this.t - BEFORE; this.until = this.t + AFTER;
    this.t0 = performance.now(); this.took = {}; this.run = 0; this.hd = false; this.mode = "clip";
    const icon = (i) => el("ha-icon", { icon: `mdi:${i}` });
    const b = (i, label, f, cls = "") => { const x = el("button", { className: cls, title: label, ariaLabel: label, onclick: (e) => { e.stopPropagation(); this.wake(); f(); } }); x.append(i ? icon(i) : label); return x; };
    this.still = el("canvas"); this.video = el("video", { muted: true, playsInline: true, autoplay: true });
    this.bar = el("input", { type: "range", min: 0, max: 1, step: 0.05, value: 0, ariaLabel: "Position" });
    this.bar.oninput = () => { this.wake(); this.video.currentTime = this.begin + +this.bar.value; if (this.video.ended) this.video.play().catch(() => {}); };
    this.bar.onclick = (e) => e.stopPropagation();
    this.word = el("div", { className: "word" }); this.load = el("div", { className: "load" });
    this.name = el("b", { textContent: `${kind ? cap(kind) + " · " : ""}${cap(cam)} · ${dayName(this.t) === "Today" ? "" : dayName(this.t) + " "}${clock(this.t)}` });
    this.play_ = b("pause", "Pause", () => this.toggle());
    this.live_ = b("", "Live", () => (this.mode === "live" ? this.clip() : this.live()), "live");
    this.hd_ = b("", "4K", () => this.quality()); this.hd_.hidden = !window.MediaSource?.isTypeSupported(H265);
    this.sound_ = b("volume-off", "Sound", () => { this.video.muted = !this.video.muted; this.marks(); });
    this.turn_ = b("phone-rotate-landscape", "Turn the picture", () => { const on = this.stage.classList.toggle("turn"); try { localStorage.setItem("cctv-turn", on ? "1" : "0"); } catch {} }, "rot");
    this.off_ = b("", "Disarm", () => this.disarm(), "off"); this.off_.hidden = true;
    this.back_ = b("rewind-10", "10 seconds earlier", () => this.earlier());
    this.stage = el("div", { className: "stage", onclick: () => (this.box.classList.contains("quiet") ? this.wake() : this.hush()) }, this.still, this.video, this.word, this.load,
      el("div", { className: "top" }, b("close", "Close", () => panel.shut()), this.name, this.off_, this.turn_),
      el("div", { className: "low" }, this.bar, this.play_, this.back_, this.sound_, el("span", { className: "gap" }), this.hd_, this.live_));
    let turn = true; try { turn = localStorage.getItem("cctv-turn") !== "0"; } catch {}
    this.stage.classList.toggle("turn", turn);
    this.box = el("div", { className: "one", role: "dialog", ariaLabel: this.name.textContent, tabIndex: -1 }, el("style", { textContent: VCSS }), this.stage);
    this.box.onkeydown = (e) => { if (e.key === "Escape") panel.shut(); else if (e.key === " " && e.target === this.box) { e.preventDefault(); this.toggle(); } };
    const v = this.video;
    const runs = () => { this.stage.classList.add("on"); this.load.hidden = true; this.word.replaceChildren(); this.marks(); this.wake(); this.done(this.mode); };
    v.ontimeupdate = () => { if (!v.paused && !v.seeking && v.readyState > 2 && !this.stage.classList.contains("on") && v.currentTime > this.begin + 0.05) runs(); if (this.mode === "clip" && !this.bar.matches(":active")) this.bar.value = v.currentTime - this.begin; };
    v.onplaying = runs;
    v.onplay = v.onpause = () => this.marks();
    v.onwaiting = () => { this.load.hidden = false; const s = v.buffered; for (let i = 0; i < s.length; i++) if (s.start(i) > v.currentTime && s.start(i) - v.currentTime < 1.5) { v.currentTime = s.start(i) + 0.01; return; } };
    v.onended = () => this.over();
    this.vis = () => { if (document.hidden) { if (this.mode === "live") this.stop(); else v.pause(); } else if (this.mode === "live") this.live(); };
    document.addEventListener("visibilitychange", this.vis);
    panel.shadowRoot.append(this.box); this.box.focus({ preventScroll: true });
    this.update(); this.photo(); this.clip(); this.names();
  }
  get hass() { return this.panel._hass; }
  close() { this.gone = true; this.stop(); clearTimeout(this.sleep); document.removeEventListener("visibilitychange", this.vis); this.box.remove(); }
  update() { const armed = !!E.disarm && (this.hass.states[E.mode]?.state ?? "").startsWith("armed"); if (this.off_.hidden === armed && !this.off_.disabled) this.off_.hidden = !armed; }
  wake() { this.box.classList.remove("quiet"); clearTimeout(this.sleep); this.sleep = setTimeout(() => { if (!this.video.paused && !this.video.ended) this.hush(); }, 3500); }
  hush() { this.box.classList.add("quiet"); }
  marks() {
    const v = this.video, live = this.mode === "live";
    if (v.ended) this.load.hidden = true;
    this.play_.firstChild.icon = v.ended ? "mdi:replay" : v.paused ? "mdi:play" : "mdi:pause"; this.play_.title = this.play_.ariaLabel = v.ended ? "Play again" : v.paused ? "Play" : "Pause";
    this.sound_.firstChild.icon = v.muted ? "mdi:volume-off" : "mdi:volume-high";
    this.live_.ariaPressed = String(live); this.hd_.ariaPressed = String(this.hd);
    this.bar.hidden = this.play_.hidden = live;
  }
  toggle() { const v = this.video; if (v.ended) v.currentTime = this.begin; v.paused || v.ended ? v.play().catch(() => {}) : v.pause(); }

  /* how long it took, on the real phone: event cctv_visit_opened */
  done(what) {
    if (this.took[what]) return;
    this.took[what] = Math.round(performance.now() - this.t0);
    if (what === "clip") this.hass.callWS({ type: "fire_event", event_type: "cctv_visit_opened", event_data: { id: this.id, message: this.message, page_ms: Math.round(this.t0), photo_ms: this.took.photo ?? null, clip_ms: this.took.clip, first_bytes_ms: this.took.bytes ?? null, screen: `${innerWidth}x${innerHeight}` } }).catch(() => {});
  }
  async photo() {
    const draw = async (r) => { const p = await createImageBitmap(await r.blob()); if (this.gone || this.drawn) return; this.paint(p, p.width, p.height); this.done("photo"); };
    try { await draw(await this.panel.get(`ask/picture?visit=${encodeURIComponent(this.id)}`)); } catch {
      try { const r = await this.hass.fetchWithAuth(`/api/image_proxy/image.cctv_${this.cam}_visit`); if (r.ok && Date.now() / 1000 - this.t < 120) await draw(r); } catch {}
    }
  }
  paint(what, w, h) { this.drawn = true; this.still.width = w; this.still.height = h; this.still.getContext("2d").drawImage(what, 0, 0); }
  async names() {
    try {
      const e = (await (await this.panel.get("ask/visits")).json()).find((x) => x.id === this.id);
      if (e?.who && !["unknown", "no face seen"].includes(e.who)) this.name.textContent = this.name.textContent.replace(/^\w+/, () => e.who);
    } catch {}
  }

  /* ---- playing ---- */
  stop() { // the last picture stays until the next one plays
    this.run++; this.cut?.abort(); this.ws?.close(); this.ws = null;
    const v = this.video;
    if (this.stage.classList.contains("on") && v.videoWidth) this.paint(v, v.videoWidth, v.videoHeight);
    this.stage.classList.remove("on"); v.pause(); if (v.src) { v.removeAttribute("src"); v.load(); }
  }
  say(text, ...more) { this.load.hidden = true; this.word.replaceChildren(el("span", { textContent: text }), el("div", {}, ...more)); this.box.classList.remove("quiet"); }
  button(text, f) { return el("button", { textContent: text, onclick: (e) => { e.stopPropagation(); f(); } }); }
  over() { if (this.mode !== "clip") return; this.marks(); this.say("", this.button("Play again", () => this.toggle()), this.button("Live", () => this.live())); }
  quality() { this.hd = !this.hd; this.mode === "live" ? this.live() : this.clip(this.video.currentTime - (this.begin ?? 0)); }
  earlier() {
    const at = this.mode === "live" ? null : this.video.currentTime - this.begin;
    if (at == null) { this.from = Math.floor(Date.now() / 1000) - 15; this.until = this.from + 60; this.clip(); }
    else if (at >= 10) { this.video.currentTime -= 10; this.video.play().catch(() => {}); this.word.replaceChildren(); }
    else { this.from -= 10; this.clip(at); }
  }
  async disarm() {
    this.off_.disabled = true; this.off_.textContent = "Disarming";
    const is = () => this.hass.states[E.mode]?.state === (E.mode_disarmed ?? "disarmed");
    try { await this.hass.callService(...E.disarm.action.split("."), E.disarm.data ?? {}); } catch {}
    for (let i = 0; i < 20 && !is(); i++) await sleep(250);
    const ok = is();
    this.off_.textContent = ok ? "Disarmed" : "Not disarmed, try again"; this.off_.disabled = ok;
  }
  begins(mode) { this.stop(); this.mode = mode; this.begin = 0; this.load.hidden = false; this.word.replaceChildren(); this.marks(); this.wake(); return this.run; }
  async source() { const ms = new MediaSource(), url = URL.createObjectURL(ms); this.video.src = url; await new Promise((r) => ms.addEventListener("sourceopen", r, { once: true })); URL.revokeObjectURL(url); return ms; }
  /* one append after the other */
  feed(sb, data) { return new Promise((ok, no) => { sb.addEventListener("updateend", ok, { once: true }); sb.addEventListener("error", () => no(new Error("This phone cannot play it.")), { once: true }); sb.appendBuffer(data); }); }

  async clip(at = 0) {
    const n = this.begins("clip"), v = this.video, cut = (this.cut = new AbortController()), stop = () => n !== this.run;
    this.got = 0;
    let sb = null, have = 0, started = false, dry = 0; // have = pieces already in the player; the last one may have been unfinished and is replaced
    try {
      const ms = await this.source();
      while (!stop()) {
        const r = await this.hass.fetchWithAuth(`${API}/clip/${this.cam}?from=${this.from}&to=${this.until}&stream=${this.hd ? "main" : "sub"}`, { signal: cut.signal });
        if (r.status === 204 || (r.status === 503 && Date.now() / 1000 - this.t < 40)) { if (++dry > 15) throw new Error("Not recorded yet."); await sleep(700); continue; }
        if (!r.ok) throw new Error(r.status === 503 ? "The recorder does not answer." : `Error ${r.status}`);
        this.done("bytes");
        const end = +r.headers.get("X-To"); let i = 0, head = [];
        for await (const [type, box] of boxes(r.body.getReader())) {
          if (stop()) return;
          if (type === "ftyp") head = [box];
          else if (type === "moov") { head.push(box); if (!sb) { sb = ms.addSourceBuffer(codecs(box)); await this.feed(sb, join(head)); } head = []; }
          else if (type === "moof") head = [box];
          else if (type === "mdat" && head.length) {
            if (++i < have || !sb) continue;
            await this.feed(sb, join([...head, box])); head = []; have = i;
            if (stop()) return;
            const b = v.buffered;
            if (b.length && !started) { started = true; this.begin = b.start(0); v.currentTime = this.begin + Math.max(0, at); v.play().catch(() => {}); }
            if (b.length) this.bar.max = b.end(b.length - 1) - this.begin;
          }
        }
        if (!sb) throw new Error("No recording of this moment.");
        const ahead = () => v.buffered.end(v.buffered.length - 1) - v.currentTime, got = v.buffered.end(v.buffered.length - 1) - this.begin;
        dry = got > this.got ? 0 : dry + 1; this.got = got;
        if ((end >= this.until && (got >= this.until - this.from - 3 || Date.now() / 1000 - this.until > 30)) || dry > 5) break;
        do await sleep(1000); while (!stop() && ahead() > 4); // the visit is still going on: get the rest shortly before it is needed
      }
      if (!stop() && ms.readyState === "open") ms.endOfStream();
    } catch (e) { if (!stop() && e.name !== "AbortError") this.failed(e, () => this.clip(at)); }
  }
  failed(e, again) { this.say(e.message, this.button("Try again", again), this.mode === "live" ? this.button("Recording", () => this.clip()) : this.button("Live", () => this.live())); }

  /* Live. The pictures of our detection come at once (it has every camera open), 5 a second, without sound. The smooth video with sound, through go2rtc, needs 2 to 8 s to start and then takes over; if it does not come, the pictures go on. */
  async quick(n) {
    let after = 0, bad = 0;
    while (n === this.run && !this.stage.classList.contains("on")) {
      try {
        const r = await this.panel.get(`live/${this.cam}?after=${after}&fps=5`); after = r.headers.get("X-Number");
        const p = await createImageBitmap(await r.blob());
        if (n !== this.run || this.stage.classList.contains("on")) return;
        this.paint(p, p.width, p.height); this.quickly = Date.now(); bad = 0;
        if (this.took.live == null) this.done("live");
        if (!this.load.hidden) { this.load.hidden = true; this.word.replaceChildren(); this.wake(); }
      } catch { if (++bad > 3 && this.slow === n) return this.failed(new Error("The camera does not answer."), () => this.live()); await sleep(500); }
    }
  }
  async live() {
    const n = this.begins("live"), v = this.video, stop = () => n !== this.run;
    const none = () => { this.slow = n; if (Date.now() - (this.quickly ?? 0) > 3000) this.failed(new Error("The camera does not answer."), () => this.live()); };
    this.quick(n);
    if (!E.live) { this.slow = n; return; } // no smooth video in this home: the pictures of the detection stay
    try {
      const ms = await this.source(), { path } = await this.hass.callWS({ type: "auth/sign_path", path: E.live[this.hd ? "main" : "sub"].replaceAll("{cam}", this.cam) });
      if (stop()) return;
      const ws = (this.ws = new WebSocket(this.hass.hassUrl(path).replace(/^http/, "ws"))), list = []; let sb = null, busy = false;
      ws.binaryType = "arraybuffer";
      const late = setTimeout(() => { if (!stop() && !this.stage.classList.contains("on")) { ws.close(); none(); } }, 20000);
      const push = async () => {
        if (busy || !sb) return;
        busy = true;
        try {
          while (list.length && !stop()) {
            await this.feed(sb, join(list.splice(0)));
            const b = v.buffered; if (!b.length) continue;
            const end = b.end(b.length - 1);
            if (v.paused && !document.hidden) { v.currentTime = Math.max(b.start(b.length - 1), end - 0.5); v.play().catch(() => {}); }
            else if (end - v.currentTime > 4) v.currentTime = end - 1; // fell behind
            if (v.currentTime - b.start(0) > 40) await new Promise((r) => { sb.addEventListener("updateend", r, { once: true }); sb.remove(0, v.currentTime - 15); });
          }
        } catch { if (!stop()) { this.stage.classList.remove("on"); this.quick(n); ws.close(); } } // this phone cannot play it: stay with the pictures
        busy = false;
      };
      ws.onopen = () => ws.send(JSON.stringify({ type: "mse", value: ["avc1.640029", "avc1.64002A", "avc1.640033", "hvc1.1.6.L153.B0", "mp4a.40.2", "mp4a.40.5", "flac", "opus"].filter((c) => MediaSource.isTypeSupported(`video/mp4; codecs="${c}"`)).join() }));
      ws.onmessage = (m) => {
        if (stop()) return ws.close();
        if (typeof m.data !== "string") { list.push(new Uint8Array(m.data)); push(); return; }
        const d = JSON.parse(m.data);
        if (d.type === "mse") { sb = ms.addSourceBuffer(d.value); sb.mode = "segments"; push(); }
        else if (d.type === "error") { clearTimeout(late); none(); }
      };
      ws.onclose = () => { clearTimeout(late); if (!stop() && this.stage.classList.contains("on")) this.live(); };
    } catch { if (!stop()) none(); }
  }
}

const join = (l) => { if (l.length === 1) return l[0]; const o = new Uint8Array(l.reduce((n, x) => n + x.length, 0)); let p = 0; for (const x of l) { o.set(x, p); p += x.length; } return o; };
/* the top level boxes of an mp4 while it arrives: [name, bytes] */
async function* boxes(reader) {
  let parts = [], size = 0;
  try {
    for (;;) {
      while (size >= 8) {
        if (parts[0].length < 8) parts = [join(parts)];
        const h = parts[0], n = new DataView(h.buffer, h.byteOffset).getUint32(0);
        if (size < n || n < 8) break;
        const all = join(parts); parts = all.length > n ? [all.subarray(n)] : []; size -= n;
        yield [String.fromCharCode(...all.subarray(4, 8)), all.slice(0, n)];
      }
      const { done, value } = await reader.read();
      if (done) return;
      parts.push(value); size += value.length;
    }
  } finally { reader.cancel().catch(() => {}); }
}
const codecs = (moov) => {
  const s = Array.from(moov, (c) => String.fromCharCode(c)).join(""), a = s.indexOf("avcC"), hex = (x) => x.toString(16).padStart(2, "0");
  return `video/mp4; codecs="${a > 0 ? `avc1.${hex(moov[a + 5])}${hex(moov[a + 6])}${hex(moov[a + 7])}` : "hvc1.1.6.L153.B0"}${s.includes("mp4a") ? ", mp4a.40.2" : ""}"`;
};

class CctvDetectionPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this.tab = "live";
    this.run = 0; // a new number stops every loop of the old view
    this.urls = [];
    this.picked = new Set();
  }
  set hass(h) {
    this._hass = h;
    if (this.left) return; // the page of one visit was closed, Home Assistant is about to show another one
    this.look();
    this.one?.update();
    if ((this.one || location.pathname.startsWith("/camera-visit")) && !this.main) return; // opened by a phone message: the rest of the page waits until the visit is closed
    if (this.menu) this.menu.hass = h;
    if (!this.main) this.build();
    this.bars();
  }
  bars() { if (!this.main) return; this.charge(); this.always(); this.arming(); this.both(); this.phones(); }
  set route(r) { if (this._hass && !this.left) this.look(); }
  set narrow(n) { this._narrow = n; if (this.menu) this.menu.narrow = n; }
  connectedCallback() { this.left = false; if (this.main) this.show(this.tab); this._vis = () => { if (this.tab !== "live" || this.one || !this.main) return; if (document.hidden) this.run++; else this.show("live"); }; document.addEventListener("visibilitychange", this._vis); }
  disconnectedCallback() { this.run++; document.removeEventListener("visibilitychange", this._vis); this.free(); this.one?.close(); this.one = null; }
  free() { this.urls.forEach((u) => URL.revokeObjectURL(u)); this.urls = []; }

  /* The address says which visit is open: /camera-detection/visit/<id>. A tapped phone message opens /camera-detection/message/cctv-<id>: tell Home Assistant first
     (it then removes the message). "Back" on the phone closes the visit. */
  tapped(tag) {
    const phone = new URLSearchParams(location.search).get("phone") ?? "", data = { tag, ...(phone ? { phone } : {}) };
    (this._hass.user?.is_admin ? this._hass.callWS({ type: "fire_event", event_type: "cctv_message_tapped", event_data: data })
      : this._hass.fetchWithAuth(`${API}/messages/tapped`, { method: "POST", body: JSON.stringify(data) })).catch(() => {});
  }
  look() {
    const only = location.pathname.match(/^\/camera-visit\/cctv-([\w-]+)$/)?.[1]; // /camera-visit/cctv-<id>: this one visit and nothing else, for everybody who gets the messages
    if (only) {
      if (only === this.one?.id || this.over === only) return;
      this.guest = true; this.tapped(`cctv-${only}`); this.one?.close();
      this.one = Visit.fits(only) ? new Visit(this, only, true) : null; if (!this.one) this.shut();
      this.home().then(() => this.one?.update()).catch(() => {}); // for "Disarm" and the smooth live video
      return;
    }
    if (this.guest) return;
    const [, kind, tag] = location.pathname.match(/^\/camera-detection\/(message|visit)\/([\w-]+)$/) ?? [];
    const id = tag?.replace(/^cctv-/, "");
    if (kind === "message") {
      this.tapped(tag);
      history.replaceState(null, "", "/camera-detection");
      history.pushState(null, "", `/camera-detection/visit/${id}`);
    }
    if (id === this.one?.id) return;
    this.one?.close();
    this.one = id && Visit.fits(id) ? new Visit(this, id, kind === "message") : null;
    if (this.main && this.tab === "live") this.one ? this.run++ : this.show("live"); // the live tiles rest behind an open visit
    if (!this.one && !this.main && this._hass) { this.tab = id ? "visits" : this.tab; this.build(); this.bars(); }
  }
  open(id) { history.pushState(null, "", `/camera-detection/visit/${id}`); this.look(); }
  shut() { // the cross in the corner
    if (this.guest) {
      this.over = this.one?.id; this.one?.close(); this.one = null; this.guest = false; this.left = true;
      history.replaceState(null, "", this._hass.user?.is_admin ? "/camera-detection" : "/");
      window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: true } }));
      return;
    }
    history.replaceState(null, "", "/camera-detection");
    if (!this.main) this.tab = "visits";
    this.look();
  }

  build() {
    this.menu = document.createElement("ha-menu-button");
    this.menu.hass = this._hass; this.menu.narrow = this._narrow;
    this.tabs = Object.fromEntries([["live", "Live"], ["visits", "Visits"], ["faces", "Faces"], ["setup", "Settings"]].map(([k, t]) => [k, el("button", { textContent: t, role: "tab", onclick: () => this.show(k) })]));
    this.main = el("main");
    this.shadowRoot.append(el("style", { textContent: CSS }), el("header", {}, this.menu, el("h1", { textContent: "Camera detection" }), ...Object.values(this.tabs)), this.main);
    this.bar1 = el("div", { className: "charge" }); this.bar2 = el("div", { className: "charge" }); this.bar3 = el("div", { className: "charge" }); this.bar4 = el("div", { className: "charge" }); this.bar5 = el("div", { className: "charge" }); this.bar6 = el("div", { className: "charge" }); // in Settings
    this.show(this.tab);
  }
  async get(path) {
    const r = await this._hass.fetchWithAuth(`${API}/${path}`);
    if (!r.ok) throw new Error(r.status === 503 ? "The detection does not answer." : `Error ${r.status}`);
    return r;
  }
  /* the cameras of this house; asked once per page */
  home() {
    this.homed ??= this.get("house").then((r) => r.json()).then((d) => {
      if (!d.cameras.length) throw new Error("The detection has not told yet which cameras there are.");
      const was = CAMS.length; house(d); this.was = this.was3 = this.was4 = this.was5 = undefined; this.bars();
      try { localStorage.setItem("cctv-house", JSON.stringify(d)); } catch {}
      return was;
    }).catch((e) => { this.homed = null; if (!CAMS.length) throw e; });
    return CAMS.length ? Promise.resolve() : this.homed;
  }
  show(tab) {
    this.tab = tab; const n = ++this.run;
    this.free(); this.picked.clear();
    for (const [k, b] of Object.entries(this.tabs)) b.setAttribute("aria-selected", k === tab);
    this.main.replaceChildren();
    this.home().then(() => n === this.run && this[tab](n)).catch((e) => { if (n === this.run) this.main.append(el("p", { className: "bad", textContent: e.message })); });
  }

  /* ---------- who decides: our detection or Reolink's (failsafe.py) ---------- */
  charge() {
    const st = (id) => this._hass.states[id]?.state, want = st(E.wanted), who = st(E.in_charge), key = `${want} ${who}`;
    if (key === this.was) return;
    this.was = key; this.bar1.hidden = !E.wanted;
    const own = want === "on", b = (on, t) => el("button", { role: "radio", ariaChecked: String(own === on), textContent: t, onclick: async (e) => {
      if (own === on) return;
      e.target.disabled = true;
      try { await this._hass.callService("homeassistant", on ? "turn_on" : "turn_off", { entity_id: E.wanted }); } catch { this.was = null; this.charge(); this.say("This could not be switched.", null, true); }
    } });
    const text = !["on", "off"].includes(want) ? "Home Assistant does not know who decides at the moment." : !own ? `Reolink's detection decides for the alarm, and only Reolink's own messages come.${E.note ? ` ${E.note}` : ""}`
      : who === "own trigger" ? "Our detection decides on all cameras. If it fails, Reolink takes over by itself." : who === "Reolink" ? "Our detection is chosen but not in charge yet: it has to run for a minute without a break. Until then Reolink decides." : `In charge: ${who}. Reolink decides on the other cameras.`;
    this.bar1.replaceChildren(el("div", { className: "seg", role: "radiogroup", ariaLabel: "Which detection decides" }, b(true, "Our detection"), b(false, "Reolink")), el("span", { className: own && who !== "own trigger" ? "bad" : "", textContent: text }));
  }

  /* ---------- read the 4K stream all the time (switch.cctv_trigger_<camera>_4k, from the detection itself; it confirms every change) ---------- */
  always() {
    const cams = FACES, id = (c) => `switch.cctv_trigger_${c}_4k`, st = (c) => this._hass.states[id(c)]?.state, key = cams.map((c) => c + st(c)).join();
    if (key === this.was2) return;
    this.was2 = key; this.bar2.hidden = !cams.length;
    const known = cams.every((c) => ["on", "off"].includes(st(c))), on = cams.filter((c) => st(c) === "on");
    const b = (c) => el("button", { role: "switch", ariaChecked: String(st(c) === "on"), disabled: !["on", "off"].includes(st(c)), textContent: `${cap(c)}: ${st(c) === "on" ? "on" : "off"}`, onclick: async (e) => {
      e.target.disabled = true;
      try { await this._hass.callService("switch", st(c) === "on" ? "turn_off" : "turn_on", { entity_id: id(c) }); } catch { this.was2 = null; this.always(); this.say("This could not be switched.", null, true); }
    } });
    const text = !known ? "The detection does not answer." : on.length ? `${on.map(cap).join(" and ")}: detection and face search use the 4K picture all the time, so faces are searched at once. Costs about a quarter of a processor core per camera.`
      : "Detection uses the small picture. 4K is opened for the face search when a person is detected; its first picture comes 2 to 4 seconds later.";
    this.bar2.replaceChildren(el("span", { textContent: "4K all the time" }), el("div", { className: "seg on2" }, ...cams.map(b)), el("span", { textContent: text }));
  }

  /* ---------- Reolink's own notifications beside ours (switch.cctv_trigger_reolink_messages, from guardian.py) ---------- */
  both() {
    const id = "switch.cctv_trigger_reolink_messages", s = this._hass.states[id], st = s?.state, a = s?.attributes ?? {}, none = this.chosen()?.length === 0 || (E.messages ? this._hass.states[E.messages]?.state !== "on" : false), who = this._hass.states[E.in_charge]?.state, key = JSON.stringify([st, a.push_quiet, a.push_failed, none, who]);
    if (key === this.was4) return;
    this.was4 = key; this.bar4.hidden = !s;
    const on = st === "on", known = ["on", "off"].includes(st), b = (v, t) => el("button", { role: "radio", ariaChecked: String(known && on === v), disabled: !known || (!v && on && none), textContent: t, onclick: async (e) => {
      if (on === v) return;
      e.target.disabled = true;
      try { await this._hass.callService("switch", v ? "turn_on" : "turn_off", { entity_id: id }); } catch { this.was4 = null; this.both(); this.say("This could not be switched.", null, true); }
    } });
    const failed = a.push_failed ?? [], quiet = a.push_quiet ?? [], what = !VEHICLES.length ? "people" : VEHICLES.length === CAMS.length ? "people and vehicles" : `people (on ${VEHICLES.map(cap).join(" and ")} also vehicles)`;
    const text = !known ? "The detection does not answer. Reolink's notifications come." : failed.length ? `Could not be set on ${failed.map(cap).join(", ")} yet. It is tried again.`
      : on ? `Reolink's app notifies you as well, so you can compare the two.${!none ? "" : E.messages ? " Ours are switched off at the moment." : " Choose a phone for ours first, below."}`
      : none ? "Nobody is notified: Reolink's notifications are off, and so are ours."
      : `Reolink's notifications about ${what} are ${quiet.length === CAMS.length ? "off" : quiet.length ? `off on ${quiet.map(cap).join(", ")}` : who === "own trigger" ? "being turned off" : "still on: our detection is not in charge"}. If our detection or Home Assistant fails, they come back within about half a minute. This holds for every phone with the Reolink app.`;
    this.bar4.replaceChildren(el("span", { textContent: "Reolink's notifications" }), el("div", { className: "seg", role: "radiogroup", ariaLabel: "Reolink's notifications" }, b(true, "Ours and Reolink's"), b(false, "Only ours")), el("span", { className: failed.length || !known || (!on && none) ? "bad" : "", textContent: text }));
  }

  /* ---------- which phones get our messages, and how they lie there. Kept by the integration; a home that sends the messages by itself has two helpers for it ---------- */
  chosen() { const h = this._hass.states[OWN_PHONES]; return h ? h.state.split(",").map((x) => x.trim()).filter((x) => x.startsWith("mobile_app_")) : PHONES?.map((x) => x.replace(/^notify\./, "")); }
  phones() {
    const st = this._hass.states, now = this.chosen(), all = [...new Set([...Object.keys(this._hass.services?.notify ?? {}).filter((x) => x.startsWith("mobile_app_")), ...(now ?? [])])].sort();
    const group = st[OWN_GROUP] ? st[OWN_GROUP].state === "on" : GROUP, key = JSON.stringify([now, all, group]);
    if (key === this.was5) return;
    this.was5 = key; this.bar5.hidden = !now; this.bar6.hidden = group === undefined;
    const set = async (e, helper, own) => {
      e.target.disabled = true;
      try {
        if (st[helper[2].entity_id]) await this._hass.callService(...helper);
        else {
          const r = await this._hass.fetchWithAuth(`${API}/messages/settings`, { method: "POST", body: JSON.stringify(own) });
          if (!r.ok) throw new Error();
          if (own.phones) PHONES = own.phones; else GROUP = own.group;
        }
      } catch { this.say("This could not be saved.", null, true); this.was5 = null; }
      this.phones(); this.both();
    };
    const name = (x) => x.slice(11).split("_").map(cap).join(" "), yaml = (k) => FIXED.includes(k) && !st[OWN_PHONES];
    const b = (x) => { const on = now.includes(x), next = on ? now.filter((y) => y !== x) : [...now, x].sort();
      return el("button", { role: "switch", ariaChecked: String(on), disabled: yaml("phones"), textContent: `${name(x)}: ${on ? "on" : "off"}`, onclick: (e) => set(e, ["input_text", "set_value", { entity_id: OWN_PHONES, value: next.join(", ") }], { phones: next.map((y) => `notify.${y}`) }) }); };
    if (now) this.bar5.replaceChildren(el("span", { textContent: "Who gets our messages" }), el("div", { className: "seg on2" }, ...all.map(b)), el("span", { className: now.length ? "" : "bad",
      textContent: !all.length ? "Home Assistant's app has to be set up on a phone first." : `${now.length ? "" : "Nobody gets our messages at the moment. "}Every phone with Home Assistant's app is listed. What is swiped away on one phone stays on the others.${yaml("phones") ? " Set in the YAML configuration." : ""}` }));
    const g = (v, t) => el("button", { role: "radio", ariaChecked: String(group === v), disabled: yaml("group"), textContent: t, onclick: (e) => { if (group !== v) set(e, ["input_boolean", v ? "turn_on" : "turn_off", { entity_id: OWN_GROUP }], { group: v }); } });
    this.bar6.replaceChildren(el("span", { textContent: "Several visits" }), el("div", { className: "seg", role: "radiogroup", ariaLabel: "Several visits" }, g(false, "Separate messages"), g(true, "One stack")), el("span", { textContent:
      `${group ? "All visits lie in one stack, which Android keeps closed: its pictures show after a tap." : "Every visit is a message by itself, and Android opens the newest with its large picture. From the sixth waiting message on, Android stacks them by itself."} A visit goes on until a camera has seen nobody for a minute; it is always one message, which gets its picture and name later.` }));
  }

  /* ---------- what arming does with somebody who is already in view (E.at_once, where the house has such a switch) ---------- */
  arming() {
    const id = E.at_once, st = this._hass.states[id]?.state ?? "none";
    if (st === this.was3) return;
    this.was3 = st; this.bar3.hidden = !id;
    const on = st === "on", b = (v, t) => el("button", { role: "radio", ariaChecked: String(["on", "off"].includes(st) && on === v), disabled: !["on", "off"].includes(st), textContent: t, onclick: async (e) => {
      if (on === v) return;
      e.target.disabled = true;
      try { await this._hass.callService("homeassistant", v ? "turn_on" : "turn_off", { entity_id: id }); } catch { this.was3 = null; this.arming(); this.say("This could not be switched.", null, true); }
    } });
    const text = !["on", "off"].includes(st) ? "Home Assistant does not know this setting at the moment." : on ? "Somebody in view counts at once, also you yourself if you arm in front of a camera."
      : "Only somebody who appears after arming counts.";
    this.bar3.replaceChildren(el("span", { textContent: "Somebody in view when arming" }), el("div", { className: "seg", role: "radiogroup", ariaLabel: "Somebody in view when arming" }, b(true, "Alarm at once"), b(false, "Wait")), el("span", { textContent: text }));
  }

  /* ---------- Live ---------- */
  async live(n) {
    const status = el("div", { className: "status" }), grid = el("div", { className: "grid" }), past = el("div");
    this.main.append(status, grid, past);
    const tiles = {};
    let big = null;
    for (const cam of CAMS) {
      const cv = el("canvas"), info = el("i"), t = el("button", { className: `tile ${WIDE.has(cam) ? "wide" : ""}`, ariaLabel: `${cap(cam)}, enlarge` }, cv, el("span", { className: "tag" }, cap(cam), info));
      t.onclick = () => { big = big === cam ? null : cam; for (const c of CAMS) { tiles[c].t.classList.toggle("big", c === big); tiles[c].t.hidden = big !== null && c !== big; } };
      tiles[cam] = { t, cv, info };
      grid.append(t);
      this.watch(n, cam, tiles[cam], () => (big === cam ? 5 : big ? 0 : 2));
    }
    const say = () => {
      const s = (id) => this._hass.states[id]?.state;
      const m = s(E.mode)?.replaceAll("_", " ") ?? "unknown";
      const who = s(E.in_charge), own = who === "own trigger";
      status.replaceChildren(
        E.mode ? el("span", { textContent: `Mode: ${m}` }) : "", !E.in_charge ? "" : el("span", { className: own ? "" : "bad", textContent: own ? "Our detection decides" : who === "Reolink" ? "Reolink decides" : `In charge: ${who ?? "unknown"}` }), this.load ?? "");
    };
    say();
    (async () => { while (n === this.run) { await sleep(3000); if (n === this.run) say(); } })();
    const d = await (await this.get("ask/day")).json();
    if (n !== this.run) return;
    if (!d.t) { past.append(el("p", { textContent: "No numbers of the last 24 hours yet." })); return; }
    const last = (a) => a.filter((x) => x != null).at(-1);
    this.load = el("span", { textContent: `Uses ${last(d.cpu)?.toFixed(2) ?? "?"} of a processor core; NPU ${last(d.npu) ?? "?"} % busy` });
    say();
    past.append(this.history(d));
  }
  async watch(n, cam, { cv, info }, fps) {
    let after = 0, fail = 0;
    while (n === this.run) {
      const f = fps();
      if (!f) { await sleep(300); continue; }
      const t0 = performance.now();
      try {
        const r = await this._hass.fetchWithAuth(`${API}/live/${cam}?after=${after}&fps=${f}`);
        if (!r.ok) throw 0;
        after = r.headers.get("X-Number");
        const look = JSON.parse(r.headers.get("X-Look")), img = await createImageBitmap(await r.blob());
        if (n !== this.run) return;
        fail = 0;
        this.draw(cv, img, look);
        info.textContent = look.fired ? "somebody or something counts" : look.awake ? "something moves, looking" : "nothing moves";
      } catch {
        info.textContent = ++fail > 1 ? "no picture" : "waiting for a picture";
        await sleep(1000);
      }
      await sleep(Math.max(0, 1000 / f - 40 - (performance.now() - t0)));
    }
  }
  draw(cv, img, look) {
    const w = (cv.width = img.width), h = (cv.height = img.height), g = cv.getContext("2d");
    g.drawImage(img, 0, 0); img.close();
    g.lineWidth = Math.max(2, w / 450); g.font = `600 ${Math.round(w / 62)}px Roboto,sans-serif`; g.textBaseline = "top";
    for (const [label, score, x0, y0, x1, y1] of look.boxes) {
      const person = label === "person", car = ["car", "truck", "bus", "motorcycle"].includes(label);
      const sure = score >= (person ? 0.6 : 0.4);
      g.globalAlpha = sure ? 1 : 0.55; g.strokeStyle = g.fillStyle = person ? "#FFB300" : car ? "#40A9FF" : "#C9C9C9";
      g.setLineDash(sure ? [] : [g.lineWidth * 3, g.lineWidth * 2]);
      g.strokeRect(x0 * w, y0 * h, (x1 - x0) * w, (y1 - y0) * h);
      const t = `${label} ${Math.round(score * 100)}`, tw = g.measureText(t).width + 10, th = w / 45, ty = y0 * h > th ? y0 * h - th : y0 * h;
      g.fillRect(x0 * w, ty, tw, th); g.fillStyle = "#111"; g.fillText(t, x0 * w + 5, ty + th * 0.18);
    }
    g.globalAlpha = 1; g.setLineDash([]);
  }
  history(d) {
    const NS = "http://www.w3.org/2000/svg", N = d.t.length;
    const svg = (cls, kids) => { const s = document.createElementNS(NS, "svg"); s.setAttribute("viewBox", `0 0 ${N} 20`); s.setAttribute("preserveAspectRatio", "none"); if (cls) s.setAttribute("class", cls); s.append(...kids); return s; };
    const bar = (i, y, h, fill, title) => { const r = document.createElementNS(NS, "rect"); for (const [k, v] of Object.entries({ x: i, y, width: 1.02, height: h, fill })) r.setAttribute(k, v); const t = document.createElementNS(NS, "title"); t.textContent = title; r.append(t); return r; };
    const box = el("div", { className: "strip" });
    const gaps = [];
    for (const c of CAMS) {
      const kids = d.t.map((t, i) => {
        const seen = d.cams[c].seen[i], a = d.cams[c].awake[i];
        if (seen < 0.9) { gaps.push(c); return bar(i, 0, 20, "var(--error-color)", `${clock(t, false)}  ${Math.round(seen * 100)} % of the pictures`); }
        return bar(i, 0, 20, `color-mix(in srgb, var(--primary-color) ${Math.round(8 + 92 * Math.min(1, a * 1.6))}%, var(--secondary-background-color))`, `${clock(t, false)}  something moved ${Math.round(a * 100)} % of the time`);
      });
      box.append(el("span", { textContent: cap(c) }), svg("", kids));
    }
    const max = Math.max(30, ...d.npu.filter((x) => x != null));
    box.append(el("span", { textContent: "NPU" }), svg("", d.t.map((t, i) => { const v = d.npu[i] ?? 0; return bar(i, 20 - (v / max) * 20, (v / max) * 20, "var(--secondary-text-color)", `${clock(t, false)}  NPU ${d.npu[i] ?? "?"} %, processor ${d.cpu[i] ?? "?"} core`); })));
    const hours = el("div", { style: "display:flex;justify-content:space-between;font-size:12px;color:var(--secondary-text-color)" });
    for (let i = 0; i <= 4; i++) hours.append(el("span", { textContent: i === 4 ? "now" : clock(d.t[0] + i * 21600, false) }));
    box.append(el("span"), hours);
    const sw = (c, t) => el("span", {}, el("i", { style: `background:${c}` }), t);
    return el("div", {}, el("h2", { textContent: "Last 24 hours", style: "margin-top:28px" }),
      el("p", { textContent: gaps.length ? `Some pictures were missing on ${[...new Set(gaps)].map(cap).join(", ")} (red).` : "Every camera was watched the whole time." }),
      el("div", { className: "card" }, box, el("div", { className: "key" }, sw("color-mix(in srgb,var(--primary-color) 12%,var(--secondary-background-color))", "nothing moved"), sw("var(--primary-color)", "much movement"), sw("var(--error-color)", "pictures missing"))));
  }

  /* ---------- Settings: who decides, 4K, arming, and the painted area of each camera ---------- */
  async setup(n) {
    const body = el("div");
    this.main.append(el("h2", { textContent: "Alarm and detection" }), this.bar1, this.bar3, this.bar2, el("h2", { textContent: "Phone messages" }), this.bar5, this.bar6, this.bar4, el("h2", { textContent: "Where people and vehicles count" }),
      el("p", { textContent: "Red is ignored: movement there does not wake the detection, and a person counts only with their feet and a quarter of the body outside the red. Our detection and the Reolink camera use the same area." }), body);
    await this.area(n, body, (this.cam ??= CAMS[0]));
  }
  /* the same two questions as in_area and area_share in trigger/core.py */
  static counts(A, grid, kind, [x1, y1, x2, y2]) {
    const { cols: C, rows: R } = A, on = (r, c) => grid[r * C + c] === 1, lim = (v, m) => Math.min(m - 1, Math.max(0, Math.trunc(v)));
    if (!on(lim(Math.min(y2, 0.999) * R, R), lim(((x1 + x2) / 2) * C, C))) return false;
    const r0 = Math.trunc(y1 * R), c0 = Math.trunc(x1 * C), r1 = Math.min(R, Math.max(r0 + 1, Math.ceil(y2 * R))), c1 = Math.min(C, Math.max(c0 + 1, Math.ceil(x2 * C)));
    let yes = 0, all = 0;
    for (let r = r0; r < r1; r++) for (let c = c0; c < c1; c++) { all++; yes += on(r, c); }
    return yes / Math.max(1, all) >= (kind === "person" ? 0.25 : 0.5);
  }
  async area(n, body, cam) {
    this.cam = cam; const turn = (this.areaTurn = (this.areaTurn ?? 0) + 1), here = () => n === this.run && turn === this.areaTurn;
    const drafts = (this.drafts ??= {}); // painted but not saved, per camera, also after a look at another tab
    const chips = el("div", { className: "subs", role: "tablist" }), rest = el("div");
    const heads = () => chips.replaceChildren(...CAMS.map((c) => el("button", { role: "tab", ariaSelected: String(c === cam), textContent: cap(c) + (drafts[c] ? " (not saved)" : ""), onclick: () => { if (c !== cam) this.area(n, body, c).catch((e) => here() || body.append(el("p", { className: "bad", textContent: e.message }))); } })));
    heads(); body.replaceChildren(chips, rest);
    let A;
    try { A = await (await this.get(`area/${cam}`)).json(); } catch (e) { if (here()) rest.append(el("p", { className: "bad", textContent: e.message })); return; }
    if (!here()) return;
    const { cols: C, rows: R } = A, cells = (t) => Uint8Array.from(t, Number), text = (g) => g.join("");
    let used = cells(A.grid), grid = drafts[cam] ? drafts[cam].slice() : used.slice(), seen = null, mode = 0, size = 7, back = [], stroke = null;
    const pic = el("canvas", { width: WIDE.has(cam) ? 1536 : 1280, height: WIDE.has(cam) ? 576 : 731 }), top = el("canvas", { ariaLabel: "Paint on the picture" });
    const small = el("canvas", { width: C, height: R }), sg = small.getContext("2d"), mask = sg.createImageData(C, R);
    const people = el("input", { type: "checkbox", checked: true, onchange: () => draw() });
    const draw = () => {
      const W = (top.width = pic.width), H = (top.height = pic.height), g = top.getContext("2d");
      for (let i = 0; i < grid.length; i++) mask.data.set(grid[i] ? [0, 0, 0, 0] : [229, 57, 53, 135], i * 4);
      sg.putImageData(mask, 0, 0); g.imageSmoothingEnabled = false; g.drawImage(small, 0, 0, W, H);
      if (people.checked && seen) for (const v of seen) {
        if (!v.now) continue; // one dot per visit: the feet where it counted, blue = still counts, white with a red ring = no longer
        const [x1, , x2, y2] = v.at, x = ((x1 + x2) / 2) * W, y = Math.min(y2, 0.99) * H, q = W / 260;
        g.beginPath(); g.arc(x, y, q, 0, 7); g.fillStyle = v.then ? "#40A9FF" : "#fff"; g.fill(); g.lineWidth = q / 1.6; g.strokeStyle = v.then ? "#0008" : "#E53935"; g.stroke();
      }
    };
    const changed = () => { for (let i = 0; i < grid.length; i++) if (grid[i] !== used[i]) return true; return false; };
    const word = el("p", { role: "status" }), lost = el("div", { className: "visits" }), hold = el("p", { className: "note" }), old = el("div", { className: "old" });
    const say = () => {
      const d = changed(); save.disabled = !d; drop.disabled = !d; undo.disabled = !back.length;
      if (d) drafts[cam] = grid.slice(); else delete drafts[cam];
      heads(); lost.replaceChildren();
      for (const v of seen ?? []) { v.at = v.boxes.find((b) => CctvDetectionPanel.counts(A, grid, v.kind, b)); v.then = !!v.at; v.at ??= v.boxes.find((b) => CctvDetectionPanel.counts(A, used, v.kind, b)) ?? v.boxes[0]; }
      draw();
      if (!seen) { word.textContent = ""; return; }
      const all = seen.filter((v) => v.now), gone = all.filter((v) => !v.then), from = all.length ? new Date(all.at(-1).t * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "long" }) : "";
      let more = 0; for (let i = 0; i < grid.length; i++) more += grid[i] > used[i];
      word.className = gone.length ? "bad" : "";
      word.textContent = !d ? (all.length ? `${all.length} visits counted here since ${from}. The dots show where.` : "Nobody was seen here yet since the detection started its list.")
        : (all.length ? (gone.length ? `${gone.length} of the ${all.length} visits here since ${from} would no longer count${gone.some((v) => v.id) ? ". Those with a picture:" : "."}` : `All ${all.length} visits here since ${from} would still count.`) : "No visits here to compare with.") + (more ? ` ${(more / grid.length * 100).toFixed(1)} % of the picture is newly watched; what would have been seen there is not known.` : "");
      if (d) lost.append(...gone.filter((v) => v.id).slice(0, 12).map((v) => (v.card ??= el("div", { className: "card visit" }, this.picture(`ask/picture?visit=${encodeURIComponent(v.id)}`), el("div", {}, el("b", { textContent: cap(v.kind) }), el("span", { textContent: `${dayName(v.t)} ${clock(v.t)}` }))))));
    };
    /* painting: a square brush along the way of the finger or the mouse */
    const at = (e) => { const b = top.getBoundingClientRect(); return [((e.clientX - b.left) / b.width) * C, ((e.clientY - b.top) / b.height) * R]; };
    const dab = (x, y) => { const h = size / 2; for (let r = Math.max(0, Math.round(y - h)); r < Math.min(R, Math.max(Math.round(y - h) + 1, Math.round(y + h))); r++) for (let c = Math.max(0, Math.round(x - h)); c < Math.min(C, Math.max(Math.round(x - h) + 1, Math.round(x + h))); c++) grid[r * C + c] = mode; };
    top.onpointerdown = (e) => { if (e.button) return; e.preventDefault(); try { top.setPointerCapture(e.pointerId); } catch {} back.push(grid.slice()); if (back.length > 60) back.shift(); stroke = at(e); dab(...stroke); draw(); };
    top.onpointermove = (e) => { if (!stroke) return; for (const m of e.getCoalescedEvents?.() ?? [e]) { const p = at(m), k = Math.max(1, Math.ceil(Math.hypot(p[0] - stroke[0], p[1] - stroke[1]))); for (let i = 1; i <= k; i++) dab(stroke[0] + ((p[0] - stroke[0]) * i) / k, stroke[1] + ((p[1] - stroke[1]) * i) / k); stroke = p; } draw(); };
    top.onpointerup = top.onpointercancel = () => { if (stroke) { stroke = null; say(); } };
    const kinds = el("div", { className: "seg", role: "radiogroup", ariaLabel: "Brush" }), pick = () => kinds.replaceChildren(...[[0, "Ignore"], [1, "Watch"]].map(([m, t]) => el("button", { role: "radio", ariaChecked: String(mode === m), textContent: t, onclick: () => { mode = m; pick(); } }))); pick();
    const brush = el("input", { type: "range", min: 1, max: 25, step: 2, value: size, ariaLabel: "Brush size", oninput: () => { size = +brush.value; } });
    const undo = el("button", { textContent: "Undo", onclick: () => { grid = back.pop(); say(); } }), drop = el("button", { textContent: "Discard changes", onclick: () => { back.push(grid.slice()); grid = used.slice(); say(); } });
    const wrong = (t) => { hold.className = t ? "bad" : "note"; hold.replaceChildren(t ? `Reolink camera: ${t} ` : "The Reolink camera holds the same area.", t ? el("button", { className: "more", textContent: "Send it to the camera", onclick: () => send(text(used)) }) : ""); };
    const send = async (g) => {
      save.disabled = true; save.textContent = "Saving…"; hold.className = "note"; hold.textContent = "Writing the area to the Reolink camera and reading it back…";
      try {
        const r = await this._hass.fetchWithAuth(`${API}/area/${cam}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ grid: g }) }), d = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(d.error ?? "This could not be saved.");
        const before = text(grid); used = cells(g); A.versions = d.versions; if (before === g || !changed()) back = [];
        for (const v of seen ?? []) v.now = v.boxes.some((b) => CctvDetectionPanel.counts(A, used, v.kind, b));
        if (before === g) delete drafts[cam]; else drafts[cam] = grid.slice();
        if (n !== this.run) return this.say(`${cap(cam)} is saved.${d.ours ? "" : " Our detection has not confirmed it yet."}${d.wrong ? ` Reolink camera: ${d.wrong}` : ""}`, null, !d.ours || !!d.wrong);
        if (here()) { wrong(d.wrong); versions(); say(); }
        this.say(!d.ours ? "Saved, but our detection has not confirmed it. It takes it over as soon as it answers again." : d.wrong ? "Our detection uses the new area, the Reolink camera does not yet." : "Saved. Our detection and the Reolink camera use it now.", null, !d.ours || !!d.wrong);
      } catch (e) { hold.textContent = ""; this.say(e.message, null, true); }
      save.textContent = "Save"; if (here()) say();
    };
    const save = el("button", { className: "main", textContent: "Save", onclick: () => send(text(grid)) });
    const versions = () => {
      const part = (g) => { let z = 0; for (const ch of g) z += ch === "0"; return Math.round((z / g.length) * 100); };
      old.replaceChildren(...A.versions.slice(0, 20).map((v, i) => el("div", { className: "card" }, el("span", { textContent: `${v.t ? `${new Date(v.t * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" })} ${clock(v.t, false)}${v.by ? `, ${v.by}` : ""}` : "Before the first change here"}, ${part(v.grid)} % ignored` }),
        i ? el("button", { className: "more", textContent: "Show this one", onclick: () => { back.push(grid.slice()); grid = cells(v.grid); say(); top.scrollIntoView({ block: "center" }); this.say("Shown on the picture. Press Save to use it."); } }) : el("b", { textContent: "In use" }))));
      if (!A.versions.length) old.append(el("p", { textContent: "No changes yet. Every saved version stays here, so you can go back." }));
    };
    const photo = async () => {
      again.disabled = true;
      try { const p = await createImageBitmap(await (await this.get(`live/${cam}?after=0&fps=1`)).blob()); if (here()) { pic.width = p.width; pic.height = p.height; pic.getContext("2d").drawImage(p, 0, 0); draw(); } }
      catch { if (here()) this.say("The camera sends no picture at the moment.", null, true); }
      again.disabled = false;
    };
    const again = el("button", { textContent: "New picture", onclick: photo });
    rest.append(el("div", { className: "paint" }, pic, top),
      el("div", { className: "tools" }, kinds, el("label", {}, "Brush", brush), el("label", {}, people, "Show visits"), el("div", { className: "row" }, undo, again, drop, save)),
      word, lost, hold, el("h2", { textContent: "Earlier versions" }), old);
    versions(); say(); photo();
    hold.textContent = "Checking the area in the Reolink camera…";
    this.get(`area/${cam}?what=camera`).then((r) => r.json()).then((d) => { if (here() && save.textContent === "Save") wrong(d.wrong); }).catch(() => { if (here()) hold.textContent = ""; });
    try {
      const s = await (await this.get(`area/${cam}?what=seen`)).json();
      if (!here()) return;
      for (const v of s) v.now = v.boxes.some((b) => CctvDetectionPanel.counts(A, used, v.kind, b));
      seen = s; if (!stroke) say();
    } catch { if (here()) word.textContent = "The list of visits is not available, so a change cannot be compared with them."; }
  }

  /* ---------- Visits ---------- */
  picture(path) {
    const img = el("img", { alt: "", loading: "lazy" }), n = this.run;
    const io = new IntersectionObserver(async (x) => {
      if (!x.some((e) => e.isIntersecting)) return;
      io.disconnect();
      try { const u = URL.createObjectURL(await (await this.get(path)).blob()); if (n === this.run) { this.urls.push(u); img.src = u; } else URL.revokeObjectURL(u); } catch { img.alt = "no picture any more"; }
    }, { rootMargin: "300px" });
    io.observe(img);
    return img;
  }
  async visits(n) {
    const v = await (await this.get("ask/visits")).json();
    if (n !== this.run) return;
    if (!v.length) { this.main.append(el("p", { textContent: "Nobody came in the last three days." })); return; }
    let day = null, list;
    for (const e of v) {
      if (dayName(e.t) !== day) { day = dayName(e.t); list = el("div", { className: "visits" }); this.main.append(el("h2", { textContent: day }), list); }
      const known = e.who && !["unknown", "no face seen"].includes(e.who), p = e.phone?.phone;
      const open = () => this.open(e.id);
      list.append(el("div", { className: "card visit", role: "button", tabIndex: 0, title: "Play the recording", onclick: open, onkeydown: (k) => { if (k.key === "Enter") open(); } }, this.picture(`ask/picture?visit=${encodeURIComponent(e.id)}`), el("div", {},
        el("b", { textContent: `${known ? e.who : cap(e.kind)} · ${cap(e.cam)}` }),
        el("span", { textContent: `${clock(e.t)}${e.late_ms ? `, recognised in ${(e.late_ms / 1000).toFixed(1)} s` : ""}${e.who === "no face seen" ? ", no face visible" : e.who === "unknown" ? ", face not known" : ""}` }),
        e.message ? el("span", { textContent: p ? `On your phone ${Math.max(0, p[0] - e.t).toFixed(1)} s after it happened${p[1] ? `, picture after ${(p[1] - e.t).toFixed(1)} s` : ""}` : e.phone ? "Your phone did not confirm a message" : "" }) : null)));
    }
  }

  /* ---------- Faces: review, people, filtered out, settings ---------- */
  async faces(n) {
    this.sub ??= "review"; this.who ??= "";
    const nav = el("div", { className: "subs", role: "tablist" }), body = el("div");
    this.main.append(nav, body);
    const names = { review: "To review", people: "People", filtered: "Filtered out", settings: "Settings" };
    const st = (this.st = { names: [], counts: {}, settings: {} });
    const heads = () => nav.replaceChildren(...Object.entries(names).map(([k, t]) => el("button", { role: "tab", ariaSelected: String(k === this.sub), onclick: () => open(k) }, t, st.counts[k] != null ? el("i", { textContent: st.counts[k].toLocaleString("en-GB") }) : null)));
    const load = async (view, more = "") => { const d = await (await this.get(`faces?view=${view}${more}`)).json(); Object.assign(st, { names: d.names, counts: d.counts, settings: d.settings }); if (n === this.run) heads(); return d; };
    let turn = 0;
    const open = async (k, person) => {
      this.sub = k; const mine = ++turn; this.picked.clear(); body.replaceChildren(); heads();
      const go = (f) => { if (n === this.run && mine === turn) f(); };
      try {
        if (k === "review" && this.by !== "visit") { const d = await load("groups"); go(() => this.groups(body, d, open)); }
        else if (k === "review") { const d = await load("review"); go(() => this.review(body, d, open)); }
        else if (k === "people" && person) { const d = await load("person", `&name=${encodeURIComponent(person)}`); go(() => this.person(body, person, d.items, open)); }
        else if (k === "people") { const d = await load("people"); go(() => this.people(body, d.people, open)); }
        else if (k === "filtered") { const d = await load("filtered"); go(() => this.filtered(body, d.items, open)); }
        else { await load("people"); go(() => this.settings(body, load)); }
      } catch (e) { go(() => body.append(el("p", { className: "bad", textContent: e.message }))); }
    };
    this.recount = () => load("counts").catch(() => {});
    heads();
    await open(this.sub);
  }
  async change(what) {
    const r = await this._hass.fetchWithAuth(`${API}/faces`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(what) });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error ?? "This could not be saved.");
    this.recount();
  }
  say(text, undo, bad) {
    this.toast?.remove();
    const t = (this.toast = el("div", { className: `toast ${bad ? "bad" : ""}`, role: "status" }, el("span", { textContent: text }), undo ? el("button", { textContent: "Undo", onclick: async () => { t.remove(); await undo(); } }) : null));
    this.shadowRoot.append(t);
    clearTimeout(this.toastEnd); this.toastEnd = setTimeout(() => t.remove(), undo ? 15000 : 7000);
  }
  when(f) { return f.t > 1e9 ? `${f.cam ? cap(f.cam) + ", " : ""}${new Date(f.t * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "short" })} ${clock(f.t, false)}` : "Added by hand"; }

  /* a card's picture, with its quality and a button for the whole camera picture */
  thumb(f, extra) {
    return el("div", { className: "thumb" }, this.picture(`face/${f.id}`),
      el("span", { className: "tag", textContent: f.q != null ? `Quality ${Math.round(f.q)}` : "", hidden: f.q == null }),
      f.scene ? el("button", { className: "zoom", ariaLabel: "The whole picture", title: "The whole picture", onclick: (e) => { e.stopPropagation(); this.scene(f); } }, el("ha-icon", { icon: "mdi:magnify-plus-outline" })) : null, extra ?? null);
  }
  async scene(f) {
    const img = el("canvas"), box = el("div", { className: "full", role: "dialog", ariaLabel: "The whole picture", tabIndex: -1 }, img, el("span", { textContent: this.when(f) }), el("button", { textContent: "Close" }));
    const close = () => box.remove();
    box.onclick = close; box.onkeydown = (e) => { if (e.key === "Escape") close(); };
    this.shadowRoot.append(box); box.focus();
    try {
      const p = await createImageBitmap(await (await this.get(`scene/${f.id}`)).blob()), g = img.getContext("2d");
      img.width = p.width; img.height = p.height; g.drawImage(p, 0, 0);
      if (f.box) { const b = f.box.split(",").map(Number), m = 8; g.strokeStyle = "#FFB300"; g.lineWidth = 3; g.strokeRect(b[0] * p.width - m, b[1] * p.height - m, (b[2] - b[0]) * p.width + 2 * m, (b[3] - b[1]) * p.height + 2 * m); }
    } catch { box.firstChild.replaceWith(el("p", { textContent: "This picture is not kept any more." })); }
  }

  /* type to filter, pick with the arrows or a tap, or type a new name */
  combo(value, done) {
    const inp = el("input", { value: value ?? "", placeholder: "Who is it?", ariaLabel: "Name", autocomplete: "off", maxLength: 30 }), list = el("div", { className: "opts", hidden: true, role: "listbox" }), box = el("div", { className: "combo" }, inp, list);
    let opts = [], at = -1;
    const draw = (all) => {
      const q = inp.value.trim().toLowerCase();
      opts = this.st.names.filter((x) => all || x.toLowerCase().includes(q));
      if (q && !this.st.names.some((x) => x.toLowerCase() === q)) opts.push(inp.value.trim());
      at = opts.findIndex((x) => x.toLowerCase() === q);
      list.replaceChildren(...opts.map((x, i) => el("div", { role: "option", className: i === at ? "on" : "", onmousedown: (e) => { e.preventDefault(); pick(x); } }, this.st.names.includes(x) ? x : `New: ${x}`)));
      list.hidden = !opts.length;
    };
    const mark = () => [...list.children].forEach((c, i) => { c.classList.toggle("on", i === at); if (i === at) c.scrollIntoView({ block: "nearest" }); });
    const pick = (x) => { inp.value = x; list.hidden = true; done?.(x); };
    inp.onfocus = () => { inp.select(); draw(true); };
    inp.oninput = () => draw(false);
    inp.onblur = () => { list.hidden = true; };
    inp.onkeydown = (e) => {
      e.stopPropagation();
      if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); if (list.hidden) draw(true); at = Math.max(0, Math.min(opts.length - 1, at + (e.key === "ArrowDown" ? 1 : -1))); mark(); }
      else if (e.key === "Enter") { e.preventDefault(); const x = !list.hidden && at >= 0 ? opts[at] : inp.value.trim(); if (x) pick(x); }
      else if (e.key === "Escape") list.hidden = true;
    };
    box.value = () => inp.value.trim(); box.input = inp;
    return box;
  }

  /* shows a long list bit by bit while scrolling */
  long(box, items, make, step = 60) {
    let i = 0; const end = el("div", { className: "end" });
    const more = () => { const part = items.slice(i, (i += step)).map(make); end.before(...part); if (i >= items.length) { io.disconnect(); end.remove(); } };
    const io = new IntersectionObserver((x) => { if (x.some((e) => e.isIntersecting)) more(); }, { rootMargin: "900px" });
    box.append(end); more(); if (i < items.length) io.observe(end);
  }

  /* by person, over all visits, or visit by visit */
  ways(open) {
    const b = (k, t) => el("button", { textContent: t, ariaPressed: String((this.by ?? "person") === k), onclick: () => { this.by = k; open("review"); } });
    return el("div", { className: "chips", role: "group", ariaLabel: "Sort" }, b("person", "By person"), b("visit", "By visit"));
  }
  groups(body, d, open) {
    const G = d.groups, grid = el("div", { className: "cards wide2" }), rest = d.faces - G.reduce((n, g) => n + g.faces.length, 0);
    body.append(this.ways(open), el("p", { textContent: "The same face over all visits is one card, whoever comes most often first. The small pictures are the ones least like the rest: if they are the same person, all are. Say once who it is, and every picture gets the name. Leave people you don't want to name." }), grid);
    if (!G.length) grid.append(el("p", { textContent: "Nobody was seen three times or more without a name." }));
    else this.long(grid, G, (g) => this.groupCard(g, body, open), 12);
    if (rest > 0) body.append(el("p", { className: "note", style: "margin-top:14px" }, `${rest.toLocaleString("en-GB")} ${rest === 1 ? "picture is" : "pictures are"} of people with fewer than three pictures: look at them by visit.`));
  }
  async nameGroup(g, name) {
    const ids = g.faces.map((f) => f.id);
    await this.change({ do: "name", ids, name });
    if (!this.st.names.some((x) => x.toLowerCase() === name.toLowerCase())) this.st.names.push(name);
    this.say(`Saved as ${name}, ${ids.length.toLocaleString("en-GB")} pictures`, async () => { await this.change({ do: "back", ids }); this.show("faces"); });
  }
  groupText(g) {
    const n = (x, a, b) => `${x.toLocaleString("en-GB")} ${x === 1 ? a : b}`, day = (t) => new Date(t * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
    return el("div", { className: "text" }, el("b", { textContent: g.who ? `Looks like ${g.who}, ${Math.round(g.like * 100)} %` : "Not recognised" }),
      el("span", { textContent: `${n(g.faces.length, "picture", "pictures")}, ${n(g.visits, "visit", "visits")}${g.days ? ` on ${n(g.days, "day", "days")}` : ""}` }), g.first ? el("span", { textContent: day(g.first) === day(g.last) ? day(g.first) : `${day(g.first)} to ${day(g.last)}` }) : null);
  }
  groupCard(g, body, open) {
    const best = g.faces.reduce((a, b) => ((b.q ?? 50) > (a.q ?? 50) ? b : a)), few = g.faces.filter((f) => f !== best).slice(0, 6);
    const save = async (name) => {
      if (!name) return who.input.focus();
      card.classList.add("leaving");
      try { await this.nameGroup(g, name); setTimeout(() => card.remove(), 180); } catch (e) { card.classList.remove("leaving"); this.say(e.message, null, true); }
    };
    const who = this.combo(g.who);
    const card = el("div", { className: "card face1 group" }, el("div", { className: "pair" }, this.thumb(best), el("div", { className: "rest" }, ...few.map((f) => this.thumb(f)))), this.groupText(g), who,
      el("div", { className: "row" }, el("button", { className: "main", textContent: g.faces.length > 1 ? `Save all ${g.faces.length.toLocaleString("en-GB")}` : "Save", onclick: () => save(who.value()) }), el("button", { textContent: "Look through", onclick: () => this.group(g, body, open) })));
    return card;
  }
  /* all pictures of one card, the least alike first, to take out who does not belong */
  group(g, body, open) {
    this.picked.clear(); body.replaceChildren();
    const who = this.combo(g.who), save = el("button", { className: "main", textContent: `Save all ${g.faces.length.toLocaleString("en-GB")}`, onclick: async () => {
      if (!who.value()) return who.input.focus();
      save.disabled = true;
      try { await this.nameGroup(g, who.value()); open("review"); } catch (e) { save.disabled = false; this.say(e.message, null, true); }
    } });
    save.style.flex = "0 0 auto";
    body.append(el("div", { className: "row head" }, el("button", { textContent: "‹ Back", onclick: () => open("review") }), this.groupText(g), who, save),
      el("p", { textContent: "The least alike come first. Select who does not belong here and take them out; they stay under “By visit”. Then save the rest." }));
    this.picking(body, g.faces, [["Take out", (ids) => { g.faces = g.faces.filter((f) => !ids.has(f.id)); g.visits = new Set(g.faces.map((f) => f.visit)).size; }], ["Not a face", "junk"], ["Delete", "delete"]],
      (ids) => { g.faces = g.faces.filter((f) => !ids.has(f.id)); g.faces.length ? this.group(g, body, open) : open("review"); }, (f) => `${Math.round(f.near * 100)} % alike`);
  }

  review(body, d, open) {
    const all = d.cards, chips = el("div", { className: "chips", role: "group", ariaLabel: "Show" }), grid = el("div", { className: "cards" });
    const like = (c) => c[0].who ?? "";
    const count = {}; for (const c of all) count[like(c)] = (count[like(c)] ?? 0) + 1;
    if (this.who && !(this.who === "?" ? count[""] : count[this.who])) this.who = "";
    const draw = () => {
      const list = all.filter((c) => !c.gone && (!this.who || (this.who === "?" ? !c[0].who : c[0].who === this.who)));
      chips.replaceChildren(...[["", `Everybody ${all.filter((c) => !c.gone).length}`], ...Object.keys(count).filter(Boolean).sort().map((k) => [k, `Looks like ${k} ${all.filter((c) => !c.gone && c[0].who === k).length}`]), ["?", `Not recognised ${all.filter((c) => !c.gone && !c[0].who).length}`]].map(([k, t]) => el("button", { textContent: t, ariaPressed: String(this.who === k), onclick: () => { this.who = k; draw(); } })));
      grid.replaceChildren();
      if (!list.length) grid.append(el("p", { textContent: "Nothing to review." })); else this.long(grid, list, (c) => this.reviewCard(c));
    };
    body.append(this.ways(open), el("p", { textContent: "Say who it is on the clear pictures, most of all where the suggestion is wrong or missing. “Not a face” is only for things that are no face at all; look-alikes are then filtered out by themselves. Delete real faces that are too poor to use." }), chips, grid);
    draw();
  }
  reviewCard(c) {
    const f = c[0], ids = c.map((x) => x.id);
    const act = async (do_, name) => {
      const said = { name: `Saved as ${name}`, junk: "Marked as not a face", delete: "Deleted" }[do_] + (ids.length > 1 ? `, ${ids.length} pictures` : "");
      card.classList.add("leaving"); c.gone = true;
      try {
        await this.change({ do: do_, ids, name });
        setTimeout(() => card.remove(), 180);
        if (do_ === "name" && !this.st.names.some((x) => x.toLowerCase() === name.toLowerCase())) this.st.names.push(name);
        this.say(said, do_ === "delete" ? null : async () => { await this.change({ do: "back", ids }); c.gone = false; this.show("faces"); });
      } catch (e) { card.classList.remove("leaving"); c.gone = false; this.say(e.message, null, true); }
    };
    const who = this.combo(f.who, (x) => act("name", x)), rest = el("div", { className: "rest", hidden: true });
    const more = c.length > 1 ? el("button", { className: "more1", textContent: `+${c.length - 1}`, title: `${c.length - 1} more of this visit, handled together with this one`, ariaLabel: `Show ${c.length - 1} more pictures of this visit`, onclick: () => { rest.hidden = !rest.hidden; if (!rest.childElementCount) rest.append(...c.slice(1).map((x) => this.thumb(x))); } }) : null;
    const card = el("div", { className: "card face1", tabIndex: 0, onkeydown: (e) => { if (e.target !== card) return; if (e.key === "Enter") { const x = who.value(); x ? act("name", x) : who.input.focus(); } else if (e.key === "x") act("junk"); else if (e.key === "Delete") act("delete"); } },
      this.thumb(f, more), rest,
      el("div", { className: "text" }, el("b", { textContent: f.who ? `Looks like ${f.who}, ${Math.round(f.like * 100)} %` : "Not recognised" }), el("span", { textContent: this.when(f) }), f.like >= 0.8 ? el("span", { textContent: "Already recognised well: another one like this adds little." }) : null),
      who, el("div", { className: "row" }, el("button", { className: "main", textContent: "Save", onclick: () => { const x = who.value(); x ? act("name", x) : who.input.focus(); } }), el("button", { textContent: "Not a face", onclick: () => act("junk") }),
        el("button", { className: "icon", ariaLabel: "Delete", title: "Delete", onclick: () => act("delete") }, el("ha-icon", { icon: "mdi:delete-outline" }))));
    return card;
  }

  people(body, P, open) {
    body.append(el("p", { textContent: "Everybody the cameras know. Open a person to look through their pictures and take out wrong or poor ones." }));
    if (!P.length) body.append(el("p", { textContent: "Nobody yet." }));
    body.append(el("div", { className: "cards" }, ...P.map((p) => el("button", { className: "card who1", onclick: () => open("people", p.name) }, this.picture(`face/${p.best}`), el("b", { textContent: p.name }), el("span", { textContent: `${p.n} ${p.n === 1 ? "picture" : "pictures"}` })))));
  }
  person(body, name, items, open) {
    const all = () => items.map((f) => f.id), file = el("input", { type: "file", accept: "image/*", multiple: true, hidden: true });
    const rename = el("button", { textContent: "Rename", onclick: () => {
      const c = this.combo(name, async (x) => { try { await this.change({ do: "rename", from: name, to: x }); open("people", x); } catch (e) { this.say(e.message, null, true); } }); rename.replaceWith(c); c.input.focus(); } });
    const del = el("button", { textContent: `Delete ${name}`, onclick: () => {
      const yes = el("button", { className: "bad", textContent: `Yes, delete all ${items.length} pictures`, onclick: async () => { await this.change({ do: "delete", ids: all() }); this.say(`${name} is deleted`); open("people"); } }); del.replaceWith(yes); yes.focus(); } });
    file.onchange = async () => {
      let ok = 0, why = "";
      for (const f of file.files) {
        this.say(`Looking for the face in ${f.name}…`);
        try {
          const b = await createImageBitmap(f), r = Math.min(1, 1600 / Math.max(b.width, b.height)), cv = new OffscreenCanvas(Math.round(b.width * r), Math.round(b.height * r));
          cv.getContext("2d").drawImage(b, 0, 0, cv.width, cv.height);
          const a = await this._hass.fetchWithAuth(`${API}/add?name=${encodeURIComponent(name)}`, { method: "POST", body: await cv.convertToBlob({ type: "image/jpeg", quality: 0.92 }) });
          if (a.ok) ok++; else why = (await a.json()).error;
        } catch { why = "This picture cannot be read."; }
      }
      await open("people", name); this.say(`${ok} added.${why ? ` ${why}` : ""}`, null, !ok);
    };
    body.append(el("div", { className: "row head" }, el("button", { textContent: "‹ People", onclick: () => open("people") }), el("h2", { textContent: `${name}, ${items.length} ${items.length === 1 ? "picture" : "pictures"}` }), el("button", { textContent: "Add pictures", onclick: () => file.click() }), rename, del, file));
    this.picking(body, items, [["Back to review", "back"], ["Not a face", "junk"], ["Delete", "delete"]], () => open("people", name));
  }
  filtered(body, items, open) {
    const s = this.st.settings;
    body.append(el("p", { textContent: `Pictures with a quality below ${s.quality}, without a clear face, or like something you called not a face, and what you marked yourself. Select what should be reviewed after all.` }));
    this.picking(body, items, [["Send to review", "back"], ["Delete", "delete"]], () => open("filtered"), (f) => ({ "low quality": "Low quality", "no face": "No clear face", "like junk": "Like something you rejected", "not a face": "You marked it" })[f.why]);
  }
  picking(body, items, acts, again, label) {
    if (!items.length) { body.append(el("p", { textContent: "Nothing here." })); return; }
    const grid = el("div", { className: "faces" }), act = el("div", { className: "card act", hidden: true });
    const bar = () => {
      act.hidden = !this.picked.size;
      act.replaceChildren(el("span", { textContent: `${this.picked.size} selected` }), ...acts.map(([t, d]) => el("button", { textContent: t, onclick: async () => { const ids = new Set(this.picked); try { typeof d === "string" ? await this.change({ do: d, ids: [...ids] }) : d(ids); this.say(`${t}: ${ids.size}`); again(ids); } catch (e) { this.say(e.message, null, true); } } })), el("button", { textContent: "Select none", onclick: () => { this.picked.clear(); grid.querySelectorAll("[aria-checked]").forEach((x) => x.setAttribute("aria-checked", "false")); bar(); } }));
    };
    this.long(grid, items, (f) => {
      const flip = () => { this.picked.has(f.id) ? this.picked.delete(f.id) : this.picked.add(f.id); t.setAttribute("aria-checked", String(this.picked.has(f.id))); bar(); };
      const t = el("div", { className: "face", role: "checkbox", tabIndex: 0, onclick: flip, onkeydown: (e) => { if (e.target === t && (e.key === " " || e.key === "Enter")) { e.preventDefault(); flip(); } } }, this.thumb(f), el("span", { className: "under" }, label ? el("b", { textContent: label(f) }) : null, this.when(f)));
      t.setAttribute("aria-checked", "false");
      return t;
    }, 90);
    body.append(grid, act);
  }
  settings(body, load) {
    const s = this.st.settings, box = el("div", { className: "sets" });
    const save = async (key, value) => { try { await this.change({ do: "set", key, value }); this.say("Saved"); } catch (e) { this.say(e.message, null, true); } };
    const slide = (key, title, text, max, step, show) => { const v = el("b", { textContent: show(s[key]) }), r = el("input", { type: "range", min: max === 1 ? 0.2 : 0, max: max === 1 ? 0.9 : max, step, ariaLabel: title }); r.value = s[key]; r.oninput = () => { v.textContent = show(+r.value); }; r.onchange = () => save(key, +r.value); return el("label", { className: "card" }, el("span", { className: "t" }, title, v), r, el("p", { textContent: text })); };
    const check = (key, title, text) => { const c = el("input", { type: "checkbox", checked: !!s[key], onchange: () => save(key, c.checked ? 1 : 0) }); return el("label", { className: "card" }, el("span", { className: "t" }, el("span", {}, c, ` ${title}`)), el("p", { textContent: text })); };
    const days = (key, title, text, usual) => { const c = el("input", { type: "checkbox", checked: s[key] > 0 }), i = el("input", { type: "number", min: 1, max: 3650, value: s[key] || usual, ariaLabel: "Days" }); const go = () => save(key, c.checked ? Math.max(1, Math.round(+i.value || usual)) : 0); c.onchange = i.onchange = go; return el("div", { className: "card" }, el("span", { className: "t" }, el("label", {}, c, ` ${title}`), el("span", {}, i, " days")), el("p", { textContent: text })); };
    box.append(
      slide("match", "How alike to give a name", "Higher: fewer wrong names, more faces without one. Also decides the name on your phone message.", 1, 0.01, (v) => (+v).toFixed(2)),
      slide("junk", "How alike to something that is no face", "Higher: less is filtered out.", 1, 0.01, (v) => (+v).toFixed(2)),
      slide("quality", "Filter out below this quality", "0 to 100, shown on every picture: how useful a face is for recognising somebody. Clear faces are mostly above 40, useless ones under 20.", 100, 1, (v) => (+v ? String(Math.round(v)) : "off")),
      check("auto_junk", "Filter out look-alikes of what you marked as not a face", "Recommended."),
      check("auto_name", "Name sure matches without asking", "Off is safer: one wrong name makes later mistakes more likely."),
      days("keep_filtered", "Delete filtered pictures after", "Named faces and what you marked as not a face are always kept.", 90),
      days("keep_review", "Delete pictures nobody reviewed after", "", 365));
    body.append(box);
  }
}
if (!customElements.get("cctv-detection-panel")) customElements.define("cctv-detection-panel", CctvDetectionPanel);
