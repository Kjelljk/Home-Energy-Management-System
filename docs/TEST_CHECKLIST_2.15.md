# 2.15.0 – 2.15.2 – checklist for the first run in Home Assistant

Tick each line after updating. If something fails: note the item and copy the log lines
(*Settings → System → Logs*, filter `power_controller`). A restart of Home Assistant is needed after
the update (new Python code); hard-refresh the browser for the panel and cards.

## Right after the update
- [ ] The integration loads without errors; the panel footer says 2.15.2.
- [ ] The six time entities (Workday Wake Time … Day Off Bedtime) are gone; no "unavailable" leftovers.
- [ ] Settings → Schedules: the house schedule shows your old times (workdays Mon–Fri, days off Sat/Sun).

## From 2.14.5 (not in the merged 2.14.5 release)
- [ ] Set the house to *Sleeping*: heaters and the heat pump get their new setpoints within a minute.
- [ ] EV with two charging blocks: between them *pause … (0 A, Charge Control stays on …)*; Charge Control
      turns off only after the last block.

## Bugs
- [ ] Grid tariff: on the last day of a month with an accepted higher step, the plan's limit for hours after
      midnight is the selected step.
- [ ] EV: after an HA restart during charging (transaction id 0 on the card), the card's last command says
      *… A on transaction … (remembered – the sensor shows 0)* when the current changes. The log shows
      "transaction id … (was …)" lines.
- [ ] Change a comfort temperature: within ~20 s the plan is recalculated and the heater gets the new setpoint.
- [ ] Appliance card: only friendly states ("Delayed start", "Finished"), no `BSH.Common…` keys.

## Heating
- [ ] Settings → Learned models → Thermal models: *Warm-up margin* per zone. After a cold morning it grows
      (log: "Warm-up …: x °C below comfort at the start -> margin … min").
- [ ] Heating card: a dashed *expected room °C* line in the plan chart; the tooltip shows set and room.
- [ ] Warmer / colder: add `show_correction: true` to a card (or tick *Show warmer / colder* in the card
      editor) → − / + appears; +1 raises the setpoint at once; comfort / eco are unchanged; at bedtime the
      correction is back at ±0.
- [ ] On/off heater with its thermostat cycling: no *Power is limited* only because it is on; other devices
      are not held back by its full power.

## House schedule
- [ ] Paint a change (e.g. Saturday wake-up), save → the Plan page's occupancy days follow it.
- [ ] Home-office days: tick Saturday → Saturday's *Away* hours show as home office on the Plan page.
- [ ] The next public holidays are listed; a holiday on a weekday is planned like Sunday.
- [ ] Occupancy select has three options (Home and awake, Sleeping, Away).
- [ ] A bedroom with its own schedule (comfort from 06:00, house wakes 07:00): heating for 06:00, not 07:00;
      the bedroom's *Sleeping* button still holds it back.
- [ ] Two heaters in one zone with different schedules: a warning on the Schedules page.

## Panel
- [ ] Top bar: Overview · Price · Plan · Distribution · Devices · Settings. Settings sub-menu works, also at
      phone width; Priorities (drag, apply) and Schedules work from there.

## 2.15.1 (review fixes)
- [ ] Settings → Grid tariff: the capacity step selector is there (and no longer under General → Price).
- [ ] Devices: framed groups with icon, name and count; one-card groups side by side; cards stay in place
      while values update; check also at phone width.
- [ ] Settings → Schedules: own schedules show green (Awake · comfort) and blue (Sleep · eco); hours 00–23
      above both grids.
- [ ] Settings → Notifications: your old notify service is listed as a receiver. Add a second phone, mark
      one *Errors only*, *Send test* → both phones get it. Remove one → it gets nothing more.
- [ ] Card editor of a bedroom card: *Show target controls* off hides Comfort / Eco but keeps the sleep
      buttons; *Show bedroom sleep buttons* off hides only them.

## 2.15.2 (heating plan fix)
- [ ] Heating card of an on/off heater (e.g. a bathroom): no bars in eco hours while the room is warmer than
      eco; a bar before a comfort period has the comfort temperature as setpoint (white line steps up with it).
