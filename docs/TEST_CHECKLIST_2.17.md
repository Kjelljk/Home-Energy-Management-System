# 2.17.0 – 2.17.3 – checklist for the first run in Home Assistant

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

## 2.17.1 (card editor)
- [ ] Card editor of a panel-heater card: *Controls shown when not controlled* lists only Modes and Target
      temperature (no Preset / Fan speed / Swing / On-off).
- [ ] Heat-pump card: the list matches what the heat pump has (e.g. also Fan speed).
- [ ] *Modes offered on the card* lists the device's own modes; tick only Heat and Off → in manual the
      card shows just those two buttons. Untick *Modes* above → the mode list disappears from the editor.
- [ ] A card without these options set still shows every control and mode the device has.

## 2.17.2 (status text names)
- [ ] `sensor.power_controller_status`: the dishwasher is called *Oppvaskmaskin* (not Dishwasher) while it
      runs or has a delayed start; program words like Cotton / Intensive are in Nynorsk.
- [ ] Configure a device → the field *Name in the status text* is there; enter a name, save → the status
      text uses it within a minute (no restart).
- [ ] Settings: the tab *Grid tariff* is now *Prices*, with the sections Energy price, Grid prices and
      Supplier mark-up. General has no price fields any more.
- [ ] Prices → Energy price: price model, VAT, comparison settings and the Norgespris / strømstøtte lists.
- [ ] Prices → Supplier mark-up: one agreement with your old mark-up; enter the monthly fee (excl. VAT)
      → Save. The row shows mark-up and fee incl. VAT. *New agreement* from a later date works.
- [ ] *Monthly Energy Cost* rises by the fee incl. VAT (attribute `supplier_fee_nok`); hourly prices on the
      Price page are unchanged by the fee.
- [ ] Price page → Norgespris vs. spot: both sides include the supplier fee.
- [ ] Price page → Norgespris vs. spot: after the update the month starts again (0 h counted); after a few
      hours with high spot prices *Actual · Norgespris* is the cheapest. *Breakdown* shows the same
      capacity charge in all three columns.

## 2.17.3
- [ ] Right after the update (or after *Reset shadow evaluation*): Price page → Norgespris vs. spot says
      it is starting and when the first result comes; the Overview tile says *Starting*, not *Off*.
- [ ] After the next full hour the comparison shows numbers again.
