# 2.21.0 – checklist for the first run in Home Assistant

Restart Home Assistant after the update and hard-refresh the browser. If something fails: note the item
and copy the log lines (*Settings → System → Logs*, filter `power_controller`).

## Right after the update
- [ ] The integration loads without errors; the panel footer says 2.21.0.

## Hot water as a store
- [ ] The water heater's plan heats mostly in the cheapest hours (night / early morning) and the
      expected tank temperature falls towards the minimum during the day.
- [ ] The expected temperature never goes above the nominal temperature (except a legionella cycle).
- [ ] Over a few days: no cold water at the tap. If the tank gets too low, raise the *Minimum Operating
      Temperature*.
- [ ] Compare the water heater's cost per day on Reports with the days before the update.

## Device not reporting
- [ ] Make a heater's climate entity or a switch unavailable (e.g. remove its plug / disable the entity)
      for over 30 min: notification *Device not reporting* and a warning on the device's card.
- [ ] Back again: the warning disappears at the next update.
- [ ] No false warnings for a quiet power sensor, a dishwasher that is switched off, or the EV's SoC
      while the car is away.

## 2.21.1
- [ ] The panel footer says 2.21.1.
- [ ] Settings → Learned models: a zone whose heat capacity or time constant is at its limit (20 kWh/°C /
      500 h) shows **Unreliable** with the explanation; its heaters' plan looks like the start model.
- [ ] Change a zone's room temperature sensor: the zone shows *Learning* with 0 steps (log: "room
      temperature sensor changed … thermal model reset").
- [ ] A heater without a power sensor and without heating/idle: its zone's *skipped* count grows and
      the model does not move.
