# 2.14.0 – checklist for the first run in Home Assistant

Tick each line after updating. If something fails: note the item number and copy the log lines
(*Settings → System → Logs*, filter `power_controller`). Going back to 2.13.1 is safe: the new
stored values are only additions.

## Right after the update
- [ ] The integration loads without errors in the log; the panel opens (hard-refresh the browser if
      it still shows 2.13.1 – the version is in the page source / cards update).
- [ ] The Overview shows no *Safe mode* after the start-up grace (max 3 min).

## Per item
| # | Check |
|---|---|
| 1 | If this month's top-3 is above your selected step: banner *Higher capacity step?* on the Overview and a phone notification with *Accept* / *Keep current step*. *Keep* silences it until tomorrow; *Accept* changes the step in use. |
| 2 | An on/off heater without a power sensor shows power while `hvac_action` is *heating* and 0 kW when *idle* (card: "from the device's action"). |
| 3 | Water heater: make the tank sensor unavailable (or wait) → warning after 30 min; after 2 h the heater is switched on and the card says *Safe mode*. A new reading ends it. |
| 4 | Commit a heat pump → a correction may follow after 5 min (not 30) during the first 30 min. |
| 5 | Morning after the update: living rooms are at comfort temperature at the wake-up time, even with the Occupancy select still on *Sleeping*. |
| 6 | Set a heater to *Bedroom* (Configure) → `select.pc_<room>_bedroom_state` appears; *Sleeping* lowers it, *Awake* while the house sleeps keeps it warm; the card shows the three buttons. |
| 7 | EV plugged in with a plan: the card shows *done ≈ hh:mm*. |
| 8 | Settings → Grid tariff: all periods of the list in use are shown; create a list from 2027-01-01 (copy), change a price, save; it shows as *Upcoming*; the list in use cannot be deleted. Rename "BKK 2026" if you like. |
| 9 | Price page: "Price list in use: … from … to …". No years in the help texts. |
| 10 | Device cards show no entity ids; Settings still does. |
| 11 | Send a test notification (Settings → Notifications) – icon and colour on the phone. |
| 12 | Devices page: headings Heating, EV charging, Appliances, Hot water, Switches. |
| 13 | A zone with two window sensors: open one → Settings → Thermal models names it and says learning is paused. |
| 14 | Add a *Simple appliance* (e.g. the coffee maker with its plug's power sensor) → card shows *Running · ≈ x min left*; a short run does not cause *Power is limited* / capacity warnings. |
| 15 | Washer with a temperature option: the register gets keys like "Cotton 40 °C" after a run. |
| 16 | `sensor.power_controller_status` has a sensible text; put it on a dashboard. |
| 17 | Schedules page: create a schedule (drag in the grid), assign a heater, save → the plan page shows comfort in those hours; delete it → the heater follows occupancy again. |

## Phone width
- [ ] Settings → Grid tariff and the Schedules grid are usable at phone width (HA app).

## 2.14.2 (review fixes)
- [ ] Distribution page in a dark theme: the dashed lines to waiting devices are visible.
- [ ] Devices page: the groups run in one compact flow (no empty space before a new group), and the
      page stays where you scrolled while values update.
- [ ] Settings → Grid tariff: a Mon–Fri period says "Not on public holidays – they are priced as
      Sunday"; the next public holidays are listed under the price list.
- [ ] Coffee maker on a smart plug: *Off* while the plug is on but idle, *Running* only while it draws power.
- [ ] Send a test notification / wait for a warning: the expanded notification on the phone shows the
      coloured category icon.
- [ ] Devices page: no large empty areas; cards stay in place while values update.
- [ ] Point at the plan strip of a card: a small tooltip appears over the chart; the card does not grow.
- [ ] EV: plug in with charging planned → Charge Control turns on first, charging starts, then the current
      follows the plan (OCPP log: RemoteStartTransaction, then SetChargingProfile with the transaction id).
      No "not accepted" notification at the start.

## 2.14.3
- [ ] EV plugged in, Charge Control off, *Priority now* (or a planned start): within a minute Charge
      Control turns on, charging starts, then the card's *last command* shows the current. The card must
      not show a new "last command … A" while Charge Control stays off.

## 2.14.4
- [ ] **Once, before the test:** remove the old 11 A ceiling. Either set the charger's *Maximum Current*
      number once to its rating (e.g. 32 A), or run `ocpp.clear_profile` once with your `devid` (it
      removes all charging profiles stored on the charger). Do this one time only, not in an automation.
- [ ] EV start, OCPP log (`custom_components.ocpp: debug`): RemoteStartTransaction, then
      SetChargingProfile *TxProfile* with the transaction id – no *ChargePointMaxProfile*, no *TxDefaultProfile*.
- [ ] *Current offered to car* follows Power Controller's command (no "charger offers … A" warning).

## 2.14.5
- [ ] Bedroom with its own schedule (comfort only in the afternoon): no heating above eco during the
      sleeping hours, and no *Next heat … to 21 °C* in the early morning. After the wake-up time a
      pre-heat before the afternoon comfort period is fine.
- [ ] Bedroom with comfort from the wake-up time in its schedule: the heating starts at the wake-up
      time (or when you press *Awake*), not before.
- [ ] A living room may still show a short pre-heat in cheap hours.
- [ ] *Device does not follow its setpoint*: the message now names the climate entity, and says either
      *rejected the setpoint: <reason>* or that something else changes it back.
- [ ] Set the house to *Sleeping*: the heat pump and heaters get their new setpoints within a minute
      (card: *last command* changes), not after the command patience.
- [ ] EV with two charging blocks in the plan: between them the card says *pause … (0 A, Charge Control
      stays on …)*, Charge Control stays on and the session energy keeps counting; after the last block
      Charge Control turns off.
