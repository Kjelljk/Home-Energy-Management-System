# Power Controller – User Manual

For version 2.20. This manual describes what Power Controller does, how to set it up, how to use it
every day and what to do when something looks wrong. The [CHANGELOG](../CHANGELOG.md) lists what
changed in each version.

**Contents**

1. [What Power Controller does](#1-what-power-controller-does)
2. [Before you start](#2-before-you-start)
3. [Installation](#3-installation)
4. [Setup, step by step](#4-setup-step-by-step)
5. [Key ideas](#5-key-ideas)
6. [Everyday use](#6-everyday-use)
7. [The panel, page by page](#7-the-panel-page-by-page)
8. [The object card](#8-the-object-card) and [the house card](#81-the-house-card)
9. [Prices](#9-prices)
10. [When is the house occupied?](#10-when-is-the-house-occupied)
11. [Notifications](#11-notifications)
12. [Automations and services](#12-automations-and-services)
13. [Entity reference](#13-entity-reference)
14. [Troubleshooting and FAQ](#14-troubleshooting-and-faq)
15. [Glossary](#15-glossary)

---

## 1. What Power Controller does

Power Controller is a home energy management system for a Norwegian household on a 230 V IT grid.
It decides **when** your controllable loads use power and **how much** they may use right now, so that
the total cost of electricity and grid tariff is as low as possible while you keep your comfort and
stay inside your capacity step (*kapasitetsledd*) and your main fuse.

It works in three steps:

| Step | When | What it does |
|---|---|---|
| **Price** | every hour and when new prices arrive | Works out what one kWh costs in each of the next 72 hours: energy price after your price model, supplier mark-up, grid energy charge, fees and VAT. |
| **Plan** | every hour at :59 and after every change | Plans each device for 72 hours in 15-minute slots: when to heat, charge or run, given prices, comfort, deadlines and the capacity step. |
| **Distribution** | every 10 seconds | Decides how much each device may use *right now* without exceeding the hour's allowance, the main fuse or a phase, and sends the commands. |

In the background it learns how fast each room heats up and cools down, learns your hot-water use
and your appliances' programs, and keeps a record of what the house used and what it cost.

**What it controls:** heaters and heat pumps (setpoint, and – if you allow it – mode and fan), water
heaters, EV chargers (OCPP) and switches. **What it only watches:** household appliances (dishwasher,
washer, oven) and simple appliances (coffee maker, kettle). It plans around them and never starts them by itself. A
dishwasher, washer or dryer that it knows can be started by you from its card (section 8.2), and if you allow it, its program is
paused when power is short (section 5.1).

**Safety rules built in:**

- It never plans or distributes above your main fuse or a phase limit.
- A higher capacity step is **never** taken by itself – you approve it (section 9.4).
- If the grid meter stops reporting, it goes into **safe mode** and limits the house (section 5.8).
- EV chargers only get charging profiles on the running charging session (*TxProfile*). Power
  Controller never changes the charger's *Maximum Current* setting or stores a default profile on it,
  as those are operational settings that can wear the charger.

---

## 2. Before you start

You need these in Home Assistant first:

| What | Why | Example |
|---|---|---|
| Grid power sensor (kW or W) | live consumption | HAN reader (Tibber Pulse, AMS reader) |
| Grid energy meter, total kWh (recommended) | rebuilds the month and fills the reports from history | the same HAN reader's import counter |
| Current per phase L1, L2, L3 (A) | phase limits | HAN reader |
| Nord Pool spot price sensor | prices | the Nord Pool integration (NOK, your price area) |
| Outdoor temperature sensor | heating plan | weather station or the weather integration |
| Weather forecast entity (recommended) | outdoor temperature ahead | Met.no |
| Workday binary sensor (recommended) | weekdays vs. public holidays | the Workday integration, country Norway |
| For each heater: the climate entity and a room temperature sensor | control and learning | heat pump, panel thermostat |
| Comfort / eco / out-of-town temperature helpers (`input_number`) per heater | the temperatures you want | `input_number.living_room_comfort` |
| For the EV charger: the OCPP integration | charging control | [lbbrhzn/ocpp](https://github.com/lbbrhzn/ocpp) |

A power sensor per device is optional but makes everything more accurate: the distribution, the
learning and the reports. A smart plug's power sensor works too.

---

## 3. Installation

1. In HACS, add this repository as a custom repository (category *Integration*), install
   **Power Controller** and restart Home Assistant.
2. Go to *Settings → Devices & services → Add integration → Power Controller*.
3. The first entry is the **hub**: the house's sensors and general settings (section 4.1).
4. Add the **thermal zones** (rooms) and then **one entry per device** with *Add integration → Power
   Controller* again (sections 4.2 and 4.3).
5. Open the **Power Controller** panel in the sidebar (admins only) and check *Settings → Prices*.

The `numpy` and `scipy` libraries are installed automatically.

**Updating:** update in HACS, restart Home Assistant and refresh the browser (Ctrl/Cmd + Shift + R) so
the panel and cards load the new version. The panel footer shows the version.

---

## 4. Setup, step by step

### 4.1 The hub

*Settings → Devices & services → Power Controller → Configure → Sensors and general settings.*

| Field | What to enter |
|---|---|
| Grid Active Power Sensor | your live grid power (kW or W – both work) |
| Grid Energy Import Meter, total | the meter's total import counter (kWh). Used to rebuild the month after a restart and to fill earlier days in the report. |
| How the house is used (2.26.0) | **Primary residence** – you live there and are away now and then: Departure is shown before Arrival. **Cabin / part-time house** – empty, with stays now and then: Arrival before Departure, and an EV without a *Ready by* time is charged by the departure. |
| Grid system (2.25.0) | **230 V IT, three-phase** (L1, L2, L3 – the default, as before) or **230 V IT, single-phase** (one conductor pair L1-L2) |
| Current Phase L1 / L2 / L3 | phase currents (A). Three-phase needs all three. Single-phase needs only L1 (both conductors carry the same current); L2 is optional and L3 is not used. |
| Nordpool Spot Price Sensor | the Nord Pool sensor (NOK/kWh or øre/kWh, 15-minute prices are used when available) |
| Workday Binary Sensor | Workday integration (public holidays count as days off) |
| Outdoor Temperature Sensor / Weather Forecast Entity | outdoor temperature now and ahead |
| External Shared Grid Limiter [A] (optional) | a current limit from outside, e.g. a shared main fuse |
| Sensor Stale Fallback Timeout | how long the grid sensor may be silent before safe mode |
| Overload acceptance (seven fields: acceptance, ramp-down and recovery times, immediate limit) | how long an overload is tolerated and how fast it is brought down. Choose the values for your type of main fuse or breaker from the table in section 5.7. |
| Voltage L1-L2 … (optional) | for the history charts only |
| Energy this hour sensor (optional) | a utility meter that resets every hour, if you have one; otherwise the energy is integrated from the grid power |
| Quiet hours start / end | only errors are sent between these times |
| Presence state (optional) | an `input_text` your presence automation writes to (section 10.4) |
| Booking calendar (optional, 2.25.0) | a `calendar` with the stays, for a house that is used now and then (section 10.5). Empty = Mode, Arrival and Departure work as before. With it: *gap kept at eco* (12 h), and the arrival / departure times used for an all-day event (12:00 / 16:00). |
| Spot price forecast sensor (optional) | a sensor with forecast prices in an attribute (section 9.6) |
| Grid operator's hourly values (optional) | a long-term statistic with your grid operator's metered hours – e.g. from the **Elvia** integration (`elvia:…`, Elvia customers only). The list shows the statistics imported by integrations; you can also type an id. Up to the operator's last published hour (usually a day behind) the month, daily peaks and top-3 use the operator's values – what you are billed for – and your meter fills the hours after. When your meter differed, you get *Meter corrected from the grid operator's values* (once per day). |

The hub also creates the first thermal zone (name, floor area, insulation class, other heat source).

**Then set your main fuse.** It is not on this form: open the panel, *Settings → General → Limits & command
patience → Internal Grid Limiter*, and enter the rating in ampere per phase. It is 63 A until you change it.

### 4.2 Thermal zones

A zone is a room, or rooms heated together. Heaters in the same zone share one temperature model: one room has one
temperature, one heat loss and one heat storage, whatever heats it. So put **all** heaters of a room in the same zone, also
a heat pump and a floor heater. Section 4.3 shows which temperature sensor each of them needs.

| Field | Meaning |
|---|---|
| Zone Name | e.g. *Living room* |
| Floor Area, Insulation Class (Old / Standard / TEK17) | start values for the model; it then learns from the room's real behaviour |
| Other heat source (2.29.0) | for a room with a fireplace or other heat that Power Controller does not control. *Learn only when the house is empty* (Away / Arriving, from 6 hours after you left) suits a cabin. *Pause learning when other heat is detected* suits a house you live in: learning stops while the room gets warmer than its heaters explain, and for 4 hours after. Weak heat (embers, sun) can go unnoticed |
| Outdoor windows and doors (optional) | the zone's openings to the **outdoors**. While one is open the zone does not learn; open longer than the eco-hold delay (default 5 min) and the zone's heaters are held at **eco** until it is closed – unless you untick that window for airing (section 5.10) |

The learned values are shown on *Settings → Learned models* and can be reset or set by hand.

### 4.3 Devices

Add one entry per device with *Add integration → Power Controller* and choose the type. All types
have a **Name** and an optional **Name in the status text** (the Nynorsk name shown in the status
sensor, e.g. *Oppvaskmaskin*). Every controllable device needs its **phase pair** (L1-L2, L2-L3 or
L1-L3 on a 230 V IT grid) and its **nominal power / current**.

#### Heating (heat pump, panel heater, floor heating)

| Field | Meaning |
|---|---|
| Entity to Control | the climate entity |
| Temperature sensor of this heater | the temperature the heater is controlled by: the room **air**, or the **floor** sensor for floor heating. See *Which sensor goes where* below |
| Floor heating: the sensor above measures the floor | tick only on a floor heater whose thermostat regulates on its **floor** sensor. Comfort / eco / out-of-town are then **floor** temperatures (e.g. 28 / 24 °C) |
| Room air sensor (optional) | only with the box above ticked, in a room heated by that floor only (a bathroom). Without it 20 °C is assumed. Leave it empty when the room also has a heat pump or panel heater |
| Thermodynamic Zone | the room |
| Heater type | *Stepless* (modulates, e.g. heat pump) or *On/off* (full power or nothing, e.g. panel heater, cable) |
| Room type | *Living room* (warm when the comfort period starts) or *Bedroom* (kept at eco while someone sleeps; gets its own Sleeping / Awake select) |
| Comfort / Eco / Out of Town Temperature Entity | the `input_number` helpers with your temperatures |
| Comfort temperature during | when this room needs comfort: *Home and awake*, *Home office hours*, *Night (sleeping)* |
| Heating Coefficient | the share of the device's heat that warms this zone (1.0 = all). With a COP table, values above 1 count as 1 |
| Heat pump: COP at −15 / −7 / +2 / +7 / +12 °C outside (2.30.0, optional) | the COP values from the data sheet (EN 14825). See below |
| Enable External Room PI Setpoint Governor | for heat pumps that measure the temperature at the indoor unit: Power Controller adjusts the setpoint until the *room* sensor reaches the target |
| Heater mode / Fan speed while controlled | the mode and fan the heater is kept in while controlled (default *heat* / *auto*; empty = never changed), see section 5.11 |
| Home Assistant Schedule Helper (optional) | a schedule helper the room follows instead of the house schedule |
| Live Active Power Sensor (optional) | the heater's power; without it, an on/off heater's power is taken from its `hvac_action` |

**COP of a heat pump (2.30.0).** A heat pump gives several kWh of heat per kWh of electricity, and less the colder it is.
With the COP table Power Controller uses heat = power × COP at the outdoor temperature, in the plan and when it learns the
room. Fill in the points you have: between them the COP follows a straight line, above the warmest it stays the same, and below the coldest
it keeps falling (never below 1). EN 14825 values are measured at part load; at full power the real COP is often lower.
What the room has learned is converted when you change the table; values you typed yourself under *Learned models* are
left alone, so check those. Leave all fields empty for a panel heater or floor cable.

**Which sensor goes where (2.30.1)**

| Heater | Temperature sensor of this heater | *Measures the floor* | Room air sensor |
|---|---|---|---|
| Heat pump or panel heater | room **air** | no | empty |
| Floor heating, thermostat regulates on **air** | room **air** | no | empty |
| Floor heating, thermostat regulates on the **floor**, only heater in the room | the **floor** sensor | yes | room **air** |
| Floor heating, thermostat regulates on the **floor**, room also has a heat pump or panel heater | the **floor** sensor | yes | empty – the other heater's sensor is used |

- Use the most reliable thermometer in the room for the air. It may belong to another device: the air sensor in a floor thermostat is
  often better than the heat pump's own reading, which is wrong while it defrosts. With such a sensor on a heat pump, turn
  on *Enable External Room PI Setpoint Governor*.
- Many floor thermostats have both an air and a floor sensor, and the names can mislead (a floor sensor may be called *outdoor
  temperature*). The one the thermostat regulates on is at the setpoint each time the cable switches on or off.
- The temperature that Home Assistant shows on the thermostat itself can be the air even when it regulates on the floor. That does
  not matter: Power Controller uses the sensor you choose here.

**Floor heating with a floor sensor.** Don't use an air sensor for a thermostat that regulates on the floor: the air
never reaches the floor's set temperature, so the plan would heat all the time. For a floor that is alone in the room, the model is
the floor (warmed by the cable, giving its heat to the air), the plan gives it part of each hour, and
pre-heating stays within 1.5 °C. The model learns when the floor temperature actually changes (e.g. at
the switch between eco and comfort) – a power sensor or *heating / idle* from the thermostat is needed.

**Floor heating together with a heat pump or panel heater (2.30.1).** Put them in the same zone. Then:
- the model describes the **room**. It is learned from the heat of all the heaters and the room's air temperature;
- the floor sensor only controls the floor heater, which keeps the floor at its own comfort / eco temperature. Give it its own
  comfort and eco helpers, not the heat pump's;
- the floor's heat counts in the room, also when the floor heater is not committed, and the other heaters give the rest.

How much power the floor takes is learned from its measured power: what it gives the room, and what it loses down and out. So a floor that is
colder than the air also gets the power it needs. *Settings → Learned models* shows the floor's temperature and the power to hold it.

#### Hot water (water heater)

| Field | Meaning |
|---|---|
| Entity to Control | the switch or water-heater/climate entity |
| Water Temperature Sensor (recommended) | the tank temperature – lets Power Controller learn standby loss and your use, and check legionella |
| Nominal / Minimum Operating Temperature Entity | nominal: the most the heater's own thermostat gives when switched on; minimum: the lowest temperature you accept at the tap |
| Daily Runtime Quota Fallback | hours per day used while nothing is learned (or without a sensor) |
| Legionella temperature / hold time (2.29.0) | the tank counts as treated when the water has been this warm for this long without a break (default 70 °C, 120 min; 0 min = reaching it is enough). Below 60 °C does not kill legionella reliably, and lower temperatures need longer |

The tank is used as a **store**: the plan heats it towards the nominal temperature in cheap hours
and lets the use draw it down towards the minimum through the dear hours. It only heats in a dear hour
when the stored heat cannot last until the next cheap hours. So the tank is often well below nominal in
the afternoon – that is intended. A legionella cycle is planned when the tank has not been treated in the last
7 days. Normal operation counts too: a tank that reaches the legionella temperature by itself gets no extra cycle.

The water heater's card always shows a **shield**. Point at it to see how long ago the legionella criteria were last met, by a
planned cycle or by normal operation. Every time they are met, the count starts again from zero.

- **Green:** day 0 to 7. When 7 days have passed a new cycle is planned, and it has day 7 to run.
- **Red** (2.30.0): more than 8 days without the criteria being met. The status text then also says to wait with using hot water
  while you are *Home* or *Arriving*. While *Away* no cycle runs, and only the card shows it.

A new tank is green for its first day, while its first cycle is due. Without a temperature sensor only the planned cycle
counts, judged by the element's power. If the tank is also not committed, Power Controller cannot know: the shield turns red
after the first day, but the status text says nothing.

If the tank sensor has been silent for 30 minutes you get a warning. After 2 hours without a
temperature the heater goes into **hot-water safe mode** and heats, so you are never without hot water.

**A relay is switched gently.** Power Controller leaves at least 15 minutes between two changes of a
water heater's relay (2 minutes for other switches) – counted from the relay's last change, whoever made
it. Only an overload (fuse / capacity) may switch it off sooner. If something else – an automation, a
thermostat helper such as *Generic Thermostat*, or the device itself – switches the relay back three
times within an hour, Power Controller leaves it alone for an hour and notifies you (*Relay switched by
something else*). Only one controller should switch a relay.

#### EV charger (OCPP)

| Field | Meaning |
|---|---|
| Charge Control Switch | the OCPP *Charge Control* switch (starts and stops a session) |
| EV Connected Binary Sensor | plugged in or not |
| OCPP Transaction ID Sensor (recommended) | the running session's id – used to recognise a running session |
| OCPP Connector ID | usually 1 |
| Charger Availability Switch (optional) | the OCPP availability switch |
| Minimum Charging Current | usually 6 A |
| EV Battery Capacity | kWh |
| EV Battery SoC Sensor (optional) | the car's state of charge; without it 50 % is assumed |
| Car's target SoC (optional) | the car's own charge limit, used as the target |
| Connector status / offered current / session energy / measured current / car's current limiter (optional) | shown on the card and used for checks |

**What the car itself tells (2.28.0, all optional, read only)**

| Field | What to enter |
|---|---|
| Car's location | the car's device tracker. Charging and preheating only while it is `home` |
| Outdoor temperature measured by the car | used for the charging loss and the preheating power |
| Car's charge timer on/off, start time, stop time | the car's own timer. All three are needed |
| Preheating calendar | a calendar where each event **starts when the car must be warm** |
| Car's climate is running | the climate switch |
| Car's climate request type | tells preheating (`timer`, `now_from_remote`) from normal driving |
| Car's climate: time remaining | minutes |

- **Location:** while the car is away nothing is charged automatically, not with *Priority now* either. To charge
  another car, set the charger to *Uncommitted* and start it on the card. If the location is unavailable, the plug
  decides.
- **Charge timer:** when it is on, the car only takes charging between start and stop, so the plan only uses
  those hours. Power Controller never changes the timer. If the target cannot be reached within it you get
  the notification *EV will not reach its target in time*.
- **Preheating** takes 30 minutes and draws power for the cabin, on top of the charge. Planned ones come from the
  calendar; the rest of the house is planned around them. While it runs, the charger offers power – also when the
  car is full or outside the charge timer – before heaters and hot water, but never above the hour allowance,
  the main fuse or the phases. If there is no room for the minimum current the car heats from its battery.
  Power is offered from the planned start; if the car has not confirmed it within 10 minutes the offer ends.
  All-day events are ignored.
- A full car keeps its session paused while a preheating is planned in the next 72 hours. If you start the climate
  from the app without one planned, a new session is started. Some chargers do not start a new session until the
  car has been unplugged; a calendar event avoids that.
- **Preheating power:** *Settings → General → EV charging*: *EV Preheat Power Mild* (2.5 kW at +15 °C) and *Cold*
  (4 kW at −10 °C). With a power sensor on the charger the real power is learned when the car preheats
  without charging; the card's **Details** show the expected value.

Power Controller sends the current as a charging profile (OCPP *TxDefaultProfile*, in amps), switches
*Charge Control* on to start a session, sends 0 A when the plan pauses, and switches *Charge Control*
off when the charging for this plug-in is done. Since 2.23.2, with a state-of-charge sensor, "done"
means the target is reached: while the car is below it the session is only paused, even when the plan
has no slot at the moment. Since 2.23.3 a charge that is running and has at most about an hour left
goes on until the target is reached, also past the end of its planned block (a cold battery takes some
energy to warm up before its level rises); the hour allowance, fuse and phases still limit it.

**Fewer charging blocks (2.23.3, 2.24.0).** Every pause means one more stop and start: wear on the
charger, and a cold battery spends energy warming up again. The settings under *Settings → General →
EV charging* keep a charge in few, long blocks:

| Setting | Default | Effect |
|---|---|---|
| EV Delay Penalty | 2 øre/kWh/h | For an EV without a deadline: what waiting costs. The first 24 hours are free, from 24 to 48 hours a fifth of it counts (2.26.0), after that all of it. A charge that needs two cheap nights waits for the second one. Higher = ready sooner at a higher price. |
| EV Pause Penalty | 3 NOK | A charge is only split when the split saves more than this per extra pause. 0 = cheapest hours only. |
| EV Minimum Charging Block | 1 h | Blocks shorter than this are merged into another block whatever the price. A charge smaller than one block stays one short block. 0 = off. |

The hour allowance, main fuse, phases and a deadline still decide: a block that cannot be merged
within them stays as it is. Since 2.24.0:

- **One even current through the hour.** When the hour allowance leaves little room for the car (at
  night often 2–3 kWh per hour next to the house and the heaters), each hour's energy is spread over
  the whole hour as one even current instead of one or two quarters at full power. The charge runs on
  at e.g. 10 A instead of starting and pausing inside every hour. This is only done when it costs less
  than the pause penalty (15-minute prices may differ within the hour).
- **A running charge goes on.** A new plan does not pause a charge that is running to continue it
  later, unless that saves more than the pause penalty.

**Charging losses and the optimal current (2.24.0).** A charging car spends a roughly fixed power on
heating the battery and on its electronics. At a low current that is a large share of the energy – in
the cold up to a quarter. Settings under *Settings → General → EV charging*:

| Setting | Default | Effect |
|---|---|---|
| EV Optimal Current From | 16 A | The plan charges at this current or more where the hour allowance has room. Lower currents only keep a charge going instead of pausing it; a charge that is running is never paused at the top of the hour to reach this current later (2.24.1). While charging, room nobody else uses in the hour tops the car up to this current. |
| EV Optimal Current To | 25 A | Above this the losses grow again; the plan only goes higher when the hours are too few. |
| EV Charging Loss Warm | 8 % | Share of the grid energy that does not reach the battery at the optimal current, +15 °C outdoors. |
| EV Charging Loss Cold | 20 % | The same at −10 °C. In between it follows the outdoor forecast. |

The plan buys the battery's need plus this loss, so the car reaches its target. Right after plug-in
the battery is still warm from driving: the warm value is used, moving to the outdoor-based value over
3 hours without charging. Set both losses to 0 to plan as before 2.24.0.

**While charging (2.24.0).** The car's share of the hour is the hour allowance minus the rest of the
house. The house load is averaged over the last 5 minutes (shorter near the end of the hour), so a heat
pump or an oven switching on and off does not start and stop the charge. After a pause for the hour
allowance the charge resumes only with 2 A of margin above the minimum current. The phases are still
protected from the instantaneous currents. The card's EV **Details** list the last starts, pauses,
resumes and stops with their reason.

A **pause** (0 A) keeps the session: the charger waits (*SuspendedEVSE*), and the transaction id and the
session energy continue when charging resumes. If the car still charges after 0 A, Power Controller
switches *Charge Control* off – after 1 minute in safe mode or when the hour or a phase is at risk,
otherwise after 5 minutes – and sends the notification *EV charger did not pause*. That ends the
session; a new one starts when charging is planned again. Since 2.23.2 only a power or current
reading reported **after** the 0 A command counts (a paused Wallbox stops sending meter values, so the
last ramp-down reading stayed on the sensor); without one, the connector status decides.

The profile stays stored on the charger. When you set the charger to *Uncommitted* it is set back to
the manual current (full current unless you changed it on the card). If you remove Power Controller,
set the charger to Uncommitted first.

#### Switch

A relay or smart plug (water heater on a relay, pump, dehumidifier). Set the runtime it needs per day
on its card or with `number.pc_<device>_runtime_hours`. An optional schedule limits when it may run.

#### Pipe heating (2.25.0)

A frost-protection heating cable on water pipes, on a switch. It is never moved for price by the
optimiser – the rest of the house is planned around it.

| Field | What to enter |
|---|---|
| Entity to Control | the cable's switch |
| Nominal Power, Phase Pair, Power Sensor (optional) | as for other devices; without a power sensor the cable counts with its full power while the switch is on |
| Pipe temperature sensor (optional) | with it, a **thermostat**: on below *switch on below* (2 °C), off above *switch off above* (5 °C) |
| Outdoor temperature at the pipe (optional) | moves the hub's outdoor forecast by the difference (e.g. a cold crawl space); else the colder of the hub's weather entity and outdoor sensor now (2.29.3), and the weather forecast ahead |
| Hours per day table | **without** a pipe sensor (or when it has not reported for 3 h): hours per day by outdoor temperature, as `°C:hours` pairs – default `5:0, 0:2, -5:6, -10:12, -15:24`, straight lines between them |
| Wind factor | wind makes it colder by this many °C per m/s (default 0.3; from the hub's weather forecast) |
| Most planned switchings per hour / per day | 0 = no limit (defaults 4 and 48). On and off count as one each. A low limit spares the relay: with 10 per day the cable heats in at most 5 longer periods. Switchings by the grid limiter are not counted (2.30.2) |
| Critical pipe temperature | below this with the cable off for 5 minutes: notification *Water pipe near freezing* (1 °C) |

**Without a pipe sensor** the hours become **15-minute blocks spread evenly over the day**: 2 h is 8
blocks, about one every 3 hours. Each block may move to the cheapest quarter in the middle of its own
window. Each hour uses the forecast temperature and wind for that hour. When the switching limits do not
allow that many blocks, the blocks get longer and fewer (8 × 15 min becomes 4 × 30 min).

**The heat account (2.30.1).** The plan says when the cable heats, an account says how long. If a block is moved or held
back, the missing hours are given later. The switching limit is not exceeded for it: the cable is only switched on when there is
a switching left to switch it off again. If no switching is left to come back on, it stays on a little longer instead, and the next pause gets
longer. The card shows how far behind it is when that is an hour or more. If it is held off and falls well behind for an hour, you
get the notification *Water pipe near freezing*.

**The grid limiter (2.30.2).** When there is no room under the capacity step or the fuse, the cable is switched off, and on again
when there is room. These switchings are not counted, and the switching limits never stop them. The heating period goes on where it was
cut, and the missing time is given afterwards. A cut lasts at least 10 minutes, to spare the relay when the load is right at
the limit. The card shows *Paused by the limiter* and how many switchings the limiter has made in the last 24 hours.

**With a pipe sensor** the thermostat decides. A pipe below the critical temperature may always be
switched **on**, even when the switching limit is used up. The capacity step is never exceeded for it.
If there is no room, you get the notification.

#### Household appliance

Dishwasher, washer, dryer or oven. Power Controller learns the energy and duration of each program (for washers also
per temperature) and adds a delayed start or a running program to the plan as a fixed load.

**Choose only the Device (2.31.0).** Power Controller finds the entities, also when you have renamed them:

| Machine | Integration in Home Assistant | You can |
|---|---|---|
| Dishwasher, washer, dryer | *Home Connect* (Home Assistant's own) | follow it, start it from the card, and let the limiter pause it if the machine has a pause (section 5.1) |
| Samsung washer, dryer | *LocalThings* | follow it, start it from the card, and let the limiter pause it (section 5.1) |
| Other machines, also from *Home Connect Alt* | any | follow it |

- **Power sensor** (optional): measures the energy of each program. It may belong to another device, such as a smart plug.
  Without one, a Samsung machine's own energy counter is used. For other machines only the time of each program is learned, and the
  energy stays at *Energy per run until learned*.
- **May be paused by the limiter** (off until you tick it): a running program is paused when power is short, and goes on when there
  is room. Section 5.1 tells how. It has no effect for a machine without a pause in Home Assistant.
- **Only for machines Power Controller does not know** (closed at the bottom of the form): here you choose the entities
  yourself. The fields are not used for the machines that can be started from the card.

**Changing from Home Connect Alt to Home Connect:** open the machine's settings in Power Controller, choose the device that
belongs to *Home Connect*, and save. The learned programs and your own program names come along. Then *Home Connect Alt* can be
disabled. If you disable it first, the card says that the device has no entities in use: choose the new device.

#### Simple appliance (read only)

Coffee maker, kettle, toaster: **energy per run**, **runs per day**, and optionally a power sensor or
an *on while it runs* entity. A short run does not trigger the capacity protection.

### 4.4 First checks

1. Panel → **Overview**: grid power, phases and every device are shown with plausible values.
2. Panel → **Distribution**: every phase shows the size of your main fuse, e.g. `12.7 / 25 A`. If not, set the *Internal
   Grid Limiter* (section 5.7, which also has the overload times for your type of fuse).
3. Panel → **Settings → Prices**: price model, Norgespris / strømstøtte values, your **grid tariff**
   (compare with your grid operator's price list) and your **supplier's mark-up and monthly fee**.
4. Panel → **Settings → Schedules**: draw your **house schedule** (section 10.1).
5. Set each device to **Committed** when you want Power Controller to control it (section 5.1).
   Start with one heater, watch it for a day, then add the rest.

---

## 5. Key ideas

### 5.1 Committed or not

Each device that Power Controller controls has a **Committed** switch (`switch.pc_<device>_committed`):

- **Committed** – Power Controller controls the device.
- **Not committed** (manual) – you control it yourself. Power Controller still counts its expected
  use as a fixed, never-shifted load, so the plan and limits stay correct.

When you set a device to not committed, it is handed back in a sane state (heater at comfort,
water heater and switches on, the EV charger at its manual current).

**Dishwasher, washer and dryer (2.31.0).** These have no such switch. Instead the limiters may **pause** a running program and let it
**go on** again, if you tick *May be paused by the limiter* in the machine's settings (section 4.3). It is off until you do. If
you turn it off during a pause, the program goes on.

- **The order is the distribution priority**, as for everything else (section 5.2). With the lowest priority the machine is the first
  to be paused. With the highest it is the last, after all heaters and the car. Programs go on in the same order, highest first.
- **Why it is paused:** the main fuse is overloaded for longer than the acceptance time, or this hour's energy does not reach down to it.
- **When it goes on:** when there is room, after 5 minutes at the earliest. The next hour's plan makes room for the rest of
  the program. It then runs for at least 10 minutes, unless a limit is being broken.
- **You decide:** *Resume now* on the card, or the button on the machine, starts it again at once, and that program is not paused again.
  A program you pause yourself is never resumed for you. If the door is opened during a pause, you must press *Resume*.
- **It is only paused when it can be resumed.** Remote start or Smart Control must be on. If it still cannot go on, you get
  a notification after 5 minutes, and Power Controller keeps trying.
- **Not paused:** a machine that draws little power (rinsing, draining), a program that is almost done, or any machine while the
  grid meter is silent. A start that waits is not moved.
- **Use a power sensor if you can**, such as a smart plug made for the load. Without one Power Controller sees what the machine used by
  how much the grid meter falls. A pause that gave nothing is ended within about a minute, and it waits half an hour before the next try.
- **The machine must have a pause in Home Assistant.** A Samsung washer in *LocalThings* has one. *Home Connect* only makes the button
  *Pause program* for machines that offer it, when Home Assistant connects to them. If yours only has *Stop program*, it cannot be
  paused. The machine's card says so under *Details* if you have allowed it. Try this once: start a program, reload the *Home Connect* integration while it runs, and look for
  the button. If it appears, Power Controller uses it. A program is never stopped, since that would end it.

An uncommitted **EV charger** can be controlled on its card: **Start**, **Pause / Resume**, **Stop**
and **Current offered** (section 8). Power Controller does not limit it then – not in safe mode and
not at a phase overload.

### 5.2 Priorities

Two priority lists decide who comes first:

- **Planning priority** – when the hour's energy is not enough for everything, which device's needs
  are planned first.
- **Distribution priority** – when the power right now must be reduced, which devices are reduced
  last.

**Loads that are not controlled (2.26.0).** What the rest of the house draws right now – washing machine,
dishwasher, oven, lights – comes out of the hour's budget first. The controlled devices share what is left,
in distribution priority order; a heater that no longer fits waits (eco setpoint) until there is room
again. The load is averaged over up to 5 minutes, so a kettle does not switch your heaters. The
*Distribution* page shows it as *other loads*. A dishwasher, washer or dryer that may be paused (section 5.1) is not
one of these: it has its own place in the list.

Edit them on *Settings → Priorities* (drag and drop). **Priority profile** (Normal, Comfort, Hot Water,
EV Boost, Economy) shifts the planning weights for groups of devices without changing the lists. *Hot Water* (2.29.3)
is for days with much hot water use: while you are home the tank is kept within 5 °C of its nominal temperature, also in
expensive hours, and comes first when capacity is short. It costs more, so change back to *Normal* afterwards. Without a
tank temperature sensor only the weight applies.

**Priority now** (`switch.pc_<device>_priority_now`, also a button on the card) puts one device first
right now – e.g. "charge the car now".

### 5.3 The capacity step and the hour allowance

The grid tariff's capacity charge is set by the **average of the three highest hours, on three
different days, in the month**. Power Controller keeps every hour inside the step you choose
(*Settings → Prices → Grid prices → Capacity step*). The **hour allowance** is the energy one clock
hour may use without raising the charge: the step minus a buffer (*Capacity Step Buffer*, next to
the capacity step; 0.15 kWh by default, 0–1 kWh since 2.23.2), or more when a
higher hour is already "paid for" (today's own peak, or a level at or below the third-highest finished
day). Since 2.23.2 the allowance is **lower** when an earlier day of the month was high: it is the
level that keeps the average of the three highest days at or below the step minus the buffer even if
two more days reach it. Example with a 5 kW step, the 0.15 kWh buffer and one day at 5.42 kWh:
(5.42 + 4.565 + 4.565) / 3 = 4.85, so every later day of that month gets 4.565 kWh. Correcting a
wrong day (section 9.5.1) raises it again. The *Overview* shows the
allowance, the energy so far this hour and the projection.

### 5.4 Main fuse and phases

On a 230 V IT grid every device sits between two phases. Power Controller tracks the current on L1,
L2 and L3 and never plans or distributes above your main fuse (*Internal Grid Limiter*) or an
external limit. How long a short overload is tolerated is described in section 5.7.

With a **single-phase** supply (*Grid system* on the hub, 2.25.0) there is only the pair L1-L2: every
device is on it whatever its own phase pair says (the device form only offers L1-L2), and the panel
shows L1 and L2 only.

### 5.5 Comfort, eco and out-of-town

Each heater has three temperatures:

- **Comfort** – when the room is in use (per the house schedule and *Comfort temperature during*).
- **Eco** – the rest of the time, and in bedrooms while someone sleeps.
- **Out of town** – when Mode is *Away*.

Living rooms are warm **when** the comfort period starts: heating starts in time, with a learned
start margin per room. When power is cheap a room may be heated up to 2 °C above its target to store
heat. Bedrooms are never heated above eco while someone sleeps.

**Comfort tolerance (2.24.0).** *Settings → General → Heating comfort → Comfort Tolerance At Start*
(default 0.5 °C) is how far below comfort a room may be when a comfort period starts, and during it.
Below that the plan pays a very high price, so it starts the warm-up early enough even when the morning
hours are dear – and a slow heater (a heat pump on a cold night) is kept closer to comfort overnight
instead of being planned to reach it hours after the period starts. Within the tolerance the room's
priority decides as before. Smaller = warmer mornings and more energy.

*Night setback with a heat pump.* Letting a house cool at night saves heat loss, but the recovery
in the morning runs the heat pump hard, often in the coldest and dearest hours, with a lower
efficiency (COP). With a heat pump a shallow setback (eco 1–1.5 °C below comfort) is usually as cheap
as a deep one and much more comfortable. With a COP table (section 4.3) the plan takes the lower efficiency into account.

### 5.6 Warmer / colder

Each heater has a ± 2.5 °C correction (`number.pc_<device>_temp_offset`) on top of comfort and eco.
It is reset when the house (or, for a bedroom, the room) goes to sleep. Comfort and eco stay as set.

### 5.7 Overload acceptance

A fuse or breaker does not trip the moment the current passes its rating. It carries a small overload for
many minutes, but a large one only for seconds. Power Controller uses this: a short overload is allowed to
pass, and your devices are only turned down when it lasts. The settings say how large an overload may be and
for how long. **They must fit your main fuse or breaker**, so go through them once when you set up the hub.

#### What happens in an overload

Each phase is followed by itself. "Fuse size" is the current limit per phase that you have set (step 2 below).

1. **Acceptance.** The current is above the fuse size. Nothing is turned down yet, but nothing new is started
   on that phase. The phase's **overload reserve** drains from 100 % towards 0 %.
2. **Ramp-down.** The reserve is used up. The limit is lowered evenly from the overload level to the fuse
   size, and the devices follow it, lowest *distribution priority* first.
3. **Recovery.** The current is at or below the fuse size. The reserve fills up again.

- If the overload ends during step 1, there is no ramp-down. The reserve just fills up again.
- The acceptance time counts from a full reserve. With a reserve of 50 % you get half the time.
- After a ramp-down, the next overload is tolerated when the reserve is back at 10 %.
- A very large overload (*immediate limit*) skips steps 1 and 2: the limit goes straight to the fuse size.
- An overload that Power Controller's own devices make is not tolerated. Example: a water heater is idle, and a floor
  heater runs on its power meanwhile. When the water heater comes on, the floor heater is switched off at once.

Example with a 25 A fuse, the default values, and a house that wants 30 A (20 % too much):

| Time | What happens |
|---|---|
| 0–2 min | Acceptance: 30 A is allowed. The reserve goes from 100 to 0 %. |
| 2–7 min | Ramp-down: the limit goes from 30 to 25 A. |
| from 7 min | Recovery: with 20 A or less on the phase, overloads are tolerated again after 2 minutes, and the reserve is full after 20. |

#### Setting it up

1. **Find the rating and type of your main fuse or breaker.** It is printed on it: `C25` is a 25 A breaker of
   type C, `K25` or `Z25` a stricter type, and `gG 25 A` (or `gL`) a screw fuse. If you cannot tell, ask an
   electrician, and use the values for the strict breaker until you know.
2. **Set the fuse size** in the panel: *Settings → General → Limits & command patience → Internal Grid
   Limiter*. It is 63 A until you change it. If you also have an *External Shared Grid Limiter*, the lower
   of the two counts.
3. **Enter the times** in Home Assistant: *Settings → Devices & services → Power Controller → Configure →
   Sensors and general settings*. The seven fields are at the bottom of the form.
4. **Check it** on the panel's *Distribution* page: every phase must show your fuse size, e.g. `12.7 / 25 A`.

| Field | Default | Breaker type B, C or D | Strict breaker (K, Z) | Screw fuse gG / gL, 16 A or more |
|---|---|---|---|---|
| Acceptance time at 5 % overload | 10 min | 8 min | 2 min | 20 min |
| Acceptance time at 20 % overload | 2 min | 0.8 min | 0.4 min | 15 min |
| Ramp-down time at 5 % overload | 10 min | 3 min | 0.5 min | 10 min |
| Ramp-down time at 20 % overload | 5 min | 0.5 min | 0.5 min | 5 min |
| Recovery time at 80 % load or less | 20 min | 20 min | 20 min | 20 min |
| Recovery time at 100 % load | 60 min | 60 min | 60 min | 60 min |
| Immediate limit from | 1.5 × | 1.25 × | 1.2 × | 1.25 × |

**Do not keep the default values with a breaker.** From about 1.2 × the fuse size (type B, C, D) or 1.1 × (K, Z)
they tolerate an overload for longer than the fastest breakers of that type do, so the breaker may trip first.

The breaker columns use about half of the shortest trip time in one manufacturer's published curves; the fuse
column follows from a gG fuse being made to carry 1.25 × its rating for an hour. They are a starting point: the
data sheet of your own breaker or fuse goes first. A breaker in a warm cabinet trips sooner than the data sheet says.

#### What each field does

"5 % overload" means 1.05 × the fuse size, "20 % overload" 1.2 ×. With a 25 A fuse that is 26.25 A and 30 A.

| Field | Meaning | A higher value means |
|---|---|---|
| Acceptance time at 5 % / 20 % overload | how long the overload may last before anything is turned down | fewer interruptions, but the fuse is overloaded for longer |
| Ramp-down time at 5 % / 20 % overload | how long the limit takes from the overload level down to the fuse size, after the acceptance time | a softer reduction, but the fuse is overloaded for longer |
| Recovery time at 80 % load or less | from an empty to a full reserve when the phase has cooled off well | a longer wait before the next overload gets the full time |
| Recovery time at 100 % load | the same when the phase is right at the fuse size, where a fuse hardly cools | as above |
| Immediate limit from | the overload that is never tolerated, as a multiple of the fuse size | larger overloads are tolerated |

- **Between the values** Power Controller calculates: with the defaults, a 10 % overload is accepted for 7.3 minutes
  and ramped down in 8.3. Below 5 % the 5 % times apply.
- **The 20 % times apply to everything from 20 % up to the immediate limit.** Choose them for the overload just
  below the immediate limit, not for 20 %.
- **Your own values:** read the shortest trip time for that overload in the data sheet. Keep the acceptance time
  plus half the ramp-down time below half of it.

#### What Power Controller can turn down

- **EV charger:** keeps its current through the acceptance time, and then follows the ramp-down step by step.
- **On/off devices** (switches, water heater, heaters with a thermostat): keep running through the acceptance time. They
  cannot be turned down gradually, so in the ramp-down they go off, or to their lower setpoint, one at a time when there is
  no longer room for them.
- **Heat pumps and other stepless heaters:** keep running too. Power Controller cannot lower their power step by step. They
  go to their lower setpoint only when there is room for less than about a quarter of their nominal power, so a small
  overload can last while a heat pump runs.
- **Dishwasher, washer and dryer that may be paused** (2.31.0, section 5.1): keep running through the acceptance time. Then the
  program is paused when its turn comes in the distribution priority.
- **Everything else** – oven, devices that are not committed: cannot be turned down. If they
  overload the phase by themselves, it stays overloaded.

Power Controller keeps 1 A free on each phase before it **starts** something. A device that is already running is not
switched off for that last 1 A. The EV charger is the exception: when there is no overload, its current is set so that 1 A stays
free, and it pauses if that leaves less than its minimum current.

#### On the Distribution page

| Text on the phase | Meaning |
|---|---|
| *OK · overload reserve full* | no overload lately |
| *OK · overload reserve 45 %, refilling* | the overload is over, recovery is under way |
| *above 25 A, tolerated for now · overload reserve 45 % left* | acceptance: nothing is turned down yet |
| *being brought down to 25 A · overload reserve 5 %, new overloads are tolerated from 10 %* | ramp-down, or waiting for the reserve |

If a phase is often limited, spread the devices over the phases, or change the *distribution priority* so that the
least important device is reduced first (section 5.2).

### 5.8 Safe mode

If the grid power sensor stops updating for longer than the *Sensor Stale Fallback Timeout*, Power
Controller cannot see the house. It then limits the controlled devices to a safe budget until the end
of the hour after the sensor is back. You get an error notification and the panel shows **SAFE MODE**.

### 5.9 Command patience

To avoid wearing devices, a new setpoint or current is only sent when the change is meaningful (EV
≥ 2 A, setpoint ≥ 0.5 °C) and at most every 5 minutes – every 30 minutes for heaters regulated by an
external room sensor. Reductions that protect the hour or a phase go out at once, and so does the first
command after you change Mode, Occupancy or a bedroom state. All values are on *Settings → General*.

### 5.10 Learning

**Doors and windows.** *Settings → Learned models → Doors and windows* lists every door and window
sensor with its name, area, entity id and whether it is open now (2.25.1). Search by name, area or entity
id, or show only the sensors in use or not used. *Also other binary sensors* adds sensors that are not
typed as door or window. For each sensor, choose:
- **Not used**.
- **Outdoor window / door of** a zone: the same as choosing it in the zone's settings, and saved there.
- **Door between two zones**: then choose the two zones it joins.

Then press *Save*. While a door between zones is open and the two zones are within 1 °C of each other,
little heat flows and both keep learning; with a larger difference both pause.

**Eco hold.** When an outdoor window or door has been open longer than *Window Open Eco Hold Delay*
(*Settings → General → Heater mode & fan*, default 5 min, 0 = off), the zone's heaters are set to eco at
once, and back to the plan at once when it is closed. The card shows *Window open – held at eco*. An
inner door never holds the heaters at eco.

**A window you leave open for airing:** on *Settings → Learned models → Doors and windows*, untick
*Eco hold when open* on its row and press *Save*. It then never triggers the eco hold – the room keeps
its planned temperature – but learning still pauses while it is open. The other windows keep the hold.
With the delay at 0 no window holds at eco, and Power Controller never changes a setpoint because of a
window. The hold only lowers the setpoint to eco; it never switches a heater off.

- **Rooms:** how fast each zone heats up and cools down. Paused while an outdoor window or door is
  open, while an inner door is open to a zone more than 1 °C warmer or colder (see *Doors and windows*
  below), and while a heater in the room is in another mode or fan speed than normal. A room learns only when its heaters'
  power is known: a power sensor, or *heating / idle* from the climate entity. The room temperature
  sensor must measure the **air** – not a floor sensor that the floor thermostat holds constant.
  Changing a zone's room sensor starts its model again. If a learned value gets stuck at its limit, or the
  learned response to heat is more than 8 times away from the start value (2.26.0),
  the zone shows **Unreliable** and the plan uses the start values until you fix the cause and reset.
  A new model moves gradually from the start values to the learned ones over its first 30 samples (2.30.1).
- **Warm-up margin:** if a living room was not warm in time, it starts earlier next time.
- **Hot water:** standby loss and when you use hot water.
- **Appliances:** energy and duration per program.

See and adjust it on *Settings → Learned models*.

### 5.11 Heater mode and fan

While a heater is committed, Power Controller keeps it in its **normal mode and fan** (per device,
default *heat* / *auto*; empty fields mean it never changes them):

- It sets them when you commit the heater.
- You may set the fan to *Low* or *Silent* (less noise) or change the mode by hand. It stays like that
  **as long as the room keeps its temperature**. The card shows "Manual: fan Silent …".
- If the room is more than the *Heater Mode Shortfall Limit* (default 0.5 °C) below its target for
  30 minutes, the normal mode and fan are set again and you get a warning.
- Every night at the *Nightly Heater Mode Reset Hour* (default 03:00) every committed heater gets its
  normal mode and fan again.

---

## 6. Everyday use

Most of the household never needs the panel. The **object cards** on your dashboards (section 8) and
the **status text** are enough:

| You want to … | Do this |
|---|---|
| make a room warmer or colder for a while | **+ / −** on the card's *warmer / colder* (if shown) – it resets at bedtime |
| change a room's comfort or eco temperature | Comfort / Eco on the card |
| go to bed earlier in one bedroom | the bedroom's **Sleeping** button (stays until you, or an automation, choose *Follow the house* again – 2.25.0) |
| charge the car now | **Priority now** on the EV card |
| charge the car by a time | EV card: target %, *ready by* time (deadline switch on) |
| go away for days | Mode **Away**, and set **Arrival Time** – the house is warm when you come home |
| tell the plan when you leave | **Departure Time** |
| work from home tomorrow | **Home Office Tomorrow** switch (recurring home-office weekdays: chips under the house schedule) |
| control a device yourself | switch it to *not committed* on its card |

**Mode** (`select.power_controller_mode`): *Home*, *Away* (out-of-town temperatures), *Arriving*
(heats up for the arrival time). **Occupancy** (`select.power_controller_occupancy`): the situation
*now* – *Home and awake*, *Sleeping*, *Away*. Both can be set by your presence automation (section 10.4).

**Status text:** `sensor.power_controller_status` says in plain Nynorsk what the household notices,
e.g. *"Elbil ladar med 7,2 kW, ferdig om 2 t 10 min (kl. 06:40). Oppvaskmaskin går (Eco 50) – ferdig
om 1 t 5 min (kl. 14:25)."* When there is nothing to tell, the sensor is empty (since 2.23.1). Put it on the family dashboard.

---

## 7. The panel, page by page

The **Power Controller** panel in the sidebar is for the person who looks after the system. It updates
every 10 seconds. Every chart can be shown full screen.

**Menu and header (2.25.0).** The pages are in the menu on the left; *Settings* opens its sections right
under it. *Collapse* (bottom of the menu) shrinks it to icons. On a phone the menu is a bar at the bottom
(Overview, Price, Plan, Devices, *More* for the rest). Each page starts with the date, the title and a
one-line summary; the date line also says when and how the plan was made (2.25.1). Under it a status
line shows start-up, *SAFE MODE* and a capacity step that needs your approval or has been accepted. On a
phone the Occupancy and Mode menus open right under the header.

**Press a value to see its history (2.30.3).** A number that comes from an entity opens Home Assistant's own window with the
history, on the panel and on both cards. A calculated number with no entity behind it (heat loss, a planned cost) does nothing.
The prices and the history charts show their details when you point at them.

**Occupancy and Mode from the header.** Click *Occupancy* or *Mode* at the top right to change it
without going to Settings. The Occupancy menu explains each choice and shows what the house schedule
says and what is in effect now (and that Occupancy is ignored while Mode is *Away*). The Mode menu also
has the Departure and Arrival time, each with *Clear*.

**Appearance.** *Settings → General → Appearance*, kept per browser: **Style** *Nordic* (Power
Controller's own light and dark style with the Inter font) or *Home Assistant theme* (colours, cards
and font from your theme). With Nordic, **Light or dark** is *Auto* (follows Home Assistant's dark mode),
*Light* or *Dark*. The layout and the chart colours are the same in both styles.

**Where Mode, Occupancy and Priority are shown (2.25.4).** Also under *Appearance*, with a separate switch for
each (Priority since 2.29.1; it sits below the other two). These are saved in Home Assistant and apply to everyone:
- **Menus in the header** – turn one off to hide its menu on every page. In a cabin, for example, show
  only Mode and let the house schedule decide Occupancy without anyone seeing it.
- **Buttons on the Overview** – Mode (with the Arrival and Departure times) and / or Occupancy as large
  buttons on the Overview, under the tiles and above *Arrivals, stays & departures*. They replace the
  header menu on every page (2.25.5; before, only on the Overview).
- **Priority choices (2.29.2)** – the priority profiles that can be chosen. Turn off the ones you never use, for example
  *EV Boost* without an EV charger. They also disappear from the Home Assistant select, so an automation can no longer
  choose them. *Normal* is always available; turning off the profile in use changes it to *Normal*.

### Overview
**Status (2.29.0).** Under the tiles: the status text (the same as `sensor.power_controller_status`). The priority
profile (*Normal*, *Comfort*, *Hot Water*, *EV Boost*, *Economy*) is below Mode and Occupancy (2.29.1).

KPIs (grid power, hour allowance, energy this hour, projection, capacity step, price now), live power
per device, phases (currents and voltages), the last three days and the plan ahead. Banners show safe
mode and a capacity step that needs your approval. **Arrivals, stays & departures** (2.25.1) lists the
coming stays from the booking calendar: arrival and departure with the time left, the stay in progress,
gaps kept at eco and empty periods. Without a booking calendar it shows the Departure and Arrival times
when set; with nothing planned it is hidden. The KPI tiles are compact and fit in one row on a wide screen.

**Click a value** – a tile's number, a chart legend, a phase current or a device's live power – to open
Home Assistant's history for the entity behind it. The **dot** in the corner of *Grid power* shows the
grid sensor: green = a value within 10 s, yellow = 10–60 s, red = older or unavailable.

### Price
- **Energy part** (tile) – the energy price now under your price model (named in the tile), with the
  supplier's mark-up and VAT. Below it, small: the same price under the two other models (Norgespris,
  Spot + support, Spot), for comparison. *Energy part + Grid part = Price now.*
- **All-in price · 72 h** – energy and grid parts per hour (15-minute prices when Nord Pool publishes
  them) and the spot price. Hours Nord Pool has not published yet (forecast) are shown in **amber**. The hint shows from when the prices are **forecast**, and the average
  error of past forecasts.
- **Norgespris volume** – used and remaining volume this month and when it is projected to run out.
- **Grid tariff** – today's periods and the capacity steps.
- **Norgespris vs. spot** – see section 9.7.

### Plan
The 72-hour plan per device (stacked by priority), the plan for devices that are not committed (as a
forecast), occupancy for 7 days, and **plan vs. actual** for the last week.

### Distribution
A live flow: grid → limiters (main fuse, capacity step, overload) → distribution → devices, with power
lent between devices, and the decision per device (running, waiting, blocked, shedding, priority now).
Below it, the current and the **overload reserve** of each phase (section 5.7).

### Devices
All object cards, grouped by type.

### Reports
- **Consumption** per day, week, month or year: kWh by category (Heating, Hot water, EV charging,
  Appliances, Switches, *Other (not configured)*). Tap a bar for that period's tiles (used, cost,
  highest hour, share not configured) and the **per device** table (kWh, NOK, share). Days before the
  report started show the meter's total only (grey), read once from Home Assistant's long-term
  statistics – as far back as they go, up to five years. The report keeps five years.
- **Benchmark** – this month compared with a *reference run* of the same house and comfort, planned
  without prices and without the capacity step (the least energy, EV charged at once): NOK saved in
  total and in %, from cheaper hours and from lower peaks, the extra energy used by pre-heating, kWh
  moved in time and øre saved per kWh moved. *What studies found* lists published findings as context
  (not targets – other countries, tariffs and years).

### Settings
| Sub-page | What is there |
|---|---|
| **General** | appearance (style, light or dark), house settings (Mode, Occupancy, Priority profile, Departure and Arrival time, baseload), heating comfort, heater mode & fan, EV charging, limits and command patience, decision log – each with a **?** help text |
| **Schedules** | the **house schedule** and Power Controller's own schedules (section 10) |
| **Presence** | link your presence automation (section 10.4) |
| **Priorities** | planning and distribution order (drag and drop) |
| **Prices** | **Energy price** (price model, VAT, comparison, Norgespris / strømstøtte lists), **Grid prices** (capacity step, *Is a higher step worth it?*, grid tariff lists), **Supplier mark-up** (agreements) – section 9 |
| **Learned models** | thermal models per zone, hot-water models, appliance program registers (with your own program names) |
| **Notifications** | receivers, *Errors only* per receiver, test message, message log (section 11) |

**Decision log (2.24.0).** Power Controller keeps a log of its own decisions: one line per minute
with the price, the hour allowance and the energy used so far, the grid power and the phase currents,
and per device what the plan wanted, what the distributor granted and what the device did (room
temperature, target, setpoint, the car's state of charge and current, …). Every new plan is stored as a
snapshot of the next 24 hours with its inputs, and every EV start or pause with its reason. The files
are in `/config/power_controller_log/` (one per day, about 3–6 MB) and are kept *Decision Log Days*
(default 14, 0 = off). *Settings → General → Decision log → Download log* gives the last 1–14 days as
one packed file to hand over for an evaluation of how well the targets are met.

---

## 8. The object card

Add it in the dashboard editor (*Add card → Power Controller object*) or in YAML:

```yaml
type: custom:power-controller-object-card
entity: sensor.pc_living_room_heat_pump_plan   # the device's plan sensor
show_plan: true            # 24-hour plan strip
show_distribution: true    # live status from the distribution
show_targets: true         # comfort / eco, nominal temperature, runtime, EV target
show_room_state: true      # bedroom: Follow the house / Sleeping / Awake
show_correction: false     # warmer / colder (± 2.5 °C)
manual_features: [modes, temperature, fan]   # controls shown when not committed
manual_modes: [heat, "off"]                  # which of the device's modes are offered
```

**What the card shows:**

- **Header** – name, state, and the *Committed* badge (tap to switch).
- **Temperatures (2.29.1)** – for heaters and water heaters, side by side:
  - **Room / Floor / Water now** – measured, from the sensor the plan uses. The device's own reading is below
    it when it differs.
  - **Target** – what the room should have now (comfort, eco or out-of-town). For a tank: its nominal
    temperature, with the minimum below. Only shown while committed.
  - **Setpoint** – what the device is set to. It can be higher than the target while heat is stored in cheap
    hours or the regulator corrects for the room sensor.

  Press one of them for its history (2.30.3). *Target* opens the setting it comes from now: comfort, eco or out-of-town. The
  other values on the card work the same way: power, status, *Comfort* and *Eco*, the rows under *Details* and the last command.
- **Status** – Running, Waiting, Blocked, Shedding, Priority now … and power now / power granted.
- **Plan strip (24 h)** – bars: planned kWh per hour. For heaters: **green line** = target temperature
  (comfort / eco / out-of-town), **white line** = planned setpoint (higher than the target before a
  comfort period or while storing cheap heat), **dashed blue** = expected room temperature. Tap an hour
  for the values.
- **Next action** – e.g. "Heating now until 20:00 · setpoint 30.0 °C", "Charging 01:00–05:00 · done ≈ 05:10".
- **Regulator** – for a heater with *Enable External Room PI Setpoint Governor*. *Calculated setpoint* is what the regulator wants
  now. *Setpoint on the device* is what the heater really has, with the time it was sent. They can differ for a while: normally there
  are at least 30 minutes between two setpoints to a regulated heater (*Settings → General → Limits & command patience*). The heading
  then says *waiting*, and a line below tells when the next change is allowed. A difference that is too small is not sent at all.
  *Not in use now* means that a window is open, power is limited or the room sensor has no value.
- **Controls** – comfort / eco, warmer / colder, bedroom buttons, EV target and deadline (date and
  time since 2.24.0), runtime.
- **Priority now** and, while a command is held back, when the next change is allowed.
- **Not committed:** the device's own controls (modes, temperature, preset, fan, swing, on/off). In the
  card editor, *Controls shown when not controlled* lists only the controls the device has, and *Modes
  offered on the card* lists its own modes – e.g. only Heat and Off.
- **Not committed, EV charger:** **Start** (current, then Charge Control on), **Pause** (0 A – the
  session continues) / **Resume**, **Stop** (Charge Control off – the session ends) and **Current
  offered** (− / +, from the charger's minimum to its maximum; changing it while paused resumes at the
  new current). The same as the service `power_controller.ev_manual`.
- **EV charger:** the car's current limit, target SoC and *Ready by* are always shown (2.25.1);
  *Details* holds the session information and the sensors.

### 8.1 The house card

One card for the family dashboard (2.25.1). It works for every user, not only admins. Add it in the
dashboard editor (*Add card → Power Controller house*); every option can be set in the visual editor
(2.25.3). In YAML:

```yaml
type: custom:power-controller-house-card
title: ""              # optional heading – none by default
show_info: true        # what is going on now
show_modes: true       # Mode and Occupancy buttons
show_bookings: true    # stays from the booking calendar
show_times: true       # Arrival / Departure fields
show_plan: true        # the plan for the next 24 h
```

- **What is going on now** (2.25.3) – the same text as the *Power Controller Status* sensor: an EV
  charging and when it is done, appliances running, limiting to stay within the capacity step, safe
  mode, a step that needs approval. Hidden when there is nothing to tell.
- **Mode** – *Home*, *Away* (a locked house) or *Arriving*. With a booking calendar, a line says
  whether Mode follows the calendar or was changed by hand (then the calendar takes over again at the
  next arrival or departure).
- **Occupancy** – *Home and awake*, *Sleeping*, *Away* (a house with an arrow out), with what is in
  effect now and what the house schedule says. Greyed out while Mode is *Away*.
- **Bookings** – the coming stays from the booking calendar (30 days ahead): the stay now, the next and
  later ones with the time left, gaps kept at eco and empty periods. Under them the **Arrival** and
  **Departure** times, each with the time left and *Clear*. Without a calendar the section is called
  *Arrival & departure* and has only the two times.
- **Plan · next 24 h** – planned kWh and the estimated cost, kWh per category (heating, hot water, EV
  charging, …), a strip with the occupancy per hour, what starts next (or runs now), and a warning when
  some energy cannot be planned in time.

The buttons use the normal Mode / Occupancy selects and Arrival / Departure entities, so automations and
the panel see the same change.

### 8.2 Dishwasher and washer (2.31.0)

The object card of a dishwasher, washer or dryer that Power Controller can start (section 4.3) has its own controls. Add it
like any other object card, with the machine's plan sensor (`sensor.pc_<machine>_plan`). It works for every user.

**At the machine first:** turn on *Remote start* (Home Connect) or *Smart Control* (Samsung), and close the door. The machine refuses
a start without it, and the card tells you what is missing.

**Ready**

- **Start buttons** – one tap starts a saved choice. A dishwasher with the program Super 60 gets the button *Super 60 · done 06:00*. Make
  your own: choose the program and the time below, press *Save these choices as a button* and give it a name. Remove one in
  the same place.
- **Program**, and the choices the machine has for it: temperature, spin, rinses, Vario speed + … When you choose another program
  it is also chosen on the machine, because the machine then tells which options belong to it. Nothing starts.
- **Energy, time and cost** of a run. ≈ means a standard value, until the program has been measured.
- **Now** – starts when you press *Start now*.
- **Cheapest** – the cheapest start in the next 24 hours, with the price of every quarter and the learned use through the
  program. *Done by* sets a limit. *Only while someone is home and awake* follows the house schedule, so the machine does not run
  while everybody sleeps or is out. In mode *Away* there are no such hours before the arrival.
- **Pick time** – *Start at* or *Done at*. It is always the next time the clock shows it, at most 24 hours ahead.
- The bars are the price per hour for the next 24 hours: blue is when the program runs, light grey is when nobody is home and awake.

**Waiting** – when it starts and is done. *Start now*, *Change* (another program or time) and *Cancel*. The start is sent to the
machine at once, and the machine keeps the time itself: it also starts when Home Assistant is off.

**Running** – when it is done, what it does now, and *Stop program* (press twice). *Pause* is shown when the machine has it.

**Paused by the limiter** – if you have allowed it in the machine's settings (section 5.1), the card says since when and why, and that
the program goes on by itself. *Resume now* starts it again at once.

- **"Done at" depends on how long the program takes.** Power Controller uses the time it has learned. Before the first run it is
  the default from the settings (Super 60: 2 h 25 min). You can enter the time yourself: *Settings → Learned models →
  Appliance program registers*.
- **A Samsung washer** is given the time it should be done, to the minute. It decides itself when to begin.
- **The start did not work:** the card shows the reason from the machine. If the machine has not answered within 3 minutes, the
  card says so and the start is forgotten.
- To hide the controls on a card: *Show program and start controls* in the card editor (`show_controls: false`).
- Power Controller never starts, moves or stops a program by itself. It only pauses one if you have allowed it.

---

## 9. Prices

All prices are entered **excl. VAT** unless a field says otherwise.

### 9.1 Price model
*Settings → Prices → Energy price → Price Model:*

- **Norgespris** – a fixed energy price up to a monthly volume, spot price above it.
- **Spot + electricity support** – spot price; the state covers a share above a threshold
  (*strømstøtte*), up to a monthly volume.
- **Spot** – spot price only.

### 9.2 Energy price lists
Norgespris and strømstøtte values (price, volume, threshold, share, volume) are **lists with a
valid-from date**. When the authorities publish next year's values, create a new list from 1 January
in advance (*New price list*) – it takes over on its date. A 72-hour plan across New Year uses both.

### 9.3 Supplier agreements
*Settings → Prices → Supplier mark-up:* your electricity supplier's **mark-up per kWh** (*påslag*) and
**fixed monthly fee** (*fastbeløp*), also with a valid-from date. The mark-up is added to every hour in
every price model, on top of the grid cost. The monthly fee is counted in the month's cost and in the
Norgespris vs. spot comparison, but not in the hourly prices the plan uses (it does not depend on when
you use power).

### 9.4 Grid tariff and capacity step
*Settings → Prices → Grid prices:* the grid operator's price lists with a valid-from date: the price for
other hours, the energy fee (consumption tax + Enova), periods (hours, days, months) with their own
price, public holidays priced as Sunday or not, and the **capacity steps**. Enter next year's list in
advance.

**Capacity step (`select.power_controller_tariff`):** the step you aim to stay inside. If the month's
three highest hours point to a higher step (e.g. after a measurement error, or a very cold week), the
house stays inside the current step and you are asked to **accept** the higher step for the rest of
the month or **keep** the current one. Check the grid operator's app before you accept.

### 9.5 Is a higher step worth it?
Once a day from 14:00 the planner also plans with the **next** step and compares: the energy cost
(energy an EV would miss is valued at the average price), the EV kWh missing and how long rooms would
be too cold with each step. The saving per day (averaged over 7 days) times the days left is compared
with the step's extra monthly charge – which is the full difference, however late in the month.

The card on *Grid prices* shows the verdict – *Worth it*, *Better comfort, costs more*, *Not worth it*,
*Not holding anything back* or *Highest step* – with **Check now** and **Accept** (for this month
only). When it is worth it you also get a notification with an *Accept* button.

### 9.5.1 Daily peaks – correcting the top-3
*Settings → Prices → Grid prices → Daily peaks this month* lists each day's highest hour (kWh) and marks
the three days that set the capacity step. If the meter missed hours (e.g. the HAN reader was offline)
and the grid operator shows a different value, type the operator's value for that day and press **Save**.
The correction is kept – the hourly rebuild from the meter statistics does not change it – and the
measured value stays shown next to it; **Measured** goes back to it. Only finished days of the current
month can be corrected; the corrections end with the month. The top-3 average, the capacity step, a
pending higher step and the hour allowance use the corrected values at once (the plan is made again).

**Unlikely hour after a meter outage (2.27.0).** When the meter has been unavailable for 5 minutes or more
and the hour after it is above the capacity step minus buffer, the value may be the energy of several
hours. The hour is marked *unlikely – please check* – here, in a banner on the Overview and in a
notification. Look it up in the grid operator's app and choose:
- **Value is correct** – the hour counts in the daily peaks. If the top-3 average is then above the step in
  use, the usual question about a higher step follows.
- **Value is wrong** – the hour never counts. The day keeps its highest other hour; when the day is over
  you can type the right value as described above.

Until you answer, the hour does not count towards the capacity step (its energy and cost do). **Change
answer** asks again. If the hour later gets another value from the meter, you are asked again. With the grid
operator's hourly values set up, those are used and nothing is asked once they arrive.

### 9.6 Spot price forecast
Nord Pool publishes tomorrow's prices around 13:00. Hours further ahead are **forecast** locally:
the usual daily shape of recent workdays or days off, a level that starts at the latest known prices
and drifts towards the last two weeks' level, and – after two weeks of stored outdoor temperatures –
the effect of a colder or milder day. Each forecast day is compared with the real prices when they
arrive; the Price page shows the average error.

**Optional forecast sensor:** if you have a sensor with forecast prices (a list under the attribute
`forecast`, `prices` or `data`, each with a time and a value in NOK/kWh, øre/kWh or NOK/MWh excl.
VAT), choose it on the hub. Its hours are used as they are.

### 9.7 Norgespris vs. spot
The **shadow evaluation** compares, every hour, what you paid with:

- **Same usage on spot** – your measured consumption priced with spot (+ strømstøtte). This is the
  cleanest answer to "is Norgespris cheaper for me?".
- **Optimised for spot** – what a plan optimising for spot prices would have used and paid. Energy it
  has postponed (e.g. charging later) is counted as still owed.

The capacity charge is the same in all three (same step, same limiter), so only the energy price model
is compared. *Breakdown* shows each part. Choose the comparison model and an extra monthly fee for the
alternative agreement under *Energy price*. It restarts when switched on, reset, or once after an
update that changes how it is counted; earlier months are kept.

---

## 10. When is the house occupied?

### 10.1 The house schedule
*Settings → Schedules:* a week grid of 30-minute cells, painted with three pens: **Home & awake**,
**Away**, **Sleeping**. Copy a day to others with one click. Public holidays are planned like Sunday.
**Home-office days** (any day of the week, chips under the grid) turn *Away* into working from home, so
rooms set to *Home office hours* are heated.

### 10.1.1 Before an arrival (2.29.0)

After days at the out-of-town temperature the walls and floors are cold, also when the air is warm. So the rooms
reach their target some hours before the arrival. *Settings → Schedules → Before an arrival* has two points, and
Power Controller draws a straight line between them:

| Outdoor temperature | Target reached before the arrival (default) |
|---|---|
| +15 °C or above | 0 h |
| 0 °C | 3.6 h |
| −10 °C | 6 h |
| −20 °C | 8.4 h (at most 12 h) |

The average outdoor temperature of the last 24 hours before the arrival is used. After less than 24 hours away only
a part of the time applies (12 hours away = half). Mode changes to *Arriving* when the warm-up starts, and to *Home*
at the arrival. If the arrival is then removed, or moved more than a day ahead, Mode goes back to *Away* (2.30.1); an *Arriving* you
chose yourself stays. When you arrive while the house schedule says sleeping, the living rooms are kept at comfort for 3 hours.

### 10.2 Own schedules
On the same page you can draw **own schedules** (Awake · comfort / Sleep · eco) and assign them to
heaters, water heaters and switches. A device with its own schedule follows it instead of the house
schedule. A bedroom with its own schedule wakes up with its schedule. A Home Assistant *schedule*
helper also works (device setting). The schedule also goes before Occupancy: the room is lowered when its schedule says so,
even while Occupancy says *Home and awake* (2.30.1). Only a bedroom's own *Sleeping / Awake* choice goes before its schedule.

### 10.3 Mode and Occupancy
- **Mode** is the long-term picture: *Home*, *Away* (out-of-town temperatures), *Arriving* (heats up
  for the **Arrival Time**; without an Arrival Time it works as *Away*).
- **Occupancy** is the situation *now*. It decides the current hour until the next change in the house
  schedule; the schedule decides the later hours. While it says *Home and awake*, rooms that need
  comfort are never lowered, even if the house schedule says bedtime (a room with its own schedule follows that).
  *Away* after the scheduled return keeps the house warm. Modes *Away* and *Arriving* ignore it.
- **Departure / Arrival Time** – set them for a trip; clear them with the *Clear* link on *Settings →
  General* (or `power_controller.clear_time`).
- **At the Arrival Time** Mode turns *Home* and both times of the trip are cleared (2.30.3); a Departure that
  is still to come is kept. Nobody has to be home yet: for the first 3 hours the rooms are kept at comfort
  (not the bedrooms) whatever Occupancy and the house schedule say. After that the schedule decides. If you
  are more delayed than that, move the Arrival Time.
- **Both times together (2.26.0):** with Mode *Home*, a Departure and a later Arrival are a trip – the plan
  is Away between them and the house is warm again at the arrival. With Mode *Away*, an Arrival and a later
  Departure are a stay – the plan is Away again after it. Mode itself still turns Home at the arrival only.
  The order of the two fields follows *How the house is used* on the hub (section 4.1).
- Mode, Occupancy and the two times can also be changed from the **header** of the panel (2.25.0).
- With a **booking calendar** (10.5), Mode and the two times follow its stays; a change by hand lasts
  until the next arrival or departure.

### 10.4 Presence from your own automation
If you have a presence automation, let it write a word to an `input_text` (e.g. `home`, `away`,
`night`) and choose that entity on the hub. On *Settings → Presence*, list for each choice of **Mode**
and **Occupancy** the texts that mean it (e.g. `away` → Mode Away and Occupancy Away). With **Presence
input** chosen (see *Automatic change* below), Power Controller switches as soon as the text changes. Upper / lower case and spaces do
not matter. You can still change the selects by hand; the next change of the text wins.

**Automatic change (2.25.0).** At the top of *Settings → Presence*, choose where Occupancy comes from:

| Choice | What happens |
|---|---|
| **Manual** | Mode and Occupancy change only when you or an automation change the selects. |
| **Presence input** | The texts from your presence `input_text` set Mode and Occupancy, as described above (this was *Auto change*). |
| **Follow the schedule** | For a house without a presence input. At every change in the house schedule, Occupancy takes the schedule's state (Sleeping, Home and awake, Away; home office counts as Home and awake). A change by hand lasts until the next change in the schedule. Mode is not changed; use the booking calendar (10.5) or set it by hand. |

### 10.5 Booking calendar – a house used now and then (2.25.0)
For a cabin, a holiday home or a house that is rented out, choose a `calendar` entity as *Booking
calendar* on the hub. Every event is one **stay**: its start is the arrival and its end the departure.
Without a booking calendar nothing changes.

- **Before a stay:** Mode *Away*, the Arrival time is the stay's start and the Departure time its end
  (2.25.7). The house heats up so it
  is warm (comfort, by the house schedule) at the arrival, as with Mode *Arriving*.
- **During a stay:** Mode *Home*, and the Departure time is the stay's end. The house schedule decides
  comfort, eco and sleep.
- **After a stay:** Mode *Away* again, with the next stay's start as Arrival and its end as Departure.
- **Overlapping stays** count as one stay.
- **Two stays close together:** if the gap is shorter than *gap kept at eco* (12 h by default), the
  house is not set to Away in between. It is kept at eco, as *Away at work*, and is warm again for the
  next arrival.
- **All-day events** are a stay from 12:00 on the first day to 16:00 on the last day. Change the two
  times on the hub. Events with times are used as they are.
- The calendar is read every 5 minutes, **30 days ahead** (2.25.2; before: 4 days). Stays in that
  period are listed on the Overview, the house card and *Settings → Presence*, and the Arrival time is
  set as soon as the next stay is known. The plan covers **all** stays in the next 72 hours, not only
  the next one.
- **By hand:** changing Mode, Arrival or Departure (on the panel, the select or the presence input) lasts
  until the next arrival or departure, or until the current or next stay is changed in the calendar.
- **Back to the calendar (2.25.6):** after a change by hand, **Follow the calendar again** (on the
  Overview's Mode buttons, in the header's Mode menu, under *Settings → Presence → Booking calendar* and
  on the house card) ends it at once: Mode, Arrival and Departure are set from the calendar right away –
  the stay in progress, or Away until the next arrival. The service `power_controller.booking_release`
  does the same, e.g. from an automation.
- *Settings → Presence* shows the calendar, what it means now and the coming stays. The Mode menu in the
  header shows the next stay.

---

## 11. Notifications

*Settings → Notifications:* add the phones (notify services) that should get messages and mark a
receiver *Errors only* if it should not get warnings and decisions. *Send test* sends to everyone.
During the **quiet hours** (hub settings) only errors are sent. The same message is sent at most once
per hour (once a day for decisions), and each message has an *Ignore today* button.

**Acknowledge (2.27.0)** on a fault or warning means *I know*: the message is not sent again until the fault
has been gone and comes back. Press it on the phone, or under **Active now** on the same page, which lists
what is wrong right now and where you can undo it. It applies to that one fault on that device. If a dead
tank sensor goes on to hot-water safe mode, that is a new message. Decisions cannot be acknowledged; they
have their own buttons.

| Message | What to do |
|---|---|
| **Grid sensor stale – safe mode** | Check the HAN reader / grid power sensor. |
| **EV charger did not accept the command** | Check the OCPP integration and its log. |
| **EV charger did not pause – Charge Control switched off** | The car kept charging at 0 A, or the charger refused 0 A when charging had to stop (e.g. safe mode). Power Controller ended the session. Check the charger and the OCPP integration if it repeats. |
| **EV charger did not start charging** | Is the car plugged in and ready? Check the charger. |
| **Planner failed – fallback plan in use** | Look in the Home Assistant log (filter `power_controller`). |
| **Device does not follow its setpoint** | Something else controls the heater (an app, a schedule, the device itself), or it rejected the value – the message says which. |
| **Heater set back to its normal mode / fan** | The room got too cold with a manual fan or mode. Set it again if you need it quiet. |
| **Tomorrow's prices are missing** | Check the Nord Pool integration (the plan uses the forecast meanwhile). |
| **Water heater sensor not reporting / safe mode** | Check the tank sensor; the heater heats to be safe. |
| **Relay switched by something else** | Something other than Power Controller (an automation, a thermostat helper, the device) switched a device's relay back three times within an hour. Power Controller leaves the relay alone for an hour. Remove the other control, or set the device to Uncommitted. |
| **Device not reporting** | A heater, charger, switch or sensor has been unavailable for 30 min (a room thermometer: no reading for 3 h). Check the device, its integration and the network. If the control entity is dead, Power Controller cannot control the device. |
| **This hour will exceed the capacity step** | Something not controlled uses a lot of power; turn something off if you can. |
| **Higher capacity step – your approval is needed** | Check the grid operator's app; **Accept** or keep the step. |
| **Unlikely hourly value after a meter outage – please check** | Compare with the grid operator's app: *Value is correct* or *Value is wrong* (section 9.5.1). |
| **A higher capacity step would pay off** | **Accept** for this month, or ignore. |
| **Mode changed automatically** (2.29.0) | Information: Power Controller changed Mode (warm-up started, arrival reached, booking calendar, presence input). |
| **A room will not be warm in time** (2.29.0) | The heaters are not strong enough or the capacity step has no room. Allow more heating time, raise the priority or lower the target. |
| **A room does not reach its temperature** (2.29.0) | Too cold for over 90 minutes. Check the heater and open windows. |
| **Hot water below its minimum temperature** (2.29.0) | Over an hour more than 3 °C below the minimum. Much water used, limited power, or a faulty element. |
| **Water heater stops below its target** (2.30.1) | The tank was switched on but used no power for 20 minutes below the temperature wanted. Raise the tank's own thermostat, or lower the nominal or legionella temperature in the device's settings. |
| **A paused program does not go on** (2.31.0) | Power Controller paused a dishwasher, washer or dryer and cannot resume it, or the door was opened during the pause. The message says why. Resume it on the machine. |
| **Heater does not respond – no power** (2.29.0) | Told to heat for 30 minutes but its power sensor shows nothing. Check the fuse and the device's own settings. |
| **EV will not reach its target in time** | Raise the priority, move the deadline or accept less. |
| **Phase overload – power is being limited** | Too much on one phase for too long; Power Controller is reducing. If it comes often, see section 5.7. |
| **Norgespris volume runs out this month** | Information: spot price applies above the volume. |
| **Water pipe near freezing – heating cable held off** | A pipe heating cable's pipe is below its critical temperature and the cable has been off for 5 minutes: the capacity step has no room, the switching limit is used up, or the switch does not respond. Without a pipe thermometer (2.30.1): the cable is off and has fallen well behind its hours per day for an hour. Power Controller does not go over the capacity step for it. Check the cable, or switch it on by hand. |

**Back to normal.** When safe mode, water-heater safe mode, a water-heater sensor, a dead device, the
planner fallback or a phase overload is over, a *back to normal* message follows. It goes to the same
phones and replaces the alarm there. It is not sent if you pressed *Ignore today* on the alarm, and a
warning that clears during the quiet hours gives no message.

---

## 12. Automations and services

**Who sent the command? (2.29.0)** The logbook of a controlled entity has a line for every command, e.g. *Power
Controller set 21 °C – heating for the arrival*. A device that reports back within about 5 seconds also shows the change
as triggered by Power Controller. In the logbook of the whole house a command can therefore be listed twice.


| Service | What it does |
|---|---|
| `power_controller.recalculate_plan` | plan again now |
| `power_controller.set_priorities` | set the priority order (list of device ids; plan, distribution or both) |
| `power_controller.capacity_step` | `accept` or `keep` a pending higher step |
| `power_controller.clear_time` | clear the arrival and/or departure time (`which`: arrival, departure, both) |
| `power_controller.booking_release` | end a manual change: Mode, Arrival and Departure follow the booking calendar again at once (2.25.6) |
| `power_controller.set_home_office` | mark days as home-office days, or cancel them |
| `power_controller.reset_shadow_evaluation` | restart this month's Norgespris vs. spot comparison |
| `power_controller.thermal_model` | reset, set, freeze or unfreeze a zone's thermal model |
| `power_controller.hotwater_model` | the same for a water heater's model |
| `power_controller.appliance_program` | set a program's energy / duration, give it your own name, delete it or reset the register |
| `power_controller.appliance_start` | start a dishwasher, washer or dryer: a saved `button`, or `program` with `when` (`now`, `cheapest`, `start_at`, `finish_at`), `time`, `done_by`, `awake_only` and `options` |
| `power_controller.appliance_command` | `stop` (also cancels a waiting start), `pause` or `resume` the machine |
| `power_controller.appliance_button` | `save` or `delete` a start button on the machine's card |
| `power_controller.test_notification` | send a test message to all receivers |
| `power_controller.ev_manual` | an **uncommitted** EV charger: `start`, `stop`, `pause`, `resume` or `set_current` (`current_a`) |

**Examples:**

```yaml
# Away for the weekend, home Sunday 18:00
- action: select.select_option
  target: {entity_id: select.power_controller_mode}
  data: {option: Away}
- action: datetime.set_value
  target: {entity_id: datetime.power_controller_arrival_time}
  data: {datetime: "2026-12-06 18:00:00"}

# The house goes to sleep
- action: select.select_option
  target: {entity_id: select.power_controller_occupancy}
  data: {option: Sleeping}

# Back home: clear the trip
- action: power_controller.clear_time
  data: {which: both}

# The dishwasher: done at 06:00, e.g. from a button in the kitchen
- action: power_controller.appliance_start
  data: {device_id: Dishwasher, program: Super 60, when: finish_at, time: "06:00"}
```

---

## 13. Entity reference

**Hub (device "Power Controller")**

| Entity | Meaning |
|---|---|
| `sensor.power_controller_status` | status text (Nynorsk) for the family dashboard |
| `sensor.power_controller_energy_price` | all-in price now (attributes: the 72 h series) |
| `sensor.power_controller_grid_power`, `…_current_l1/l2/l3` | live grid power and phase currents |
| `sensor.power_controller_limit_now`, `…_hour_allowance`, `…_energy_this_hour`, `…_energy_projected_this_hour` | this hour's limit and energy |
| `sensor.power_controller_monthly_max`, `…_capacity_charge_this_month` | top-3 average and the capacity charge |
| `sensor.power_controller_monthly_energy_consumption`, `…_monthly_energy_cost` | the month so far (cost incl. the supplier's monthly fee) |
| `sensor.power_controller_norgespris_remaining`, `…_norgespris_benefit_this_month` | Norgespris volume and the comparison |
| `sensor.power_controller_total_plan`, `…_occupancy`, `…_grid_tariff` | plan, occupancy now, tariff period |
| `binary_sensor.power_controller_warning` | overload / safe mode |
| `select.power_controller_mode`, `…_occupancy`, `…_tariff`, `…_priority_profile`, `…_price_model`, `…_shadow_comparison_model` | the selects |
| `datetime.power_controller_departure_time`, `…_arrival_time` | trip times |
| `switch.power_controller_home_office_today` / `…_tomorrow` | home office |
| `number.power_controller_…` | settings shown on *Settings* (limits, command patience, baseload, VAT, heater mode & fan, …) |

**Per device** (`<device>` = the device's name in lower case with underscores)

| Entity | Meaning |
|---|---|
| `sensor.pc_<device>_plan` | the plan and everything the card shows (attributes) |
| `sensor.pc_<device>_power`, `…_current`, `…_dist_status` | power, current and distribution status |
| `switch.pc_<device>_committed`, `…_priority_now` | committed, priority now |
| `number.pc_<device>_temp_offset` | heaters: warmer / colder |
| `select.pc_<device>_bedroom_state` | bedrooms: Follow the house / Sleeping / Awake |
| `number.pc_<device>_target_soc`, `…_min_soc`, `switch.pc_<device>_deadline_enabled`, `…_min_soc_enabled`, `datetime.pc_<device>_finish_by` | EV charger |
| `number.pc_<device>_runtime_hours` | switches |

The large attributes (plan, prices, occupancy, status) are live data and are not kept in the recorder database (2.25.0); only the states have history. After updating from an older version, the rows already stored disappear with the recorder's normal purge, or at once with `recorder.purge` and `repack: true`.

---

## 14. Troubleshooting and FAQ

**The panel or a card looks old after an update.** Refresh the browser with Ctrl/Cmd + Shift + R. The
panel footer must show the new version.

**"Device does not follow its setpoint" keeps coming.** Something else sets the heater: its own app,
an automation, or its own schedule. Turn that off while the heater is committed. If the message says
the device *rejected* the value, check the heater's allowed range and step.

**A heater runs at full power in nearly every hour of the plan.** Look at the zone on *Settings →
Learned models*. *Unreliable*, or a heat capacity / time constant far above the start value, means the
model could not learn the room – usually a floor sensor used as room sensor, or a heater whose power is
unknown. Fix that, then *Reset*.

**The room was cold this morning.** Check *Settings → Learned models*: the room's warm-up margin grows
by itself after a cold start. Check that the house schedule's wake-up time is right, and that the
heater was not in a quiet fan or another mode (the card shows "Manual: …").

**The EV does not start charging.** Check that the car is plugged in, that *Charge Control* and the
transaction id sensor work in the OCPP integration, and the EV card's warnings. Power Controller waits
for the transaction id before it sends a current.

**The car charges at a lower current than set.** The car's own current limit, or the charger's own
*Maximum Current*, can limit it.

**The main breaker trips although Power Controller is running.** Check that the *Internal Grid Limiter* is the
rating of your main fuse, and that the overload times fit its type (section 5.7) – the default values are too
long for many breakers. Loads that Power Controller does not control can also overload the phase by themselves.

**The month's energy or top-3 looks wrong after a restart.** It is rebuilt from the grid meter's
statistics a few minutes after every hour; check that the *Grid Energy Import Meter* is set on the hub.
After a meter outage the energy of the missing hours arrives in the first hour after it; Power Controller
spreads it evenly over the outage (up to 12 hours), so it does not become a false peak. If a day's peak
still differs from the grid operator's, correct it (section 9.5.1) – or, if your grid operator has a Home
Assistant integration that imports its hourly values (e.g. Elvia), set it as *Grid operator's hourly values*
on the hub and the operator's values are used automatically.

**A higher step is "pending" but I did not use that much.** A measurement error can fake a peak. Check
the grid operator's app and choose *Keep* – the house stays in the current step.

**Norgespris vs. spot shows "starting".** It is on and counts from the current hour; the first result
comes when that hour ends.

**What does Power Controller send to my devices?** Heaters: the setpoint, and – if set on the device –
the mode and fan while committed. Water heaters and switches: on / off or setpoint. EV chargers:
Charge Control on / off and a charging profile (current) on the running session. Dishwasher, washer and dryer: only what
you start, change or stop on the card or in your own automations, and pause / resume if you have allowed it. Other appliances: nothing.

**Where are the logs?** *Settings → System → Logs*, filter `power_controller`. Include them when you
report a problem.

---

## 15. Glossary

| Term | Meaning |
|---|---|
| **Kapasitetsledd** (capacity charge) | the monthly grid charge set by the average of the three highest hours on three different days |
| **Energiledd** (grid energy charge) | the grid's price per kWh, by time of day / season |
| **Forbruksavgift / Enova** | consumption tax and Enova fee per kWh |
| **Norgespris** | the state's fixed energy price up to a monthly volume |
| **Strømstøtte** | the state's support on spot prices above a threshold |
| **Påslag / fastbeløp** | the supplier's mark-up per kWh / fixed monthly fee |
| **IT grid** | the Norwegian 230 V system where each device sits between two phases |
| **Committed** | controlled by Power Controller |
| **Hour allowance** | kWh the current clock hour may use without raising the capacity charge |
| **Overload reserve** | how much more overload a phase can take before Power Controller turns devices down: 100 % = full, 0 % = used up (section 5.7) |
| **OCPP / TxProfile** | the EV charger protocol / a charging profile valid for the running session only |
| **Shadow evaluation** | the Norgespris vs. spot comparison, calculated next to the real control |
| **Reference run** | the benchmark's plan of the same house without prices and without the capacity step |
