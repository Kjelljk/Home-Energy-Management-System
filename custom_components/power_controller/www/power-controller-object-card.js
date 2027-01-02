/*
 * Power Controller – object card (custom:power-controller-object-card)
 *
 * One card per controlled object for normal user dashboards.
 *  - Committed: status from the real-time distribution, 24 h plan strip, next action,
 *    target controls (comfort/eco, nominal temperature, runtime, EV target/ready-by),
 *    Priority now. Mode buttons are hidden so users don't fight the controller.
 *  - Uncommitted: a normal control card for the underlying entity (modes, setpoint,
 *    presets, fan/swing, on/off).
 *
 * Data contract: attributes of sensor.pc_<device>_plan (coordinator.device_attributes).
 * Styling: only Home Assistant theme variables – follows the active (custom) theme.
 * No external dependencies.
 */
const PC_CARD_VERSION = "2.31.0";

const PC_STATUS = {
  running: { label: "Running", color: "var(--success-color, #43a047)", pulse: true },
  lent: { label: "Idle · lending its power", color: "var(--info-color, #039be5)", pulse: false },
  waiting: { label: "Waiting", color: "var(--secondary-text-color, #9b9b9b)", pulse: false },
  blocked: { label: "Blocked", color: "var(--warning-color, #ffa600)", pulse: true },
  shedding: { label: "Shedding", color: "var(--error-color, #db4437)", pulse: true },
  priority_now: { label: "Priority now", color: "var(--warning-color, #ffa600)", pulse: true },
  paused: { label: "Paused", color: "var(--warning-color, #ffa600)", pulse: false },      // 2.31.0: a program, by the limiter
  manual: { label: "Manual", color: "var(--secondary-text-color, #9b9b9b)", pulse: false },
};

const PC_TYPE_ICON = {
  climate_heating: "mdi:home-thermometer-outline",
  climate_hotwater: "mdi:water-boiler",
  simple_appliance: "mdi:coffee-maker-outline",
  ev_charger: "mdi:ev-station",
  switch: "mdi:power-socket-eu",
  appliance: "mdi:dishwasher",
  pipe_heating: "mdi:pipe",
};
const PC_KIND_ICON = { washer: "mdi:washing-machine", washer_dryer: "mdi:washing-machine", dryer: "mdi:tumble-dryer" };
// what a control entity really offers: [[feature, label]] and its modes (hvac modes / water-heater operations)
function pcEntityFeatures(st) {
  if (!st) return { features: [], modes: [] };
  const dom = st.entity_id.split(".")[0], at = st.attributes || {};
  const has = (x) => Array.isArray(x) && x.length > 0;
  const out = [];
  let modes = [];
  if (dom === "climate") {
    if (has(at.hvac_modes)) { modes = at.hvac_modes; out.push(["modes", "Modes"]); }
    if (pcNum(at.temperature) !== null) out.push(["temperature", "Target temperature"]);
    if (has(at.preset_modes)) out.push(["preset", "Preset"]);
    if (has(at.fan_modes)) out.push(["fan", "Fan speed"]);
    if (has(at.swing_modes)) out.push(["swing", "Swing"]);
  } else if (dom === "water_heater") {
    if (has(at.operation_list)) { modes = at.operation_list; out.push(["modes", "Operation"]); }
    if (pcNum(at.temperature) !== null) out.push(["temperature", "Target temperature"]);
  } else if (["switch", "input_boolean"].includes(dom)) {
    out.push(["onoff", "On / off"]);
  }
  return { features: out, modes };
}
const PC_APPL_STATE = { running: "Running", delayed: "Delayed start", finished: "Finished", idle: "Off / ready" };

const PC_MODE_ICON = {
  off: "mdi:power", heat: "mdi:fire", cool: "mdi:snowflake", heat_cool: "mdi:sun-snowflake-variant",
  auto: "mdi:thermostat-auto", dry: "mdi:water-percent", fan_only: "mdi:fan",
  electric: "mdi:lightning-bolt", eco: "mdi:leaf", performance: "mdi:rocket-launch",
  high_demand: "mdi:speedometer", heat_pump: "mdi:heat-pump-outline", gas: "mdi:fire-circle",
  on: "mdi:fire",
};

const pcEsc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pcNum = (v) => (v === null || v === undefined || v === "" || isNaN(Number(v)) ? null : Number(v));
const pcHHMM = (d) => `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
// 2.24.0: a deadline always with its date, e.g. "Sun 14.12 07:00"
const pcWhen = (d) => `${d.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "numeric" })} ${pcHHMM(d)}`;
// value for <input type="datetime-local"> in local time
const pcLocalInput = (d) => { const p = (x) => String(x).padStart(2, "0"); return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`; };
const pcTitle = (s) => String(s || "").replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());

class PowerControllerObjectCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._pending = {};      // optimistic values while a service call is debounced
    this._timers = {};
    this._sig = "";
  }

  static getConfigElement() { return document.createElement("power-controller-object-card-editor"); }

  static getStubConfig(hass) {
    const ent = Object.keys(hass.states).find((e) => e.startsWith("sensor.") && hass.states[e].attributes?.entry_id
      && hass.states[e].attributes?.entities);
    return { entity: ent || "", show_plan: true, show_distribution: true, show_targets: true, show_room_state: true, show_correction: false, show_controls: true };
  }

  setConfig(config) {
    if (!config || !config.entity) throw new Error("Choose the device's plan sensor (sensor.pc_<device>_plan)");
    this._config = { show_plan: true, show_distribution: true, show_targets: true, show_room_state: true, show_correction: false, show_controls: true, ...config };
    this._sig = "";
    if (this._hass) this._render();
  }

  set hass(hass) {
    this._hass = hass;
    const sig = this._signature();
    if (sig !== this._sig && !this._picking()) { this._sig = sig; this._render(); }
  }

  /* 2.29.0: a date / time dialog or a list is open: drawing the card again would remove the field it
     belongs to and close it (Android). The card catches up when the field is left. */
  _picking() {
    const el = this.shadowRoot?.activeElement;
    return Date.now() < (this._pickUntil || 0)
      || !!(el && (el.tagName === "SELECT" || (el.tagName === "INPUT" && ["datetime-local", "time", "text"].includes(el.type))));
  }

  _guardPicker(el) {
    const hold = () => { this._pickUntil = Date.now() + 120000; };
    const done = () => { this._pickUntil = 0; el.blur(); if (this._hass) this.hass = this._hass; };
    ["pointerdown", "click", "focus"].forEach((t) => el.addEventListener(t, hold));
    el.addEventListener("change", done);
    // left without a change; a dialog that takes the focus itself keeps the page without focus meanwhile
    el.addEventListener("blur", () => setTimeout(() => {
      if (document.hasFocus() && this.shadowRoot.activeElement !== el) { this._pickUntil = 0; if (this._hass) this.hass = this._hass; }
    }, 1000));
  }

  getCardSize() { return this._attrs()?.committed ? 5 : 4; }
  getGridOptions() { return { columns: 12, min_columns: 6, rows: "auto" }; }

  // ------------------------------------------------------------------ data
  _attrs() { return this._hass?.states[this._config?.entity]?.attributes; }
  _ents() { return this._attrs()?.entities || {}; }
  _controlId() { return this._config.control_entity || this._ents().control; }
  _st(id) { return id ? this._hass.states[id] : undefined; }

  _signature() {
    if (!this._hass || !this._config) return "";
    const c = this._attrs()?.control;
    const ids = new Set([this._config.entity, this._controlId(), ...Object.values(this._ents()),
      ...(c ? [...c.dials, ...c.toggles].map((x) => x.entity) : [])]);
    let s = JSON.stringify(this._pending);
    ids.forEach((id) => { const st = id && this._hass.states[id]; if (st) s += `|${id}:${st.last_updated}:${st.state}`; });
    return s + (this._hass.themes?.darkMode ? "d" : "l");
  }

  _val(key, fallback) { return key in this._pending ? this._pending[key] : fallback; }

  /* live values read DIRECTLY from Home Assistant states (update the moment they change in HA);
     the plan-sensor attributes are only the fallback */
  _num(id, toKw = false) {
    const st = id && this._hass.states[id];
    if (!st || ["unknown", "unavailable", ""].includes(st.state)) return null;
    const v = pcNum(st.state); if (v === null) return null;
    if (!toKw) return v;
    const u = String(st.attributes?.unit_of_measurement || "").trim();
    return v * ({ W: 0.001, MW: 1000 }[u] || 1);
  }

  /* {kw, src}: src = measured | measured_current | offered_current | commanded | hvac_action | assumed | off */
  _live(a) {
    const e = this._ents();
    const p = this._num(e.power, true);
    if (p !== null) return { kw: Math.max(0, p), src: "measured" };
    if (a.device_type === "ev_charger" && a.power_source !== "off") {
      const ic = this._num(e.charging_current);
      if (ic !== null) return { kw: Math.max(0, ic) * 0.23, src: "measured_current" };
      const io = this._num(e.offered_current);
      if (io !== null) return { kw: Math.max(0, io) * 0.23, src: "offered_current" };
    }
    return { kw: pcNum(a.live_kw) ?? 0, src: a.power_source || (a.has_power_sensor ? "measured" : "assumed") };
  }

  _srcText(src) {
    return { measured: "measured", measured_current: "from measured current", offered_current: "estimated from offered current",
      commanded: "estimated from the current Power Controller set", hvac_action: "from the device's action (heating = nominal power)",
      assumed: "assumed (no power sensor)", off: "off" }[src] || src;
  }

  // ------------------------------------------------------------------ actions
  _call(domain, service, data) {
    return this._hass.callService(domain, service, data).catch((err) => {
      this._toast(`${domain}.${service} failed: ${err?.message || err}`);
    });
  }

  _toast(message) {
    this.dispatchEvent(new CustomEvent("hass-notification", { detail: { message }, bubbles: true, composed: true }));
  }

  _moreInfo(entityId) {
    if (!entityId) return;
    this.dispatchEvent(new CustomEvent("hass-more-info", { detail: { entityId }, bubbles: true, composed: true }));
  }

  /* 2.30.3: a value that comes from an entity opens Home Assistant's own dialog (history) for it.
     Returns the attributes for the element, or nothing when there is no such entity. inner: part of
     something that is a button already (not a tab stop of its own). */
  _mi(id, inner = false) {
    if (!id || !this._hass.states[id]) return "";
    return ` data-act="moreid" data-id="${pcEsc(id)}" title="Show history"${inner ? "" : ` role="button" tabindex="0"`}`;
  }

  /* the entity behind the power shown by _live() */
  _powerId(src) {
    const e = this._ents();
    return { measured: e.power, measured_current: e.charging_current, offered_current: e.offered_current }[src] || e.pc_power;
  }

  /* the setting the target comes from now: comfort, eco or out-of-town (tank: the nominal temperature) */
  _targetId(a, tgt) {
    const e = this._ents(), off = pcNum(a.temp_offset) ?? 0;
    if (a.device_type === "climate_hotwater") return e.nominal_temp;
    const near = (v) => v !== null && tgt !== null && Math.abs(v - tgt) < 0.06;
    const of = (v) => (pcNum(v) === null ? null : pcNum(v) + off);
    return near(of(a.comfort_temp)) ? e.comfort_temp : near(of(a.eco_temp)) ? e.eco_temp : near(this._num(e.oot_temp)) ? e.oot_temp : e.plan;
  }

  _toggle(entityId) { if (entityId) this._call("homeassistant", "toggle", { entity_id: entityId }); }

  _setNumber(entityId, value) {
    const domain = entityId.split(".")[0];
    if (domain === "input_number" || domain === "number") return this._call(domain, "set_value", { entity_id: entityId, value });
    this._toast(`${entityId} cannot be set from the card`);
  }

  // debounced stepper: update optimistic value now, call service after 700 ms of no clicks
  _step(key, current, delta, min, max, step, apply) {
    const base = pcNum(this._val(key, current)) ?? 0;
    const v = Math.round(Math.min(max, Math.max(min, base + delta * step)) / step) * step;
    this._pending[key] = Number(v.toFixed(2));
    clearTimeout(this._timers[key]);
    this._timers[key] = setTimeout(async () => {
      await apply(this._pending[key]);
      setTimeout(() => { delete this._pending[key]; this._sig = ""; if (this._hass) this.hass = this._hass; }, 1500);
    }, 700);
    this._sig = ""; this.hass = this._hass;
  }

  _numLimits(entityId, dMin, dMax, dStep) {
    const a = this._st(entityId)?.attributes || {};
    return { min: pcNum(a.min) ?? dMin, max: pcNum(a.max) ?? dMax, step: pcNum(a.step) ?? dStep };
  }

  // ------------------------------------------------------------------ render helpers
  _stepper(key, value, unit, label, decimals, id) {
    const v = pcNum(value);
    return `<div class="stp"><button type="button" data-act="step" data-key="${key}" data-d="-1" aria-label="Lower ${pcEsc(label || key)}">−</button>
      <output${this._mi(id)}>${v === null ? "–" : v.toFixed(decimals)} ${unit}${label ? `<small>${pcEsc(label)}</small>` : ""}</output>
      <button type="button" data-act="step" data-key="${key}" data-d="1" aria-label="Raise ${pcEsc(label || key)}">+</button></div>`;
  }

  _select(key, icon, value, options, label) {
    return `<label class="sel"><ha-icon icon="${icon}"></ha-icon><span class="sr">${pcEsc(label)}</span>
      <select data-act="select" data-key="${key}" aria-label="${pcEsc(label)}">${options.map((o) =>
        `<option value="${pcEsc(o)}" ${o === value ? "selected" : ""}>${pcEsc(pcTitle(o))}</option>`).join("")}</select></label>`;
  }

  _segment(key, value, options) {
    return `<div class="seg" role="group" aria-label="${pcEsc(key)}">${options.map((o) =>
      `<button type="button" data-act="seg" data-key="${key}" data-v="${pcEsc(o)}" aria-pressed="${o === value}" title="${pcEsc(pcTitle(o))}" aria-label="${pcEsc(pcTitle(o))}" class="${o === "off" ? "off" : ""}">
        <ha-icon icon="${PC_MODE_ICON[o] || "mdi:circle-medium"}"></ha-icon></button>`).join("")}</div>`;
  }

  /* bedroom: its own Sleeping / Awake (2.14.0) – e.g. someone goes to bed before the house sleeps */
  _roomStateHtml(a) {
    const cur = a.room_state || "follow_house";
    const opts = [["follow_house", "Follow the house", "mdi:home-account"], ["sleeping", "Sleeping", "mdi:bed"], ["awake", "Awake", "mdi:weather-sunny"]];
    return `<div class="chips" role="group" aria-label="Bedroom">${opts.map(([k, l, i]) =>
      `<button type="button" class="chip2" data-act="room" data-v="${k}" data-l="${pcEsc(l)}" aria-pressed="${k === cur}"><ha-icon icon="${i}"></ha-icon>${pcEsc(l)}</button>`).join("")}</div>`;
  }

  _stateLine(a, ctrl) {
    const t = a.device_type;
    const fmt = (st) => (st ? (this._hass.formatEntityState ? this._hass.formatEntityState(st) : st.state) : "");
    if (t === "ev_charger") {
      const soc = pcNum(a.soc);
      const fin = a.deadline_enabled !== false && a.finish_by ? pcWhen(new Date(a.finish_by)) : null;
      return `${a.connector_status_text ? `${a.connector_status_text} · ` : ""}${soc === null ? "–" : soc.toFixed(0)} % · target ${pcNum(this._val("target_soc", a.target_soc)) ?? "–"} %${fin ? ` by ${fin}` : " · no deadline"}${a.connected === false && !a.connector_status_text ? " · unplugged" : ""}`;
    }
    if (t === "appliance") {
      const p = a.program ? ` · ${a.program_name || a.program}` : "", c = this._ctl(a);
      if (c) {       // 2.31.0: the card itself shows the times and the program
        const kw = this._live(a);
        const t = [c.door ? `door ${c.door}` : "", a.appliance_state_class === "running" ? "" : c.remote, kw.src === "measured" ? `${kw.kw.toFixed(2)} kW` : ""].filter(Boolean).join(" · ");
        return pcTitle(t) || (c.paused ? "Paused" : PC_APPL_STATE[a.appliance_state_class]) || "";
      }
      if (a.appliance_state_class === "delayed" && a.start_at) return `Starts ${this._when(a.start_at)}${p}`;
      if (a.appliance_state_class === "running") return `Running${p}${a.finish_at ? ` · done ${pcHHMM(new Date(a.finish_at))}` : ""}`;
      return this._applState(a);
    }
    if (t === "simple_appliance") return a.running
      ? `Running${pcNum(a.remaining_min) !== null ? ` · ≈ ${Math.max(1, a.remaining_min)} min left` : ""}`
      : `Off · ${pcNum(a.runs_per_day) ?? 0}× per day · ${(pcNum(a.run_kwh) ?? 0).toFixed(2)} kWh per run`;
    if (t === "switch") return `${ctrl ? fmt(ctrl) : "–"} · ${(pcNum(a.live_kw) ?? 0).toFixed(1)} kW`;
    if (t === "pipe_heating") {      // 2.25.0
      const pt = pcNum(a.pipe_temp), te = pcNum(a.pipe_t_eff), w = pcNum(a.pipe_wind_ms);
      return `${ctrl ? fmt(ctrl) : "–"} · ` + (a.pipe_mode === "thermostat"
        ? `pipe ${pt === null ? "–" : pt.toFixed(1)} °C`
        : this._pipeOutdoor(a, te, w));
    }
    return ctrl ? fmt(ctrl) : "–";              // 2.29.1: the temperatures have their own row (_tempsHtml)
  }

  _stateId(a) {
    const e = this._ents();
    return { ev_charger: e.soc, appliance: e.appl_operation_state, simple_appliance: e.state || e.pc_power,
      switch: this._powerId(this._live(a).src), pipe_heating: a.pipe_mode === "thermostat" ? e.pipe_temp : e.pipe_outdoor }[a.device_type];
  }

  /* 2.29.1: heaters and tanks – measured temperature, target and setpoint, each with its own label.
     Target: what the room should have now (tank: the nominal temperature). Setpoint: what the device is
     set to – higher than the target while heat is stored or the regulator corrects. */
  _tempsHtml(a, ctrl) {
    const t = a.device_type;
    if (!["climate_heating", "climate_hotwater"].includes(t)) return "";
    const heat = t === "climate_heating", floor = heat && a.floor_sensor_mode;
    const air = pcNum(a.air_temp);              // 2.22.0: floor heating – the room air next to the floor reading
    const own = pcNum(ctrl?.attributes?.current_temperature);
    // 2.24.0: a heater's external room (or floor) sensor is what the plan and the regulator use –
    // shown first, live from HA; the device's own reading next to it
    const roomId = heat ? this._ents().room_temp : null;
    const ext = roomId && roomId !== this._controlId() ? (this._num(roomId) ?? pcNum(a.current_temp)) : null;
    const cur = ext ?? own ?? pcNum(a.current_temp);
    const deg = (v) => `${v.toFixed(1)} °C`;
    const cells = [];
    // 2.30.3: the tile opens the entity its value comes from; a note with its own entity opens that one
    const add = (cls, label, value, notes, id) => cells.push(`<div class="tc ${cls}"${this._mi(id)}><span class="tl">${label}</span><b>${value}</b>${notes.filter(([n]) => n).map(([n, nid]) => `<small${this._mi(nid, true)}>${n}</small>`).join("")}</div>`);
    const e = this._ents();
    if (cur !== null) add("act", !heat ? "Water now" : floor ? "Floor now" : "Room now", deg(cur), [
      [ext !== null && own !== null && Math.abs(own - ext) >= 0.05 ? `device reads ${deg(own)}` : "", this._controlId()],
      [air !== null ? `air ${deg(air)}` : "", e.air_temp]],
      ext !== null ? roomId : own !== null ? this._controlId() : heat ? roomId : e.water_temp);
    if (a.committed) {
      const tgt = heat ? pcNum(a.target_now) ?? pcNum((a.target_24h || [])[0]) : pcNum(this._val("nominal", a.nominal_temp));
      const min = heat ? null : pcNum(a.min_temp);
      if (tgt !== null) add("tgt", "Target", deg(tgt), [[min !== null ? `at least ${deg(min)}` : "", e.min_temp]], this._targetId(a, tgt));
    }
    const sp = pcNum(ctrl?.attributes?.temperature);
    if (sp !== null) add("set", "Setpoint", ctrl.state === "off" ? "Off" : deg(sp), [[ctrl.state === "off" ? "" : "on the device"]], ctrl.entity_id);
    return cells.length ? `<div class="temps">${cells.join("")}</div>` : "";
  }

  /* 2.29.3: which outdoor temperature a cable without a pipe sensor uses, and what the wind makes of it */
  _pipeOutdoor(a, te, w) {
    const out = pcNum(a.pipe_out_c), src = { weather: "weather", sensor: "outdoor sensor", own: "own outdoor sensor" }[a.pipe_out_source];
    const t = out === null ? "outdoor temperature unknown" : `${out.toFixed(1)} °C outside${src ? ` (${src})` : ""}`;
    const wind = w && te !== null && out !== null && Math.abs(te - out) >= 0.05 ? `, counts as ${te.toFixed(1)} °C with ${w.toFixed(0)} m/s wind` : "";
    return `${t}${wind}`;
  }

  _distDetail(a) {
    const s = a.ui_status;
    const nxt = a.next_action;
    if (s === "running") return pcNum(a.lent_kw) > 0 ? `planned now · lends ${pcNum(a.lent_kw).toFixed(1)} kW` : "planned now";
    if (s === "lent") return `lends ${(pcNum(a.lent_kw) || pcNum(a.allocated_kw) || 0).toFixed(1)} kW to others`;
    if (s === "waiting") return nxt ? `next ${pcHHMM(new Date(nxt.start))}` : "nothing planned";
    if (s === "blocked") return "planned · waiting for capacity";
    if (s === "shedding") return "cut back to stay within limits";
    if (s === "priority_now") return "overrides plan";
    return "not controlled";
  }

  _distHtml(a) {
    if (!this._config.show_distribution || this._ctl(a)) return "";
    const key = a.committed ? (a.ui_status || "waiting") : "manual";
    let st = PC_STATUS[key] || PC_STATUS.waiting;
    if (a.device_type === "simple_appliance") {
      st = { label: a.running ? "Running" : "Off", pulse: !!a.running,
        color: a.running ? "var(--success-color, #43a047)" : "var(--secondary-text-color, #9b9b9b)" };
    }
    if (a.device_type === "appliance") {
      const c = a.appliance_state_class;
      st = { label: PC_APPL_STATE[c] || "Off / ready", pulse: c === "running",
        color: c === "running" ? "var(--success-color, #43a047)" : c === "delayed" ? "var(--info-color, #039be5)" : "var(--secondary-text-color, #9b9b9b)" };
    }
    const L = this._live(a), live = L.kw, est = !["measured", "measured_current", "off"].includes(L.src);
    const alloc = pcNum(a.allocated_kw) ?? 0, nom = Math.max(0.1, pcNum(a.nominal_kw) ?? 1);
    const kw = key === "manual"
      ? `<span class="kw"${L.src === "measured" ? this._mi(this._powerId(L.src)) : ""}>${L.src === "measured" ? `${live.toFixed(2)} kW measured` : "no power sensor"}</span>`
      : (alloc <= 0 && live <= 0.01) ? "" : `<span class="kw"${this._mi(this._powerId(L.src)).replace("Show history", `Power now (${this._srcText(L.src)}) / power granted by the distribution`)}>${live.toFixed(2)}${est ? "*" : ""} / ${alloc.toFixed(1)} kW</span>`;
    const meter = key === "manual" || alloc <= 0 ? "" :
      `<div class="meter"><i style="width:${Math.min(100, (alloc / nom) * 100)}%;background:color-mix(in srgb, ${st.color} 30%, transparent)"></i><i style="width:${Math.min(100, (live / nom) * 100)}%;background:${st.color}"></i></div>`;
    const detail = a.device_type === "appliance" ? pcEsc(a.program_name || a.program || "") : this._distDetail({ ...a, ui_status: key });
    return `<div style="--s:${st.color}"><div class="dist${st.pulse ? " pulse" : ""}" role="status"><span class="d"></span><b${key === "manual" ? "" : this._mi(this._ents().pc_status)}>${st.label}</b><span class="dt">${detail}</span>${kw}</div>${meter}</div>`;
  }

  _nextText(a) {
    const n = a.next_action;
    const t = a.device_type;
    const span = n ? `<b>${pcHHMM(new Date(n.start))}–${pcHHMM(new Date(n.end))}</b>` : "";
    const sp = n && pcNum(n.setpoint) !== null ? ` · setpoint <b>${Number(n.setpoint).toFixed(1)} °C</b>` : "";
    if (t === "switch") {
      const done = pcNum(a.runtime_today_h) ?? 0, req = pcNum(this._val("runtime", a.runtime_required_h)) ?? 0;
      return `Runtime today <b>${done.toFixed(1)} of ${req.toFixed(0)} h</b>${n ? ` · ${n.running_now ? "running until" : "next"} ${n.running_now ? `<b>${pcHHMM(new Date(n.end))}</b>` : span}` : ""}`;
    }
    if (t === "pipe_heating") {      // 2.25.0
      const lim = (n, m) => `${n ?? 0}${m ? ` of ${m}` : ""}`;
      const byLim = pcNum(a.pipe_limiter_day) ?? 0;      // 2.30.2: the limiter's switchings are not counted
      const sw = `planned switchings ${lim(a.pipe_switches_hour, a.pipe_max_switch_hour)} this hour · ${lim(a.pipe_switches_day, a.pipe_max_switch_day)} today${byLim ? ` (+${byLim} by the limiter, not counted)` : ""}`;
      const back = a.pipe_back_at ? new Date(a.pipe_back_at) : null;
      const cut = back ? `<b>Paused by the limiter</b> – on again ${back > new Date() ? `at <b>${pcHHMM(back)}</b> at the earliest` : "when there is room"} · ` : "";
      const warn = a.pipe_critical ? `<b>Below ${pcNum(a.pipe_critical_c)} °C</b> · ` : a.pipe_held ? `<b>Held ${pcEsc(a.pipe_held)} – switching limit</b> · ` : cut;
      if (a.pipe_mode === "thermostat") return `${warn}Thermostat: on below <b>${pcNum(a.pipe_on_c)} °C</b>, off above <b>${pcNum(a.pipe_off_c)} °C</b> · ${sw}`;
      const nc = a.pipe_next_change ? ` · ${a.pipe_want_on ? "off" : "on"} at <b>${pcHHMM(new Date(a.pipe_next_change))}</b>` : "";
      const bl = pcNum(a.pipe_block_min), owed = pcNum(a.pipe_owed_h) ?? 0;      // 2.30.1
      const len = bl ? ` in blocks of ${bl < 100 ? `${bl} min` : `${(bl / 60).toFixed(1)} h`} or more` : "";
      const late = owed >= 1 ? ` · <b>${owed.toFixed(1)} h behind</b> (will be made up)` : "";
      return `${warn}On today <b>${(pcNum(a.runtime_today_h) ?? 0).toFixed(1)} h</b> · needs <b>${(pcNum(a.pipe_hours_per_day) ?? 0).toFixed(1)} h/day</b>${len}${late}${nc} · ${sw}`;
    }
    if (t === "ev_charger") {
      const fin = a.deadline_enabled !== false && a.finish_by ? ` · ready <b>${pcWhen(new Date(a.finish_by))}</b>` : " · no deadline (cheapest, as soon as sensible)";
      const pf = a.planned_finish ? new Date(a.planned_finish) : null;
      const done = pf ? ` · done ≈ <b>${pf.toDateString() === new Date().toDateString() ? "" : `${pf.toLocaleDateString(undefined, { weekday: "short" })} `}${pcHHMM(pf)}</b>${a.planned_target_reached === false ? " (target not reached)" : ""}` : "";
      // 2.28.0: cabin preheating, the car's own charge timer, and a car that is not home
      const pre = a.preheating ? `<b>Preheating now</b>${a.preheat_until ? ` until <b>${pcHHMM(new Date(a.preheat_until))}</b>` : ""} · ` : "";
      const warm = !a.preheating && a.preheat_ready ? ` · warm at <b>${pcWhen(new Date(a.preheat_ready))}</b>` : "";
      const tmr = a.car_timer ? ` · car's timer <b>${pcEsc(a.car_timer)}</b>` : "";
      if (a.car_home === false) return `The car is not at home – no charging or preheating`;
      if (!n) return `${pre}No charging planned${fin}${tmr}${warm}`;
      return `${pre}${n.running_now ? "Charging now until" : "Charging"} ${n.running_now ? `<b>${pcHHMM(new Date(n.end))}</b>` : span}${done}${fin}${tmr}${warm}`;
    }
    let leg = "";
    if (t === "climate_hotwater" && Array.isArray(a.legionella_hours) && a.legionella_hours.length && a.plan_start) {
      const d = new Date(new Date(a.plan_start).getTime() + a.legionella_hours[0] * 3600e3);
      if (d > new Date()) leg = ` · legionella <b>${d.toLocaleDateString(undefined, { weekday: "short" })} ${pcHHMM(d)}</b>`;
    }
    if (!n) return `Nothing planned in the next 72 h${leg}`;
    if (n.running_now) return `Heating now until <b>${pcHHMM(new Date(n.end))}</b>${sp}${leg}`;
    return `Next heat ${span}${sp}${leg}`;
  }

  _stripHtml(a) {
    if (!this._config.show_plan) return "";
    const forecast = !a.committed;
    if (forecast && !a.forecast_only) return "";
    const plan = (a.plan_24h || []).map((v) => pcNum(v) ?? 0);
    if (!plan.length) return "";
    const sp = (a.setpoint_24h || []).map(pcNum);
    const hasSp = !forecast && ["climate_heating", "climate_hotwater"].includes(a.device_type) && sp.some((v) => v !== null);
    const start = a.window_start ? new Date(a.window_start) : new Date();
    const step = (m) => (m <= 1 ? 0.25 : m <= 3 ? 0.5 : m <= 8 ? 1 : 2);
    const mx = Math.max(...plan, 0.2);
    const top = Math.ceil(mx / step(mx)) * step(mx);
    const W = 300, H = 62, R = hasSp ? 30 : 4, L = 30, iw = W - L - R, bw = iw / plan.length;
    let o = `<line x1="${L}" x2="${L + iw}" y1="${H - 0.5}" y2="${H - 0.5}" class="ax"/><line x1="${L}" x2="${L + iw}" y1="1" y2="1" class="gl"/>`;
    o += `<text x="${L - 4}" y="9" class="tl" text-anchor="end">${top.toFixed(top < 1 ? 2 : 1)}</text><text x="${L - 4}" y="${H - 2}" class="tl" text-anchor="end">0</text>`;
    plan.forEach((v, i) => {
      const h = Math.max(v > 0.01 ? 2 : 1, (v / top) * (H - 3));
      o += `<rect x="${L + i * bw + bw * 0.12}" y="${H - h}" width="${bw * 0.76}" height="${h}" rx="1" class="b${i === 0 ? " now" : ""}" style="opacity:${v > 0.01 ? (forecast ? 0.45 : 0.9) : 0.2}"/>`;
    });
    // 2.15.0: expected room temperature (heating) as a dashed line on the same °C axis
    const pt = hasSp && a.device_type === "climate_heating" ? (a.predicted_temp_24h || []).map(pcNum).slice(0, plan.length) : [];
    const hasPt = pt.some((v) => v !== null);
    // 2.16.0: the target temperature (comfort / eco / out-of-town) next to the planned setpoint
    const tg = hasSp && a.device_type === "climate_heating" ? (a.target_24h || []).map(pcNum).slice(0, plan.length) : [];
    const hasTg = tg.some((v) => v !== null);
    this._strip = { plan, sp: hasSp ? sp : null, pt: hasPt ? pt : null, tg: hasTg ? tg : null, start, L, bw, W, n: plan.length, forecast };
    if (hasSp) {
      const vals = sp.filter((v) => v !== null).concat(hasPt ? pt.filter((v) => v !== null) : [], hasTg ? tg.filter((v) => v !== null) : []);
      const lo = Math.floor(Math.min(...vals) - 0.5), hi = Math.ceil(Math.max(...vals) + 0.5);
      const yOf = (v) => H - ((v - lo) / (hi - lo)) * (H - 4) - 2;
      let d = "";
      sp.forEach((v, i) => { if (v === null) return; const y = yOf(v); d += `${d ? "L" : "M"}${L + i * bw},${y}L${L + (i + 1) * bw},${y}`; });
      if (hasTg) {
        let g = "";
        tg.forEach((v, i) => { if (v === null) return; const y = yOf(v); g += `${g ? "L" : "M"}${L + i * bw},${y}L${L + (i + 1) * bw},${y}`; });
        o += `<path d="${g}" class="tgl"/>`;
      }
      o += `<path d="${d}" class="spl"/><text x="${W - 1}" y="9" class="tl" text-anchor="end">${hi}°</text><text x="${W - 1}" y="${H - 2}" class="tl" text-anchor="end">${lo}°</text>`;
      if (hasPt) {
        // value at the END of each hour -> drawn at the hour's right edge, starting from now
        let e = "";
        pt.forEach((v, i) => { if (v === null) return; e += `${e ? "L" : `M${L},${yOf(v)}L`}${L + (i + 1) * bw},${yOf(v)}`; });
        o += `<path d="${e}" class="ptl"/>`;
      }
    }
    o += `<line class="cur" x1="0" x2="0" y1="0" y2="${H}" style="opacity:0"/>`;
    const labels = [0, 6, 12, 18, 24].map((h) => (h === 0 ? "Now" : pcHHMM(new Date(start.getTime() + h * 3600e3))));
    const kind = a.heater_kind ? ` · ${a.heater_kind === "stepless" ? "stepless" : "on/off"}` : "";
    const legend = `<span><i class="lb"></i>kWh per hour${forecast ? " · forecast (not controlled)" : " · planned"}${kind}</span>${hasTg ? `<span><i class="lt"></i>target °C</span>` : ""}${hasSp ? `<span><i class="ll"></i>${hasTg ? "planned setpoint" : "setpoint"} °C</span>` : ""}${hasPt ? `<span><i class="lp"></i>expected room °C</span>` : ""}`;
    return `<div class="strip"><div class="sh">${legend}</div><b class="tipv" role="status" aria-live="polite" hidden></b>
      <svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Planned kWh per hour, next 24 hours" data-act="strip">${o}</svg>
      <div class="sl" style="padding-left:${(L / W) * 100}%;padding-right:${(R / W) * 100}%">${labels.map((l) => `<span>${l}</span>`).join("")}</div>
      <div class="nxt"${this._mi(this._ents().plan)}>${forecast ? this._forecastText(a, plan) : this._nextText(a)}</div></div>`;
  }

  _evLive(a) {
    const e = this._ents(), st = e.connector_status && this._hass.states[e.connector_status];
    const status = st && !["unknown", "unavailable"].includes(st.state) ? (a.connector_status === st.state ? a.connector_status_text : pcTitle(st.state)) : a.connector_status_text;
    return { status, ic: this._num(e.charging_current), io: this._num(e.offered_current) ?? pcNum(a.offered_current_a),
      session: this._num(e.session_energy) ?? pcNum(a.session_energy_kwh), limit: this._num(e.car_current_limit) ?? pcNum(a.car_current_limit_a) };
  }

  _evSummary(a) {
    const v = this._evLive(a), L = this._live(a), parts = [];
    if (v.status) parts.push(v.status);
    const amps = v.ic ?? v.io;
    if (amps !== null) parts.push(`${amps.toFixed(1)} A`);
    parts.push(`${L.kw.toFixed(2)} kW${["measured", "measured_current", "off"].includes(L.src) ? "" : "*"}`);
    if (v.session !== null) parts.push(`${v.session.toFixed(2)} kWh`);
    return parts.join(" · ");
  }

  _evInfo(a) {
    const v = this._evLive(a), L = this._live(a), rows = [], e = this._ents();
    if (v.status) rows.push(["Connector", v.status, e.connector_status]);
    if (v.ic !== null) rows.push(["Charging current (measured)", `${v.ic.toFixed(1)} A`, e.charging_current]);
    if (v.io !== null) rows.push(["Current offered to car", `${v.io.toFixed(0)} A`, e.offered_current]);
    if (pcNum(a.commanded_current_a) !== null) rows.push(["Current set by Power Controller", `${pcNum(a.commanded_current_a).toFixed(0)} A`]);
    if (v.limit !== null) rows.push(["Car current limit", `${v.limit.toFixed(0)} A`, e.car_current_limit]);
    rows.push([`Power (${this._srcText(L.src)})`, `${L.kw.toFixed(2)} kW`, this._powerId(L.src)]);
    if (a.car_home === true || a.car_home === false) rows.push(["Car", a.car_home ? "at home" : "not at home", e.car_location]);
    if (a.car_timer) rows.push(["Car's own charge timer", a.car_timer, e.car_timer]);
    if (pcNum(a.car_outdoor_c) !== null) rows.push(["Outdoor temperature (car)", `${pcNum(a.car_outdoor_c).toFixed(1)} °C`, e.car_outdoor]);
    if (pcNum(a.preheat_kw) !== null) rows.push(["Preheating power (expected)", `${pcNum(a.preheat_kw).toFixed(1)} kW${a.preheat_learned ? ` · learned from ${a.preheat_learned}` : ""}`]);
    if (v.session !== null) rows.push(["Energy this session", `${v.session.toFixed(2)} kWh`, e.session_energy]);
    if (Array.isArray(a.opt_current_a) && a.opt_current_a.length === 2) rows.push(["Optimal current", `${a.opt_current_a[0]}–${a.opt_current_a[1]} A`]);
    // 2.24.0: the last starts / pauses / resumes with the reason Power Controller had
    const ev = Array.isArray(a.ev_events) ? a.ev_events.slice(-6).reverse() : [];
    const evh = ev.length ? `<div class="gv evi evlog">${ev.map((x) => { const t = new Date(x.ts);
      return `<span>${pcEsc(`${t.toDateString() === new Date().toDateString() ? "" : `${t.toLocaleDateString(undefined, { weekday: "short" })} `}${pcHHMM(t)} ${x.kind}`)}</span><b>${pcEsc(x.reason || "")}</b>`; }).join("")}</div>` : "";
    return `<div class="gv evi">${rows.map(([k, val, id]) => `<span>${pcEsc(k)}</span><b${this._mi(id)}>${pcEsc(val)}</b>`).join("")}</div>${evh}`;
  }

  /* 2.27.0: the tank has been hot enough within the normal interval between two legionella cycles –
     by a planned cycle or by normal operation */
  _legionellaHtml(a) {
    if (a.device_type !== "climate_hotwater") return "";
    // 2.30.0: always green or red. Green to the end of day 7 (the day a new cycle runs), then red
    const d = a.legionella_last_ok ? new Date(a.legionella_last_ok) : null, bad = !!a.legionella_overdue;
    const what = `Legionella criteria (${pcNum(a.legionella_temp_c) ?? 70} °C for ${pcNum(a.legionella_hold_min) ?? 120} min)`;
    let txt;
    if (d) {
      const h = Math.max(0, Math.floor((Date.now() - d.getTime()) / 3600e3)), days = Math.floor(h / 24);
      const ago = h < 1 ? "less than an hour ago" : `${[days ? `${days} day${days > 1 ? "s" : ""}` : "", h % 24 ? `${h % 24} h` : ""].filter(Boolean).join(" ")} ago`;
      txt = `${what} last met ${ago} (${d.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" })} ${pcHHMM(d)})`;
      if (!a.legionella_ok && !bad) txt += " – time for a new cycle";
    } else txt = `${what} not met yet${bad ? "" : " – the first cycle is due"}`;
    if (bad && a.legionella_seen === false) txt += " – not committed and no water thermometer, so Power Controller cannot tell";
    return `<span class="leg${bad ? " bad" : ""}" role="img" aria-label="${pcEsc(txt)}" title="${pcEsc(txt)}"><ha-icon icon="mdi:shield-${bad ? "alert" : "check"}"></ha-icon></span>`;
  }

  /* sensor problems of other device types (e.g. water heater sensor dead / hot-water safe mode) */
  _devWarnHtml(a) {
    const w = Array.isArray(a.device_warnings) ? a.device_warnings : [];
    if (!w.length) return "";
    return `<div class="evwarn" role="alert" style="margin:0 16px 8px"><ha-icon icon="mdi:alert-outline"></ha-icon><div>${w.map((m) => `<div>${pcEsc(m)}</div>`).join("")}</div></div>`;
  }

  /* disagreement between connector status and measurements (from the coordinator, shown after 2 min) */
  _evWarnHtml(a) {
    const w = Array.isArray(a.ev_warnings) ? a.ev_warnings : [];
    if (!w.length) return "";
    return `<div class="evwarn" role="alert"><ha-icon icon="mdi:alert-outline"></ha-icon><div>${w.map((m) => `<div>${pcEsc(m)}</div>`).join("")}</div></div>`;
  }

  /* the sensors chosen in the configuration, with their current values (live from HA) */
  _evSensors(a) {
    const e = this._ents();
    const list = [["Connector status", e.connector_status], ["Power", e.power], ["Charging current", e.charging_current],
      ["Current offered to car", e.offered_current], ["Energy this session", e.session_energy], ["Battery SoC", e.soc],
      ["Car's target SoC", a.target_soc_source === "car" ? e.target_soc : null], ["Car current limit", e.car_current_limit],
      ["Plugged in", e.connected], ["Charge switch", e.charge_switch], ["Transaction ID", e.transaction],
      ["Availability switch", e.availability_switch], ["Car's location", e.car_location], ["Car's outdoor temperature", e.car_outdoor],
      ["Car's charge timer", e.car_timer], ["Timer start", e.car_timer_start], ["Timer stop", e.car_timer_stop],
      ["Car's climate", e.car_climate], ["Climate request", e.car_climate_request], ["Climate time remaining", e.car_climate_left]].filter(([, id]) => id);
    if (!list.length) return "";
    const fmt = (st) => {
      if (!st) return ["not found", true];
      if (["unavailable", "unknown"].includes(st.state)) return [st.state, true];
      if (this._hass.formatEntityState) return [this._hass.formatEntityState(st), false];
      const u = st.attributes?.unit_of_measurement;
      return [`${st.state}${u ? ` ${u}` : ""}`, false];
    };
    const rows = list.map(([lbl, id]) => {
      const [val, bad] = fmt(this._hass.states[id]);
      return `<button type="button" class="sens" data-act="moreid" data-id="${pcEsc(id)}" title="Open ${pcEsc(lbl)}">
        <span>${pcEsc(lbl)}</span><b class="${bad ? "bad" : ""}">${pcEsc(val)}</b></button>`;
    }).join("");
    return `<div class="sensh">Sensors in the configuration · value now</div><div class="sensl">${rows}</div>`;
  }

  _detailsOpen() { try { return localStorage.getItem(`pc-card-details:${this._config.entity}`) === "1"; } catch (_) { return false; } }

  /* Friendly state only (2.15.0): the class text, plus the device's own state when it says more
     (e.g. "Off / ready · Pause"). Raw Home Connect keys are never shown. */
  _applState(a) {
    const base = PC_APPL_STATE[a.appliance_state_class] || "–";
    const own = a.appliance_state;
    if (!own || /\.|EnumType/.test(own)) return base;
    const same = base.toLowerCase().replace(/ /g, "").includes(own.toLowerCase().replace(/ /g, "")) || ["ready", "inactive", "run", "finished"].includes(own.toLowerCase());
    return same ? base : `${base} · ${own}`;
  }

  _when(iso) {
    const d = new Date(iso), now = new Date();
    const day = d.toDateString() === now.toDateString() ? "" : `${d.toLocaleDateString(undefined, { weekday: "short" })} `;
    return `${day}${pcHHMM(d)}`;
  }

  // ------------------------------------------------------------------ dishwasher / washer controls (2.31.0)
  /* what the machine offers, when Power Controller can start it and the card shows the controls */
  _ctl(a = this._attrs()) { return a?.device_type === "appliance" && this._config.show_controls !== false ? a.control : null; }

  /* the household's choices on this card until the program is started; the program follows the machine again
     when another one is chosen there */
  _ap(c) {
    const m = this._apSt || (this._apSt = { program: null, base: null, when: c.delay ? "cheapest" : "now", time: "06:00", pick: "finish_at",
      done_by: "", awake_only: true, options: {}, edit: false, manage: false, bname: "", err: "", busy: false });
    if (m.program && c.selected !== m.base) { m.program = null; m.base = null; }
    return m;
  }

  _apRequest(a, c) {
    const m = this._ap(c), when = m.when === "pick" ? m.pick : m.when;
    return { device_id: a.entry_id, when, options: { ...m.options }, ...(m.program || c.selected ? { program: m.program || c.selected } : {}),
      ...(when === "start_at" || when === "finish_at" ? { time: m.time } : {}),
      ...(when === "cheapest" ? { awake_only: m.awake_only, ...(m.done_by ? { done_by: m.done_by } : {}) } : {}) };
  }

  /* start, finish and cost from Power Controller: again when something is changed, and every minute */
  _apPreview(a, c) {
    const req = this._apRequest(a, c);
    if (!req.program || !this._hass.callWS) return;
    const key = JSON.stringify([req, c.dials.map((d) => this._st(d.entity)?.state), Math.floor(Date.now() / 60000)]);
    if (key === this._pvKey) return;
    this._pvKey = key;
    this._hass.callWS({ type: "power_controller/appliance_preview", ...req })
      .then((res) => res, (err) => ({ bars: [], error: err?.message || String(err) }))
      .then((res) => { if (this._pvKey !== key) return; this._pv = res; this._redraw(); });
  }

  _redraw() { this._sig = ""; if (this._hass) this.hass = this._hass; }

  async _apCall(service, data, after) {
    const m = this._apSt;
    if (!m || m.busy) return;
    m.busy = true; m.err = ""; m.stop = 0; this._redraw();
    try { await this._hass.callService("power_controller", service, { device_id: this._attrs().entry_id, ...data }); if (after) after(m); }
    catch (err) { m.err = err?.message || String(err); }
    m.busy = false; this._pvKey = null; this._redraw();
  }

  _apAct(v, id) {
    const a = this._attrs(), c = this._ctl(a); if (!c) return;
    const m = this._ap(c);
    const reset = (x) => { x.edit = false; x.manage = false; x.options = {}; x.program = null; };
    if (v === "start") { const { device_id: _d, ...req } = this._apRequest(a, c); this._apCall("appliance_start", req, reset); }
    else if (v === "button") this._apCall("appliance_start", { button: id }, reset);
    else if (v === "startnow") this._apCall("appliance_start", { program: a.program_base || c.selected, when: "now" }, reset);
    else if (v === "cancel" || v === "pause" || v === "resume") this._apCall("appliance_command", { action: v === "cancel" ? "stop" : v }, reset);
    else if (v === "stop") {
      // stopping a running program is not undone: the button asks once
      if (m.stop && Date.now() - m.stop < 6000) { this._apCall("appliance_command", { action: "stop" }, reset); return; }
      m.stop = Date.now(); setTimeout(() => this._redraw(), 6100); this._redraw();
    } else if (v === "save") {
      const name = (m.bname || "").trim() || this._apName(a, c);
      const { device_id: _d, ...req } = this._apRequest(a, c);
      this._apCall("appliance_button", { action: "save", name, ...req }, (x) => { x.manage = false; x.bname = ""; });
    } else if (v === "delete") this._apCall("appliance_button", { action: "delete", name: id });
    else {
      if (v === "when") m.when = id;
      else if (v === "pick") m.pick = id;
      else if (v === "edit") { m.edit = true; m.program = a.program_base || null; m.base = c.selected; }
      else if (v === "back") m.edit = false;
      else if (v === "manage") m.manage = !m.manage;
      else if (v === "opt") m.options = { ...m.options, [id]: !(id in m.options ? m.options[id] : this._st(id)?.state === "on") };
      else if (v === "live") { this._toggle(id); return; }
      m.err = ""; this._redraw();
    }
  }

  _apChange(key, el) {
    const a = this._attrs(), c = this._ctl(a); if (!c) return;
    const m = this._ap(c);
    if (key === "program") {
      m.program = el.value; m.base = c.selected; m.options = {};
      // the machine then tells which temperatures and options belong to the program
      if (c.live_choices && !c.blocked && !m.edit) {
        Promise.resolve(this._hass.callService("select", "select_option", { entity_id: c.program_entity, option: el.value })).catch(() => { /* sent with the start instead */ });
      }
    } else if (key === "awake") m.awake_only = el.checked;
    else if (key === "time" || key === "done_by") m[key] = el.value;
    else m.options = { ...m.options, [key]: el.value };
    m.err = ""; this._redraw();
  }

  _apName(a, c) {
    const req = this._apRequest(a, c), prog = (c.programs.find(([k]) => k === req.program) || [])[1] || "Program";
    return `${prog} · ${{ now: "now", cheapest: req.done_by ? `cheapest before ${req.done_by}` : "cheapest", start_at: `start ${req.time}`, finish_at: `done ${req.time}` }[req.when]}`.slice(0, 40);
  }

  _hm(h) { const t = Math.round(h * 60); return `${t >= 60 ? `${Math.floor(t / 60)} h ` : ""}${t % 60 || t < 60 ? `${t % 60} min` : ""}`.trim(); }

  _apBadge(a) {
    const c = a.control, cls = a.appliance_state_class;
    if (!c) return `<span class="badge ro">${pcEsc(PC_APPL_STATE[cls] || "Read only")}</span>`;
    const [text, k] = c.offline ? ["No contact", "amb"] : c.pending ? ["Sending", "inf"] : c.attention ? ["Needs you", "amb"] : c.paused ? ["Paused", "amb"]
      : cls === "running" ? ["Running", "inf"] : cls === "delayed" ? ["Waiting", ""] : c.blocked ? ["Not ready", "amb"] : cls === "finished" ? ["Finished", "ok"] : ["Ready", "ok"];
    return `<span class="badge ro st ${k}">${text}</span>`;
  }

  _apTiles(list) {
    return `<div class="temps tiles">${list.filter(Boolean).map(([l, v, id]) => `<div class="tc"${this._mi(id)}><span class="tl">${l}</span><b>${v}</b></div>`).join("")}</div>`;
  }

  _apSelect(key, label, value, options, dis = "") {
    return `<label class="fld"><span>${pcEsc(label)}</span><select data-act="apf" data-key="${pcEsc(key)}" ${dis}>${options.map(([v, n]) => `<option value="${pcEsc(v)}" ${v === value ? "selected" : ""}>${pcEsc(n)}</option>`).join("")}</select></label>`;
  }

  _apBars(m, pv) {
    const bars = pv.bars || []; if (!bars.some((b) => b.price !== null)) return "";
    const max = Math.max(0.01, ...bars.map((b) => b.price || 0));
    const from = pv.start_at ? new Date(pv.start_at).getTime() : null, to = pv.finish_at ? new Date(pv.finish_at).getTime() : null;
    const cells = bars.map((b) => {
      const t = new Date(b.t).getTime(), run = from !== null && t + 3600e3 > from && t < to;
      const quiet = m.when === "cheapest" && m.awake_only && !b.awake;
      return `<i class="${run ? "run" : quiet ? "qt" : ""}" style="height:${Math.max(4, ((b.price || 0) / max) * 100).toFixed(0)}%" title="${pcHHMM(new Date(t))} · ${b.price === null ? "no price" : `${b.price.toFixed(2)} kr/kWh`}"></i>`;
    }).join("");
    const ticks = [0, 6, 12, 18, 24].map((i) => new Date(new Date(bars[0].t).getTime() + i * 3600e3).getHours());
    return `<div class="pb" role="img" aria-label="Price per hour for the next 24 hours, with the run marked">${cells}</div>
      <div class="pbt">${ticks.map((h) => `<span>${String(h).padStart(2, "0")}</span>`).join("")}</div>`;
  }

  _apReady(a, c, m) {
    const pv = this._pv || {}, req = this._apRequest(a, c), dis = m.busy ? "disabled" : "", f = [];
    const blocked = !!c.blocked, when = m.when;
    if (!m.edit && (c.buttons.length || m.manage)) {
      f.push(`<div class="qb">${c.buttons.map((b) => (m.manage
        ? `<button type="button" class="del" data-act="ap" data-v="delete" data-id="${pcEsc(b.id)}" ${dis} aria-label="Delete ${pcEsc(b.name)}"><span>${pcEsc(b.name)}</span><ha-icon icon="mdi:delete-outline"></ha-icon></button>`
        : `<button type="button" data-act="ap" data-v="button" data-id="${pcEsc(b.id)}" ${dis || (blocked ? "disabled" : "")}><ha-icon icon="mdi:play-circle-outline"></ha-icon><span>${pcEsc(b.name)}</span></button>`)).join("")}</div>`);
    }
    f.push(this._apSelect("program", c.kind === "dishwasher" ? "Program" : "Program / cycle", req.program, req.program ? c.programs : [["", "Choose a program"], ...c.programs], dis));
    const dials = c.dials.map((d) => {
      const st = this._st(d.entity), opts = st?.attributes?.options || d.options.map(([v]) => v);
      const name = (v) => (d.options.find(([x]) => x === v) || [])[1] || this._hass.formatEntityState?.(st, v) || v;
      const val = d.key in m.options ? m.options[d.key] : st?.state ?? d.value;
      return opts.length ? this._apSelect(d.key, d.name, val, opts.map((v) => [v, name(v)]), dis) : "";
    }).filter(Boolean);
    if (dials.length) f.push(`<div class="dials">${dials.join("")}</div>`);
    const tog = c.toggles.filter((t) => !t.now);
    if (tog.length) {
      f.push(`<div class="chips">${tog.map((t) => { const on = t.entity in m.options ? m.options[t.entity] : this._st(t.entity)?.state === "on";
        return `<button type="button" class="chip2 big" aria-pressed="${on}" data-act="ap" data-v="opt" data-id="${pcEsc(t.entity)}" ${dis}>${pcEsc(t.name)}</button>`; }).join("")}</div>`);
    }
    const ca = pv.kwh_known ? "" : "≈ ", ha = pv.hours_known ? "" : "≈ ";
    if (pcNum(pv.kwh) !== null) f.push(this._apTiles([["Energy", `${ca}${pv.kwh.toFixed(2)} kWh`], ["Time", `${ha}${this._hm(pv.hours)}`], pcNum(pv.cost) !== null ? ["Cost", `${ca}${pv.cost.toFixed(2)} kr`] : null]));
    if (c.delay) {
      f.push(`<div class="seg" role="group" aria-label="When to start">${[["now", "Now"], ["cheapest", "Cheapest"], ["pick", "Pick time"]].map(([k, t]) => `<button type="button" class="txt" aria-pressed="${when === k}" data-act="ap" data-v="when" data-id="${k}" ${dis}>${t}</button>`).join("")}</div>`);
      if (when === "cheapest") {
        f.push(`<div class="row2"><label class="fld"><span>Done by (optional)</span><input type="time" data-act="apf" data-key="done_by" value="${pcEsc(m.done_by)}" ${dis}></label>
          <label class="chk"><input type="checkbox" data-act="apf" data-key="awake" ${m.awake_only ? "checked" : ""} ${dis}><span>Only while someone is home and awake</span></label></div>`);
      } else if (when === "pick") {
        f.push(`<div class="row2"><div class="seg" role="group" aria-label="The time is">${[["start_at", "Start at"], ["finish_at", "Done at"]].map(([k, t]) => `<button type="button" class="txt" aria-pressed="${m.pick === k}" data-act="ap" data-v="pick" data-id="${k}" ${dis}>${t}</button>`).join("")}</div>
          <label class="fld"><span>${m.pick === "start_at" ? "Start at" : "Done at"}</span><input type="time" data-act="apf" data-key="time" value="${pcEsc(m.time)}" ${dis}></label></div>`);
      }
    }
    const start = pv.start_at && !pv.error ? new Date(pv.start_at) : null, save = pcNum(pv.saving);
    const line = pv.error ? `<span class="bad">${pcEsc(pv.error)}</span>` : start ? `Runs <b>${pv.now ? "now" : this._when(pv.start_at)}–${pcHHMM(new Date(pv.finish_at))}</b>${save !== null && save >= 0.05 ? ` · saves ${save.toFixed(2)} kr` : ""}` : "";
    if (c.delay || line) f.push(`<div>${c.delay ? this._apBars(m, pv) : ""}<div class="pl">${line}</div></div>`);
    if (pcNum(pv.kwh) !== null && (!pv.kwh_known || !pv.hours_known)) f.push(`<div class="hint">≈ = a standard value until this program has been measured${pv.hours_known ? " (energy needs a power sensor)" : ""}.</div>`);
    const off = blocked || !start || m.busy;
    f.push(`<button type="button" class="go" data-act="ap" data-v="start" ${off ? "disabled" : ""}>${m.busy ? "Sending to the machine …" : !start || pv.now ? "Start now" : `Start at ${pcHHMM(start)}`}</button>`);
    if (m.edit) f.push(`<button type="button" class="lnk" data-act="ap" data-v="back" ${dis}>Keep the start as it is</button>`);
    else if (m.manage) {
      f.push(`<div class="mng"><label class="fld"><span>Name of the new button</span><input type="text" maxlength="40" data-act="apf" data-key="bname" value="${pcEsc(m.bname)}" placeholder="${pcEsc(this._apName(a, c))}" ${dis}></label>
        <button type="button" class="sec" data-act="ap" data-v="save" ${m.busy || !start ? "disabled" : ""}>Save</button></div>
        <button type="button" class="lnk" data-act="ap" data-v="manage">Done</button>`);
    } else f.push(`<button type="button" class="lnk" data-act="ap" data-v="manage" ${dis}>${c.buttons.length ? "Add or remove start buttons" : "Save these choices as a button"}</button>`);
    return f.join("");
  }

  _apWaiting(a, c, m) {
    const dis = m.busy ? "disabled" : "", at = a.start_at, stop = c.can.includes("stop");
    return `<div><div class="bigt"${this._mi(this._ents().appl_start_in)}>${at ? `Starts ${this._when(at)}` : "Waiting to start"}</div>
        <div class="sub2">${a.finish_at ? `Done ${this._when(a.finish_at)} · ` : ""}${pcEsc(a.program_name || a.program || "")}</div></div>
      ${this._apTiles([["Energy", `${c.kwh_known ? "" : "≈ "}${(pcNum(a.expected_kwh) ?? 0).toFixed(2)} kWh`], ["Time", this._hm(pcNum(a.expected_duration_h) ?? 0)], pcNum(c.cost) !== null ? ["Cost", `${c.kwh_known ? "" : "≈ "}${c.cost.toFixed(2)} kr`] : null])}
      ${c.pending ? `<div class="hint">Sent. Waiting for the machine to confirm it.</div>` : c.offline ? `<div class="hint">No contact with the machine now. The times are the ones it was given.</div>` : ""}
      ${stop ? `<div class="bts"><button type="button" class="pri" data-act="ap" data-v="startnow" ${dis || (c.pending || c.offline ? "disabled" : "")}>Start now</button>
        <button type="button" class="sec" data-act="ap" data-v="edit" ${dis || (c.pending || c.offline ? "disabled" : "")}>Change</button>
        <button type="button" class="sec red" data-act="ap" data-v="cancel" ${dis}>Cancel</button></div>` : `<div class="hint">Cancel or change the start on the machine.</div>`}`;
  }

  /* the limiters may pause this program, in the order of the distribution priority */
  _apLimiter(c) {
    const l = c.limiter;
    if (!l?.can || !this._ents().committed) return "";
    const note = !l.on ? "Off: the limiter never pauses this machine."
      : `Distribution priority ${l.priority}. Devices with a higher number are turned off first.${l.not_now ? ` Not now: ${l.not_now[0].toLowerCase()}${l.not_now.slice(1)}` : ""}`;
    return `<div class="lim"><button type="button" class="chip2 big" aria-pressed="${l.on}" data-act="commit"><ha-icon icon="mdi:pause-circle-outline"></ha-icon>May be paused by the limiter</button>
      <div class="hint">${pcEsc(note)}</div></div>`;
  }

  _apHeld(c) {
    const h = c.limiter?.held;
    if (c.limiter?.leave === "door" && c.paused) return `<div class="hint">The door was opened during the pause. Press Resume when the machine is ready.</div>`;
    if (!h) return "";
    return `<div class="hint held">Paused by the limiter since ${this._when(h.since)}: ${pcEsc(h.why)}. ${h.error ? `<b class="bad">It cannot go on by itself: ${pcEsc(h.error)}</b>`
      : h.state === "resuming" ? "It is starting again." : "It goes on by itself when there is room."}</div>`;
  }

  _apRunning(a, c, m) {
    const e = this._ents(), dis = m.busy ? "disabled" : "", pr = pcNum(a.progress), left = pcNum(a.remaining_h);
    const sub = [a.program_name || a.program, c.paused ? "" : c.phase].filter(Boolean).map(pcEsc).join(" · ");
    const now = c.toggles.filter((t) => t.now), ask = m.stop && Date.now() - m.stop < 6000, b = [];
    if (c.paused && c.can.includes("resume")) b.push(`<button type="button" class="pri" data-act="ap" data-v="resume" ${dis}>${c.limiter?.held ? "Resume now" : "Resume"}</button>`);
    else if (!c.paused && c.can.includes("pause")) b.push(`<button type="button" class="sec" data-act="ap" data-v="pause" ${dis}>Pause</button>`);
    if (c.can.includes("stop")) b.push(`<button type="button" class="sec red" data-act="ap" data-v="stop" ${dis}>${ask ? "Tap again to stop" : "Stop program"}</button>`);
    return `<div><div class="bigt"${this._mi(e.appl_finish_at || e.appl_remaining)}>${c.paused ? "Paused" : a.finish_at ? `Done ${this._when(a.finish_at)}` : "Running"}</div><div class="sub2">${sub}</div></div>${this._apHeld(c)}
      ${pr !== null ? `<div class="socb" role="img" aria-label="${pr.toFixed(0)} % done"><i style="width:${Math.min(100, Math.max(0, pr))}%"></i></div>` : ""}
      ${this._apTiles([left !== null ? ["Time left", this._hm(left)] : null, pr !== null ? ["Progress", `${pr.toFixed(0)} %`, e.appl_progress] : null,
        pcNum(c.run_kwh) !== null ? ["Used so far", `${c.run_kwh.toFixed(2)} kWh`, e.power] : ["Expected", `${c.kwh_known ? "" : "≈ "}${(pcNum(a.expected_kwh) ?? 0).toFixed(2)} kWh`]])}
      ${now.length ? `<div class="chips">${now.map((t) => `<button type="button" class="chip2 big" aria-pressed="${this._st(t.entity)?.state === "on"}" data-act="ap" data-v="live" data-id="${pcEsc(t.entity)}">${pcEsc(t.name)}</button>`).join("")}</div>` : ""}
      ${b.length ? `<div class="bts">${b.join("")}</div>` : ""}`;
  }

  _applianceControls(a, c) {
    const m = this._ap(c), cls = a.appliance_state_class;
    if (cls !== "delayed") m.edit = false;
    const ready = cls !== "running" && (cls !== "delayed" || m.edit);
    if (ready) this._apPreview(a, c);
    const say = (icon, text, role) => `<div class="evwarn"${role ? ` role="${role}"` : ""}><ha-icon icon="${icon}"></ha-icon><div>${pcEsc(text)}</div></div>`;
    const msg = m.err || (cls !== "running" ? c.error : "");
    return `<div class="feat">${msg ? say("mdi:alert-outline", msg, "alert") : ""}${ready && c.blocked ? say("mdi:hand-back-right-outline", c.blocked) : ""}${
      c.attention ? say("mdi:alert-outline", "The machine needs you: look at its display.") : ""}${
      ready ? this._apReady(a, c, m) : cls === "delayed" ? this._apWaiting(a, c, m) : this._apRunning(a, c, m)}${
      ready && m.manage ? "" : this._apLimiter(c)}${
      c.needs.length ? `<div class="hint needs"><ha-icon icon="mdi:alert-circle-outline"></ha-icon>Needs attention soon: ${pcEsc(c.needs.join(", "))}</div>` : ""}</div>`;
  }

  _applianceBody(a) {
    const c = this._ctl(a);
    const rows = [];
    const cls = a.appliance_state_class;
    const pname = a.program_name || a.program;
    const e = this._ents();
    rows.push(["State", this._applState(a), e.appl_operation_state]);
    if (a.program) rows.push(["Program", pname !== a.program ? `${pname} (${a.program})` : pname, e.appl_active_program || e.appl_selected_program]);
    if (a.control?.paused && a.remaining_h !== null) rows.push(["Time left", this._hm(pcNum(a.remaining_h) ?? 0)]);
    if (cls === "delayed" && a.start_at) rows.push(["Starts", this._when(a.start_at), e.appl_start_in]);
    if (a.finish_at && cls !== "idle" && !a.control?.paused) rows.push(["Finished", this._when(a.finish_at), e.appl_finish_at || e.appl_remaining]);
    if (pcNum(a.progress) !== null && cls === "running") rows.push(["Progress", `${pcNum(a.progress).toFixed(0)} %`, e.appl_progress]);
    const exp = pcNum(a.expected_kwh) !== null && cls !== "idle";
    if (exp) rows.push([`Expected (${a.expected_source || (a.program_learned ? "learned" : "default")})`,
      `${pcNum(a.expected_kwh).toFixed(2)} kWh · ${pcNum(a.expected_duration_h).toFixed(1)} h`]);
    const L = this._live(a);
    rows.push([`Power (${this._srcText(L.src)})`, `${L.kw.toFixed(2)} kW`, this._powerId(L.src)]);
    rows.push(["Programs in register", String(a.programs_known ?? 0)]);
    const prog = cls === "running" && pcNum(a.progress) !== null
      ? `<div class="socb" style="margin-top:10px"><i style="width:${Math.min(100, pcNum(a.progress))}%"></i></div>` : "";
    // one-line summary for the collapsed state, like the EV card
    const sum = [];
    if (a.program && cls !== "idle") sum.push(pname);
    if (exp) sum.push(`${pcNum(a.expected_kwh).toFixed(2)} kWh`);
    sum.push(`${L.kw.toFixed(2)} kW`);
    return `${c ? this._applianceControls(a, c) : ""}${c && ["idle", "finished"].includes(cls) ? "" : this._stripHtml({ ...a, committed: false })}${c ? "" : prog}<div class="feat">
      <details class="evd" ${this._detailsOpen() ? "open" : ""}><summary><span>Details</span><em>${pcEsc(sum.join(" · "))}</em></summary>
      <div class="gv evi" style="margin-top:8px">${rows.map(([k, v, id]) => `<span>${pcEsc(k)}</span><b${this._mi(id)}>${pcEsc(v)}</b>`).join("")}</div>
      <div class="hint" style="margin-top:6px">${a.control ? `Power Controller plans around the program. It never starts the machine by itself.${c && !c.limiter?.can ? ` ${pcEsc(c.limiter?.missing || "")}` : ""}` : "Read only – Power Controller plans around it but never controls it."} Program names, energy and time are set in the panel: Settings → Appliance program registers.</div>
      </details></div>`;
  }

  _forecastText(a, plan) {
    const tot = plan.reduce((x, y) => x + y, 0);
    if (a.device_type === "simple_appliance") {
      return `Expected <b>${tot.toFixed(2)} kWh</b> next 24 h (${pcNum(a.runs_per_day) ?? 0} runs of ${pcNum(a.run_minutes) ?? "–"} min a day)${a.short_run ? " · short runs: no reaction in the capacity limit" : ""}`;
    }
    if (a.device_type === "appliance") {
      if (tot < 0.01) return "No program waiting or running";
      return `Expected <b>${tot.toFixed(2)} kWh</b> next 24 h${a.start_at && a.appliance_state_class === "delayed" ? ` from <b>${this._when(a.start_at)}</b>` : ""} (fixed load, planned around)`;
    }
    return `Not controlled · expected <b>${tot.toFixed(1)} kWh</b> next 24 h (counted in the plan, never shifted)`;
  }

  _stripTip(ev, svg) {
    const s = this._strip; if (!s) return;
    const r = svg.getBoundingClientRect();
    const x = ((ev.clientX - r.left) / r.width) * s.W;
    const i = Math.floor((x - s.L) / s.bw);
    const out = this.shadowRoot.querySelector(".tipv");
    const cur = svg.querySelector(".cur");
    if (i < 0 || i >= s.n) { if (out) out.hidden = true; if (cur) cur.style.opacity = 0; return; }
    const t = new Date(s.start.getTime() + i * 3600e3);
    const spv = (s.tg && s.tg[i] !== null && s.tg[i] !== undefined ? ` · target ${Number(s.tg[i]).toFixed(1)} °C` : "")
      + (s.sp && s.sp[i] !== null && s.sp[i] !== undefined ? ` · setpoint ${Number(s.sp[i]).toFixed(1)} °C` : "")
      + (s.pt && s.pt[i] !== null && s.pt[i] !== undefined ? ` · expected room ${Number(s.pt[i]).toFixed(1)} °C` : "");
    if (out) {
      // floating tooltip over the chart (does not change the card's height); kept inside the card
      out.textContent = `${pcHHMM(t)} · ${s.plan[i].toFixed(2)} kWh${spv}`;
      out.hidden = false;
      const strip = svg.parentElement, sr = strip.getBoundingClientRect();
      const px = r.left - sr.left + ((s.L + (i + 0.5) * s.bw) / s.W) * r.width;
      const w = out.offsetWidth;
      out.style.left = `${Math.max(0, Math.min(sr.width - w, px - w / 2))}px`;
      out.style.top = `${r.top - sr.top - 4}px`;
    }
    if (cur) { const cx = s.L + (i + 0.5) * s.bw; cur.setAttribute("x1", cx); cur.setAttribute("x2", cx); cur.style.opacity = 0.6; }
  }

  /* 2.30.3: what the regulator has calculated and what the device really has are two rows: the time between
     two commands (30 min for a regulated heater) and the smallest change can keep them apart for a while. */
  _governorHtml(a) {
    if (!a.governor_enabled || !a.committed) return "";
    const g = a.governor, e = this._ents(), ctrl = this._st(this._controlId());
    if (!g) return `<details class="gov" ${this._govOpen ? "open" : ""}><summary>Regulator · external room sensor</summary>
      <div class="hint">No regulator output yet (the device has not been allowed to heat since start-up).</div></details>`;
    const deg = (v) => `${v.toFixed(1)} °C`, calc = pcNum(g.setpoint_valid) ?? g.setpoint_out;
    const dev = pcNum(ctrl?.attributes?.temperature), differs = dev !== null && Math.abs(calc - dev) >= 0.05;
    const hold = pcNum(a.hold_remaining_s) ?? 0, lc = a.last_command, step = pcNum(g.min_step) ?? 0;
    const sent = lc && pcNum(lc.value) !== null && dev !== null && Math.abs(pcNum(lc.value) - dev) < 0.05 ? ` · sent ${pcHHMM(new Date(lc.ts))}` : "";
    const why = { window: "a window is open – the device is held at eco", limit: "power is limited – the device is held at eco",
      sensor: "the room sensor has no value" }[g.paused];
    const waits = !why && differs && Math.abs(calc - dev) >= step - 1e-9;
    const note = why ? `Not in use now: ${why}. The values are from the last time it was.`
      : waits && hold > 0 ? `${deg(calc)} is not sent yet: the next change is allowed in ${Math.floor(hold / 60)}:${String(hold % 60).padStart(2, "0")}. Until then the device keeps ${deg(dev)}.`
        : waits ? `${deg(calc)} is not sent yet. The device still has ${deg(dev)}.`
          : differs ? `The difference is smaller than the smallest setpoint change (${step.toFixed(1)} °C), so nothing is sent.` : "";
    const held = pcNum(g.offset_held), off = `${g.offset.toFixed(2)} K${g.saturated ? " · limited" : ""}`;
    const rows = [
      ["Room (external sensor)", deg(g.room_temp), e.room_temp], ["Target", deg(g.target_temp), this._targetId(a, g.target_temp)],
      ["Error", `${g.error >= 0 ? "+" : ""}${g.error.toFixed(2)} K`], [`P term (Kp ${g.kp})`, `${g.p_term.toFixed(2)} K`],
      [`I term (Ki ${g.ki})`, `${g.i_term.toFixed(2)} K`],
      // the offset in use moves in steps of 0.5 and only after a clear change: show it when it is not just rounded
      ["Offset (−2…+4)", held !== null && Math.abs(held - g.offset) > 0.26 ? `${off} · ${held.toFixed(1)} in use` : off],
      ["Calculated setpoint", deg(calc)],
      ...(dev !== null ? [[`Setpoint on the device${sent}`, deg(dev), ctrl.entity_id]] : []),
    ];
    return `<details class="gov" ${this._govOpen ? "open" : ""}><summary>Regulator · external room sensor <span class="hint">${why ? "not in use now" : `→ ${deg(calc)}${waits ? " · waiting" : ""}`}</span></summary>
      <div class="gv">${rows.map(([k, v, id]) => `<span>${k}</span><b${this._mi(id)}>${v}</b>`).join("")}</div>
      ${note ? `<div class="hint gn">${note}</div>` : ""}
      <div class="hint">Power Controller corrects the device's setpoint from the external room sensor so the room reaches the target.</div></details>`;
  }

  _committedBody(a) {
    if (a.device_type === "appliance") return this._applianceBody(a);
    const e = this._ents();
    const t = a.device_type;
    let f = "";
    // 2.15.0: the household's ± correction (card option show_correction); comfort / eco stay as set
    if (this._config.show_correction && t === "climate_heating" && e.temp_offset) {
      const v = pcNum(this._val("offset", a.temp_offset)) ?? 0;
      f += `<div class="stp corr"><button type="button" data-act="step" data-key="offset" data-d="-1" aria-label="Colder">−</button>
        <output${this._mi(e.temp_offset)}>${v > 0 ? "+" : v < 0 ? "−" : "±"}${Math.abs(v).toFixed(1)} °C<small>${v ? "Correction · until bedtime" : "Warmer / colder"}</small></output>
        <button type="button" data-act="step" data-key="offset" data-d="1" aria-label="Warmer">+</button></div>`;
    }
    if (this._config.show_targets) {
      if (t === "climate_heating") {
        const parts = [];
        if (e.comfort_temp) parts.push(this._stepper("comfort", this._val("comfort", a.comfort_temp), "°C", "Comfort", 1, e.comfort_temp));
        if (e.eco_temp) parts.push(this._stepper("eco", this._val("eco", a.eco_temp), "°C", "Eco", 1, e.eco_temp));
        if (parts.length) f += `<div class="${parts.length > 1 ? "row2" : ""}">${parts.join("")}</div>`;
      } else if (t === "climate_hotwater" && e.nominal_temp) {
        f = this._stepper("nominal", this._val("nominal", a.nominal_temp), "°C", "Target (nominal temperature)", 0, e.nominal_temp);
      } else if (t === "switch" && e.runtime_hours) {
        f = this._stepper("runtime", this._val("runtime", a.runtime_required_h), "h", "Required runtime per day", 0, e.runtime_hours);
      } else if (t === "ev_charger") {
        const soc = pcNum(a.soc), tgt = pcNum(this._val("target_soc", a.target_soc)) ?? 80;
        // 2.24.0: date and time; without a deadline the next 07:00 is offered
        const fin = a.finish_by ? pcLocalInput(new Date(a.finish_by)) : (() => { const d = new Date(); d.setHours(7, 0, 0, 0); if (d <= new Date()) d.setDate(d.getDate() + 1); return pcLocalInput(d); })();
        f = `${this._evWarnHtml(a)}<div><div class="socb"><i style="width:${soc ?? 0}%"></i><em style="left:${tgt}%"></em></div>
             <div class="sl"><span${this._mi(e.soc)}>${soc === null ? "–" : soc.toFixed(0)} % now</span><span${this._mi(e.target_soc)}>target ${tgt} %</span></div></div>
             ${e.car_current_limit ? this._stepper("car_limit", this._val("car_limit", a.car_current_limit_a), "A", "Car current limit", 0, e.car_current_limit) : ""}
             ${e.target_soc ? this._stepper("target_soc", tgt, "%", a.target_soc_source === "car" ? "Car target" : "Target", 0, e.target_soc) : ""}
             ${e.finish_by ? `<label class="sel${a.deadline_enabled === false ? " dim" : ""}"><ha-icon icon="mdi:clock-check-outline"></ha-icon><span class="sr">Ready by</span><input type="datetime-local" data-act="finish" value="${fin}" aria-label="Ready by (date and time)" ${a.deadline_enabled === false ? "disabled" : ""}></label>` : ""}
             <div class="chips">${e.deadline_enabled ? `<button type="button" class="chip2" data-act="tog" data-key="deadline_enabled" aria-pressed="${a.deadline_enabled !== false}"><ha-icon icon="mdi:clock-end"></ha-icon>${a.deadline_enabled !== false ? "Deadline on" : "No deadline"}</button>` : ""}
             ${e.min_soc_enabled ? `<button type="button" class="chip2" data-act="tog" data-key="min_soc_enabled" aria-pressed="${!!a.min_soc_enabled}"><ha-icon icon="mdi:battery-clock-outline"></ha-icon>Min ${pcNum(a.min_soc) ?? 30} %${a.min_soc_enabled && a.min_soc_deadline ? ` by ${new Date(a.min_soc_deadline).toLocaleDateString(undefined, { weekday: "short" })} ${pcHHMM(new Date(a.min_soc_deadline))}` : a.min_soc_enabled ? " within 24 h" : " off"}</button>` : ""}</div>
             <details class="evd" ${this._detailsOpen() ? "open" : ""}><summary><span>Details</span><em>${pcEsc(this._evSummary(a))}</em></summary>
             <div class="feat">${this._evInfo(a)}${this._evSensors(a)}</div></details>`;
      }
    }
    // bedroom Follow the house / Sleeping / Awake – its own card option, independent of the targets
    if (this._config.show_room_state && t === "climate_heating" && e.room_state) f += this._roomStateHtml(a);
    const hold = pcNum(a.hold_remaining_s) ?? 0;
    const lc = a.last_command;
    const lcTxt = lc && lc.value !== null && lc.value !== undefined ? ` · <span${this._mi(lc.unit === "A" ? e.offered_current : this._controlId())}>last command ${Number(lc.value).toFixed(lc.unit === "A" ? 0 : 1)} ${pcEsc(lc.unit)} ${pcHHMM(new Date(lc.ts))}</span>` : "";
    const evTxt = t === "ev_charger" && a.last_action ? ` · ${a.last_action}` : "";
    const holdTxt = (hold > 0 ? `Next change allowed in ${Math.floor(hold / 60)}:${String(hold % 60).padStart(2, "0")}` : `Plan #${a.plan_priority ?? "–"}`) + lcTxt + evTxt;
    // 2.18.0: a manual mode / fan is allowed while the room keeps its temperature
    const wh = a.window_hold ? `<div class="hint mman"><ha-icon icon="mdi:window-open-variant"></ha-icon>Window open – held at eco until it is closed.</div>` : "";
    const man = (a.mode_manual ? `<div class="hint mman"><ha-icon icon="mdi:fan-alert"></ha-icon>Manual: ${pcEsc(a.mode_manual)} – kept while the room holds its temperature; set back if it gets too cold, and every night.</div>` : "") + wh;
    return `${this._stripHtml(a)}${man}${this._governorHtml(a)}${f ? `<div class="feat">${f}</div>` : ""}
      <div class="acts"><button type="button" class="pn" data-act="pnow" aria-pressed="${!!a.priority_now}" ${e.priority_now ? "" : "disabled"}>
      <ha-icon icon="mdi:lightning-bolt"></ha-icon>Priority now</button><span class="hint">${holdTxt}</span></div>`;
  }

  /* 2.23.0: manual charging control while uncommitted – start / pause / resume / stop and the current
     offered. Pause and the current keep the session (0 A, TxDefaultProfile); stop ends it. */
  _evManualHtml(a) {
    const sw = !!a.charge_switch_on;
    const cmd = pcNum(a.commanded_current_a);
    const paused = sw && cmd === 0;
    const amps = pcNum(this._val("man_a", cmd && cmd > 0 ? cmd : a.manual_current_a));
    const b = (act, icon, label, enabled, pressed) => `<button type="button" class="chip2" data-act="evm" data-v="${act}" aria-pressed="${!!pressed}" ${enabled ? "" : "disabled"}><ha-icon icon="${icon}"></ha-icon>${label}</button>`;
    return `<div class="chips" role="group" aria-label="Manual charging">
        ${b("start", "mdi:play", "Start", !sw, false)}
        ${b(paused ? "resume" : "pause", paused ? "mdi:play-pause" : "mdi:pause", paused ? "Resume" : "Pause", sw, paused)}
        ${b("stop", "mdi:stop", "Stop", sw, false)}</div>
      ${this._stepper("man_a", amps, "A", paused ? "Current offered · paused" : "Current offered", 0, this._ents().offered_current)}`;
  }

  _evManual(action, current) {
    const a = this._attrs();
    if (!a?.entry_id) return;
    const data = { device_id: a.entry_id, action };
    if (current !== undefined) data.current_a = current;
    return this._call("power_controller", "ev_manual", data);
  }

  _manualBody(a, ctrl) {
    if (a.device_type === "appliance") return this._applianceBody(a);
    if (a.device_type === "simple_appliance") return `${this._stripHtml(a)}<div class="feat"><div class="hint">Read only – Power Controller knows what it uses and plans around it, but never controls it.</div></div>`;
    const strip = this._stripHtml(a);
    if (a.device_type === "ev_charger") return `${strip}<div class="feat">${this._evWarnHtml(a)}
      <details class="evd" ${this._detailsOpen() ? "open" : ""}><summary><span>Details</span><em>${pcEsc(this._evSummary(a))}</em></summary>
      <div class="feat">${this._evInfo(a)}${this._evSensors(a)}</div></details>
      ${this._evManualHtml(a)}
      <div class="hint">The charger is not limited by Power Controller while uncommitted – also not in safe mode or at a phase overload.</div></div>`;
    if (!ctrl) return `<div class="feat"><div class="hint">Control entity not found.</div></div>`;
    const dom = ctrl.entity_id.split(".")[0];
    const at = ctrl.attributes || {};
    const f = [];
    // 2.16.0: card option manual_features – which of the entity's controls the card shows (all when not set)
    const mf = Array.isArray(this._config.manual_features) ? this._config.manual_features : null;
    const on = (k) => !mf || mf.includes(k);
    // card option manual_modes: which of the device's modes are offered (all when not set)
    const mm = Array.isArray(this._config.manual_modes) ? this._config.manual_modes : null;
    const pick = (list) => (Array.isArray(list) ? list.filter((m) => !mm || mm.includes(m)) : []);
    if (dom === "climate") {
      const hv = pick(at.hvac_modes);
      if (on("modes") && hv.length) f.push(this._segment("hvac", ctrl.state, hv));
      if (on("temperature") && pcNum(at.temperature) !== null) f.push(this._stepper("ctemp", this._val("ctemp", at.temperature), "°C", "Setpoint", 1, ctrl.entity_id));
      if (on("preset") && Array.isArray(at.preset_modes) && at.preset_modes.length) f.push(this._select("preset", "mdi:sofa-outline", at.preset_mode, at.preset_modes, "Preset"));
      if (on("fan") && Array.isArray(at.fan_modes) && at.fan_modes.length) f.push(this._select("fan", "mdi:fan", at.fan_mode, at.fan_modes, "Fan mode"));
      if (on("swing") && Array.isArray(at.swing_modes) && at.swing_modes.length) f.push(this._select("swing", "mdi:arrow-oscillating", at.swing_mode, at.swing_modes, "Swing mode"));
    } else if (dom === "water_heater") {
      const ops = pick(at.operation_list);
      if (on("modes") && ops.length && ops.length <= 4) f.push(this._segment("op", at.operation_mode || ctrl.state, ops));
      else if (on("modes") && ops.length) f.push(this._select("op", "mdi:water-boiler", at.operation_mode || ctrl.state, ops, "Operation"));
      if (on("temperature") && pcNum(at.temperature) !== null) f.push(this._stepper("wtemp", this._val("wtemp", at.temperature), "°C", "Setpoint", 0, ctrl.entity_id));
    } else if (!on("onoff")) {
      // on/off hidden by the card option
    } else {
      f.push(this._segment("onoff", ctrl.state === "on" ? "on" : "off", ["off", "on"]));
    }
    return `${strip}${f.length ? `<div class="feat">${f.join("")}</div>` : ""}`;
  }

  // ------------------------------------------------------------------ render
  _render() {
    if (!this._config || !this._hass) return;
    const root = this.shadowRoot;
    const focusKey = root.activeElement?.dataset ? `${root.activeElement.dataset.act}|${root.activeElement.dataset.key || ""}|${root.activeElement.dataset.d || root.activeElement.dataset.v || root.activeElement.dataset.id || ""}` : null;
    const a = this._attrs();
    if (!a || !a.entry_id) {
      root.innerHTML = `${this._css()}<ha-card><div class="warn">${pcEsc(this._config.entity)} is not a Power Controller device plan sensor.<br>Choose <b>sensor.pc_&lt;device&gt;_plan</b>.</div></ha-card>`;
      return;
    }
    const ctrl = this._st(this._controlId());
    const name = this._config.name || a.name || ctrl?.attributes?.friendly_name || this._config.entity;
    const icon = this._config.icon || ctrl?.attributes?.icon || PC_KIND_ICON[a.control?.kind] || PC_TYPE_ICON[a.device_type] || "mdi:flash";
    const active = (pcNum(a.live_kw) ?? 0) > 0.05 || (ctrl && !["off", "unavailable", "unknown"].includes(ctrl.state));
    const color = a.device_type === "ev_charger" ? "var(--success-color, #43a047)" : a.device_type === "appliance" ? "var(--primary-color, #03a9f4)" :
      ["switch", "pipe_heating"].includes(a.device_type) ? "var(--warning-color, #ffa600)" : "var(--state-climate-heat-color, #ff8100)";
    const committed = !!a.committed;
    root.innerHTML = `${this._css()}
      <ha-card style="--c:${color}">
        <div class="hdr">
          <button type="button" class="ico${active ? " act" : ""}" data-act="more" aria-label="Details for ${pcEsc(name)}"><ha-icon icon="${pcEsc(icon)}"></ha-icon></button>
          <div class="nm" data-act="more"><b>${pcEsc(name)}</b><span${this._mi(this._stateId(a), true)}>${pcEsc(this._stateLine(a, ctrl))}</span></div>
          ${this._legionellaHtml(a)}
          ${a.device_type === "appliance" ? this._apBadge(a) : a.device_type === "simple_appliance" ? `<span class="badge ro">Read only</span>` : `<button type="button" class="badge" data-act="commit" aria-pressed="${committed}" aria-label="${committed ? "Committed" : "Uncommitted"}"
            title="${committed ? "Controlled by Power Controller – tap to release" : "Not controlled – tap to let Power Controller manage it"}" ${this._ents().committed ? "" : "disabled"}>
            <ha-icon icon="mdi:chart-timeline-variant-shimmer"></ha-icon><span class="bt">${committed ? "Committed" : "Uncommitted"}</span></button>`}
        </div>
        ${this._tempsHtml(a, ctrl)}${this._distHtml(a)}
        ${this._devWarnHtml(a)}${committed ? this._committedBody(a) : this._manualBody(a, ctrl)}
      </ha-card>`;
    if (focusKey) {
      const [act, key, dv] = focusKey.split("|");
      const sel = `[data-act="${act}"]${key ? `[data-key="${key}"]` : ""}${dv ? `[data-d="${dv}"],[data-act="${act}"]${key ? `[data-key="${key}"]` : ""}[data-v="${dv}"],[data-act="${act}"][data-id="${dv}"][tabindex],button[data-act="${act}"][data-id="${dv}"]` : ""}`;
      // preventScroll: a re-render (every value update) must not scroll the page to the last tapped card
      try { root.querySelector(sel)?.focus({ preventScroll: true }); } catch (_) { /* ignore */ }
    }
    this._bind();
    const evd = root.querySelector("details.evd");
    if (evd) evd.addEventListener("toggle", () => { try { localStorage.setItem(`pc-card-details:${this._config.entity}`, evd.open ? "1" : "0"); } catch (_) { /* */ } });
    const det = root.querySelector("details.gov");
    if (det) det.addEventListener("toggle", () => { this._govOpen = det.open; });
  }

  _bind() {
    const root = this.shadowRoot;
    const a = this._attrs();
    const e = this._ents();
    const ctrl = this._st(this._controlId());
    root.querySelectorAll("[data-act]").forEach((el) => {
      const act = el.dataset.act;
      if (act === "apf") {
        el.addEventListener("change", () => { if (el.dataset.key !== "bname") this._apChange(el.dataset.key, el); });
        if (el.dataset.key === "bname") el.addEventListener("input", () => { this._apSt.bname = el.value; });
        if (el.type !== "checkbox") this._guardPicker(el);
        return;
      }
      if (el.tagName === "SELECT") {
        el.addEventListener("change", () => this._onSelect(el.dataset.key, el.value, ctrl));
        this._guardPicker(el);
        return;
      }
      if (act === "finish") {
        el.addEventListener("change", () => this._setFinish(el.value, e.finish_by));
        this._guardPicker(el);
        return;
      }
      if (act === "strip") {
        el.addEventListener("pointermove", (ev) => this._stripTip(ev, el));
        el.addEventListener("pointerdown", (ev) => this._stripTip(ev, el));
        el.addEventListener("pointerleave", () => { const o = root.querySelector(".tipv"); if (o) o.hidden = true; const c = el.querySelector(".cur"); if (c) c.style.opacity = 0; });
        return;
      }
      if (el.getAttribute("role") === "button") {
        el.addEventListener("keydown", (ev) => { if (ev.target === el && (ev.key === "Enter" || ev.key === " ")) { ev.preventDefault(); el.click(); } });
      }
      el.addEventListener("click", (ev) => {
        ev.stopPropagation();
        if (act === "more") this._moreInfo(this._controlId() || this._config.entity);
        else if (act === "moreid") this._moreInfo(el.dataset.id);
        else if (act === "commit") this._toggle(e.committed);
        else if (act === "pnow") this._toggle(e.priority_now);
        else if (act === "tog") this._toggle(e[el.dataset.key]);
        else if (act === "room" && e.room_state) this._call("select", "select_option", { entity_id: e.room_state, option: el.dataset.l });
        else if (act === "seg") this._onSegment(el.dataset.key, el.dataset.v, ctrl);
        else if (act === "evm") this._evManual(el.dataset.v);
        else if (act === "ap") this._apAct(el.dataset.v, el.dataset.id);
        else if (act === "step") this._onStep(el.dataset.key, Number(el.dataset.d), a, ctrl);
      });
    });
  }

  _onStep(key, d, a, ctrl) {
    const e = this._ents();
    if (key === "man_a") { const mn = pcNum(a.min_current_a) ?? 6, mx = pcNum(a.max_current_a) ?? 32; const cur = pcNum(a.commanded_current_a); this._step(key, cur && cur > 0 ? cur : a.manual_current_a, d, mn, mx, 1, (v) => this._evManual("set_current", v)); return; }
    if (key === "car_limit") { const l = this._numLimits(e.car_current_limit, 6, 32, 1); this._step(key, a.car_current_limit_a, d, l.min, l.max, Math.max(1, l.step), (v) => this._setNumber(e.car_current_limit, v)); return; }
    if (key === "offset") { this._step(key, a.temp_offset, d, -2.5, 2.5, 0.5, (v) => this._setNumber(e.temp_offset, v)); return; }
    if (key === "comfort") { const l = this._numLimits(e.comfort_temp, 10, 28, 0.5); this._step(key, a.comfort_temp, d, l.min, l.max, l.step, (v) => this._setNumber(e.comfort_temp, v)); }
    else if (key === "eco") { const l = this._numLimits(e.eco_temp, 5, 25, 0.5); this._step(key, a.eco_temp, d, l.min, l.max, l.step, (v) => this._setNumber(e.eco_temp, v)); }
    else if (key === "nominal") { const l = this._numLimits(e.nominal_temp, 40, 80, 1); this._step(key, a.nominal_temp, d, l.min, l.max, l.step, (v) => this._setNumber(e.nominal_temp, v)); }
    else if (key === "runtime") { const l = this._numLimits(e.runtime_hours, 0, 24, 1); this._step(key, a.runtime_required_h, d, l.min, l.max, Math.max(1, l.step), (v) => this._setNumber(e.runtime_hours, v)); }
    else if (key === "target_soc") { const l = this._numLimits(e.target_soc, 10, 100, 1); this._step(key, a.target_soc, d, l.min, l.max, Math.max(5, l.step), (v) => this._setNumber(e.target_soc, v)); }
    else if (key === "ctemp" && ctrl) {
      const at = ctrl.attributes;
      this._step(key, at.temperature, d, pcNum(at.min_temp) ?? 7, pcNum(at.max_temp) ?? 35, pcNum(at.target_temp_step) ?? 0.5,
        (v) => this._call("climate", "set_temperature", { entity_id: ctrl.entity_id, temperature: v }));
    } else if (key === "wtemp" && ctrl) {
      const at = ctrl.attributes;
      this._step(key, at.temperature, d, pcNum(at.min_temp) ?? 30, pcNum(at.max_temp) ?? 80, 1,
        (v) => this._call("water_heater", "set_temperature", { entity_id: ctrl.entity_id, temperature: v }));
    }
  }

  _onSegment(key, v, ctrl) {
    if (!ctrl) return;
    if (key === "hvac") this._call("climate", "set_hvac_mode", { entity_id: ctrl.entity_id, hvac_mode: v });
    else if (key === "op") this._call("water_heater", "set_operation_mode", { entity_id: ctrl.entity_id, operation_mode: v });
    else if (key === "onoff") this._call("homeassistant", v === "on" ? "turn_on" : "turn_off", { entity_id: ctrl.entity_id });
  }

  _onSelect(key, v, ctrl) {
    if (!ctrl) return;
    if (key === "preset") this._call("climate", "set_preset_mode", { entity_id: ctrl.entity_id, preset_mode: v });
    else if (key === "fan") this._call("climate", "set_fan_mode", { entity_id: ctrl.entity_id, fan_mode: v });
    else if (key === "swing") this._call("climate", "set_swing_mode", { entity_id: ctrl.entity_id, swing_mode: v });
    else if (key === "op") this._call("water_heater", "set_operation_mode", { entity_id: ctrl.entity_id, operation_mode: v });
  }

  _setFinish(val, entityId) {
    if (!entityId) return;
    let d;
    const dt = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(val || "");
    if (dt) {
      // 2.24.0: date and time from the datetime field (a time that is over moves to the next day)
      d = new Date(Number(dt[1]), Number(dt[2]) - 1, Number(dt[3]), Number(dt[4]), Number(dt[5]), 0, 0);
      while (d <= new Date()) d.setDate(d.getDate() + 1);
    } else if (/^\d{2}:\d{2}$/.test(val || "")) {
      const [h, m] = val.split(":").map(Number);
      d = new Date(); d.setSeconds(0, 0); d.setHours(h, m);
      if (d <= new Date()) d.setDate(d.getDate() + 1);   // next occurrence
    } else return;
    const p = (x) => String(x).padStart(2, "0");
    this._call("datetime", "set_value", { entity_id: entityId, datetime: `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:00` });
  }

  _css() {
    return `<style>
      :host{display:block}
      ha-card{padding:12px;container-type:inline-size;--ink:var(--primary-text-color);--mut:var(--secondary-text-color);
        --soft:color-mix(in srgb, var(--primary-text-color) 7%, transparent);--soft2:color-mix(in srgb, var(--primary-text-color) 11%, transparent);
        --r:var(--ha-card-border-radius, 12px)}
      button{font-family:inherit}
      button:focus-visible,select:focus-visible,input:focus-visible{outline:2px solid var(--primary-color);outline-offset:2px}
      [data-act=moreid]{cursor:pointer;border-radius:6px}
      [role=button]:focus-visible{outline:2px solid var(--primary-color);outline-offset:2px}
      @media (hover:hover){[data-act=moreid]:not(.tc):not(.sens):hover{text-decoration:underline dotted;text-underline-offset:3px}.tc[data-act=moreid]:hover{background:var(--soft2)}}
      .hdr{display:flex;align-items:center;gap:12px;min-width:0}
      .ico{width:40px;height:40px;border-radius:50%;display:grid;place-items:center;flex:none;background:var(--soft);color:var(--mut);border:0;cursor:pointer;padding:0}
      .ico.act{background:color-mix(in srgb, var(--c) 20%, transparent);color:var(--c)}
      .leg{flex:none;display:grid;place-items:center;color:var(--success-color,#43a047);--mdc-icon-size:22px}
      .leg.bad{color:var(--error-color,#db4437)}
      .nm{min-width:0;flex:1;cursor:pointer}
      .nm b{display:block;font-size:14px;font-weight:600;line-height:1.25;overflow-wrap:anywhere;color:var(--ink)}
      .nm span{display:block;font-size:12.5px;line-height:1.35;color:var(--mut);overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
      .temps{display:flex;gap:6px;margin-top:10px}
      .tc{flex:1 1 0;min-width:0;padding:7px 9px;border-radius:calc(var(--r) * .7);background:var(--soft);font-variant-numeric:tabular-nums}
      .tc[data-act=moreid]{border-radius:calc(var(--r) * .7)}
      .tc .tl{display:flex;align-items:center;gap:5px;font-size:12px;color:var(--mut)}
      .tc b{display:block;font-size:16px;font-weight:500;line-height:1.35;color:var(--ink);white-space:nowrap}
      .tc.act b{font-weight:700}
      .tc small{display:block;font-size:11.5px;line-height:1.3;color:var(--mut)}
      .tc.tgt .tl::before,.tc.set .tl::before{content:"";flex:none;width:10px;border-top:3px solid color-mix(in srgb, var(--success-color, #43a047) 70%, transparent)}
      .tc.set .tl::before{border-top:2px solid var(--ink)}
      .badge{display:inline-flex;align-items:center;gap:6px;font-size:13px;font-weight:600;border-radius:999px;padding:5px 10px 5px 8px;border:1px solid var(--divider-color);background:var(--soft);color:var(--mut);cursor:pointer;flex:none;white-space:nowrap;--mdc-icon-size:16px}
      .badge[aria-pressed=true]{color:var(--success-color, #43a047);background:color-mix(in srgb, var(--success-color, #43a047) 14%, transparent);border-color:color-mix(in srgb, var(--success-color, #43a047) 40%, transparent)}
      .badge:disabled{cursor:default;opacity:.6}.badge.ro{cursor:default;padding:5px 10px}
      .dist{display:flex;align-items:center;gap:8px;margin-top:10px;font-size:12.5px;padding:7px 10px;border-radius:calc(var(--r) * .7);background:var(--soft);min-width:0}
      .dist .d{width:8px;height:8px;border-radius:50%;background:var(--s);flex:none;box-shadow:0 0 0 3px color-mix(in srgb, var(--s) 25%, transparent)}
      .dist.pulse .d{animation:pcp 1.6s ease-in-out infinite}
      @keyframes pcp{50%{box-shadow:0 0 0 6px color-mix(in srgb, var(--s) 5%, transparent)}}
      @media (prefers-reduced-motion:reduce){.dist.pulse .d{animation:none}}
      .dist b{color:var(--s);font-weight:600;white-space:nowrap}
      .dist .dt{color:var(--mut);flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
      .dist .kw{font-variant-numeric:tabular-nums;color:var(--ink);white-space:nowrap;font-weight:500}
      .dist [data-act=moreid]{padding:7px 0;margin:-7px 0}
      .meter{height:4px;border-radius:4px;background:var(--soft2);margin-top:6px;overflow:hidden;position:relative}
      .meter i{position:absolute;top:0;bottom:0;left:0;border-radius:4px}
      .strip{margin-top:10px;position:relative}
      .tipv{position:absolute;z-index:2;pointer-events:none;white-space:nowrap;font-size:12.5px;font-weight:600;padding:3px 7px;border-radius:6px;
        background:var(--card-background-color, #fff);color:var(--primary-text-color);border:1px solid var(--divider-color);box-shadow:0 2px 6px rgba(0,0,0,.18);transform:translateY(-100%)}
      .tipv[hidden]{display:none}
      .sh{display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;font-size:12px;color:var(--mut);margin-bottom:3px}
      .sh span{display:inline-flex;align-items:center;gap:4px;margin-right:8px}.sh b{color:var(--ink);font-weight:600}
      .lb{display:inline-block;width:9px;height:9px;border-radius:2px;background:var(--c)}
      .ll{display:inline-block;width:12px;border-top:2px solid var(--ink)}
      .lp{display:inline-block;width:12px;border-top:2px dashed var(--info-color, #039be5)}
      .mman{display:flex;gap:6px;align-items:center;margin:6px 0 0}.mman ha-icon{--mdc-icon-size:16px;color:var(--warning-color, #ffa600)}
      .lt{display:inline-block;width:12px;border-top:3px solid color-mix(in srgb, var(--success-color, #43a047) 70%, transparent)}
      svg.chart{display:block;width:100%;height:auto;touch-action:pan-y;cursor:crosshair}
      svg.chart .b{fill:var(--c)}svg.chart .b.now{stroke:var(--ink);stroke-width:1}
      svg.chart .ax{stroke:color-mix(in srgb, var(--primary-text-color) 35%, transparent)}svg.chart .gl{stroke:color-mix(in srgb, var(--primary-text-color) 25%, transparent);stroke-dasharray:2 3}
      svg.chart .tl{fill:var(--mut);font-size:9.5px}
      svg.chart .spl{fill:none;stroke:var(--ink);stroke-width:1.4;vector-effect:non-scaling-stroke}
      svg.chart .tgl{fill:none;stroke:color-mix(in srgb, var(--success-color, #43a047) 70%, transparent);stroke-width:3;vector-effect:non-scaling-stroke;stroke-linejoin:round}
      svg.chart .ptl{fill:none;stroke:var(--info-color, #039be5);stroke-width:1.4;stroke-dasharray:3 2;vector-effect:non-scaling-stroke}
      svg.chart .cur{stroke:var(--ink);stroke-width:1;vector-effect:non-scaling-stroke}
      details.gov{margin-top:10px;background:var(--soft);border-radius:calc(var(--r) * .7);padding:8px 10px;font-size:12.5px}
      details.gov summary{cursor:pointer;font-weight:600;color:var(--ink)}
      .gv{display:grid;grid-template-columns:1fr auto;gap:4px 12px;margin:8px 0 6px;font-variant-numeric:tabular-nums}
      .gv span{color:var(--mut)}.gv b{justify-self:end;text-align:right;overflow-wrap:anywhere}
      .gn{margin:0 0 6px;color:var(--ink)}
      .gv.evlog{font-size:13px;border-top:1px solid var(--divider-color,rgba(127,127,127,.2));padding-top:6px}
      .gv.evlog b{font-weight:500;text-align:right}
      .sl{display:flex;justify-content:space-between;font-size:11.5px;color:var(--mut);margin-top:3px}
      .nxt,.hint{font-size:13px;color:var(--mut)}
      .nxt{margin-top:6px}.nxt b{color:var(--ink);font-weight:600}
      .feat{display:flex;flex-direction:column;gap:8px;margin-top:10px}
      .seg{display:flex;gap:6px;background:var(--soft);border-radius:calc(var(--r) * .9)}
      .seg button{flex:1;height:44px;border:0;border-radius:calc(var(--r) * .9);background:transparent;color:var(--ink);cursor:pointer;display:grid;place-items:center}
      .seg button[aria-pressed=true]{background:var(--c);color:var(--text-primary-color, #fff)}
      .seg button[aria-pressed=true].off{background:color-mix(in srgb, var(--ink) 40%, transparent)}
      .stp{display:flex;align-items:center;height:44px;border-radius:calc(var(--r) * .9);background:var(--soft);padding:0 4px}
      .stp button{width:40px;height:40px;border:0;background:transparent;color:var(--ink);font-size:20px;cursor:pointer;border-radius:10px}
      .stp output{flex:1;text-align:center;font-size:14px;color:var(--ink);font-variant-numeric:tabular-nums}
      .stp output[data-act]{align-self:stretch;display:flex;flex-direction:column;justify-content:center}
      .stp output small{display:block;font-size:11.5px;color:var(--mut);line-height:1.1}
      .sel{display:flex;align-items:center;gap:10px;height:44px;border-radius:calc(var(--r) * .9);background:var(--soft);padding:0 12px;color:var(--mut);--mdc-icon-size:18px}
      .sel{min-width:0;max-width:100%;box-sizing:border-box}
      .sel select,.sel input{flex:1;width:100%;border:0;background:transparent;font:inherit;font-size:14px;padding:0;color:var(--ink);min-width:0;color-scheme:inherit}
      .sel select{appearance:none;cursor:pointer}
      .sel select option{background:var(--card-background-color);color:var(--ink)}
      .sel:has(select)::after{content:'';border:5px solid transparent;border-top-color:var(--mut);margin-top:5px}
      .row2{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:8px}
      .acts{display:flex;gap:8px;align-items:center;justify-content:space-between;margin-top:10px;flex-wrap:wrap}
      .pn{display:inline-flex;align-items:center;gap:6px;font-size:13px;font-weight:600;border-radius:999px;padding:6px 12px;cursor:pointer;border:1px solid var(--divider-color);background:transparent;color:var(--mut);--mdc-icon-size:14px}
      .pn[aria-pressed=true]{background:var(--warning-color, #ffa600);border-color:var(--warning-color, #ffa600);color:#fff}
      .pn:disabled{opacity:.5;cursor:default}
      .socb{height:10px;border-radius:6px;background:var(--soft2);position:relative;overflow:hidden;margin-top:2px}
      .socb i{position:absolute;top:0;bottom:0;left:0;background:var(--c);border-radius:6px}
      .socb em{position:absolute;top:-2px;bottom:-2px;width:2px;background:var(--ink)}
      .warn{padding:8px;color:var(--error-color);font-size:13px}
      details.evd{background:var(--soft);border-radius:calc(var(--r) * .7);padding:7px 10px;font-size:12.5px}
      details.evd summary{cursor:pointer;display:flex;gap:8px;align-items:baseline;list-style:none;color:var(--ink);font-weight:600}
      details.evd summary::-webkit-details-marker{display:none}
      details.evd summary::before{content:"▸";color:var(--mut);transition:transform .15s}details.evd[open] summary::before{transform:rotate(90deg)}
      details.evd summary em{font-style:normal;font-weight:400;color:var(--mut);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0;flex:1;text-align:right;font-variant-numeric:tabular-nums}
      details.evd .evi{background:transparent;padding:0}
      .evi{margin:0 0 4px;font-size:12.5px;background:var(--soft);border-radius:calc(var(--r) * .7);padding:8px 10px}.evi b{color:var(--ink);font-weight:600;text-align:right}
      .chips{display:flex;gap:6px;flex-wrap:wrap}
      .evwarn{display:flex;gap:8px;align-items:flex-start;font-size:12.5px;line-height:1.4;padding:8px 10px;border-radius:calc(var(--r) * .7);
        color:var(--ink);background:color-mix(in srgb, var(--warning-color, #ffa600) 14%, transparent);border:1px solid color-mix(in srgb, var(--warning-color, #ffa600) 45%, transparent);--mdc-icon-size:18px}
      .evwarn ha-icon{color:var(--warning-color, #ffa600);flex:none}
      .sensh{font-size:12px;text-transform:uppercase;letter-spacing:.05em;color:var(--mut);margin-top:2px}
      .sensl{display:flex;flex-direction:column}
      .sens{display:flex;justify-content:space-between;align-items:center;gap:10px;width:100%;text-align:left;font:inherit;font-size:12.5px;color:var(--ink);
        background:transparent;border:0;border-top:1px solid var(--divider-color);padding:5px 2px;cursor:pointer}
      .sens span{min-width:0;color:var(--mut)}.sens small{display:block;font-size:11.5px;font-family:ui-monospace,Consolas,monospace;overflow-wrap:anywhere;opacity:.85}
      .sens b{font-weight:600;text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}.sens b.bad{color:var(--error-color, #db4437)}
      .chip2{display:inline-flex;align-items:center;gap:6px;font:inherit;font-size:13px;border-radius:999px;padding:6px 11px;cursor:pointer;border:1px solid var(--divider-color);background:transparent;color:var(--mut);--mdc-icon-size:15px}
      .chip2:disabled{opacity:.45;cursor:default}
      .chip2[aria-pressed=true]{color:var(--c);border-color:color-mix(in srgb, var(--c) 50%, transparent);background:color-mix(in srgb, var(--c) 12%, transparent);font-weight:600}
      .sel.dim{opacity:.5}
      .badge.st{color:var(--ink)}.badge.st.ok{background:color-mix(in srgb, var(--success-color, #43a047) 16%, transparent)}
      .badge.st.inf{background:color-mix(in srgb, var(--primary-color, #03a9f4) 18%, transparent)}.badge.st.amb{background:color-mix(in srgb, var(--warning-color, #ffa600) 22%, transparent)}
      .fld{position:relative;display:block;min-width:0;height:52px;border-radius:calc(var(--r) * .9);background:var(--soft)}
      .fld>span{position:absolute;left:12px;top:7px;font-size:12px;color:var(--mut);pointer-events:none;white-space:nowrap}
      .fld select,.fld input{appearance:none;width:100%;height:100%;box-sizing:border-box;border:0;border-radius:inherit;background:transparent;font:inherit;font-size:14.5px;color:var(--ink);padding:21px 12px 5px;color-scheme:inherit}
      .fld select{cursor:pointer;padding-right:28px;text-overflow:ellipsis}.fld select option{background:var(--card-background-color);color:var(--ink)}
      .fld:has(select)::after{content:'';position:absolute;right:12px;bottom:14px;border:5px solid transparent;border-top-color:var(--mut);pointer-events:none}
      .fld input::placeholder{color:var(--mut);opacity:1}
      .dials{display:grid;grid-template-columns:repeat(auto-fit,minmax(96px,1fr));gap:8px}
      .chip2.big{min-height:40px;padding:6px 14px;color:var(--ink)}.chip2.big[aria-pressed=true]{color:var(--ink);border-color:var(--c);background:color-mix(in srgb, var(--c) 16%, transparent)}
      .seg button.txt{height:auto;min-height:44px;font-size:14px;font-weight:600;padding:4px 6px}
      .chk{display:flex;align-items:center;gap:9px;font-size:13px;line-height:1.3;cursor:pointer;color:var(--ink);min-width:0}.chk input{width:20px;height:20px;flex:none;margin:0;accent-color:var(--c)}
      .pb{display:flex;align-items:flex-end;gap:2px;height:52px;border-bottom:1px solid var(--divider-color)}
      .pb i{flex:1;border-radius:2px 2px 0 0;background:color-mix(in srgb, var(--ink) 34%, transparent)}.pb i.qt{background:color-mix(in srgb, var(--ink) 13%, transparent)}.pb i.run{background:var(--c)}
      .pbt{display:flex;justify-content:space-between;font-size:12px;color:var(--mut);padding-top:3px;font-variant-numeric:tabular-nums}
      .pl{font-size:14px;color:var(--ink);margin-top:6px;min-height:19px}.pl .bad{color:var(--error-color, #db4437)}
      .go,.pri,.sec{min-height:46px;border:0;border-radius:calc(var(--r) * .9);font:inherit;font-size:14.5px;font-weight:600;cursor:pointer;padding:6px 10px}
      .go{min-height:50px;font-size:16px}.go,.pri{background:var(--c);color:var(--text-primary-color, #fff)}.sec{background:var(--soft);color:var(--ink)}
      .sec.red{background:color-mix(in srgb, var(--error-color, #db4437) 13%, transparent);color:color-mix(in srgb, var(--error-color, #db4437) 72%, var(--ink))}
      .go:disabled{background:var(--soft2);color:var(--mut);cursor:default}.pri:disabled,.sec:disabled,.qb button:disabled{opacity:.5;cursor:default}
      .lim{border-top:1px solid var(--divider-color,#e0e0e0);padding-top:12px}.lim .hint{margin-top:6px}.lim .chip2{justify-content:flex-start}.held .bad{color:var(--error-color,#db4437);font-weight:500}
      .bts{display:flex;gap:8px}.bts button{flex:1 1 0;min-width:0}
      .qb{display:flex;flex-wrap:wrap;gap:8px}
      .qb button{flex:1 1 auto;display:flex;align-items:center;justify-content:center;gap:8px;min-height:46px;padding:6px 14px;font:inherit;font-size:14.5px;font-weight:600;color:var(--ink);cursor:pointer;
        border:1px solid color-mix(in srgb, var(--c) 55%, transparent);border-radius:calc(var(--r) * .9);background:color-mix(in srgb, var(--c) 10%, transparent);--mdc-icon-size:20px}
      .qb button ha-icon{color:var(--c);flex:none}.qb button span{min-width:0;overflow-wrap:anywhere}
      .qb button.del{border-color:color-mix(in srgb, var(--error-color, #db4437) 50%, transparent);background:transparent}.qb button.del ha-icon{color:var(--error-color, #db4437)}
      .lnk{align-self:center;min-height:36px;border:0;background:transparent;font:inherit;font-size:13px;color:var(--mut);text-decoration:underline;text-underline-offset:3px;cursor:pointer;padding:4px 10px}
      .mng{display:flex;gap:8px}.mng .fld{flex:1}.mng .sec{min-width:76px}
      .bigt{font-size:25px;font-weight:500;line-height:1.2;color:var(--ink);font-variant-numeric:tabular-nums}.sub2{font-size:14px;color:var(--mut);margin-top:3px;overflow-wrap:anywhere}
      .tiles{margin:0}@container (max-width:340px){.tiles{gap:5px}.tiles .tc{padding:7px 6px}.tiles .tc b{font-size:14px}}
      .needs{display:flex;align-items:center;gap:7px;--mdc-icon-size:18px}.needs ha-icon{color:var(--warning-color, #ffa600)}
      .sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)}
      @container (max-width:370px){.badge .bt{display:none}.badge{padding:6px}}
    </style>`;
  }
}

// ---------------------------------------------------------------------- editor
class PowerControllerObjectCardEditor extends HTMLElement {
  setConfig(config) { this._config = { ...config }; this._render(); }
  set hass(hass) { this._hass = hass; this._render(); }

  // 2.17.0: the manual controls are read from the control entity itself
  _control() {
    const id = this._config.control_entity || this._hass.states[this._config.entity]?.attributes?.entities?.control;
    return id ? this._hass.states[id] : undefined;
  }

  _render() {
    if (!this._hass || !this._config) return;
    if (!this._form) {
      this._form = document.createElement("ha-form");
      this._form.computeLabel = (s) => ({
        entity: "Device plan sensor (sensor.pc_<device>_plan)", control_entity: "Control entity (optional, auto-detected)",
        name: "Name (optional)", icon: "Icon (optional)", show_plan: "Show 24-hour plan strip",
        show_distribution: "Show distribution status", show_targets: "Show target controls when committed",
        show_correction: "Show warmer / colder (± 2.5 °C correction, reset at bedtime)",
        show_room_state: "Show bedroom sleep buttons (Follow the house / Sleeping / Awake)",
        show_controls: "Show program and start controls (dishwasher, washer, dryer)",
        manual_features: "Controls shown when not controlled by Power Controller (manual)",
        manual_modes: "Modes offered on the card",
      }[s.name] || s.name);
      this._form.computeHelper = (s) => ({
        manual_features: "The controls this device has.",
        manual_modes: "The device's own modes – e.g. only Heat and Off.",
      }[s.name]);
      this._form.addEventListener("value-changed", (ev) => {
        this._config = ev.detail.value;
        this.dispatchEvent(new CustomEvent("config-changed", { detail: { config: this._config }, bubbles: true, composed: true }));
        this._render();
      });
      this.appendChild(this._form);
    }
    this._form.hass = this._hass;
    const ctrl = this._control();
    const { features, modes } = pcEntityFeatures(ctrl);
    const chosen = Array.isArray(this._config.manual_features) ? this._config.manual_features : features.map(([k]) => k);
    const schema = [
      { name: "entity", required: true, selector: { entity: { filter: { integration: "power_controller", domain: "sensor" } } } },
      { name: "control_entity", selector: { entity: { filter: [{ domain: ["climate", "water_heater", "switch", "input_boolean"] }] } } },
      { type: "grid", name: "", schema: [{ name: "name", selector: { text: {} } }, { name: "icon", selector: { icon: {} } }] },
      { name: "show_plan", selector: { boolean: {} } },
      { name: "show_distribution", selector: { boolean: {} } },
      { name: "show_targets", selector: { boolean: {} } },
      { name: "show_room_state", selector: { boolean: {} } },
      { name: "show_correction", selector: { boolean: {} } },
      { name: "show_controls", selector: { boolean: {} } },
    ];
    if (features.length) schema.push({ name: "manual_features", selector: { select: { multiple: true, mode: "list", options: features.map(([value, label]) => ({ value, label })) } } });
    if (modes.length && chosen.includes("modes")) {
      schema.push({ name: "manual_modes", selector: { select: { multiple: true, mode: "list", options: modes.map((m) => ({ value: m, label: pcTitle(m) })) } } });
    }
    const sig = JSON.stringify([ctrl?.entity_id, features, modes, chosen.includes("modes")]);
    if (sig !== this._schemaSig) { this._schemaSig = sig; this._form.schema = schema; }
    const data = { show_plan: true, show_distribution: true, show_targets: true, show_room_state: true, show_correction: false, show_controls: true,
      manual_features: features.map(([k]) => k), manual_modes: [...modes], ...this._config };
    const dsig = JSON.stringify(data);
    if (dsig !== this._dataSig) { this._dataSig = dsig; this._form.data = data; }
  }
}

if (!customElements.get("power-controller-object-card")) {
  customElements.define("power-controller-object-card", PowerControllerObjectCard);
  customElements.define("power-controller-object-card-editor", PowerControllerObjectCardEditor);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "power-controller-object-card",
    name: "Power Controller object",
    description: "Controls one Power Controller device: committed/uncommitted, distribution status, 24 h plan and targets.",
    preview: true,
    documentationURL: "https://github.com/Kjelljk/Home-Energy-Management-System",
  });
  console.info(`%c POWER-CONTROLLER-OBJECT-CARD %c ${PC_CARD_VERSION} `, "background:#03a9f4;color:#fff", "");
}
