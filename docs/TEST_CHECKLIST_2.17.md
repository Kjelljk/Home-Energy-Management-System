# 2.17.0 – checklist for the first run in Home Assistant

Restart Home Assistant after the update and hard-refresh the browser. If something fails: note the item
and copy the log lines (*Settings → System → Logs*, filter `power_controller`).

## Right after the update
- [ ] The integration loads without errors; the panel footer says 2.17.0.

## Energy price lists (Settings → General)
- [ ] *Energy price lists* shows one list "Prices", marked *In use*, with your current Norgespris and
      strømstøtte values (the same as before the update).
- [ ] The Price group above no longer shows Norgespris / strømstøtte fields.
- [ ] *New price list* → name "Prices 2027", valid from 2027-01-01 → Create. The new list is *Upcoming*.
- [ ] Enter the 2027 values (Norgespris price and volume, strømstøtte threshold, share, volume) → Save.
- [ ] The values are still there after a page refresh and after a restart.
- [ ] Price page: today's prices unchanged. (Around New Year: the hours from 1 January use the new list.)
- [ ] Deleting the upcoming list asks *Delete – sure?* first; the list in use cannot be deleted.

## Cards
- [ ] Heating card: green line = target (comfort / eco), white line = planned setpoint; the legend says
      *target °C* and *planned setpoint °C*; tapping an hour shows both.
- [ ] Card editor: *Controls shown when not controlled* lists modes, target temperature, preset, fan
      speed, swing, on/off. Untick fan speed and modes on a heat-pump card → in manual (uncommitted) the
      card shows only the remaining controls. Existing cards (no option set) show everything as before.

## Status text
- [ ] `sensor.power_controller_status` is in Nynorsk ("Alt normalt.", "Elbil ladar med …").
