<p align="center"><img src="docs/logo/logo.svg" width="160" alt="Power Controller logo"></p>

# Power Controller (Home Assistant)

> ⚠️ **Work in progress.** The calculation and planning engines are covered by unit tests. The
> Home Assistant layer and the frontend have been checked with stubs/mocks; verify in your own
> installation before you let it control many devices.

Power Controller is a home energy management system (HEMS) for a Norwegian household on a
230 V IT grid. It decides **when** controllable loads (heat pumps, panel heaters, floor heating,
water heater, EV charger, switches) should use power, and **how much** they may use right now,
so that the total cost of **electricity + grid tariff** is as low as possible while keeping
comfort and staying within the capacity step and the main fuse / phase currents.

**📖 [User manual](docs/USER_MANUAL.md)** – installation, setup step by step, everyday use, the panel and
cards, prices, notifications, services and troubleshooting.

## How it works – three modules

![Modules](docs/img/architecture.svg)

| Module | Runs | Question it answers | Main output |
|---|---|---|---|
| **1 · Price** | hourly and when new prices arrive | What does one kWh cost in each of the next 72 hours? | all-in price per hour, hour allowance (capacity step) |
| **2 · Plan** | hourly at :59 and on every change | When should each device use energy, given prices, comfort and limits? | power and setpoint per device in 15-minute slots for 72 h |
| **3 · Distribution** | every 10 seconds | How much may each device use *right now* without exceeding the hour or a phase? | power per device, actuation of the devices |

Energy this hour is integrated from the grid power (or your own hourly utility meter); the month
(energy, cost, top-3, Norgespris) is rebuilt from the meter's recorder statistics after every
restart and every hour. Optional **notifications** (to the phones you choose on the panel) report
errors and early warnings with action buttons.

**Household appliances** (dishwasher, oven, washer): a delayed start or a running program is added to the
plan as a fixed load, using an energy register learned per program. A Home Connect dishwasher, washer or
dryer and a Samsung washer or dryer (LocalThings) can also be **started from the card** – now, at a time you
choose or in the cheapest hours. Power Controller never starts a machine by itself. If you allow it, a running
program is **paused when power is short** and goes on when there is room, in the order of the distribution priority.

A fourth background part learns the thermal behaviour of each room, tracks the legionella cycle,
records **plan vs. actual** and runs the **Norgespris vs. spot** shadow evaluation.

### 1 · Price
![Price module](docs/img/price.svg)

- **Price model:** Norgespris (fixed price up to the monthly volume, spot above it), spot with
  electricity support (strømstøtte) or plain spot. Spot hours Nord Pool has not published yet are
  **forecast locally** (2.19.0): the usual daily shape of recent workdays / days off, a level that starts
  at the latest known prices and drifts towards the last two weeks' level, and – once two weeks of
  outdoor temperatures are stored – the effect of a colder or milder day. An optional forecast sensor
  can supply hours directly. The Price page shows which hours are forecast and the average error of
  past forecasts. Norgespris and strømstøtte values (price, threshold,
  share, monthly volumes) and the **supplier's mark-up per kWh and fixed monthly fee** are **lists with
  a valid-from date** on Settings → Prices, like the grid tariff – enter next year's values
  in advance and they take over on their date. The mark-up is added to every hour in all price models,
  on top of the grid cost; the monthly fee is counted in the month's cost, not in the hourly price.
- **Grid tariff:** fully editable on the panel's Settings page – price lists with a valid-from date
  (enter next year's list in advance; it takes over on its date), time-of-use periods (weekdays,
  hours, months), fees, VAT and capacity steps.
- **Capacity charge:** the average of the three highest hourly peaks on three different days.
  The hour allowance uses peaks that are already "paid for" this month.
- **A higher capacity step is never taken by itself.** When the month's top-3 points to a higher
  step you get a notification (and a banner on the panel) to **accept** it for the rest of the month
  or **keep** the current step, e.g. after a measurement error. Until then the house stays inside
  the step in use.
- **Is a higher step worth it? (2.19.0)** Once a day (from 14:00) the plan is also made with the next
  capacity step. If the energy saving for the rest of the month is larger than the step's extra monthly
  charge, you get a notification with an **Accept** button; Settings → Prices → Grid prices shows the
  comparison (also EV kWh and room comfort with each step) and a *Check now* button.
- **Norgespris remaining:** used/remaining volume this month and the projected date it runs out.
- **Shadow evaluation:** prices the same consumption on spot, and what an optimiser planning for
  spot would have paid – so you can see whether Norgespris is actually cheaper for you. The capacity
  charge is the same in all scenarios (same step, same limiter), so only the energy price model is
  compared; energy the spot plan has postponed is counted as still owed. A breakdown shows each part.

### 2 · Plan
![Plan module](docs/img/plan.svg)

- A linear optimisation (HiGHS) over 72 hours in **15-minute slots** (Nord Pool quarter prices) with
  a self-learning temperature model per room, pre-heating, EV deadlines, hot-water tank/quota,
  legionella and switch runtimes. The capacity charge is enforced per clock hour.
- **EV:** charge to the target by a deadline, or with *no deadline* (cheapest within 72 h with a
  small cost per hour of delay). Optional **minimum state of charge** (default 30 %) within 24 h of
  plugging in – fixed per session.
- **Heater type:** stepless (modulating, e.g. heat pump) or on/off (panel heater, cable). An on/off
  climate device without a power sensor reports its power from `hvac_action` (heating = nominal).
- **Room type:** *Living room* – comfort temperature is reached when the comfort period starts
  (with an extra start margin while the room's thermal model is still learning). *Bedroom* – lowered
  temperature while sleeping, with its own **Sleeping / Awake / Follow the house** select.
- **Hot water safety:** a warning when the switch or tank sensor has been silent for 30 minutes;
  after 2 hours without a temperature the heater goes into hot-water safe mode and heats.
- **Pipe heating** (2.25.0): a frost-protection cable – a thermostat with a pipe sensor, otherwise
  hours per day from outdoor temperature and wind in blocks spread over the day, within the
  switching limits per hour and day. Heat that was held back is given later (2.30.1). Only planned
  switchings count, not the grid limiter's (2.30.2).
- **One room, one model** (2.30.1): all heaters of a room share one temperature model, also a heat pump
  and a floor heater with a floor sensor.
- **Primary residence or cabin** (2.26.0): the order of Departure / Arrival follows how the house is used, and
  the plan knows both ends of a trip or a stay.
- **Warm on arrival** (2.29.0): the house reaches its target some hours before you arrive, the colder it is the earlier.
- **The car's own data** (2.28.0, optional): charging only while the car is home and within its own charge timer,
  and power for cabin preheating from a calendar or when it is started from the app.
- **Meter outage** (2.27.0): an unlikely high hour after an outage does not count towards the capacity step
  until you have confirmed it.
- **Booking calendar** (2.25.0, optional): for a house used now and then, the stays in a calendar set
  Away / Home, with pre-heating for each arrival and eco between stays that are close together.
- **Household appliances** (dishwasher, washer, oven) have a learned energy register per program – for washers
  per program **and temperature**. Choose only the device; the entities are found automatically.
- **Dishwasher and washer card** (2.31.0): program, options, energy, time and cost; start *now*, in the *cheapest*
  hours (only while someone is home and awake, if you like) or at a *picked time*; your own start buttons, such as
  *Super 60 · done 06:00*.
- **Simple appliances** (coffee maker,
  kettle) only need power, energy per run and runs per day; a short run does not trigger the
  capacity protection.
- **All controllable devices are included.** Devices that are *not committed* (not controlled) are
  added as a flat, never-shifted forecast so the plan and limits reflect the real consumption:
  heating holds its own setpoint, hot water/switches use their daily amount spread over the day,
  and an EV only counts when it is connected **and** actually charging.
- **When are we home?** The **house schedule** (Settings → Schedules) – a week grid with *Home &
  awake*, *Away* and *Sleeping* in 30-minute cells, home-office days for any day of the week, and
  public holidays planned like Sunday. A device can instead follow one of Power Controller's **own
  schedules** (same page) or a Home Assistant *schedule* helper. A bedroom with its own schedule wakes
  up with its schedule.
- **Mode** (Home / Away / Arriving) is the long-term picture: Away uses out-of-town temperatures,
  Arriving pre-heats to the arrival time.
- **Occupancy** (select) is the situation *now*: Home and awake, Sleeping, Away. Set it yourself or
  from your own automation (e.g. presence). It decides the current hour until the next change in the
  house schedule (e.g. the wake-up time); the house schedule decides the later hours. Rules:
  - while the selector says *Home and awake*, rooms that need comfort are never lowered, even if
    the schedule says bedtime;
  - *Away* after the scheduled return keeps the house warm (you may arrive any minute);
  - Mode *Away* ignores the selector.
- **Presence from your own automation** (2.16.0): choose a text entity (input_text) under *Configure →
  Sensors and general settings*. On the panel (*Settings → Presence*) you list, for each Mode and each
  Occupancy choice, the texts that mean it (e.g. `away` → Mode Away and Occupancy Away, `night` →
  Sleeping). With *Presence input* chosen, Power Controller sets Mode and Occupancy as soon as the text changes
  to one of them. Case and surrounding spaces are ignored; within one select a text belongs to one choice.
  Without a presence input, choose *Follow the schedule* (2.25.0): Occupancy then follows the house schedule.
- **Warmer / colder:** each heating device has a ± 2.5 °C correction (`number.pc_<device>_temp_offset`)
  on top of comfort and eco, reset at bedtime. Show it on a dashboard card with the card option
  *Show warmer / colder*.

### 3 · Distribution
![Distribution module](docs/img/distribution.svg)

**Command patience:** new setpoints/currents are only sent when the change is meaningful
(EV ≥ 2 A, setpoint ≥ 0.5 °C) and at most every 5 minutes – every 30 minutes for heaters regulated by
an external room sensor (heat pumps), whose regulator also has hysteresis. In the first 30 minutes
after a device is committed, up to 3 corrections may follow at the 5-minute interval. Reductions go out at once only when the
hour allowance or a phase is at risk. All three values are adjustable.

Every 10 seconds: **grid limiter** (main fuse, internal/external per phase) → **tariff limiter**
(kWh left this hour) → **overload acceptance** (5 % for 10 min, 20 % for 2 min, ≥ 50 % at once,
then ramp to rated) → **distribution**. Baseload and devices that are not committed are subtracted
first. Only planned devices (or *Priority now*) get power; a reservation that is idle (thermostat
satisfied) is lent to planned-but-blocked devices and taken back immediately when needed. A stepless
heater (heat pump) lends the unused part of its reservation (grant − live − margin).

## Dashboards

### Super-user panel (sidebar, admins)
One page per module so it is clear what each part does:

| Page | Content |
|---|---|
| **Overview** | *Now & history*: KPIs, power per device last hour, phase currents/voltages last 24 h, consumption 3 days back / 3 days ahead · *Plan*: next 24 h and the device list |
| **Price** | price split (energy/grid), 72 h price, Norgespris volume and projection, grid tariff, Norgespris vs. spot |
| **Plan** | 72 h plan (incl. forecast for uncommitted devices), occupancy selector and 7-day schedule, plan vs. actual |
| **Distribution** | live flow grid → limiters → distribution → devices (baseload and devices that are not controlled are fed straight from the grid, at the top of the right half), incl. lending arrows, phases and the decision per device |
| **Reports** (2.20.0) | consumption and cost per device and category by day, week, month and year (tap a bar for the period's table; days before the update show the meter's total from Home Assistant's statistics); **benchmark**: this month compared with a reference run of the same house that ignores prices and the capacity step – NOK saved (cheaper hours / lower peaks), extra energy used by pre-heating, kWh moved and øre saved per kWh moved, with what published studies found as context |
| **Devices / Priorities** | object cards grouped by type (Heating, EV charging, Appliances, Hot water, Switches) and drag-and-drop priority order |
| **Schedules** | own schedules: a week grid (tap or drag 30-minute blocks), assigned to heating, hot-water and switch devices; shows what each device follows |
| **Settings** | the values you change often, each with a "?" explanation; **Prices**: energy price (price model, Norgespris / strømstøtte lists), grid prices (capacity step, grid tariff lists with settings, capacity steps and all periods) and supplier mark-up (agreements with mark-up and monthly fee), all with valid-from dates; **thermal models** per zone (what has been learned, manual adjustment, reset); hot-water models; appliance program registers (with your own program names); notification log |

History comes from the Home Assistant recorder (no extra storage). Plan vs. actual keeps 7 days.
Every chart has a full-screen button.

### Object card (everyday dashboards)
Loaded automatically – add **Power Controller object** in the dashboard editor or:

```yaml
type: custom:power-controller-object-card
entity: sensor.pc_heat_pump_plan      # the device's plan sensor
show_plan: true                       # 24 h strip: kWh per hour (bars) + setpoint °C (line), tap for values
show_distribution: true               # live status from the distribution module
show_targets: true                    # comfort/eco, nominal temp, runtime, EV target
manual_features: [modes, temperature, preset, fan, swing, onoff]   # controls shown in manual (default: all the device has)
manual_modes: [heat, "off"]           # which of the device's modes are offered (default: all)
```

- **Committed:** distribution status, 24 h plan with axis and units, next action, targets,
  *Priority now*, and – when an external room sensor regulates the device – an expandable
  **Regulator** section (room temp, target, error, P and I terms, offset, setpoint sent).
- **Uncommitted (manual):** normal controls for the entity and the *forecast* the plan uses for it.
  Choose in the card editor which controls appear – the editor lists only the controls the device
  has – and which of its modes are offered (e.g. only Heat and Off).
- **Heating plan strip:** bars = planned kWh per hour, green line = **target** temperature
  (comfort / eco / out-of-town), white line = **planned setpoint** sent to the device (higher than the
  target before a comfort period or while storing cheap heat), dashed blue = expected room temperature.
- **Heater mode & fan (2.18.0):** while committed, a heater is kept in its normal mode and fan (per
  device, default heat / auto). A manual *Low* / *Silent* fan may stay while the room keeps its
  temperature; if it gets too cold, or every night, Power Controller sets them back (with a warning when
  too cold). Learning pauses meanwhile.
- **EV:** "done ≈ hh:mm" according to the plan. **Bedroom:** Sleeping / Awake / Follow the house.

### Status text (for everyone)
`sensor.power_controller_status` tells in plain words what is going on that the household notices.
It is in **Norwegian Nynorsk** (since 2.17.0) for the family dashboard. Common device names are
translated (Dishwasher → Oppvaskmaskin); set your own under the device's *Name in the status text* –
e.g. *"Elbil ladar med 7,2 kW, ferdig om 2 t 10 min (kl. 06:40). Vaskemaskin går (Bomull 40 °C) –
ferdig om 1 t 5 min (kl. 14:25)."* Put it on a dashboard (entity or markdown card).
The full text and one line per item are attributes.

### Notifications
Errors, early warnings and decisions go to the receivers you choose on *Settings → Notifications*, each with its own icon and colour
(alarm, error, irregular, early warning, decision), with buttons such as *Accept 10 kW step*.
**Acknowledge** stops a fault's messages until it has been gone and comes back.

## Installation
1. HACS → add this repository (category *Integration*) → install, restart Home Assistant.
2. *Settings → Devices & services → Add integration → Power Controller.* The first entry is the
   hub (grid meter, phase currents, Nord Pool, outdoor temperature; optional: weather, external
   limiter, phase voltages). Then add thermal zones (window/door sensors optional) and one entry per load.
3. Panel → *Settings → Prices:* check the energy price, the grid prices (prices and capacity steps against your grid operator) and your supplier mark-up and monthly fee.
4. Draw the **house schedule** (Settings → Schedules) and connect your own presence/sleep logic to
   **Mode** and **Occupancy** (Settings → Presence). See the [user manual](docs/USER_MANUAL.md).

Requires `numpy` and `scipy` (installed automatically).

## Development
See [`docs/PROJECT_HANDOVER.md`](docs/PROJECT_HANDOVER.md) for architecture, design decisions,
known gaps and how to continue development.

```bash
pip install pytest numpy scipy
pytest -q
```
GitHub Actions runs the tests, hassfest and HACS validation on every push.
