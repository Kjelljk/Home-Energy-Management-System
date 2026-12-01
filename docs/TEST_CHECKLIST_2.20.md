# 2.20.0 – checklist for the first run in Home Assistant

Restart Home Assistant after the update and hard-refresh the browser. If something fails: note the item
and copy the log lines (*Settings → System → Logs*, filter `power_controller`).

## Right after the update
- [ ] The integration loads without errors; the panel footer says 2.20.0; a new tab **Reports**.
- [ ] Log: "Consumption report: N earlier days filled from the meter's statistics" (needs the grid energy
      meter in the hub settings).

## Consumption report (#19)
- [ ] Reports → Day: earlier days are grey (*Meter total*); from the first full hour after the update the
      bars are split by category.
- [ ] Tap a bar: the tiles (Used, Cost, Highest hour, Not configured) and the per-device table follow.
- [ ] Week / Month / Year switch the buckets; the running period is the last bar.
- [ ] A day's total matches the grid meter (± rounding); devices' kWh look plausible.

## Benchmark (#20)
- [ ] Right after the update: "starts counting with the next full hour".
- [ ] After some hours: Saved this month, From cheaper hours, From lower peaks, Energy used extra, Moved in
      time. The reference's top-3 is usually higher (it charges the EV at once).
- [ ] *What studies found* lists the sources with links.

## 2.20.1
- [ ] Settings → General → House: *Departure Time* is above *Arrival Time*.
- [ ] Set an arrival time, then clear it (browser clear button or *Clear*): the field stays empty after a
      refresh; `datetime.power_controller_arrival_time` is *unknown*.
- [ ] Same for the departure time.
