# 2.28.0 – checklist

Restart Home Assistant after the update and hard-refresh the browser. Fill in the new fields under
*Settings → Devices & services → Power Controller → the EV charger → Configure*.

## Location and charge timer
- [ ] The card's *Details* show *Car: at home*, the timer and the car's outdoor temperature.
- [ ] The car's timer on, e.g. 22:00–06:00: the plan has no charging outside it. Timer off: a new plan without the limit.
- [ ] Car away: the card says *The car is not at home*. Back and plugged in: a plan is made when the location says home.

## Preheating
- [ ] Calendar event tomorrow at 07:00: the plan has about 4 kW from 06:30 to 07:00, and the card shows *warm at …*.
- [ ] While it runs: the card shows *Preheating now*, the charger offers current, heaters wait if the hour is tight.
- [ ] Full car with an event planned: the charger is paused (0 A) and Charge Control stays on.
- [ ] Full car, climate started from the app with no event planned: does the charger start a new session?
- [ ] After a preheating of 10 minutes or more on a full car: *Preheating power* says *learned from 1*.
- [ ] Climate on while driving, or started from inside the car: no preheating.
