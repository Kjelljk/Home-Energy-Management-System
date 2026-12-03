# 2.22.0 – checklist for the first run in Home Assistant

Restart Home Assistant after the update and hard-refresh the browser. If something fails: note the item
and copy the log lines (*Settings → System → Logs*, filter `power_controller`).

## Floor heating (Bathroom)
- [ ] Configure the Bathroom heater: Room Temperature Sensor = the **floor** sensor, tick *Floor heating*,
      *Room air temperature sensor* = the air sensor. Comfort / eco stay the floor temperatures.
- [ ] Log: "Zone …: room temperature sensor / floor mode changed … thermal model reset".
- [ ] Settings → Learned models → Bathroom: *floor heating*, *Floor now* with the air temperature,
      heat capacity ≈ 0.25 kWh/°C and heat loss ≈ 100 W/°C (10 m²), status *Learning*.
- [ ] Plan: the Bathroom gets **part** of each hour (≈ 0.5–0.8 kWh/h), not 0.95 every hour.
- [ ] After a day: the floor reaches comfort in time; *Learned from* grows mainly around eco ↔ comfort
      changes (many steps skipped while the thermostat holds the floor – that is intended).
- [ ] The object card shows "floor … °C · air … °C".

## Click for history
- [ ] Overview: click the Grid power value → Home Assistant's history dialog of the grid sensor. Same for
      This hour, Capacity step, Price now, Month to date, Norgespris.
- [ ] Live power legend, phase legend / currents, History legend *Measured*: click → history dialog.
- [ ] Device table: click a device's live kW → its power history (the row is not highlighted).
- [ ] Price page tiles open their sensors.

## Grid power dot
- [ ] Green while the meter reports (every few seconds). Disable the grid sensor briefly: yellow after
      10 s, red after 60 s. Hover shows the age.

## Reports
- [ ] Log: "Consumption report: N earlier days filled …" (N > 0 if the meter has statistics older than
      ~400 days). Reports → Year shows the earlier years in grey.

## 2.22.2 – relay guard
- [ ] Hot water on a relay: the relay never changes twice within 15 min (logbook) – except an overload.
- [ ] With another controller still on the relay (e.g. a Generic Thermostat): after 3 switch-backs within an
      hour the notification *Relay switched by something else* names the relay; Power Controller then
      leaves it alone for an hour (log line "switched back 3 times …").
- [ ] Without the other controller: no notification, the relay follows the plan.

## 2.22.2 – Price page
- [ ] *Energy part* tile title names the price model; main value = that model; the two other models small
      below, incl. VAT. Change the price model to Spot: Spot becomes the main value.
- [ ] Price chart: forecast hours in amber (bars and spot line), legend *Forecast* shown only when there are any.
