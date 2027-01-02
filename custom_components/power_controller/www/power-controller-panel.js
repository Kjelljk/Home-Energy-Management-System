/*
 * Power Controller – super-user panel (sidebar, admin only).
 *
 * Pages, one per functional module:
 *   Overview      – NOW & HISTORY (KPIs, live power per device, phases V/A, ±3 days) and PLAN (ahead)
 *   Price         – price model, all-in price 72 h, grid tariff, Norgespris remaining, Norgespris vs. spot
 *   Plan          – 72 h plan (incl. forecast for uncommitted devices), occupancy 7 days, plan vs. actual
 *   Distribution  – live flow: grid → limiters → distribution → devices, incl. lending
 *   Devices       – the object cards
 *   Reports       – consumption per device / category by day, week, month, year; benchmark (2.20.0)
 *   Settings      – sub-menu: General, Schedules (house schedule + own schedules), Priorities,
 *                   Prices (energy price, grid prices, supplier mark-up), Learned models (thermal / hot water / appliances), Notifications
 *
 * Data: websocket "power_controller/overview" every 10 s; recorder history/statistics every 60 s.
 * Styling (2.25.0): own "Nordic" light/dark theme (tokens on :host, mapped onto the Home Assistant
 *          variables the page uses), bundled Inter font (www/fonts, SIL OFL). Left menu on wide screens,
 *          bottom menu on phones. No external dependencies.
 */
const PCP_VERSION = "2.31.0";
const PCP_IMG = "/power_controller_frontend/img";
const PCP_FONT = "/power_controller_frontend/fonts/InterVariable.woff2";
// 2.25.0: series colours are theme tokens (--pc-c0 … --pc-c9, light and dark values in _css)
const PCP_COLORS = [...Array(10).keys()].map((i) => `var(--pc-c${i})`);
const PCP_STATUS = {
  running: ["Running", "ok"], lent: ["Idle · lent", "info"], waiting: ["Waiting", "mut"], blocked: ["Blocked", "warn"],
  shedding: ["Shedding", "bad"], priority_now: ["Priority now", "warn"], paused: ["Paused", "warn"], manual: ["Not controlled", "mut"],
};
const PCP_OCC = {
  home_awake: ["Home & awake", "var(--pc-c2)"], home_office: ["Home office", "var(--pc-c3)"],
  away_work: ["Away", "var(--pc-meas)"], sleep: ["Sleeping", "var(--pc-c9)"], out_of_town: ["Out of town", "var(--pc-base)"],
};
// 2.25.4: Mode / Occupancy (2.29.1: and Priority) controls on the panel (server setting panel_ui, the same for every user)
const PCP_UI_DEFAULTS = { head_mode: true, head_occupancy: true, ov_mode: false, ov_occupancy: false, head_priority: true, ov_priority: false };
const PCP_MODE_ICON = { Home: "mdi:home", Away: "mdi:home-lock", Arriving: "mdi:home-import-outline" };
const PCP_OCC_ICON = { home_awake: "mdi:account", sleep: "mdi:sleep", away_work: "mdi:home-export-outline" };
const PCP_PRIO_ICON = { Normal: "mdi:format-list-numbered", Comfort: "mdi:sofa-outline", "Hot Water": "mdi:water-boiler", "EV Boost": "mdi:car-electric-outline", Economy: "mdi:piggy-bank-outline" };
const PCP_TYPE = { climate_heating: "Heating", climate_hotwater: "Hot water", ev_charger: "EV charger", switch: "Switch", appliance: "Appliance", simple_appliance: "Simple appliance", pipe_heating: "Pipe heating" };
const PCP_TABS = [["ov", "Overview"], ["pr", "Price"], ["pl", "Plan"], ["di", "Distribution"], ["dv", "Devices"], ["rp", "Reports"], ["se", "Settings"]];
// 2.25.0: left menu (icons) and a one-line summary under the page title
const PCP_ICON = { ov: "mdi:view-dashboard-outline", pr: "mdi:chart-line", pl: "mdi:calendar-clock-outline", di: "mdi:source-branch",
  dv: "mdi:power-plug-outline", rp: "mdi:chart-bar", se: "mdi:tune-variant" };
const PCP_SUM = { ov: "Now & history, and the plan ahead", pr: "All-in price, grid tariff and Norgespris", pl: "Energy plan, occupancy and plan vs. actual",
  di: "Live power flow and the distribution decisions", dv: "The device cards", rp: "Usage, cost and savings per period", se: "Configuration of Power Controller" };
// phone bottom menu: four pages + More (the rest)
const PCP_BNAV = ["ov", "pr", "pl", "dv"];
// 2.15.0: Settings has its own menu; Schedules and Priorities moved in here
const PCP_SUBS = [["gen", "General"], ["sch", "Schedules"], ["prs", "Presence"], ["pri", "Priorities"], ["tar", "Prices"], ["mod", "Learned models"], ["not", "Notifications"]];
const PCP_CAT = { alarm: "Alarm", error: "Error", irregular: "Irregular", prewarning: "Early warning", decision: "Decision", info: "Info", resolved: "Back to normal" };
/* ---- help texts for the Settings page (key = entity key) ---- */
const PCP_HELP = {
  price_model: "Which energy price you pay. Decides the energy part of the hourly/15-minute price the planner optimises against. The grid tariff is added on top in all models.",
  norgespris: "Fixed Norgespris energy price, NOK/kWh excl. VAT, as set by the authorities. Used up to the monthly volume.",
  norgespris_volume: "Monthly volume (kWh) at Norgespris. Consumption above it is billed at spot price.",
  supplier_markup: "Your electricity supplier's mark-up per kWh excl. VAT (spot agreements). Added to the energy price.",
  support_threshold: "Strømstøtte: the state pays a share of the spot price above this level (NOK/kWh excl. VAT).",
  support_rate: "Strømstøtte: the share (%) of the spot price above the threshold that is covered, as set by the authorities.",
  vat: "VAT in percent. All prices you enter excl. VAT are multiplied by (1 + VAT).",
  tariff: "Capacity step (kapasitetsledd) you aim to stay inside. The limiter keeps every hour below this step. If the month's top-3 hours point to a higher step, you are asked to accept it – Power Controller never takes a higher step by itself.",
  shadow_model: "The price model the shadow evaluation compares your bill against. It never controls anything.",
  shadow_extra_fee: "Extra fixed monthly cost of the alternative agreement in the comparison, on top of your own supplier's monthly fee (which is counted on both sides). 0 = same supplier fee.",
  grid_default: "Grid energy charge (energiledd) for all hours that are not covered by a period, e.g. nights and weekends.",
  grid_fee: "Consumption tax (forbruksavgift) + Enova fee per kWh. Added to every hour.",
  grid_period: "Grid energy charge for this period of the price list in use. Hours, days and months are edited under Settings → Prices → Grid prices.",
  occupancy_select: "The situation right now. Set it yourself or from an automation; it stays until changed. It decides the current hour until the next change in the house schedule (e.g. wake-up time); the house schedule (Settings → Schedules) decides later hours.",
  priority_profile: "Temporarily shifts the weights of the plan priority list for groups of devices, without rearranging the list. Only affects planning, not real-time distribution.",
  arrival_time: "When you expect to be home again (with Mode Away/Arriving). Heating starts in time to be warm at arrival.",
  departure_time: "When you plan to leave (with Mode Home). Used for planning only – it never switches anything by itself. Cleared when Mode turns Home after the trip.",
  baseload_24h: "Consumption that Power Controller does not control and that runs all day (fridge, network, standby), kW.",
  baseload_daytime: "Extra uncontrolled consumption while someone is home and awake (cooking, lights, TV), kW.",
  capacity_buffer: "Margin below the capacity step, kWh per hour. With a 5 kW step and 0.15, Power Controller aims for at most 4.85 kWh in an hour and keeps the average of the month's three highest days at or below 4.85. A larger buffer is safer against meter differences and loads that react slowly; a smaller one gives a little more room.",
  internal_limit: "The rating of your main fuse or breaker, per phase (A). The plan never goes above it. How long a short overload is tolerated is set on the hub (manual, section 5.7).",
  cmd_interval: "Minimum time between two commands to the same device (setpoint or charging current). Reductions that protect the tariff step or a phase are sent at once.",
  regulated_interval: "Minimum time between setpoint changes for heaters regulated by an external room sensor (typically heat pumps). Longer than for other devices to avoid wearing the compressor with frequent up/down changes. In the first 30 minutes after a device is committed, up to 3 corrections may follow at the normal interval. Urgent reductions still go out at once.",
  ev_min_step: "The EV charging current is only changed when the new value differs by at least this many amperes (start/stop always allowed).",
  setpoint_min_step: "A climate setpoint is only changed when the new value differs by at least this many degrees.",
  climate_shortfall: "A controlled heater may stay in another mode or fan speed (e.g. Low or Silent for less noise) as long as the room keeps its temperature. If the room is this far below its target for 30 minutes, Power Controller sets the normal mode and fan (Configure the device: e.g. heat / auto) again and sends a warning.",
  climate_reset_hour: "Every night at this hour every controlled heater gets its normal mode and fan again (e.g. heat / auto), so a quiet setting is not forgotten.",
  ev_pause_penalty: "Each pause between two EV charging blocks means one more stop and start (wear on the charger, and a cold battery spends energy warming up again). The plan only splits a charge when the split saves more than this, NOK per extra pause. 0 = cheapest hours only.",
  arrival_warm_c: "At this outdoor temperature or above, the rooms reach their target the first time below before the arrival.",
  arrival_warm_h: "Hours before the arrival at the mild temperature. 0 = warm exactly on arrival.",
  arrival_cold_c: "The second point of the straight line. The average outdoor temperature of the last 24 hours before the arrival is used.",
  arrival_cold_h: "Hours before the arrival at the cold temperature.",
  log_days: "How many days of the decision log are kept on this Home Assistant (about 3–6 MB per day; the download is packed to about a tenth). 0 = no log. The log is only written locally; it leaves the machine only when you download it below.",
  ev_opt_min: "The plan charges at this current or more where the hour allowance has room: a car spends a roughly fixed power on battery heating and electronics while it charges, so a low current loses a large share of the energy (in the cold up to a quarter). Lower currents are only used to keep a charge going instead of pausing it. While charging, unused room in the hour also tops the car up to this current.",
  ev_opt_max: "Above this current the losses grow again (heat in cables and battery). The plan stays at or below it unless the hours are too few for the charge.",
  ev_loss_warm: "Share of the energy from the grid that does not end up in the battery when charging at the optimal current at +15 °C outdoors. The plan buys this much extra energy. 0 = no loss counted.",
  ev_preheat_mild: "Power the car takes for cabin preheating at +15 °C outdoors. A start value: with a power sensor on the charger the real power is learned when the car preheats without charging.",
  ev_preheat_cold: "The same at −10 °C. In between it follows the outdoor temperature (the car's own reading when it has one).",
  ev_loss_cold: "The same at −10 °C (in between it is interpolated from the outdoor forecast). Right after plug-in the battery is still warm from driving: the warm value is used, moving to the cold one over 3 hours without charging.",
  comfort_tolerance: "How far below the comfort temperature a room may be when a comfort period starts (and during it). Below that the plan pays a very high price, so the warm-up starts early enough even when the morning hours are dear. Within the tolerance the room's priority decides. Smaller = warmer mornings, more energy.",
  ev_min_block: "EV charging blocks shorter than this are always merged into the next block, whatever the price (a short block spends much of its energy warming the battery). A charge smaller than one block stays one short block, and a running charge with little left goes on to the target. 0 = off.",
  ev_delay_penalty: "For EVs without a deadline. Waiting is free for the first 24 hours (the cheapest hours tonight/tomorrow are simply used). From 24 to 48 hours a fifth of this counts, so a charge that needs two nights waits for the second one; beyond 48 h it costs this much per kWh and hour, so charging is not postponed for days to save a few øre. 2 øre/kWh/h: waiting 20 h beyond the first 24 must save more than 8 øre/kWh.",
};
// 2.26.0: order of the two times – a primary residence: Departure, Arrival; a cabin: Arrival, Departure
const pTimes = (d, arr, dep) => (d?.residence === "part_time" ? arr + dep : dep + arr);
const PCP_OPT_HELP = {
  price_model: {
    "Norgespris": "Fixed energy price up to the monthly volume, spot price above it. Little price variation – the grid tariff (day/night) and the capacity charge matter most.",
    "Spot + electricity support": "Nord Pool spot price; the state covers a share of the price above the threshold (strømstøtte). Large price variation – moving load in time pays off.",
    "Spot": "Plain Nord Pool spot price without support.",
  },
  shadow_model: {
    "Off": "No comparison.",
    "Spot + electricity support": "Compare with what you would have paid on spot with strømstøtte, planned for spot prices.",
    "Spot": "Compare with plain spot price.",
  },
  mode: {
    "Home": "Living at home; you may be out during the day. Normal schedule and occupancy.",
    "Away": "Out of town. Out-of-town temperatures; the occupancy selector is ignored.",
    "Arriving": "On the way home. Heating starts so the house is warm at the arrival time.",
  },
  occupancy_select: {
    "Home and awake": "Comfort rooms are never lowered, even if the schedule says bedtime.",
    "Sleeping": "Night temperatures now; the morning follows the schedule.",
    "Away": "Lower now; pre-heating for the expected return follows the house schedule. After the scheduled return the house is kept warm.",
  },
  priority_profile: {
    "Normal": "The priority list as it is.",
    "Comfort": "Heating and hot water weigh 10× more: comfort wins over the EV when capacity is short.",
    "Hot Water": "Plenty of hot water: the tank is kept within 5 °C of its nominal temperature, also in expensive hours, and weighs 10× more than heating and the EV when capacity is short.",
    "EV Boost": "The EV weighs 10× more: the car gets its energy before heating gives way.",
    "Economy": "All weights × 0.3: more willing to accept a slightly cooler room or less charging in expensive hours.",
  },
};
const PCP_THERMAL_HELP = {
  room: "Average of the room temperature sensors of the heaters in this zone.",
  loss: "How much heat the zone loses per degree of difference between indoor and outdoor temperature. Lower = better insulated. Example: 60 W/°C at 21 °C inside and 0 °C outside = 1.26 kW.",
  cap: "How much heat it takes to raise the zone 1 °C (air, furniture, walls). Higher = the room heats up and cools down more slowly, and pre-heating stores more.",
  tau: "Heat capacity ÷ heat loss: how quickly the room drifts towards the outdoor temperature without heating. A long time constant means pre-heating lasts longer.",
  hold: "Heat needed to keep 21 °C at the given outdoor temperature (heat, not electricity: a heat pump with a COP table uses this divided by its COP).",
  cool: "How much the room cools in 2 hours without heating, starting at 21 °C with 0 °C outside.",
  warm: "How much earlier than the model's estimate the warm-up starts. Learned at the start of each comfort period: if the room was below the comfort temperature, the margin grows by 15 min per 0.5 °C (up to 2 h); if it was warm in time, it shrinks by 5 min.",
  err: "How far the model's prediction was from the measured temperature, smoothed. Falling values mean the model is learning; below ~0.1 °C is good.",
  samples: "Number of 15-minute steps the model has learned from. Steps are skipped when the window is open or nothing changes (no heating and little indoor–outdoor difference). Learning: < 30 steps, settling: < 200 or error > 0.3 °C, then stable. Unreliable: a value is stuck at its limit – the plan uses the start values.",
};
const PCP_HW_HELP = {
  loss: "Heat the tank loses per °C it is warmer than the room (W/°C). Learned from quiet periods (element off, no tapping). Lower = better insulated tank.",
  lossday: "Energy lost in 24 hours if the tank is kept at 65 °C (room 20 °C) – paid whether hot water is used or not.",
  cool: "How fast the tank cools at 65 °C without heating or tapping.",
  heat: "How fast the tank heats with the element on (°C per hour). The planner needs this to know how early to start.",
  use: "Hot water used per day (kWh), learned separately for workdays and days off. The bars show when during the day it is used; the planner heats before those hours.",
  samples: "15-minute steps evaluated. Quiet steps (no heating, slow cooling) teach the standby loss; the rest teach the use profile. Learning: < 3 days, settling: < 10 days, then stable.",
};
const PCP_MIN_VALID_V = 100;     // voltages below this are treated as missing
const PCP_FS_ICON = '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path fill="currentColor" d="M5 5h5v2H7v3H5V5m9 0h5v5h-2V7h-3V5m3 9h2v5h-5v-2h3v-3m-7 3v2H5v-5h2v3h3z"/></svg>';
// 2.25.0: the phases the grid has (single-phase 230 V IT: L1-L2 only)
const pPh = (d) => (Array.isArray(d?.phases_used) && d.phases_used.length ? d.phases_used : ["L1", "L2", "L3"]);
const pE = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pN = (v) => (v === null || v === undefined || v === "" || isNaN(Number(v)) ? null : Number(v));
const pF = (v, d = 2, fb = "–") => (pN(v) === null ? fb : Number(v).toFixed(d));
// 2.25.4: time left, e.g. 45 min / 5 h 10 min / 3 days
const pDur = (h) => { const m = Math.max(0, Math.round(h * 60)); return m < 60 ? `${m} min` : m < 2880 ? `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ""}` : `${Math.round(m / 1440)} days`; };
// 2.30.3: a phase's overload state in words. "Overload reserve" = how much of the tolerance is left (100 % = full)
const pOver = (p, rated) => {
  const a = `${pF(rated, 0)} A`, b = pN(p?.budget_pct), pc = `overload reserve ${pF(b, 0)} %`;
  if (p?.state === "limiting") return `being brought down to ${a} · ${pc}${b !== null && b < 10 ? ", new overloads are tolerated from 10 %" : ""}`;
  if (p?.state === "accepting") return `above ${a}, tolerated for now · ${pc} left`;
  return b === null ? "OK" : b >= 99.5 ? "OK · overload reserve full" : `OK · ${pc}, refilling`;
};
const pHH = (d) => `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
/* live power text for a device: controlled = live / granted, not controlled = measured only */
const pEst = (x) => (["measured", "measured_current", "off", undefined].includes(x.power_source) ? "" : "*");
const pLive = (x) => (x.committed ? `${pF(x.live_kw)}${pEst(x)} / ${pF(x.allocated_kw)} kW`
  : (x.power_source === "measured" ? `${pF(x.live_kw)} kW measured`
    : x.power_source === "hvac_action" ? `${pF(x.live_kw)} kW (from heating/idle)` : "no power sensor"));
const pNok = (v) => (pN(v) === null ? "–" : Math.round(v).toLocaleString("nb-NO"));
const pDay = (d) => d.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });
const pMs = (v) => (typeof v === "number" ? (v > 1e12 ? v : v * 1000) : Date.parse(v));
// 2.24.1: an axis label shows its real value (4.5, not a rounded 5)
const pcTick = (v) => String(+v.toFixed(2));
const niceMax = (m) => { const s = m <= 1 ? 0.25 : m <= 3 ? 0.5 : m <= 10 ? 1 : m <= 30 ? 5 : 10; return Math.max(s, Math.ceil(m / s) * s); };

/* ---------------------------------------------------------------- chart helpers (SVG) */
/* zoom: o.view = {a, b (visible fraction of the x range), y (vertical magnification)} */
function pcZoomBar(o) {
  const v = o.view; if (!v) return { ...o, off: 0 };
  const N = Math.max(1, o.n), i0 = Math.max(0, Math.min(N - 2, Math.floor(v.a * N))), i1 = Math.max(i0 + 2, Math.min(N, Math.ceil(v.b * N)));
  const sl = (arr) => (arr || []).slice(i0, i1);
  return { ...o, n: i1 - i0, off: i0, times: sl(o.times), bars: (o.bars || []).map((b) => ({ ...b, values: sl(b.values) })),
    lines: (o.lines || []).map((l) => ({ ...l, values: sl(l.values) })), cap: o.cap ? { ...o.cap, values: sl(o.cap.values) } : undefined,
    nowIdx: o.nowIdx === undefined || o.nowIdx === null ? o.nowIdx : o.nowIdx - i0 };
}

function pcBarChart(svg, width, o) {
  o = pcZoomBar(o);
  const yz = Math.max(1, o.view?.y || 1);
  // o: {n, times[], bars:[{id,name,color,values,opacity}], lines:[{name,color,values,axis,dash,step,width}],
  //     cap:{values,label}, nowIdx, focusId, height, yLabel, yrLabel, dimBefore}
  const W = Math.max(280, width), Ht = o.height || (W < 520 ? 230 : 280), L = 40, R = o.lines?.some((l) => l.axis === "r") ? 46 : 12, T = 14, B = 30;
  const iw = W - L - R, ih = Ht - T - B, n = Math.max(1, o.n), bw = iw / n;
  const step = n <= 30 ? (W < 560 ? 3 : 1) : n <= 60 ? (W < 560 ? 6 : 3) : (W < 560 ? 12 : 6);
  let kmax = 0.5;
  for (let t = 0; t < n; t++) {
    let acc = 0; for (const b of o.bars) acc += Math.max(0, pN(b.values[t]) ?? 0);
    kmax = Math.max(kmax, acc, o.cap ? pN(o.cap.values[t]) ?? 0 : 0);
    for (const l of o.lines || []) if (l.axis !== "r") kmax = Math.max(kmax, pN(l.values[t]) ?? 0);
  }
  kmax = niceMax(kmax * 1.05 / yz);
  const rv = (o.lines || []).filter((l) => l.axis === "r").flatMap((l) => l.values.map(pN).filter((x) => x !== null));
  const pmax = rv.length ? niceMax(Math.max(...rv) * 1.1 / yz) : 1;
  const cid = `clip-${svg.id || "c"}`;
  let c = "";   // clipped plot content
  const yk = (v) => T + ih - ih * v / kmax, yp = (v) => T + ih - ih * v / pmax;
  let s = "";
  for (let g = 0; g <= 4; g++) {
    const y = T + ih - ih * g / 4;
    s += `<line x1="${L}" x2="${L + iw}" y1="${y}" y2="${y}" class="gl"/><text x="${L - 6}" y="${y + 4}" text-anchor="end" class="tx">${pcTick(kmax * g / 4)}</text>`;
    if (R > 20) s += `<text x="${L + iw + 6}" y="${y + 4}" class="tx">${(pmax * g / 4).toFixed(2)}</text>`;
  }
  if (o.yLabel) s += `<text x="${L}" y="${T - 4}" class="tx">${o.yLabel}</text>`;
  if (o.yrLabel && R > 20) s += `<text x="${L + iw}" y="${T - 4}" text-anchor="end" class="tx">${o.yrLabel}</text>`;
  if (o.nowIdx !== undefined && o.nowIdx !== null && o.nowIdx >= 0) {
    s += `<rect x="${L}" y="${T}" width="${bw * Math.min(n, o.nowIdx)}" height="${ih}" class="past"/>`;
  }
  for (let t = 0; t < n; t++) {
    const ts = o.times[t], x = L + t * bw;
    const whole = ts && ts.getMinutes() === 0;
    if (whole && ts.getHours() === 0) s += `<line x1="${x}" x2="${x}" y1="${T}" y2="${T + ih}" class="dl"/><text x="${x + 4}" y="${T + 11}" class="tx b">${ts.toLocaleDateString(undefined, { weekday: "short" })}</text>`;
    if (whole && ts.getHours() % step === 0) s += `<text x="${x}" y="${Ht - 10}" text-anchor="middle" class="tx">${String(ts.getHours()).padStart(2, "0")}</text>`;
    let acc = 0;
    for (const b of o.bars) {
      const v = Math.max(0, pN(b.values[t]) ?? 0); if (v <= 0) continue;
      const op = (o.focusId && o.focusId !== b.id ? 0.15 : 1) * (b.opacity ?? 0.92);
      c += `<rect x="${x + bw * 0.1}" y="${yk(acc + v)}" width="${Math.max(1, bw * 0.8)}" height="${Math.max(0.5, ih * v / kmax - 0.4)}" rx="1.2" fill="${b.color}" opacity="${op}"${b.hatch ? ' class="hatch"' : ""}/>`;
      acc += v;
    }
  }
  if (o.cap) {
    let d = ""; for (let t = 0; t < n; t++) { const v = pN(o.cap.values[t]); if (v === null) continue; const y = yk(v); d += `${d ? "L" : "M"}${L + t * bw},${y}L${L + (t + 1) * bw},${y}`; }
    if (d) c += `<path d="${d}" class="cap"/><text x="${L + iw - 4}" y="${yk(pN(o.cap.values[n - 1]) ?? 0) - 5}" text-anchor="end" class="tx capt">${o.cap.label}</text>`;
  }
  for (const l of o.lines || []) {
    let d = ""; const yf = l.axis === "r" ? yp : yk;
    for (let t = 0; t < n; t++) {
      const v = pN(l.values[t]); if (v === null) { if (l.gap) d += " "; continue; }
      const x = L + t * bw, y = yf(v);
      d += l.step ? `${d && !d.endsWith(" ") ? "L" : "M"}${x},${y}L${x + bw},${y}` : `${d && !d.endsWith(" ") ? "L" : "M"}${x + bw / 2},${y}`;
    }
    if (d) c += `<path d="${d.replace(/ M/g, "M")}" fill="none" stroke="${l.color}" stroke-width="${l.width || 1.7}"${l.dash ? ` stroke-dasharray="${l.dash}"` : ""}/>`;
  }
  s += `<defs><clipPath id="${cid}"><rect x="${L}" y="${T}" width="${iw}" height="${ih}"/></clipPath></defs><g clip-path="url(#${cid})">${c}</g>`;
  if (o.nowIdx !== undefined && o.nowIdx !== null && o.nowIdx >= 0 && o.nowIdx <= n) {
    const x = L + bw * o.nowIdx;
    s += `<line x1="${x}" x2="${x}" y1="${T}" y2="${T + ih}" class="nowl"/><text x="${x + 3}" y="${T + ih - 4}" class="tx nowt">now</text>`;
  }
  s += `<line class="hv" x1="0" x2="0" y1="${T}" y2="${T + ih}" style="opacity:0"/>`;
  svg.setAttribute("viewBox", `0 0 ${W} ${Ht}`); svg.setAttribute("height", Ht); svg.innerHTML = s;
  return { L, bw, n, W, T, ih, iw, off: o.off || 0, zoomed: !!(o.view && (o.view.a > 0 || o.view.b < 1 || (o.view.y || 1) > 1)) };
}

function pcTsChart(svg, width, o) {
  // o: {t0, t1, series:[{name,color,points:[[ms,v]],axis:'l'|'r',width}], stacked:[{name,color,values[]}] (binned), bins, yLabel, yrLabel, height}
  const W = Math.max(280, width), Ht = o.height || 220, L = 40, R = o.series?.some((x) => x.axis === "r") ? 46 : 12, T = 14, B = 26;
  const bT0 = o.t0, bStep = o.bins ? (o.t1 - o.t0) / o.bins : 0, yz = Math.max(1, o.view?.y || 1);
  if (o.view) { const sp0 = o.t1 - o.t0; o = { ...o, t0: bT0 + o.view.a * sp0, t1: bT0 + o.view.b * sp0 }; }
  const iw = W - L - R, ih = Ht - T - B, span = Math.max(1, o.t1 - o.t0);
  const xs = (ms) => L + iw * (ms - o.t0) / span;
  let lmax = 0.1, rmin = Infinity, rmax = -Infinity;
  if (o.stacked) for (let i = 0; i < o.bins; i++) { let a = 0; for (const st of o.stacked) a += Math.max(0, st.values[i] ?? 0); lmax = Math.max(lmax, a); }
  for (const se of o.series || []) for (const [, v] of se.points) { if (v === null || v === undefined || isNaN(v)) continue; if (se.axis === "r") { rmin = Math.min(rmin, v); rmax = Math.max(rmax, v); } else lmax = Math.max(lmax, v); }
  lmax = niceMax(lmax * 1.05 / yz);
  if (rmin === Infinity) { rmin = 0; rmax = 1; }
  else if (o.rWindow) { rmin = Math.min(o.rWindow[0], Math.floor(rmin - 1)); rmax = Math.max(o.rWindow[1], Math.ceil(rmax + 1)); }
  else { rmin = Math.floor(rmin - 1); rmax = Math.ceil(rmax + 1); }
  if (yz > 1) { const mid = (rmin + rmax) / 2, half = (rmax - rmin) / 2 / yz; rmin = mid - half; rmax = mid + half; }
  const cid = `clip-${svg.id || "t"}`;
  const yl = (v) => T + ih - ih * v / lmax, yr = (v) => T + ih - ih * (v - rmin) / (rmax - rmin);
  let s = "";
  for (let g = 0; g <= 4; g++) {
    const y = T + ih - ih * g / 4;
    s += `<line x1="${L}" x2="${L + iw}" y1="${y}" y2="${y}" class="gl"/><text x="${L - 6}" y="${y + 4}" text-anchor="end" class="tx">${pcTick(lmax * g / 4)}</text>`;
    if (R > 20) s += `<text x="${L + iw + 6}" y="${y + 4}" class="tx">${(rmin + (rmax - rmin) * g / 4).toFixed(rmax - rmin < 8 ? 1 : 0)}</text>`;
  }
  if (o.yLabel) s += `<text x="${L}" y="${T - 4}" class="tx">${o.yLabel}</text>`;
  if (o.yrLabel && R > 20) s += `<text x="${L + iw}" y="${T - 4}" text-anchor="end" class="tx">${o.yrLabel}</text>`;
  const ticks = o.tickEveryMs && span > 2 * o.tickEveryMs ? o.tickEveryMs : span <= 1800e3 ? 5 * 60e3 : span <= 3 * 3600e3 ? (W < 500 ? 30 : 15) * 60e3 : span <= 12 * 3600e3 ? (W < 500 ? 3 : 1) * 3600e3 : o.tickEveryMs || (span <= 2 * 3600e3 ? (W < 500 ? 30 : 15) * 60e3 : (W < 500 ? 6 : 3) * 3600e3);
  const dayTicks = ticks >= 86400e3;
  let t0t = Math.ceil(o.t0 / ticks) * ticks;
  if (dayTicks) { const d0 = new Date(o.t0); d0.setHours(24, 0, 0, 0); t0t = d0.getTime(); }   // local midnight
  for (let t = t0t; t <= o.t1; t += ticks) s += `<text x="${xs(t)}" y="${Ht - 8}" text-anchor="middle" class="tx">${dayTicks ? new Date(t).toLocaleDateString(undefined, { weekday: "short" }) : pHH(new Date(t))}</text>`;
  let c = "";
  if (o.stacked && o.bins) {
    const base = new Array(o.bins).fill(0);
    for (const st of o.stacked) {
      let top = "", bot = "";
      for (let i = 0; i < o.bins; i++) {
        const v = Math.max(0, st.values[i] ?? 0), x = xs(bT0 + i * bStep), x2 = xs(bT0 + (i + 1) * bStep);
        top += `${i ? "L" : "M"}${x.toFixed(1)},${yl(base[i] + v).toFixed(1)}L${x2.toFixed(1)},${yl(base[i] + v).toFixed(1)}`;
        bot = `L${x2.toFixed(1)},${yl(base[i]).toFixed(1)}L${x.toFixed(1)},${yl(base[i]).toFixed(1)}` + bot;
        base[i] += v;
      }
      c += `<path d="${top}${bot}Z" fill="${st.color}" opacity=".85"/>`;
    }
  }
  for (const se of o.series || []) {
    if (!se.points.length) continue;
    const yf = se.axis === "r" ? yr : yl;
    // null values break the line (missing/invalid data) instead of drawing to 0
    let d = "", pen = false;
    se.points.forEach(([t, v]) => {
      if (v === null || v === undefined || isNaN(v)) { pen = false; return; }
      if (se.step && pen) d += `L${xs(t).toFixed(1)},${se._ly}`;
      se._ly = yf(v).toFixed(1);
      d += `${pen ? "L" : "M"}${xs(t).toFixed(1)},${se._ly}`; pen = true;
    });
    if (se.step && d && se._ly !== undefined) d += `L${xs(o.t1).toFixed(1)},${se._ly}`;
    if (!d) continue;
    c += `<path d="${d}" fill="none" stroke="${se.color}" stroke-width="${se.width || 1.3}" opacity=".9"${se.step ? ' stroke-linejoin="miter"' : ""}/>`;
  }
  s += `<defs><clipPath id="${cid}"><rect x="${L}" y="${T}" width="${iw}" height="${ih}"/></clipPath></defs><g clip-path="url(#${cid})">${c}</g>`;
  svg.setAttribute("viewBox", `0 0 ${W} ${Ht}`); svg.setAttribute("height", Ht); svg.innerHTML = s;
  return { L, W, T, ih, iw, zoomed: !!(o.view && (o.view.a > 0 || o.view.b < 1 || yz > 1)) };
}

/* value of a history series at time t (step hold) */
function pcHold(points, t) { let v = null; for (const [ts, val] of points) { if (ts > t) break; v = val; } return v; }
function pcBin(points, t0, t1, bins) {
  const out = [], step = (t1 - t0) / bins;
  for (let i = 0; i < bins; i++) {
    const a = t0 + i * step, b = a + step; let sum = 0, cnt = 0;
    for (const [ts, v] of points) if (ts >= a && ts < b) { sum += v; cnt++; }
    out.push(cnt ? sum / cnt : pcHold(points, a + step / 2));
  }
  return out;
}

/* 2.25.0: @font-face does not work inside a shadow root – declare the bundled Inter once on the document */
function pcFont() {
  if (document.getElementById("pc-font")) return;
  const st = document.createElement("style");
  st.id = "pc-font";
  st.textContent = `@font-face{font-family:"PC Inter";src:url("${PCP_FONT}?v=${PCP_VERSION}") format("woff2");font-weight:100 900;font-style:normal;font-display:swap}`;
  document.head.appendChild(st);
}

class PowerControllerPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._tab = "ov"; this._focus = null; this._hidden = {};
    this._ptype = "plan"; this._both = false; this._order = null; this._cards = {};
    this._data = null; this._error = null; this._hist = {}; this._histTs = 0; this._geo = {}; this._zoom = {};
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) { this._skeleton(); this._fetch(); }
    else this._liveSoon();
    this._applyTheme();
    if (this._menu) this._menu.hass = hass;
    Object.values(this._cards).forEach((c) => { c.hass = hass; });
  }
  set narrow(n) { this._narrow = n; if (this._menu) this._menu.narrow = n; }
  set panel(p) { this._panel = p; }

  connectedCallback() {
    pcFont();
    this._timer = setInterval(() => this._fetch(), 10000);
    this._dotTimer = setInterval(() => this._gridDot(), 1000);
    this._ro = new ResizeObserver(() => this._redrawCharts());
    this._ro.observe(this);
  }
  disconnectedCallback() { clearInterval(this._timer); clearInterval(this._dotTimer); this._ro?.disconnect(); this._masRO?.disconnect(); this._masRO = null; }

  async _fetch() {
    if (!this._hass) return;
    try {
      this._data = await this._hass.callWS({ type: "power_controller/overview" });
      this._fetchTs = Date.now();
      this._error = null;
    } catch (err) { this._error = err?.message || String(err); }
    if (this._data && Date.now() - this._histTs > 60000) { this._histTs = Date.now(); this._fetchHistory(); }
    else if (this._data && this._hist.hour) {        // append the live values between history fetches
      const he = this._data.history_entities || {}, t = Date.now(), h = this._hist.hour;
      for (const x of this._data.devices) { const id = he.devices?.[x.entry_id]; if (id) (h[id] = h[id] || []).push([t, pN(x.live_kw) / this._scale(id)]); }
      if (he.grid_power) (h[he.grid_power] = h[he.grid_power] || []).push([t, pN(this._data.kpi.grid_power_kw) / this._scale(he.grid_power)]);
      this._hist.t = t;
    }
    this._update();
  }

  async _fetchHistory() {
    const d = this._data, he = d.history_entities || {}, now = Date.now();
    const iso = (ms) => new Date(ms).toISOString();
    const hist = async (ids, ms) => {
      ids = ids.filter(Boolean); if (!ids.length) return {};
      try {
        const r = await this._hass.callWS({ type: "history/history_during_period", start_time: iso(now - ms), end_time: iso(now),
          entity_ids: ids, minimal_response: true, no_attributes: true, significant_changes_only: false });
        const out = {};
        for (const [id, arr] of Object.entries(r || {})) {
          out[id] = arr.map((x) => [pMs(x.lu ?? x.last_updated ?? x.last_changed), pN(x.s ?? x.state)]).filter((p) => p[1] !== null && !isNaN(p[0]));
        }
        return out;
      } catch (e) { return {}; }
    };
    const devIds = Object.values(he.devices || {});
    const hour = await hist([he.grid_power, ...devIds], 3600e3);
    // phases: 5-minute means from the recorder statistics (smooth, no "filled band" from fast
    // voltage swings); raw history only for sensors without statistics
    const phIds = [...Object.values(he.currents || {}), ...Object.values(he.voltages || {})].filter(Boolean);
    let day = {};
    if (phIds.length) {
      try {
        const r5 = await this._hass.callWS({ type: "recorder/statistics_during_period", start_time: iso(now - 24 * 3600e3), end_time: iso(now),
          statistic_ids: phIds, period: "5minute", types: ["mean"] });
        for (const id of phIds) {
          const rows = (r5?.[id] || []).map((x) => [pMs(x.start) + 150e3, pN(x.mean)]).filter((p) => p[1] !== null);
          if (rows.length) day[id] = rows;
        }
      } catch (e) { day = {}; }
      const missing = phIds.filter((id) => !day[id]);
      if (missing.length) Object.assign(day, await hist(missing, 24 * 3600e3));
    }
    let stats = [];
    if (he.grid_power) {
      try {
        const r = await this._hass.callWS({ type: "recorder/statistics_during_period", start_time: iso(now - 72 * 3600e3), end_time: iso(now),
          statistic_ids: [he.grid_power], period: "hour", types: ["mean"] });
        stats = (r?.[he.grid_power] || []).map((x) => [pMs(x.start), pN(x.mean)]).filter((p) => p[1] !== null);
      } catch (e) { stats = []; }
    }
    this._hist = { hour, day, stats, t: now };
    this._update();
  }

  _call(domain, service, data) {
    return this._hass.callService(domain, service, data).then(() => setTimeout(() => this._fetch(), 1200))
      .catch((err) => this._say(`${domain}.${service} failed: ${err?.message || err}`));
  }
  _say(m) { const l = this.shadowRoot.getElementById("live"); if (l) l.textContent = m; }
  _color(i) { return PCP_COLORS[i % PCP_COLORS.length]; }
  _devColor(eid) { const i = (this._data?.devices || []).findIndex((x) => x.entry_id === eid); return this._color(Math.max(0, i)); }
  _scale(id) {
    const u = String(this._hass?.states?.[id]?.attributes?.unit_of_measurement || "").trim();
    return { W: 0.001, MW: 1000, mA: 0.001 }[u] || 1;
  }

  // ------------------------------------------------------------------ skeleton
  /* 2.22.0: Home Assistant's own more-info dialog (history) for an entity */
  _moreInfo(entityId) {
    if (!entityId) return;
    const ev = new Event("hass-more-info", { bubbles: true, composed: true });
    ev.detail = { entityId };
    this.dispatchEvent(ev);
  }

  /* 2.30.3: the attributes that make a value open that dialog; nothing when there is no such entity */
  _mi(id) { return id && this._hass?.states?.[id] ? ` data-mi="${pE(id)}" role="button" tabindex="0" title="Show history"` : ""; }

  /* the entity behind a device's live power */
  _powerId(x) { return x.entities?.power || x.entities?.pc_power || this._data?.history_entities?.devices?.[x.entry_id]; }

  /* Grid power tile: green = new value within 10 s, yellow = 10–60 s, red = older / unavailable */
  _gridAge() {
    const d = this._data; if (!d) return null;
    const ages = [];
    const srv = pN(d.kpi?.grid_seen_age_s);
    if (srv !== null && this._fetchTs) ages.push(srv + (Date.now() - this._fetchTs) / 1000);
    const st = this._hass?.states?.[d.history_entities?.grid_power];
    if (st && !["unknown", "unavailable"].includes(st.state)) {
      const t = Date.parse(st.last_reported || st.last_updated);
      if (!Number.isNaN(t)) ages.push(Math.max(0, (Date.now() - t) / 1000));
    }
    return ages.length ? Math.min(...ages) : null;
  }
  _gridDot() {
    const el = this.shadowRoot?.getElementById("griddot"); if (!el) return;
    const a = this._gridAge();
    const [c, txt] = a === null ? ["var(--error-color)", "no value"] : a <= 10 ? ["var(--success-color)", "updated"] : a <= 60 ? ["var(--warning-color)", "updated"] : ["var(--error-color)", "last value"];
    el.style.background = c;
    const label = a === null ? "Grid sensor: no value" : `Grid sensor: ${txt} ${a < 90 ? `${Math.round(a)} s` : `${Math.round(a / 60)} min`} ago`;
    el.title = label; el.setAttribute("aria-label", label);
  }

  _skeleton() {
    const r = this.shadowRoot;
    const img = (n, alt) => `<details class="dia"><summary>How this module works</summary><img src="${PCP_IMG}/${n}.svg?v=${PCP_VERSION}" alt="${alt}" loading="lazy"></details>`;
    const navBtn = (k, l, cls) => `<button type="button" class="${cls}" data-tab="${k}" aria-current="${k === "ov" ? "page" : "false"}" title="${l}"><ha-icon icon="${PCP_ICON[k]}"></ha-icon><span>${l}</span></button>`;
    const seg = (attr, label, items) => `<div class="seg" role="group" aria-label="${label}">${items.map(([k, l]) =>
      `<button type="button" ${attr}="${k}" aria-pressed="false">${l}</button>`).join("")}</div>`;
    r.innerHTML = `${this._css()}
      <div class="app">
      <nav class="side" aria-label="Pages">
        <div class="brand"><div class="logo"><ha-icon icon="mdi:transmission-tower"></ha-icon></div>
          <div class="bt"><b>Power Controller</b><small>Home energy</small></div></div>
        <div class="navl">${PCP_TABS.map(([k, l]) => navBtn(k, l, "nv") + (k === "se" ? `<div class="nsub" id="nsub" hidden>${PCP_SUBS.map(([sk, sl], i) =>
          `<button type="button" class="nsb" data-sub="${sk}" aria-current="${i === 0 ? "page" : "false"}">${sl}</button>`).join("")}</div>` : "")).join("")}</div>
        <div class="grow"></div>
        <button type="button" class="nv col" id="collapse" aria-label="Collapse menu"><ha-icon icon="mdi:chevron-left"></ha-icon><span>Collapse</span><small>v${PCP_VERSION}</small></button>
      </nav>
      <div class="main">
      <header class="phd">
        <span id="menu" class="hmenu"></span><div class="ttl"><div class="lbl"><span id="sub">Loading…</span><span id="plinfo"></span></div><h1 id="ptitle">Overview</h1><div class="psum" id="psum">${PCP_SUM.ov}</div></div>
        <div class="hctl"><div class="hrow">
          <div class="dd" id="dd-occ"><button type="button" class="chipb" id="b-occ" aria-haspopup="dialog" aria-expanded="false"><span class="dot" id="occdot"></span><span class="lbl">Occupancy</span><b id="occv">–</b><ha-icon icon="mdi:chevron-down"></ha-icon></button>
            <div class="pop" id="p-occ" role="dialog" aria-label="Occupancy" hidden></div></div>
          <div class="dd" id="dd-mode"><button type="button" class="chipb" id="b-mode" aria-haspopup="dialog" aria-expanded="false"><span class="dot" id="modedot"></span><span class="lbl">Mode</span><b id="modev">–</b><ha-icon icon="mdi:chevron-down"></ha-icon></button>
            <div class="pop" id="p-mode" role="dialog" aria-label="Mode" hidden></div></div></div>
          <div class="hrow"><div class="dd" id="dd-prio" hidden><button type="button" class="chipb" id="b-prio" aria-haspopup="dialog" aria-expanded="false"><span class="lbl">Priority</span><b id="priov">–</b><ha-icon icon="mdi:chevron-down"></ha-icon></button>
            <div class="pop" id="p-prio" role="dialog" aria-label="Priority" hidden></div></div></div>
        </div>
      </header>
      <div class="pills" id="pills"></div>
      <span class="hint" id="err" role="alert"></span>
      <div class="wrap">

        <section id="v-ov">
          <h3 class="sec"><span>Now &amp; history</span><small>measured · updates every 10 s · charts: scroll/pinch to zoom, drag to pan, scroll on the left axis to stretch it, double-click to reset</small></h3>
          <div id="safe"></div><div id="hourchk"></div><div id="steppend"></div>
          <div class="kpis" id="kpis"></div>
          <div class="card mb ovst" id="ovst" hidden></div>
          <div class="card mb ovctl" id="ovctl" hidden></div>
          <div class="card mb" id="stays" hidden></div>
          <div class="row half">
            <div class="card"><div class="hd"><div><h2>Power per device · last hour</h2><div class="hint">kW, measured, stacked by plan priority (1 at the bottom). "Other" = grid − controllable devices. Live values in the legend.</div></div></div>
              <div class="chartw"><svg id="svg-live" role="img" aria-label="Power per device last hour"></svg></div><div class="legend static" id="lg-live"></div></div>
            <div class="card"><div class="hd"><div><h2>Phases · last 24 h</h2><div class="hint">Current [A] left · voltage [V] right</div></div><div class="vals" id="phv"></div></div>
              <div class="chartw"><svg id="svg-ph" role="img" aria-label="Phase currents and voltages last 24 hours"></svg></div><div class="legend static" id="lg-ph"></div></div>
          </div>
          <div class="card mb"><div class="hd"><div><h2>Consumption · 3 days back and 3 days ahead</h2><div class="hint">kWh per hour: measured (history) and planned (ahead), all-in price NOK/kWh</div></div></div>
            <div class="chartw" id="cw-hist"><svg id="svg-hist" role="img" aria-label="History and plan"></svg><div class="tip" id="tip-hist"></div></div>
            <div class="legend static" id="lg-hist"></div></div>
          <h3 class="sec"><span>Plan</span><small>ahead · recalculated every hour and on changes</small></h3>
          <div class="card mb"><div class="hd"><div><h2>Energy plan · next 24 h</h2><div class="hint">Select a device to highlight it. Full 72 h on the Plan page.</div></div><span class="hint" id="sel">All devices</span></div>
            <div class="chartw" id="cw-ov"><svg id="svg-ov" role="img" aria-label="Energy plan"></svg><div class="tip" id="tip-ov"></div></div>
            <div class="dev h"><span>Device</span><span>Status</span><span class="x">Now</span><span class="x">Next</span><span class="x">Next 24 h (kWh/h)</span><span class="x">Prio</span></div><div id="devs"></div></div>
        </section>

        <section id="v-pr" hidden>
          ${img("price", "Price module diagram")}
          <div class="kpis" id="kpis-pr"></div>
          <div class="row">
            <div class="card"><div class="hd"><div><h2>All-in price · 72 h</h2><div class="hint">NOK/kWh incl. VAT: energy after price model + grid energy charge + fees. Dashed: spot · <span id="prres"></span></div></div></div>
              <div class="chartw" id="cw-pr"><svg id="svg-pr" role="img" aria-label="Price 72 hours"></svg><div class="tip" id="tip-pr"></div></div><div class="legend static" id="lg-pr"></div></div>
            <div class="card"><div class="hd"><h2>Norgespris volume</h2><span class="hint" id="npm"></span></div><div id="np"></div></div>
          </div>
          <div class="row3">
            <div class="card"><div class="hd"><h2>Grid tariff</h2><span class="hint" id="tfn"></span></div><div id="tf"></div></div>
            <div class="card"><div class="hd"><h2>Norgespris vs. spot</h2><span class="hint" id="shm">Shadow evaluation</span></div><div id="sh"></div></div>
          </div>
        </section>

        <section id="v-pl" hidden>
          ${img("plan", "Plan module diagram")}
          <div class="card mb"><div class="hd"><div><h2>Energy plan · 72 h</h2><div class="hint">kWh per hour per device. Light bars = devices that are not controlled (forecast, never shifted). Red dashed = hour allowance (capacity step)</div></div>
            <div class="seg" id="hz"><button type="button" data-h="24" aria-pressed="false">24 h</button><button type="button" data-h="72" aria-pressed="true">72 h</button></div></div>
            <div class="legend" id="lg-pl"></div>
            <div class="chartw" id="cw-pl"><svg id="svg-pl" role="img" aria-label="72 hour energy plan"></svg><div class="tip" id="tip-pl"></div></div></div>
          <div class="row">
            <div class="card"><div class="hd"><div><h2>Occupancy · 7 days</h2><div class="hint">Schedule from the Power Controller times. The selector decides the current hour until the next scheduled change.</div></div></div>
              <div id="occsel"></div><div id="occ"></div>
              <div class="keys">${["home_awake", "home_office", "away_work", "sleep"].map((k) => `<span><i class="sw" style="background:${PCP_OCC[k][1]}"></i> ${PCP_OCC[k][0]}</span>`).join("")}</div></div>
            <div class="card"><div class="hd"><div><h2>Plan vs. actual · last 7 days</h2><div class="hint">kWh per hour. Bars: measured · line: what the plan expected</div></div><span class="hint" id="pva"></span></div>
              <div class="chartw" id="cw-pva"><svg id="svg-pva" role="img" aria-label="Plan versus actual"></svg><div class="tip" id="tip-pva"></div></div></div>
          </div>
        </section>

        <section id="v-di" hidden>
          ${img("distribution", "Distribution module diagram")}
          <div class="card mb"><div class="hd"><div><h2>Live power flow</h2><div class="hint">Every 10 s: grid → limiters → distribution → devices. Dashed arrows: idle reservations lent to other devices</div></div><span class="hint" id="flowt"></span></div>
            <div class="chartw" id="cw-flow"><svg id="svg-flow" role="img" aria-label="Live power flow"></svg></div></div>
          <div class="row fit">
            <div class="card"><div class="hd"><h2>Phases · 230 V IT</h2><span id="phchip"></span></div><div id="ph"></div>
              <div class="hint">Overload reserve: how much more overload the phase can take before Power Controller turns devices down. It drains while the current is above the fuse size and refills when it is below. The times are set on the hub (manual, section 5.7).</div></div>
            <div class="card"><div class="hd"><h2>Distribution decisions</h2></div><div id="dtab"></div></div>
          </div>
        </section>

        <section id="v-se" hidden>
          <div class="seg subs" role="tablist" aria-label="Settings sections">${PCP_SUBS.map(([k, l], i) =>
            `<button type="button" role="tab" data-sub="${k}" aria-selected="${i === 0}">${l}</button>`).join("")}</div>
          <div data-subv="gen">
          <div class="card mb"><div class="hd"><div><h2>General</h2><div class="hint">The values you change most often. Changes are saved and the plan is recalculated at once.
            Sensors, devices and zones are under Settings → Devices &amp; services.</div></div>
            <a class="btn" href="/config/integrations/integration/power_controller">Open integration settings</a></div></div>
          <div class="card mb" id="appear"><div class="hd"><div><h2>Appearance</h2><div class="hint">How this panel looks. <i>Nordic</i> is Power Controller's own calm light and dark style.
            <i>Home Assistant theme</i> takes colours, cards and font from your Home Assistant theme. The layout and the chart colours are the same in both.
            Style and light / dark are kept per browser; the other choices apply to everyone.</div></div></div>
            <div class="sfl"><div class="sf"><span>Style</span><span class="sc2">${seg("data-style", "Style", [["nordic", "Nordic"], ["ha", "Home Assistant theme"]])}</span></div>
            <div class="sf"><span>Light or dark<small id="thmh"></small></span><span class="sc2">${seg("data-theme", "Light or dark", [["auto", "Auto"], ["light", "Light"], ["dark", "Dark"]])}</span></div>
            <div class="sf"><span>Menus in the header<small>Mode, Occupancy and Priority at the top of every page. Turn one off to hide it – e.g. in a cabin, show only Mode and let the schedule decide Occupancy.</small></span>
              <span class="sc2">${seg("data-ui", "Menus in the header", [["head_mode", "Mode"], ["head_occupancy", "Occupancy"], ["head_priority", "Priority"]])}</span></div>
            <div class="sf"><span>Buttons on the Overview<small>Mode, Occupancy and Priority as buttons on the Overview. They replace the header menu on every page.</small></span>
              <span class="sc2">${seg("data-ui", "Buttons on the Overview", [["ov_mode", "Mode"], ["ov_occupancy", "Occupancy"], ["ov_priority", "Priority"]])}</span></div>
            <div class="sf"><span>Priority choices<small>The priority profiles that can be chosen. Turn off the ones you never use, e.g. EV Boost in a house without an EV charger. Normal is always there.</small></span>
              <span class="sc2">${seg("data-pprof", "Priority choices", ["Normal", "Comfort", "Hot Water", "EV Boost", "Economy"].map((x) => [x, x]))}</span></div></div></div>
          <div class="setg" id="setg"></div>
          <div class="card mb" id="dlog"><div class="hd"><div><h2>Decision log</h2><div class="hint">What the plan intended, what the distributor granted and what each device did – one line per minute, plus every new plan and every EV start / pause. Download it and hand it over for an evaluation of how Power Controller reaches its targets. The files stay on this Home Assistant (<code>/config/power_controller_log</code>); how many days are kept is set above (<i>Decision Log Days</i>, 0 = off).</div></div></div>
            <div class="dlrow"><label>Days <select id="dldays"><option>1</option><option selected>3</option><option>7</option><option>14</option></select></label>
            <button type="button" class="btn" id="dlbtn">Download log</button><span class="hint" id="dlinfo"></span></div></div>
          </div>
          <div data-subv="sch" hidden><div id="houseb"></div><div class="setg" id="arrset" style="margin-bottom:14px"></div><div class="setg tzg" id="schb"></div></div>
          <div data-subv="prs" hidden>
          <div class="hd" style="margin:0 0 10px"><div><h2>Presence</h2><div class="hint">Connect your presence automation through a text entity (input_text). For each choice of
            Mode and Occupancy, list the texts that mean it. With <i>Auto change</i> on, Power Controller switches when the text changes to one of them.
            Upper/lower case and spaces around the text do not matter.</div></div></div>
          <div class="card mb" id="prsbook" hidden></div>
          <div class="card mb" id="prsst"></div>
          <div class="setg tzg" id="prsmap"></div>
          </div>
          <div data-subv="pri" hidden><div class="row">
          <div class="card"><div class="hd"><div><h2>Priority order</h2><div class="hint" id="prh"></div></div>
            <div class="seg" id="pt"><button type="button" data-t="plan" aria-pressed="true">Planning</button><button type="button" data-t="dist" aria-pressed="false">Distribution</button></div></div>
            <ol class="pl" id="pol"></ol>
            <div class="hd" style="margin:12px 0 0"><button type="button" class="tg" role="switch" id="both" aria-checked="false">Apply same order to both<span class="k"></span></button>
              <div style="display:flex;gap:8px"><button type="button" class="btn" id="reset" disabled>Reset</button><button type="button" class="btn pri" id="apply" disabled>Apply order</button></div></div>
            <div class="toast" id="toast" aria-live="polite"></div></div>
          <div class="card"><div class="hd"><h2>Service call</h2><span class="chip c-mut" id="dirty">No changes</span></div><pre id="yaml"></pre>
            <div class="hint" style="margin-top:10px">Drag rows or use the arrows. Priority now on a device always overrides this order.</div></div>
</div></div>
          <div data-subv="tar" hidden>
          <div class="psec"><div class="hd" style="margin:0 0 10px"><div><h2>Energy price</h2><div class="hint">What you pay for the electricity itself: the price model (Norgespris, spot with strømstøtte or spot) and VAT,
            and Norgespris / strømstøtte as set by the authorities – each list valid from a date. Enter next year's prices and volumes in advance; they take over on their date. Prices excl. VAT.</div></div></div>
          <div class="setg mb" id="prset"></div>
          <div class="setg tzg" id="eplb"></div></div>
          <div class="psec"><div class="hd" style="margin:0 0 10px"><div><h2>Grid prices</h2><div class="hint">Price lists from your grid operator, each valid from a date: the price for other hours, the energy fee, the capacity steps and the periods (hours, days and months) with their own price. Enter next year's list in advance – it takes over on its date. Saving recalculates the plan at once.</div></div><span id="tfsel"></span></div>
          <div class="setg mb" id="tarset"></div>
          <div class="card mb" id="stepadv"></div>
          <div class="card mb" id="peaks"></div>
          <div class="setg tzg" id="tfe"></div></div>
          <div class="psec"><div class="hd" style="margin:0 0 10px"><div><h2>Supplier mark-up</h2><div class="hint">Your electricity supplier's agreement: the mark-up per kWh (påslag), added to every hour on top of
            Norgespris, spot or spot with strømstøtte and the grid cost, and the fixed fee per month (fastbeløp), counted in the month's cost. Each agreement valid from a date; prices excl. VAT.</div></div></div>
          <div class="setg tzg" id="splb"></div></div>
          </div>
          <div data-subv="mod" hidden>
          <div class="hd" style="margin:0 0 10px"><div><h2>Thermal models</h2><div class="hint">What Power Controller has learned about each zone (room). The planner uses this to pre-heat at the right time. Values improve over days to weeks.</div></div></div>
          <div class="card mb" id="doors"></div>
          <div class="setg tzg" id="thz"></div>
          <div class="hd" style="margin:18px 0 10px"><div><h2>Hot-water models</h2><div class="hint">Learned per water heater from the tank temperature and the element's power: standby loss and when hot water is used. The planner uses these instead of fixed defaults.</div></div></div>
          <div class="setg tzg" id="hwm"></div>
          <div class="hd" style="margin:18px 0 10px"><div><h2>Appliance program registers</h2><div class="hint">Energy and duration per program, learned from the power sensor each time a program finishes. Used to plan around delayed starts and running programs.</div></div></div>
          <div class="setg tzg" id="apm"></div>
          </div>
          <div data-subv="not" hidden>
          <div class="hd" style="margin:0 0 10px"><div><h2>Notifications</h2><div class="hint">Errors and early warnings to the receivers below. Quiet hours (Configure → Sensors and general settings): only errors. The same message at most once per hour.</div></div>
            <button type="button" class="btn" id="ntest">Send test</button></div>
          <div class="card mb" id="nrec"></div>
          <div class="card mb"><h2>Active now</h2><div class="hint">What is wrong right now. <b>Acknowledge</b> stops new messages about it until the fault has been gone and comes back.</div>
            <div id="nopen"></div></div>
          <div class="card" id="nlog"></div>
          </div>
        </section>

        <section id="v-rp" hidden>
          <div class="hd"><div><h2>Reports</h2><div class="hint">What the house used and what it cost, per device and category, and how much Power Controller saves.
            Recorded every hour from the grid meter and the devices' power; earlier days show the meter's total only.</div></div>
            <div class="seg" id="rpper">${[["day", "Day"], ["week", "Week"], ["month", "Month"], ["year", "Year"]].map(([k, l]) =>
              `<button type="button" data-per="${k}" aria-pressed="${k === "day"}">${l}</button>`).join("")}</div></div>
          <div class="card mb"><div class="hd"><h2 id="rpt">Consumption</h2><span class="hint" id="rpsel"></span></div>
            <div class="kpis" id="rptiles"></div><div class="tblw" id="rpchart"></div><div class="legend static" id="rplg"></div></div>
          <div class="card mb"><div class="hd"><h2>Per device</h2><span class="hint">tap a bar above to choose the period</span></div><div class="tblw" id="rpdev"></div></div>
          <div class="card"><div class="hd"><div><h2>Benchmark</h2><div class="hint">This month compared with a reference run of the same house and comfort, planned
            without prices and without the capacity step (the least energy, EV charged at once). Each hour is booked like the Norgespris vs. spot comparison.</div></div></div>
            <div id="rpbm"></div></div>
        </section>

        <section id="v-dv" hidden><div class="hd"><div><h2>Devices</h2><div class="hint">The cards for everyday dashboards. Add one with the card type “Power Controller object”.</div></div></div><div id="cards"></div></section>


        <div class="foot">Power Controller ${PCP_VERSION}</div>
      </div></div>
      <nav class="bnav" aria-label="Pages">${PCP_BNAV.map((k) => navBtn(k, PCP_TABS.find((t) => t[0] === k)[1], "bn")).join("")}
        <button type="button" class="bn" id="bmore" aria-expanded="false" aria-haspopup="dialog"><ha-icon icon="mdi:dots-horizontal"></ha-icon><span>More</span></button></nav>
      <div class="sheet" id="more" role="dialog" aria-label="More pages" hidden>
        ${PCP_TABS.filter(([k]) => !PCP_BNAV.includes(k)).map(([k, l]) => navBtn(k, l, "mi2")).join("")}</div>
      </div><span class="sr" aria-live="polite" id="live"></span>`;
    this._menu = document.createElement("ha-menu-button");
    this._menu.hass = this._hass; this._menu.narrow = this._narrow;
    r.getElementById("menu").appendChild(this._menu);
    this._sub = this._sub || "gen";
    // 2.22.0: a value with data-mi opens Home Assistant's history dialog (capture: before row handlers)
    const mi = (e) => { const el = e.target.closest?.("[data-mi]"); if (!el || !el.dataset.mi) return false;
      e.stopPropagation(); e.preventDefault(); this._moreInfo(el.dataset.mi); return true; };
    r.addEventListener("click", mi, true);
    r.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") mi(e); }, true);
    r.querySelectorAll("[data-sub]").forEach((b) => b.addEventListener("click", () => this._go("se", b.dataset.sub)));
    r.querySelectorAll("[data-tab]").forEach((b) => b.addEventListener("click", () => this._go(b.dataset.tab)));
    this._bindShell();
    this._horizon = 72;
    r.querySelectorAll("#hz button").forEach((b) => b.addEventListener("click", () => {
      this._horizon = Number(b.dataset.h);
      r.querySelectorAll("#hz button").forEach((x) => x.setAttribute("aria-pressed", x === b ? "true" : "false"));
      this._renderPlan(this._data);
    }));
    for (const k of ["hist", "ov", "pr", "pl", "pva"]) {
      const svg = r.getElementById(`svg-${k}`);
      svg.addEventListener("pointermove", (e) => this._tipAt(k, e));
      svg.addEventListener("pointerdown", (e) => this._tipAt(k, e));
      svg.addEventListener("pointerleave", () => { r.getElementById(`tip-${k}`).style.display = "none"; const hv = svg.querySelector(".hv"); if (hv) hv.style.opacity = 0; });
    }
    r.querySelectorAll("#pt button").forEach((b) => b.addEventListener("click", () => {
      this._ptype = b.dataset.t; this._order = null;
      r.querySelectorAll("#pt button").forEach((x) => x.setAttribute("aria-pressed", x === b ? "true" : "false"));
      this._renderPrio();
    }));
    r.getElementById("both").addEventListener("click", (e) => { this._both = !this._both; e.currentTarget.setAttribute("aria-checked", this._both); this._renderPrio(); });
    r.getElementById("dlbtn").addEventListener("click", () => this._downloadLog());
    r.getElementById("reset").addEventListener("click", () => { this._order = null; this._renderPrio(); r.getElementById("toast").textContent = ""; });
    r.getElementById("apply").addEventListener("click", () => this._applyPrio());
    this._bindPrioList();
    this._addFullscreenButtons();
    for (const k of ["live", "ph", "hist", "ov", "pr", "pl", "pva"]) this._addZoom(k);
  }


  // ------------------------------------------------------------------ frame (2.25.0)
  /* page / settings section switch – from the left menu, the phone's bottom menu or its More sheet */
  _go(tab, sub) {
    const r = this.shadowRoot, changed = tab !== this._tab;
    this._tab = tab; if (sub) this._sub = sub;
    r.querySelectorAll("[data-tab]").forEach((x) => x.setAttribute("aria-current", x.dataset.tab === tab ? "page" : "false"));
    r.getElementById("bmore")?.setAttribute("aria-current", PCP_BNAV.includes(tab) ? "false" : "page");
    r.querySelectorAll("[data-sub]").forEach((x) => {
      const on = x.dataset.sub === this._sub;
      x.setAttribute("aria-current", on ? "page" : "false");
      if (x.getAttribute("role") === "tab") x.setAttribute("aria-selected", on ? "true" : "false");
    });
    r.querySelectorAll("[data-subv]").forEach((v) => { v.hidden = v.dataset.subv !== this._sub; });
    r.getElementById("nsub").hidden = tab !== "se";
    PCP_TABS.forEach(([k]) => { r.getElementById(`v-${k}`).hidden = k !== tab; });
    const sl = (PCP_SUBS.find((x) => x[0] === this._sub) || [])[1];
    r.getElementById("ptitle").textContent = tab === "se" ? `Settings · ${sl}` : PCP_TABS.find((t) => t[0] === tab)[1];
    r.getElementById("psum").textContent = PCP_SUM[tab] || "";
    this._sheet(false); this._pop(null);
    if (changed) { const sc = this._scroller(); if (sc) sc.scrollTop = 0; }
    this._update();
  }

  _bindShell() {
    const r = this.shadowRoot;
    for (const [attr, key] of [["data-theme", "pc-theme"], ["data-style", "pc-style"]]) {
      r.querySelectorAll(`[${attr}]`).forEach((b) => b.addEventListener("click", () => {
        if (b.disabled) return;
        try { localStorage.setItem(key, b.getAttribute(attr)); } catch (e) { /* private mode */ }
        this._applyTheme(true);
      }));
    }
    r.querySelectorAll("[data-ui]").forEach((b) => b.addEventListener("click", () => {
      if (!this._data) return;
      const key = b.dataset.ui, val = b.getAttribute("aria-pressed") !== "true";
      this._data.panel_ui = { ...this._ui(), [key]: val };
      this._applyUi();
      if (this._tab === "ov") this._renderCtl(this._data);
      this._hass.callWS({ type: "power_controller/panel_ui", [key]: val })
        .then((ui) => { if (this._data) this._data.panel_ui = ui; this._applyUi(); })
        .catch((err) => this._say(`Could not save: ${err?.message || err}`));
    }));
    r.querySelectorAll("[data-pprof]").forEach((b) => b.addEventListener("click", () => {      // 2.29.2
      if (!this._data) return;
      const name = b.dataset.pprof, was = this._data.priority_off || [];
      if (name === "Normal") return;
      const off = was.includes(name) ? was.filter((x) => x !== name) : [...was, name];
      const show = (v) => { if (this._data) { this._data.priority_off = v; this._applyUi(); this._renderHead(this._data); } };
      show(off);
      this._hass.callWS({ type: "power_controller/priority_choices", off }).then((res) => show(res.off))
        .catch((err) => { show(was); this._say(`Could not save: ${err?.message || err}`); });
    }));
    try { if (localStorage.getItem("pc-collapsed") === "1") this.setAttribute("collapsed", ""); } catch (e) { /* private mode */ }
    r.getElementById("collapse").addEventListener("click", () => {
      const c = !this.hasAttribute("collapsed");
      this.toggleAttribute("collapsed", c);
      try { localStorage.setItem("pc-collapsed", c ? "1" : ""); } catch (e) { /* private mode */ }
      this._collapseUi();
    });
    this._collapseUi();
    r.getElementById("bmore").addEventListener("click", () => this._sheet(r.getElementById("more").hidden));
    r.getElementById("b-occ").addEventListener("click", () => this._pop("occ"));
    r.getElementById("b-mode").addEventListener("click", () => this._pop("mode"));
    r.getElementById("b-prio").addEventListener("click", () => this._pop("prio"));
    r.addEventListener("click", (e) => {
      const path = e.composedPath();
      if (this._popOpen && !path.some((n) => n.classList?.contains("dd"))) this._pop(null);
      if (path.some((n) => n.dataset && "brel" in n.dataset)) {                 // 2.25.6: end a manual change
        this._call("power_controller", "booking_release", {});
        this._say("Mode, Arrival and Departure follow the booking calendar again. Replanning.");
      }
      if (!r.getElementById("more").hidden && !path.some((n) => n.id === "more" || n.id === "bmore")) this._sheet(false);
    });
    r.addEventListener("keydown", (e) => {
      if (e.key !== "Escape") return;
      if (this._popOpen) { const b = r.getElementById(`b-${this._popOpen}`); this._pop(null); b?.focus(); }
      this._sheet(false);
    });
    this._applyTheme(true);
  }

  _collapseUi() {
    const c = this.hasAttribute("collapsed"), b = this.shadowRoot.getElementById("collapse");
    if (!b) return;
    b.setAttribute("aria-label", c ? "Expand menu" : "Collapse menu");
    b.querySelector("ha-icon")?.setAttribute("icon", c ? "mdi:chevron-right" : "mdi:chevron-left");
  }

  _sheet(open) {
    const r = this.shadowRoot, m = r.getElementById("more");
    if (!m) return;
    m.hidden = !open;
    r.getElementById("bmore")?.setAttribute("aria-expanded", open ? "true" : "false");
  }

  /* Appearance (Settings → General), kept per browser:
     style "nordic" = own tokens mapped onto the HA variables; "ha" = the Home Assistant theme as it is.
     Light/dark: Nordic → Auto (HA's dark mode) / Light / Dark; HA theme → always HA's dark mode.
     The chart colour tokens follow the resulting light/dark in both styles. */
  _applyTheme(force) {
    let pref = "auto", style = "nordic";
    try { pref = localStorage.getItem("pc-theme") || "auto"; style = localStorage.getItem("pc-style") || "nordic"; } catch (e) { /* private mode */ }
    const haDark = !!this._hass?.themes?.darkMode;
    const nordic = style !== "ha";
    const dark = nordic ? (pref === "dark" || (pref === "auto" && haDark)) : haDark;
    const sig = `${style}|${pref}|${dark}`;
    if (!force && sig === this._themeSig) return;
    this._themeSig = sig;
    this.toggleAttribute("nordic", nordic);
    this.toggleAttribute("dark", dark);
    const r = this.shadowRoot; if (!r) return;
    r.querySelectorAll("[data-style]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.style === style ? "true" : "false"));
    r.querySelectorAll("[data-theme]").forEach((b) => { b.setAttribute("aria-pressed", nordic && b.dataset.theme === pref ? "true" : "false"); b.disabled = !nordic; });
    const h = r.getElementById("thmh");
    if (h) h.textContent = nordic ? "Auto follows Home Assistant's dark mode" : "Follows your Home Assistant theme";
  }

  _ui() { return { ...PCP_UI_DEFAULTS, ...(this._data?.panel_ui || {}) }; }

  /* 2.25.4: which header menus show; 2.25.5: buttons on the Overview replace the header menu on every page */
  _applyUi() {
    const r = this.shadowRoot, ui = this._ui();
    const show = { mode: ui.head_mode && !ui.ov_mode, occ: ui.head_occupancy && !ui.ov_occupancy,
      prio: ui.head_priority && !ui.ov_priority && !!this._prio(this._data) };
    for (const k of ["occ", "mode", "prio"]) {
      const dd = r.getElementById(`dd-${k}`); if (!dd) continue;
      dd.hidden = !show[k];
      if (!show[k] && this._popOpen === k) this._pop(null);
    }
    r.querySelectorAll("[data-ui]").forEach((b) => b.setAttribute("aria-pressed", ui[b.dataset.ui] ? "true" : "false"));
    const off = this._data?.priority_off || [];
    r.querySelectorAll("[data-pprof]").forEach((b) => { b.setAttribute("aria-pressed", off.includes(b.dataset.pprof) ? "false" : "true"); b.disabled = b.dataset.pprof === "Normal"; });
  }

  _setEnt(d, key) {
    for (const g of d?.settings || []) for (const e of g.entities || []) if (e.key === key) return e.id;
    return null;
  }

  _timeOf(id) {
    const st = id && this._hass?.states?.[id];
    if (!st || ["unknown", "unavailable", ""].includes(st.state)) return null;
    const t = new Date(st.state);
    return isNaN(t) ? null : t;
  }

  /* header: Occupancy and Mode menus, the plan time on the date line, the status line (start-up, safe mode, step) */
  _renderHead(d) {
    const r = this.shadowRoot, k = d.kpi;
    const labels = d.occupancy_labels || {}, sel = d.occupancy_selected;
    r.getElementById("occv").textContent = labels[sel] || (PCP_OCC[d.occupancy] || ["–"])[0];
    r.getElementById("occdot").style.background = (PCP_OCC[sel] || PCP_OCC[d.occupancy] || [])[1] || "var(--pc-base)";
    const away = d.mode === "Away", bo = r.getElementById("b-occ");
    bo.classList.toggle("ign", away);
    bo.title = away ? "Ignored while Mode is Away" : "";
    const arr = this._timeOf(this._setEnt(d, "arrival_time"));
    const at = arr ? `${arr.toLocaleDateString(undefined, { weekday: "short" })} ${pHH(arr)}` : "";
    r.getElementById("modev").textContent = d.mode === "Away" && at ? `Away · back ${at}` : d.mode === "Arriving" && at ? `Arriving ${at}` : d.mode;
    r.getElementById("modedot").style.background = k.warning ? "var(--warning-color)" : "var(--success-color)";
    r.getElementById("priov").textContent = this._prio(d)?.value || "–";
    const solved = d.plan.solved ? pHH(new Date(d.plan.solved)) : "–";
    r.getElementById("pills").innerHTML = (k.startup_wait ? `<span class="pill warn">Waiting for grid meter</span>` : "")
      + (k.safe_mode ? `<span class="pill bad"><span class="dot" style="background:var(--error-color)"></span><b>SAFE MODE</b></span>` : "")
      + (k.pending_step_kw > 0 ? `<span class="pill bad">Step approval needed <b>${pF(k.pending_step_kw, 0)} kW</b></span>` : "")
      + (k.step_locked ? `<span class="pill warn">Step accepted <b>${pF(k.active_step_kw, 0)} kW</b></span>` : "");
    // 2.25.1: when and how the plan was made sits on the date line (the price model is on the Price page)
    r.getElementById("plinfo").textContent = ` · Plan ${solved} · ${(d.plan.solver || "").toUpperCase()} ${pF(d.plan.solve_ms, 0)} ms`;
    this._applyUi();
    if (this._popOpen) this._renderPop(this._popOpen);
  }

  _pop(w) {
    const r = this.shadowRoot;
    if (w && this._popOpen === w) w = null;
    this._popOpen = w;
    for (const k of ["occ", "mode", "prio"]) {
      const p = r.getElementById(`p-${k}`); if (!p) continue;
      p.hidden = k !== w;
      r.getElementById(`b-${k}`).setAttribute("aria-expanded", k === w ? "true" : "false");
    }
    if (w) {
      this._renderPop(w, true);
      const p = r.getElementById(`p-${w}`);
      if (p && window.matchMedia("(max-width:760px)").matches) requestAnimationFrame(() => p.scrollIntoView({ block: "nearest", behavior: "smooth" }));
    }
  }

  _renderPop(w, force) {
    const r = this.shadowRoot, d = this._data, p = r.getElementById(`p-${w}`);
    if (!d || !p) return;
    const act = r.activeElement;
    if (!force && act && p.contains(act) && ["INPUT", "SELECT"].includes(act.tagName)) return;   // typing: keep the field
    const opt = (attr, val, on, color, label, help, ok) => `<button type="button" class="opt" ${attr}="${pE(val)}" aria-pressed="${on}" ${ok ? "" : "disabled"}>
      <i class="dot" style="background:${color}"></i><span><b>${pE(label)}</b>${help ? `<small>${help}</small>` : ""}</span><ha-icon icon="mdi:check"></ha-icon></button>`;
    if (w === "occ") {
      const labels = d.occupancy_labels || {}, sel = d.occupancy_selected, ent = d.entities?.occupancy_select, help = PCP_OPT_HELP.occupancy_select || {};
      p.innerHTML = `<div class="pph"><div class="lbl">Occupancy</div><div class="hint">The situation right now. Later hours follow the house schedule.</div></div>
        ${Object.entries(labels).map(([key, lab]) => opt("data-occ", lab, sel === key, (PCP_OCC[key] || [])[1] || "var(--pc-base)", lab, help[lab], !!ent)).join("")}
        <div class="pft">Schedule says <b>${pE((PCP_OCC[d.occupancy_scheduled] || ["–"])[0])}</b> · effective now <b>${pE((PCP_OCC[d.occupancy] || ["–"])[0])}</b>
          ${d.mode === "Away" ? `<div class="pwarn">Ignored while Mode is Away.</div>` : ""}
          ${d.presence?.auto ? `<div>Auto change from your presence automation is on: its next change wins.</div>` : ""}</div>`;
      p.querySelectorAll("[data-occ]").forEach((b) => b.addEventListener("click", () => {
        p.querySelectorAll("[data-occ]").forEach((x) => x.setAttribute("aria-pressed", x === b ? "true" : "false"));
        r.getElementById("occv").textContent = b.dataset.occ;
        this._call("select", "select_option", { entity_id: ent, option: b.dataset.occ });
        this._say(`Occupancy set to ${b.dataset.occ}. Replanning.`);
        this._pop(null); r.getElementById("b-occ").focus();
      }));
      return;
    }
    if (w === "prio") {
      const pr = this._prio(d), help = PCP_OPT_HELP.priority_profile || {};
      if (!pr) return;
      p.innerHTML = `<div class="pph"><div class="lbl">Priority</div><div class="hint">What the plan puts first. The priority list itself is not changed.</div></div>
        ${pr.options.map((o) => opt("data-prio", o, o === pr.value, o === "Normal" ? "var(--pc-base)" : "var(--primary-color)", o, help[o], true)).join("")}`;
      p.querySelectorAll("[data-prio]").forEach((b) => b.addEventListener("click", () => {
        if (b.getAttribute("aria-pressed") !== "true") {
          r.getElementById("priov").textContent = b.dataset.prio;
          this._setPrio(pr.id, b.dataset.prio);
        }
        this._pop(null); r.getElementById("b-prio").focus();
      }));
      return;
    }
    const ent = d.entities?.mode_select, help = PCP_OPT_HELP.mode || {};
    const opts = this._hass?.states?.[ent]?.attributes?.options || ["Home", "Away", "Arriving"];
    const mc = { Home: "var(--pc-c2)", Away: "var(--pc-meas)", Arriving: "var(--pc-c1)" };
    const tf = (key, label) => {
      const id = this._setEnt(d, key); if (!id) return "";
      const v = this._timeOf(id);
      const loc = v ? new Date(v.getTime() - v.getTimezoneOffset() * 60000).toISOString().slice(0, 16) : "";
      return `<label class="ptf"><span>${label}${this._help(PCP_HELP[key])}</span><input type="datetime-local" data-dt="${pE(id)}" data-key="${key}" value="${loc}">
        ${loc ? `<button type="button" class="lnk" data-clr="${key === "arrival_time" ? "arrival" : "departure"}">Clear</button>` : ""}</label>`;
    };
    const bk = d.booking && d.booking.read ? `<div class="hint">Booking calendar${d.booking.next ? ` – next stay ${pE(this._bookingText(d.booking.next))}` : ""}. ${d.booking.override
      ? `Changed by hand – until the next arrival or departure. <button type="button" class="btn sm brel" data-brel>Follow the calendar again</button>` : "A change here lasts until the next arrival or departure."}</div>` : "";
    p.innerHTML = `<div class="pph"><div class="lbl">Mode</div>${bk}</div>
      ${opts.map((o) => opt("data-mode", o, o === d.mode, mc[o] || "var(--pc-base)", o, help[o], !!ent)).join("")}
      <div class="ptimes">${pTimes(d, tf("arrival_time", "Arrival"), tf("departure_time", "Departure"))}</div>`;
    p.querySelectorAll("[data-mode]").forEach((b) => b.addEventListener("click", () => {
      p.querySelectorAll("[data-mode]").forEach((x) => x.setAttribute("aria-pressed", x === b ? "true" : "false"));
      r.getElementById("modev").textContent = b.dataset.mode;
      this._call("select", "select_option", { entity_id: ent, option: b.dataset.mode });
      this._say(`Mode set to ${b.dataset.mode}. Replanning.`);
      if (b.dataset.mode === "Home") { this._pop(null); r.getElementById("b-mode").focus(); }
    }));
    p.querySelectorAll("[data-dt]").forEach((el) => el.addEventListener("change", () => {
      const which = el.dataset.key === "arrival_time" ? "arrival" : "departure";
      if (el.value) this._call("datetime", "set_value", { entity_id: el.dataset.dt, datetime: `${el.value.replace("T", " ")}:00` });
      else this._call("power_controller", "clear_time", { which });
      this._say(`${which === "arrival" ? "Arrival" : "Departure"} time ${el.value ? "saved" : "cleared"}`);
    }));
    p.querySelectorAll("[data-clr]").forEach((b) => b.addEventListener("click", (ev) => {
      ev.preventDefault();
      this._call("power_controller", "clear_time", { which: b.dataset.clr });
      const inp = b.parentElement.querySelector("input"); if (inp) inp.value = "";
      b.remove();
      this._say(`${b.dataset.clr === "arrival" ? "Arrival" : "Departure"} time cleared`);
    }));
    this._bindHelp(p);
  }

  /* live values straight from HA states (the 10-s websocket feed is the fallback) */
  _liveSoon() {
    if (this._liveT) return;
    this._liveT = setTimeout(() => { this._liveT = null; this._applyLive(); }, 1000);
  }

  _stateKw(id) {
    const st = id && this._hass?.states?.[id];
    if (!st || ["unknown", "unavailable", ""].includes(st.state)) return null;
    const v = pN(st.state); if (v === null) return null;
    return v * ({ W: 0.001, MW: 1000 }[String(st.attributes?.unit_of_measurement || "").trim()] || 1);
  }

  _deviceLiveKw(x) {
    const p = this._stateKw(x.entities?.power);
    if (p !== null) return Math.max(0, p);
    if (x.device_type === "ev_charger" && x.power_source !== "off") {
      for (const k of ["charging_current", "offered_current"]) {
        const st = x.entities?.[k] && this._hass?.states?.[x.entities[k]];
        const a = st ? pN(st.state) : null;
        if (a !== null) return Math.max(0, a) * 0.23;
      }
    }
    return pN(x.live_kw) ?? 0;
  }

  _applyLive() {
    const d = this._data; if (!d) return;
    const r = this.shadowRoot;
    const g = this._stateKw(d.history_entities?.grid_power);
    r.querySelectorAll('[data-live="grid"]').forEach((el) => { if (g !== null) el.textContent = pF(g); });
    this._gridDot();
    for (const x of d.devices) {
      const kw = this._deviceLiveKw(x);
      r.querySelectorAll(`[data-live="${x.entry_id}"]`).forEach((el) => { el.textContent = pF(kw); });
    }
  }

  _redrawCharts() {
    if (!this._data) return;
    if (this._tab === "ov") this._renderOverview(this._data);
    if (this._tab === "pr") this._renderPrice(this._data);
    if (this._tab === "pl") this._renderPlan(this._data);
    if (this._tab === "di") this._renderDistribution(this._data);
  }

  // ------------------------------------------------------------------ update
  /* 2.23.1: a re-render replaces sections with innerHTML; for a moment the page got shorter and
     the browser pulled the scroll position up. Hold the panel's height and the scroll position
     of the scrolling ancestor across the update. */
  _scroller() {
    let n = this;
    while (n) {
      n = n.parentNode || n.host;
      if (!n || n === document) break;
      if (n instanceof Element) {
        const oy = getComputedStyle(n).overflowY;
        if ((oy === "auto" || oy === "scroll") && n.scrollHeight > n.clientHeight) return n;
      }
    }
    return document.scrollingElement || document.documentElement;
  }

  _update() {
    const sc = this._scroller(), top = sc ? sc.scrollTop : 0;
    this.style.minHeight = `${this.offsetHeight}px`;
    try { this._updateNow(); } finally {
      if (sc && Math.abs(sc.scrollTop - top) > 1) sc.scrollTop = top;
      cancelAnimationFrame(this._mhRaf);
      this._mhRaf = requestAnimationFrame(() => { this.style.minHeight = ""; });
    }
  }

  _updateNow() {
    const r = this.shadowRoot;
    if (!r.getElementById("kpis")) return;
    r.getElementById("err").textContent = this._error ? `Could not load data: ${this._error}` : "";
    const d = this._data;
    if (!d) return;
    const now = new Date(d.now);
    r.getElementById("sub").textContent = `${now.toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" })} · ${pHH(now)}`;
    this._renderHead(d);
    this._redrawCharts();
    this._applyLive();
    if (this._tab === "dv") this._renderCards(d);
    if (this._tab === "rp") this._renderReports();
    if (this._tab === "se") {
      if (this._sub === "pri") this._renderPrio();
      else if (this._sub === "sch") { this._renderHouse(d); this._renderSchedules(d); this._renderArrival(d); }
      else if (this._sub === "prs") this._renderPresence(d);
      else this._renderSettings(d);
    }
  }

  _w(id) { return this.shadowRoot.getElementById(id)?.clientWidth || 600; }

  /* chart height: taller when its card is shown full screen */
  _fsH(svgId, h) {
    const fs = this.shadowRoot.fullscreenElement;
    const el = this.shadowRoot.getElementById(svgId);
    return fs && el && fs.contains(el) ? Math.max(h, window.innerHeight - 170) : h;
  }

  /* zoom & pan: wheel / pinch = zoom time, drag = pan, wheel or drag on the left axis (or
     Shift+wheel) = stretch the value axis, double-click / reset button = back to full view */
  _addZoom(k) {
    const r = this.shadowRoot, svg = r.getElementById(`svg-${k}`), id = `svg-${k}`;
    if (!svg || svg._zoomBound) return;
    svg._zoomBound = true;
    svg.classList.add("zoomable");
    const card = svg.closest(".card");
    const btn = document.createElement("button");
    btn.type = "button"; btn.className = "zrs"; btn.textContent = "Reset zoom"; btn.hidden = true;
    btn.addEventListener("click", () => { delete this._zoom[id]; this._redrawSoon(); });
    if (card) card.appendChild(btn);
    const view = () => this._zoom[id] || (this._zoom[id] = { a: 0, b: 1, y: 1 });
    const geo = () => this._geo[k] || { L: 40, iw: Math.max(1, (svg.viewBox.baseVal?.width || 600) - 52), W: svg.viewBox.baseVal?.width || 600 };
    const pos = (ev) => { const b = svg.getBoundingClientRect(), g = geo(); const x = (ev.clientX - b.left) * ((g.W || b.width) / b.width); return { x, fx: Math.max(0, Math.min(1, (x - g.L) / g.iw)), axis: x < g.L }; };
    const zoomX = (v, fx, f) => {
      const span = v.b - v.a, ns = Math.max(0.02, Math.min(1, span * f)), c = v.a + fx * span;
      v.a = Math.max(0, Math.min(1 - ns, c - fx * ns)); v.b = v.a + ns;
    };
    svg.addEventListener("wheel", (ev) => {
      ev.preventDefault();
      const p = pos(ev), v = view(), f = ev.deltaY < 0 ? 0.8 : 1.25;
      if (p.axis || ev.shiftKey) v.y = Math.max(1, Math.min(20, v.y / f)); else zoomX(v, p.fx, f);
      this._redrawSoon();
    }, { passive: false });
    const pts = new Map(); let drag = null;
    svg.addEventListener("pointerdown", (ev) => {
      pts.set(ev.pointerId, ev.clientX);
      const p = pos(ev), v = view();
      drag = { x: ev.clientX, y: ev.clientY, a: v.a, b: v.b, vy: v.y, axis: p.axis, moved: false,
               dist: pts.size === 2 ? Math.abs([...pts.values()][0] - [...pts.values()][1]) : null };
    });
    svg.addEventListener("pointermove", (ev) => {
      if (!drag || !pts.has(ev.pointerId)) return;
      pts.set(ev.pointerId, ev.clientX);
      const v = view(), b = svg.getBoundingClientRect(), g = geo(), wpx = b.width * g.iw / (g.W || b.width);
      if (pts.size === 2 && drag.dist) {                         // pinch
        const vals = [...pts.values()], dist = Math.abs(vals[0] - vals[1]) || 1;
        const mid = ((vals[0] + vals[1]) / 2 - b.left) * ((g.W || b.width) / b.width);
        v.a = drag.a; v.b = drag.b; zoomX(v, Math.max(0, Math.min(1, (mid - g.L) / g.iw)), drag.dist / dist);
        drag.moved = true; this._redrawSoon(); return;
      }
      const dx = ev.clientX - drag.x, dy = ev.clientY - drag.y;
      if (!drag.moved && Math.abs(dx) < 5 && Math.abs(dy) < 5) return;
      drag.moved = true;
      if (drag.axis) v.y = Math.max(1, Math.min(20, drag.vy * Math.exp(-dy / 80)));
      else if (ev.pointerType !== "touch" || Math.abs(dx) > Math.abs(dy)) {
        const span = drag.b - drag.a, sh = -dx / wpx * span;
        v.a = Math.max(0, Math.min(1 - span, drag.a + sh)); v.b = v.a + span;
      }
      this._redrawSoon();
    });
    const end = (ev) => { pts.delete(ev.pointerId); if (!pts.size) drag = null; };
    svg.addEventListener("pointerup", end); svg.addEventListener("pointercancel", end);
    svg.addEventListener("dblclick", () => { delete this._zoom[id]; this._redrawSoon(); });
  }

  _redrawSoon() {
    if (this._raf) return;
    this._raf = requestAnimationFrame(() => {
      this._raf = null; this._redrawCharts();
      const r = this.shadowRoot;
      for (const k of ["live", "ph", "hist", "ov", "pr", "pl", "pva"]) {
        const btn = r.getElementById(`svg-${k}`)?.closest(".card")?.querySelector(".zrs");
        if (btn) btn.hidden = !this._geo[k]?.zoomed;
      }
    });
  }

  _addFullscreenButtons() {
    const r = this.shadowRoot;
    r.querySelectorAll(".card").forEach((card) => {
      if (!card.querySelector(".chartw") || card.querySelector(".fsb")) return;
      const b = document.createElement("button");
      b.type = "button"; b.className = "fsb"; b.title = "Full screen"; b.setAttribute("aria-label", "Show chart full screen");
      b.innerHTML = PCP_FS_ICON;
      b.addEventListener("click", () => {
        if (r.fullscreenElement === card) document.exitFullscreen?.();
        else card.requestFullscreen?.().catch(() => this._say("Full screen is not available in this browser."));
      });
      card.classList.add("fsable");
      card.prepend(b);
    });
    this.shadowRoot.addEventListener("fullscreenchange", () => setTimeout(() => this._redrawCharts(), 60));
    document.addEventListener("fullscreenchange", () => setTimeout(() => this._redrawCharts(), 60));
  }

  // ------------------------------------------------------------------ shared builders
  _kpiHtml(items) {
    return items.map(([l, v, u, s, b, c, cls, mi, corner]) => `<div class="card kpi">${corner || ""}<div class="k-l">${l}</div><div class="k-v num ${cls || ""}${mi ? " mi" : ""}" ${mi ? `data-mi="${pE(mi)}" role="button" tabindex="0" title="Show history"` : ""}>${v}<small>${u}</small></div><div class="k-s">${s}</div>${b === null || b === undefined ? "" : `<div class="bar"><i style="width:${b}%;background:${c}"></i></div>`}</div>`).join("");
  }
  /* 2.22.2: the energy price now under the two price models not in use (incl. mark-up and VAT) */
  _modelsHtml(d, pn) {
    const all = pn.energy_by_model || {}, cur = d.price_model_key;
    const names = { norgespris: "Norgespris", spot_support: "Spot + support", spot: "Spot" };
    const rest = Object.keys(names).filter((m) => m !== cur && pN(all[m]) !== null)
      .map((m) => `<span class="k-m">${names[m]} <b class="num">${pF(all[m])}</b></span>`).join("");
    const fc = pn.spot_forecast ? `<span class="k-m" title="Nord Pool has not published this hour – the spot price is forecast">forecast</span>` : "";
    return rest || fc ? `<div class="k-ms">${rest}${fc}</div>` : "incl. mark-up and VAT";
  }
  _pct(a, b) { return Math.max(0, Math.min(100, (pN(a) ?? 0) / Math.max(0.01, pN(b) ?? 1) * 100)); }

  /* devices in stacking order: not controlled (forecast) first, then plan priority 1, 2, … */
  _stackOrder(d) {
    return d.devices.map((x, i) => ({ ...x, i }))
      .sort((a, b) => (a.forecast_only === b.forecast_only ? 0 : a.forecast_only ? -1 : 1)
        || (pN(a.plan_priority) ?? 99) - (pN(b.plan_priority) ?? 99) || a.i - b.i);
  }

  /* plan bars for n hours from now, stacked bottom-up: baseload, devices that are not controlled
     (forecast, lighter), then committed devices by plan priority – priority 1 at the bottom */
  _planSeries(d, n) {
    const idx = d.plan.index_now, at = (arr, t) => pN((arr || [])[idx + t]) ?? 0;
    const bars = [{ id: "base", name: "Baseload", color: "var(--pc-base)", values: [...Array(n).keys()].map((t) => at(d.plan.baseload_72h, t)) }];
    this._stackOrder(d).forEach((x) => {
      if (this._hidden[x.entry_id]) return;
      bars.push({ id: x.entry_id, name: x.forecast_only ? `${x.name} (forecast)` : `#${x.plan_priority} ${x.name}`,
        color: this._color(x.i), opacity: x.forecast_only ? 0.4 : 0.92,
        values: [...Array(n).keys()].map((t) => at(x.plan_72h, t)) });
    });
    const times = [...Array(n).keys()].map((t) => new Date(new Date(d.plan.start).getTime() + (idx + t) * 3600e3));
    return { bars, times, idx, at };
  }

  _planTip(d, s) {
    return (t) => {
      const tot = s.bars.reduce((a, b) => a + (pN(b.values[t]) ?? 0), 0);
      const rows = s.bars.filter((b) => (pN(b.values[t]) ?? 0) > 0.02).reverse().map((b) => `<div class="r"><span><i class="sw" style="background:${b.color}"></i> ${pE(b.name)}</span><b class="num">${pF(b.values[t])}</b></div>`).join("");
      return `<b>${pDay(s.times[t])} ${pHH(s.times[t])}</b><div class="r"><span>Total</span><b class="num">${tot.toFixed(2)} kWh</b></div>
        <div class="r"><span>All-in price</span><b class="num">${pF(s.at(d.plan.price_72h, t))} NOK</b></div>
        <div class="r"><span>Hour allowance</span><span class="num">${pF(s.at(d.plan.hour_cap_72h, t))} kWh</span></div>
        <div class="r"><span>Occupancy</span><span>${pE((PCP_OCC[(d.plan.occupancy_72h || [])[s.idx + t]] || ["–"])[0])}</span></div><div class="sep"></div>${rows}`;
    };
  }

  _tipAt(k, ev) {
    const g = this._geo[k], r = this.shadowRoot, svg = r.getElementById(`svg-${k}`), tip = r.getElementById(`tip-${k}`);
    if (!g || !tip) return;
    const b = svg.getBoundingClientRect(), mx = (ev.clientX - b.left) * (g.W / b.width), t = Math.floor((mx - g.L) / g.bw);
    const hv = svg.querySelector(".hv");
    if (t < 0 || t >= g.n) { tip.style.display = "none"; if (hv) hv.style.opacity = 0; return; }
    tip.innerHTML = g.html(t + (g.off || 0));
    tip.style.display = "block";
    const px = (g.L + t * g.bw) * (b.width / g.W); let left = px + 16; if (left + 220 > b.width) left = px - 230;
    tip.style.left = `${Math.max(0, left)}px`; tip.style.top = "8px";
    if (hv) { const cx = g.L + (t + 0.5) * g.bw; hv.setAttribute("x1", cx); hv.setAttribute("x2", cx); hv.style.opacity = 0.35; }
  }

  // ------------------------------------------------------------------ OVERVIEW
  _renderOverview(d) {
    const r = this.shadowRoot, k = d.kpi, np = d.norgespris || {}, he = d.history_entities || {}, te = d.tile_entities || {};
    const steps = d.tariff.capacity_steps || [];
    const si = steps.findIndex((s) => s.upper_kw > 0 && Math.abs(s.upper_kw - k.active_step_kw) < 1e-6);
    const lower = si > 0 ? steps[si - 1].upper_kw : 0;
    const ssi = steps.findIndex((s) => s.upper_kw > 0 && Math.abs(s.upper_kw - k.selected_step_kw) < 1e-6);
    const selLower = ssi > 0 ? steps[ssi - 1].upper_kw : 0;
    const pn = k.price_now || {};
    r.getElementById("safe").innerHTML = k.startup_wait
      ? `<div class="safe" style="border-color:var(--warning-color);background:color-mix(in srgb, var(--warning-color) 10%, transparent)"><b style="color:var(--warning-color)">STARTING</b> · waiting for the first grid reading after start-up (max 3 min). Nothing is switched meanwhile.</div>`
      : k.safe_mode
      ? `<div class="safe"><b>SAFE MODE</b> · budget limited to the safe value${k.safe_mode_latched ? ` until ${pHH(new Date(new Date(d.now).setMinutes(60, 0, 0)))}` : " while the grid reading is missing"}.
         ${k.safe_mode_sensor_ok ? "The grid sensor is back – safe mode is held to the end of the hour." : "The grid power sensor is not updating – check the meter / HAN reader."}
         ${k.safe_mode_since ? `Since ${pHH(new Date(k.safe_mode_since))}.` : ""}</div>` : "";
    this._renderHourChecks(d);
    this._renderStepPending(k);
    r.getElementById("kpis").innerHTML = this._kpiHtml([
      ["Grid power", `<span data-live="grid">${pF(k.grid_power_kw)}</span>`, "kW", `whole house · limit now ${pF(k.limit_now_kw)} kW`, this._pct(k.grid_power_kw, k.limit_now_kw), k.grid_power_kw > k.limit_now_kw ? "var(--error-color)" : "var(--primary-color)", "", he.grid_power, `<span class="sdot" id="griddot" role="img"></span>`],
      ["This hour", pF(k.energy_this_hour_kwh), "kWh", `projected ${pF(k.energy_projected_kwh, 1)} of ${pF(k.hour_allowance_kwh)} kWh allowed · avg 60 min ${pF(k.p_avg_60m_kw)} kW · ${k.hour_energy_source === "hour_sensor" ? "hour sensor" : "integrated grid power"}`, this._pct(k.energy_projected_kwh, k.hour_allowance_kwh), k.energy_projected_kwh > k.hour_allowance_kwh ? "var(--warning-color)" : "var(--success-color)", "", te.energy_this_hour],
      ["Capacity step", `${lower}–${pF(k.active_step_kw, 0)}`, "kW",
        (k.step_locked ? `<span class="warnt">⚠ selected ${selLower}–${pF(k.selected_step_kw, 0)} kW · in use ${lower}–${pF(k.active_step_kw, 0)} kW (accepted for this month)</span> · ` : `selected step · `)
        + `top-3 average ${pF(k.top3_mean_kw)} kWh/h · ${pNok(k.capacity_charge_nok)} NOK`, this._pct(k.top3_mean_kw, k.active_step_kw), k.step_locked ? "var(--error-color)" : "var(--warning-color)", k.step_locked ? "warnv" : "", te.monthly_max],
      ["Price now", pF(pn.total), "NOK/kWh", `energy ${pF(pn.energy)} + grid ${pF(pn.grid)}${pn.period ? ` (${pE(pn.period)})` : ""}`, null, null, "", te.energy_price],
      ["Month to date", pNok(k.month_cost_nok), "NOK", `${pNok(k.month_energy_kwh)} kWh · ${k.month_source?.operator_until ? `grid operator's values to ${pDay(new Date(k.month_source.operator_until))} ${pHH(new Date(new Date(k.month_source.operator_until).getTime() + 3600e3))}, meter after · ` : ""}${k.month_source?.source === "statistics" ? `from meter statistics${k.month_source.missing_hours ? ` (${k.month_source.missing_hours} h missing)` : ""}${k.month_source.corrected_hours ? ` · ${k.month_source.corrected_hours} implausible h corrected` : ""}` : "live (no meter statistics)"}`, null, null, "", te.monthly_cost],
      np.active ? ["Norgespris left", pNok(np.remaining_kwh), "kWh", np.projected_reach_date ? `runs out ≈ ${pDay(new Date(np.projected_reach_date))}` : `of ${pNok(np.volume_kwh)} kWh · lasts the month`, 100 - this._pct(np.used_kwh, np.volume_kwh), "var(--info-color, var(--primary-color))", "", te.norgespris_remaining]
        : ["Norgespris benefit", k.shadow_benefit_nok === null || k.shadow_benefit_nok === undefined ? (d.shadow?.waiting ? "Starting" : "Off") : `${k.shadow_benefit_nok >= 0 ? "+" : ""}${pNok(k.shadow_benefit_nok)}`, k.shadow_benefit_nok === null || k.shadow_benefit_nok === undefined ? "" : "NOK", "vs. optimised spot this month", null, null, "", te.shadow_benefit],
    ]);
    this._gridDot();
    this._renderStatus(d);
    this._renderCtl(d);
    this._renderStays(d);
    this._renderLive(d);
    this._renderPhases(d);
    this._renderHistory(d);
    // plan (24 h) + device table
    const s = this._planSeries(d, 24);
    const g = pcBarChart(r.getElementById("svg-ov"), this._w("cw-ov"), { view: this._zoom["svg-ov"], n: 24, times: s.times, bars: s.bars, focusId: this._focus, height: this._fsH("svg-ov", 220), yLabel: "kWh/h", yrLabel: "NOK/kWh",
      cap: { values: s.times.map((_, t) => s.at(d.plan.hour_cap_72h, t)), label: "hour allowance" },
      lines: [{ name: "price", color: "var(--primary-text-color)", values: s.times.map((_, t) => s.at(d.plan.price_72h, t)), axis: "r", step: true }] });
    this._geo.ov = { ...g, html: this._planTip(d, s) };
    this._renderDevTable(d);
  }

  // 2.25.0: planned arrivals, stays and departures – from the booking calendar, else Mode with its
  // Arrival / Departure times. Hidden when there is nothing planned.
  /* 2.29.0: the status text (same as sensor.power_controller_status) */
  _renderStatus(d) {
    const el = this.shadowRoot.getElementById("ovst");
    if (!el) return;
    el.hidden = false;
    const lines = d.status || [], sig = JSON.stringify(lines);
    if (sig === this._ovstSig) return;
    this._ovstSig = sig;
    el.innerHTML = `<div class="lbl">Status</div><div${this._mi(d.tile_entities?.status_text)}>${lines.length
      ? lines.map((x) => `<div class="stl ${x.level === "info" ? "" : pE(x.level)}"><ha-icon icon="${pE(x.icon)}"></ha-icon><span>${pE(x.text)}</span></div>`).join("")
      : `<div class="stl"><ha-icon icon="mdi:check-circle-outline"></ha-icon><span>Alt er normalt.</span></div>`}</div>`;
  }

  /* 2.29.1: the priority profile select: { id, value, options }, or null when there is nothing to choose */
  _prio(d) {
    const id = this._setEnt(d, "priority_profile"), st = id && this._hass?.states?.[id];
    const off = d?.priority_off || [];
    const options = (st?.attributes?.options || []).filter((o) => o === st.state || !off.includes(o));
    return options.length > 1 ? { id, value: st.state, options } : null;
  }

  _setPrio(id, value) {
    this._call("select", "select_option", { entity_id: id, option: value });
    this._say(`Priority set to ${value}. Replanning.`);
  }

  /* 2.25.4: Mode / Occupancy buttons on the Overview (Settings → General → Appearance) */
  _renderCtl(d) {
    const r = this.shadowRoot, el = r.getElementById("ovctl"), ui = this._ui();
    if (!el) return;
    const pr = ui.ov_priority ? this._prio(d) : null;
    el.hidden = !(ui.ov_mode || ui.ov_occupancy || pr);
    if (el.hidden) { this._ctlSig = null; return; }
    const act = r.activeElement;
    if (act && el.contains(act) && act.tagName === "INPUT") return;              // typing a time: keep the field
    const mEnt = d.entities?.mode_select, oEnt = d.entities?.occupancy_select;
    const arrId = this._setEnt(d, "arrival_time"), depId = this._setEnt(d, "departure_time");
    const arr = this._timeOf(arrId), dep = this._timeOf(depId);
    const sig = JSON.stringify([ui, d.residence, d.mode, d.occupancy_selected, d.occupancy, d.occupancy_scheduled, arr?.getTime(), dep?.getTime(),
      d.booking?.override, d.booking?.next?.start, !!mEnt, !!oEnt, pr]);
    if (sig === this._ctlSig) return;
    this._ctlSig = sig;
    const btn = (attr, val, on, icon, label, help, ok) => `<button type="button" class="cb" ${attr}="${pE(val)}" aria-pressed="${on}" ${ok ? "" : "disabled"} title="${pE(help || "")}">
      <ha-icon icon="${icon}"></ha-icon><span>${pE(label)}</span></button>`;
    const now = new Date(d.now);
    const tf = (id, key, label, v) => {
      if (!id) return "";
      const loc = v ? new Date(v.getTime() - v.getTimezoneOffset() * 60000).toISOString().slice(0, 16) : "";
      const left = v && v > now ? ` · in ${pDur((v - now) / 3600e3)}` : "";
      return `<label class="ptf"><span>${label}${left}</span><input type="datetime-local" data-dt="${pE(id)}" data-key="${key}" value="${loc}">
        ${loc ? `<button type="button" class="lnk" data-clr="${key === "arrival_time" ? "arrival" : "departure"}">Clear</button>` : ""}</label>`;
    };
    const parts = [];
    if (ui.ov_mode) {
      const opts = this._hass?.states?.[mEnt]?.attributes?.options || ["Home", "Away", "Arriving"], help = PCP_OPT_HELP.mode || {};
      const bk = d.booking && d.booking.read ? `<div class="hint">${d.booking.override ? `Changed by hand – the booking calendar takes over again at the next arrival or departure. <button type="button" class="btn sm brel" data-brel>Follow the calendar again</button>`
        : `Follows the booking calendar${d.booking.next ? ` – next stay ${pE(this._bookingText(d.booking.next))}` : ""}.`}</div>` : "";
      parts.push(`<div class="cg"><div class="lbl">Mode</div><div class="cbs">${opts.map((o) => btn("data-cmode", o, o === d.mode, PCP_MODE_ICON[o] || "mdi:home", o, help[o], !!mEnt)).join("")}</div>
        ${bk}<div class="ptimes">${pTimes(d, tf(arrId, "arrival_time", "Arrival", arr), tf(depId, "departure_time", "Departure", dep))}</div></div>`);
    }
    if (ui.ov_occupancy) {
      const labels = d.occupancy_labels || {}, away = d.mode === "Away", help = PCP_OPT_HELP.occupancy_select || {};
      parts.push(`<div class="cg"><div class="lbl">Occupancy</div><div class="cbs">${Object.entries(labels).map(([k, l]) =>
        btn("data-cocc", l, d.occupancy_selected === k, PCP_OCC_ICON[k] || "mdi:home", l, help[l], !!oEnt && !away)).join("")}</div>
        <div class="hint">${away ? "Ignored while Mode is Away." : `Schedule says <b>${pE((PCP_OCC[d.occupancy_scheduled] || ["–"])[0])}</b> · effective now <b>${pE((PCP_OCC[d.occupancy] || ["–"])[0])}</b>`}</div></div>`);
    }
    let prio = "";
    if (pr) {                                              // 2.29.1: below Mode and Occupancy; 2.29.2: one low row
      const help = PCP_OPT_HELP.priority_profile || {};
      prio = `<div class="cprio"><div class="lbl">Priority</div><div class="cbs">${pr.options.map((o) =>
        btn("data-cprio", o, o === pr.value, PCP_PRIO_ICON[o] || "mdi:format-list-numbered", o, help[o], true)).join("")}</div>
        ${pr.value !== "Normal" && help[pr.value] ? `<div class="hint">${pE(help[pr.value])}</div>` : ""}</div>`;
    }
    el.innerHTML = `${parts.length ? `<div class="cgs">${parts.join("")}</div>` : ""}${prio}`;
    el.querySelectorAll("[data-cmode]").forEach((b) => b.addEventListener("click", () => {
      if (b.getAttribute("aria-pressed") === "true") return;
      el.querySelectorAll("[data-cmode]").forEach((x) => x.setAttribute("aria-pressed", x === b ? "true" : "false"));
      this._call("select", "select_option", { entity_id: mEnt, option: b.dataset.cmode });
      this._say(`Mode set to ${b.dataset.cmode}. Replanning.`);
    }));
    el.querySelectorAll("[data-cprio]").forEach((b) => b.addEventListener("click", () => {
      if (b.getAttribute("aria-pressed") === "true") return;
      el.querySelectorAll("[data-cprio]").forEach((x) => x.setAttribute("aria-pressed", x === b ? "true" : "false"));
      this._setPrio(pr.id, b.dataset.cprio);
    }));
    el.querySelectorAll("[data-cocc]").forEach((b) => b.addEventListener("click", () => {
      if (b.getAttribute("aria-pressed") === "true") return;
      el.querySelectorAll("[data-cocc]").forEach((x) => x.setAttribute("aria-pressed", x === b ? "true" : "false"));
      this._call("select", "select_option", { entity_id: oEnt, option: b.dataset.cocc });
      this._say(`Occupancy set to ${b.dataset.cocc}. Replanning.`);
    }));
    el.querySelectorAll("[data-dt]").forEach((inp) => inp.addEventListener("change", () => {
      const which = inp.dataset.key === "arrival_time" ? "arrival" : "departure";
      if (inp.value) this._call("datetime", "set_value", { entity_id: inp.dataset.dt, datetime: `${inp.value.replace("T", " ")}:00` });
      else this._call("power_controller", "clear_time", { which });
      this._say(`${which === "arrival" ? "Arrival" : "Departure"} time ${inp.value ? "saved" : "cleared"}`);
      inp.blur();
    }));
    el.querySelectorAll("[data-clr]").forEach((b) => b.addEventListener("click", (ev) => {
      ev.preventDefault();
      this._call("power_controller", "clear_time", { which: b.dataset.clr });
      this._say(`${b.dataset.clr === "arrival" ? "Arrival" : "Departure"} time cleared`);
    }));
  }

  _renderStays(d) {
    const el = this.shadowRoot.getElementById("stays");
    if (!el) return;
    const now = new Date(d.now || Date.now());
    const day = (t) => t.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });
    const at = (t) => `${day(t)} <b>${pHH(t)}</b>`;
    const dur = (a, b) => { const h = Math.round((b - a) / 3600e3); return h >= 48 ? `${Math.floor(h / 24)} d ${h % 24 ? `${h % 24} h` : ""}`.trim() : `${h} h`; };
    const until = (t) => { const m = Math.max(0, Math.round((t - now) / 60e3)); return m < 60 ? `in ${m} min` : m < 48 * 60 ? `in ${Math.floor(m / 60)} h ${m % 60 ? `${m % 60} min` : ""}`.trim() : `in ${Math.round(m / 1440)} days`; };
    const rows = [];
    const b = d.booking;
    if (b && b.read) {
      (b.blocks || []).forEach((blk, bi) => {
        const stays = (blk.stays || []).map((x) => ({ ...x, a: new Date(x.start), z: new Date(x.end) })).sort((x, y) => x.a - y.a);
        stays.forEach((x, i) => {
          if (x.z <= now) return;
          const cur = x.a <= now;
          const tag = cur ? ["Now", "ok"] : rows.some((r) => r.kind === "stay" && !r.cur) ? ["Later", "mut"] : ["Next", "info"];
          rows.push({ kind: "stay", cur, html: `<span class="chip c-${tag[1]}">${tag[0]}</span>
            <span class="stw">${x.title ? `<b>${pE(x.title)}</b> · ` : ""}${cur ? `arrived ${at(x.a)}` : `arrival ${at(x.a)} <small>(${until(x.a)})</small>`}</span>
            <span class="stw">departure ${at(x.z)} <small>(${cur ? until(x.z) : dur(x.a, x.z)})</small></span>` });
          const nx = stays[i + 1];
          if (nx && nx.a > x.z) rows.push({ kind: "gap", html: `<span class="chip c-mut">Gap</span><span class="stw">kept at eco ${dur(x.z, nx.a)} – warm again for the next arrival</span><span></span>` });
        });
        if (bi < (b.blocks.length - 1)) rows.push({ kind: "away", html: `<span class="chip c-mut">Away</span><span class="stw">empty house ${dur(new Date(blk.end), new Date(b.blocks[bi + 1].start))}</span><span></span>` });
      });
    } else {
      const arr = this._timeOf(this._setEnt(d, "arrival_time")), dep = this._timeOf(this._setEnt(d, "departure_time"));
      const two = [];
      if (dep && dep > now) two.push({ kind: "stay", html: `<span class="chip c-info">Departure</span><span class="stw">${at(dep)} <small>(${until(dep)})</small></span><span></span>` });
      if (arr && arr > now) two.unshift({ kind: "stay", html: `<span class="chip c-info">Arrival</span><span class="stw">${at(arr)} <small>(${until(arr)})</small> – the house is warm by then</span><span></span>` });
      rows.push(...(d.residence === "part_time" ? two : two.reverse()));
    }
    const sig = JSON.stringify([rows.map((r) => r.html), b?.override, b?.error]);
    if (sig === this._staySig) return;
    this._staySig = sig;
    el.hidden = !rows.length && !(b && b.entity);
    el.innerHTML = `<div class="hd"><div><h2>Arrivals, stays &amp; departures</h2><div class="hint">${b ? `From the booking calendar${b.override ? " · Mode changed by hand until the next arrival or departure" : ""}` : "From Mode and its Arrival / Departure times"} · Mode now <b>${pE(d.mode || "–")}</b></div></div></div>
      ${b?.error ? `<div class="hint warnt">${pE(b.error)}</div>` : ""}
      <div class="stays">${rows.map((r) => `<div class="str ${r.kind}">${r.html}</div>`).join("") || `<div class="hint">No stays planned in the next days.</div>`}</div>`;
  }

  _renderLive(d) {
    const r = this.shadowRoot, he = d.history_entities || {}, h = this._hist.hour || {}, now = this._hist.t || Date.now();
    // fine resolution: one bin per ~5 s (or per pixel), value = the step value at that moment
    const t0 = now - 3600e3, bins = Math.max(120, Math.min(720, Math.round(this._w("svg-live") - 52)));
    const step = (pts) => { const out = []; let j = 0, cur = null;
      for (let i = 0; i < bins; i++) { const t = t0 + (i + 0.5) * 3600e3 / bins; while (j < pts.length && pts[j][0] <= t) { cur = pts[j][1]; j++; } out.push(cur); }
      return out; };
    const stacked = [];
    let sumBins = new Array(bins).fill(0);
    // stack bottom-up in plan-priority order (priority 1 at the bottom), "Other" on top
    const order = d.devices.map((x, i) => ({ ...x, i })).sort((a, b) => (pN(a.plan_priority) ?? 99) - (pN(b.plan_priority) ?? 99));
    order.forEach((x) => {
      const id = he.devices?.[x.entry_id]; const pts = (h[id] || []).map(([t, v]) => [t, v * this._scale(id)]).sort((a, b) => a[0] - b[0]);
      if (!pts.length) return;
      const vals = step(pts).map((v) => Math.max(0, v ?? 0));
      sumBins = sumBins.map((a, j) => a + vals[j]);
      stacked.push({ name: x.name, color: this._color(x.i), values: vals, live: this._deviceLiveKw(x), eid: x.entry_id, mi: x.entities?.power || id });
    });
    const gid = he.grid_power, gp = (h[gid] || []).map(([t, v]) => [t, v * this._scale(gid)]).sort((a, b) => a[0] - b[0]);
    let other = null;
    if (gp.length) {
      const g = step(gp).map((v) => v ?? 0);
      const vals = g.map((v, j) => Math.max(0, v - sumBins[j]));
      other = Math.max(0, (pN(d.kpi.grid_power_kw) ?? 0) - order.reduce((a, x) => a + (pN(x.live_kw) ?? 0), 0));
      stacked.push({ name: "Other", color: "var(--pc-base)", values: vals, live: other });       // no entity of its own
    }
    this._geo.live = pcTsChart(r.getElementById("svg-live"), this._w("svg-live"), { view: this._zoom["svg-live"], t0, t1: now, bins, stacked, yLabel: "kW", height: this._fsH("svg-live", 230) });
    r.getElementById("lg-live").innerHTML = stacked.length
      ? stacked.slice().reverse().map((st) => `<span class="lg static${st.mi ? " mi" : ""}" ${st.mi ? `data-mi="${pE(st.mi)}" role="button" tabindex="0" title="Show history"` : ""}><span class="sw" style="background:${st.color}"></span>${pE(st.name)} <b class="num"><span ${st.eid ? `data-live="${st.eid}"` : ""}>${pF(st.live, 2)}</span> kW</b></span>`).join("")
        + `<span class="lg static tot${he.grid_power ? " mi" : ""}" ${he.grid_power ? `data-mi="${pE(he.grid_power)}" role="button" tabindex="0" title="Show history"` : ""}>Grid <b class="num"><span data-live="grid">${pF(d.kpi.grid_power_kw, 2)}</span> kW</b></span>`
      : `<span class="hint">No recorder history yet for the power sensors.</span>`;
  }

  _renderPhases(d) {
    const r = this.shadowRoot, he = d.history_entities || {}, h = this._hist.day || {}, now = this._hist.t || Date.now();
    const cc = { L1: "var(--pc-l1)", L2: "var(--pc-l2)", L3: "var(--pc-l3)" }, vc = { "L1-L2": "var(--pc-v1)", "L2-L3": "var(--pc-v2)", "L3-L1": "var(--pc-v3)" };
    const series = [];
    for (const [ph, id] of Object.entries(he.currents || {})) if (id && h[id]) series.push({ name: `${ph} A`, color: cc[ph], points: h[id].map(([t, v]) => [t, v * this._scale(id)]), width: 1.2, mi: id });
    // voltages below 100 V are treated as missing (dead/faulty sensor) so they cannot squash the 215–230 V window
    const bad = [];
    for (const [lbl, id] of Object.entries(he.voltages || {})) {
      if (!id || !h[id]) continue;
      const pts = h[id].map(([t, v]) => [t, pN(v) !== null && v >= PCP_MIN_VALID_V ? v : null]);
      const valid = pts.some(([, v]) => v !== null);
      if (!valid) bad.push(lbl);
      series.push({ name: `${lbl} V${valid ? "" : " · no data"}`, color: vc[lbl], axis: "r", points: pts, width: 1, invalid: !valid, mi: id });
    }
    this._geo.ph = pcTsChart(r.getElementById("svg-ph"), this._w("svg-ph"), { view: this._zoom["svg-ph"], t0: now - 24 * 3600e3, t1: now, series, yLabel: "A", yrLabel: "V", height: this._fsH("svg-ph", 210), rWindow: [215, 230] });
    r.getElementById("lg-ph").innerHTML = series.length ? series.map((x) => `<span class="lg static${x.invalid ? " bad" : ""} mi" data-mi="${pE(x.mi)}" role="button" tabindex="0" ${x.invalid ? `title="All values are below ${PCP_MIN_VALID_V} V – check the sensor"` : `title="Show history"`}><span class="sw" style="background:${x.color}"></span>${x.name}</span>`).join("")
        + (bad.length ? `<span class="hint warnt">⚠ ${bad.join(", ")}: no valid voltage (all values below ${PCP_MIN_VALID_V} V) – check the sensor.</span>` : "")
      : `<span class="hint">No recorder history yet. Voltage sensors are optional (Configure → Sensors and general settings).</span>`;
    r.getElementById("phv").innerHTML = pPh(d).map((ph) => { const id = he.currents?.[ph]; return `<span${id ? ` class="mi" data-mi="${pE(id)}" role="button" tabindex="0" title="Show history"` : ""}>${ph} <b>${pF(d.phases[ph]?.amps, 1)} A</b></span>`; }).join("");
  }

  _renderHistory(d) {
    const r = this.shadowRoot, back = 72, ahead = 72 - d.plan.index_now, n = back + ahead;
    const start = new Date(d.plan.start).getTime() + d.plan.index_now * 3600e3;    // current hour
    const times = [...Array(n).keys()].map((i) => new Date(start + (i - back) * 3600e3));
    const meas = new Array(n).fill(null), price = new Array(n).fill(null), planned = new Array(n).fill(null);
    const stats = this._hist.stats || [], sc = this._scale(d.history_entities?.grid_power);
    for (const [t, v] of stats) { const i = Math.round((t - (start - back * 3600e3)) / 3600e3); if (i >= 0 && i < back) meas[i] = v * sc; }
    for (const h of d.plan_history || []) {
      const i = Math.round((Date.parse(h.ts) - (start - back * 3600e3)) / 3600e3);
      if (i >= 0 && i < back) { if (meas[i] === null) meas[i] = h.actual_kwh; price[i] = h.price; planned[i] = h.planned_kwh; }
    }
    const s = this._planSeries(d, ahead);
    const bars = [{ id: "meas", name: "Measured", color: "var(--pc-meas)", values: meas }];
    for (const b of s.bars) bars.push({ ...b, values: [...new Array(back).fill(null), ...b.values] });
    for (let t = 0; t < ahead; t++) price[back + t] = s.at(d.plan.price_72h, t);
    const g = pcBarChart(r.getElementById("svg-hist"), this._w("cw-hist"), { view: this._zoom["svg-hist"], n, times, bars, nowIdx: back, height: this._fsH("svg-hist", 260), yLabel: "kWh/h", yrLabel: "NOK/kWh",
      lines: [{ name: "price", color: "var(--primary-text-color)", values: price, axis: "r", step: true, gap: true },
        { name: "plan (past)", color: "var(--warning-color)", values: planned, dash: "3 3", width: 1.3, gap: true }] });
    this._geo.hist = { ...g, html: (i) => {
      const isPast = i < back, tot = bars.reduce((a, b) => a + (pN(b.values[i]) ?? 0), 0);
      return `<b>${pDay(times[i])} ${pHH(times[i])} · ${isPast ? "measured" : "planned"}</b><div class="r"><span>${isPast ? "Consumption" : "Planned"}</span><b class="num">${pF(tot)} kWh</b></div>
        ${isPast && planned[i] !== null ? `<div class="r"><span>Plan expected</span><span class="num">${pF(planned[i])} kWh</span></div>` : ""}
        <div class="r"><span>Price</span><span class="num">${pF(price[i])} NOK</span></div>`;
    } };
    const gid = d.history_entities?.grid_power;
    r.getElementById("lg-hist").innerHTML = `<span class="lg static${gid ? " mi" : ""}" ${gid ? `data-mi="${pE(gid)}" role="button" tabindex="0" title="Show history"` : ""}><span class="sw" style="background:var(--pc-meas)"></span>Measured (recorder statistics)</span>
      <span class="lg static"><span class="sw" style="background:var(--pc-base)"></span>Planned: baseload + devices</span>
      <span class="lg static"><span class="sw ln" style="border-color:var(--warning-color)"></span>What the plan expected</span>
      <span class="lg static"><span class="sw ln" style="border-color:var(--primary-text-color);border-top-style:solid"></span>Price</span>`;
  }

  _renderDevTable(d) {
    const r = this.shadowRoot, idx = d.plan.index_now;
    const sorted = d.devices.map((x, i) => ({ ...x, _i: i }))
      .sort((a, b) => (pN(a.plan_priority) ?? 99) - (pN(b.plan_priority) ?? 99) || a._i - b._i);
    r.getElementById("devs").innerHTML = sorted.map((x) => { const i = x._i;
      const st = PCP_STATUS[x.committed ? x.ui_status : "manual"] || PCP_STATUS.waiting;
      const plan = (x.plan_72h || []).slice(idx, idx + 24).map((v) => pN(v) ?? 0);
      const mx = Math.max(...plan, 0.5);
      const sp = plan.map((v) => `<i style="height:${Math.max(4, v / mx * 100)}%;background:${this._color(i)};opacity:${v > 0.05 ? (x.forecast_only ? 0.45 : 0.9) : 0.2}"></i>`).join("");
      const n = x.next_action;
      const nx = x.forecast_only ? `≈ ${plan.reduce((a, b) => a + b, 0).toFixed(1)} kWh/24 h` : n ? (n.running_now ? `now → ${pHH(new Date(n.end))}` : `${pHH(new Date(n.start))}–${pHH(new Date(n.end))}`) : "none";
      return `<div class="dev${this._focus === x.entry_id ? " sel" : ""}" role="button" tabindex="0" data-id="${x.entry_id}" aria-pressed="${this._focus === x.entry_id}">
        <span class="dn"><i class="sw" style="background:${this._color(i)}"></i> ${pE(x.name)}<small>${PCP_TYPE[x.device_type] || ""} · ${pE(x.phase_pair || "")}</small></span>
        <span><span class="chip c-${st[1]}">${st[0]}</span></span><span class="x num">${x.committed || x.power_source === "measured" ? `<span data-live="${x.entry_id}"${this._mi(this._powerId(x))}>${pF(this._deviceLiveKw(x))}</span> kW` : "–"}</span>
        <span class="x num">${nx}</span><span class="x spark" title="max ${mx.toFixed(1)} kWh/h">${sp}<em>${mx.toFixed(1)}</em></span><span class="x"><span class="prio">${x.plan_priority}</span></span></div>`;
    }).join("") || `<div class="hint" style="padding:10px">No devices yet. Add them under Settings → Devices &amp; services → Power Controller.</div>`;
    r.querySelectorAll("#devs .dev").forEach((el) => {
      const go = () => { const id = el.dataset.id; this._focus = this._focus === id ? null : id;
        r.getElementById("sel").textContent = this._focus ? `Highlighting ${d.devices.find((x) => x.entry_id === id)?.name}` : "All devices";
        this._renderOverview(this._data); };
      el.addEventListener("click", go);
      el.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); } });
    });
  }

  // ------------------------------------------------------------------ PRICE
  _renderPrice(d) {
    const r = this.shadowRoot, k = d.kpi, pn = k.price_now || {}, np = d.norgespris || {}, te = d.tile_entities || {};
    r.getElementById("kpis-pr").innerHTML = this._kpiHtml([
      ["Price now", pF(pn.total), "NOK/kWh", `incl. VAT · ${pE(d.price_model)}`, null, null, "", te.energy_price],
      [`Energy part · ${pE(d.price_model || "")}`, pF(pn.energy), "NOK/kWh", this._modelsHtml(d, pn), null, null, "", te.energy_price],
      ["Grid part", pF(pn.grid), "NOK/kWh", `energy charge + fees${pn.period ? ` · ${pE(pn.period)}` : ""}`, null, null, "", te.grid_tariff],
      ["Capacity charge", pNok(k.capacity_charge_nok), "NOK", `this month · top-3 ${pF(k.top3_mean_kw)} kWh/h`, null, null, "", te.capacity_charge],
      ["Month to date", pNok(k.month_cost_nok), "NOK", `${pNok(k.month_energy_kwh)} kWh`, null, null, "", te.monthly_cost],
    ]);
    // 15-minute prices (Nord Pool quarters) when available, otherwise hourly
    const q = (d.plan.price_15m || []).length >= 4, spp = q ? 4 : 1;
    const idx = d.plan.index_now * spp, n = 72 * spp - idx;
    const hr = (t) => Math.floor((idx + t) / spp);
    const tot = (t) => pN(q ? d.plan.price_15m[idx + t] : d.plan.price_72h[idx + t]);
    const spot = (t) => pN(q ? d.plan.spot_15m[idx + t] : d.plan.spot_72h[idx + t]);
    const gridH = (h) => { const a = pN(d.plan.price_72h[h]), e = pN(d.plan.energy_72h[h]); return a === null || e === null ? null : Math.max(0, a - e); };
    const times = [...Array(n).keys()].map((t) => new Date(new Date(d.plan.start).getTime() + (idx + t) * 3600e3 / spp));
    const grid = times.map((_, t) => gridH(hr(t)));
    const isFc = (t) => t < n && !!(d.plan.spot_forecast_72h || [])[hr(t)];
    const energy = times.map((_, t) => { const a = tot(t), g = grid[t]; return a === null || g === null ? null : Math.max(0, a - g); });
    const g = pcBarChart(r.getElementById("svg-pr"), this._w("cw-pr"), { view: this._zoom["svg-pr"], n, times, height: this._fsH("svg-pr", 250), yLabel: "NOK/kWh",
      // 2.22.2: hours Nord Pool has not published (forecast) in their own colour – the grid part is always known
      bars: [{ id: "e", name: "Energy", color: "var(--pc-meas)", values: energy.map((v, t) => (isFc(t) ? null : v)) },
        { id: "ef", name: "Energy · forecast", color: "var(--pc-fc)", values: energy.map((v, t) => (isFc(t) ? v : null)) },
        { id: "g", name: "Grid", color: "var(--pc-grid)", values: grid }],
      lines: [{ name: "spot", color: "var(--primary-text-color)", values: times.map((_, t) => (isFc(t) ? null : spot(t))), dash: "4 3", width: 1.3 },
        { name: "spot · forecast", color: "var(--pc-fc)", values: times.map((_, t) => (isFc(t) || isFc(t + 1) ? spot(t) : null)), dash: "4 3", width: 1.3 }] });
    this._geo.pr = { ...g, html: (t) => `<b>${pDay(times[t])} ${pHH(times[t])}${q ? "–" + pHH(new Date(times[t].getTime() + 900e3)) : ""}</b><div class="r"><span>All-in</span><b class="num">${pF(tot(t))}</b></div>
      <div class="r"><span>Energy${isFc(t) ? " · forecast" : ""}</span><span class="num">${pF(energy[t])}</span></div><div class="r"><span>Grid (${pE((d.plan.grid_period_72h || [])[hr(t)] || "")})</span><span class="num">${pF(grid[t])}</span></div>
      <div class="r"><span>Spot incl. VAT${(d.plan.spot_forecast_72h || [])[hr(t)] ? " · forecast" : ""}</span><span class="num">${pF(spot(t))}</span></div>` };
    // 2.19.0: which hours are forecast, and how good the forecast has been
    const fc = d.plan.spot_forecast_72h || [], fi = fc.findIndex((x) => x);
    const acc = d.plan.forecast_accuracy || {};
    const fcTxt = fi >= 0 ? ` · forecast from ${pDay(new Date(new Date(d.plan.start).getTime() + fi * 3600e3))} ${pHH(new Date(new Date(d.plan.start).getTime() + fi * 3600e3))}` : "";
    const accTxt = acc.days ? ` (average error ${pF(acc.mae_nok * (1 + ((d.price_lists || {}).vat_percent ?? 25) / 100) * 100, 1)} øre/kWh incl. VAT, last ${acc.days} days)` : (fi >= 0 ? " (accuracy shown after the first forecast day has passed)" : "");
    r.getElementById("prres").textContent = (q ? "15-minute prices (Nord Pool quarters)" : "hourly prices") + fcTxt + accTxt;
    r.getElementById("lg-pr").innerHTML = `<span class="lg static"><span class="sw" style="background:var(--pc-meas)"></span>Energy</span><span class="lg static"><span class="sw" style="background:var(--pc-grid)"></span>Grid + fees</span><span class="lg static"><span class="sw ln" style="border-color:var(--primary-text-color)"></span>Spot (shadow)</span>${times.some((_, t) => isFc(t)) ? `<span class="lg static"><span class="sw" style="background:var(--pc-fc)"></span>Forecast (energy / spot)</span>` : ""}`;
    // Norgespris volume
    r.getElementById("npm").textContent = np.active ? "price model: Norgespris" : "not active (price model is not Norgespris)";
    const used = this._pct(np.used_kwh, np.volume_kwh), proj = this._pct(np.projected_month_kwh, np.volume_kwh);
    r.getElementById("np").innerHTML = `<div class="big"><span${this._mi(te.norgespris_remaining)}>${pNok(np.remaining_kwh)} <small>kWh left</small></span></div>
      <div class="gauge"><i style="width:${used}%"></i><em style="left:${Math.min(100, proj)}%" title="projected end of month"></em></div>
      <div class="ticks"><span>0</span><span>${pNok((np.volume_kwh || 0) / 2)}</span><span>${pNok(np.volume_kwh)} kWh</span></div>
      <div class="kv"><span>Used this month</span><b>${pNok(np.used_kwh)} kWh (${pF(np.used_pct, 0)} %)</b>
        <span>Average per day</span><b>${pF(np.avg_per_day_kwh, 1)} kWh</b>
        <span>Projected this month</span><b>${pNok(np.projected_month_kwh)} kWh</b>
        <span>Volume runs out</span><b>${np.projected_reach_date ? pDay(new Date(np.projected_reach_date)) : "not this month"}</b></div>
      <div class="hint">Above the volume the energy is billed at spot price. The marker shows the projected month total.</div>`;
    this._renderTariff(d);
    this._renderShadow(d);
  }

  _renderTariff(d) {
    const r = this.shadowRoot, t = d.tariff, k = d.kpi, nowD = new Date(d.now), nowMin = nowD.getHours() * 60 + nowD.getMinutes();
    r.getElementById("tfn").textContent = `Price list in use: ${t.name} · from ${t.valid_from}${t.valid_to ? ` to ${t.valid_to}` : ""}`;
    const names = [...new Set(t.today.map((x) => x.period))];
    const pc = ["var(--pc-base)", "var(--pc-meas)", "var(--pc-grid)", "var(--pc-link)", "var(--pc-base2)"];
    const colOf = (n) => pc[names.indexOf(n) % pc.length];
    const legend = names.map((n) => { const p = t.today.find((x) => x.period === n).price; return `<span><i class="sw" style="background:${colOf(n)}"></i> ${pE(n)} ${pF(p)}</span>`; }).join("");
    const stp = t.capacity_steps;
    const ai = stp.findIndex((s) => s.upper_kw > 0 && Math.abs(s.upper_kw - k.active_step_kw) < 1e-6);
    const shown = stp.slice(0, Math.max(6, ai + 2)).slice(0, 8);
    const maxP = Math.max(...shown.map((s) => s.monthly_nok), 1);
    r.getElementById("tf").innerHTML = `<div class="hint" style="margin-bottom:6px">Grid energy charge today incl. fees and VAT (NOK/kWh)</div>
      <div class="band">${t.today.map((x) => `<i title="${String(x.hour).padStart(2, "0")}:00 ${pE(x.period)} ${pF(x.price)}" style="background:${colOf(x.period)}"></i>`).join("")}<span class="now" style="left:${nowMin / 1440 * 100}%"></span></div>
      <div class="ticks"><span>00</span><span>06</span><span>12</span><span>18</span><span>24</span></div><div class="keys">${legend}</div>
      <div class="hint" style="margin-top:14px">Capacity steps (NOK/month incl. VAT) · active step highlighted</div>
      <div class="ladder">${shown.map((s, i) => `<div class="${i === ai ? "on" : ""}" style="height:${25 + (s.monthly_nok / maxP) * 75}%">${pNok(s.monthly_nok)}</div>`).join("")}</div>
      <div class="ll">${shown.map((s, i) => `<span>${s.upper_kw > 0 ? `${i ? shown[i - 1].upper_kw : 0}–${s.upper_kw}` : `>${i ? shown[i - 1].upper_kw : 0}`}</span>`).join("")}</div>`;
  }

  _renderShadow(d) {
    const r = this.shadowRoot, sh = d.shadow;
    if (!sh) {
      r.getElementById("sh").innerHTML = `<div class="hint">Shadow evaluation is off. Select <b>Shadow Comparison Model</b> under Settings → Prices → Energy price to enable it.</div>`;
      return;
    }
    if (sh.waiting) {
      r.getElementById("shm").textContent = "Shadow evaluation · starting";
      const nx = new Date(); nx.setHours(nx.getHours() + 1, 0, 0, 0);
      const r12 = sh.rolling_12_months;
      r.getElementById("sh").innerHTML = `<div class="hint">The comparison is on and counting from the current hour. The first result is shown when that hour ends (about ${pHH(nx)}).
        It starts again after it is switched on, reset, or once after an update that changes how it is counted.</div>
        ${r12 && r12.months ? `<div class="hint" style="margin-top:8px">Earlier months: ${r12.benefit_nok >= 0 ? "+" : ""}${pNok(r12.benefit_nok)} NOK for your current price model.</div>` : ""}`;
      return;
    }
    const rows = [["Actual · " + pE(d.price_model), sh.actual.total_nok, "var(--primary-color)"], ["Optimised for spot", sh.optimised_spot.total_nok, "var(--pc-c3)"], ["Same usage on spot", sh.passive_spot.total_nok, "var(--secondary-text-color)"]];
    const mx = Math.max(...rows.map((x) => x[1]), 1), b = sh.benefit_nok;
    r.getElementById("shm").textContent = `Shadow evaluation · ${sh.month}`;
    r.getElementById("sh").innerHTML = `<div class="big ${b >= 0 ? "pos" : "neg"}"><span${this._mi(d.tile_entities?.shadow_benefit)}>${b >= 0 ? "+" : ""}${pNok(b)} NOK</span></div>
      <div class="hint" style="margin-bottom:12px">${b >= 0 ? "Your current price model is cheaper this month" : "Spot with optimisation would have been cheaper this month"} · 12 months: ${sh.rolling_12_months.benefit_nok >= 0 ? "+" : ""}${pNok(sh.rolling_12_months.benefit_nok)} NOK</div>
      ${rows.map(([n, v, c]) => `<div class="sc"><div class="t"><span>${n}</span><b class="num">${pNok(v)} NOK</b></div><div class="bar" style="height:9px"><i style="width:${v / mx * 100}%;background:${c}"></i></div></div>`).join("")}
      <div class="hint">Optimiser gain on spot: ${pNok(sh.optimiser_gain_nok)} NOK · EV shortfall ${pF(sh.ev_shortfall_kwh, 1)} kWh · ${sh.hours} h counted (${sh.hours_estimated_spot} with estimated spot)</div>
      ${this._shadowBreakdown(sh)}`;
  }

  // 2.17.2: where the difference comes from – NOK incl. VAT per part and scenario
  _shadowBreakdown(sh) {
    const cols = [["Actual", sh.actual], ["Optimised", sh.optimised_spot], ["Same usage", sh.passive_spot]];
    const parts = [["kWh", "kwh", 1], ["Energy", "energy_nok"], ["Grid energy", "grid_energy_nok"], ["Capacity (same for all)", "capacity_nok"],
      ["Supplier fee", "supplier_fee_nok"], ["Extra fee (alternative)", "extra_fee_nok"], ["EV settled", "ev_settlement_nok"], ["Still owed (EV / heat)", "pending_nok"]];
    const cell = (o, k, kwh) => (o[k] === undefined || o[k] === null ? "–" : kwh ? pF(o[k], 1) : pNok(o[k]));
    return `<details class="tzm"><summary>Breakdown (NOK incl. VAT)</summary><div class="tblw"><table class="shb">
      <thead><tr><th></th>${cols.map(([n]) => `<th>${n}</th>`).join("")}</tr></thead><tbody>
      ${parts.filter(([, k]) => cols.some(([, o]) => Math.abs(Number(o[k] || 0)) > 0.005)).map(([label, k, kwh]) => `<tr><th>${label}</th>${cols.map(([, o]) => `<td class="num">${cell(o, k, kwh)}</td>`).join("")}</tr>`).join("")}
      <tr class="tot"><th>Total</th>${cols.map(([, o]) => `<td class="num">${pNok(o.total_nok)}</td>`).join("")}</tr></tbody></table></div>
      <div class="hint" style="margin-top:6px">The capacity charge is counted the same in all three: Power Controller keeps every hour inside the same capacity step whatever the price model.
        <i>Still owed</i> is energy the spot plan has postponed (e.g. charging later), valued at the last spot price.</div></details>`;
  }

  // ------------------------------------------------------------------ SETTINGS
  // 2.24.0: decision log – list the days on disk, download them as one .jsonl.gz
  async _logInfo() {
    if (this._logInfoTs && Date.now() - this._logInfoTs < 60e3) return;
    this._logInfoTs = Date.now();
    const el = this.shadowRoot.getElementById("dlinfo"); if (!el) return;
    try {
      const r = await this._hass.callWS({ type: "power_controller/decision_log" });
      const mb = (r.files || []).reduce((a, f) => a + f.bytes, 0) / 1e6;
      el.textContent = r.days > 0 ? `${(r.files || []).length} day(s) on disk · ${mb.toFixed(1)} MB` : "Off (Decision Log Days = 0)";
    } catch (e) { el.textContent = ""; }
  }

  async _downloadLog() {
    const days = this.shadowRoot.getElementById("dldays")?.value || "3";
    this._say("Preparing the decision log …");
    try {
      const res = await this._hass.fetchWithAuth(`/api/power_controller/decision_log?days=${encodeURIComponent(days)}`);
      if (!res.ok) throw new Error(`${res.status} ${await res.text()}`);
      const blob = await res.blob();
      const cd = res.headers.get("Content-Disposition") || "";
      const name = (/filename="([^"]+)"/.exec(cd) || [])[1] || "power_controller_log.jsonl.gz";
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob); a.download = name;
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 10e3);
      this._say(`Decision log downloaded (${(blob.size / 1e6).toFixed(1)} MB).`);
    } catch (e) { this._say(`Download failed: ${e?.message || e}`); }
  }

  _renderSettings(d) {
    const box = this.shadowRoot.getElementById("setg");
    if (!box) return;
    this._logInfo();
    const active = this.shadowRoot.activeElement;
    const typing = active && ["INPUT", "SELECT"].includes(active.tagName);
    if (!(typing && box.contains(active))) this._renderSettingFields(d, box);
    const sa = this.shadowRoot.getElementById("stepadv");
    if (sa) this._renderStepAdvice(d, sa);
    const pk = this.shadowRoot.getElementById("peaks");
    if (pk) this._renderPeaks(d, pk);
    const pb = this.shadowRoot.getElementById("prset");
    if (pb && !(typing && pb.contains(active))) this._renderSettingFields(d, pb, "price");
    const tb = this.shadowRoot.getElementById("tarset");
    if (tb && !(typing && tb.contains(active))) this._renderSettingFields(d, tb, "tar");
    const nl = this.shadowRoot.getElementById("nlog"), nt = d.notifications || {};
    const nr = this.shadowRoot.getElementById("nrec");
    if (nr && !(typing && nr.contains(active))) this._renderReceivers(nt, nr);
    if (nl) {
      this._renderOpenFaults(nt);
      nl.innerHTML = `<h2>Last messages</h2>` + ((nt.log || []).slice().reverse().map((m) => `<div class="nrow"><span class="chip c-${m.resolved ? "ok" : m.level === "error" ? "bad" : m.category === "decision" ? "info" : "warn"}">${m.icon ? `<ha-icon icon="${pE(m.icon)}" style="--mdc-icon-size:16px"></ha-icon> ` : ""}${pE(PCP_CAT[m.category] || m.level)}</span><b>${pE(m.title.replace("Power Controller: ", ""))}</b><span class="hint">${pE(m.message)}</span><small class="hint">${pDay(new Date(m.ts))} ${pHH(new Date(m.ts))}</small></div>`).join("")
          || `<div class="hint">No messages sent yet.</div>`);
      const nb = this.shadowRoot.getElementById("ntest");
      if (nb && !nb._b) { nb._b = true; nb.addEventListener("click", () => { this._call("power_controller", "test_notification", {}); this._say("Test notification sent"); }); }
    }
    const epl = this.shadowRoot.getElementById("eplb");
    if (epl && !(typing && epl.contains(active))) this._renderPriceLists(d, epl, "energy");
    const spl = this.shadowRoot.getElementById("splb");
    if (spl && !(typing && spl.contains(active))) this._renderPriceLists(d, spl, "supplier");
    const tfe = this.shadowRoot.getElementById("tfe");
    if (tfe && !(typing && (tfe.contains(active) || this.shadowRoot.getElementById("tfsel")?.contains(active)))) this._renderTariffEditor(d, tfe);
    const ap = this.shadowRoot.getElementById("apm");
    if (ap && !(typing && ap.contains(active))) this._renderAppliances(d, ap);
    const hw = this.shadowRoot.getElementById("hwm");
    if (hw && !(typing && hw.contains(active))) this._renderHotwater(d, hw);
    const tz = this.shadowRoot.getElementById("thz");
    if (tz && !(typing && tz.contains(active))) this._renderThermal(d, tz);
    const dr = this.shadowRoot.getElementById("doors");
    if (dr && !(typing && dr.contains(active))) this._renderDoors(d, dr);
  }

  /* 2.27.0: what is wrong right now. Acknowledge = no more messages for it until it has been gone once. */
  _renderOpenFaults(nt) {
    const box = this.shadowRoot.getElementById("nopen");
    if (!box) return;
    const open = nt.open || [], sig = JSON.stringify(open);
    if (sig === this._noSig) return;
    this._noSig = sig;
    box.innerHTML = open.map((m) => `<div class="nrow"><span class="chip c-${m.level === "error" ? "bad" : m.category === "decision" ? "info" : "warn"}">${m.icon ? `<ha-icon icon="${pE(m.icon)}" style="--mdc-icon-size:16px"></ha-icon> ` : ""}${pE(PCP_CAT[m.category] || m.level)}</span><b>${pE(m.title)}</b><span class="hint">${pE(m.message)}</span>
      <span class="nack">${m.acked_at ? `<span class="chip c-mut">Acknowledged ${pDay(new Date(m.acked_at))} ${pHH(new Date(m.acked_at))}</span><button type="button" class="btn" data-ack="unack" data-key="${pE(m.key)}">Undo</button>`
        : m.can_ack ? `<button type="button" class="btn" data-ack="ack" data-key="${pE(m.key)}">Acknowledge</button>` : ""}</span></div>`).join("")
      || `<div class="hint">Nothing is wrong right now.</div>`;
    box.querySelectorAll("[data-ack]").forEach((b) => b.addEventListener("click", async () => {
      try {
        const res = await this._hass.callWS({ type: "power_controller/notify", action: b.dataset.ack, key: b.dataset.key });
        this._data.notifications = { ...this._data.notifications, ...res };
        this._renderOpenFaults(res);
        this._say(b.dataset.ack === "ack" ? "Acknowledged. No new messages until the fault has been gone and comes back." : "Acknowledgement removed.");
      } catch (err) { this._say(`Not saved: ${err?.message || err}`); this._fetch(); }
    }));
  }

  // 2.15.0: notification receivers – any number of notify services, chosen here (none hard-coded)
  _renderReceivers(nt, box) {
    const recs = nt.receivers || [], avail = (nt.available || []).filter((x) => !recs.some((r) => r.service === x));
    const sig = JSON.stringify([recs, avail]);
    if (sig === this._nrSig) return;
    this._nrSig = sig;
    const ws = async (payload, done) => {
      try {
        const res = await this._hass.callWS({ type: "power_controller/notify", ...payload });
        this._data.notifications = { ...this._data.notifications, ...res }; this._nrSig = null;
        this._renderReceivers(this._data.notifications, box); if (done) this._say(done);
      } catch (err) { this._say(`Not saved: ${err?.message || err}`); }
    };
    box.innerHTML = `<div class="hd"><h2>Receivers</h2></div>
      ${recs.length ? recs.map((r) => `<div class="nrow rcv"><b>${pE(r.service.replace(/^notify\./, ""))}</b>
          <button type="button" class="tg" role="switch" data-eo="${pE(r.service)}" aria-checked="${!!r.errors_only}">Errors only<span class="k"></span></button>
          <button type="button" class="btn" data-rm="${pE(r.service)}">Remove</button></div>`).join("")
        : `<div class="hint">No receivers yet – nothing is sent. Add the phones (mobile app notify services) that should get Power Controller's messages.</div>`}
      <div class="tzb" style="margin-top:10px">${avail.length
        ? `<select id="nadd" aria-label="Notify service to add">${avail.map((x) => `<option value="${pE(x)}">${pE(x.replace(/^notify\./, ""))}</option>`).join("")}</select>
           <button type="button" class="btn pri" id="naddb">Add receiver</button>`
        : `<span class="hint">${recs.length ? "All notify services in Home Assistant are receivers." : "No notify services found in Home Assistant (install the companion app or another notify integration)."}</span>`}</div>
      <div class="hint" style="margin-top:6px"><i>Errors only</i>: this receiver gets errors, not early warnings or information. The test message goes to everyone.</div>`;
    box.querySelectorAll("[data-rm]").forEach((b) => b.addEventListener("click", () => ws({ action: "remove", service: b.dataset.rm }, "Receiver removed")));
    box.querySelectorAll("[data-eo]").forEach((b) => b.addEventListener("click", () => {
      const v = b.getAttribute("aria-checked") !== "true"; b.setAttribute("aria-checked", v);
      ws({ action: "errors_only", service: b.dataset.eo, value: v });
    }));
    box.querySelector("#naddb")?.addEventListener("click", () => ws({ action: "add", service: box.querySelector("#nadd").value }, "Receiver added"));
  }

  // 2.17.0: energy price lists (Norgespris / strømstøtte); 2.17.2: supplier agreements (mark-up, monthly fee)
  // – the same editor for both, each list valid from a date
  _renderPriceLists(d, box, kind) {
    const pl = kind === "supplier" ? d.supplier_lists : d.price_lists;
    if (!pl || !(pl.lists || []).length) { box.innerHTML = ""; return; }
    this._plst = this._plst || {};
    const S = this._plst[kind] = this._plst[kind] || {};
    if (!pl.lists.some((x) => x.id === S.id)) S.id = pl.active_id;
    const sig = JSON.stringify(pl) + S.id;
    if (sig === S.sig || S.dirty) return;
    S.sig = sig;
    const today = new Date().toISOString().slice(0, 10);
    const status = (x) => x.id === pl.active_id ? ["In use", "ok"] : x.valid_from > today ? ["Upcoming", "info"] : ["Past", "mut"];
    const v = pl.lists.find((x) => x.id === S.id);
    const vat = 1 + (pl.vat_percent || 0) / 100;
    const F = kind === "supplier" ? [
      ["supplier_markup_nok", "Mark-up", "NOK/kWh", 0.0001, 1, "Your electricity supplier's mark-up per kWh excl. VAT (påslag). Added to every hour in all price models – Norgespris, spot and spot with strømstøtte – on top of the grid cost."],
      ["supplier_monthly_fee_nok", "Monthly fee", "NOK/month", 0.01, 1, "The supplier's fixed fee per month excl. VAT (fastbeløp). Counted in the month's cost and in the Norgespris vs. spot comparison, not in the hourly prices the plan uses – it does not change with consumption."],
    ] : [
      ["norgespris_nok", "Norgespris", "NOK/kWh", 0.0001, 1, "The fixed Norgespris energy price excl. VAT."],
      ["norgespris_volume_kwh", "Norgespris volume", "kWh/month", 1, 1, "Monthly volume at Norgespris. Use above it is billed at spot price."],
      ["support_threshold_nok", "Strømstøtte threshold", "NOK/kWh", 0.0001, 1, "The state covers a share of the spot price above this level (excl. VAT)."],
      ["support_rate", "Strømstøtte share", "%", 1, 100, "The share of the spot price above the threshold that is covered."],
      ["support_volume_kwh", "Strømstøtte volume", "kWh/month", 1, 1, "Monthly volume that gets strømstøtte."],
    ];
    const used = kind === "supplier" ? F.map(([k]) => k)
      : ({ norgespris: ["norgespris_nok", "norgespris_volume_kwh"], spot_support: ["support_threshold_nok", "support_rate", "support_volume_kwh"] }[pl.price_model] || []);
    const fmt = (x, k, mul) => { const n = Number(x || 0) * mul; return k.endsWith("_nok") ? n.toFixed(4).replace(/0+$/, "").replace(/\.$/, "") : String(Math.round(n * 100) / 100); };
    const rowTxt = (x) => kind === "supplier"
      ? `mark-up ${pF((x.supplier_markup_nok || 0) * vat * 100, 1)} øre/kWh · fee ${pF((x.supplier_monthly_fee_nok || 0) * vat, 0)} kr/month, incl. VAT`
      : `Norgespris ${pF(x.norgespris_nok * vat, 2)} incl. VAT`;
    const what = kind === "supplier" ? "agreement" : "price list";
    box.innerHTML = `<div class="card"><div class="hd"><h2>${kind === "supplier" ? "Agreements" : "Lists"}</h2></div>
      <div class="tvl" role="list">${pl.lists.map((x) => { const [t, c] = status(x); return `<button type="button" class="tvr" role="listitem" data-plid="${pE(x.id)}" aria-pressed="${x.id === S.id}">
        <b>${pE(x.name)}</b><span class="hint">from ${pE(x.valid_from)} · ${rowTxt(x)}</span><span class="chip c-${c}">${t}</span></button>`; }).join("")}</div>
      <details class="tzm"><summary>New ${what}</summary>
        <div class="hint" style="margin:6px 0">${kind === "supplier" ? "A copy of the agreement in effect on the date you choose, starting that day – e.g. a new agreement or changed prices from your supplier." : "A copy of the list in effect on the date you choose, starting that day – e.g. the new Norgespris and strømstøtte values from 1 January."}</div>
        <label class="sf"><span>Name</span><span class="sc2"><input type="text" data-new="name" maxlength="60" placeholder="${kind === "supplier" ? "e.g. Spot agreement 2027" : "e.g. Prices 2027"}"></span></label>
        <label class="sf"><span>Valid from</span><span class="sc2"><input type="date" data-new="date" value="${kind === "supplier" ? today : `${new Date().getFullYear() + 1}-01-01`}"></span></label>
        <div class="tzb"><button type="button" class="btn pri" data-pla="create">Create</button><span class="hint" role="status" data-msg="new"></span></div></details></div>
      <div class="card"><div class="hd"><label class="tpn"><span class="sr">Name</span><input type="text" data-pv="name" value="${pE(v.name)}" maxlength="60" aria-label="Name"></label>
        <span class="chip c-${status(v)[1]}">${status(v)[0]}</span></div>
        <label class="sf"><span>Valid from${this._help(`The first day this ${what} applies. It applies until the day before the next one starts.`)}</span><span class="sc2"><input type="date" data-pv="valid_from" value="${pE(v.valid_from)}"></span></label>
        ${F.map(([k, label, unit, step, mul, help]) => `<label class="sf"><span>${label}${used.includes(k) ? "" : ' <span class="hint">(not your price model)</span>'}${this._help(help)}</span><span class="sc2"><input type="number" data-pv="${k}" data-mul="${mul}" min="${k === "supplier_markup_nok" ? -1 : 0}" step="${step}" value="${fmt(v[k], k, mul)}" inputmode="decimal"><span class="u">${unit}</span></span></label>`).join("")}
        <div class="tzb"><button type="button" class="btn pri" data-pla="save">Save</button><button type="button" class="btn" data-pla="undo">Undo changes</button>
          ${pl.lists.length > 1 && v.id !== pl.active_id ? `<button type="button" class="btn" data-pla="delete">Delete</button>` : ""}<span class="hint" role="status" data-msg="save"></span></div></div>`;
    const rerender = () => { S.dirty = false; S.sig = null; this._renderPriceLists(this._data, box, kind); };
    const act = async (payload, msg, done) => {
      if (msg) msg.textContent = "Saving…";
      try {
        const res = await this._hass.callWS({ type: "power_controller/price_list", kind, ...payload });
        if (kind === "supplier") this._data.supplier_lists = res; else this._data.price_lists = res;
        if (res.new_id) S.id = res.new_id;
        if (payload.action === "delete") S.id = res.active_id;
        if (done) this._say(done);
        rerender();
      } catch (err) { if (msg) msg.textContent = `Not saved: ${err?.message || err}`; }
    };
    const q = (sel) => box.querySelector(sel);
    box.querySelectorAll("[data-plid]").forEach((b) => b.addEventListener("click", () => { S.id = b.dataset.plid; rerender(); }));
    box.querySelectorAll("[data-pv]").forEach((i) => i.addEventListener("input", () => { S.dirty = true; }));
    q('[data-pla="undo"]').addEventListener("click", rerender);
    q('[data-pla="save"]').addEventListener("click", () => {
      const data = {};
      box.querySelectorAll("[data-pv]").forEach((i) => {
        const k = i.dataset.pv;
        data[k] = i.type === "number" ? Number(i.value) / Number(i.dataset.mul || 1) : i.value;
      });
      act({ action: "save", list_id: v.id, data }, q('[data-msg="save"]'), `${kind === "supplier" ? "Agreement" : "Price list"} saved. Replanning.`);
    });
    q('[data-pla="delete"]')?.addEventListener("click", (e) => {
      if (e.currentTarget.dataset.sure !== "1") { e.currentTarget.dataset.sure = "1"; e.currentTarget.textContent = "Delete – sure?"; return; }
      act({ action: "delete", list_id: v.id }, q('[data-msg="save"]'), `${kind === "supplier" ? "Agreement" : "Price list"} deleted`);
    });
    q('[data-pla="create"]').addEventListener("click", () => {
      const d_ = q('[data-new="date"]').value, n = q('[data-new="name"]').value.trim();
      if (!d_) { q('[data-msg="new"]').textContent = "Choose a date"; return; }
      act({ action: "add", valid_from: d_, ...(n ? { name: n } : {}) }, q('[data-msg="new"]'), `${kind === "supplier" ? "Agreement" : "Price list"} created`);
    });
  }

  // ------------------------------------------------------------------ REPORTS (2.20.0)
  async _renderReports(force = false) {
    const r = this.shadowRoot, per = this._rpPer || "day";
    const pb = r.getElementById("rpper");
    if (pb && !pb._b) {
      pb._b = true;
      pb.querySelectorAll("[data-per]").forEach((b) => b.addEventListener("click", () => {
        this._rpPer = b.dataset.per; this._rpSel = null;
        pb.querySelectorAll("[data-per]").forEach((x) => x.setAttribute("aria-pressed", x === b ? "true" : "false"));
        this._renderReports(true);
      }));
    }
    const stale = !this._rp || this._rp.period !== per || Date.now() - this._rpAt > 300e3;
    if ((force || stale) && !this._rpBusy) {
      this._rpBusy = true;
      try {
        const res = await this._hass.callWS({ type: "power_controller/report", period: per });
        this._rp = { period: per, ...res }; this._rpAt = Date.now();
      } catch (err) { r.getElementById("rpchart").innerHTML = `<div class="hint">Could not load the report: ${pE(err?.message || err)}</div>`; }
      this._rpBusy = false;
    }
    if (this._rp) { this._drawReport(); this._drawBenchmark(); }
  }

  _drawReport() {
    const r = this.shadowRoot, rep = this._rp.report, bks = rep.buckets || [];
    const COL = { "Heating": "var(--pc-c1)", "Hot water": "var(--pc-c4)", "EV charging": "var(--pc-c0)", "Appliances": "var(--pc-c3)", "Switches": "var(--pc-c6)", "Frost protection": "var(--pc-c7)", "Other (not configured)": "var(--pc-base)" };
    const cats = (rep.categories || []).filter((c) => bks.some((b) => (b.categories[c] || 0) > 0));
    if (this._rpSel === null || this._rpSel === undefined || this._rpSel >= bks.length) this._rpSel = bks.length - 1;
    const sel = bks[this._rpSel];
    // stacked bars (kWh); backfilled days are grey (total only)
    const W = 720, H = 200, L = 44, B = 34, iw = W - L - 8, n = Math.max(1, bks.length), bw = iw / n;
    const mx = Math.max(1, ...bks.map((b) => b.kwh));
    const yOf = (v) => H - B - (v / mx) * (H - B - 10);
    let o = `<line x1="${L}" x2="${W - 8}" y1="${H - B}" y2="${H - B}" class="ax"/><text x="${L - 6}" y="${yOf(mx) + 4}" class="tl" text-anchor="end">${pF(mx, 0)}</text><text x="${L - 6}" y="${H - B + 4}" class="tl" text-anchor="end">0</text><text x="12" y="${H / 2}" class="tl" transform="rotate(-90 12 ${H / 2})" text-anchor="middle">kWh</text>`;
    bks.forEach((b, i) => {
      const x = L + i * bw + bw * 0.12, w = bw * 0.76;
      let y0 = H - B;
      const parts = b.days && Object.keys(b.categories).length ? cats.map((c) => [c, b.categories[c] || 0]) : [["Meter total", b.kwh]];
      parts.forEach(([c, v]) => { if (v <= 0) return; const h = (v / mx) * (H - B - 10); y0 -= h; o += `<rect x="${x}" y="${y0}" width="${w}" height="${h}" fill="${COL[c] || "var(--pc-base2)"}" opacity="${i === this._rpSel ? 1 : 0.75}"><title>${pE(b.label)} · ${pE(c)} ${pF(v, 1)} kWh</title></rect>`; });
      if (b.kwh <= 0) o += `<rect x="${x}" y="${H - B - 1}" width="${w}" height="1" fill="var(--divider-color)"/>`;
      o += `<rect x="${L + i * bw}" y="0" width="${bw}" height="${H - B}" fill="transparent" data-bk="${i}" style="cursor:pointer"><title>${pE(b.label)}: ${pF(b.kwh, 1)} kWh${b.nok_complete && b.days ? ` · ${pNok(b.nok)} NOK` : ""}</title></rect>`;
      if (i === this._rpSel) o += `<rect x="${L + i * bw + 1}" y="1" width="${bw - 2}" height="${H - B - 1}" fill="none" stroke="var(--primary-color)" stroke-width="1.2" rx="3"/>`;
      const every = Math.ceil(n / 8);
      if (i % every === 0 || i === n - 1) o += `<text x="${L + i * bw + bw / 2}" y="${H - B + 16}" class="tl" text-anchor="middle">${pE(b.label.replace(/^Week /, "W").replace(/ \d{4}$/, rep.period === "week" ? "" : "$&"))}</text>`;
    });
    r.getElementById("rpchart").innerHTML = `<svg viewBox="0 0 ${W} ${H}" class="rpsvg" role="img" aria-label="Consumption per ${rep.period}">${o}</svg>`;
    r.getElementById("rpchart").querySelectorAll("[data-bk]").forEach((el) => el.addEventListener("click", () => { this._rpSel = Number(el.dataset.bk); this._drawReport(); }));
    r.getElementById("rplg").innerHTML = cats.map((c) => `<span class="lg static"><span class="sw" style="background:${COL[c] || "var(--pc-base2)"}"></span>${pE(c)}</span>`).join("")
      + (bks.some((b) => b.backfilled_days) ? `<span class="lg static"><span class="sw" style="background:var(--pc-base2)"></span>Meter total (before the report started)</span>` : "");
    r.getElementById("rpt").textContent = `Consumption per ${rep.period}`;
    r.getElementById("rpsel").textContent = sel ? sel.label : "";
    if (!sel) return;
    const other = sel.categories["Other (not configured)"] || 0;
    const tiles = [["Used", `${pF(sel.kwh, 1)}`, "kWh", sel.days ? `${sel.days} day${sel.days === 1 ? "" : "s"}` : "no data"],
      ["Cost", sel.days && sel.nok_complete ? pNok(sel.nok) : "–", sel.days && sel.nok_complete ? "NOK" : "", "energy + grid energy incl. VAT"],
      ["Highest hour", sel.peak ? pF(sel.peak, 2) : "–", sel.peak ? "kWh" : "", "the period's top hour"],
      ["Not configured", sel.kwh ? `${pF(100 * other / sel.kwh, 0)}` : "–", sel.kwh ? "%" : "", "lights, cooking, fridge …"]];
    r.getElementById("rptiles").innerHTML = this._kpiHtml(tiles.map(([t, v, u, h]) => [t, v, u ? ` ${u}` : "", pE(h)]));
    const devs = Object.entries(sel.devices).map(([eid, [kwh, nok]]) => ({ name: rep.devices[eid]?.name || eid, cat: rep.devices[eid]?.category || "", kwh, nok }))
      .sort((a, b) => b.kwh - a.kwh);
    if (other > 0) devs.push({ name: "Other (not configured)", cat: "", kwh: other, nok: null });
    r.getElementById("rpdev").innerHTML = devs.length ? `<table class="shb"><thead><tr><th>Device</th><th>Category</th><th>kWh</th><th>NOK</th><th>Share</th></tr></thead><tbody>
      ${devs.map((x) => `<tr><th>${pE(x.name)}</th><td style="text-align:left">${pE(x.cat)}</td><td class="num">${pF(x.kwh, 1)}</td><td class="num">${x.nok === null ? "–" : pNok(x.nok)}</td><td class="num">${sel.kwh ? pF(100 * x.kwh / sel.kwh, 0) : "–"} %</td></tr>`).join("")}
      </tbody></table>${sel.backfilled_days ? `<div class="hint" style="margin-top:6px">${sel.backfilled_days} day${sel.backfilled_days === 1 ? "" : "s"} in this period from before the report started: the meter's total only.</div>` : ""}`
      : `<div class="hint">${sel.backfilled_days ? "Only the meter's total is known for this period (before the report started)." : "No consumption recorded in this period yet."}</div>`;
  }

  _drawBenchmark() {
    const box = this.shadowRoot.getElementById("rpbm"), b = this._rp.benchmark || {};
    const src = (b.sources || []).map((x) => `<li><b>${pE(x.topic)}:</b> ${pE(x.finding)} <span class="hint">– ${pE(x.source)}${x.url ? ` · <a href="${pE(x.url)}" target="_blank" rel="noopener">link</a>` : ""}</span></li>`).join("");
    const lit = `<details class="tzm"><summary>What studies found (context, not targets)</summary><ul class="srcl">${src}</ul>
      <div class="hint">Not directly comparable: other countries, tariffs, devices and years. Your own figures above are what counts for your house.</div></details>`;
    if (b.waiting) { box.innerHTML = `<div class="hint">The benchmark starts counting with the next full hour after the update.</div>${lit}`; return; }
    const sgn = (v) => (v > 0 ? "+" : "");
    const tiles = [
      ["Saved this month", `${sgn(b.saving_nok)}${pNok(b.saving_nok)}`, "NOK", b.saving_pct !== null && b.saving_pct !== undefined ? `${sgn(b.saving_pct)}${pF(b.saving_pct, 1)} % of the reference` : ""],
      ["From cheaper hours", `${sgn(b.energy_saving_nok)}${pNok(b.energy_saving_nok)}`, "NOK", "energy + grid energy"],
      ["From lower peaks", `${sgn(b.capacity_saving_nok)}${pNok(b.capacity_saving_nok)}`, "NOK", `top-3 ${pF(b.peak_actual_kw, 2)} vs. ${pF(b.peak_reference_kw, 2)} kWh/h`],
      ["Energy used extra", `${sgn(b.extra_kwh)}${pF(b.extra_kwh, 1)}`, "kWh", "pre-heating losses (– = less)"],
      ["Moved in time", pF(b.shifted_kwh, 0), "kWh", b.nok_per_shifted_kwh !== null && b.nok_per_shifted_kwh !== undefined ? `${pF(b.nok_per_shifted_kwh * 100, 1)} øre saved per kWh moved` : ""],
    ];
    const hist = Object.entries(b.history || {});
    box.innerHTML = `<div class="kpis">${this._kpiHtml(tiles.map(([t, v, u, h]) => [t, v, ` ${u}`, pE(h)]))}</div>
      <div class="hint" style="margin:6px 0">${pE(b.month)} · ${b.hours} h counted · actual ${pNok(b.actual_nok)} NOK, reference ${pNok(b.reference_nok)} NOK (incl. capacity charge and supplier fee).</div>
      ${hist.length ? `<div class="hint">Earlier months: ${hist.map(([m, v]) => `${pE(m)} ${sgn(v)}${pNok(v)} NOK`).join(" · ")}</div>` : ""}${lit}`;
  }

  // 2.19.0: is the next capacity step worth it?
  /* 2.23.0: the month's daily peaks (top-3) – correct a day, e.g. with the grid operator's value after
     a meter outage. Kept apart from the measurement; the statistics rebuild does not overwrite it. */
  _renderPeaks(d, box) {
    const p = d.daily_peaks || { days: [] };
    const sig = JSON.stringify(p);
    const active = this.shadowRoot.activeElement;
    if (sig === this._pkSig || (active && box.contains(active) && active.tagName === "INPUT")) return;
    this._pkSig = sig;
    const today = (d.now || new Date().toISOString()).slice(0, 10);
    const rows = p.days.slice().reverse().map((x) => {
      const done = x.day < today;
      const corr = x.override_kwh !== null && x.override_kwh !== undefined;
      return `<div class="pkr${x.top3 ? " top" : ""}"><span>${pDay(new Date(`${x.day}T12:00:00`))}${x.top3 ? ` <span class="chip c-warn">top 3</span>` : ""}</span>
        <span class="hint">${x.measured_kwh === null ? "no measurement" : `measured ${pF(x.measured_kwh, 2)}`}</span>
        ${done ? `<label><span class="sr">Peak ${pE(x.day)} kWh</span><input type="number" min="0" step="0.01" inputmode="decimal" data-day="${pE(x.day)}" value="${pF(x.kwh, 2)}" aria-label="Peak ${pE(x.day)} kWh"></label>
          <button type="button" class="btn" data-pks="${pE(x.day)}">Save</button>
          ${corr ? `<button type="button" class="btn" data-pkc="${pE(x.day)}" title="Back to the measured value">Measured</button>` : ""}`
        : `<b class="num">${pF(x.kwh, 2)}</b><span class="hint">today – not finished</span>`}
        ${corr ? `<span class="chip c-info">corrected</span>` : ""}</div>`;
    }).join("");
    box.innerHTML = `<div class="hd"><div><h2>Daily peaks this month</h2><div class="hint">The highest hour of each day (kWh). The capacity step is the
        average of the three highest days. If the meter missed hours, enter the grid operator's value for that day – it is kept
        (the hourly rebuild from the meter does not change it) until the month ends.</div></div>
        <span class="chip c-info">top-3 ${pF(p.top3_mean_kw, 2)} kWh/h</span></div>
      ${(p.hour_checks || []).length ? `<div class="hint">High hours after a meter outage. They count only when you have confirmed them.</div>
      <div class="pks" id="pkhc">${p.hour_checks.map((x) => this._hourCheckRow(x)).join("")}</div>` : ""}
      <div class="pks">${rows || `<div class="hint">No hours recorded this month yet.</div>`}</div>
      <div class="hint" role="status" id="pkmsg"></div>`;
    const hc = box.querySelector("#pkhc");
    if (hc) this._bindHourChecks(hc, box.querySelector("#pkmsg"));
    const ws = async (payload, done) => {
      try {
        const res = await this._hass.callWS({ type: "power_controller/peaks", ...payload });
        this._data.daily_peaks = res; this._pkSig = null; this._renderPeaks(this._data, box); this._say(done);
        box.querySelector("#pkmsg").textContent = `${done} Top-3 now ${pF(res.top3_mean_kw, 2)} kWh/h.`;
      } catch (err) { box.querySelector("#pkmsg").textContent = `Not saved: ${err?.message || err}`; }
    };
    box.querySelectorAll("[data-pks]").forEach((b) => b.addEventListener("click", () => {
      const day = b.dataset.pks, inp = box.querySelector(`input[data-day="${day}"]`);
      const v = pN(String(inp?.value ?? "").replace(",", "."));
      if (v === null || v < 0) { box.querySelector("#pkmsg").textContent = "Enter the peak in kWh."; return; }
      ws({ action: "set", day, kwh: v }, `Peak ${day} set to ${pF(v, 2)} kWh.`);
    }));
    box.querySelectorAll("[data-pkc]").forEach((b) => b.addEventListener("click", () =>
      ws({ action: "clear", day: b.dataset.pkc }, `Peak ${b.dataset.pkc} back to the measured value.`)));
  }

  _renderStepAdvice(d, box) {
    const a = d.step_advice;
    const sig = JSON.stringify(a);
    if (sig === this._saSig) return;
    this._saSig = sig;
    const V = {
      worth_it: ["Worth it", "warn", "The saving for the rest of the month is larger than the step's extra cost."],
      comfort: ["Better comfort, costs more", "info", "It does not pay, but with the higher step the EV and/or rooms get what they need."],
      not_worth: ["Not worth it", "ok", "The step in use is the cheapest choice."],
      not_limiting: ["Not holding anything back", "ok", "The plans are the same with both steps – the step in use is enough."],
      no_next_step: ["Highest step", "mut", "There is no higher step in the grid tariff."],
      pending: ["Approval needed", "warn", "The month's peaks already point to a higher step – see the banner to accept or keep."],
    };
    const [label, cls, why] = a ? (V[a.verdict] || [a.verdict, "mut", ""]) : ["Not checked yet", "mut", "Checked once a day from 14:00, when tomorrow's prices are known."];
    const n = (x, dec = 0) => (x === undefined || x === null ? "–" : pF(x, dec));
    const rows = a && a.next_kw ? `<div class="kv">
        <span>Step in use → next</span><b>${n(a.current_kw)} kW → ${n(a.next_kw)} kW</b>
        ${a.extra_cost_nok !== undefined ? `<span>Extra capacity charge this month</span><b>${n(a.extra_cost_nok)} NOK</b>
        <span>Saving with the next step</span><b>${n(a.saving_avg_day_nok)} NOK/day (average of ${a.days_averaged} day${a.days_averaged === 1 ? "" : "s"})</b>
        <span>Saving rest of month (${n(a.days_left, 1)} days)</span><b>${n(a.saving_rest_of_month_nok)} NOK</b>
        <span>EV missing (now → next step)</span><b>${n(a.ev_missing_kwh?.[0], 1)} → ${n(a.ev_missing_kwh?.[1], 1)} kWh</b>
        <span>Rooms too cold (now → next step)</span><b>${n(a.room_too_cold_ch?.[0], 1)} → ${n(a.room_too_cold_ch?.[1], 1)} °C·h</b>` : ""}</div>` : "";
    const canAccept = a && ["worth_it", "comfort"].includes(a.verdict) && !a.accepted_kw;
    box.innerHTML = `<div class="hd"><div><h2>Is a higher step worth it?</h2><div class="hint">Once a day the plan is also made with the next capacity step. The capacity charge is for the whole month,
        so a higher step costs the full difference; the saving only counts for the days left. Energy an EV would miss is valued at the average price.</div></div>
        <span class="chip c-${cls}">${pE(label)}</span></div>
      <div class="hint" style="margin:4px 0">${pE(why)}${a?.ts ? ` Checked ${pDay(new Date(a.ts))} ${pHH(new Date(a.ts))}.` : ""}${a?.accepted_kw ? ` <b>${pF(a.accepted_kw, 0)} kW accepted for this month.</b>` : ""}</div>
      ${rows}
      <div class="tzb"><button type="button" class="btn" id="sachk">Check now</button>
        ${canAccept ? `<button type="button" class="btn pri" id="saacc">Accept ${pF(a.next_kw, 0)} kW for this month</button>` : ""}<span class="hint" role="status" id="samsg"></span></div>`;
    const ws = async (payload, busy, done) => {
      box.querySelector("#samsg").textContent = busy;
      try {
        const res = await this._hass.callWS({ type: "power_controller/step_advice", ...payload });
        this._data.step_advice = res; this._saSig = null; this._renderStepAdvice(this._data, box); this._say(done);
      } catch (err) { box.querySelector("#samsg").textContent = `Not done: ${err?.message || err}`; }
    };
    box.querySelector("#sachk").addEventListener("click", () => ws({ action: "check" }, "Planning with the next step…", "Step advice updated"));
    box.querySelector("#saacc")?.addEventListener("click", (e) => {
      if (e.currentTarget.dataset.sure !== "1") { e.currentTarget.dataset.sure = "1"; e.currentTarget.textContent = `Accept ${pF(a.next_kw, 0)} kW – sure?`; return; }
      ws({ action: "accept", step_kw: a.next_kw }, "Accepting…", "Higher step accepted for this month. Replanning.");
    });
  }

  // 2.15.2: presence input_text -> Mode / Occupancy
  // 2.25.0: stays from the booking calendar (only with a calendar in the hub settings)
  _bookingText(b) {
    if (!b) return "";
    const day = (x) => new Date(x).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });
    const when = (a, z) => `${day(a)} ${pHH(new Date(a))} – ${day(a) === day(z) ? "" : `${day(z)} `}${pHH(new Date(z))}`;
    return when(b.start, b.end) + (b.gaps?.length ? ` · ${b.stays.length} stays, eco between` : "");
  }

  _renderBooking(d) {
    const el = this.shadowRoot.getElementById("prsbook");
    if (!el) return;
    const b = d.booking;
    el.hidden = !b;
    if (!b) return;
    const sig = JSON.stringify(b);
    if (sig === this._bookSig) return;
    this._bookSig = sig;
    const now = { stay: "A stay is in progress – Mode Home", gap: "Between two stays – kept at eco", empty: "No stay now – Mode Away" }[b.now] || "";
    el.innerHTML = `<div class="hd"><h2>Booking calendar</h2><span class="chip ${b.override ? "c-warn" : "c-info"}">${b.override ? "Changed by hand" : "Follows the calendar"}</span></div>
      <div class="kv"><span>Calendar</span><b>${pE(this._hass?.states?.[b.entity]?.attributes?.friendly_name || b.entity)}</b>
        <span>Now</span><b>${b.error ? pE(b.error) : !b.read ? "Not read yet" : pE(now)}</b>
        ${b.next ? `<span>Next arrival</span><b>${pE(this._bookingText(b.next))}</b>` : ""}</div>
      ${(b.blocks || []).length ? `<div class="hint" style="margin-top:8px">Coming stays (72 h are planned):</div>
        <ul class="blist">${b.blocks.map((x) => `<li>${pE(this._bookingText(x))}${(x.stays || []).map((s) => s.title).filter(Boolean).length ? ` <small>${pE(x.stays.map((s) => s.title).filter(Boolean).join(", "))}</small>` : ""}</li>`).join("")}</ul>` : `<div class="hint">No stays in the calendar for the next days.</div>`}
      <div class="hint">Each event is a stay: the house is warm (comfort, by the house schedule) at its start and goes to Away at its end. A gap shorter than the hub setting is kept at eco. ${b.override ? "Mode was changed by hand – that lasts until the next arrival or departure." : "Changing Mode by hand lasts until the next arrival or departure."}</div>
      ${b.override ? `<div class="brrow"><button type="button" class="btn sm brel" data-brel>Follow the calendar again</button></div>` : ""}`;
  }

  _renderPresence(d) {
    const r = this.shadowRoot, st = r.getElementById("prsst"), mp = r.getElementById("prsmap");
    this._renderBooking(d);
    if (!st || !mp) return;
    const p = d.presence || {};
    const active = r.activeElement;
    const ws = async (payload, done) => {
      try {
        const res = await this._hass.callWS({ type: "power_controller/presence", ...payload });
        this._data.presence = res; this._prsSig = null; this._prsMapSig = null;
        this._renderPresence(this._data); if (done) this._say(done);
      } catch (err) { this._say(`Not saved: ${err?.message || err}`); }
    };
    const occL = Object.fromEntries((p.options?.occupancy || []).map(([k, l]) => [k, l]));
    const ent = p.entity ? this._hass?.states?.[p.entity] : null;
    const sig = JSON.stringify([p.entity, p.value, p.source, p.scheduled, p.matches, p.current, p.last]);
    if (sig !== this._prsSig) {
      this._prsSig = sig;
      const val = p.value === null || p.value === undefined ? "–" : (p.value === "" ? "(empty)" : p.value);
      const m = p.matches || {}, matchTxt = [m.mode ? `Mode ${m.mode}` : "", m.occupancy ? `Occupancy ${occL[m.occupancy] || m.occupancy}` : ""].filter(Boolean).join(" · ");
      const last = p.last;
      // 2.25.0: where Occupancy comes from – by hand, the presence input, or the house schedule
      const src = p.source || (p.auto ? "input" : "manual");
      const srcs = [["manual", "Manual"], ["input", "Presence input"], ["schedule", "Follow the schedule"]];
      const srcHint = {
        manual: "Mode and Occupancy change only when you (or an automation) change the selects.",
        input: p.entity ? "A new text from the presence input that matches below sets Mode and/or Occupancy at once (the current text was applied when you chose this). You can still change the selects by hand; the next change of the text wins."
          : "Choose your input_text under Configure → Sensors and general settings → <i>Presence state from your presence automation</i>. Until then nothing changes automatically.",
        schedule: "For a house without a presence input: at every change in the house schedule, Occupancy takes the schedule's state (Sleeping, Home and awake, Away). A change by hand lasts until the next change in the schedule. Mode is not changed (use the booking calendar or set it by hand)." }[src];
      st.innerHTML = `<div class="hd"><h2>Automatic change</h2></div>
        <div class="seg" role="group" aria-label="Automatic change">${srcs.map(([k, l]) => `<button type="button" data-src="${k}" aria-pressed="${k === src}">${l}</button>`).join("")}</div>
        <div class="hint" style="margin-top:8px">${srcHint}</div>
        ${src === "schedule" ? `<div class="kv"><span>Schedule says now</span><b>${pE(occL[p.scheduled === "home_office" ? "home_awake" : p.scheduled] || p.scheduled || "–")}</b>
          <span>Power Controller now</span><b>Mode ${pE(p.current?.mode || "–")} · ${pE(occL[p.current?.occupancy] || "Occupancy not set")}</b></div>` : ""}
        ${p.entity ? `<div class="hd" style="margin-top:14px"><h2>${pE(ent?.attributes?.friendly_name || p.entity)}</h2></div>
        <div class="kv"><span>Entity</span><b>${pE(p.entity)}</b>
          <span>Text now</span><b>${pE(val)}</b>
          <span>Means</span><b>${pE(matchTxt || "nothing (no match below)")}</b>
          <span>Power Controller now</span><b>Mode ${pE(p.current?.mode || "–")} · ${pE(occL[p.current?.occupancy] || "Occupancy not set")}</b>
          ${last ? `<span>Last change from presence</span><b>${pHH(new Date(last.ts))} “${pE(last.value)}” → ${Object.keys(last.changed || {}).length ? pE(Object.entries(last.changed).map(([k, v]) => k === "mode" ? `Mode ${v}` : `Occupancy ${occL[v] || v}`).join(" · ")) : "already set"}</b>` : ""}</div>`
        : src === "input" ? `<a class="btn" href="/config/integrations/integration/power_controller">Open integration settings</a>` : ""}`;
      st.querySelectorAll("[data-src]").forEach((b) => b.addEventListener("click", () => {
        const v = b.dataset.src;
        if (v === src) return;
        ws({ action: "source", value: v }, { manual: "Automatic change off", input: "Following the presence input", schedule: "Occupancy follows the schedule" }[v]);
      }));
    }
    if (active && mp.contains(active) && active.tagName === "INPUT") return;   // typing: keep the field
    const msig = JSON.stringify([p.map, p.seen, p.options]);
    if (msig === this._prsMapSig) return;
    this._prsMapSig = msig;
    const titles = { mode: ["Mode", "Home, Away or Arriving. Away lowers heating to the out-of-town temperature; Arriving heats up for the arrival time."],
      occupancy: ["Occupancy", "The situation right now: home and awake, sleeping or away. Later hours follow the house schedule."] };
    const seen = p.seen || [];
    mp.innerHTML = ["mode", "occupancy"].map((sel) => `<div class="card"><div class="hd"><div><h2>${titles[sel][0]}</h2><div class="hint">${titles[sel][1]}</div></div></div>
      ${(p.options?.[sel] || []).map(([opt, label]) => {
        const list = p.map?.[sel]?.[opt] || [];
        return `<div class="prow"><b>${pE(label)}</b><div class="pchips">${list.map((x, i) => `<span class="chip c-info pchip">${pE(x)}<button type="button" aria-label="Remove ${pE(x)}" data-del="${sel}|${pE(opt)}|${i}">×</button></span>`).join("") || `<span class="hint">no texts</span>`}</div>
          <div class="tzb sf"><input type="text" maxlength="255" list="prs-seen" placeholder="Add text…" aria-label="Text that means ${pE(label)}" data-add="${sel}|${pE(opt)}"><button type="button" class="btn" data-addb="${sel}|${pE(opt)}">Add</button></div></div>`;
      }).join("")}</div>`).join("")
      + `<datalist id="prs-seen">${seen.map((x) => `<option value="${pE(x)}"></option>`).join("")}</datalist>`
      + (seen.length ? `<div class="card"><div class="hd"><h2>Texts seen recently</h2></div><div class="pchips">${seen.map((x) => `<span class="chip c-mut">${pE(x)}</span>`).join("")}</div>
          <div class="hint" style="margin-top:6px">The last values the presence entity had. They are offered when you type in the fields above.</div></div>` : "");
    const save = (sel, opt, list, done) => ws({ action: "set_states", selector: sel, option: opt, states: list }, done);
    mp.querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", () => {
      const [sel, opt, i] = b.dataset.del.split("|");
      const list = (p.map?.[sel]?.[opt] || []).filter((_, k) => k !== Number(i));
      save(sel, opt, list, "Text removed");
    }));
    const add = (key) => {
      const [sel, opt] = key.split("|");
      const inp = mp.querySelector(`[data-add="${CSS.escape(key)}"]`), v = (inp?.value || "").trim();
      if (!v) return;
      inp.value = ""; inp.blur();
      const other = Object.entries(p.map?.[sel] || {}).find(([o, l]) => o !== opt && l.some((x) => x.trim().toLowerCase() === v.toLowerCase()));
      save(sel, opt, [...(p.map?.[sel]?.[opt] || []), v], other ? `“${v}” moved here from ${sel === "occupancy" ? occL[other[0]] || other[0] : other[0]}` : "Text added");
    };
    mp.querySelectorAll("[data-addb]").forEach((b) => b.addEventListener("click", () => add(b.dataset.addb)));
    mp.querySelectorAll("[data-add]").forEach((i) => i.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); add(i.dataset.add); } }));
  }

  _help(text, extra = "") {
    if (!text) return "";
    return `<span class="hq" tabindex="0" role="button" aria-label="Help"><span aria-hidden="true">?</span><span class="tipbox" role="tooltip">${text}${extra}</span></span>`;
  }

  _renderSettingFields(d, box, section) {
    const st = (id) => this._hass?.states?.[id];
    const name = (e) => e.label || (st(e.id)?.attributes?.friendly_name || e.id).replace(/^Power Controller /, "");
    const field = (e) => {
      const id = e.id, s = st(id); if (!s) return "";
      const dom = id.split(".")[0], a = s.attributes || {};
      let ctl = "";
      if (dom === "number") {
        ctl = `<input type="number" data-eid="${pE(id)}" value="${pE(s.state)}" min="${pE(a.min)}" max="${pE(a.max)}" step="${pE(a.step)}" inputmode="decimal"><span class="u">${pE(a.unit_of_measurement || "")}</span>`;
      } else if (dom === "select") {
        ctl = `<select data-eid="${pE(id)}">${(a.options || []).map((o) => `<option ${o === s.state ? "selected" : ""}>${pE(o)}</option>`).join("")}</select>`;
      } else if (dom === "time") {
        ctl = `<input type="time" data-eid="${pE(id)}" value="${pE(String(s.state).slice(0, 5))}">`;
      } else if (dom === "datetime") {
        const v = s.state && s.state !== "unknown" ? new Date(s.state) : null;
        const loc = v && !isNaN(v) ? new Date(v.getTime() - v.getTimezoneOffset() * 60000).toISOString().slice(0, 16) : "";
        // 2.20.1: arrival / departure can be emptied (power_controller.clear_time)
        const clr = ["arrival_time", "departure_time"].includes(e.key) && loc
          ? `<button type="button" class="lnk" data-clr="${e.key === "arrival_time" ? "arrival" : "departure"}" aria-label="Clear ${pE(name(e))}">Clear</button>` : "";
        ctl = `<input type="datetime-local" data-eid="${pE(id)}" data-key="${pE(e.key)}" value="${loc}">${clr}`;
      }
      const opts = PCP_OPT_HELP[e.key];
      const optHtml = opts ? `<dl class="opth">${Object.entries(opts).map(([o, t]) => `<dt${o === s.state ? ' class="cur"' : ""}>${pE(o)}</dt><dd>${t}</dd>`).join("")}</dl>` : "";
      const cur = opts && opts[s.state] ? `<em class="optcur">${pE(s.state)}: ${opts[s.state]}</em>` : "";
      return `<label class="sf"><span>${pE(name(e))}${this._help(PCP_HELP[e.key], optHtml)}<small>${pE(id)}</small>${cur}</span><span class="sc2">${ctl}</span></label>`;
    };
    box.innerHTML = (d.settings || []).filter((g) => (g.section || undefined) === section).map((g) => `<div class="card"><h2>${pE(g.title)}</h2><div class="sfl">${g.entities.map((e) => field(typeof e === "string" ? { id: e } : e)).join("")}</div></div>`).join("");
    box.querySelectorAll("[data-eid]").forEach((el) => el.addEventListener("change", () => {
      const id = el.dataset.eid, dom = id.split(".")[0];
      if (dom === "number") {
        const v = Number(el.value); if (el.value === "" || isNaN(v)) return;
        this._call("number", "set_value", { entity_id: id, value: v });
      } else if (dom === "select") this._call("select", "select_option", { entity_id: id, option: el.value });
      else if (dom === "time" && el.value) this._call("time", "set_value", { entity_id: id, time: `${el.value}:00` });
      else if (dom === "datetime" && el.value) this._call("datetime", "set_value", { entity_id: id, datetime: `${el.value.replace("T", " ")}:00` });
      else if (dom === "datetime" && ["arrival_time", "departure_time"].includes(el.dataset.key)) {
        this._call("power_controller", "clear_time", { which: el.dataset.key === "arrival_time" ? "arrival" : "departure" });
        this._say(`${el.dataset.key === "arrival_time" ? "Arrival" : "Departure"} time cleared`); return;
      } else if (dom === "datetime") return;
      this._say(`${id} saved`);
    }));
    box.querySelectorAll("[data-clr]").forEach((b) => b.addEventListener("click", (ev) => {
      ev.preventDefault();
      this._call("power_controller", "clear_time", { which: b.dataset.clr });
      const inp = b.parentElement.querySelector("input"); if (inp) inp.value = "";
      b.remove();
      this._say(`${b.dataset.clr === "arrival" ? "Arrival" : "Departure"} time cleared`);
    }));
    this._bindHelp(box);
  }

  _bindHelp(root) {
    root.querySelectorAll(".hq").forEach((q) => {
      const toggle = (ev) => { ev.preventDefault(); ev.stopPropagation(); const o = q.classList.contains("open");
        root.querySelectorAll(".hq.open").forEach((x) => x.classList.remove("open")); if (!o) q.classList.add("open"); };
      q.addEventListener("click", toggle);
      q.addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") toggle(ev); if (ev.key === "Escape") q.classList.remove("open"); });
    });
  }

  // ------------------------------------------------------------------ HIGH HOUR AFTER A METER OUTAGE (2.27.0)
  _hourSpan(iso) {
    const t = new Date(iso);
    return `${pDay(t)} ${pHH(t)}–${pHH(new Date(t.getTime() + 3600e3))}`;
  }

  async _answerHour(action, hour, msg) {
    if (msg) msg.textContent = "Saving…";
    try {
      const res = await this._hass.callWS({ type: "power_controller/peaks", action, hour });
      this._data.daily_peaks = res;
      this._say(action === "hour_ok" ? "Value confirmed. It counts towards the capacity step." : action === "hour_wrong" ? "Value marked as wrong. It does not count." : "The hour waits for an answer again.");
      this._pkSig = null; this._renderHourChecks(this._data);
      const pk = this.shadowRoot.getElementById("peaks");
      if (pk) this._renderPeaks(this._data, pk);
      setTimeout(() => this._fetch(), 1200);
    } catch (err) { if (msg) msg.textContent = `Not saved: ${err?.message || err}`; }
  }

  _hourCheckRow(x) {
    const st = x.decision === "confirmed" ? `<span class="chip c-ok">confirmed</span>` : x.decision === "rejected" ? `<span class="chip c-mut">wrong – not counted</span>` : `<span class="chip c-warn">unlikely – please check</span>`;
    return `<div class="pkr"><span>${pE(this._hourSpan(x.hour))}</span><b class="num">${pF(x.kwh, 2)} kWh</b>${st}
      ${x.own_kwh !== undefined ? `<span class="hint">Power Controller measured ${pF(x.own_kwh, 2)} kWh</span>` : ""}
      ${x.decision ? `<button type="button" class="btn" data-hc="hour_reset" data-hour="${pE(x.hour)}">Change answer</button>`
        : `<button type="button" class="btn pri" data-hc="hour_ok" data-hour="${pE(x.hour)}">Value is correct</button>
           <button type="button" class="btn" data-hc="hour_wrong" data-hour="${pE(x.hour)}">Value is wrong</button>`}</div>`;
  }

  _bindHourChecks(box, msg) {
    box.querySelectorAll("[data-hc]").forEach((b) => b.addEventListener("click", () => this._answerHour(b.dataset.hc, b.dataset.hour, msg)));
  }

  _renderHourChecks(d) {
    const box = this.shadowRoot.getElementById("hourchk");
    if (!box) return;
    const p = d.daily_peaks || {}, rows = (p.hour_checks || []).filter((x) => !x.decision);
    const sig = rows.length ? JSON.stringify([rows, p.hour_check_limit_kwh]) : "";
    if (sig === this._hcSig) return;
    this._hcSig = sig;
    if (!rows.length) { box.innerHTML = ""; return; }
    box.innerHTML = `<div class="safe" style="border-color:var(--warning-color);background:color-mix(in srgb, var(--warning-color) 10%, transparent)">
      <b style="color:var(--warning-color)">UNLIKELY HOURLY VALUE</b> · The meter was unavailable, and the value after it is above the capacity step minus buffer
      (${pF(p.hour_check_limit_kwh, 2)} kWh). It may be the energy of several hours. Check it in the grid operator's app. Until you answer it does not count towards the capacity step.
      <div class="pks" style="margin-top:8px">${rows.map((x) => this._hourCheckRow(x)).join("")}</div><span class="hint" role="status" id="hcmsg"></span></div>`;
    this._bindHourChecks(box, box.querySelector("#hcmsg"));
  }

  // ------------------------------------------------------------------ CAPACITY STEP APPROVAL (2.14.0)
  _renderStepPending(k) {
    const box = this.shadowRoot.getElementById("steppend");
    if (!box) return;
    const kw = Number(k.pending_step_kw || 0);
    const sig = kw > 0 ? `${kw}|${k.active_step_kw}|${pF(k.top3_mean_kw)}` : "";
    if (sig === this._stepSig) return;
    this._stepSig = sig;
    if (!kw) { box.innerHTML = ""; return; }
    box.innerHTML = `<div class="safe" style="border-color:var(--warning-color);background:color-mix(in srgb, var(--warning-color) 10%, transparent)">
      <b style="color:var(--warning-color)">HIGHER CAPACITY STEP?</b> · The top-3 average is ${pF(k.top3_mean_kw)} kWh/h, which is in the
      ${pF(kw, 0)} kW step. Power Controller still keeps the house inside the ${pF(k.active_step_kw, 0)} kW step.
      Check the peaks in the grid operator's app: accept the new step for the rest of the month, or keep the current step if a measurement is wrong.
      <div class="tzb" style="margin-top:8px"><button type="button" class="btn pri" data-step="accept">Accept ${pF(kw, 0)} kW step</button>
      <button type="button" class="btn" data-step="keep">Keep current step</button><span class="hint" role="status" id="stepmsg"></span></div></div>`;
    box.querySelectorAll("[data-step]").forEach((b) => b.addEventListener("click", async () => {
      const msg = box.querySelector("#stepmsg");
      msg.textContent = "Saving…";
      try {
        await this._hass.callService("power_controller", "capacity_step", { action: b.dataset.step });
        msg.textContent = b.dataset.step === "accept" ? "Accepted. Replanning." : "Kept. Reminder silenced until tomorrow.";
        setTimeout(() => this._fetch(), 1200);
      } catch (err) { msg.textContent = `Not saved: ${err?.message || err}`; }
    }));
  }

  // ------------------------------------------------------------------ GRID TARIFF (2.14.0: price lists + periods)
  /* Price lists (profiles) with a valid-from date, their settings and capacity steps, and ALL
     their periods (add / delete / reorder / edit). A new list is a copy of the selected one, so
     next year's prices can be entered in advance; it takes over on its date by itself. */
  _renderTariffEditor(d, box) {
    const te = d.tariff_editor;
    if (!te || !(te.versions || []).length) { box.innerHTML = `<div class="card"><div class="hint">No grid tariff loaded.</div></div>`; return; }
    this._tdirty = this._tdirty || new Set();
    if (!te.versions.some((v) => v.id === this._tvid)) this._tvid = te.active_id;
    const sig = JSON.stringify(te) + this._tvid;
    if (sig === this._tsig || this._tdirty.size) return;     // unchanged, or unsaved edits on screen
    this._tsig = sig;
    const v = te.versions.find((x) => x.id === this._tvid);
    const sel = this.shadowRoot.getElementById("tfsel");
    if (sel) sel.innerHTML = "";
    const DAYS = [["mon", "Mon"], ["tue", "Tue"], ["wed", "Wed"], ["thu", "Thu"], ["fri", "Fri"], ["sat", "Sat"], ["sun", "Sun"]];
    const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    const ST = { in_use: ["In use", "ok"], upcoming: ["Upcoming", "info"], past: ["Past", "mut"] };
    const hh = (h) => `${String(h).padStart(2, "0")}:00`;
    const vat = v.prices_include_vat ? "incl. VAT" : "excl. VAT";
    const rerender = () => { this._tdirty.clear(); this._tsig = null; this._renderTariffEditor(this._data, box); };
    const act = async (action, extra, msg, done) => {
      if (msg) msg.textContent = "Saving…";
      try {
        const res = await this._hass.callWS({ type: "power_controller/tariff", action, version_id: this._tvid, ...extra });
        this._data.tariff_editor = res;
        if (action === "add_version" && res.new_id) this._tvid = res.new_id;
        if (action === "delete_version") this._tvid = res.active_id;
        if (done) this._say(done);
        rerender();
        setTimeout(() => this._fetch(), 1500);
      } catch (err) { if (msg) msg.textContent = `Not saved: ${err?.message || err}`; }
    };

    // --- 1. price lists
    const lists = `<div class="card"><div class="hd"><h2>Price lists</h2></div>
      <div class="hint" style="margin-bottom:8px">Each price list applies from its date until the next one starts. Select a list to edit it.</div>
      <div class="tvl" role="list">${te.versions.map((x) => `<button type="button" class="tvr" role="listitem" data-vid="${pE(x.id)}" aria-pressed="${x.id === this._tvid}">
        <b>${pE(x.name)}</b><span class="hint">from ${pE(x.valid_from)}${x.valid_to ? ` to ${pE(x.valid_to)}` : ""}</span>
        <span class="chip c-${ST[x.status]?.[1] || "mut"}">${ST[x.status]?.[0] || pE(x.status)}</span></button>`).join("")}</div>
      <details class="tzm"><summary>New price list</summary>
        <div class="hint" style="margin:6px 0">A copy of <b>${pE(v.name)}</b> (prices, periods and capacity steps) that starts on the date you choose – e.g. the grid operator's new prices from 1 January.</div>
        <label class="sf"><span>Name</span><span class="sc2"><input type="text" id="tnn" maxlength="40" placeholder="e.g. Grid tariff from 1 January"></span></label>
        <label class="sf"><span>Valid from</span><span class="sc2"><input type="date" id="tnd"></span></label>
        <div class="tzb"><button type="button" class="btn pri" id="tnc">Create</button><span class="hint" role="status" id="tnm"></span></div></details>
      ${te.versions.length > 1 && v.status !== "in_use" ? `<div class="tzb"><button type="button" class="btn" id="tvdel">Delete ${pE(v.name)}</button><span class="hint" role="status" id="tvdm"></span></div>` : ""}</div>`;

    // --- 2. settings of the selected list
    const steps = (v.capacity_steps || []).map((s_) => `<div class="tsr"><label><span class="sr">Up to kW</span><input type="number" data-s="upper" min="0" step="0.5" value="${pE(s_.upper_kw)}" inputmode="decimal" aria-label="Upper limit kW (0 = and above)"></label>
        <label><span class="sr">NOK per month</span><input type="number" data-s="nok" min="0" step="1" value="${pE(s_.monthly_nok)}" inputmode="decimal" aria-label="NOK per month"></label>
        <button type="button" class="lnk" data-s="del" aria-label="Remove step">Remove</button></div>`).join("");
    const settings = `<div class="card tp" data-pid="__ver"><div class="hd"><label class="tpn"><span class="sr">Name</span><input type="text" data-v="name" value="${pE(v.name)}" maxlength="40" aria-label="Price list name"></label>
        <span class="chip c-${ST[v.status]?.[1] || "mut"}">${ST[v.status]?.[0] || ""}</span></div>
      <label class="sf"><span>Valid from${this._help("The first day this price list applies. It applies until the day before the next list starts.")}</span><span class="sc2"><input type="date" data-v="valid_from" value="${pE(v.valid_from)}"></span></label>
      <label class="sf"><span>Price other hours${this._help(`Grid energy charge (energiledd) for all hours no period covers, entered ${vat}.`)}</span><span class="sc2"><input type="number" data-v="default_price" min="0" max="10" step="0.0001" value="${pE(v.default_price)}" inputmode="decimal"><span class="u">NOK/kWh</span></span></label>
      <label class="sf"><span>Energy fee${this._help("Forbruksavgift + Enova per kWh, entered like the prices of this list.")}</span><span class="sc2"><input type="number" data-v="energy_fee" min="0" max="10" step="0.0001" value="${pE(v.energy_fee)}" inputmode="decimal"><span class="u">NOK/kWh</span></span></label>
      <label class="sf"><span>Prices include VAT</span><span class="sc2"><input type="checkbox" data-v="prices_include_vat" ${v.prices_include_vat ? "checked" : ""}></span></label>
      <label class="sf"><span>Public holidays priced as Sunday${this._help("On Norwegian public holidays (e.g. 17 May, Easter, Christmas) the prices for Sunday apply – a Mon–Fri day period then does not apply on a holiday that falls on a weekday. Untick if your grid operator prices holidays like normal days.")}</span><span class="sc2"><input type="checkbox" data-v="holidays_as" ${v.holidays_as === "sun" ? "checked" : ""}></span></label>
      ${(te.next_holidays || []).length ? `<div class="hint" style="margin:-2px 0 6px">Next public holidays: ${te.next_holidays.map((h) => new Date(`${h}T12:00:00`).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" })).join(" · ")}</div>` : ""}
      <div class="tpl">Capacity steps <span class="hint">(upper limit in kW, 0 = and above · NOK per month)</span></div>
      <div class="tst">${steps}</div><button type="button" class="lnk" data-s="add">Add step</button>
      <div class="tzb"><button type="button" class="btn pri" data-a="vsave">Save price list</button><button type="button" class="btn" data-a="reset">Undo changes</button><span class="tpm hint" role="status"></span></div></div>`;

    // --- 3. periods
    const periods = v.periods.map((p, i) => `<div class="card tp" data-pid="${pE(p.id)}">
      <div class="hd"><label class="tpn"><span class="sr">Name</span><input type="text" data-f="name" value="${pE(p.name)}" maxlength="40" aria-label="Period name"></label>
        <span class="chip c-mut">#${i + 1}${i === 0 ? " · checked first" : ""}</span></div>
      <div class="tpg">
        <label class="sf"><span>Price${this._help(`Grid energy charge (energiledd) in this period, entered ${vat} as in the price list.`)}</span>
          <span class="sc2"><input type="number" data-f="price" min="0" max="10" step="0.0001" value="${pE(p.price)}" inputmode="decimal"><span class="u">NOK/kWh</span></span></label>
        <label class="sf"><span>From${this._help("First hour of the period (inclusive).")}</span><span class="sc2"><select data-f="start">${[...Array(24).keys()].map((h) =>
          `<option value="${h}" ${h === p.start_hour ? "selected" : ""}>${hh(h)}</option>`).join("")}</select></span></label>
        <label class="sf"><span>To${this._help("The period ends at this hour (exclusive). 22 → 06 crosses midnight; 00 → 24 is the whole day.")}</span><span class="sc2"><select data-f="end">${[...Array(24).keys()].map((h) => h + 1).map((h) =>
          `<option value="${h}" ${h === (p.end_hour || 24) ? "selected" : ""}>${hh(h)}</option>`).join("")}</select></span></label>
      </div>
      <div class="tpl">Days <button type="button" class="lnk" data-q="wd">weekdays</button> · <button type="button" class="lnk" data-q="all">all</button></div>
      <div class="chips2" role="group" aria-label="Days">${DAYS.map(([k, l]) => `<button type="button" class="chip3" data-day="${k}" aria-pressed="${p.days.includes(k)}">${l}</button>`).join("")}</div>
      <div class="tpl">Months <span class="hint">(none selected = all year)</span></div>
      <div class="chips2" role="group" aria-label="Months">${MON.map((l, j) => `<button type="button" class="chip3" data-mon="${j + 1}" aria-pressed="${p.months.includes(j + 1)}">${l}</button>`).join("")}</div>
      <div class="tps hint" aria-live="polite"></div>
      <div class="tzb"><button type="button" class="btn pri" data-a="save">Save</button><button type="button" class="btn" data-a="reset">Undo changes</button>
        <button type="button" class="btn" data-a="up" ${i === 0 ? "disabled" : ""} aria-label="Move up">↑</button><button type="button" class="btn" data-a="down" ${i === v.periods.length - 1 ? "disabled" : ""} aria-label="Move down">↓</button>
        <button type="button" class="btn" data-a="del">Delete</button><span class="tpm hint" role="status"></span></div>
    </div>`).join("");
    const addCard = `<div class="card"><div class="hint" style="margin-bottom:8px">${v.periods.length ? "Periods are checked from the top – the first match decides the price; all other hours use the price for other hours." : `${pE(v.name)} has no periods – every hour uses the price for other hours.`}</div>
      <div class="tzb"><button type="button" class="btn pri" id="tpadd">Add period</button><span class="hint" role="status" id="tpam"></span></div></div>`;
    box.innerHTML = lists + settings + periods + addCard;

    // --- bindings: price lists
    box.querySelectorAll(".tvr").forEach((b) => b.addEventListener("click", () => { this._tvid = b.dataset.vid; rerender(); }));
    box.querySelector("#tnc")?.addEventListener("click", () => {
      const name = box.querySelector("#tnn").value.trim(), from = box.querySelector("#tnd").value, m = box.querySelector("#tnm");
      if (!name || !from) { m.textContent = "Give the new list a name and a date."; return; }
      act("add_version", { name, valid_from: from }, m, `Price list ${name} created from ${from}.`);
    });
    box.querySelector("#tvdel")?.addEventListener("click", (ev) => {
      const b = ev.currentTarget, m = box.querySelector("#tvdm");
      if (b.dataset.sure !== "1") { b.dataset.sure = "1"; b.textContent = `Really delete ${v.name}?`; m.textContent = "Press again to delete."; return; }
      act("delete_version", {}, m, `Price list ${v.name} deleted.`);
    });
    box.querySelector("#tpadd")?.addEventListener("click", () => act("add_period", {}, box.querySelector("#tpam"), "Period added."));

    // --- bindings: list settings
    const vc = box.querySelector('[data-pid="__ver"]'), vmsg = vc.querySelector(".tpm");
    const vdirty = () => { this._tdirty.add("__ver"); vc.classList.add("dirty"); vmsg.textContent = "Not saved"; };
    vc.querySelectorAll("input").forEach((el) => el.addEventListener("input", vdirty));
    const bindStepRow = (row) => row.querySelector('[data-s="del"]').addEventListener("click", () => { row.remove(); vdirty(); });
    vc.querySelectorAll(".tsr").forEach(bindStepRow);
    vc.querySelector('[data-s="add"]').addEventListener("click", () => {
      const row = document.createElement("div");
      row.className = "tsr";
      row.innerHTML = `<label><span class="sr">Up to kW</span><input type="number" data-s="upper" min="0" step="0.5" value="0" inputmode="decimal" aria-label="Upper limit kW (0 = and above)"></label>
        <label><span class="sr">NOK per month</span><input type="number" data-s="nok" min="0" step="1" value="0" inputmode="decimal" aria-label="NOK per month"></label>
        <button type="button" class="lnk" data-s="del" aria-label="Remove step">Remove</button>`;
      vc.querySelector(".tst").appendChild(row);
      row.querySelectorAll("input").forEach((el) => el.addEventListener("input", vdirty));
      bindStepRow(row);
      vdirty();
    });
    vc.querySelector("[data-a=reset]").addEventListener("click", rerender);
    vc.querySelector("[data-a=vsave]").addEventListener("click", () => {
      const val = (k) => vc.querySelector(`[data-v="${k}"]`);
      const steps_ = [...vc.querySelectorAll(".tsr")].map((r) => ({ upper_kw: Number(r.querySelector('[data-s="upper"]').value), monthly_nok: Number(r.querySelector('[data-s="nok"]').value) }));
      const name = val("name").value.trim();
      if (!name) { vmsg.textContent = "The price list needs a name."; return; }
      if (!val("valid_from").value) { vmsg.textContent = "Choose the date it is valid from."; return; }
      if (!steps_.length || steps_.some((x) => !(x.upper_kw >= 0) || !(x.monthly_nok >= 0))) { vmsg.textContent = "Check the capacity steps (numbers ≥ 0)."; return; }
      act("edit_version", { name, valid_from: val("valid_from").value, default_price: Number(val("default_price").value),
        energy_fee: Number(val("energy_fee").value), prices_include_vat: val("prices_include_vat").checked,
        holidays_as: val("holidays_as").checked ? "sun" : "none", capacity_steps: steps_ }, vmsg, `Price list ${name} saved. Replanning.`);
    });

    // --- bindings: periods
    const describe = (card) => {
      const days = [...card.querySelectorAll("[data-day][aria-pressed=true]")].map((b) => b.dataset.day);
      const mons = [...card.querySelectorAll("[data-mon][aria-pressed=true]")].map((b) => Number(b.dataset.mon));
      const a = Number(card.querySelector("[data-f=start]").value), b = Number(card.querySelector("[data-f=end]").value);
      const dtxt = days.length === 7 ? "every day" : days.join(",") === "mon,tue,wed,thu,fri" ? "Mon–Fri" : days.join(",") === "sat,sun" ? "Sat–Sun"
        : days.map((k) => DAYS.find((x) => x[0] === k)[1]).join(", ") || "no days";
      const mtxt = !mons.length || mons.length === 12 ? "all year" : mons.map((m) => MON[m - 1]).join(", ");
      const span = a === b % 24 ? "all day" : `${hh(a)}–${hh(b)}${b <= a ? " (over midnight)" : ""}`;
      const hol = v.holidays_as === "sun"
        ? (days.includes("sun") ? " Also on public holidays (priced as Sunday)." : " Not on public holidays – they are priced as Sunday.")
        : " Public holidays count as normal days.";
      card.querySelector(".tps").textContent = `Applies ${dtxt}, ${span}, ${mtxt}.${hol}`;
      return { days, mons, a, b };
    };
    box.querySelectorAll('.tp:not([data-pid="__ver"])').forEach((card) => {
      const pid = card.dataset.pid, msg = card.querySelector(".tpm");
      const dirty = () => { this._tdirty.add(pid); card.classList.add("dirty"); msg.textContent = "Not saved"; describe(card); };
      describe(card);
      card.querySelectorAll("[data-day],[data-mon]").forEach((b) => b.addEventListener("click", () => {
        b.setAttribute("aria-pressed", b.getAttribute("aria-pressed") !== "true"); dirty(); }));
      card.querySelectorAll("[data-q]").forEach((b) => b.addEventListener("click", () => {
        card.querySelectorAll("[data-day]").forEach((x) => x.setAttribute("aria-pressed", b.dataset.q === "all" || !["sat", "sun"].includes(x.dataset.day)));
        dirty(); }));
      card.querySelectorAll("input,select").forEach((el) => el.addEventListener("input", dirty));
      card.querySelector("[data-a=reset]").addEventListener("click", rerender);
      card.querySelector("[data-a=up]").addEventListener("click", () => act("move_period", { period_id: pid, delta: -1 }, msg));
      card.querySelector("[data-a=down]").addEventListener("click", () => act("move_period", { period_id: pid, delta: 1 }, msg));
      card.querySelector("[data-a=del]").addEventListener("click", (ev) => {
        const b = ev.currentTarget;
        if (b.dataset.sure !== "1") { b.dataset.sure = "1"; b.textContent = "Really delete?"; return; }
        act("delete_period", { period_id: pid }, msg, "Period deleted.");
      });
      card.querySelector("[data-a=save]").addEventListener("click", async () => {
        const { days, mons, a, b } = describe(card);
        const name = card.querySelector("[data-f=name]").value.trim(), price = Number(card.querySelector("[data-f=price]").value);
        if (!name) { msg.textContent = "The period needs a name."; return; }
        if (!days.length) { msg.textContent = "Choose at least one day."; return; }
        if (card.querySelector("[data-f=price]").value === "" || !(price >= 0 && price <= 10)) { msg.textContent = "The price must be 0–10 NOK/kWh."; return; }
        msg.textContent = "Saving…";
        try {
          const res = await this._hass.callWS({ type: "power_controller/tariff_period", version_id: this._tvid, period_id: pid,
            name, price, days, start_hour: a, end_hour: b, months: mons.length === 12 ? [] : mons });
          this._data.tariff_editor = res;
          this._tdirty.delete(pid);
          card.classList.remove("dirty");
          this._say(`Grid tariff period ${name} saved. Replanning.`);
          if (!this._tdirty.size) rerender();
          else msg.textContent = "Saved";
          setTimeout(() => this._fetch(), 1200);
        } catch (err) { msg.textContent = `Not saved: ${err?.message || err}`; }
      });
    });
    this._bindHelp(box);
  }

  // ------------------------------------------------------------------ SCHEDULES (2.14.0)
  /* Own schedules: a week grid of 30-minute cells (tap or drag to paint), assigned to devices.
     A device's own schedule wins over a Home Assistant schedule helper and over occupancy. */
  // ------------------------------------------------------------------ HOUSE SCHEDULE (2.15.0)
  /* The house schedule replaces the wake / leave / return / bedtime settings: a week grid with
     three states, painted in 30-minute cells. Devices without their own schedule follow it. */
  _renderHouse(d) {
    const box = this.shadowRoot.getElementById("houseb");
    if (!box) return;
    const h = (d.schedules || {}).house;
    if (!h) { box.innerHTML = ""; return; }
    const DAYS = [["mon", "Mon"], ["tue", "Tue"], ["wed", "Wed"], ["thu", "Thu"], ["fri", "Fri"], ["sat", "Sat"], ["sun", "Sun"]];
    const ST = { H: ["Home & awake", "home_awake"], A: ["Away", "away_work"], S: ["Sleeping", "sleep"] };
    const sig = JSON.stringify(h);
    if (this._hsDirty || sig === this._hsSig) return;
    this._hsSig = sig;
    this._hs = { week: Object.fromEntries(DAYS.map(([k]) => [k, (h.week[k] || "H".repeat(48)).split("")])), ho: new Set(h.home_office_weekdays || []), pen: this._hs?.pen || "H" };
    const S = this._hs;
    const col = (c) => PCP_OCC[ST[c][1]][1];
    const hours = [...Array(24).keys()].map((i) => `<span class="sch-h" style="grid-column:${2 + i * 2} / span 2">${String(i).padStart(2, "0")}</span>`).join("");
    const hol = (h.holidays || []).map((x) => new Date(`${x}T12:00:00`).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" })).join(", ");
    box.innerHTML = `<div class="card" id="hsc" style="margin-bottom:14px"><div class="hd"><h2>House schedule</h2><span class="hint">devices without their own schedule follow it</span></div>
      <div class="hint" style="margin-bottom:8px">When the household is up, away and asleep. Living rooms are warm while someone is home and awake, bedrooms are lowered while the house sleeps, hot water is at its nominal temperature while someone is home. Choose a state, then tap or drag across the cells.</div>
      <div class="seg wrapseg" role="radiogroup" aria-label="Paint state">${Object.entries(ST).map(([c, [lab]]) => `<button type="button" data-pen="${c}" aria-pressed="${S.pen === c}"><i class="sw" style="background:${col(c)}"></i> ${lab}</button>`).join("")}</div>
      <div class="scw"><div class="scg hsg" id="hsg" role="grid" aria-label="House week schedule"><span></span>${hours}
        ${DAYS.map(([k, l]) => `<span class="scd">${l}</span>${S.week[k].map((c, i) => `<i data-d="${k}" data-i="${i}" class="${i % 2 === 0 ? "hh" : ""}" style="background:${col(c)}" title="${l} ${String(Math.floor(i / 2)).padStart(2, "0")}:${i % 2 ? "30" : "00"} – ${ST[c][0]}"></i>`).join("")}`).join("")}
      </div></div>
      <div class="tzb"><button type="button" class="btn" data-hc="wd">Copy Mon to Tue–Fri</button><button type="button" class="btn" data-hc="we">Copy Sat to Sun</button></div>
      <div class="tpl">Home-office days</div>
      <div class="hint" style="margin-bottom:4px">On these days <i>Away</i> means working from home: the house is planned warm. One-off days are set on the Plan page (today / tomorrow).</div>
      <div class="chips2" role="group" aria-label="Home-office days">${DAYS.map(([k, l]) => `<button type="button" class="chip3" data-ho="${k}" aria-pressed="${S.ho.has(k)}">${l}</button>`).join("")}</div>
      <div class="hint" style="margin-top:8px">Public holidays on a weekday follow Sunday's pattern${hol ? ` – next: ${pE(hol)}` : ""}.${h.workday_sensor_today === false ? " Today is a day off." : ""}</div>
      <div class="tzb"><button type="button" class="btn pri" id="hssave">Save</button><button type="button" class="btn" id="hsundo">Undo changes</button><span class="tpm hint" role="status" id="hsmsg"></span></div></div>`;
    const msg = (t) => { const m = box.querySelector("#hsmsg"); if (m) m.textContent = t; };
    const dirty = () => { this._hsDirty = true; box.querySelector("#hsc")?.classList.add("dirty"); msg("Not saved"); };
    box.querySelectorAll("[data-pen]").forEach((b) => b.addEventListener("click", () => {
      S.pen = b.dataset.pen; box.querySelectorAll("[data-pen]").forEach((x) => x.setAttribute("aria-pressed", x.dataset.pen === S.pen));
    }));
    const grid = box.querySelector("#hsg");
    let painting = false;
    const paint = (el) => {
      if (!el || el.tagName !== "I" || !el.dataset.d) return;
      const k = el.dataset.d, i = Number(el.dataset.i);
      if (S.week[k][i] === S.pen) return;
      S.week[k][i] = S.pen; el.style.background = col(S.pen); dirty();
    };
    grid.addEventListener("pointerdown", (ev) => { if (ev.target.tagName !== "I") return; ev.preventDefault(); painting = true; paint(ev.target); });
    grid.addEventListener("pointermove", (ev) => { if (painting) paint(this.shadowRoot.elementFromPoint(ev.clientX, ev.clientY)); });
    ["pointerup", "pointerleave", "pointercancel"].forEach((e) => grid.addEventListener(e, () => { painting = false; }));
    const redraw = () => grid.querySelectorAll("i[data-d]").forEach((el) => { el.style.background = col(S.week[el.dataset.d][Number(el.dataset.i)]); });
    box.querySelectorAll("[data-hc]").forEach((b) => b.addEventListener("click", () => {
      if (b.dataset.hc === "wd") ["tue", "wed", "thu", "fri"].forEach((k) => { S.week[k] = S.week.mon.slice(); });
      else S.week.sun = S.week.sat.slice();
      redraw(); dirty();
    }));
    box.querySelectorAll("[data-ho]").forEach((b) => b.addEventListener("click", () => {
      const on = b.getAttribute("aria-pressed") !== "true"; b.setAttribute("aria-pressed", on);
      if (on) S.ho.add(b.dataset.ho); else S.ho.delete(b.dataset.ho);
      dirty();
    }));
    box.querySelector("#hsundo").addEventListener("click", () => { this._hsDirty = false; this._hsSig = null; this._renderHouse(this._data); });
    box.querySelector("#hssave").addEventListener("click", async () => {
      msg("Saving…");
      try {
        const res = await this._hass.callWS({ type: "power_controller/schedule", action: "house",
          week: Object.fromEntries(DAYS.map(([k]) => [k, S.week[k].join("")])), home_office_weekdays: [...S.ho] });
        this._data.schedules = res; this._hsDirty = false; this._hsSig = null;
        this._say("House schedule saved. Replanning."); this._renderHouse(this._data); this._renderSchedules(this._data);
        setTimeout(() => this._fetch(), 1500);
      } catch (err) { msg(`Not saved: ${err?.message || err}`); }
    });
  }

  /* 2.29.0: extra heating time before an arrival (two points of a straight line) */
  _renderArrival(d) {
    const box = this.shadowRoot.getElementById("arrset"), act = this.shadowRoot.activeElement;
    if (!box || (act && box.contains(act) && act.tagName === "INPUT")) return;
    const val = (k) => pN(this._hass?.states?.[this._setEnt(d, k)]?.state);
    const [wc, wh, cc, ch] = ["arrival_warm_c", "arrival_warm_h", "arrival_cold_c", "arrival_cold_h"].map(val);
    const sig = JSON.stringify([wc, wh, cc, ch, (d.settings || []).filter((g) => g.section === "sch")]);
    if (sig === this._arrSig && box.firstElementChild) return;
    this._arrSig = sig;
    this._renderSettingFields(d, box, "sch");
    const card = box.querySelector(".card");
    if (!card || [wc, wh, cc, ch].some((x) => x === null)) return;
    const at = (t) => Math.max(0, Math.min(12, wc - cc < 0.5 ? (t <= cc ? ch : wh) : t >= wc ? wh : wh + (ch - wh) * (wc - t) / (wc - cc)));
    card.insertAdjacentHTML("beforeend", `<div class="hint" style="margin-top:10px">The rooms reach their target this long before the arrival, so walls and floors get warm too:
      ${[15, 5, 0, -5, -10, -20].map((t) => `<b>${t < 0 ? "−" : ""}${Math.abs(t)} °C</b> ${pF(at(t), 1)} h`).join(" · ")}.
      Colder than the second point the line goes on, up to 12 h. After less than 24 hours away only a part of it applies.</div>`);
  }

  _renderSchedules(d) {
    const box = this.shadowRoot.getElementById("schb");
    if (!box) return;
    const sp = d.schedules || { schedules: [], devices: [] };
    const DAYS = [["mon", "Mon"], ["tue", "Tue"], ["wed", "Wed"], ["thu", "Thu"], ["fri", "Fri"], ["sat", "Sat"], ["sun", "Sun"]];
    const N = 48;
    const sig = JSON.stringify(sp) + (this._sch ? this._sch.id || "new" : "");
    if (this._schDirty || sig === this._schSig) return;
    this._schSig = sig;
    const byId = Object.fromEntries(sp.schedules.map((s) => [s.id, s]));
    const devName = Object.fromEntries(sp.devices.map((x) => [x.entry_id, x.name]));
    const toCells = (s) => Object.fromEntries(DAYS.map(([k]) => {
      const cells = Array(N).fill(false);
      ((s && s.days && s.days[k]) || []).forEach(([a, z]) => { for (let i = 0; i < N; i++) { const mid = i * 30 + 15; if (mid >= a && mid < z) cells[i] = true; } });
      return [k, cells];
    }));
    const toBlocks = (cells) => Object.fromEntries(DAYS.map(([k]) => {
      const out = []; let st = null;
      cells[k].forEach((on, i) => { if (on && st === null) st = i; if (!on && st !== null) { out.push([st * 30, i * 30]); st = null; } });
      if (st !== null) out.push([st * 30, N * 30]);
      return [k, out];
    }));
    if (this._sch && this._sch.id && !byId[this._sch.id]) this._sch = null;
    if (!this._sch && sp.schedules.length) {
      const s0 = sp.schedules[0];
      this._sch = { id: s0.id, name: s0.name, cells: toCells(s0), devices: new Set(s0.devices) };
    }
    const SCOL = (on) => (on ? PCP_OCC.home_awake[1] : PCP_OCC.sleep[1]);     // 2.15.0: like the house schedule
    const SRC = { own: "own schedule", ha_schedule: "Home Assistant schedule", occupancy: "house schedule" };
    const list = `<div class="card"><div class="hd"><h2>Schedules</h2><button type="button" class="btn pri" id="schnew">New schedule</button></div>
      <div class="hint" style="margin-bottom:8px">Heating: comfort temperature inside the blocks · hot water: nominal temperature · switch: the hours it may run. A device's own schedule wins over a Home Assistant schedule and over the house schedule.</div>
      ${sp.schedules.length ? `<div class="tvl">${sp.schedules.map((s) => `<button type="button" class="tvr" data-sid="${pE(s.id)}" aria-pressed="${this._sch && this._sch.id === s.id}">
        <b>${pE(s.name)}</b><span class="hint">${pE(s.summary)}</span>
        <span class="hint">${s.devices.length ? pE(s.devices.map((e) => devName[e] || e).join(", ")) : "not used by any device"}</span></button>`).join("")}</div>`
        : `<div class="hint">No own schedules yet. Devices follow the house schedule above, or a Home Assistant schedule chosen in their configuration.</div>`}
      <div class="tpl" style="margin-top:12px">What each device follows now</div>
      <div class="kv">${sp.devices.map((x) => `<span>${pE(x.name)}</span><b>${x.source === "own" ? pE(byId[x.schedule_id]?.name || "own schedule") : x.source === "ha_schedule" ? pE(x.ha_schedule) : SRC.occupancy}</b>`).join("") || "<span>No devices that use schedules.</span>"}</div>
      ${(sp.zone_warnings || []).map((w) => `<div class="hint warnline" style="margin-top:8px">⚠ ${pE(w)}</div>`).join("")}</div>`;
    let editor = `<div class="card"><div class="hint">Select a schedule or create a new one.</div></div>`;
    if (this._sch) {
      const S = this._sch;
      const hours = [...Array(24).keys()].map((i) => `<span class="sch-h" style="grid-column:${2 + i * 2} / span 2">${String(i).padStart(2, "0")}</span>`).join("");
      editor = `<div class="card tp${this._schDirty ? " dirty" : ""}" id="sched"><div class="hd"><label class="tpn"><span class="sr">Name</span><input type="text" id="schname" value="${pE(S.name)}" maxlength="40" placeholder="e.g. Living room weekdays" aria-label="Schedule name"></label></div>
        <div class="hint" style="margin-bottom:6px">Choose Awake or Sleep, then tap or drag across the 30-minute cells.</div>
        <div class="seg wrapseg" role="radiogroup" aria-label="Paint state">${[[true, "Awake · comfort"], [false, "Sleep · eco"]].map(([v, lab]) =>
          `<button type="button" data-spen="${v}" aria-pressed="${(this._schPen ?? true) === v}"><i class="sw" style="background:${SCOL(v)}"></i> ${lab}</button>`).join("")}</div>
        <div class="scw"><div class="scg" id="scg" role="grid" aria-label="Week schedule">
          <span></span>${hours}
          ${DAYS.map(([k, l]) => `<span class="scd">${l}</span>${S.cells[k].map((on, i) => `<i data-d="${k}" data-i="${i}" class="${i % 2 === 0 ? "hh" : ""}" style="background:${SCOL(on)}" title="${l} ${String(Math.floor(i / 2)).padStart(2, "0")}:${i % 2 ? "30" : "00"} – ${on ? "Awake (comfort)" : "Sleep (eco)"}"></i>`).join("")}`).join("")}
        </div></div>
        <div class="tzb"><button type="button" class="btn" data-c="wd">Copy Mon to Tue–Fri</button><button type="button" class="btn" data-c="all">Copy Mon to all days</button><button type="button" class="btn" data-c="clr">Clear</button></div>
        <div class="tps hint" id="schsum" aria-live="polite"></div>
        <div class="tpl">Used by</div>
        <div class="chips2">${sp.devices.map((x) => `<button type="button" class="chip3" data-dev="${pE(x.entry_id)}" aria-pressed="${S.devices.has(x.entry_id)}" title="${x.source === "own" && x.schedule_id !== S.id ? `now: ${pE(byId[x.schedule_id]?.name || "")}` : ""}">${pE(x.name)}</button>`).join("") || `<span class="hint">No heating, hot-water or switch devices.</span>`}</div>
        <div class="tzb"><button type="button" class="btn pri" id="schsave">Save</button><button type="button" class="btn" id="schundo">Undo changes</button>
          ${S.id ? `<button type="button" class="btn" id="schdel">Delete</button>` : ""}<span class="tpm hint" role="status" id="schmsg"></span></div></div>`;
    }
    box.innerHTML = list + editor;
    const msg = () => box.querySelector("#schmsg");
    const summary = () => {
      const el = box.querySelector("#schsum"); if (!el || !this._sch) return;
      const parts = DAYS.map(([k, l]) => {
        const b = toBlocks(this._sch.cells)[k];
        return b.length ? `${l} ${b.map(([a, z]) => `${String(Math.floor(a / 60)).padStart(2, "0")}:${String(a % 60).padStart(2, "0")}–${String(Math.floor(z / 60)).padStart(2, "0")}:${String(z % 60).padStart(2, "0")}`).join(", ")}` : null;
      }).filter(Boolean);
      el.textContent = parts.length ? parts.join(" · ") : "No time blocks – the devices would never be at comfort temperature.";
    };
    const dirty = () => { this._schDirty = true; box.querySelector("#sched")?.classList.add("dirty"); const m = msg(); if (m) m.textContent = "Not saved"; summary(); };
    const reset = () => { this._schDirty = false; this._schSig = null; };
    box.querySelectorAll("[data-sid]").forEach((b) => b.addEventListener("click", () => {
      const s = byId[b.dataset.sid];
      this._sch = { id: s.id, name: s.name, cells: toCells(s), devices: new Set(s.devices) };
      reset(); this._renderSchedules(this._data);
    }));
    box.querySelector("#schnew").addEventListener("click", () => {
      this._sch = { id: null, name: "", cells: toCells(null), devices: new Set() };
      reset(); this._renderSchedules(this._data); this._schDirty = true;
      box.querySelector("#schname")?.focus();
    });
    if (!this._sch) return;
    summary();
    box.querySelector("#schname").addEventListener("input", (ev) => { this._sch.name = ev.target.value; dirty(); });
    // paint: the first cell decides on/off for the whole stroke
    const grid = box.querySelector("#scg");
    let paint = null;
    const setCell = (el) => {
      if (!el || el.tagName !== "I" || !el.dataset.d) return;
      const k = el.dataset.d, i = Number(el.dataset.i);
      if (this._sch.cells[k][i] === paint) return;
      this._sch.cells[k][i] = paint; el.style.background = SCOL(paint); dirty();
    };
    box.querySelectorAll("[data-spen]").forEach((b) => b.addEventListener("click", () => {
      this._schPen = b.dataset.spen === "true";
      box.querySelectorAll("[data-spen]").forEach((x) => x.setAttribute("aria-pressed", x === b));
    }));
    grid.addEventListener("pointerdown", (ev) => {
      const el = ev.target; if (el.tagName !== "I") return;
      ev.preventDefault();
      paint = this._schPen ?? true;
      setCell(el);
    });
    grid.addEventListener("pointermove", (ev) => { if (paint === null) return; setCell(this.shadowRoot.elementFromPoint(ev.clientX, ev.clientY)); });
    const end = () => { paint = null; };
    grid.addEventListener("pointerup", end); grid.addEventListener("pointerleave", end); grid.addEventListener("pointercancel", end);
    box.querySelectorAll("[data-c]").forEach((b) => b.addEventListener("click", () => {
      const c = this._sch.cells, mon = c.mon.slice();
      if (b.dataset.c === "clr") DAYS.forEach(([k]) => { c[k] = Array(N).fill(false); });
      else DAYS.forEach(([k]) => { if (k !== "mon" && (b.dataset.c === "all" || !["sat", "sun"].includes(k))) c[k] = mon.slice(); });
      grid.querySelectorAll("i[data-d]").forEach((el) => { el.style.background = SCOL(c[el.dataset.d][Number(el.dataset.i)]); });
      dirty();
    }));
    box.querySelectorAll("[data-dev]").forEach((b) => b.addEventListener("click", () => {
      const on = b.getAttribute("aria-pressed") !== "true";
      b.setAttribute("aria-pressed", on);
      if (on) this._sch.devices.add(b.dataset.dev); else this._sch.devices.delete(b.dataset.dev);
      dirty();
    }));
    box.querySelector("#schundo").addEventListener("click", () => {
      const s = this._sch.id ? byId[this._sch.id] : null;
      this._sch = s ? { id: s.id, name: s.name, cells: toCells(s), devices: new Set(s.devices) } : null;
      reset(); this._renderSchedules(this._data);
    });
    const call = async (payload, done) => {
      const m = msg(); if (m) m.textContent = "Saving…";
      try {
        const res = await this._hass.callWS({ type: "power_controller/schedule", ...payload });
        this._data.schedules = res;
        if (payload.action === "save" && res.new_id) this._sch.id = res.new_id;
        if (payload.action === "delete") this._sch = null;
        reset(); this._say(done); this._renderSchedules(this._data);
        setTimeout(() => this._fetch(), 1500);
      } catch (err) { const m2 = msg(); if (m2) m2.textContent = `Not saved: ${err?.message || err}`; }
    };
    box.querySelector("#schsave").addEventListener("click", () => {
      const name = (this._sch.name || "").trim();
      if (!name) { msg().textContent = "Give the schedule a name."; return; }
      call({ action: "save", ...(this._sch.id ? { schedule_id: this._sch.id } : {}), name, days: toBlocks(this._sch.cells), devices: [...this._sch.devices] },
        `Schedule ${name} saved. Replanning.`);
    });
    box.querySelector("#schdel")?.addEventListener("click", (ev) => {
      const b = ev.currentTarget;
      if (b.dataset.sure !== "1") { b.dataset.sure = "1"; b.textContent = "Really delete?"; msg().textContent = "The devices go back to their Home Assistant schedule or the house schedule."; return; }
      call({ action: "delete", schedule_id: this._sch.id }, "Schedule deleted.");
    });
  }

  // ------------------------------------------------------------------ APPLIANCES
  _renderAppliances(d, box) {
    const list = d.appliances || [];
    if (!list.length) { box.innerHTML = `<div class="card"><div class="hint">No household appliances configured (Add → Household appliance).</div></div>`; return; }
    const SC = { running: ["Running", "ok"], delayed: ["Delayed start", "info"], finished: ["Finished", "mut"], idle: ["Off / ready", "mut"] };
    box.innerHTML = list.map((a) => {
      const st = SC[a.state_class] || SC.idle;
      const cur = (a.programs || []).find((p) => p.program === a.program);
      const fk = cur ? cur.kwh : a.default_kwh, fd = cur ? cur.duration_h : a.default_duration_h;
      const roles = Object.entries(a.roles || {}).map(([k, v]) => `<span>${pE(k.replace(/_/g, " "))}</span><b>${pE(v)}</b>`).join("");
      // register rows + the current program and named programs that have not run yet (so a code like
      // "22" can be given a name before it is learned)
      const names = a.names || {};
      const known = new Set((a.programs || []).map((p) => p.program));
      const extra = [...new Set([a.program, ...Object.keys(names)].filter((k) => k && !known.has(k)))]
        .map((k) => ({ program: k, name: names[k] || k, named: !!names[k], runs: 0, kwh: null, duration_h: null, last_kwh: null, pending: true }));
      const nameIn = (p) => `<input type="text" class="pname" data-name="${pE(p.program)}" value="${pE(names[p.program] || "")}" placeholder="${pE(p.name || p.program)}" maxlength="60" aria-label="Name for program ${pE(p.program)}">`;
      const rows = [...(a.programs || []), ...extra].map((p) => `<tr><td>${nameIn(p)}<small class="pcode">${pE(p.program)}${p.manual ? " · manual" : ""}${p.pending ? " · not learned yet" : ""}</small></td><td class="num">${p.runs}</td>
        <td class="num">${p.pending ? "–" : `${p.kwh_guess ? "≈ " : ""}${pF(p.kwh, 2)}`}</td><td class="num">${p.pending ? "–" : pF(p.duration_h, 2)}</td><td class="num">${p.last_kwh === null || p.last_kwh === undefined ? "–" : pF(p.last_kwh, 2)}</td>
        <td>${p.pending ? "" : `<button type="button" class="ab" data-del="${pE(p.program)}" aria-label="Delete ${pE(p.program)}">✕</button>`}</td></tr>`).join("");
      return `<div class="card ap" data-dev="${pE(a.device_id)}">
        <div class="hd"><div><h2>${pE(a.name)}</h2><div class="hint">${a.program ? pE(a.program_name || a.program) + " · " : ""}${pE(a.state || "–")}${a.running ? ` · this run so far ${pF(a.run_kwh_so_far, 2)} kWh` : ""}</div></div><span class="chip c-${st[1]}">${st[0]}</span></div>
        ${a.has_power_sensor ? "" : a.energy_counter ? `<div class="hint" style="margin-bottom:8px">No power sensor – the energy comes from the machine's own counter.</div>`
          : `<div class="hint warnt" style="margin-bottom:8px">No power sensor – ${a.can_start ? "only the time of each program is learned, and the energy (≈) is the default value" : "the register cannot learn"}. Choose one under Configure (it may belong to another device, e.g. a smart plug).</div>`}
        <div class="hint" style="margin-bottom:4px">Type a name to replace a code (e.g. “22” → “Cotton 40”); it is saved when you leave the field.</div>
        <table class="aptab"><thead><tr><th>Program · your name</th><th class="num">Runs</th><th class="num">kWh</th><th class="num">Hours</th><th class="num">Last kWh</th><th></th></tr></thead>
        <tbody>${rows || `<tr><td colspan="6" class="hint">No program learned yet. Until then ${pF(a.default_kwh, 2)} kWh over ${pF(a.default_duration_h, 1)} h is assumed.</td></tr>`}</tbody></table>
        <details class="tzm"><summary>Add / adjust a program manually</summary>
          <div class="tzr">
            <label class="sf"><span>Program (exact key as reported)</span><span class="sc2"><input type="text" data-f="prog" value="${pE(a.program || "")}" style="width:170px"></span></label>
            <label class="sf"><span>Your name (optional)</span><span class="sc2"><input type="text" data-f="pname" value="${pE(names[a.program] || "")}" maxlength="60" style="width:170px"></span></label>
            <label class="sf"><span>Energy per run</span><span class="sc2"><input type="number" step="0.05" min="0" max="50" data-f="kwh" value="${pF(fk, 2)}"><span class="u">kWh</span></span></label>
            <label class="sf"><span>Duration</span><span class="sc2"><input type="number" step="0.05" min="0.05" max="24" data-f="dur" value="${pF(fd, 2)}"><span class="u">h</span></span></label>
          </div>
          <div class="tzb"><button type="button" class="btn pri" data-a="set">Save program</button><button type="button" class="btn" data-a="reset">Reset register</button></div>
        </details>
        <details class="tzm"><summary>Entities used</summary><div class="kv">${roles || '<span class="hint">none found – choose the device or the entities under Configure</span>'}</div></details>
      </div>`;
    }).join("");
    const names_ = (dev) => (list.find((x) => x.device_id === dev) || {}).names || {};
    box.querySelectorAll(".ap").forEach((card) => {
      const dev = card.dataset.dev;
      card.querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", () => {
        if (!confirm(`Delete ${b.dataset.del} from the register?`)) return;
        this._call("power_controller", "appliance_program", { device_id: dev, action: "delete", program: b.dataset.del });
      }));
      card.querySelectorAll("[data-a]").forEach((b) => b.addEventListener("click", () => {
        if (b.dataset.a === "reset") {
          if (!confirm("Reset the whole program register?")) return;
          this._call("power_controller", "appliance_program", { device_id: dev, action: "reset" }); return;
        }
        const prog = card.querySelector("[data-f=prog]").value.trim(), kwh = Number(card.querySelector("[data-f=kwh]").value), dur = Number(card.querySelector("[data-f=dur]").value);
        if (!prog || !(kwh >= 0) || !(dur > 0)) { this._say("Enter program, kWh and duration"); return; }
        const pname = card.querySelector("[data-f=pname]").value.trim();
        this._call("power_controller", "appliance_program", { device_id: dev, action: "set", program: prog, kwh, duration_h: dur, name: pname });
        this._say(`Program ${pname || prog} saved`);
      }));
      card.querySelectorAll("[data-name]").forEach((inp) => {
        const save = () => {
          const prog = inp.dataset.name, name = inp.value.trim();
          if (name === (names_(dev)[prog] || "")) return;
          this._call("power_controller", "appliance_program", { device_id: dev, action: "name", program: prog, name });
          this._say(name ? `${prog} is now shown as ${name}` : `Name for ${prog} removed`);
        };
        inp.addEventListener("change", save);
        inp.addEventListener("keydown", (ev) => { if (ev.key === "Enter") { ev.preventDefault(); inp.blur(); } });
      });
    });
  }

  // ------------------------------------------------------------------ HOT-WATER MODELS
  _renderHotwater(d, box) {
    const tanks = d.hotwater_models || [];
    if (!tanks.length) { box.innerHTML = `<div class="card"><div class="hint">No water heaters configured.</div></div>`; return; }
    const ST = { learning: ["Learning", "info"], settling: ["Settling", "warn"], stable: ["Stable", "ok"], manual: ["Manual values", "mut"], no_model: ["Not learning", "mut"] };
    const H = PCP_HW_HELP;
    const fact = (lbl, help, val, sub = "") => `<div class="tf"><span>${lbl}${this._help(help)}</span><b>${val}</b>${sub ? `<small>${sub}</small>` : ""}</div>`;
    const prof = (a, b) => {
      const mx = Math.max(0.05, ...a, ...b), W = 300, Ht = 70, bw = W / 24;
      let o = "";
      for (let h = 0; h < 24; h++) {
        const ha = (a[h] / mx) * (Ht - 12), hb = (b[h] / mx) * (Ht - 12);
        o += `<rect x="${h * bw + 1}" y="${Ht - 10 - ha}" width="${bw / 2 - 1}" height="${Math.max(0.5, ha)}" fill="var(--pc-c4)"/>`;
        o += `<rect x="${h * bw + bw / 2}" y="${Ht - 10 - hb}" width="${bw / 2 - 1}" height="${Math.max(0.5, hb)}" fill="var(--pc-grid)"/>`;
        if (h % 6 === 0) o += `<text x="${h * bw}" y="${Ht}" class="tx">${String(h).padStart(2, "0")}</text>`;
      }
      return `<svg viewBox="0 0 ${W} ${Ht + 2}" class="hwp" role="img" aria-label="Hot water use per hour">${o}</svg>`;
    };
    box.innerHTML = tanks.map((t) => {
      if (t.status === "no_model") {
        return `<div class="card"><div class="hd"><h2>${pE(t.name)}</h2><span class="chip c-mut">Not learning</span></div>
          <div class="hint">Learning needs both a water temperature sensor ${t.has_temp_sensor ? "✓" : "✗"} and a power sensor ${t.has_power_sensor ? "✓" : "✗"} on this device (Configure). Until then the planner uses the fixed defaults.</div></div>`;
      }
      const st = ST[t.status] || ST.learning;
      const loss = t.loss_w_per_c === null || t.loss_w_per_c === undefined ? `${pF(t.loss_w_per_c_default, 1)} W/°C` : `${pF(t.loss_w_per_c, 1)} W/°C`;
      return `<div class="card hw" data-dev="${pE(t.device_id)}">
        <div class="hd"><div><h2>${pE(t.name)}</h2><div class="hint">${pF(t.volume_l, 0)} l · ${pF(t.capacity_kwh_per_c, 2)} kWh/°C${t.water_temp !== null ? ` · <span${this._mi(t.water_entity)}>now ${pF(t.water_temp, 1)} °C</span>` : ""}</div></div><span class="chip c-${st[1]}">${st[0]}</span></div>
        <div class="tfs">
          ${fact("Standby loss", H.loss, loss, t.loss_w_per_c === null ? "default (not learned yet)" : `default ${pF(t.loss_w_per_c_default, 1)} W/°C`)}
          ${fact("Loss per day", H.lossday, `${pF(t.loss_kwh_per_day_at_65, 2)} kWh`, "at 65 °C")}
          ${fact("Cooling", H.cool, `${pF(t.cooling_c_per_h_at_65, 2)} °C/h`, "at 65 °C, no tapping")}
          ${fact("Heat-up", H.heat, t.heatup_c_per_h === null ? "–" : `${pF(t.heatup_c_per_h, 1)} °C/h`, "with the element on")}
          ${fact("Use, workday", H.use, `${pF(t.daily_use_workday_kwh, 1)} kWh`, `${t.days_workday} days learned`)}
          ${fact("Use, day off", H.use, `${pF(t.daily_use_dayoff_kwh, 1)} kWh`, `${t.days_dayoff} days learned`)}
          ${fact("Learned from", H.samples, `${t.samples} steps`, `${t.quiet_samples} quiet · ${t.skipped} skipped${t.last_update ? ` · last ${pHH(new Date(t.last_update))}` : ""}`)}
        </div>
        ${prof(t.profile_workday || [], t.profile_dayoff || [])}
        <div class="legend static"><span class="lg static"><span class="sw" style="background:var(--pc-c4)"></span>Workday kWh/h</span><span class="lg static"><span class="sw" style="background:var(--pc-grid)"></span>Day off kWh/h</span><span class="hint" style="align-self:center">learned hot-water use per hour</span></div>
        <details class="tzm"><summary>Adjust manually / reset</summary>
          <div class="hint" style="margin:6px 0 10px">Manual values replace the learned ones and pause learning. The daily use scales the learned hourly profile. Reset starts learning again from the defaults.</div>
          <div class="tzr">
            <label class="sf"><span>Standby loss${this._help(H.loss)}</span><span class="sc2"><input type="number" step="0.1" min="0.1" max="50" data-f="loss" value="${pF(t.loss_w_per_c ?? t.loss_w_per_c_default, 1)}"><span class="u">W/°C</span></span></label>
            <label class="sf"><span>Daily use${this._help(H.use)}</span><span class="sc2"><input type="number" step="0.5" min="0" max="100" data-f="use" value="${pF(t.daily_use_workday_kwh, 1)}"><span class="u">kWh</span></span></label>
          </div>
          <div class="tzb"><button type="button" class="btn pri" data-a="set">Apply manual values</button>
            <button type="button" class="btn" data-a="${t.frozen ? "unfreeze" : "freeze"}">${t.frozen ? "Resume learning" : "Pause learning"}</button>
            <button type="button" class="btn" data-a="reset">Reset</button></div>
        </details></div>`;
    }).join("");
    box.querySelectorAll(".hw").forEach((card) => {
      const dev = card.dataset.dev;
      card.querySelectorAll("[data-a]").forEach((b) => b.addEventListener("click", () => {
        const a = b.dataset.a, data = { device_id: dev, action: a };
        if (a === "reset" && !confirm("Reset the learned hot-water model?")) return;
        if (a === "set") {
          const loss = Number(card.querySelector("[data-f=loss]").value), use = Number(card.querySelector("[data-f=use]").value);
          if (!(loss > 0) || !(use >= 0)) { this._say("Enter valid values"); return; }
          Object.assign(data, { loss_w_per_c: loss, daily_kwh: use, freeze: true });
        }
        this._call("power_controller", "hotwater_model", data);
        this._say(`Hot-water model: ${a}`);
      }));
    });
    this._bindHelp(box);
  }

  // ------------------------------------------------------------------ DOORS BETWEEN ZONES (2.23.0)
  // 2.25.0: one searchable list of every door / window sensor – for each: not used, an outdoor opening
  // of a zone, or a door between two zones (was a free-text field for the inner doors only)
  _renderDoors(d, box) {
    const zones = d.thermal_zones || [];
    const sig = JSON.stringify([d.inner_doors, d.eco_hold_off, zones.map((z) => [z.zone_id, z.name, z.window_sensors])]);
    if (sig !== this._drSig && !this._drDirty) {
      this._drSig = sig;
      const st = {};
      zones.forEach((z) => (z.window_sensors || []).forEach((e) => { if (!st[e]) st[e] = { role: "out", zone: z.zone_id, zones: ["", ""] }; }));
      (d.inner_doors || []).forEach((x) => { st[x.sensor] = { role: "in", zone: "", zones: [x.zones[0] || "", x.zones[1] || ""] }; });
      const off = new Set(d.eco_hold_off || []);
      Object.entries(st).forEach(([e, v]) => { v.hold = !off.has(e); });
      this._drState = st;
    } else if (box.firstElementChild) return;
    const S = this._drState || {};
    const hs = this._hass.states, ents = this._hass.entities || {}, devs = this._hass.devices || {}, areas = this._hass.areas || {};
    const area = (e) => { const en = ents[e]; const aid = en?.area_id || devs[en?.device_id]?.area_id; return aid ? areas[aid]?.name || "" : ""; };
    const nm = (e) => hs[e]?.attributes?.friendly_name || e;
    const OPEN = ["door", "window", "opening", "garage_door"];
    const zname = (id) => zones.find((z) => z.zone_id === id)?.name || id;
    box.innerHTML = `<div class="hd"><div><h2>Doors and windows</h2><div class="hint">Choose for each sensor what it is.
        <b>Outdoor</b> – a window or door to the outside of one zone: open → learning pauses, and (ticked) the heaters are held at eco after the
        eco-hold delay (Settings → General → Heater mode &amp; fan). Untick a window you leave open for airing. <b>Between two zones</b> – an inner door:
        open with about the same temperature on both sides (within 1 °C) learning goes on; with a larger difference it pauses in both zones.</div></div>
        <span class="hint" id="drcount"></span></div>
      <div class="drtool"><input type="search" id="drq" placeholder="Search name, area or entity id…" aria-label="Search sensors" value="${pE(this._drQ || "")}">
        <div class="seg" role="group" aria-label="Show">${[["all", "All"], ["used", "In use"], ["free", "Not used"]].map(([k, l]) =>
          `<button type="button" data-drf="${k}" aria-pressed="${(this._drF || "all") === k}">${l}</button>`).join("")}</div>
        <label class="drh"><input type="checkbox" id="drall" ${this._drAll ? "checked" : ""}><span>Also other binary sensors</span></label></div>
      <div id="drlist" class="drlist"></div>
      <div class="tzb"><button type="button" class="btn pri" id="drsave">Save</button><button type="button" class="btn" id="drundo">Undo changes</button>
        <span class="hint" role="status" id="drmsg">${this._drDirty ? "Unsaved changes" : ""}</span></div>`;
    const list = box.querySelector("#drlist");
    const draw = () => {
      const q = (this._drQ || "").trim().toLowerCase(), f = this._drF || "all";
      const cand = Object.keys(hs).filter((e) => e.startsWith("binary_sensor.") && (this._drAll || OPEN.includes(hs[e].attributes.device_class) || S[e]));
      Object.keys(S).forEach((e) => { if (!cand.includes(e)) cand.push(e); });
      const used = (e) => S[e] && S[e].role !== "none";
      const rows = cand.filter((e) => (f === "all" || (f === "used") === !!used(e))
          && (!q || `${nm(e)} ${e} ${area(e)}`.toLowerCase().includes(q)))
        .sort((x, y) => (used(y) - used(x)) || area(x).localeCompare(area(y)) || nm(x).localeCompare(nm(y)));
      box.querySelector("#drcount").textContent = `${cand.filter(used).length} in use · ${cand.length} sensors`;
      const zopt = (v, ph) => `<option value="">${ph}</option>${zones.map((z) => `<option value="${pE(z.zone_id)}" ${z.zone_id === v ? "selected" : ""}>${pE(z.name)}</option>`).join("")}`;
      list.innerHTML = rows.map((e) => {
        const v = S[e] || { role: "none", zone: "", zones: ["", ""], hold: true };
        const role = v.role === "out" ? `out:${v.zone}` : v.role;
        const on = hs[e]?.state === "on", un = !hs[e] || ["unavailable", "unknown"].includes(hs[e].state);
        const dc = hs[e]?.attributes?.device_class;
        return `<div class="drrow${v.role !== "none" ? " use" : ""}" data-e="${pE(e)}">
          <div class="drn"><b>${pE(nm(e))}</b><small>${pE(area(e) || "no area")} · ${pE(e)}${dc && !OPEN.includes(dc) ? ` · ${pE(dc)}` : ""}</small></div>
          <span class="chip ${un ? "c-mut" : on ? "c-warn" : "c-ok"}">${un ? "unavailable" : on ? "open" : "closed"}</span>
          <select data-role aria-label="What ${pE(nm(e))} is"><option value="none" ${role === "none" ? "selected" : ""}>Not used</option>
            <optgroup label="Outdoor window / door of">${zones.map((z) => `<option value="out:${pE(z.zone_id)}" ${role === `out:${z.zone_id}` ? "selected" : ""}>${pE(z.name)}</option>`).join("")}</optgroup>
            <option value="in" ${role === "in" ? "selected" : ""}>Door between two zones</option></select>
          <div class="drx">${v.role === "in" ? `<select data-z="0" aria-label="First zone">${zopt(v.zones[0], "– zone –")}</select><span class="hint">and</span><select data-z="1" aria-label="Second zone">${zopt(v.zones[1], "– zone –")}</select>`
            : v.role === "out" ? `<label class="drh"><input type="checkbox" data-hold ${v.hold !== false ? "checked" : ""}><span>Eco hold when open</span></label>` : ""}</div></div>`;
      }).join("") || `<div class="hint">No sensors match${q ? ` “${pE(q)}”` : ""}.${this._drAll ? "" : " Tick <i>Also other binary sensors</i> to see sensors without the door / window type."}</div>`;
      const dirty = () => { this._drDirty = true; box.querySelector("#drmsg").textContent = "Unsaved changes"; };
      list.querySelectorAll(".drrow").forEach((row) => {
        const e = row.dataset.e, cur = () => (S[e] = S[e] || { role: "none", zone: "", zones: ["", ""], hold: true });
        row.querySelector("[data-role]").addEventListener("change", (ev) => {
          const v = cur(), val = ev.target.value;
          if (val.startsWith("out:")) { v.role = "out"; v.zone = val.slice(4); } else { v.role = val; v.zone = ""; }
          dirty(); draw();
        });
        row.querySelectorAll("[data-z]").forEach((sel) => sel.addEventListener("change", () => { cur().zones[Number(sel.dataset.z)] = sel.value; dirty(); }));
        row.querySelector("[data-hold]")?.addEventListener("change", (ev) => { cur().hold = ev.target.checked; dirty(); });
      });
    };
    draw();
    box.querySelector("#drq").addEventListener("input", (ev) => { this._drQ = ev.target.value; draw(); });
    box.querySelectorAll("[data-drf]").forEach((b) => b.addEventListener("click", () => {
      this._drF = b.dataset.drf; box.querySelectorAll("[data-drf]").forEach((x) => x.setAttribute("aria-pressed", String(x === b))); draw();
    }));
    box.querySelector("#drall").addEventListener("change", (ev) => { this._drAll = ev.target.checked; draw(); });
    box.querySelector("#drundo").addEventListener("click", () => { this._drDirty = false; this._drSig = null; box.innerHTML = ""; this._renderDoors(this._data, box); });
    box.querySelector("#drsave").addEventListener("click", async () => {
      const msg = box.querySelector("#drmsg");
      const bad = Object.entries(S).filter(([, v]) => v.role === "in" && (!v.zones[0] || !v.zones[1] || v.zones[0] === v.zones[1]));
      if (bad.length) { msg.textContent = `Choose two different zones for: ${bad.map(([e]) => nm(e)).join(", ")}`; return; }
      const outer = Object.fromEntries(zones.map((z) => [z.zone_id, Object.entries(S).filter(([, v]) => v.role === "out" && v.zone === z.zone_id).map(([e]) => e)]));
      const doors = Object.entries(S).filter(([, v]) => v.role === "in").map(([e, v]) => ({ sensor: e, zones: v.zones }));
      const off = Object.entries(S).filter(([, v]) => v.role === "out" && v.hold === false).map(([e]) => e);
      try {
        const res = await this._hass.callWS({ type: "power_controller/doors", doors, eco_hold_off: off, outer });
        this._data.inner_doors = res.doors; this._data.eco_hold_off = res.eco_hold_off;
        zones.forEach((z) => { z.window_sensors = outer[z.zone_id]; });
        this._drDirty = false; this._drSig = null; box.innerHTML = "";
        this._renderDoors(this._data, box);
        box.querySelector("#drmsg").textContent = `Saved: ${Object.values(outer).flat().length} outdoor, ${res.doors.length} between zones.`;
        this._say("Doors and windows saved");
      } catch (err) { msg.textContent = `Not saved: ${err?.message || err}`; }
    });
  }

  // ------------------------------------------------------------------ THERMAL MODELS
  _renderThermal(d, box) {
    const zones = d.thermal_zones || [];
    if (!zones.length) { box.innerHTML = `<div class="card"><div class="hint">No thermal zones yet.</div></div>`; return; }
    const ST = { learning: ["Learning", "info"], settling: ["Settling", "warn"], stable: ["Stable", "ok"], manual: ["Manual values", "mut"], unreliable: ["Unreliable", "warn"] };
    const H = PCP_THERMAL_HELP;
    const fact = (lbl, help, val, sub = "", id = null) => `<div class="tf"><span>${lbl}${this._help(help)}</span><b${this._mi(id)}>${val}</b>${sub ? `<small>${sub}</small>` : ""}</div>`;
    // 2.23.1: draw again only when something changed (a redraw every 10 s moved the page and closed open sections)
    const sig = JSON.stringify([zones, box.clientWidth, Math.floor(Date.now() / 900e3)]);
    if (sig === this._tzSig && box.isConnected && box.firstElementChild) return;
    this._tzSig = sig;
    box.innerHTML = zones.map((z, zi) => {
      const st = ST[z.status] || ST.learning;
      const devs = z.devices.length ? z.devices.map((x) => `${pE(x.name)} <small>(${x.heater_kind === "stepless" ? "stepless" : "on/off"}, ×${pF(x.heating_coefficient, 1)}${pN(x.cop_now) !== null ? `, COP ${pF(x.cop_now, 1)} now` : ""}${pN(x.floor_now) !== null ? `, its own floor sensor ${pF(x.floor_now, 1)} °C${pN(x.floor_hold_kw) !== null ? `, about ${pF(x.floor_hold_kw, 2)} kW to hold it` : ""}` : ""})</small>`).join(" · ") + (z.floor ? ` · <b>floor heating</b> <small>(model of the floor; it gives its heat to the room air)</small>` : "") : `<span class="hint">no heating devices in this zone</span>`;
      const seed = z.seed || {};
      const chg = (cur, base) => { const c = pN(cur), b = pN(base); if (c === null || !b) return ""; const p = (c / b - 1) * 100; return Math.abs(p) < 1 ? "= start value" : `${p > 0 ? "+" : ""}${p.toFixed(0)} % vs. start`; };
      return `<div class="card tz" data-zone="${pE(z.zone_id)}">
        <div class="hd"><div><h2>${pE(z.name)}</h2><div class="hint">${pE(z.zone_id)} · ${pF(z.area_m2, 0)} m² · ${pE(z.insulation)}
          · ${(z.outer_sensors || []).length ? `${z.outer_sensors.length} outdoor window/door sensor${z.outer_sensors.length > 1 ? "s" : ""}` : "no outdoor window sensor"}
          · ${(z.inner_doors || []).length ? `inner door${z.inner_doors.length > 1 ? "s" : ""} to ${pE(z.inner_doors.map((x) => x.neighbour_name).join(", "))}` : "no inner doors"}
          ${z.learning_block ? `<br><b>${pE(z.learning_block)} – learning paused</b>` : (z.inner_doors || []).some((x) => x.open) ? "<br>Inner door open, about the same temperature on both sides – learning goes on" : ""}
          ${z.window_hold ? "<br><b>Window open – heaters held at eco</b>" : ""}</div></div>
          <span class="chip c-${st[1]}">${st[0]}</span></div>
        <div class="hint" style="margin-bottom:10px">Heating: ${devs}</div>
        ${z.status === "unreliable" ? `<div class="hint" role="alert" style="margin-bottom:10px;color:var(--warning-color,#b45309)"><b>Not trusted:</b> a learned value is stuck at its limit, or many times away from the start value – the room temperature does not follow the heating as the model expects. The plan uses the start values meanwhile. Check that the room sensor measures the air (not a floor sensor held by the thermostat) and that the heater's power is known (power sensor, or heating/idle from the device); then reset.</div>` : ""}
        <div class="tfs">
          ${z.floor ? fact("Floor now", H.room, z.room_temp === null ? "–" : `${pF(z.room_temp, 1)} °C`, z.air_temp === null || z.air_temp === undefined ? "air: no sensor – 20 °C assumed" : `<span${this._mi(z.air_entity)}>air ${pF(z.air_temp, 1)} °C</span>`, z.room_entity)
            : fact("Room now", H.room, z.room_temp === null ? "–" : `${pF(z.room_temp, 1)} °C`, "", z.room_entity)}
          ${fact("Heat loss", H.loss, `${pF(z.heat_loss_w_per_c, 0)} W/°C`, chg(z.heat_loss_w_per_c, seed.heat_loss_w_per_c))}
          ${fact("Heat capacity", H.cap, `${pF(z.heat_capacity_kwh_per_c, 2)} kWh/°C`, chg(z.heat_capacity_kwh_per_c, seed.heat_capacity_kwh_per_c))}
          ${fact("Time constant", H.tau, `${pF(z.time_constant_h, 0)} h`, `start ${pF(seed.time_constant_h, 0)} h`)}
          ${z.floor ? fact("Floor 7 °C above air", H.hold, `${pF((pN(z.heat_loss_w_per_c) ?? 0) * 7 / 1000, 2)} kW`, "e.g. floor 28 °C, air 21 °C")
            : fact("To hold 21 °C", H.hold, `${pF(z.power_21_at_0_kw, 2)} kW`, `at 0 °C · ${pF(z.power_21_at_minus10_kw, 2)} kW at −10 °C`)}
          ${z.floor ? fact("Without heat, 2 h", H.cool, `−${pF(7 * (1 - Math.pow(1 - Math.min(0.95, pN(z.beta) ?? 0), 2)), 1)} °C`, "floor 7 °C above the air")
            : fact("Without heat, 2 h", H.cool, `−${pF(z.cooling_2h_c, 1)} °C`, "from 21 °C at 0 °C outside")}
          ${fact("Warm-up margin", H.warm, `${z.warmup_margin_min || 0} min`, "learned at each comfort start")}
          ${fact("Prediction error", H.err, z.err_ema_c === null ? "–" : `${pF(z.err_ema_c, 2)} °C`, "typical per 15-min step")}
          ${fact("Learned from", H.samples, `${z.samples} steps`, `${z.skipped} skipped${z.last_update ? ` · last ${pDay(new Date(z.last_update))} ${pHH(new Date(z.last_update))}` : ""}`)}
        </div>
        <div class="chartw"><svg id="svg-tz-${zi}" role="img" aria-label="Learning history"></svg></div>
        <div class="legend static"><span class="lg static"><span class="sw" style="background:var(--pc-c4)"></span>Heat loss W/°C</span><span class="lg static"><span class="sw" style="background:var(--pc-grid)"></span>Time constant h</span><span class="hint" style="align-self:center">last 7 days, one point per hour</span></div>
        <details class="tzm"><summary>Adjust manually / reset</summary>
          <div class="hint" style="margin:6px 0 10px">Manual values replace the learned ones and pause learning (you can resume learning later). Reset goes back to the start values from area and insulation and starts learning again.</div>
          <div class="tzr">
            <label class="sf"><span>Heat capacity${this._help(H.cap)}</span><span class="sc2"><input type="number" step="0.05" min="0.05" max="100" data-f="cap" value="${pF(z.heat_capacity_kwh_per_c, 2)}"><span class="u">kWh/°C</span></span></label>
            <label class="sf"><span>Heat loss${this._help(H.loss)}</span><span class="sc2"><input type="number" step="1" min="1" max="2000" data-f="loss" value="${pF(z.heat_loss_w_per_c, 0)}"><span class="u">W/°C</span></span></label>
          </div>
          <div class="tzb"><button type="button" class="btn pri" data-a="set">Apply manual values</button>
            <button type="button" class="btn" data-a="${z.frozen ? "unfreeze" : "freeze"}">${z.frozen ? "Resume learning" : "Pause learning"}</button>
            <button type="button" class="btn" data-a="reset">Reset to start values</button></div>
        </details></div>`;
    }).join("");
    zones.forEach((z, zi) => {
      const hist = z.history || [], svg = this.shadowRoot.getElementById(`svg-tz-${zi}`);
      if (!svg) return;
      const pts = (k) => hist.map((h) => [new Date(h[0]).getTime(), pN(h[k])]);
      const t1 = Date.now(), t0 = t1 - 7 * 86400e3;
      if (hist.length < 2) {
        svg.style.display = "none";
        if (!svg.nextElementSibling?.classList?.contains("nohist")) svg.insertAdjacentHTML("afterend", `<div class="hint nohist">Not enough history yet – the model learns every 15 minutes while the window is closed and there is something to learn from (heating, or a clear indoor–outdoor difference).</div>`);
        return;
      }
      pcTsChart(svg, this._w(`svg-tz-${zi}`), { t0, t1, height: 150, yLabel: "W/°C", yrLabel: "h", tickEveryMs: 86400e3,
        series: [{ name: "loss", color: "var(--pc-c4)", points: pts(1), width: 1.6 }, { name: "tau", color: "var(--pc-grid)", axis: "r", points: pts(2), width: 1.2 }] });
    });
    box.querySelectorAll(".tz").forEach((card) => {
      const zid = card.dataset.zone;
      card.querySelectorAll("[data-a]").forEach((b) => b.addEventListener("click", () => {
        const a = b.dataset.a, data = { zone_id: zid, action: a };
        if (a === "reset" && !confirm("Reset the learned model for this zone to the start values?")) return;
        if (a === "set") {
          const cap = Number(card.querySelector("[data-f=cap]").value), loss = Number(card.querySelector("[data-f=loss]").value);
          if (!(cap > 0) || !(loss > 0)) { this._say("Enter positive values"); return; }
          Object.assign(data, { heat_capacity_kwh_per_c: cap, heat_loss_w_per_c: loss, freeze: true });
        }
        this._call("power_controller", "thermal_model", data);
        this._say(`Thermal model ${zid}: ${a}`);
      }));
    });
    this._bindHelp(box);
  }

  // ------------------------------------------------------------------ PLAN
  _renderPlan(d) {
    if (!d) return;
    const r = this.shadowRoot, n = Math.min(this._horizon, 72 - d.plan.index_now);
    const lg = r.getElementById("lg-pl");
    lg.innerHTML = `<span class="lg static"><span class="sw" style="background:var(--pc-base)"></span>Baseload</span>`
      + this._stackOrder(d).map((x) => `<button type="button" class="lg" data-id="${x.entry_id}" aria-pressed="${!this._hidden[x.entry_id]}"><span class="sw" style="background:${this._color(x.i)};opacity:${x.forecast_only ? 0.45 : 1}"></span>${x.forecast_only ? `${pE(x.name)} · forecast` : `#${x.plan_priority} ${pE(x.name)}`}</button>`).join("")
      + `<span class="lg static"><span class="sw ln" style="border-color:var(--primary-text-color)"></span>Price</span><span class="hint" style="align-self:center">Stacked bottom-up: baseload, not controlled, then priority 1, 2, …</span>`;
    lg.querySelectorAll("button").forEach((b) => b.addEventListener("click", () => { this._hidden[b.dataset.id] = !this._hidden[b.dataset.id]; this._renderPlan(this._data); }));
    const s = this._planSeries(d, n);
    const g = pcBarChart(r.getElementById("svg-pl"), this._w("cw-pl"), { view: this._zoom["svg-pl"], n, times: s.times, bars: s.bars, height: this._fsH("svg-pl", 290), yLabel: "kWh/h", yrLabel: "NOK/kWh",
      cap: { values: s.times.map((_, t) => s.at(d.plan.hour_cap_72h, t)), label: "hour allowance" },
      lines: [{ name: "price", color: "var(--primary-text-color)", values: s.times.map((_, t) => s.at(d.plan.price_72h, t)), axis: "r", step: true }] });
    this._geo.pl = { ...g, html: this._planTip(d, s) };
    this._renderOccupancy(d);
    this._renderPva(d);
  }

  _renderOccupancy(d) {
    const r = this.shadowRoot, labels = d.occupancy_labels || {}, sel = d.occupancy_selected, ent = d.entities?.occupancy_select;
    const away = d.mode === "Away";
    r.getElementById("occsel").innerHTML = `<div class="occsel"><div class="hint">Selector (now)${away ? " · <b>ignored while Mode is Away</b>" : ""}</div>
      <div class="seg wrapseg" role="group" aria-label="Occupancy now">${Object.entries(labels).map(([key, lab]) =>
        `<button type="button" data-occ="${pE(lab)}" aria-pressed="${sel === key}" ${ent ? "" : "disabled"}><i class="sw" style="background:${PCP_OCC[key][1]}"></i> ${pE(lab)}</button>`).join("")}</div>
      <div class="hint">Schedule says <b>${pE((PCP_OCC[d.occupancy_scheduled] || ["–"])[0])}</b> · effective now <b>${pE((PCP_OCC[d.occupancy] || ["–"])[0])}</b></div></div>`;
    r.querySelectorAll("#occsel [data-occ]").forEach((b) => b.addEventListener("click", () => {
      this._call("select", "select_option", { entity_id: ent, option: b.dataset.occ }); this._say(`Occupancy set to ${b.dataset.occ}. Replanning.`);
    }));
    const nowD = new Date(d.now), nowMin = nowD.getHours() * 60 + nowD.getMinutes();
    r.getElementById("occ").innerHTML = d.occupancy_days.map((day, i) => {
      const dt = new Date(`${day.date}T12:00:00`);
      const lbl = `${i === 0 ? "Today" : i === 1 ? "Tomorrow" : dt.toLocaleDateString(undefined, { weekday: "long" })} · ${dt.toLocaleDateString(undefined, { day: "numeric", month: "short" })}`;
      const seg = day.quarters.map((q) => `<i style="background:${(PCP_OCC[q] || ["", "#888"])[1]}"></i>`).join("");
      const tog = day.holiday ? `<span class="hint">Public holiday / day off – like Sunday</span>` : day.switch
        ? `<button type="button" class="tg" role="switch" data-sw="${pE(day.switch)}" aria-checked="${day.home_office}">Home office<span class="k"></span></button>`
        : `<span class="hint">${day.home_office ? "Home office" : day.workday ? "Workday" : "Weekend"}</span>`;
      return `<div class="occ"><div class="t"><b>${lbl}</b>${tog}</div><div class="band">${seg}${i === 0 ? `<span class="now" style="left:${nowMin / 1440 * 100}%"></span>` : ""}</div>${i === 6 || i === 0 ? `<div class="ticks"><span>00</span><span>06</span><span>12</span><span>18</span><span>24</span></div>` : ""}</div>`;
    }).join("");
    r.querySelectorAll("#occ [data-sw]").forEach((b) => b.addEventListener("click", () => {
      b.setAttribute("aria-checked", b.getAttribute("aria-checked") !== "true");
      this._call("switch", "toggle", { entity_id: b.dataset.sw }); this._say("Home office changed. Replanning.");
    }));
  }

  _renderPva(d) {
    const r = this.shadowRoot, h = (d.plan_history || []).slice(-168);
    const times = h.map((x) => new Date(x.ts));
    if (!h.length) {
      r.getElementById("svg-pva").innerHTML = ""; r.getElementById("pva").textContent = "no finished hours recorded yet";
      return;
    }
    const act = h.map((x) => x.actual_kwh), pl = h.map((x) => x.planned_kwh);
    const g = pcBarChart(r.getElementById("svg-pva"), this._w("cw-pva"), { view: this._zoom["svg-pva"], n: h.length, times, height: this._fsH("svg-pva", 230), yLabel: "kWh/h",
      bars: [{ id: "a", name: "Measured", color: "var(--pc-meas)", values: act }],
      lines: [{ name: "Planned", color: "var(--warning-color)", values: pl, step: true, width: 1.4 }] });
    this._geo.pva = { ...g, html: (t) => `<b>${pDay(times[t])} ${pHH(times[t])}</b><div class="r"><span>Measured</span><b class="num">${pF(act[t])} kWh</b></div><div class="r"><span>Planned</span><span class="num">${pF(pl[t])} kWh</span></div>` };
    const sa = act.reduce((a, b) => a + b, 0), sp = pl.reduce((a, b) => a + b, 0);
    const mae = act.reduce((a, v, i) => a + Math.abs(v - pl[i]), 0) / act.length;
    r.getElementById("pva").textContent = `${h.length} h · measured ${sa.toFixed(0)} kWh vs planned ${sp.toFixed(0)} kWh · mean error ${mae.toFixed(2)} kWh/h`;
  }

  // ------------------------------------------------------------------ DISTRIBUTION (live flow)
  _renderDistribution(d) {
    const r = this.shadowRoot, f = d.flow || {};
    this._renderFlow(d, f);
    // phases
    let worst = "ok";
    r.getElementById("ph").innerHTML = pPh(d).map((ph) => {
      const p = d.phases[ph] || {}; const rated = pN(p.rated_a) || 1; const pc = (pN(p.amps) ?? 0) / rated * 100;
      if (p.state === "limiting") worst = "limiting"; else if (p.state === "accepting" && worst === "ok") worst = "accepting";
      const col = pc > 100 ? "var(--error-color)" : pc > 85 ? "var(--warning-color)" : "var(--primary-color)";
      return `<div class="ph"><div class="t"><span><b>${ph}</b> <span class="hint">· ${pE(pOver(p, p.rated_a))}</span></span><span class="num hint"${this._mi(d.history_entities?.currents?.[ph])}>${pF(p.amps, 1)} / ${pF(rated, 0)} A</span></div><div class="bar" style="height:10px"><i style="width:${Math.min(100, pc)}%;background:${col}"></i></div></div>`;
    }).join("");
    r.getElementById("phchip").innerHTML = worst === "ok" ? `<span class="chip c-ok">All phases OK</span>` : worst === "accepting" ? `<span class="chip c-warn">Accepting overload</span>` : `<span class="chip c-bad">Limiting</span>`;
    // decisions
    r.getElementById("dtab").innerHTML = `<div class="dt h"><span>Device · reason</span><span>Status</span><span class="num">Grant kW</span><span class="num">Live kW</span><span class="num" title="Part of the grant this device does not use and lends to others">Lent out kW</span></div>` +
      d.devices.map((x, i) => {
        const st = PCP_STATUS[x.committed ? x.ui_status : "manual"] || PCP_STATUS.waiting;
        const lent = pN(x.lent_kw) ?? 0;
        const why = x.committed && x.dist_note ? pE(x.dist_note) : x.committed ? ({ blocked: "planned, no capacity left", "not planned": "not planned this hour" }[x.dist_reason] || (x.ui_status === "lent" ? "reserved but idle → lent" : lent > 0 ? "unused part lent to others" : x.ui_status === "priority_now" ? "priority now" : "has planned power")) : (x.has_power_sensor === false ? "not controlled – no power sensor, forecast used" : "not controlled – measured load");
        return `<div class="dt"><span><i class="sw" style="background:${this._color(i)}"></i> ${pE(x.name)}<small>${why} · #${x.dist_priority}</small></span><span><span class="chip c-${st[1]}"${x.committed ? this._mi(x.entities?.pc_status) : ""}>${st[0]}</span></span>
          <span class="num">${x.committed ? pF(x.allocated_kw) : "–"}</span><span class="num">${x.committed || x.has_power_sensor !== false ? `<span${this._mi(this._powerId(x))}>${pF(x.live_kw)}</span>` : "n/a"}</span><span class="num${lent > 0 ? " lentv" : ""}">${lent > 0 ? pF(lent) : "–"}</span></div>`;
      }).join("");
  }

  _renderFlow(d, f) {
    const r = this.shadowRoot, svg = r.getElementById("svg-flow"), W = Math.max(300, this._w("cw-flow")), wide = W >= 760;
    const tl = f.tariff_limiter || {}, gl = f.grid_limiter || {}, dist = f.distribution || {}, oa = f.overload || {};
    const rated = gl.rated_a || {};
    const oaWorst = pPh(d).some((ph) => oa[ph]?.state === "limiting") ? "var(--error-color)"
      : pPh(d).some((ph) => oa[ph]?.state === "accepting") ? "var(--warning-color)" : "var(--pc-c3)";
    const chain = [
      { key: "grid", title: "Grid", lines: [`${pF(f.grid_kw)} kW`, `${pPh(d).map((ph) => `${ph} ${pF(f.phase_a?.[ph], 1)}`).join(" · ")} A`], c: "var(--pc-meas)" },
      { key: "gl", title: "Grid limiter", lines: [`${pF(rated.L1, 0)} A ${d.grid_system === "it_1ph" ? "(single-phase L1-L2)" : "per phase"}`, `internal ${pF(gl.internal_a, 0)} · external ${gl.external_a ? pF(gl.external_a, 0) : "–"} A`, `binding: ${gl.binding || "internal"}`], c: "var(--pc-c3)" },
      { key: "tl", title: "Tariff limiter", lines: [`${pF(tl.energy_this_hour_kwh)} / ${pF(tl.hour_allowance_kwh)} kWh this hour`, `limit now ${pF(tl.limit_now_kw)} kW`, tl.safe_mode ? (d.kpi.safe_mode_sensor_ok ? "SAFE MODE until the end of the hour" : "SAFE MODE (grid sensor stale)") : ""], c: tl.safe_mode ? "var(--error-color)" : "var(--pc-c3)" },
      { key: "oa", title: "Overload acceptance", lines: pPh(d).map((ph) => `${ph} ${{ accepting: "tolerated", limiting: "limiting" }[oa[ph]?.state] || "OK"} · reserve ${pF(oa[ph]?.budget_pct, 0)} %`), c: oaWorst },
      { key: "dist", title: "Distribution", lines: [`budget ${pF(dist.budget_kw)} · other loads ${pF(dist.uncontrolled_kw)} kW`, `reserved ${pF(dist.reserved_kw)} · lent ${pF(dist.lent_kw)} kW`, `unused ${pF(dist.unused_kw)} kW`], c: "var(--pc-c2)" },
    ];
    // 2.13.1: right half top-down = Baseload, then the devices that are NOT controlled (each fed
    // straight from the grid, dashed), then the controlled devices fed from Distribution.
    const side = [
      { key: "base", title: "Baseload", lines: [`${pF(f.baseload_kw)} kW`, "not controllable · from the grid"], c: "var(--pc-link)" },
    ];
    const devs = d.devices.map((x, i) => ({ ...x, i }));
    const devs1 = devs.filter((x) => x.committed), devs0 = devs.filter((x) => !x.committed);
    const boxes = {}; let s = "", H;
    const kwOf = (x) => (x.power_source === "measured" || x.power_source === "measured_current" ? pN(x.live_kw) ?? 0 : null);
    if (wide) {
      const half = W / 2, pad = 10, gapX = 70, colW = Math.min(300, half - gapX / 2 - pad - 20);
      const cx = pad, bh = 70, vgap = 22;
      chain.forEach((b, i) => { boxes[b.key] = { x: cx, y: 8 + i * (bh + vgap), w: colW, h: bh, ...b }; });
      const dx = half + gapX / 2, dw = W - dx - 120, dh = 58, dgap = 14;
      boxes.base = { x: dx, y: 8, w: dw, h: 54, ...side[0] };
      let yu = 8 + 54 + dgap;
      devs0.forEach((x) => { boxes[x.entry_id] = { x: dx, y: yu, w: dw, h: dh }; yu += dh + dgap; });
      const chainH = 8 + chain.length * (bh + vgap);
      const y0 = Math.max(yu + (devs0.length ? 12 : 4), boxes.dist.y + boxes.dist.h / 2 - (devs1.length * (dh + dgap)) / 2);
      devs1.forEach((x, i) => { boxes[x.entry_id] = { x: dx, y: y0 + i * (dh + dgap), w: dw, h: dh }; });
      H = Math.max(chainH, y0 + devs1.length * (dh + dgap)) + 10;
      for (let i = 0; i < chain.length - 1; i++) {
        const a = boxes[chain[i].key], b = boxes[chain[i + 1].key];
        s += `<line x1="${a.x + a.w / 2}" y1="${a.y + a.h}" x2="${b.x + b.w / 2}" y2="${b.y - 3}" class="fl" marker-end="url(#ah)"/>`;
      }
      // grid -> baseload (solid) and grid -> each device that is not controlled (dashed);
      // they bend early in the gap, the distribution arrows bend late, so they stay apart
      const g = boxes.grid, gx = g.x + g.w, gy = g.y + g.h / 2, gm = gx + (dx - gx) * 0.35;
      const feed = (b, dashed, kw) => {
        const ty = b.y + b.h / 2;
        s += `<path d="M${gx},${gy} C${gm},${gy} ${gm},${ty} ${b.x - 4},${ty}" fill="none" stroke="var(--pc-link)" stroke-width="${1.5 + Math.min(5, (kw || 0) * 1.2)}"${dashed ? ' stroke-dasharray="4 3"' : ""} marker-end="url(#ah)"/>`;
        if (kw !== null && kw > 0.01) s += `<text x="${b.x - 8}" y="${ty - 6}" text-anchor="end" class="tx b">${pF(kw, 1)} kW</text>`;
      };
      feed(boxes.base, false, pN(f.baseload_kw));
      devs0.forEach((x) => feed(boxes[x.entry_id], true, kwOf(x)));
      // distribution -> controlled devices: leave the right edge of the box, fan out in the gap
      const db = boxes.dist, sx = db.x + db.w, sy = db.y + db.h / 2, mid = sx + (dx - sx) * 0.65;
      devs1.forEach((x) => {
        const b = boxes[x.entry_id], ty = b.y + b.h / 2, kw = pN(x.allocated_kw) ?? 0;
        const st = PCP_STATUS[x.ui_status] || PCP_STATUS.waiting;
        const col = { ok: "var(--success-color)", info: "var(--info-color, var(--primary-color))", warn: "var(--warning-color)", bad: "var(--error-color)", mut: "var(--secondary-text-color)" }[st[1]];
        s += `<path d="M${sx},${sy} C${mid},${sy} ${mid},${ty} ${b.x - 4},${ty}" fill="none" style="stroke:${col};stroke-opacity:${st[1] === "mut" ? 0.55 : 0.9}" stroke-width="${1 + Math.min(8, kw * 1.4)}" ${kw > 0 ? "" : 'stroke-dasharray="3 3"'} marker-end="url(#ah)"/>`;
        if (kw > 0) s += `<text x="${b.x - 8}" y="${ty - 6}" text-anchor="end" class="tx b">${pF(kw, 1)} kW</text>`;
      });
      // lending device -> device: arcs on the free right side of the device column
      const ex = dx + dw;
      for (const e of f.edges || []) {
        if (!e.from) continue;
        const a = boxes[e.from], b = boxes[e.to]; if (!a || !b) continue;
        const y1 = a.y + a.h / 2, y2 = b.y + b.h / 2, bulge = ex + 30 + Math.min(40, Math.abs(y2 - y1) / 4);
        s += `<path d="M${ex},${y1} C${bulge},${y1} ${bulge},${y2} ${ex + 4},${y2}" fill="none" style="stroke:var(--info-color, var(--primary-color))" stroke-width="2" stroke-dasharray="5 4" marker-end="url(#ahl)"/>`;
        s += `<text x="${bulge + 4}" y="${(y1 + y2) / 2 + 4}" class="tx b">lends ${pF(e.kw, 1)} kW</text>`;
      }
    } else {
      // narrow: Grid, then (fed from the grid via the left rail) Baseload and the devices that are
      // not controlled, then the limiter chain (its first arrow runs in the right gutter) and the
      // controlled devices fed from Distribution.
      const bw = W - 20, rail = 24, gut = W - 24, ix = 40, iw = bw - 64; let y = 8;
      const chainY = {};
      boxes.grid = { x: 10, y, w: bw, h: 78, ...chain[0] }; y += 78 + 18;
      boxes.base = { x: ix, y, w: iw, h: 58, ...side[0] }; y += 58 + 12;
      devs0.forEach((x) => { boxes[x.entry_id] = { x: ix, y, w: iw, h: 66 }; y += 66 + 12; });
      y += 10;
      chain.slice(1).forEach((b) => { boxes[b.key] = { x: 10, y, w: bw, h: 78, ...b }; chainY[b.key] = y; y += 78 + 22; });
      devs1.forEach((x) => { boxes[x.entry_id] = { x: ix, y, w: iw, h: 70 }; y += 70 + 14; });
      H = y + 6;
      const g = boxes.grid, fed = [boxes.base, ...devs0.map((x) => boxes[x.entry_id])];
      const lastFed = fed[fed.length - 1];
      s += `<line x1="${rail}" y1="${g.y + g.h}" x2="${rail}" y2="${lastFed.y + lastFed.h / 2}" stroke="var(--pc-link)" stroke-width="1.5" stroke-dasharray="4 3"/>`;
      fed.forEach((b, j) => { s += `<line x1="${rail}" y1="${b.y + b.h / 2}" x2="${b.x - 2}" y2="${b.y + b.h / 2}" stroke="var(--pc-link)" stroke-width="1.5"${j ? ' stroke-dasharray="4 3"' : ""} marker-end="url(#ah)"/>`; });
      s += `<line x1="${gut}" y1="${g.y + g.h}" x2="${gut}" y2="${boxes.gl.y - 2}" class="fl" marker-end="url(#ah)"/>`;
      for (let i = 1; i < chain.length - 1; i++) {
        const a = boxes[chain[i].key], b = boxes[chain[i + 1].key];
        s += `<line x1="${a.x + a.w / 2}" y1="${a.y + a.h}" x2="${b.x + b.w / 2}" y2="${b.y - 2}" class="fl" marker-end="url(#ah)"/>`;
      }
      const db = boxes.dist;
      if (devs1.length) { const last = boxes[devs1[devs1.length - 1].entry_id]; s += `<line x1="${rail}" y1="${db.y + db.h}" x2="${rail}" y2="${last.y + last.h / 2}" class="fl"/>`; }
      devs1.forEach((x) => {
        const b = boxes[x.entry_id], kw = pN(x.allocated_kw) ?? 0;
        s += `<line x1="${rail}" y1="${b.y + b.h / 2}" x2="${b.x - 2}" y2="${b.y + b.h / 2}" style="stroke:var(--secondary-text-color);stroke-opacity:${kw > 0 ? 0.9 : 0.55}" stroke-width="${1 + Math.min(6, kw)}"${kw > 0 ? "" : ' stroke-dasharray="3 3"'} marker-end="url(#ah)"/>`;
      });
      for (const e of f.edges || []) {
        if (!e.from) continue;
        const a = boxes[e.from], b = boxes[e.to]; if (!a || !b) continue;
        const x1 = a.x + a.w, y1 = a.y + a.h / 2, y2 = b.y + b.h / 2, cx2 = x1 + 18;
        s += `<path d="M${x1},${y1} C${cx2},${y1} ${cx2},${y2} ${x1 + 2},${y2}" fill="none" style="stroke:var(--info-color, var(--primary-color))" stroke-width="2" stroke-dasharray="5 4" marker-end="url(#ahl)"/>`;
      }
    }
    // boxes last, so no line is drawn on top of a box
    const fit = (t, w, px) => { const n = Math.max(4, Math.floor((w - 20) / px)); t = String(t || ""); return t.length > n ? `${t.slice(0, n - 1)}…` : t; };
    const boxSvg = (b, title, lines, color, id) => `<g${this._mi(id)}><rect x="${b.x}" y="${b.y}" width="${b.w}" height="${b.h}" rx="10" class="bx"/><rect x="${b.x}" y="${b.y}" width="4" height="${b.h}" rx="2" fill="${color}"/>
      <text x="${b.x + 12}" y="${b.y + 18}" class="bt"><title>${pE(title)}</title>${pE(fit(title, b.w, 7.6))}</text>${lines.filter(Boolean).map((l, i) => `<text x="${b.x + 12}" y="${b.y + 35 + i * 14}" class="bl">${pE(fit(l, b.w, 6.4))}</text>`).join("")}</g>`;
    let bx = "";
    const mi = { grid: d.history_entities?.grid_power, tl: d.tile_entities?.energy_this_hour };      // 2.30.3
    for (const b of [...chain, ...side]) bx += boxSvg(boxes[b.key], b.title, b.lines, b.c, mi[b.key]);
    devs.forEach((x) => {
      const b = boxes[x.entry_id], st = PCP_STATUS[x.committed ? x.ui_status : "manual"] || PCP_STATUS.waiting;
      bx += boxSvg(b, x.name, [`${st[0]} · ${pLive(x)}`, x.committed ? `#${x.dist_priority}${pN(x.lent_kw) > 0 ? ` · lends ${pF(x.lent_kw, 1)} kW` : ""}` : "from the grid · counted as load"], this._color(x.i), this._powerId(x));
    });
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`); svg.setAttribute("height", H);
    svg.innerHTML = `<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="9" markerHeight="9" markerUnits="userSpaceOnUse" orient="auto-start-reverse"><path d="M0,0L10,5L0,10z" style="fill:var(--secondary-text-color)"/></marker>
      <marker id="ahl" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="9" markerHeight="9" markerUnits="userSpaceOnUse" orient="auto-start-reverse"><path d="M0,0L10,5L0,10z" style="fill:var(--info-color, var(--primary-color))"/></marker></defs>${s}${bx}`;
    r.getElementById("flowt").textContent = `updated ${pHH(new Date(d.now))}${d.urgent ? " · urgent: reductions sent at once" : ""}`;
  }

  _renderCards(d) {
    const box = this.shadowRoot.getElementById("cards");
    if (!customElements.get("power-controller-object-card") && !this._cardImport) {
      // same URL as the globally injected card -> module cache, executed once
      this._cardImport = import(`./power-controller-object-card.js?v=${PCP_VERSION}`).then(() => this._renderCards(this._data)).catch(() => {});
    }
    const ids = d.devices.map((x) => x.entity_id || x.entities?.plan).filter(Boolean);
    if (!customElements.get("power-controller-object-card")) {
      box.innerHTML = `<div class="hint">The object card script is not loaded (reload the browser).</div>`; return;
    }
    // rebuild only when the device list really changes (a rebuild empties the page and scrolls it)
    const key = d.devices.map((x) => `${x.entry_id}:${x.device_type}:${x.entities?.plan || ""}`).join("|");
    if (this._cardKey !== key) {
      box.innerHTML = ""; this._cards = {};
      // grouped by type (2.15.0): each group is a framed block with its heading and its own masonry
      // columns; small groups sit side by side in a row, so the page stays compact AND it is clear
      // which group a card belongs to
      const GROUPS = [["climate_heating", "Heating", "mdi:radiator"], ["ev_charger", "EV charging", "mdi:ev-station"],
        ["appliance", "Appliances", "mdi:washing-machine"], ["simple_appliance", "Appliances", "mdi:washing-machine"],
        ["climate_hotwater", "Hot water", "mdi:water-boiler"], ["switch", "Switches", "mdi:toggle-switch-outline"],
        ["pipe_heating", "Frost protection", "mdi:pipe"]];
      const titleOf = (x) => (GROUPS.find(([t]) => t === x.device_type) || [null, "Other"])[1];
      const iconOf = (t) => (GROUPS.find(([, g]) => g === t) || [null, null, "mdi:devices"])[2];
      const groups = [];
      [...new Set(GROUPS.map(([, t]) => t)), "Other"].forEach((title) => {
        const cards = d.devices.filter((x) => x.entities?.plan && titleOf(x) === title).map((x) => {
          const c = document.createElement("power-controller-object-card");
          c.setConfig({ entity: x.entities.plan }); c.hass = this._hass; this._cards[x.entry_id] = c;
          return c;
        });
        if (cards.length) groups.push({ title, icon: iconOf(title), cards });
      });
      const items = groups;
      this._cardItems = items;
      this._cardKey = key;
      this._masN = 0;
      this._layoutCards();
      setTimeout(() => this._layoutCards(true), 700);      // once more when the cards have their real height
      if (!this._masRO && window.ResizeObserver) {
        this._masRO = new ResizeObserver(() => this._layoutCards());
        this._masRO.observe(box);
      }
    }
    if (!ids.length) box.innerHTML = `<div class="hint">No devices yet.</div>`;
  }

  /* masonry: cards in order, each into the shortest column – no empty space below short cards.
     Re-laid out only when the device list or the number of columns changes (or once after the
     first render), never on value updates, so cards do not move while you use them. */
  _layoutCards(force = false) {
    const box = this.shadowRoot.getElementById("cards"), groups = this._cardItems;
    if (!box || !groups || !groups.length) return;
    const width = box.clientWidth;
    if (!width) return;                                   // page hidden: lay out when it is shown
    const gap = 14, n = Math.max(1, Math.floor((width + gap) / (340 + gap)));
    if (n === this._masN && !force) return;
    this._masN = n;
    const wrap = document.createElement("div");
    wrap.className = "dgrid";
    // full-width groups first (in their order), then the small ones packed side by side
    const ordered = [...groups.filter((g) => g.cards.length >= n), ...groups.filter((g) => g.cards.length < n)];
    ordered.forEach((g) => {
      const k = Math.min(n, g.cards.length);
      const sec = document.createElement("section");
      sec.className = "dgrp";
      sec.style.width = `calc((100% - ${(n - 1) * gap}px) * ${k / n} + ${(k - 1) * gap}px)`;
      sec.innerHTML = `<h3 class="dgh"><ha-icon icon="${g.icon}"></ha-icon>${pE(g.title)}<span>${g.cards.length}</span></h3>`;
      const mas = document.createElement("div");
      mas.className = "dmas";
      const cols = [...Array(k)].map(() => { const c = document.createElement("div"); c.className = "dcol"; mas.appendChild(c); return c; });
      sec.appendChild(mas);
      wrap.appendChild(sec);
      const h = Array(k).fill(0);
      g.cards.forEach((el) => {
        const j = h.indexOf(Math.min(...h));
        cols[j].appendChild(el);
        h[j] += (el.offsetHeight || 200) + gap;
      });
    });
    box.replaceChildren(wrap);
  }

  // ------------------------------------------------------------------ priorities
  _prioKey() { return this._ptype === "plan" ? "plan_priority" : "dist_priority"; }
  _loadOrder() {
    const k = this._prioKey();
    this._order = (this._data?.devices || []).slice().sort((a, b) => a[k] - b[k]).map((x) => x.entry_id);
  }
  _dirty() {
    const k = this._prioKey(), by = Object.fromEntries((this._data?.devices || []).map((x) => [x.entry_id, x]));
    return (this._order || []).some((id, i) => by[id] && by[id][k] !== i + 1);
  }
  _renderPrio() {
    const r = this.shadowRoot, d = this._data;
    if (!d) return;
    if (!this._order || this._order.length !== d.devices.length) this._loadOrder();
    const k = this._prioKey(), by = Object.fromEntries(d.devices.map((x, i) => [x.entry_id, { ...x, i }]));
    r.getElementById("prh").textContent = this._ptype === "plan" ? "Planning: whose comfort/energy need weighs most in the 72-hour plan" : "Distribution: who gets power first in real time when capacity is short";
    r.getElementById("pol").innerHTML = this._order.map((id, i) => {
      const x = by[id]; const st = PCP_STATUS[x.committed ? x.ui_status : "manual"] || PCP_STATUS.waiting;
      return `<li class="pr${x[k] !== i + 1 ? " moved" : ""}" draggable="true" data-id="${id}"><span class="hdl" aria-hidden="true">⠿</span><span class="prio">${i + 1}</span>
        <i class="sw" style="background:${this._color(x.i)}"></i><span class="pn2">${pE(x.name)}<small>${PCP_TYPE[x.device_type] || ""}</small></span><span class="chip c-${st[1]} x">${st[0]}</span>
        <button type="button" class="ab" data-mv="-1" aria-label="Move ${pE(x.name)} up" ${i === 0 ? "disabled" : ""}>↑</button><button type="button" class="ab" data-mv="1" aria-label="Move ${pE(x.name)} down" ${i === this._order.length - 1 ? "disabled" : ""}>↓</button></li>`;
    }).join("");
    const dirty = this._dirty();
    r.getElementById("apply").disabled = !dirty; r.getElementById("reset").disabled = !dirty;
    const ch = r.getElementById("dirty"); ch.textContent = dirty ? "Unsaved changes" : "No changes"; ch.className = `chip ${dirty ? "c-warn" : "c-mut"}`;
    r.getElementById("yaml").textContent = `action: power_controller.set_priorities\ndata:\n  target: ${this._target()}\n  ordered_entry_ids:\n${this._order.map((id) => `    - ${id}  # ${by[id].name}`).join("\n")}`;
  }
  _target() { return this._both ? "both" : this._ptype === "plan" ? "plan" : "distribution"; }
  _bindPrioList() {
    const r = this.shadowRoot, pl = r.getElementById("pol");
    pl.addEventListener("click", (e) => {
      const b = e.target.closest("[data-mv]"); if (!b) return;
      const i = this._order.indexOf(b.closest("li").dataset.id), j = i + Number(b.dataset.mv);
      if (j < 0 || j >= this._order.length) return;
      [this._order[i], this._order[j]] = [this._order[j], this._order[i]]; this._renderPrio();
      (r.querySelector(`#pol li:nth-child(${j + 1}) [data-mv="${b.dataset.mv}"]`) || r.querySelector(`#pol li:nth-child(${j + 1}) [data-mv]`))?.focus();
    });
    let dragId = null;
    pl.addEventListener("dragstart", (e) => { const li = e.target.closest("li"); if (!li) return; dragId = li.dataset.id; li.classList.add("drag"); e.dataTransfer.effectAllowed = "move"; try { e.dataTransfer.setData("text/plain", dragId); } catch (_) { /* */ } });
    pl.addEventListener("dragover", (e) => {
      if (!dragId) return; e.preventDefault();
      const li = e.target.closest("li"); if (!li || li.dataset.id === dragId) return;
      const from = this._order.indexOf(dragId), to = this._order.indexOf(li.dataset.id);
      this._order.splice(from, 1); this._order.splice(to, 0, dragId); this._renderPrio();
      r.querySelector(`#pol li[data-id="${dragId}"]`)?.classList.add("drag");
    });
    pl.addEventListener("dragend", () => { dragId = null; this._renderPrio(); });
  }
  async _applyPrio() {
    const r = this.shadowRoot;
    await this._call("power_controller", "set_priorities", { ordered_entry_ids: this._order, target: this._target() });
    r.getElementById("toast").textContent = `✓ Priorities applied (${this._target()}) – the plan is being recalculated.`;
    (this._data?.devices || []).forEach((x) => {
      const i = this._order.indexOf(x.entry_id) + 1;
      if (this._both || this._ptype === "plan") x.plan_priority = i;
      if (this._both || this._ptype === "dist") x.dist_priority = i;
    });
    this._renderPrio();
  }


  _css() {
    return `<style>
    :host{display:block;min-height:100%;
      /* 2.25.0 chart series + neutrals: crisp, one set for light and one for dark (used in both styles) */
      --pc-c0:#1E6FD9;--pc-c1:#E3870E;--pc-c2:#23975A;--pc-c3:#7A52CC;--pc-c4:#0F9C8E;--pc-c5:#C2367A;--pc-c6:#B8900F;--pc-c7:#3A8FD0;--pc-c8:#B5523B;--pc-c9:#4F5FB8;
      --pc-base:#C3BBAE;--pc-base2:#DAD4C9;--pc-meas:#6B7380;--pc-grid:#A39B8F;--pc-fc:#C98A1B;--pc-link:#8C95A3;
      --pc-l1:#1E6FD9;--pc-l2:#E3870E;--pc-l3:#0F9C8E;--pc-v1:#7FA9E8;--pc-v2:#EDB66A;--pc-v3:#6CC4BA;
      --pc-font:var(--ha-font-family-body, Roboto, system-ui, sans-serif);--pc-side:var(--sidebar-background-color, var(--card-background-color));
      --pc-soft:color-mix(in srgb, var(--primary-text-color) 6%, transparent);--pc-sel:color-mix(in srgb, var(--primary-text-color) 8%, transparent);--pc-r:var(--ha-card-border-radius, 12px);
      background:var(--primary-background-color);color:var(--primary-text-color);font-family:var(--pc-font)}
    :host([dark]){--pc-c0:#4DA3FF;--pc-c1:#F5A43A;--pc-c2:#45C47F;--pc-c3:#A688F5;--pc-c4:#3CC9BA;--pc-c5:#F06AA8;--pc-c6:#E6C14A;--pc-c7:#7CC4F2;--pc-c8:#E5866F;--pc-c9:#8E9BEA;
      --pc-base:#4B5058;--pc-base2:#3A3E44;--pc-meas:#8C95A3;--pc-grid:#6F6A63;--pc-fc:#E0AE4F;--pc-link:#6B7380;
      --pc-l1:#4DA3FF;--pc-l2:#F5A43A;--pc-l3:#3CC9BA;--pc-v1:#2F6DB5;--pc-v2:#A86E22;--pc-v3:#23877D}
    /* Nordic style: own tokens mapped onto the Home Assistant variables the page uses (also reach the device cards) */
    :host([nordic]){--primary-background-color:#F4F2EE;--card-background-color:#FBFAF8;--ha-card-background:#FBFAF8;--primary-text-color:#1C2024;--secondary-text-color:#5B6067;
      --disabled-text-color:#9A9EA4;--divider-color:#E3DFD7;--primary-color:#365F78;--accent-color:#365F78;--text-primary-color:#FBFAF8;--success-color:#2E7D4F;
      --warning-color:#A35F00;--error-color:#C0392B;--info-color:#1E6FD9;--ha-card-border-color:#E3DFD7;--ha-card-border-width:1px;--ha-card-box-shadow:none;
      --ha-card-border-radius:14px;--pc-side:#EEEBE5;--pc-font:"PC Inter", Inter, system-ui, sans-serif;letter-spacing:-.006em;font-feature-settings:"cv11"}
    :host([nordic][dark]){--primary-background-color:#111315;--card-background-color:#16181B;--ha-card-background:#16181B;--primary-text-color:#ECE8E1;--secondary-text-color:#ABA69D;
      --disabled-text-color:#6F6B65;--divider-color:#25282C;--primary-color:#8DB3C9;--accent-color:#8DB3C9;--text-primary-color:#111315;--success-color:#45C47F;
      --warning-color:#F5A43A;--error-color:#FF6B5C;--info-color:#4DA3FF;--ha-card-border-color:#25282C;--pc-side:#0C0E10}
    *{box-sizing:border-box}
    /* frame: left menu + page; phones get a bottom menu */
    .app{display:flex;min-height:100vh}
    .side{position:sticky;top:0;height:100vh;flex:0 0 248px;display:flex;flex-direction:column;padding:22px 14px 14px;background:var(--pc-side);border-right:1px solid var(--divider-color);overflow-y:auto}
    :host([collapsed]) .side{flex-basis:72px;padding-inline:10px}
    :host([collapsed]) .bt,:host([collapsed]) .nv span,:host([collapsed]) .nv small,:host([collapsed]) .nsub{display:none}
    .brand{display:flex;align-items:center;gap:12px;padding:0 6px 26px}
    .logo{width:34px;height:34px;border-radius:50%;border:1.5px solid var(--primary-text-color);color:var(--primary-text-color);display:grid;place-items:center;flex:none;--mdc-icon-size:18px}
    .bt b{display:block;font-size:15px;font-weight:600;letter-spacing:-.02em}.bt small{display:block;font-size:11px;letter-spacing:.12em;text-transform:uppercase;color:var(--secondary-text-color);margin-top:3px}
    .navl{display:flex;flex-direction:column;gap:2px}
    .nv,.mi2{display:flex;align-items:center;gap:14px;width:100%;min-height:44px;border:0;border-radius:8px;padding:0 12px;background:transparent;color:var(--secondary-text-color);font:inherit;font-size:14px;cursor:pointer;text-align:left;--mdc-icon-size:20px;transition:background .2s,color .2s}
    .nv:hover,.mi2:hover{background:var(--pc-soft);color:var(--primary-text-color)}
    .nv[aria-current=page],.mi2[aria-current=page]{background:var(--pc-sel);color:var(--primary-text-color);font-weight:500}
    .nv[aria-current=page]::after{content:"";width:5px;height:5px;border-radius:50%;background:var(--primary-color);margin-left:auto;flex:none}
    :host([collapsed]) .nv{justify-content:center;padding:0}:host([collapsed]) .nv::after{display:none}
    .nsub{display:flex;flex-direction:column;padding:2px 0 8px}
    .nsb{min-height:34px;border:0;background:none;border-radius:6px;padding:0 12px 0 46px;text-align:left;font:inherit;font-size:13px;color:var(--secondary-text-color);cursor:pointer}
    .nsb:hover{color:var(--primary-text-color)}.nsb[aria-current=page]{color:var(--primary-text-color);font-weight:500}
    .grow{flex:1;min-height:24px}
    .nv.col{font-size:13px;border-top:1px solid var(--divider-color);border-radius:0;margin-top:8px}.nv.col small{margin-left:auto;font-size:12.5px}
    .main{flex:1;min-width:0;padding:34px 48px 56px;max-width:1500px;margin:0 auto}
    .phd{position:relative;z-index:5;display:flex;flex-wrap:wrap;align-items:flex-end;gap:18px;padding-bottom:22px;border-bottom:1px solid var(--divider-color)}
    .ttl{flex:1;min-width:0}.hmenu{align-self:flex-start;margin:-8px 0 0 -10px}
    .lbl{font-size:12px;font-weight:500;letter-spacing:.12em;text-transform:uppercase;color:var(--secondary-text-color)}
    h1{font-size:32px;font-weight:300;letter-spacing:-.035em;margin:10px 0 0;line-height:1.1}
    .psum{font-size:14px;color:var(--secondary-text-color);margin-top:8px}
    .hctl{display:flex;flex-direction:column;align-items:flex-end;gap:10px}.hrow{display:flex;flex-wrap:wrap;gap:10px}
    .hrow:not(:has(.dd:not([hidden]))){display:none}.dd{position:relative}
    .chipb{display:inline-flex;align-items:center;gap:9px;min-height:42px;padding:0 12px 0 16px;border-radius:999px;border:1px solid var(--divider-color);background:var(--card-background-color);color:var(--primary-text-color);font:inherit;font-size:13px;cursor:pointer;--mdc-icon-size:16px;transition:border-color .2s}
    .chipb:hover{border-color:var(--secondary-text-color)}.chipb .lbl{font-size:11px}.chipb b{font-weight:500}.chipb ha-icon{color:var(--secondary-text-color)}.chipb.ign{opacity:.55}.chipb .dot{margin:0}
    .pop{position:absolute;right:0;top:calc(100% + 8px);width:min(360px,92vw);z-index:30;background:var(--card-background-color);border:1px solid var(--divider-color);border-radius:14px;padding:8px;box-shadow:0 20px 50px rgba(0,0,0,.16)}
    .pph{padding:10px 12px 8px}.pph .hint{margin-top:6px;line-height:1.45}
    .opt{display:flex;align-items:flex-start;gap:12px;width:100%;min-height:44px;border:0;background:transparent;border-radius:8px;padding:10px 12px;font:inherit;color:var(--primary-text-color);text-align:left;cursor:pointer;--mdc-icon-size:18px}
    .opt:hover{background:var(--pc-soft)}.opt:disabled{opacity:.5;cursor:default}.opt .dot{margin:6px 0 0;flex:none}
    .opt>span{flex:1;min-width:0}.opt b{display:block;font-size:14px;font-weight:500}.opt small{display:block;font-size:13px;line-height:1.45;color:var(--secondary-text-color);margin-top:2px}
    .opt ha-icon{visibility:hidden;color:var(--primary-color);flex:none}.opt[aria-pressed=true] ha-icon{visibility:visible}
    .pft{border-top:1px solid var(--divider-color);margin:6px 4px 0;padding:10px 8px 4px;font-size:13px;line-height:1.45;color:var(--secondary-text-color);display:flex;flex-direction:column;gap:6px}.pft b{color:var(--primary-text-color);font-weight:500}
    .pwarn{padding:8px 10px;border-radius:8px;background:color-mix(in srgb, var(--warning-color) 12%, transparent);color:var(--primary-text-color)}
    .ptimes{border-top:1px solid var(--divider-color);margin:6px 4px 0;padding:12px 8px 6px;display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:12px}
    .ptf{display:flex;flex-direction:column;gap:6px;font-size:13px;color:var(--secondary-text-color)}
    .ptf input{font:inherit;font-size:13px;height:40px;padding:0 8px;border:1px solid var(--divider-color);border-radius:8px;background:var(--primary-background-color);color:var(--primary-text-color);color-scheme:light dark;min-width:0}
    .ptf .lnk{align-self:flex-start}
    .wrap{padding-top:26px}
    #err:empty{display:none}#err{display:block;margin-top:10px}
    .bnav{display:none;position:fixed;left:0;right:0;bottom:0;z-index:40;gap:2px;padding:6px 8px calc(10px + env(safe-area-inset-bottom));background:color-mix(in srgb, var(--primary-background-color) 92%, transparent);backdrop-filter:blur(18px);border-top:1px solid var(--divider-color)}
    .bn{flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:4px;min-height:54px;border:0;background:none;color:var(--secondary-text-color);font:inherit;font-size:11.5px;font-weight:500;cursor:pointer;--mdc-icon-size:22px;border-radius:12px}
    .bn[aria-current=page]{color:var(--primary-text-color)}.bn[aria-current=page] ha-icon{color:var(--primary-color)}
    .sheet{position:fixed;left:12px;right:12px;bottom:calc(84px + env(safe-area-inset-bottom));z-index:41;background:var(--card-background-color);border:1px solid var(--divider-color);border-radius:16px;padding:10px;box-shadow:0 24px 60px rgba(0,0,0,.2)}
    @media (min-width:761px){.subs{display:none!important}.sheet{display:none!important}}
    :host([collapsed]) .subs{display:inline-flex!important}   /* collapsed menu: Settings sections in the page */
    @media (max-width:760px){.side{display:none}.bnav{display:flex}.main{padding:18px 16px calc(100px + env(safe-area-inset-bottom))}h1{font-size:26px}
      .phd{align-items:flex-start}.hctl{align-items:flex-start}
      /* 2.25.0: the menus open right under the header (position:fixed is relative to HA's panel container on
         phones – the menu ended up far down the page) */
      .dd{position:static}.pop{position:absolute;left:0;right:0;top:calc(100% - 12px);width:auto;max-height:65vh;overflow:auto}}
    @media (prefers-reduced-motion: reduce){.nv,.mi2,.chipb{transition:none}}
    .ovst .lbl{margin-bottom:8px}
    .ovst .stl{display:flex;gap:10px;align-items:flex-start;padding:3px 0;line-height:1.45}
    .ovst .stl ha-icon{flex:none;color:var(--secondary-text-color)}
    .ovst .stl.alarm ha-icon{color:var(--error-color)}.ovst .stl.decision ha-icon{color:var(--warning-color)}
    .ovctl .cgs{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(300px,100%),1fr));gap:16px 28px}
    .ovctl .lbl{font-size:12px;text-transform:uppercase;letter-spacing:.1em;color:var(--secondary-text-color);font-weight:500;margin-bottom:8px}
    .ovctl .cbs{display:grid;grid-template-columns:repeat(auto-fit,minmax(92px,1fr));gap:8px}
    .ovctl .cb{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:5px;min-height:68px;padding:10px 6px;border:1px solid var(--divider-color);border-radius:12px;
      background:transparent;color:var(--primary-text-color);font:inherit;font-size:13px;cursor:pointer;--mdc-icon-size:24px}
    .ovctl .cb ha-icon{color:var(--secondary-text-color)}
    .ovctl .cb[aria-pressed=true]{border-color:var(--primary-color);background:color-mix(in srgb, var(--primary-color) 12%, transparent);font-weight:500}
    .ovctl .cb[aria-pressed=true] ha-icon{color:var(--primary-color)}
    .ovctl .cb:disabled{opacity:.45;cursor:default}
    .ovctl .cb:focus-visible{outline:2px solid var(--primary-color);outline-offset:2px}
    .ovctl .cprio{display:flex;flex-wrap:wrap;align-items:center;gap:8px 14px}.ovctl .cgs+.cprio{margin-top:16px}
    .ovctl .cprio .lbl{margin:0}.ovctl .cprio .cbs{display:flex;flex-wrap:wrap}
    .ovctl .cprio .cb{flex-direction:row;gap:7px;min-height:40px;padding:0 14px;border-radius:10px;--mdc-icon-size:18px}
    .ovctl .cprio .hint{margin:0;flex:1 1 260px}
    @media (max-width:760px){.ovctl .cprio .lbl{flex-basis:100%}.ovctl .cprio .cbs{flex:1;gap:6px}.ovctl .cprio .cb{flex:1 1 auto;padding:0 8px}.ovctl .cprio .cb ha-icon{display:none}}
    .ovctl .hint{margin-top:8px}.ovctl .ptimes{margin:12px 0 0;padding:12px 0 0}
    .brel{margin:8px 0 0;display:inline-flex}.brrow{margin-top:10px}
    .seg{display:inline-flex;background:var(--pc-soft);border-radius:9px;padding:3px;flex-wrap:wrap}
    .seg button{border:0;background:transparent;color:var(--secondary-text-color);font:inherit;font-size:12.5px;padding:6px 12px;border-radius:7px;cursor:pointer;min-height:32px}
    .seg button[aria-pressed=true],.seg button[aria-selected=true]{background:var(--card-background-color);color:var(--primary-text-color);font-weight:500;box-shadow:0 1px 2px rgba(0,0,0,.1)}
    .seg button:disabled{opacity:.45;cursor:default}
    button:focus-visible,[tabindex]:focus-visible{outline:2px solid var(--primary-color);outline-offset:2px}
    .pills{display:flex;flex-wrap:wrap;gap:8px;margin-top:14px}.pills:empty{display:none}
    .pill{font-size:13px;padding:5px 11px;border-radius:999px;border:1px solid var(--divider-color);color:var(--secondary-text-color);white-space:nowrap}
    .pill b{color:var(--primary-text-color);font-weight:500}
    .dot{display:inline-block;width:7px;height:7px;border-radius:50%;margin-right:6px;vertical-align:middle;flex:none}
    .card{background:var(--ha-card-background, var(--card-background-color));border:var(--ha-card-border-width, 1px) solid var(--ha-card-border-color, var(--divider-color));border-radius:var(--pc-r);box-shadow:var(--ha-card-box-shadow, none);padding:22px 24px;min-width:0}
    .mb{margin-bottom:18px}
    /* KPI tiles: one panel split by hairlines (2.25.0) */
    .kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(175px,100%),1fr));gap:0;margin-bottom:18px;border:var(--ha-card-border-width, 1px) solid var(--ha-card-border-color, var(--divider-color));border-radius:var(--pc-r);overflow:hidden;background:var(--ha-card-background, var(--card-background-color));box-shadow:var(--ha-card-box-shadow, none)}
    .kpis>.card.kpi{border:0;border-radius:0;background:transparent;box-shadow:1px 0 0 var(--divider-color),0 1px 0 var(--divider-color);padding:14px 16px 14px}
    .k-l{font-size:12px;text-transform:uppercase;letter-spacing:.12em;color:var(--secondary-text-color);font-weight:500;padding-right:22px}
    .k-v{font-size:28px;font-weight:300;margin-top:6px;letter-spacing:-.03em;line-height:1.1}
    .card.kpi{position:relative;display:flex;flex-direction:column}
    /* 2.25.6: the bar sits at the bottom of every tile, so the bars line up across a row of tiles */
    .card.kpi>.bar{margin-top:auto;flex:none}.card.kpi:has(>.bar)>.k-s{padding-bottom:14px}
    .mi,[data-mi]{cursor:pointer;border-radius:6px}[data-mi]:not(.chip):hover{text-decoration:underline dotted;text-underline-offset:3px}
    .chip[data-mi]{border-radius:999px}
    [data-mi]:focus-visible{outline:2px solid var(--primary-color);outline-offset:2px}
    .lg.static.mi{cursor:pointer}
    .sdot{position:absolute;top:16px;right:16px;width:8px;height:8px;border-radius:50%;background:var(--disabled-text-color,#999);box-shadow:0 0 0 3px color-mix(in srgb, currentColor 0%, transparent)}
    .k-v small{font-size:13px;color:var(--secondary-text-color);font-weight:400;margin-left:6px;letter-spacing:0}
    .k-s{font-size:12.5px;line-height:1.45;color:var(--secondary-text-color);margin-top:6px}
    .k-ms{display:flex;flex-wrap:wrap;gap:2px 14px}
    .k-m b{color:var(--primary-text-color);font-weight:600}
    .bar{height:2px;background:var(--pc-sel);margin-top:14px;overflow:hidden}.bar i{display:block;height:100%}
    .pos{color:var(--success-color)}.neg{color:var(--error-color)}
    .row{display:grid;grid-template-columns:minmax(0,2.2fr) minmax(0,1fr);gap:18px;margin-bottom:18px}
    .row3{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(280px,100%),1fr));gap:14px;margin-bottom:14px}
    .row.half{grid-template-columns:minmax(0,1fr) minmax(0,1fr)}.row.fit{grid-template-columns:repeat(auto-fit,minmax(min(380px,100%),1fr))}
    @media (max-width:900px){.row,.row.half,.row.fit{grid-template-columns:minmax(0,1fr)}}
    .lg.tot{font-weight:600}
    .safe{border:1px solid var(--error-color);background:color-mix(in srgb, var(--error-color) 12%, transparent);color:var(--primary-text-color);border-radius:var(--pc-r);padding:10px 14px;margin-bottom:12px;font-size:13px}
    .safe b{color:var(--error-color)}
    .pill.bad{border-color:var(--error-color);color:var(--error-color)}.pill.bad b{color:var(--error-color)}
    .pill.warn{border-color:var(--warning-color)}
    .k-v.warnv{color:var(--warning-color)}
    .hd{display:flex;flex-wrap:wrap;gap:10px;align-items:center;justify-content:space-between;margin-bottom:12px}
    h2{font-size:15px;margin:0;font-weight:500;letter-spacing:-.01em}.hint{font-size:12.5px;line-height:1.5;color:var(--secondary-text-color)}
    .legend{display:flex;flex-wrap:wrap;gap:6px 8px;margin:10px 0 8px}
    .lg{display:inline-flex;align-items:center;gap:6px;font-size:13px;border:1px solid var(--divider-color);background:var(--card-background-color);color:var(--primary-text-color);border-radius:999px;padding:4px 10px;cursor:pointer;font-family:inherit}
    .lg[aria-pressed=false]{opacity:.4}.lg.static{cursor:default}
    .sw{width:9px;height:9px;border-radius:3px;display:inline-block}.sw.dash{background:none;border-top:2px dashed var(--secondary-text-color);height:0;width:14px;border-radius:0}
    .chartw{position:relative;width:100%}svg{display:block;width:100%}
    .tip{position:absolute;pointer-events:none;background:var(--card-background-color);border:1px solid var(--divider-color);box-shadow:0 6px 20px rgba(0,0,0,.18);border-radius:10px;padding:10px 12px;font-size:13px;min-width:180px;display:none;z-index:2}
    .tip .r{display:flex;justify-content:space-between;gap:12px;margin-top:3px}.tip .sep{border-top:1px solid var(--divider-color);margin:6px 0}
    .ph{margin-bottom:14px}.ph .t{display:flex;justify-content:space-between;font-size:13px;margin-bottom:6px;gap:8px}
    .chip{font-size:12.5px;font-weight:500;padding:4px 10px;border-radius:999px;display:inline-block;white-space:nowrap}
    .c-ok{background:color-mix(in srgb, var(--success-color) 15%, transparent);color:var(--success-color)}
    .c-warn{background:color-mix(in srgb, var(--warning-color) 16%, transparent);color:var(--warning-color)}
    .c-info{background:color-mix(in srgb, var(--info-color, var(--primary-color)) 15%, transparent);color:var(--info-color, var(--primary-color))}
    .c-bad{background:color-mix(in srgb, var(--error-color) 15%, transparent);color:var(--error-color)}
    .c-mut{background:var(--pc-soft);color:var(--secondary-text-color)}
    .dev{display:grid;grid-template-columns:minmax(150px,1.4fr) minmax(100px,.8fr) minmax(70px,.6fr) minmax(100px,.8fr) minmax(140px,1.4fr) 40px;gap:10px;align-items:center;padding:10px 8px;border-top:1px solid var(--divider-color);font-size:13px;cursor:pointer;border-radius:8px}
    .dev:hover{background:var(--pc-soft)}.dev.sel{background:var(--pc-soft);box-shadow:inset 3px 0 0 var(--primary-color)}
    .dev.h{cursor:default;background:transparent;box-shadow:none;font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--secondary-text-color);font-weight:600;border-top:0}
    .dn{font-weight:600}.dn small,.pn2 small{display:block;font-weight:400;color:var(--secondary-text-color);font-size:12.5px}
    .num{font-variant-numeric:tabular-nums}
    .spark{display:flex;align-items:flex-end;gap:1px;height:26px}.spark i{flex:1;border-radius:1px;min-height:1px}
    .prio{width:26px;height:26px;border-radius:8px;background:var(--pc-soft);display:grid;place-items:center;font-weight:700;font-size:13px;flex:none}
    @media (max-width:760px){.dev{grid-template-columns:minmax(0,1fr) auto}.dev .x{display:none}.dev.h{display:none}}
    .occ{margin-bottom:14px}.occ .t{display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;font-size:13px;gap:8px}
    .band{display:flex;height:22px;border-radius:7px;overflow:hidden;position:relative}.band i{flex:1}
    .now{position:absolute;top:-3px;bottom:-3px;width:2px;background:var(--primary-text-color);border-radius:2px}
    .ticks{display:flex;justify-content:space-between;font-size:11.5px;color:var(--secondary-text-color);margin-top:4px}
    .tg{display:inline-flex;align-items:center;gap:8px;font-size:13px;color:var(--secondary-text-color);background:none;border:0;cursor:pointer;font-family:inherit;padding:2px}
    .tg .k{width:34px;height:20px;border-radius:999px;background:var(--divider-color);position:relative;transition:background .2s;flex:none}
    .tg .k::after{content:'';position:absolute;top:2px;left:2px;width:16px;height:16px;border-radius:50%;background:#fff;transition:left .2s;box-shadow:0 1px 2px rgba(0,0,0,.3)}
    .tg[aria-checked=true] .k{background:var(--primary-color)}.tg[aria-checked=true] .k::after{left:16px}
    .keys{display:flex;flex-wrap:wrap;gap:12px;font-size:12.5px;color:var(--secondary-text-color);margin-top:6px}
    .sc{margin-bottom:12px}.sc .t{display:flex;justify-content:space-between;font-size:13px;margin-bottom:5px}
    .big{font-size:30px;font-weight:750;letter-spacing:-.02em}
    .ladder{display:flex;gap:4px;align-items:flex-end;height:90px;margin-top:8px}
    .ladder div{flex:1;border-radius:6px 6px 0 0;background:var(--divider-color);display:flex;align-items:flex-start;justify-content:center;font-size:11px;color:var(--secondary-text-color);padding-top:4px}
    .ladder div.on{background:var(--primary-color);color:var(--text-primary-color, #fff);font-weight:700}
    .ll{display:flex;gap:4px;font-size:11.5px;color:var(--secondary-text-color);margin-top:4px}.ll span{flex:1;text-align:center}
    .dcs{columns:340px auto;column-gap:14px}
    .scw{overflow-x:auto;margin:4px 0 8px}
    .scg{display:grid;grid-template-columns:34px repeat(48,minmax(6px,1fr));row-gap:2px;user-select:none;-webkit-user-select:none;touch-action:none;min-width:320px}
    .scg span{font-size:12px;color:var(--secondary-text-color);line-height:18px}
    .scg .sch-h{font-size:10.5px;text-align:left;border-left:1px solid var(--divider-color);padding-left:2px;overflow:hidden}
    .scg .scd{line-height:26px}
    .scg i{display:block;height:26px;background:var(--pc-soft);cursor:pointer}
    .scg i.hh{border-left:1px solid var(--divider-color)}
    .scg i.on{background:var(--primary-color)}
    .dgrid{display:flex;flex-wrap:wrap;gap:14px;align-items:flex-start}
    .dgrp{box-sizing:border-box;border:1px solid var(--divider-color);border-radius:16px;padding:10px 10px 12px;background:var(--pc-soft);min-width:0}
    .dgrp .dmas{gap:10px}
    .dgrp .dcol{gap:10px}
    .dgh{display:flex;align-items:center;gap:8px;font-size:15px;font-weight:650;margin:0 4px 10px;color:var(--primary-text-color)}
    .dgh ha-icon{--mdc-icon-size:20px;color:var(--primary-color)}
    .dgh span{margin-left:auto;font-size:13px;font-weight:500;color:var(--secondary-text-color)}
    .dmas{display:flex;gap:14px;align-items:flex-start}
    .dcol{flex:1 1 0;min-width:0;display:flex;flex-direction:column;gap:14px}
    .dcol>*{display:block}
    .dcs>*{break-inside:avoid;display:block;margin:0 0 14px}
    .pl{list-style:none;margin:0;padding:0}
    .pr{display:flex;align-items:center;gap:10px;padding:9px 8px;border-top:1px solid var(--divider-color);border-radius:8px}
    .pr.drag{opacity:.4}.pr.moved .prio{background:var(--primary-color);color:var(--text-primary-color, #fff)}
    .pn2{flex:1;min-width:0;font-weight:600;font-size:13.5px}
    .hdl{cursor:grab;color:var(--secondary-text-color);font-size:16px;user-select:none}
    @media (max-width:560px){.pr .x{display:none}}
    .ab{width:30px;height:30px;border-radius:8px;border:1px solid var(--divider-color);background:var(--card-background-color);color:var(--primary-text-color);cursor:pointer;font:inherit}
    .ab:disabled{opacity:.35;cursor:default}
    .btn{font:inherit;font-size:13px;font-weight:500;border-radius:999px;padding:8px 14px;cursor:pointer;border:1px solid var(--divider-color);background:var(--card-background-color);color:var(--primary-text-color)}
    .btn.pri{background:var(--primary-color);border-color:var(--primary-color);color:var(--text-primary-color, #fff)}.btn:disabled{opacity:.45;cursor:default}
    pre{font-family:ui-monospace,Consolas,monospace;font-size:12.5px;background:var(--pc-soft);border-radius:8px;padding:10px;margin:0;white-space:pre-wrap;word-break:break-word}
    .toast{font-size:12.5px;color:var(--success-color);min-height:18px;margin-top:8px}
    .foot{font-size:12.5px;color:var(--secondary-text-color);text-align:center;margin-top:8px}
    .sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)}
    .sec{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 14px;margin:30px 2px 14px;font-size:12.5px;text-transform:uppercase;letter-spacing:.12em;color:var(--secondary-text-color);font-weight:400}
    .sec span{font-weight:600;color:var(--primary-text-color)}.sec small{text-transform:none;letter-spacing:0;font-size:13px}
    .vals{display:flex;flex-wrap:wrap;gap:10px;font-size:13px;color:var(--secondary-text-color);font-variant-numeric:tabular-nums}
    .vals span{display:inline-flex;align-items:center;gap:4px}.vals b{color:var(--primary-text-color)}
    svg .gl{stroke:color-mix(in srgb, var(--primary-text-color) 18%, transparent)}svg .dl{stroke:var(--secondary-text-color);stroke-dasharray:2 3;opacity:.6}
    svg .tx{fill:var(--secondary-text-color);font-size:11.5px}svg .tx.b{font-weight:600}
    svg .past{fill:var(--primary-text-color);opacity:.04}svg .nowl{stroke:var(--primary-color);stroke-width:1.5}svg .nowt{fill:var(--primary-color);font-weight:600}
    svg .cap{fill:none;stroke:var(--error-color);stroke-width:1.4;stroke-dasharray:6 4}svg .capt{fill:var(--error-color)}
    svg .hv{stroke:var(--primary-text-color)}
    svg .bx{fill:var(--card-background-color);stroke:var(--divider-color)}svg .bt{fill:var(--primary-text-color);font-size:13px;font-weight:600}
    svg .bl{fill:var(--secondary-text-color);font-size:12.5px;font-variant-numeric:tabular-nums}svg .fl{stroke:var(--secondary-text-color);stroke-width:1.6}
    .sw.ln{background:none;height:0;width:14px;border-top:2px dashed;border-radius:0}
    .legend.static .lg{cursor:default;border-color:transparent;background:none;padding:3px 10px 3px 0}.legend.static .lg.mi{cursor:pointer}
    .spark{position:relative}.spark em{position:absolute;right:0;top:-12px;font-style:normal;font-size:11px;color:var(--secondary-text-color)}
    details.dia{margin-bottom:14px;background:var(--ha-card-background, var(--card-background-color));border:1px solid var(--divider-color);border-radius:var(--pc-r);padding:10px 14px}
    details.dia summary{cursor:pointer;font-weight:600;font-size:13px}details.dia img{display:block;width:100%;max-width:1100px;margin:10px auto 2px;border-radius:10px}
    .big small{font-size:14px;color:var(--secondary-text-color);font-weight:500}
    .gauge{height:14px;border-radius:8px;background:var(--pc-soft);position:relative;overflow:visible;margin-top:10px}
    .gauge i{position:absolute;left:0;top:0;bottom:0;border-radius:8px;background:var(--info-color, var(--primary-color))}
    .gauge em{position:absolute;top:-4px;bottom:-4px;width:2px;background:var(--warning-color)}
    .kv{display:grid;grid-template-columns:1fr auto;gap:6px 12px;font-size:13px;margin:12px 0;font-variant-numeric:tabular-nums}.kv span{color:var(--secondary-text-color)}
    .drtool{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin:12px 0}.drtool input[type=search]{flex:1 1 220px;min-width:0;padding:8px 10px;border:1px solid var(--divider-color);border-radius:8px;background:var(--card-background-color);color:var(--primary-text-color);font:inherit}
    .drlist{display:flex;flex-direction:column;border-top:1px solid var(--divider-color);max-height:560px;overflow:auto}
    .drrow{display:grid;grid-template-columns:minmax(0,1fr) auto minmax(170px,220px) minmax(0,260px);gap:10px;align-items:center;padding:8px 2px;border-bottom:1px solid var(--divider-color)}
    .drrow.use{background:color-mix(in srgb, var(--primary-color) 5%, transparent)}
    .drn{min-width:0}.drn b{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.drn small{display:block;color:var(--secondary-text-color);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
    .drrow select{min-width:0;padding:6px;border:1px solid var(--divider-color);border-radius:8px;background:var(--card-background-color);color:var(--primary-text-color);font:inherit}
    .drx{display:flex;gap:6px;align-items:center;min-width:0}.drx select{flex:1}
    @media (max-width:760px){.drrow{grid-template-columns:minmax(0,1fr) auto}.drrow select[data-role],.drx{grid-column:1 / -1}}
    .stays{display:flex;flex-direction:column}.str{display:grid;grid-template-columns:72px minmax(0,1.3fr) minmax(0,1fr);gap:10px;align-items:center;padding:7px 0;border-top:1px solid var(--divider-color);font-size:13px}
    .str .chip{justify-self:start}.str small{color:var(--secondary-text-color)}.str.gap,.str.away{color:var(--secondary-text-color)}
    @media (max-width:760px){.str{grid-template-columns:64px minmax(0,1fr)}.str>.stw:last-child{grid-column:2}}
    .blist{margin:4px 0 8px;padding-left:18px;font-size:13px;line-height:1.7}.blist small{color:var(--secondary-text-color)}
    .occsel{margin-bottom:12px;display:flex;flex-direction:column;gap:6px}.wrapseg{display:flex;flex-wrap:wrap}
    .wrapseg button{display:inline-flex;align-items:center;gap:6px}.wrapseg button:disabled{opacity:.5;cursor:default}
    .occ .band{height:16px}.occ{margin-bottom:8px}
    .hq{position:relative;display:inline-grid;place-items:center;width:16px;height:16px;margin-left:6px;border-radius:50%;border:1px solid var(--secondary-text-color);color:var(--secondary-text-color);font-size:11.5px;font-weight:700;cursor:help;vertical-align:1px;font-style:normal}
    .hq:focus-visible{outline:2px solid var(--primary-color)}
    .tipbox{display:none;position:absolute;z-index:20;left:-8px;top:22px;width:min(340px,78vw);padding:10px 12px;border-radius:10px;background:var(--card-background-color);color:var(--primary-text-color);border:1px solid var(--divider-color);box-shadow:0 8px 24px rgba(0,0,0,.3);font-size:12.5px;font-weight:400;line-height:1.45;text-transform:none;letter-spacing:0;white-space:normal;cursor:auto}
    .hq:hover .tipbox,.hq:focus .tipbox,.hq.open .tipbox{display:block}
    .opth{margin:8px 0 0}.opth dt{font-weight:600;margin-top:6px}.opth dt.cur{color:var(--primary-color)}.opth dt.cur::after{content:" (selected)";font-weight:400}.opth dd{margin:1px 0 0;color:var(--secondary-text-color)}
    .optcur{display:block;font-style:normal;font-size:12.5px;color:var(--secondary-text-color);margin-top:3px;max-width:420px}
    .tzg{grid-template-columns:repeat(auto-fit,minmax(min(460px,100%),1fr))}
    .tfs{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px;margin-bottom:10px}
    .tf{background:color-mix(in srgb, var(--primary-text-color) 5%, transparent);border-radius:10px;padding:8px 10px;font-size:13px;color:var(--secondary-text-color)}
    .tf b{display:block;font-size:16px;color:var(--primary-text-color);margin-top:2px;font-variant-numeric:tabular-nums}.tf small{display:block;font-size:12px}
    .tzm{margin-top:8px}.tzm summary{cursor:pointer;font-size:13px;font-weight:600}.tzb{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px}
    .nack{display:flex;gap:6px;align-items:center;flex-wrap:wrap;justify-content:flex-end}
    .nrow{display:grid;grid-template-columns:auto auto 1fr auto;gap:8px;align-items:center;padding:7px 0;border-top:1px solid var(--divider-color);font-size:12.5px}
    @media (max-width:640px){.nrow{grid-template-columns:auto 1fr}.nrow .hint,.nrow .nack{grid-column:1/-1}.nrow .nack{justify-content:flex-start}}
    .lg.bad{border-color:var(--warning-color);color:var(--warning-color)}.warnt{color:var(--warning-color);align-self:center}
    .dt .lentv{color:var(--info-color, var(--primary-color));font-weight:600}
    .dt{display:grid;grid-template-columns:minmax(0,1fr) auto 52px 52px 52px;gap:8px;align-items:center;padding:8px 4px;border-top:1px solid var(--divider-color);font-size:13px}
    .dt small{display:block;color:var(--secondary-text-color);font-size:12.5px}.dt.h{border-top:0;font-size:12px;text-transform:uppercase;color:var(--secondary-text-color);font-weight:600}
    .dt .num{text-align:right;font-variant-numeric:tabular-nums}
    #dtab{container-type:inline-size}
    @container (max-width:370px){.dt{grid-template-columns:minmax(0,1fr) 50px 50px 50px;row-gap:6px}.dt>span:first-child{grid-column:1/-1}}
        .subs{margin:0 0 18px;flex-wrap:wrap}.sf small.hint{font-family:inherit;font-size:12.5px}
    .nrow.rcv{grid-template-columns:1fr auto auto;align-items:center}
    .tblw{overflow-x:auto}.shb{width:100%;border-collapse:collapse;font-size:12.5px;margin-top:6px}
    .shb th,.shb td{padding:4px 6px;border-top:1px solid var(--divider-color);text-align:right;white-space:nowrap}
    .shb th:first-child{text-align:left;font-weight:500;color:var(--secondary-text-color)}.shb thead th{border-top:0;font-weight:600}
    .shb .tot th,.shb .tot td{font-weight:700;border-top:2px solid var(--divider-color)}
    .rpsvg{width:100%;min-width:420px;height:auto;display:block}.rpsvg .ax{stroke:var(--divider-color)}.rpsvg .tl{font-size:11px;fill:var(--secondary-text-color)}
    .srcl{margin:8px 0;padding-left:18px;font-size:12.5px;line-height:1.5}.srcl li{margin-bottom:6px}
    .psec+.psec{margin-top:26px;padding-top:18px;border-top:2px solid var(--divider-color)}
    .prow{display:grid;grid-template-columns:minmax(110px,auto) 1fr auto;gap:8px;align-items:center;padding:8px 0;border-top:1px solid var(--divider-color);font-size:13px}
    .prow .tzb{margin-top:0;flex-wrap:nowrap}
    @media (max-width:640px){.prow{grid-template-columns:1fr}}
    .pchips{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
    .pchip{display:inline-flex;align-items:center;gap:4px;font-size:13px}
    .pchip button{border:0;background:none;color:inherit;cursor:pointer;font:inherit;font-size:14px;line-height:1;padding:0 2px}
    .subs button{font-size:13px;padding:6px 12px}
    .fsable{position:relative}.fsb{position:absolute;top:10px;right:10px;z-index:3;width:30px;height:30px;border-radius:8px;border:1px solid var(--divider-color);background:var(--card-background-color);color:var(--secondary-text-color);cursor:pointer;display:grid;place-items:center;opacity:.7}
    .fsb:hover{opacity:1}.fsable>.hd{padding-right:38px}
    .card:fullscreen{background:var(--primary-background-color);padding:24px;overflow:auto;border-radius:0}
    .setg{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(360px,100%),1fr));gap:14px}
    .setg h2{margin-bottom:10px}.sfl{display:flex;flex-direction:column}
    .sf{display:flex;justify-content:space-between;align-items:center;gap:6px 12px;padding:8px 0;border-top:1px solid var(--divider-color);font-size:13px;flex-wrap:wrap}
    .sf>span:first-child{min-width:0;flex:1 1 150px}
    .sf small{display:block;font-size:12px;color:var(--secondary-text-color);font-family:ui-monospace,Consolas,monospace;overflow-wrap:anywhere}
    .sc2{display:flex;align-items:center;gap:6px;flex:0 1 auto;max-width:100%;margin-left:auto}.sc2 .u{font-size:13px;color:var(--secondary-text-color);min-width:30px}
    .sf input,.sf select{font:inherit;font-size:13px;color:var(--primary-text-color);background:var(--card-background-color);border:1px solid var(--divider-color);border-radius:8px;padding:5px 8px;max-width:min(190px,100%);min-width:0}
    .sf input[type=number]{width:96px}
    .drt{font-size:14px;margin:14px 0 4px}.drs{display:flex;flex-direction:column;gap:4px;margin:6px 0}
    .drh{display:flex;align-items:center;gap:8px;cursor:pointer}
    .tzr.dr{align-items:flex-end;margin-bottom:6px}.tzr.dr input{min-width:220px}
    .pks{display:flex;flex-direction:column;gap:4px;margin-top:6px;max-height:420px;overflow:auto}
    .pkr{display:flex;align-items:center;gap:10px;flex-wrap:wrap;padding:4px 6px;border-radius:8px}
    .safe .pkr b{color:inherit}
    .pkr.top{background:color-mix(in srgb, var(--warning-color) 8%, transparent)}
    .pkr>span:first-child{min-width:120px}.pkr input{width:84px}
    a.btn{text-decoration:none;display:inline-block}
    .aptab{width:100%;border-collapse:collapse;font-size:12.5px;margin-bottom:6px}.aptab th{text-align:left;font-size:12px;text-transform:uppercase;color:var(--secondary-text-color);font-weight:600;padding:4px 6px}
    .aptab td{padding:5px 6px;border-top:1px solid var(--divider-color)}.aptab .num{text-align:right;font-variant-numeric:tabular-nums}.aptab .ab{width:24px;height:24px;font-size:12px}
    svg.hwp{display:block;width:100%;height:auto;margin-top:4px}
    .aptab .pname{font:inherit;font-size:12.5px;color:var(--primary-text-color);background:var(--card-background-color);border:1px solid var(--divider-color);border-radius:7px;padding:3px 6px;width:100%;max-width:190px}
    .aptab .pcode{display:block;font-size:11.5px;color:var(--secondary-text-color);font-family:ui-monospace,Consolas,monospace;overflow-wrap:anywhere;margin-top:2px}
    .tp.dirty{border-color:var(--warning-color)}
    .tvl{display:flex;flex-direction:column;gap:6px;margin-bottom:8px}
    .tvr{font:inherit;display:flex;flex-wrap:wrap;align-items:center;gap:4px 10px;text-align:left;padding:8px 10px;border-radius:10px;cursor:pointer;
      border:1px solid var(--divider-color);background:transparent;color:var(--primary-text-color);min-height:44px}
    .tvr[aria-pressed=true]{border-color:var(--primary-color);background:color-mix(in srgb, var(--primary-color) 10%, transparent)}
    .tvr .chip{margin-left:auto}
    .tst{display:flex;flex-direction:column;gap:6px;margin:4px 0}
    .tsr{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
    .tsr input{font:inherit;width:7em;padding:4px 6px;border-radius:8px;border:1px solid var(--divider-color);background:transparent;color:var(--primary-text-color)}
    .tpn input{font:inherit;font-size:14.5px;font-weight:650;color:var(--primary-text-color);background:transparent;border:1px solid transparent;border-radius:8px;padding:3px 6px;max-width:220px}
    .tpn input:hover,.tpn input:focus{border-color:var(--divider-color)}
    .tpg{display:flex;flex-direction:column}
    .tpl{font-size:13px;color:var(--secondary-text-color);margin:10px 0 6px}
    .lnk{font:inherit;font-size:13px;background:none;border:0;padding:0;color:var(--primary-color);cursor:pointer;text-decoration:underline}
    .chips2{display:flex;flex-wrap:wrap;gap:5px}
    .chip3{font:inherit;font-size:13px;min-width:44px;min-height:32px;border-radius:999px;padding:4px 10px;cursor:pointer;border:1px solid var(--divider-color);background:transparent;color:var(--secondary-text-color)}
    .chip3[aria-pressed=true]{background:color-mix(in srgb, var(--primary-color) 16%, transparent);border-color:var(--primary-color);color:var(--primary-text-color);font-weight:600}
    .tps{margin-top:10px}.tpm{align-self:center}
    svg.zoomable{touch-action:pan-y;cursor:grab}svg.zoomable:active{cursor:grabbing}
    .zrs{position:absolute;bottom:10px;right:12px;z-index:3;font:inherit;font-size:12.5px;border-radius:8px;padding:4px 10px;border:1px solid var(--divider-color);background:var(--card-background-color);color:var(--primary-text-color);cursor:pointer}
    .card{position:relative}
    .dlrow{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin-top:8px}
    .zhint{font-size:12px;color:var(--secondary-text-color);margin-top:4px}
    [hidden]{display:none!important}
    </style>`;
  }
}

if (!customElements.get("power-controller-panel")) customElements.define("power-controller-panel", PowerControllerPanel);
