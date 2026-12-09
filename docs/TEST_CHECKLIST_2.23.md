# 2.23.3 – checklist

- [ ] EV a few percent below the target: once it starts, it charges without a break until the target is reached (connector history: one *Charging* period, not a 15-min block).
- [ ] At the target: Charge Control off, card *stop*.
- [ ] Settings → General → Limits & command patience: *EV Pause Penalty* 3 NOK and *EV Minimum Charging Block* 1 h; a larger charge planned over two night periods with similar prices shows one block on the card's plan strip. Set the penalty to 0 and the minimum block to 0 → the cheapest hours again (may be split).
- [ ] Overnight connector history: no *Charging* at hh:59 followed by *SuspendedEVSE* at hh:00.

# 2.23.2 – checklist

- [ ] Overview → *This hour*: allowed 4.565 kWh (with Dec 6 at 5.42 kWh); the plan's bars stay at or below it on later days.
- [ ] Settings → Prices → Grid prices: *Capacity Step Buffer* shows 0.15; set 0.25 → *This hour* allowed drops (4.465 with Dec 6 at 5.42) and the plan is made again; the value survives a restart.
- [ ] EV: charge with only 1–2 % left to the target, starting in the middle of an hour – it goes on until the target is reached; the card never shows *stop* while the car is below the target (only *pause*).
- [ ] EV planned pause: the charger goes to SuspendedEVSE, the power sensor may keep its last value – after 6 min Charge Control is still on, no *did not pause* notification, and charging resumes at the next planned start.

# 2.23.1 – checklist

- [ ] Scroll far down on the Overview, Devices and Settings pages and wait 30 s: the page stays where it is.
- [ ] Settings → Learned models: open a zone's section and wait 30 s – it stays open.
- [ ] With nothing going on, `sensor.power_controller_status` is empty (no "Alt normalt.").

# 2.23.0 – checklist for the first run in Home Assistant

Restart Home Assistant after the update and hard-refresh the browser. If something fails: note the item
and copy the log lines (*Settings → System → Logs*, filter `power_controller` and `ocpp`).

## EV pause keeps the session (TxDefaultProfile)
- [ ] During a running session, note `sensor.<charger>_transaction_id` and the session energy.
- [ ] Wait for (or force with a plan change) a pause: the OCPP log shows `SetChargingProfile` with
      `chargingProfilePurpose: TxDefaultProfile`, limit 0 – **accepted**.
- [ ] The connector goes to *SuspendedEVSE*, Charge Control stays **on**, the transaction id is **unchanged**
      (not 0), the card says "pause hh:mm (0 A, Charge Control stays on …)".
- [ ] At the next planned hour the current goes up and charging resumes **in the same session** (same
      transaction id, the session energy continues).
- [ ] An hour boundary during charging (e.g. 08:00) no longer drops the transaction id to 0.
- [ ] A new plug-in: the log shows the current (TxDefaultProfile) just before Charge Control on; the session
      starts at that current. If the charger refuses it before the session: no *did not accept* message,
      the current follows once the session runs.

## Charger that does not pause
- [ ] (If it can be tested safely) safe mode or an hour at risk with the charger ignoring 0 A: after about
      1 minute Charge Control goes **off**, notification *EV charger did not pause – Charge Control switched
      off*, log "the charger kept charging at 0 A – switching Charge Control off".
- [ ] A pause the charger follows never switches Charge Control off.

## Manual control (uncommitted charger)
- [ ] Set the charger to **Uncommitted**: the card shows Start / Pause / Stop and *Current offered*.
      Log: a TxDefaultProfile at the manual current (full current the first time) – the charger is not
      left at 0 A.
- [ ] **Start**: Charge Control on, charging at the shown current.
- [ ] **− / +** on *Current offered*: the charger's offered current follows (OCPP log / offered current sensor).
- [ ] **Pause**: 0 A, the session (transaction id) continues; the button becomes **Resume** → charging again.
- [ ] **Stop**: Charge Control off.
- [ ] Set the charger back to **Committed**: the buttons disappear, Power Controller controls it again.
- [ ] Developer tools → Actions → `power_controller.ev_manual` on a committed charger: refused with a message.

## Energy plan chart
- [ ] Overview → Energy plan: no planned hour (bars incl. baseload) above the red hour-allowance line,
      also between :00 and :59. Tooltip *Total* ≤ *Hour allowance* for future days.

## Meter outage catch-up
- [ ] A few minutes after the update (statistics rebuild, log "Meter statistics: N implausible hour(s)
      corrected … spread_from …"): today's peak in *Daily peaks this month* is the real one (≈ 4.2, not
      5.42), *This hour* shows "of 4.85 kWh allowed", the top-3 average drops (compare with the grid operator).

## Grid operator's hourly values (only with an operator integration, e.g. Elvia)
- [ ] Hub settings → *Grid operator's hourly values*: the dropdown lists `elvia:…`; choose it, save.
- [ ] A few minutes after the next hour: Month to date tile "grid operator's values to … , meter after";
      daily peaks / top-3 equal Elvia's Min side up to that hour.
- [ ] A day with a meter outage: notification *Meter corrected from the grid operator's values* listing the hours.

## Daily peaks (top-3)
- [ ] Settings → Prices → Grid prices → *Daily peaks this month*: every day so far, top-3 marked, the
      top-3 average equals the Overview's Capacity step tile.
- [ ] Yesterday (meter outage): type the grid operator's value, **Save** → *corrected*, the top-3 average
      becomes the operator's (4.31), the Overview tile follows. Log: "Daily peak … corrected to …".
- [ ] A few minutes after the next hour (statistics rebuild) and after an HA restart the correction is still
      there. **Measured** goes back to the meter's value.
- [ ] Today shows "today – not finished" and cannot be edited.

## Doors and windows
- [ ] Settings → Learned models → *Doors and windows*: *Add door*, pick a door sensor (the list suggests
      door/window sensors) and two zones, *Save* → "Saved: 1 door". Each of the two zone cards says
      "inner door to …".
- [ ] Open that door with both rooms at about the same temperature: no "learning paused". With a
      difference above 1 °C: "… open to … – learning paused" on **both** zone cards.
- [ ] Open an outdoor window: "… open – learning paused" at once; after 5 min the zone's heaters go to eco
      (card: *Window open – held at eco*, log "window open – held at eco"). Close it: back to the planned
      setpoint at once (log "window closed – back to the plan").
- [ ] *Window Open Eco Hold Delay* = 0: no eco hold (learning still pauses).
- [ ] Untick the airing window under *Outdoor windows and doors*, *Save*; leave it open > 5 min: the room
      keeps its planned temperature, the zone card still says learning paused. Another (ticked) window still
      gives eco.
- [ ] An inner door left open never sets eco.

## Back to normal
- [ ] Disable the grid power sensor until safe mode is reported, enable it again: at the end of safe mode
      (end of the hour, or at once with an hourly energy sensor) the phone gets *Safe mode ended – back to
      normal*, replacing the alarm. Panel → Settings → Notifications log: a green *Back to normal* row.
- [ ] Water heater: tank sensor silent → *Water heater sensor not reporting* (and after 2 h safe mode);
      when it reports again: *Water heater back to normal* / *Water heater sensor back* with the heater's name.
- [ ] An alarm with *Ignore today* pressed gives no back-to-normal message.
