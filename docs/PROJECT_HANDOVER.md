# Power Controller – project handover

**Purpose:** give a new developer (or a new AI chat session) everything needed to continue
without the earlier conversation. Read this first, then `README.md` (features) and
`CHANGELOG.md` (per version).

**Current version:** 2.31.0. **Repository:** https://github.com/Kjelljk/Home-Energy-Management-System (public). **Status:**
- Pure-Python engines: unit-tested (530 tests pass, ~20 s with `pytest -n auto`).
- HA layer: options flow and the card contract/panel feed are exercised with HA stubs. Running in
  the owner's Home Assistant since 2.13.1; 2.14.0 reviewed in HA, 2.14.2 run there (EV start still failed → 2.14.3).
- Frontend JS: exercised in Chromium with a mock `hass` (all buttons/steppers/selects, panel tabs,
  drag/arrow priorities, light/dark/custom themes, 390 px phone width). Not yet in real HA.

---

## 1. Goal and context
- Home energy management (HEMS) as a HA custom integration (`power_controller`), HACS repo.
- Target: a Norwegian household on a **230 V IT grid** (single-phase loads sit between two phases).
  Must work with every price model: Norgespris, spot with strømstøtte and plain spot.
- Controls EV charger (OCPP, via the lbbrhzn/ocpp integration: `ocpp.set_charge_rate` – `limit_amps` = ChargePointMaxProfile on connector 0, `custom_profile` = any profile on the connector; Charge Control switch = RemoteStart/Stop, on while the connector is Charging/Suspended; since 2.23.0 every current is a TxDefaultProfile, id 1, via `custom_profile` – owner's decision after a TxProfile at 0 A ended the Wallbox transaction), water heater, panel heaters/heat pumps (climate), generic switches.
- Objective: minimise electricity + grid tariff (energy charge + capacity charge) with comfort,
  within the capacity step and main fuse / phase currents.
- Project language: **English only** (code, UI, docs).

### History (short)
1. v1 spec by the owner → Gemini v2.1 spec + first code (MILP, untested, many critical bugs).
2. 2.2 rewrite (LP planner, editable grid tariff, persistence, robustness) → 2.3 overload
   acceptance + English only → 2.4 shadow evaluation (Norgespris vs. spot) → 2.5 occupancy and
   home office → 2.6 object card, overview panel, plan-index bug fix → 2.6.1 hassfest/HACS fixes and brand icon → (2.7.0 = owner's own upload) → 2.8.0 uncommitted devices in the plan, occupancy selector, Norgespris remaining, panel split per module with live flow and history, optional-field fix → 2.9.0 15-minute planning, command patience, EV no-deadline + minimum SoC, heater type, Settings page, full-screen charts → 2.10.0 partial lending, calmer heat pump (30 min, PI hysteresis, hourly setpoints), thermal-model view/reset/manual, help texts, priority-stacked plan → 2.10.1/2.10.2 OCPP TxProfile on the active transaction, EV start sequence fix (never below min current), car target SoC entity → 2.11.0 hourly energy rewrite (integrated grid power / hourly sensor, close-on-detect, month rebuilt from recorder statistics), no reload on config changes, notifications, EV delay only beyond 24 h → 2.11.1 plausibility check of statistics hours (fuse limit, spread over gaps, own measured hours trusted) so lumped hours cannot lock a high capacity step → 2.12.0 fixed tariff selector (in-use step internal), safe mode latched to end of hour, learning hot-water model, EV connector status / car current limiter, zoomable charts, dashboard layout fixes → 2.12.1 freshness via last_reported, no staleness gate on device power sensors, power_source labels, live values from HA states in card/panel, collapsible EV details, masonry Devices page → 2.13.0 start-up grace for safe mode (latch only after a real outage), read-only household appliance type with Home Connect auto-detection and a per-program energy register → 2.13.1 live flow: not-controlled devices under Baseload fed from Grid, collapsible appliance card, EV status/measurement warnings + configured-sensor overview, grid-tariff period editor on the Settings page (websocket power_controller/tariff_period), readable/own program names → 2.14.0 (owner's list after 24 h in operation): capacity step only with approval (pending step, accept/keep), occupancy select stops at the next scheduled change (cold-morning fix), room types living room/bedroom + bedroom select + learning start margin, hvac_action power, hot-water sensor watch + safe mode, heat-pump commit grace, EV finish from plan, price lists with valid-from on the Settings page, neutral tariff preset, production help texts, notification icons, Devices grouped, several window sensors, simple appliance type with short-run projection, washer register per temperature, status text sensor, own schedules with week-grid editor → 2.14.2 review fixes (v2.14.1 was tagged on the 2.14.0 code): flow lines visible in dark themes, compact device groups, no page jump on updates (preventScroll focus restore), plug power decides for simple appliances, holiday rule shown per tariff period, large notification icons (icon_url PNGs), OCPP start sequence (Charge Control first, current when the session exists, retries), Devices masonry layout, floating plan tooltip → 2.14.3 Charge Control off = no EV session (a stale OCPP transaction id or SuspendedEVSE no longer hides it) → 2.14.4 only TxProfiles on the running transaction (no `limit_amps` = Maximum Current / ChargePointMaxProfile, no TxDefaultProfile – owner's rule: nothing stored on the charger as an operational setting). → 2.14.5 bedrooms: never above eco while sleeping – no cheap pre-heat, no warm-up into a later comfort period, schedule comfort ignored while sleeping (sleep_72h from occupancy + bedroom selector; firm planner limit); first command after an occupancy/bedroom/mode change skips command patience; EV pause = 0 A TxProfile with Charge Control on, off only when no more charging is planned; climate setpoints within the device's range/step, sent blocking, rejection reason in the setpoint notification → 2.15.0 (second round of operating experience): accepted capacity step ends with the month, OCPP transaction id remembered per plug-in (store `ev_tx_cache`), replan ~15 s after a temperature-setting change, friendly appliance states, learned warm-up margin per zone (`warmup_margin`, comfort_lead_min for all rooms), expected room temperature on the card, house schedule (see 11), ±2.5 °C correction (`temp_offset`, card option show_correction), on/off heaters charged to the hour budget with their planned energy (phases with full power), Settings menu with sub-tabs (General, Schedules, Priorities, Grid tariff, Learned models, Notifications). → 2.15.1 capacity step under Grid tariff, framed device groups packed side by side, own schedules painted Awake/Sleep with all hours, notification receivers chosen on the panel (store `notify_receivers`, errors-only per receiver), card option show_room_state. → 2.15.2 heating plan: no top-up heat in eco hours of a warm room (upper bound = max(requirement + MAX_PREHEAT_C, free cooling from the requirement)), warm-up setpoint = planned temperature (no eco + 2 °C cap). → 2.16.0 presence interface: optional `presence_entity` (input_text) in the hub options; Settings → Presence maps texts to Mode / Occupancy options (`presence.py`, store `settings.presence`, websocket `power_controller/presence`), *Auto change* sets the selects on a text change (immediate replan). → 2.17.0 energy price lists (`price_lists.py`: Norgespris / strømstøtte values with valid-from dates, store `settings.price_lists`, websocket `power_controller/price_list`; the engine looks up the list per hour's date, the number entities edit today's list), target temperature per device from the planner (`PlanResult.targets`, card attribute `target_24h`, green line on the strip), card option `manual_features`, status text in Nynorsk (owner's family dashboard – the only non-English part). → 2.17.1 card editor reads the control entity (`pcEntityFeatures`): manual_features lists only the device's controls, new `manual_modes` picks which hvac modes / water-heater operations the card offers. → 2.17.2 status text names in Nynorsk: optional device field `status_name`, else `nn_name(title)` (NN_NAMES), program words via `nn_program`; supplier mark-up and new fixed monthly fee in the price lists (`supplier_markup_nok`, `supplier_monthly_fee_nok`; mark-up on top of every price model per hour's list, fee only in the month's cost and both sides of the shadow comparison; supplier agreements are their own schedule `PriceEngine.supplier_lists` / store `settings.supplier_lists`, websocket `price_list` with `kind`; old stores keep their mark-up). Shadow fix: capacity charge = actual in all scenarios (`Ledger.summary(capacity_nok=…)`, own value as `own_capacity_nok`), hour booked with the shadow plan taken at the hour's start (`_take_shadow_hour_plan`), `SHADOW_METHOD = 2` restarts an older running month once. 2.25.1 panel: doors card rewritten (`_renderDoors`: per-sensor state `_drState` {role none / out / in, zone, zones, hold}, `_drDirty` keeps unsaved edits across the 10-s update, search `_drQ`, filter `_drF`, `_drAll`; area from `hass.entities` / `hass.devices` / `hass.areas`); websocket `doors` takes `outer` {zone_id: [sensors]} → `async_set_outer_openings` writes the zone's (or the hub's own zone's) config-entry option `window_sensor` and updates `zone_windows` / `zone_cfg`. Overview `#stays` (`_renderStays`: booking blocks → stays / eco gaps / away; else the datetime entities). KPI tiles: min 175 px, value 28 px. House card `www/power-controller-house-card.js` (in `CARD_FILES`, element `power-controller-house-card`): websocket `power_controller/house` (not admin – read only; changes via `select.select_option` / `datetime.set_value` / `clear_time`) → `house_payload(hours=24)`: mode / occupancy with `entities`, arrival / departure, `presence_source`, `booking` (= `booking_payload`), `plan` {kwh, nok, `categories` per `CATEGORY_BY_TYPE` from `plans_72h` × `total_price_72h` (first hour weighted by the minutes left), `upcoming` = `next_action` of committed non-appliance devices, `occupancy_24h`, `price_24h`, `unmet`}; the card reloads on a change of those entities and every 60 s. 2.25.3 house card: `house_payload.status` = `status_lines()` (the status sensor's lines {icon, text, level}) shown as the info section (`show_info`); no default title; times moved to the bookings section (`_timesHtml`, Arrival first); visual editor `power-controller-house-card-editor` (ha-form, defaults `PCH_DEFAULTS` left out of the YAML). 2.25.4: panel Mode / Occupancy controls – setting `panel_ui` (`PANEL_UI_DEFAULTS` head_mode / head_occupancy True, ov_mode / ov_occupancy False; store `settings.panel_ui`, `set_panel_ui`, admin websocket `power_controller/panel_ui`, overview payload `panel_ui`); panel *Appearance* rows (`data-ui` toggles), `_applyUi` hides `#dd-mode` / `#dd-occ` (2.25.5: on every page when its Overview buttons are on), Overview card `#ovctl` (2.25.5: after `#kpis`, before `#stays`) (`_renderCtl`, redrawn only on change `_ctlSig`, Arrival / Departure fields). Away icon `mdi:home-lock` (`mdi:home-lock-outline` does not exist in MDI – check an icon name exists before using it). Panel header: price model / plan pills removed, plan info in `#plinfo` on the date line; on ≤ 760 px `.dd` is static and `.pop` spans the header (it was placed off-screen). Object card: EV current limit / target SoC / Ready by moved out of `details.evd`. 2.25.0 grid system (hub option `grid_system` `it_3ph` default / `it_1ph`; `GRID_SYSTEM_LABELS`): coordinator `single_phase`, `phases_used()`, `device_phase_pair(d)` (L1-L2 when single-phase – used everywhere `CONF_PHASE_PAIR` was read), `read_phase_currents` (single-phase: L2 = L1 reading unless an L2 sensor is set, L3 = 0); payload `grid_system` / `phases_used`, panel `pPh(d)`; config flow: L2 / L3 sensors optional, `_phase_errors` (three-phase needs all three, error `phase_sensors_missing`), `_device_schema(single_phase=)` offers only L1-L2. 2.25.0 presence source (`PresenceSettings.source` manual / input / schedule; `auto` is now a property = source input, old stores with `auto` map to it; websocket `presence` action `source`): *schedule* → `_follow_schedule()` each cycle sets `occupancy_selected` to `schedule_select_state(occupancy_scheduled_now())` when the scheduled state changes (`_occ_sched_last`, persisted `occupancy_sched_last`; home_office → home_awake), so a manual choice lasts until the next scheduled change. 2.25.0 booking calendar (`booking.py`: `parse_events` – all-day = `allday_arrival` 12:00 on the first day to `allday_departure` 16:00 on the last, end date exclusive; `merge_stays(eco_gap_h)` → `Block` with `gaps`; `signature` / `state_at`): hub options `booking_calendar`, `booking_eco_gap_h`, `booking_allday_arrival` / `_departure`; coordinator `_async_update_booking` (`calendar.get_events` every `FETCH_INTERVAL_S` 300 s, −1 / +`FETCH_AHEAD_DAYS` 30 days since 2.25.2 – was +4; payload `booking.blocks` up to 20), `_apply_booking` sets mode / arrival / departure (2.25.7: also between stays – departure = next block's end; `signature` "out" includes that end, so the stored signature of older versions changes once) only when the signature changes (persisted `booking_sig`, `booking_override` set by `booking_manual_change()` from the mode select, the datetimes, `clear_time` and presence); 2.25.6 `async_booking_release()` / service `booking_release` (`SERVICE_BOOKING_RELEASE`): override off, `_booking_sig` = None, `_apply_booking(now)` at once, `async_settings_changed(immediate=True)` – panel buttons `[data-brel]` (delegated click in `_bindShell`), house card `[data-release]`; KPI tiles flex column with the bar at `margin-top:auto`; every font size ≤ 12 px raised by 1 px in the panel and both cards (smallest now 9.5 px object card / 10.5 px panel), `plan_stays()` → planner `optimize_72h(stays=)` / `_away_mask(stays=)` on all four planners and the baseload (None = old behaviour); eco gaps → occupancy `away_work` in `_update_occupancy` and `occupancy_state_now`; payload `booking`, panel `#prsbook` (`_renderBooking`) and the Mode popover. Pipe heating (`DeviceType.PIPE_HEATING`, `pipe_heating.py`: `parse_table`, `hours_per_day`, `effective_temp` (wind factor), `plan_quarters` – windows of P = max(1/share, switching-limit cycle) quarters from midnight, one block per window in its middle half at the cheapest offset, `thermostat`, `may_switch`): planner `pipe_profile` = fixed load in `uncontrolled` (not in the LP), `PlanResult.pipe_quarters`; spec `pipe_fraction_72h` from `pipe_outdoor_72h` (hub forecast + offset of the device's outdoor sensor) and `wind_72h` (weather forecast `wind_speed`, unit from `wind_speed_unit`); real time `_update_pipes` → `_pipe_want` (thermostat when the pipe sensor reported within 3 h, else the quarter plan) → distributor `planned_kw` = nominal / 0; `_actuate_pipe`: switching limits (`_pipe_switch_ts`, persisted `pipe_switches`), `PIPE_MIN_SWITCH_S` 60, on always allowed below critical, overload may switch off; notification `pipe_frost` after `CRITICAL_WARN_S` 300; card attributes `pipe_*`; live power = nominal while the switch is on. 2.25.0 recorder: `_unrecorded_attributes = frozenset({MATCH_ALL})` on the sensors with large live attributes (device plan = card contract, total plan, energy price, grid tariff, shadow benefit, occupancy, status text) – the device plan sensor alone grew the database by hundreds of MB per device; cards / panel read live states, history calls use `no_attributes`. `bedroom_state` no longer falls back to follow_house (house same state / 12 h; `ROOM_STATE_MAX_H` removed). Panel frame and look: left menu `.side` (`PCP_TABS` + `PCP_ICON`, Settings sections `.nsb` in `#nsub`; host attribute `collapsed`, localStorage `pc-collapsed`), phone bottom menu `.bnav` (`PCP_BNAV`) + *More* sheet `#more` (≤ 760 px; the in-page `.subs` bar only on phones or with the menu collapsed), header `.phd` (`#ptitle`, `PCP_SUM`, status `#pills`) with Occupancy / Mode menus (`_renderHead`, `_pop`, `_renderPop`: `select.select_option` on `entities.occupancy_select` / `mode_select`, departure / arrival via `datetime.set_value` / `clear_time`, ids from `settings` by key – `_setEnt`); page switch `_go(tab, sub)`. Appearance on *Settings → General* (`#appear`, `_applyTheme`): host attributes `nordic` (own tokens mapped onto the HA variables – also reach the object cards) and `dark` (Nordic: Auto = `hass.themes.darkMode` / Light / Dark; HA style: the HA dark mode); localStorage `pc-style` (`nordic` default / `ha`) and `pc-theme`. Chart colours are tokens `--pc-c0…c9`, `--pc-base/base2/meas/grid/fc/link`, `--pc-l1…l3` / `--pc-v1…v3` with light and dark values (used as `var()` in SVG attributes). Inter variable font bundled in `www/fonts` (SIL OFL, `Inter-LICENSE.txt`), declared on the document by `pcFont()` (@font-face does not work in a shadow root) as "PC Inter". 2.24.1: `_ev_prefer_power(running=)` never cuts slot `first` of a running charge (each hourly plan cut its first quarter below `opt_min_kw` → pause hh:59–hh:15); hh:59 plan inputs via `_async_price_inputs(start)` (baseload, price series, 15-min spot for any start; `async_run_price_update` = inputs for the current hour + assign) → `_plan_base` / `_plan_series` / `_plan_sq` used by the main, shadow, reference and step-advice planners, `plan_baseload_72h`, `total_plan_72h` and the plan log (the live `price_series` stays with the current hour – the hour-close bookkeeping indexes it by the closing hour); plan log has `alpha` / `beta` / `zone` per heater; panel chart axis labels via `pcTick` (unrounded – a 6 kWh/h scale has 1.5 steps); card EV *Ready by* on its own row (a datetime-local input is too wide for `.row2`). 2.24.0 relays rounded to whole slots only where the hour has room (`_postprocess_switch(room_h=…)`, `room_for()` in `_solve_lp`); `_postprocess_ev` first trims an hour where the EV no longer fits (dearest slots) and re-places that energy; comfort tolerance (`ControlSettings.comfort_tolerance_c` 0.5, number `comfort_tolerance`, spec `comfort_tolerance_c`): zone slack `s_lo` capped at the tolerance, below it `s_firm` at `COMFORT_FIRM_NOK` 5000 (bedroom zones `COMFORT_FIRM_BEDROOM_NOK` 500 < sleep limit 1000); `_learn_warmup` skips only when the plan expected to miss comfort − tolerance − 0.3; EV losses (`ev_loss_shares`: warm/cold share at +15/−10 °C, warm for `EV_BATTERY_COOL_H` 3 h after plug-in/charging via `_ev_warm_ts` → spec `plugged_h`; need row Σ(1−L)·p ≥ need, unmet in battery kWh; fallback divides by the mean efficiency; settings `ev_loss_warm_pct` 8 / `ev_loss_cold_pct` 20, numbers `ev_loss_warm` / `ev_loss_cold`), optimal current (`ev_opt_min_a` 16 / `ev_opt_max_a` 25 → spec `opt_min_kw` / `opt_max_kw` via `ev_opt_range_kw`; LP soft limit above `opt_max_kw` at `EV_HIGH_CURRENT_LOSS` × price; `_ev_prefer_power` shrinks block edges below `opt_min_kw`; distributor tops a charging EV up to `opt_min_kw` from unused room after pass 2); EV post-steps order: `_postprocess_ev` → 2× (`_ev_shape_hours` – each hour's energy as one even current, only if extra cost < pause penalty – → `_merge_ev_blocks(running=spec charging)`: a running charge that the plan would pause gets an anchor slot at `past` and the next block is relocated to it if cheaper than the penalty) → `_ev_shape_hours` → `_ev_prefer_power`; live: `ev_house_avg_kw` (house load without EV averaged `EV_HOUSE_AVG_S` 300 s, ≤ half the time left in the hour) in the feed-forward, `resume_margin_a` `EV_RESUME_MARGIN_A` 2 (capped by the grant) after 0 A, `distributor.last_ev_limit`; `ev_event` log (`_ev_events`, runtime `ev_events`, card attribute `ev_events`, `_ev_zero_reason`); settings group *EV charging* (EV numbers moved from *Limits & command patience*) and *Heating comfort*; card *Ready by* is a datetime-local field (`pcWhen`, `pcLocalInput`, `_setFinish` takes date+time); heater card top line shows `entities.room_temp` live (then the device's own reading). Decision log (`decision_log.py`: `DecisionLog` with `MinuteAverager` – flattened numeric means per minute, `_a` keys also `_max`; `plan()` / `event()`; daily `<config>/power_controller_log/YYYY-MM-DD.jsonl`, `cleanup` after `ControlSettings.log_days` 14 (number `log_days`, settings group *Decision log*), `export_gz`); coordinator `_log_cycle` (end of each 10-s cycle, writes the buffer once a minute via the executor), `_log_device`, `_log_plan` (after each plan: 24 h per device incl. targets / predicted temps / setpoints, caps, baseload, prices, outdoor, `control.to_dict()`), `ev_event` also logs; disabled without `hass.config` (tests); download `DecisionLogView` GET `/api/power_controller/decision_log?days=N` (admin, gzip), websocket `power_controller/decision_log` (days, files); panel card `#dlog` (`_logInfo`, `_downloadLog` via `hass.fetchWithAuth`). 2.23.3 EV blocks: `EnergyPlanner._merge_ev_blocks` after `_postprocess_ev` (LP path only, not the greedy fallback; main planner only – shadow/reference/advice planners keep the default 0 = off): repeatedly relocates the block that is cheapest to move into the other blocks (top up, then widen at the cheaper edge, within `room_h`, min power, deadline); moved if shorter than `ev_min_block_h` or the extra cost < `ev_pause_penalty`; settings `ControlSettings.ev_pause_penalty_nok` 3.0 / `ev_min_block_h` 1.0, numbers `ev_pause_penalty` / `ev_min_block`; `ev_blocks()` helper. EV finishing (`ev_finishing` / `ev_planned_kw_now`: charging, committed, SoC reading below target and need ≤ nominal × `EV_FINISH_H` 1 h → planned at nominal for the distributor, also while the car reports SuspendedEV for ≤ `EV_FINISH_CAR_PAUSE_S` 900 s with current offered (`_ev_car_pause_since`); target reached → 0 and Charge Control off); planning at ≥ `PLAN_NEXT_HOUR_MIN` 55 min starts with the next hour (the hh:59 run made 1-min EV starts), `past_slots` also skips a quarter with < `PLAN_SLOT_MIN_LEFT_MIN` 5 min left. 2.23.2 month caps (`EnergyPriceEngine.safe_day_cap_kwh` / `_month_caps`: every remaining day of the month at the level that keeps the top-3 mean ≤ step − buffer given the peaks already set, never above step − buffer; today's peak and the 3rd-highest finished day still allowed; `hourly_cap_series_72h` gives later days that cap); the buffer is a setting (`ControlSettings.tariff_buffer_kwh` → `EnergyPriceEngine.buffer_kwh`, number `capacity_buffer`; `TARIFF_BUFFER_KWH` is only the default); planner `elapsed_min` → `past_slots`: quarters of the running hour that are over get no EV energy (the plan starts at the top of the hour; LP, `_postprocess_ev(first=)`, fallback); `_actuate_ev_charger` stops (Charge Control off) only when `ev_energy_needed_kwh` ≤ 0.05 with an SoC reading, otherwise pauses; EV pause check counts power/current only when reported ≥ `EV_PAUSE_FRESH_S` 20 s after 0 A (`_ev_still_charging`) – a suspended Wallbox keeps the last ramp-down reading. 2.23.1 status text empty when there is nothing to tell (`ALL_NORMAL` = ""); panel holds its height and scroll position across the 10-s update (`_scroller`, `_updateNow`), thermal zones redrawn only on change (`_tzSig`). 2.23.0 EV currents as TxDefaultProfile (`ocpp_charge_rate_data`, no transaction id, sent before Charge Control on – quietly, `_send_ev_limit(quiet=True)`); pause check `_ev_pause_since` / `_ev_check_pause` / `ev_pause_ignored` → Charge Control off after `EV_PAUSE_VERIFY_URGENT_S` 60 (safe mode / `urgent_now`) or `EV_PAUSE_VERIFY_S` 300, at once if 0 A is refused while urgent; notification `ev_pause_failed`; manual control of an uncommitted charger (`async_ev_manual`, service `ev_manual`, runtime `ev_manual_a`, card buttons + *Current offered*; release hands back at the manual current); notifier `RECOVERY_TEXT` → "back to normal" message (`resolved`, category `resolved`, same tag) when a sent alarm clears. Also 2.23.0: zones' outdoor openings vs. inner doors (`zone_doors.py`: `parse_doors`, `outer_sensors`, `learning_block` with `INNER_DOOR_DT_C` 1.0, `window_hold`; settings `inner_doors`, websocket `power_controller/doors`, panel card `#doors`; `zone_opening_block` gates zone learning, warm-up learning and the mode/fan too-cold check; `zone_window_hold` → eco in `_actuate_climate_heating`, transition clears `_last_switch_ts`, `ControlSettings.window_eco_hold_min` / number `window_eco_hold`; per-sensor opt-out `eco_hold_off` – settings, websocket `doors` field, zone payload `outer[].eco_hold`). Grid operator values: hub option `operator_statistic` (external statistic id, config-flow dropdown from `async_list_statistic_ids` with custom value), `_async_operator_hour_stats` / generic `_async_hour_stats` (unit from `get_metadata` for external ids), `clean_hours(operator=…)` – operator hours up to `operator_until` as they are, meter after; `operator_diffs` (> `OPERATOR_DIFF_KWH` 0.2 and 10 %) → notification `operator_diff:<day>` (repeat 7 days). Written for Elvia; not tested against a real Elvia statistic (owner is on BKK). `clean_hours`: catch-up hour after a gap (missing rows or < `ZERO_HOUR_KWH` 0.02) is spread also when plausible, gap ≤ `MAX_CATCHUP_GAP_H` 12 and after real data (fuse-limit rule unchanged beyond). Daily peak corrections (`EnergyPriceEngine.peak_overrides` / `measured_peaks`, `set_peak_override`, `apply_peak_overrides` also at the end of `rebuild_month`, `peaks_table`; store `peak_overrides` + `measured_peaks`; `async_peak_override`, websocket `power_controller/peaks`, payload `daily_peaks`, panel card `#peaks` under Grid prices). `plan_baseload_72h` = the baseload snapshot of the last plan (aligned with `plan_start`) for the payload / plan history – `baseload_72h` is rebuilt at every hourly rollover; price-update `expected` = plan total by offset (baseload no longer double-counted). 2.22.2 relay guard (`_actuate_switch`: minimum time counts from the entity's `last_changed`, whoever switched it; water-heater relays `MIN_HOTWATER_RELAY_SECONDS` 900 and safe mode no longer forces; `relay_foreign_change` counts changes by others against `_relay_cmd`, ≥ `RELAY_FOREIGN_MAX` 3 within an hour → `_relay_backoff` 1 h + notification `relay_conflict`; an overload may still switch off). *Energy part* tile: main value = the chosen model, the other two small (`PriceEngine.energy_price_for_model`, `kpi.price_now.energy_by_model`, payload `price_model_key`); price chart: forecast energy / spot in amber. 2.22.1 Price page *Energy part* tile (strømstøtte + raw spot – replaced in 2.22.2); `price_now.energy` now includes the supplier mark-up (was in the grid part). 2.22.0 floor heating (device option `floor_sensor_mode` + `air_temp_sensor`; `zone_is_floor`, `zone_ref_temp` = air (20 °C default) used as the zone's loss reference in learning and in the planner (`ref_temp_c` → `_ref_series`), `seed_floor_parameters`, FLOOR_MAX_PREHEAT_C 1.5, steps with |ΔT| < 0.1 °C skipped; zone signature in `zone_sensors` gets "floor"), zone learning uses the minute-average power (`_zone_power_acc`), panel: `data-mi` values open HA's more-info (`hass-more-info`), payload `tile_entities` + `kpi.grid_seen_age_s` for the grid dot, report `KEEP_DAYS` 1830 and backfill as far back as `KEEP_DAYS` (`consumption_backfill_days`). 2.21.1 zone model guards (`ThermalZoneModel.at_limit` → status `unreliable`, `plan_params` = seed values while unreliable; zone model + warm-up margin reset when the zone's room sensors change – runtime `zone_sensors`; RLS step skipped when a zone heater's power source is `assumed`). 2.21.0 hot-water tank as a store (planner `_add_hotwater`: floor = minimum temperature in every hour – `min_temps_72h` no longer nominal in comfort hours; ceiling = nominal, the heater's own thermostat limit; legionella slots and the passive cool-down after them may exceed it) and notification `device_dead` (`device_dead()` / `WATCHED_ENTITIES` per device type: control / power / connector-status / state entity unavailable ≥ `DEVICE_DEAD_S` 30 min, room thermometer no report ≥ `ROOM_TEMP_SILENT_S` 3 h; also `device_warnings` on the card; water heaters keep `hotwater_health`, appliances only their power sensor). 2.20.1 user manual `docs/USER_MANUAL.md` (keep it up to date with every feature change), service `clear_time` (arrival/departure cannot be emptied via datetime.set_value), Departure listed before Arrival. 2.20.0 Reports page: `report.py` ConsumptionLedger (daily kWh/NOK/peak per device, store `consumption`, one-time backfill of the meter's daily totals – `consumption_backfilled`; websocket `power_controller/report` {period}) and benchmark = a second `ShadowEvaluator` `reference` (same_capacity=False, own peaks; `shifted_kwh`) fed by `reference_planner` (flat price, caps 999, hourly) with the same start-of-hour plan booking; `benchmark_payload`, `BENCHMARK_SOURCES` (quoted studies – keep faithful). 2.19.0 step advice (`step_advice.py`, daily from `STEP_ADVICE_HOUR` with a second `advice_planner` LP at the next step's caps, `hourly_cap_series_72h(step_kw=…)`, `accept_step`, notification `step_advice` with `PC_ACCEPT_ADVICE`, websocket `power_controller/step_advice`, runtime `step_advice` / `step_advice_history`) and local spot forecast (`spot_forecast.py`: shape by day type, level reversion 0.8/day to the 14-day median, temperature slope after 14 days of `outdoor_history`, optional `spot_forecast_entity`; accuracy `spot_forecasts` → `forecast_errors`). 2.18.0 heater mode / fan (`climate_modes.py`; device options `control_hvac_mode` / `control_fan_mode`, default heat / auto, None = never; set on commit, every night at `control.climate_reset_hour`, and after 30 min more than `control.climate_shortfall_c` below the plan target while off-normal – not while PC limits the heater or a window is open – with notification `climate_restored`; zone learning and warm-up learning skip while off-normal; card attribute `mode_manual`; owner allowed set_hvac_mode / set_fan_mode on committed heaters). 2.17.3: shadow on but no hour booked → payload `shadow.waiting` (panel: starting, not off). Settings sub-tab *Grid tariff* renamed *Prices* with sections Energy price (`section: price`), Grid prices (`section: tar`), Supplier mark-up.

---

## 2. Architecture
Four loops in `coordinator.py`:

| Loop | Frequency | Does |
|---|---|---|
| 1 Price & tariff | hourly :00, new Nord Pool data, setting changes | 72-h price series, hourly consumption, capacity step |
| 2 Planner | hourly :59, any user change | 72-h LP per device + shadow plan (executor thread) |
| 3 Real-time | every 10 s + grid sensor events | limits, overload acceptance, distribution, **all actuation** |
| 4 Slow | every 60 s | RLS thermal learning, legionella tracking, persistence |

**Plan time base:** plans are solved at xx:59 with index 0 = the hour being solved (`plan_start`).
The planner runs in 15-minute slots (`plans_15m`, `plan_slots`, `slot_idx(now)` – used by the
real-time loop); `plans_72h` / `plan_result` are the hourly view for UI, history and the shadow
(`_apply_plan_result`). Never read "now" with `[0]`.

### Pure Python (no HA imports, unit-tested)
| Module | Responsibility |
|---|---|
| `const.py` | enums, config keys, IT-grid helpers, `VERSION` |
| `price_engine.py` | price models, 72-h series, spot forecast, holidays, capacity peaks, hourly allowance, baseload |
| `grid_tariff.py` | editable grid tariff (versions, periods, fees, VAT, capacity steps, presets) |
| `planner.py` | 72-h LP (scipy HiGHS, time limit) – zones, setpoints, EV, hot water, switches, legionella; fallback |
| `distributor.py` | real-time allocation by priority/plan, lending, EV feed-forward |
| `limiters.py`, `overload.py` | tariff limit now, phase limits, overload acceptance state machine |
| `thermodynamics.py` | 1R1C zone model + RLS |
| `shadow.py` | Norgespris vs. spot shadow evaluation |
| `occupancy.py` | occupancy states, home-office days, comfort masks |
| `card_model.py` | card status mapping, next action, 24-h windows, plan index |
| `energy_meter.py` | HourEnergyTracker (energy this hour, close-on-detect, rolling 60 min), rebuild_month from statistics |
| `ev_car.py` | the car's own data: charge timer window, preheating, outdoor temperature (2.28.0) |
| `arrival.py` | extra heating time before an arrival, start of the warm-up (2.29.0) |
| `pipe_heating.py` | heating cables: hours per day, blocks, heat account, switching limits, thermostat (2.25.0, 2.30.1, 2.30.2) |
| `floor_heat.py` | a floor heater in a room with other heaters: learned heat loss up / down, power to hold the floor (2.30.1) |
| `external_heat.py` | detects heat the controlled heaters did not give, e.g. a fireplace (2.29.0) |
| `logbook.py` | describes `power_controller_command` for the logbook (2.29.0) |
| `meter_watch.py` | which hours a meter outage touched (2.27.0) |
| `notifier.py` | notification rules: dedupe, quiet hours, snooze, acknowledge, actions, notify service call |
| `hotwater_model.py` | learning tank model: standby loss, heat-up, hourly use profile (workday/day off) |
| `appliance_model.py` | household appliances: state/time parsing, Home Connect Alt role detection, program energy register, expected load |
| `appliance_control.py` | which entity of a known machine does what (by integration + translation key), start times, cheapest start (2.31.0) |
| `appliance_actions.py` | coordinator mixin: status, start / stop / start buttons and the preview for the card of a known machine (2.31.0) |
| `appliance_limiter.py` | coordinator mixin: the limiters pause and resume a running program, in distribution priority order (2.31.0) |
| `actuation.py` | command patience (`should_send_command`), control settings, EV minimum-SoC deadline |
| `status_text.py` | household status text (what the household notices) for `sensor.power_controller_status` |
| `schedules.py` | own schedules: blocks per weekday, 72-h mask, summary, store with device assignments |

### Home Assistant layer
| Module | Responsibility |
|---|---|
| `__init__.py` | setup/unload, `ConfigEntryNotReady`, services, websocket `power_controller/overview`, static path, card auto-load (`add_extra_js_url`), admin panel (`panel_custom`) |
| `coordinator.py` | loops, persistence, actuation, shadow, occupancy, `device_attributes()` (card contract), `overview_payload()` (panel feed) |
| `config_flow.py` | hub → zones → devices; options: hub settings, home-office weekdays, grid tariff editor |
| `storage.py` | `Store` wrapper (settings, runtime, peaks, shadow, occupancy, thermal models) |
| `sensor/number/select/switch/datetime/time/binary_sensor.py` | entities |
| `www/power-controller-object-card.js` | object card + visual editor (vanilla web component) |
| `www/power-controller-panel.js` | overview panel (Overview / Price / Plan / Distribution / Devices / Priorities / Schedules / Settings) |

### Frontend contracts
- **Object card** reads only `sensor.pc_<device>_plan` attributes (`coordinator.device_attributes`):
  `name, device_type, committed, priority_now, ui_status, dist_status, dist_reason, live_kw,
  allocated_kw, nominal_kw, plan_24h, setpoint_24h, predicted_temp_24h, window_start, next_action,
  plan_start, legionella_hours, hold_remaining_s, plan_priority, entities{committed, priority_now,
  control, comfort_temp, eco_temp, nominal_temp, target_soc, finish_by, runtime_hours, …}` plus
  per-type values, `forecast_only`, `governor` (PI diagnostics; `setpoint_out` is calculated, not necessarily sent –
  the device's own setpoint is the climate entity's), `governor_enabled`. A value opens `hass-more-info` for its entity through
  `_mi(id)` (2.30.3; same helper on the panel and the house card): a new value with an entity gets it too. Actions are plain services: `homeassistant.toggle`, `input_number/number.set_value`,
  `datetime.set_value`, `climate.*`, `water_heater.*`.
- **Panel** has one page per module (Overview / Price / Plan / Distribution / Devices / Priorities).
  It reads `power_controller/overview` (admin websocket: kpi, plan, `flow` incl. lending `edges`,
  `norgespris`, 7 `occupancy_days`, `plan_history`, `history_entities`) plus recorder history and
  statistics, and calls `select.select_option`, `switch.toggle` and
  `power_controller.set_priorities`.
- Styling: HA theme variables only (`--primary-color`, `--card-background-color`,
  `--ha-card-border-radius`, `--ha-card-box-shadow`, `--state-climate-heat-color`, …).

---

## 3. Key design decisions (and why)
1. **LP instead of MILP** – the MILP hung for minutes; LP + post-processing solves 10 heaters + EV < 1 s.
2. **Priority = penalty weight**, not planning order; equal priorities rotate daily.
3. **Heaters get setpoint trajectories** (pre-heat ≤ +2 °C); heaters in a zone share one temperature.
4. **Hot water:** tank model with sensor, daily energy quota without; legionella in cheapest 2 h block.
5. **Cost-neutral capacity limit:** max(step − buffer, today's peak, 3rd-highest other day).
6. **Only planned loads get power**; idle reservations are lent; EV behind deadline may borrow.
7. **Grid tariff is data** (versions per year, editable in UI); BKK 2026 only a preset.
8. **Overload acceptance** inverse-time per phase; planner uses rated limits. The user sees the budget as *overload reserve*; recommended
   values per type of fuse are in manual section 5.7 and the form's help texts (keep them the same).
   2.30.3: `distributor.distribute(oa_state, rated_a)`: a **running** device needs phase room for what it draws, without the margin
   (`ev_safety_margin_a`, 1 A, only kept before a start; the EV's feed-forward always keeps it, except while it holds). On an *accepting* phase running devices are reserved first (`kept`), nothing
   starts, and the EV holds its current (`tolerates()` → `hold_a`). An overload the controlled devices made since the phase was last OK
   (`_own_overload`, a lender that needs its power back) is corrected at once. *Limiting* = plain priority order.
   Known: a stepless heater (not EV) is only turned down when there is room for less than 25 % of its nominal power.
9. **Departure time is for planning only** (since 2.26.0 a later arrival / departure ends the trip / stay); Away→Arriving when pre-heat starts, Arriving→Home at arrival. Mode Home ends the trip (`_end_trip`): a departure that has passed is cleared (2.30.3), or the plan
   stays out of town.
10. **Shadow evaluation never actuates** and carries its own state (no "saving" by being colder).
11. **Occupancy drives comfort** when not out of town; a device's own schedule (or HA schedule
    helper) wins. Two separate inputs: **Mode** (Home/Away/Arriving = days ahead) and the **Occupancy
    select** (Home and awake / Sleeping / Away = now; home office is plan input only since 2.15.0).
    The select decides the first 2 plan hours, the **house schedule** (2.15.0: week grid of 48 cells per
    weekday, codes H/A/S in `occupancy.house_week`; public holidays use Sunday; home-office weekdays
    Mon–Sun turn Away into home office) decides later hours. Old clock times are converted once by
    `ensure_house_week`; the time entities are removed at hub setup. Home and awake never lowers comfort
    rooms (also in real time); Away after the scheduled return keeps the house warm; Mode Away ignores
    the select. Bedrooms with an own schedule: sleep = house sleep outside the schedule's comfort blocks.
    2.16.0: both selects can also follow the owner's presence automation through an input_text
    (Settings → Presence, *Auto change*); matching is case-insensitive, one option per text per select.
12b. **15-minute LP with hourly capacity rows**; thermal/tank temperatures are sparse state variables.
12c. **Command patience**: min step + min interval; urgent (warning / OA limiting / projected over
    allowance) only for reductions. EV without deadline = delay penalty; minimum SoC deadline fixed
    per plug-in session. Heater type stepless/on_off affects distribution and live-power fallback.
12d. **Lending:** stepless heaters lend grant − live − margin (`distributor.lendable_kw`); on/off lend all
    when idle. Regulated heaters (PI governor) use `ControlSettings.regulated_min_interval_s` (30 min) via
    `coordinator.command_interval_s`; PI offset hysteresis 0.75 °C; `_planned_setpoint` uses the hourly
    max; pre-heat blocks are one step (`planner._heating_setpoints`).
12e. **Thermal models** keep bookkeeping (seed, samples, error EMA, hourly history, frozen/manual);
    `coordinator.thermal_zones_payload()` and service `thermal_model` (reset/set/freeze/unfreeze).
12a. **Uncommitted devices are planned as a forecast** (flat, never shifted) and added to the
    baseload the optimiser sees. EV only when connected AND charging.
12. **Committed card hides mode buttons** (targets only); uncommitted card = normal controls.
13. **Super-user vs. users:** overview panel is admin-only; object cards go on everyday dashboards.
14. **Robustness:** service calls via `_safe_call`; one failing device never stops the loop.
15. **Everything persists** across restarts.
16. **(2.14.0) A higher capacity step needs the user's approval** (`price_engine.approved_tariff_kw`,
    `pending_tariff_kw`); while pending, the hour allowance is only the step in use.
17. **(2.14.0) The occupancy select applies until the next scheduled change**, not blindly for two
    hours. Bedrooms have their own select (2 plan hours, real time); since 2.25.0 it is never reset by
    Power Controller (owner handles it in automations). Living rooms get `comfort_lead_min` (60/30/0 by model status).
18. **(2.14.0) Mask precedence:** own schedule > HA schedule helper > occupancy.
19. **(2.14.0) Short runs of simple appliances** are corrected out of the hour projection
    (`short_run_kw`); phase limits are never corrected.
20. **(2.26.0) Uncontrolled load comes out of the hour budget** in `distributor.distribute(uncontrolled_kw=…)`
    (grid − committed live − short runs, averaged like the EV's house load); the EV grant is exempt, because
    `compute_ev_feedforward_amps` already subtracts the house load. EV delay cost: `planner.ev_delay_cost`
    (0–24 h free, 24–48 h a fifth, then full). `ThermalZoneModel.implausible` (alpha more than 8 times off
    the seed) → the plan uses the seeds. Device specs count from `occ_start` (= the plan's start), not from now.
21. **(2.26.0) Residence type** (`const.residence_type`, hub option `residence_type`): order of Departure /
    Arrival in the UI, and for part-time houses the departure as the EV's deadline (`ev_leaves_at`).
22. **(2.27.0) High hour after a meter outage** (above step − buffer) is kept out of the daily peaks until the
    user confirms it: `MeterWatch` marks hours, `clean_hours` / `check_hour` decide, answers in
    `coordinator.hour_decisions` (hour → decision + the value shown). Operator values are never questioned.
23. **(2.27.0) Acknowledge** (`Notifier.acked`) lasts until the condition clears; kept for `ACK_RESTART_HOLD`
    after a restart, because dead sensors take up to 3 h to be detected again.
24. **(2.28.0) The car's own data** (`ev_car.py`, read only): `ev_charge_block` (away / outside the car's timer) stops
    charging, also *Priority now*. Planner: `charge_mask_15m` and `preheat_15m`; the preheating is a fixed load kept in
    `PlanResult.ev_preheat` and included in the EV's plan – use `ev_charge_plan()` for charging only.
    A preheating car sorts with *Priority now* in the distributor.
25. **(2.30.1) One room = one model.** A zone has one temperature, one alpha / beta, learned from the heat of all its
    heaters. `zone_is_floor` = ALL its heaters have a floor sensor; a single floor heater among others is
    `floor_in_room`: it never describes the room (`zone_temp_devices`), holds its own floor (`floor_heat.py`), and its
    heat goes into the room equation. The floor temperature is the CONFIGURED sensor: a thermostat's `current_temperature`
    may be the air although it regulates on the floor. Never split a room into two models or zones (owner's decision).
26. **(2.30.1, 2.30.2) Cable switching limits are hard, for planned switchings** (relay wear, owner's decision): never advise 0 or raise them to hide a
    fault. Without a pipe sensor the plan says when and the heat account (`_pipe_owed`, persisted) says how long;
    `may_switch(on=True)` needs room for the switching off, `may_pause` keeps the cable on when it could not come back.
    A plan made at xx:59 starts a minute later: clamp a negative slot index to 0, never treat it as "no plan".
    2.30.2 (owner's decision): only the plan's / thermostat's switchings count. The limiter's cut and return go into `_pipe_limiter_ts`
    (display only) and are never refused by the count. `_pipe_cut` keeps the block alive meanwhile, so `pipe_wants_on` does not
    depend on what the limiter does; a cut lasts `PIPE_LIMITER_PAUSE_S`, as nothing else would stop the relay from chattering.
27. **(2.30.1) Away → Arriving only from `PlanResult.warmup_start`.** `arriving_auto` marks an Arriving set by Power Controller;
    only that one goes back to Away. Real-time comfort from Occupancy applies in Mode Home only, never over an own schedule.
28. **(2.31.0) Dishwasher / washer control.** Only the HA device is configured; `detect()` recognises `home_connect` and `localthings` by
    translation key. For a recognised machine the `appl_*` entity fields are ignored (they may point to another integration). Never start
    a machine without a user's tap or automation (owner's decision); the type stays in `READ_ONLY_TYPES` and a waiting program is a
    fixed load. Home Connect: one call, `set_program_and_options` (delay in seconds, max 86400). LocalThings: program, options, `finish_by` (a clock
    time, minutes), then the start button. `ApplianceModel.sent` is the start that was sent: it gives the times while the machine
    waits, and becomes an error when the machine has not answered in 180 s. Program keys differ only in `norm()` between
    Home Connect and Home Connect Alt; `adopt()` renames the register. Tested against simulated machines and Home Connect's real service schema only.
29. **(2.31.0) Limiters may pause and resume a running program** (owner's decision), only when `appliance_may_pause` is ticked in the machine's settings (default off; not on
    the card and no switch – owner's decision; `register_subentry` copies it to `committed`) and
    has a pause **and** a way to resume. Never stop, start or move one. Order = distribution priority. In `distribute()` a running program is an
    on/off device charged with its planned rate (`_by_rate`); it neither lends capacity nor resumes on lent capacity. Without a power sensor its
    draw is hidden in the house load, so `_limiter_trial` asks "would it have to go if it used its nominal power?", and `_limiter_gain`
    checks on the grid meter whether the pause helped (if not: resumed, next try in 30 min). Times (min 5 min pause, 10 min run, no hour-pause after hh:55)
    are constants at the top of the file. `_limiter_reserve` lets the next plan make room for the rest. A user's resume (`leave="user"`) or an opened door
    (`leave="door"`) ends the limiter's say for that program. Pause state is stored at once, so a restart does not leave a machine paused.

---

## 4. Owner preferences (working style)
- Practical/operational; traceable status; no silent merging of features.
- Rigorous testing and honest statement of what is and isn't tested.
- Each version delivered as a complete ZIP with updated CHANGELOG (and README when features change).
- Recommendations tied to the actual problem with a concrete proposal.
- Theme-aware, polished UI; mobile matters (the HA companion app).

---

## 5. Development workflow
```bash
pip install pytest numpy scipy
pytest -q                     # 530 tests
node --check custom_components/power_controller/www/*.js
```
- HA-stub tests (`test_options_flow_tariff.py`, `test_coordinator_card_contract.py`) skip when real
  HA is installed.
- Per change: update `CHANGELOG.md`, bump `manifest.json` **and** `const.VERSION` (cache busting),
  keep `strings.json` and `translations/en.json` identical.
- CI: `.github/workflows/validate.yml` (pytest, hassfest, HACS).
- CI status after 2.6.1: tests pass; hassfest and HACS issues fixed (description, topics and MIT license are set on GitHub). Brand icon in `custom_components/power_controller/brand/`, logo SVGs in `docs/logo/`.

---

## 6. Known gaps / next steps (priority order)
1. **Run in a real Home Assistant** and fix what breaks; add `pytest-homeassistant-custom-component`
   tests (coordinator, config flow, entities, websocket, panel registration).
2. Verify OCPP service names/parameters against the installed OCPP integration.
3. Object card: optional editing of *Comfort temperature during* (stored in config entry options).
3b. Owner's plan: calendar/schedule entity for home office and home/away events feeding the planner (the house schedule in 2.15.0 covers the weekly pattern).
4. EV: 3-phase chargers not supported; SoC defaults to 50 % without a sensor.
5. Water heater without sensor: legionella completion inferred from power draw.
6. Consider HA config subentries instead of separate zone/device entries.
7. Validate the shadow evaluation against real bills over a few months.
8. **Owner's plan for the open items (agreed 2026-12-01):**
   - 2.19.0 – #21 step advice and #22 spot forecast: **done**.
   - 2.20.0 – **done:** #19 consumption report (per device/category, day/week/month/year, recorder long-term
     statistics + own hourly records, new *Reports* page) and #20 benchmark/KPIs (reference run without
     optimisation; kWh/NOK saved, NOK per kWh shifted, peak change, extra energy used by pre-heating;
     compared with documented ranges – quote sources, never invent figures).
   - Later (owner chose the manual first, 2026-12-01) – EV preconditioning (deferred by the owner in 2.14.5): a *Departure* time per charger, a
     small current from ~30 min before; TxDefaultProfile only, never limit_amps (OCPP rule).
   - **Done (2.20.1):** #18 full user manual, **in English** (`docs/USER_MANUAL.md`, linked from the README):
     installation, setup step by step, concepts, panel page by page, cards, notifications,
     troubleshooting/FAQ – incl. house schedule, presence, price lists, supplier agreements, heater
     mode/fan, step advice, forecast.
9. Check the Norgespris vs. spot comparison against real bills over a few months.
10. **Ideas discussed 2026-12-02, not decided:** (a) learning from *Plan vs. actual* – today it is shown
    only; candidates are a learned baseload profile (replacing the two fixed baseload numbers) and a
    bias correction of the spot forecast from `forecast_errors`. (b) Coupling between thermal zones
    (heat flow through an open inner door, a sensor per door) – needs a coupled zone model (RLS over
    a temperature difference) and the planner's zones solved together. **Step 1 done in 2.23.0**
    (owner's choice 2026-12-06): outdoor vs. inner openings, learning gate by temperature difference,
    eco hold. Step 2 (coupled model) to be decided after a few weeks with door data.

---

## 7. Entity overview (hub)
- Sensors: energy price, grid tariff, limit now, hour allowance, energy this hour, monthly max,
  monthly energy/cost, capacity charge, grid power, currents L1–L3, total plan, occupancy,
  Norgespris benefit.
- Selects: mode, tariff step, priority profile, price model, shadow comparison model.
- Numbers: price-model values, mark-up, VAT, baseload, internal limit, grid-tariff periods/default/fee,
  shadow extra fee, overload settings (options).
- Switches: Home Office Today/Tomorrow; per device: Committed, Priority Now.
- Datetime: arrival, departure, EV finish-by. (The time entities for wake/leave/return/bedtime were replaced by the house schedule in 2.15.0.)
- Number per heating device: temperature correction ±2.5 °C (`temp_offset`, reset at sleep).
- Binary sensor: warning (overload state per phase, safe mode).
- Services: `set_priorities`, `recalculate_plan`, `reset_shadow_evaluation`, `set_home_office`, `clear_time`.
- Sensor: `sensor.power_controller_status` (status text). Per bedroom: `select.pc_<room>_bedroom_state`.
- Services: also `capacity_step` (accept/keep).
- Websocket (admin): `power_controller/overview`, `tariff_period`, `tariff`, `schedule`. Panel: `/power-controller`.

---

## 8. How to start a new chat
Upload the latest project ZIP (rename to `.txt` if needed) and write:

> "This is my Home Assistant integration Power Controller. Read `docs/PROJECT_HANDOVER.md`, run the
> tests, and then: <request>. Deliver a new ZIP with the version bumped and CHANGELOG updated."
