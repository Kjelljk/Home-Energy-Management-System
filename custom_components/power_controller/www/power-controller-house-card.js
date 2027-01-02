/*
 * Power Controller – house card (2.25.1)
 *
 * One card for everyday dashboards: what is going on now (the status text), Mode (Home / Away /
 * Arriving) and Occupancy (Home and awake / Sleeping / Away) as buttons, the booking calendar's stays
 * with the Arrival / Departure times, and what the planner does on a high level (energy and cost for the next 24 h per category, what starts next,
 * occupancy per hour). Works for every user: it reads the websocket command power_controller/house
 * (read only) and changes things through the normal select / datetime services.
 *
 *   type: custom:power-controller-house-card
 *   title: ""               # optional heading (none by default)
 *   show_info: true         # what is going on now (the status text sensor's text)
 *   show_modes: true        # Mode and Occupancy buttons
 *   show_bookings: true     # stays from the booking calendar
 *   show_times: true        # Arrival / Departure fields (in the bookings section)
 *   show_plan: true         # the plan for the next 24 h
 * A visual editor is included (2.25.3).
 */
const PCH_VERSION = "2.31.0";
const PCH_MODE = {
  Home: ["mdi:home", "Home", "Normal comfort by the house schedule."],
  Away: ["mdi:home-lock", "Away", "Out of town: heating at the out-of-town temperature, no hot water for comfort."],
  Arriving: ["mdi:home-import-outline", "Arriving", "Heats up so the house is warm at the Arrival time."],
};
const PCH_OCC = {
  home_awake: ["mdi:account", "var(--success-color, #43a047)"],
  sleep: ["mdi:sleep", "var(--info-color, #5c6bc0)"],
  away_work: ["mdi:home-export-outline", "var(--warning-color, #ffa600)"],
  home_office: ["mdi:laptop", "var(--success-color, #43a047)"],
  out_of_town: ["mdi:home-lock", "var(--disabled-text-color, #9e9e9e)"],
};
const PCH_DEFAULTS = { title: "", show_info: true, show_modes: true, show_bookings: true, show_times: true, show_plan: true };
const PCH_LEVEL = { alarm: "var(--error-color, #db4437)", decision: "var(--warning-color, #ffa600)", info: "var(--primary-color)" };
const PCH_CAT = { "Heating": "#E3870E", "Hot water": "#0F9C8E", "EV charging": "#1E6FD9", "Appliances": "#7A52CC", "Switches": "#B8900F", "Frost protection": "#3A8FD0" };
const pchEsc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pchHM = (d) => `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
const pchDay = (d) => (d.toDateString() === new Date().toDateString() ? "today" : d.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" }));
const pchWhen = (d) => `${pchDay(d)} ${pchHM(d)}`;
const pchLocal = (d) => new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
const pchDur = (ms) => { const h = Math.round(ms / 3600e3); return h >= 48 ? `${Math.floor(h / 24)} d${h % 24 ? ` ${h % 24} h` : ""}` : `${h} h`; };
const pchIn = (t, now) => { const m = Math.max(0, Math.round((t - now) / 60e3)); return m < 60 ? `in ${m} min` : m < 2880 ? `in ${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ""}` : `in ${Math.round(m / 1440)} days`; };

class PowerControllerHouseCard extends HTMLElement {
  static getStubConfig() { return {}; }

  static getConfigElement() { return document.createElement("power-controller-house-card-editor"); }

  setConfig(config) {
    this._config = { ...PCH_DEFAULTS, ...(config || {}) };
    if (this._data) this._render();
  }

  getCardSize() { return 6; }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    const ent = this._data?.entities || {};
    const sig = [ent.mode_select, ent.occupancy_select, ent.arrival_time, ent.departure_time].map((e) => hass.states[e]?.state).join("|");
    if (first || sig !== this._sig) { this._sig = sig; this._load(); }
  }

  connectedCallback() {
    if (!this._timer) this._timer = setInterval(() => this._load(), 60000);
    if (this._hass) this._load();
  }

  disconnectedCallback() { clearInterval(this._timer); this._timer = null; }

  async _load() {
    if (!this._hass || this._loading) return;
    this._loading = true;
    try {
      this._data = await this._hass.callWS({ type: "power_controller/house" });
      this._err = null;
    } catch (e) {
      this._err = e?.message || String(e);
    } finally {
      this._loading = false;
    }
    this._render();
  }

  _call(domain, service, data) {
    return this._hass.callService(domain, service, data).catch((e) => { this._err = e?.message || String(e); this._render(); });
  }

  _render() {
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    const r = this.shadowRoot, c = this._config || {}, d = this._data;
    const act = r.activeElement;
    if (act && act.tagName === "INPUT" && r.contains(act)) return;     // typing a time: keep the field
    if (!d) {
      r.innerHTML = `${this._css()}<ha-card><div class="pad">${this._err ? `Power Controller: ${pchEsc(this._err)}` : "Loading…"}</div></ha-card>`;
      return;
    }
    const now = new Date(d.now);
    const secs = [
      c.show_info ? this._infoHtml(d) : "",
      c.show_modes ? this._modesHtml(d) : "",
      c.show_bookings || c.show_times ? this._staysHtml(d, now) : "",
      c.show_plan ? this._planHtml(d, now) : "",
    ].filter(Boolean);
    r.innerHTML = `${this._css()}<ha-card>
      ${c.title ? `<div class="hd"><div class="t">${pchEsc(c.title)}</div></div>` : ""}
      ${this._err ? `<div class="err">${pchEsc(this._err)}</div>` : ""}
      ${secs.join("")}
    </ha-card>`;
    this._bind(d);
  }

  /* 2.30.3: a value opens Home Assistant's own dialog (history) for the entity it comes from */
  _mi(id) { return id && this._hass?.states?.[id] ? ` data-mi="${pchEsc(id)}" role="button" tabindex="0" title="Show history"` : ""; }

  _infoHtml(d) {
    const lines = d.status || [];
    if (!lines.length) return "";
    return `<div class="sec info"${this._mi(d.entities?.status_text)}>${lines.map((x) => `<div class="ln ${pchEsc(x.level)}" style="--lc:${PCH_LEVEL[x.level] || PCH_LEVEL.info}">
      <ha-icon icon="${pchEsc(x.icon || "mdi:information-outline")}"></ha-icon><span>${pchEsc(x.text)}</span></div>`).join("")}</div>`;
  }

  _modesHtml(d) {
    const mode = d.modes.map((m) => {
      const [icon, label, help] = PCH_MODE[m] || ["mdi:home", m, ""];
      return `<button type="button" class="opt" data-mode="${pchEsc(m)}" aria-pressed="${d.mode === m}" title="${pchEsc(help)}"><ha-icon icon="${icon}"></ha-icon><span>${pchEsc(label)}</span></button>`;
    }).join("");
    const labels = d.occupancy_labels || {}, away = d.mode === "Away";
    const occ = Object.entries(labels).map(([k, l]) => {
      const [icon, col] = PCH_OCC[k] || ["mdi:home", "var(--primary-color)"];
      return `<button type="button" class="opt" data-occ="${pchEsc(l)}" aria-pressed="${d.occupancy_selected === k}" ${away ? "disabled" : ""} style="--oc:${col}"><ha-icon icon="${icon}"></ha-icon><span>${pchEsc(l)}</span></button>`;
    }).join("");
    const eff = labels[d.occupancy] || (d.occupancy === "out_of_town" ? "Out of town" : d.occupancy);
    const sch = labels[d.occupancy_scheduled === "home_office" ? "home_awake" : d.occupancy_scheduled] || d.occupancy_scheduled;
    const bk = d.booking && d.booking.read ? `<div class="hint">${d.booking.override ? `Changed by hand – the booking calendar takes over again at the next arrival or departure.
      <button type="button" class="rel" data-release>Follow the calendar again</button>` : "Mode follows the booking calendar."}</div>` : "";
    return `<div class="sec"><div class="lbl">Mode</div><div class="opts">${mode}</div>${bk}</div>
      <div class="sec"><div class="lbl">Occupancy <small${this._mi(d.entities?.occupancy)}>${away ? "ignored while Away" : `now ${pchEsc(eff)} · schedule ${pchEsc(sch)}${d.presence_source === "schedule" ? " · follows the schedule" : d.presence_source === "input" ? " · from presence" : ""}`}</small></div>
        <div class="opts">${occ}</div></div>`;
  }

  _timesHtml(d, now) {
    const e = d.entities || {};
    const tf = (key, label, iso) => {
      if (!e[key]) return "";
      const v = iso ? new Date(iso) : null;
      return `<label class="tf"><span>${label}${v && v > now ? ` · ${pchIn(v, now)}` : ""}</span>
        <input type="datetime-local" data-time="${key}" value="${v ? pchLocal(v) : ""}">
        ${v ? `<button type="button" class="lnk" data-clear="${key === "arrival_time" ? "arrival" : "departure"}">Clear</button>` : ""}</label>`;
    };
    // 2.26.0: a primary residence: Departure first; a cabin / part-time house: Arrival first
    const arr = tf("arrival_time", "Arrival", d.arrival_time), dep = tf("departure_time", "Departure", d.departure_time);
    return `<div class="times">${d.residence === "part_time" ? arr + dep : dep + arr}</div>`;
  }

  _staysHtml(d, now) {
    const rows = [], b = d.booking, c = this._config;
    if (c.show_bookings && b && b.read) {
      (b.blocks || []).forEach((blk, bi) => {
        const stays = (blk.stays || []).map((x) => ({ ...x, a: new Date(x.start), z: new Date(x.end) })).sort((x, y) => x.a - y.a);
        stays.forEach((x, i) => {
          if (x.z <= now) return;
          const cur = x.a <= now, first = !rows.some((q) => q.k === "s" && !q.cur);
          const tag = cur ? ["Now", "ok"] : first ? ["Next", "info"] : ["Later", "mut"];
          rows.push({ k: "s", cur, h: `<span class="tag ${tag[1]}">${tag[0]}</span><div class="rw"><b>${x.title ? pchEsc(x.title) : "Stay"}</b>
            <small>${cur ? `since ${pchWhen(x.a)} · departure ${pchWhen(x.z)} (${pchIn(x.z, now)})` : `${pchWhen(x.a)} → ${pchWhen(x.z)} · ${pchDur(x.z - x.a)} · ${pchIn(x.a, now)}`}</small></div>` });
          const nx = stays[i + 1];
          if (nx && nx.a > x.z) rows.push({ k: "g", h: `<span class="tag mut">Gap</span><div class="rw"><small>${pchDur(nx.a - x.z)} kept at eco – warm again for the next arrival</small></div>` });
        });
        if (bi < b.blocks.length - 1) rows.push({ k: "a", h: `<span class="tag mut">Away</span><div class="rw"><small>empty ${pchDur(new Date(b.blocks[bi + 1].start) - new Date(blk.end))}</small></div>` });
      });
    } else if (c.show_bookings && !c.show_times) {      // no calendar and no fields: the times as rows
      const arr = d.arrival_time ? new Date(d.arrival_time) : null, dep = d.departure_time ? new Date(d.departure_time) : null;
      const two = [];
      if (arr && arr > now) two.push({ h: `<span class="tag info">Arrival</span><div class="rw"><b>${pchWhen(arr)}</b><small>${pchIn(arr, now)} – warm by then</small></div>` });
      if (dep && dep > now) two.push({ h: `<span class="tag info">Departure</span><div class="rw"><b>${pchWhen(dep)}</b><small>${pchIn(dep, now)}</small></div>` });
      rows.push(...(d.residence === "part_time" ? two : two.reverse()));
    }
    const cal = c.show_bookings && b && b.entity;
    if (!rows.length && !cal && !c.show_times) return "";
    const list = rows.length ? `<div class="list">${rows.map((x) => `<div class="row">${x.h}</div>`).join("")}</div>`
      : cal ? `<div class="hint">No stays in the next 30 days.</div>` : "";
    return `<div class="sec"><div class="lbl">${cal ? "Bookings" : d.residence === "part_time" ? "Arrival & departure" : "Departure & arrival"}${cal && b.error ? ` <small class="bad">${pchEsc(b.error)}</small>` : ""}</div>
      ${list}${c.show_times ? this._timesHtml(d, now) : ""}</div>`;
  }

  _planHtml(d, now) {
    const p = d.plan || {}, cats = p.categories || [], max = Math.max(0.001, ...cats.map((x) => x.kwh));
    const occ = p.occupancy_24h || [], start = new Date(now); start.setMinutes(0, 0, 0);
    const strip = occ.length ? `<div class="strip" aria-label="Occupancy the next ${occ.length} hours">${occ.map((s, i) => {
      const t = new Date(start.getTime() + i * 3600e3);
      return `<i style="background:${(PCH_OCC[s] || [null, "var(--divider-color)"])[1]}" title="${pchHM(t)} ${pchEsc((d.occupancy_labels || {})[s] || s)}"></i>`; }).join("")}</div>
      <div class="axis"><span>${pchHM(start)}</span><span>${pchHM(new Date(start.getTime() + Math.floor(occ.length / 2) * 3600e3))}</span><span>${pchHM(new Date(start.getTime() + occ.length * 3600e3))}</span></div>` : "";
    const up = (p.upcoming || []).map((x) => {
      const a = new Date(x.start), z = new Date(x.end);
      return `<div class="row"${this._mi(x.entity)}><span class="tag ${x.running ? "ok" : "mut"}">${x.running ? "Now" : pchHM(a)}</span><div class="rw"><b>${pchEsc(x.name)}</b>
        <small>${x.running ? `until ${pchHM(z)}` : `${pchDay(a)} ${pchHM(a)}–${pchHM(z)}`}${x.kwh ? ` · ${x.kwh.toFixed(1)} kWh` : ""}</small></div></div>`;
    }).join("");
    const unmet = Object.entries(p.unmet || {});
    return `<div class="sec"><div class="lbl">Plan · next ${p.hours || 24} h <small>${p.solved ? `made ${pchHM(new Date(p.solved))}` : ""}</small></div>
      <div class="tot"><div${this._mi(d.entities?.total_plan)}><b>${(p.kwh ?? 0).toFixed(1)}</b><small>kWh planned</small></div><div><b>${(p.nok ?? 0).toFixed(0)}</b><small>NOK estimated</small></div></div>
      ${cats.map((x) => `<div class="cat"><span>${pchEsc(x.name)}</span><div class="bar"><i style="width:${(x.kwh / max) * 100}%;background:${PCH_CAT[x.name] || "var(--primary-color)"}"></i></div><span class="num">${x.kwh.toFixed(1)} kWh</span></div>`).join("")}
      ${strip}
      ${unmet.length ? `<div class="err">${unmet.map(([n, v]) => `${pchEsc(n)}: ${v} kWh cannot be planned in time`).join("<br>")}</div>` : ""}
      ${up ? `<div class="lbl sub">Next</div><div class="list">${up}</div>` : ""}</div>`;
  }

  _bind(d) {
    const r = this.shadowRoot, e = d.entities || {};
    r.querySelectorAll("[data-mi]").forEach((el) => {
      const open = () => this.dispatchEvent(new CustomEvent("hass-more-info", { detail: { entityId: el.dataset.mi }, bubbles: true, composed: true }));
      el.addEventListener("click", open);
      el.addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); open(); } });
    });
    r.querySelectorAll("[data-mode]").forEach((b) => b.addEventListener("click", () => {
      if (b.getAttribute("aria-pressed") === "true") return;
      r.querySelectorAll("[data-mode]").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      this._call("select", "select_option", { entity_id: e.mode_select, option: b.dataset.mode });
    }));
    r.querySelectorAll("[data-occ]").forEach((b) => b.addEventListener("click", () => {
      if (b.getAttribute("aria-pressed") === "true") return;
      r.querySelectorAll("[data-occ]").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      this._call("select", "select_option", { entity_id: e.occupancy_select, option: b.dataset.occ });
    }));
    r.querySelectorAll("[data-time]").forEach((i) => i.addEventListener("change", () => {
      if (!i.value) return;
      const t = new Date(i.value);
      if (isNaN(t)) return;
      this._call("datetime", "set_value", { entity_id: e[i.dataset.time], datetime: t.toISOString() });
      i.blur();
    }));
    r.querySelectorAll("[data-release]").forEach((b) => b.addEventListener("click", () => {       // 2.25.6
      b.disabled = true;
      this._call("power_controller", "booking_release", {}).then(() => setTimeout(() => this._load(), 1500));
    }));
    r.querySelectorAll("[data-clear]").forEach((b) => b.addEventListener("click", () => this._call("power_controller", "clear_time", { which: b.dataset.clear })));
  }

  _css() {
    return `<style>
      ha-card{padding:16px 16px 8px;overflow:hidden}
      .pad{padding:4px 0 8px}
      [data-mi]{cursor:pointer}[data-mi]:focus-visible{outline:2px solid var(--primary-color);outline-offset:2px;border-radius:6px}
      .hd{display:flex;align-items:center;margin-bottom:6px}
      .t{font-size:18px;font-weight:500}
      .sec{padding:10px 0;border-top:1px solid var(--divider-color)}.sec:first-of-type{border-top:0}
      .hd+.sec,.err+.sec{border-top:0}
      .list+.times,.hint+.times{margin-top:12px}
      .info .ln{display:grid;grid-template-columns:24px minmax(0,1fr);gap:10px;align-items:start;padding:3px 0;font-size:14px;line-height:1.4}
      .info ha-icon{--mdc-icon-size:20px;color:var(--lc)}
      .info .alarm span{color:var(--error-color, #db4437)}
      .lbl{font-size:12px;text-transform:uppercase;letter-spacing:.1em;color:var(--secondary-text-color);font-weight:500;margin-bottom:8px}
      .lbl small{text-transform:none;letter-spacing:0;font-weight:400;margin-left:6px}
      .lbl.sub{margin:12px 0 4px}
      .opts{display:grid;grid-template-columns:repeat(auto-fit,minmax(88px,1fr));gap:6px}
      .opt{display:flex;flex-direction:column;align-items:center;gap:4px;padding:10px 6px;border:1px solid var(--divider-color);border-radius:12px;
        background:transparent;color:var(--primary-text-color);font:inherit;font-size:12.5px;cursor:pointer;--mdc-icon-size:22px;min-height:64px}
      .opt ha-icon{color:var(--secondary-text-color)}
      .opt[aria-pressed=true]{border-color:var(--oc, var(--primary-color));background:color-mix(in srgb, var(--oc, var(--primary-color)) 12%, transparent);font-weight:500}
      .opt[aria-pressed=true] ha-icon{color:var(--oc, var(--primary-color))}
      .opt:disabled{opacity:.45;cursor:default}
      .opt:focus-visible,.lnk:focus-visible{outline:2px solid var(--primary-color);outline-offset:2px}
      .times{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:10px}
      .tf{display:flex;flex-direction:column;gap:3px;font-size:13px;color:var(--secondary-text-color)}
      .tf input{font:inherit;font-size:13px;padding:6px;border:1px solid var(--divider-color);border-radius:8px;background:var(--card-background-color);color:var(--primary-text-color);min-width:0}
      .lnk{align-self:flex-start;border:0;background:none;color:var(--primary-color);font:inherit;font-size:13px;padding:0;cursor:pointer}
      .rel{display:block;margin-top:8px;font:inherit;font-size:13px;padding:7px 12px;border-radius:999px;border:1px solid var(--primary-color);
        background:transparent;color:var(--primary-color);cursor:pointer}
      .rel:disabled{opacity:.5;cursor:default}
      .hint{font-size:13px;color:var(--secondary-text-color);margin-top:6px}
      .list{display:flex;flex-direction:column}
      .row{display:grid;grid-template-columns:62px minmax(0,1fr);gap:10px;align-items:center;padding:6px 0}
      .rw{min-width:0;display:flex;flex-direction:column}.rw small{color:var(--secondary-text-color);font-size:13px}
      .tag{justify-self:start;font-size:12px;padding:2px 8px;border-radius:999px;background:var(--secondary-background-color);color:var(--secondary-text-color);white-space:nowrap}
      .tag.ok{background:color-mix(in srgb, var(--success-color, #43a047) 16%, transparent);color:var(--success-color, #43a047)}
      .tag.info{background:color-mix(in srgb, var(--primary-color) 14%, transparent);color:var(--primary-color)}
      .tag.warn{background:color-mix(in srgb, var(--warning-color, #ffa600) 16%, transparent);color:var(--warning-color, #ffa600)}
      .tag.bad,.bad{color:var(--error-color, #db4437)}.tag.bad{background:color-mix(in srgb, var(--error-color, #db4437) 16%, transparent)}
      .tot{display:flex;gap:24px;margin-bottom:10px}.tot b{font-size:24px;font-weight:400;font-variant-numeric:tabular-nums}.tot small{display:block;font-size:12.5px;color:var(--secondary-text-color)}
      .cat{display:grid;grid-template-columns:110px minmax(0,1fr) 64px;gap:8px;align-items:center;font-size:12.5px;margin:3px 0}
      .bar{height:6px;border-radius:3px;background:var(--secondary-background-color);overflow:hidden}.bar i{display:block;height:100%;border-radius:3px}
      .num{text-align:right;font-variant-numeric:tabular-nums;color:var(--secondary-text-color)}
      .strip{display:flex;gap:1px;height:10px;margin-top:12px;border-radius:4px;overflow:hidden}.strip i{flex:1}
      .axis{display:flex;justify-content:space-between;font-size:11.5px;color:var(--secondary-text-color);margin-top:2px}
      .err{font-size:12.5px;color:var(--error-color, #db4437);margin:6px 0}
    </style>`;
  }
}

// ---------------------------------------------------------------------- visual editor
class PowerControllerHouseCardEditor extends HTMLElement {
  setConfig(config) { this._config = { ...config }; this._render(); }
  set hass(hass) { this._hass = hass; this._render(); }

  _render() {
    if (!this._hass || !this._config) return;
    if (!this._form) {
      this._form = document.createElement("ha-form");
      this._form.schema = [
        { name: "title", selector: { text: {} } },
        { name: "show_info", selector: { boolean: {} } },
        { name: "show_modes", selector: { boolean: {} } },
        { name: "show_bookings", selector: { boolean: {} } },
        { name: "show_times", selector: { boolean: {} } },
        { name: "show_plan", selector: { boolean: {} } },
      ];
      this._form.computeLabel = (s) => ({
        title: "Title (optional)",
        show_info: "Show what is going on now",
        show_modes: "Show Mode and Occupancy buttons",
        show_bookings: "Show bookings (booking calendar)",
        show_times: "Show Arrival and Departure times",
        show_plan: "Show the plan for the next 24 hours",
      }[s.name] || s.name);
      this._form.computeHelper = (s) => ({
        show_info: "The same text as the Power Controller Status sensor; hidden when there is nothing to tell.",
        show_bookings: "The coming stays for 30 days, when a booking calendar is set on the hub.",
      }[s.name]);
      this._form.addEventListener("value-changed", (ev) => {
        const cfg = { ...ev.detail.value };
        Object.keys(PCH_DEFAULTS).forEach((k) => { if (cfg[k] === PCH_DEFAULTS[k]) delete cfg[k]; });   // keep the YAML short
        this._config = { type: this._config.type, ...cfg };
        this.dispatchEvent(new CustomEvent("config-changed", { detail: { config: this._config }, bubbles: true, composed: true }));
      });
      this.appendChild(this._form);
    }
    this._form.hass = this._hass;
    this._form.data = { ...PCH_DEFAULTS, ...this._config };
  }
}

if (!customElements.get("power-controller-house-card")) {
  customElements.define("power-controller-house-card", PowerControllerHouseCard);
  customElements.define("power-controller-house-card-editor", PowerControllerHouseCardEditor);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "power-controller-house-card",
    name: "Power Controller house",
    description: "What is going on now, Mode and Occupancy buttons, bookings with arrival and departure, and the plan for the next 24 h on a high level.",
    preview: false,
    documentationURL: "https://github.com/Kjelljk/Home-Energy-Management-System",
  });
  console.info(`%c POWER-CONTROLLER-HOUSE-CARD %c ${PCH_VERSION} `, "color:#fff;background:#3A8FD0", "");
}
