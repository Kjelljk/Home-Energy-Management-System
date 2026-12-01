# 2.18.0 – checklist for the first run in Home Assistant

Restart Home Assistant after the update and hard-refresh the browser. If something fails: note the item
and copy the log lines (*Settings → System → Logs*, filter `power_controller`).

## Right after the update
- [ ] The integration loads without errors; the panel footer says 2.18.0.
- [ ] Configure a heat pump: *Heater mode while controlled* = heat and *Fan speed while controlled* = auto
      are suggested. Save.
- [ ] Settings → General → *Heater mode & fan*: *Heater Mode Shortfall Limit* (0.5 °C) and *Nightly Heater
      Mode Reset Hour* (3) with help texts.

## Behaviour
- [ ] Set the heat pump's fan to Low/Silent by hand while it is committed: it stays; the card shows
      "Manual: fan …"; the room's thermal model shows learning paused (skipped samples go up).
- [ ] If the room falls more than 0.5 °C below target for 30 minutes: the fan goes back to auto and a
      warning *Heater set back to its normal mode / fan* arrives.
- [ ] Switch the heat pump Off by hand → the same rule for the mode (heat again when too cold).
- [ ] Next morning: every committed heater is back to heat / auto (log: "set back to normal (nightly reset)").
- [ ] Uncommitted heaters are never touched.
- [ ] Panel heater (no fan): only the mode is watched.
- [ ] Commit a heater that is in fan Low: it gets heat / auto at once.
