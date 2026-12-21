# 2.26.0 – checklist

Restart Home Assistant after the update and hard-refresh the browser.

## Uncontrolled loads
- [ ] *Distribution* page: the Distribution box shows *budget … · other loads … kW*.
- [ ] Run two large appliances (e.g. washing machine and dishwasher) while a low-priority heater is heating: within about 5 minutes the heater goes to *Hold* and its setpoint to eco; it comes back when the appliances use less.
- [ ] A kettle or coffee maker alone does not switch any heater.
- [ ] The EV still follows the house load as before, without extra pauses.

## EV without a deadline
- [ ] Plug in with a need larger than one cheap night: the plan has blocks in both nights and nothing (or very little) in the dear daytime hours.
- [ ] With a *Ready by* time the plan still finishes by then.

## Plan at hh:59
- [ ] Start a long appliance program at about hh:40: the plan made at hh:59 shows its load from the first quarter of the next hour.

## How the house is used
- [ ] *Configure → Sensors and general settings*: *How the house is used* shows *Primary residence* (or *Cabin / part-time house* when a booking calendar is set). Save.
- [ ] Primary: Departure before Arrival in the header's Mode menu, on the Overview (with Mode buttons on), under *Settings → General* and on the house card. Cabin: the other way round.
- [ ] Mode Home, Departure tomorrow, Arrival the day after: the Plan page shows out-of-town targets only between the two, with a warm-up before the arrival. Clear the times.
- [ ] Cabin, EV without *Ready by*, Departure set: the charge is planned to finish by the departure.

## Heating
- [ ] *Settings → Learned models*: a floor zone far from its start value shows *Unreliable*. Its plan no longer books full power all day.
- [ ] A bathroom floor is warm at the start of the morning's comfort period.
