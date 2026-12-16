# 2.24.0 – checklist

Restart Home Assistant after the update and hard-refresh the browser.

## Plan diagrams
- [ ] Plan page and Overview: no hour's stacked bars go above the *hour allowance* line (also with a switch device planned).

## Heating comfort
- [ ] Settings → General → *Heating comfort*: *Comfort Tolerance At Start* shows 0.5 °C.
- [ ] Next cold morning: the expected room temperature on the heater's card is within 0.5 °C of comfort when the comfort period starts (dashed blue line), and the measured temperature follows it.
- [ ] Set the tolerance to 0.2 → the plan is made again; the night temperature is kept a little higher.

## EV charging
- [ ] Settings → General → *EV charging*: Optimal Current From 16 A, To 25 A, Loss Warm 8 %, Loss Cold 20 %, Pause Penalty 3 NOK, Minimum Block 1 h, Delay Penalty, Current Minimum Step.
- [ ] A night charge with the house using most of the allowance: the plan strip shows one block with an even, lower power through the hours (not 7 kW quarters with gaps); the connector history shows one *Charging* period.
- [ ] The planned energy (card *Next action* / plan) is about need ÷ (1 − loss): e.g. 15 kWh for the battery at −5 °C ≈ 18 kWh from the grid; the car reaches its target.
- [ ] Card → EV Details: *Optimal current 16–25 A* and the list of the last starts / pauses / resumes with a reason. After a night, check the reasons of any pause (plan, hour allowance, phase current, safe mode).
- [ ] A heat pump or oven switching on while the car charges: the car's current goes down, it does not pause for a short load.
- [ ] Card *Ready by*: a date and time field; set tomorrow 07:30 → the summary shows e.g. "ready Mon 15.12 07:30".

## Heater card
- [ ] A heater with an external room sensor: the card's top line shows "room 20.8 °C → … · device 22.5 °C" without opening the details; it changes when the room sensor changes.

## Decision log
- [ ] Settings → General → Decision log: *Decision Log Days* 14; after a few minutes the card shows "1 day(s) on disk · … MB".
- [ ] *Download log* (3 days) gives `power_controller_log_<date>_3d.jsonl.gz`; it opens as text with `min`, `plan` and `event` lines.
- [ ] Set Decision Log Days to 0 → "Off"; no new lines are written.

## 2.24.1
- [ ] A night charge with the house using most of the allowance: card → EV Details lists no pause at hh:59 / resume at hh:15; the charge runs through the hour changes.
- [ ] After an hh:59 plan at 05:59 (or 21:59): the plan strip's price for 06:00 (22:00) is the new hour's price, not the ending hour's.
- [ ] A downloaded decision log: `plan` lines have `alpha` and `beta` for each heater.
- [ ] Plan chart with a 6 kWh/h scale: the axis reads 0 · 1.5 · 3 · 4.5 · 6; a bar at the hour allowance ends on the dashed line.
- [ ] EV card (Details open, narrow column and phone): *Ready by* is on its own row inside the card; the target stepper shows "80 %" on one line.
