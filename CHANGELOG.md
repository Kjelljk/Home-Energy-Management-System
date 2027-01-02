# Changelog

## 2.31.0

### New: start the dishwasher and the washer from the card
- **Works with** dishwashers, washers and dryers in Home Assistant's own *Home Connect* integration, and Samsung washers and dryers in
  *LocalThings*. Other machines are followed as before.
- **Choose only the device.** Power Controller finds the entities, also when they have been renamed. The fields for single
  entities have moved to a closed section for machines it does not know.
- **The card** has program, options, energy, time and cost, and starts the machine *now*, in the *cheapest* hours or at a *picked
  time* (start at / done at). *Cheapest* can keep to the hours when someone is home and awake. A waiting start can be changed, started
  at once or cancelled, and a running program can be stopped (and paused, if the machine has that).
- **Start buttons:** one tap starts a saved choice. A dishwasher with Super 60 gets *Super 60 · done 06:00*. You can add
  your own and remove them.
- **The card says what is missing** (remote start, Smart Control, an open door) and shows the machine's own reason when a start is refused.
- **Actions for automations:** `appliance_start`, `appliance_command` and `appliance_button`.
- Power Controller never starts a machine by itself.

### New: the limiters can pause a program
- **Off until you turn it on:** *May be paused by the limiter* in the machine's settings.
- **In the order of the distribution priority.** The lowest priority is paused first and the highest last, for the main fuse
  and for the hour's energy. Programs go on by themselves when there is room, highest priority first.
- **Your own choice wins:** a program you resume is not paused again, and one you pause is not resumed for you.
- It is only paused when it can be resumed (remote start / Smart Control on). A notification tells you if it cannot go on.
- **Needs a pause button in Home Assistant.** Samsung machines in LocalThings have one. Home Connect has it only for machines that offer
  it; the card's details say so if you have allowed it and it is missing.
- Works without a power sensor, but is more exact with one.

### Changed
- **From Home Connect Alt to Home Connect:** choose the new device in the machine's settings. Learned programs and your own
  program names come along.
- **The time of each program is learned without a power sensor** for the machines above, and a Samsung machine's own counter gives
  the energy.
- A pause, or a short loss of contact with the machine, no longer splits a run in two, and a pause is not learned as part of
  the program's time. The time left stands still while it is paused.
- Programs have readable names from the integration, e.g. *Super 60 ºC*.
- **Setting only the time of a new program** on the panel no longer gives it an energy of 0 kWh.
- A machine whose device has no entities in use any more says so on its card.
- **The status text** blamed the capacity step also when it was the main fuse that was overloaded. It now says which one it is.
- **Distribution decisions** on the *Distribution* page no longer overlap: the table gets more room, and a narrow screen shows the reason on its own line.

## 2.30.3

### Fixed
- **The house went back to out-of-town temperatures at the arrival time.** Mode turned *Home*, but the Departure Time of the same trip
  was left behind, and the plan read it as "left, and not coming back". A departure that has passed is now cleared when Mode turns
  Home – at the arrival time, by hand or from the presence input. A later departure is kept.
- **The plan made one minute before the arrival** no longer lowers the rooms when the house schedule says *Away* or *Sleeping*: the
  3 hours of comfort after an arrival now count in that plan too.
- **Running devices were switched off before the acceptance time was over.** An on/off device went off within 10 seconds of an
  overload, and even at 24.6 A on a 25 A fuse, because Power Controller kept 1 A free for running devices too. Now they keep running
  through the acceptance time and go off in the ramp-down, lowest distribution priority first. The 1 A is only kept free before
  something starts. An EV charger also keeps its current through the acceptance time; otherwise it still stays 1 A below the fuse size.
- Not changed: an overload above the *immediate limit*, and one that Power Controller's own devices make, is corrected at once.
- **Status on the Overview:** the icon and the text are on the same line again.
- **Regulator box on the heater card:** *Setpoint sent to device* was the value the regulator had just calculated, not the one the device had.
  The box now shows *Calculated setpoint* and *Setpoint on the device* (with the time it was sent), and says why a new value waits:
  the time between two commands, a change that is too small, an open window or limited power.

### Changed
- **Press a value to see its history:** the temperatures, power, status, settings and details on the object card, the values on the house
  card, and more values on the panel (rooms, hot water, Norgespris, Distribution) open Home Assistant's own window for the entity.
- **Overload settings explained:** the manual (section 5.7) now tells how to set them up step by step, with values for each type of
  main fuse or breaker, what every field does and an example. The fields on the hub have clearer names and a help text each.
- **Check your values:** the default times are longer than many breakers allow for large overloads. The defaults are not changed, so
  enter the values for your own breaker.
- **Distribution page:** the phases say in words what is happening, and *budget %* is now called *overload reserve*.
- The manual says where the main fuse is set (*Internal Grid Limiter*, 63 A until you change it).

## 2.30.2

### Changed
- **Heating cable: only planned switchings count** against *most switchings per hour / per day*. When the grid limiter (capacity
  step or fuse) switches a cable off, and on again when there is room, that is no longer counted. The limiter is never stopped by the
  switching limit either: before, a cable that had used up its switchings stayed on although there was no room for it.
- **The heating period goes on after a cut:** the cable comes back and finishes its period, also when the planned quarter is over. With
  a pipe thermometer it heats on to the *switch off above* temperature.
- **A cut lasts at least 10 minutes,** so that a load right at the limit does not switch the relay on and off every minute. A
  pipe measured below its critical temperature does not wait.
- The card shows the planned switchings, the limiter's switchings (not counted), and *Paused by the limiter* with the earliest time
  the cable comes on again.
- The count starts from zero once after the update, because the old count held both kinds.

## 2.30.1

### Fixed
- **Heating cable without a pipe thermometer:** every new plan, one minute before each hour, gave the cable a one-minute pulse.
  With a low switching limit the pulses used up the day's switchings, and the cable was then held off, also in frost. The pulse
  is gone. Power Controller now keeps an account of the heat the cable is owed: the plan says *when* it heats, the account says
  *how long*. Heat that was held back is given later, in fewer and longer periods.
- **The switching limit of a cable is kept:** it is only switched on when there is a switching left to switch it off again, and the
  count survives a restart. The only exceptions are the old safety rules: an overload, and a pipe measured below its critical temperature.
- **Message for a cable without a thermometer:** when it is held off and falls well behind for an hour, you get *Water
  pipe near freezing*, with the reason.
- **Arriving without an arrival time** no longer heats the rooms to comfort while Occupancy says *Home and awake*. The rooms follow the
  plan, as in *Away*.
- **Mode no longer changes to Arriving too early.** Cheap heat stored days before the arrival was taken for the warm-up. When Power
  Controller itself changed to Arriving and the arrival is removed or moved more than a day ahead, Mode goes back to *Away*. An
  Arriving you chose yourself stays.
- **A room with its own schedule** (or a schedule helper) follows it, also when Occupancy says *Home and awake*. Only the
  bedroom's own *Sleeping / Awake* choice goes first.
- **New room models:** until 30 samples the plan moves gradually from the start values to the learned ones, and impossible values
  are left out from the first sample.
- **One room, one model:** a floor heater with a floor sensor in the same zone as a heat pump or panel heater turned the whole room into
  a floor. The heat pump got the floor's 26 °C as its setpoint, and its heat was divided wrongly. The room now has one temperature,
  one heat loss and one heat storage, learned from the heat of **all** its heaters. The floor sensor only controls the floor heater. Its
  heat counts in the room, and the other heaters give the rest. The power it takes to hold the floor is learned, including the heat
  lost downwards. The model of such a room starts again once after the update. A zone with
  only floor heating (a bathroom) works as before.
- Heaters with different comfort temperatures in the same room each keep their own setpoint.
- *Heater does not respond* no longer looks at the air temperature for a floor thermostat that regulates on its floor sensor.

### New
- **Help text under each field** when you set up a heater: which sensor to choose, room air or floor. The floor heating choice now stands
  right after the temperature sensor. The manual has a table for each kind of heater.
- **Message: Water heater stops below its target.** When a tank is switched on but uses no power for 20 minutes below the temperature
  Power Controller wants, its own thermostat probably stops it. The plan then books power that is never used, and the
  legionella temperature may never be reached.

## 2.30.0

- **COP table for heat pumps:** enter the COP at −15, −7, +2, +7 and +12 °C outside from the data sheet (EN 14825) on the
  heating device. The heat a room gets is then power × COP at the outdoor temperature, both in the plan and in the learned
  room model, so the plan books more energy in the cold. All fields are optional; without values nothing changes. When the
  table is entered or changed, what the room has already learned is converted.
- **Legionella shield:** the water heater card always shows a green or a red shield. Green through day 7, the day a new cycle
  runs; red after 8 days without the criteria being met. The tooltip says how long ago they were last met. Normal operation that
  meets them resets the count, and a tank that stays hot counts from when it cools. With the red shield the status text also
  asks you to wait with using hot water while *Home* or *Arriving*; while *Away* only the card shows it. A new tank gets a day
  for its first cycle.

### Fixed
- **Home Assistant Activity:** the line Power Controller writes for each command now has its cause and icon, instead of *No
  cause was recorded for this activity*.
- A legionella cycle that is due can no longer be put off again and again for a cheaper hour: it starts within a day, and at once
  when you come home after a long absence.
- Without an outdoor sensor the room models learn with the weather entity's temperature, not a fixed 5 °C.

## 2.29.3

- New priority profile **Hot Water**, e.g. for a house full of guests: while you are home the tank is kept within 5 °C of its
  nominal temperature, also in expensive hours (normally it may cool to its minimum), and hot water weighs 10× more
  than usual when capacity is short. It costs more than *Normal*. Without a tank temperature sensor only the weight applies.
  Houses without a controlled water heater can turn it off under *Settings → General → Appearance → Priority choices*.

### Fixed
- **Pipe heater:** when the outdoor temperature sensor was not ready while the plan was made, typically right after a restart,
  the plan silently used **5 °C** for the current hour, so the frost protection was off until the next plan, up to an hour
  later. Now the weather entity is used instead, then the forecast, then the last known temperature, and a new plan is
  made as soon as the sensor or the weather entity is back. Heating plans had the same fault.
- Without its own sensor, the pipe heater uses the **colder** of the weather entity and the outdoor sensor, read live. The
  card shows which one is used, and the effect of the wind. With no temperature at all it heats as in light frost (−5 °C).
- Without an hourly forecast from the weather entity, the current temperature is used for the coming hours.
- A mild hour followed by cold ones no longer collects a whole day's pipe heating in one long block.

## 2.29.2

- **Priority on the Overview** is one low row of buttons. Mode and Occupancy use the full width again.
- **Choose which priority profiles can be used:** *Settings → General → Appearance → Priority choices*. For example, turn
  off *EV Boost* in a house without an EV charger. It then disappears from the panel and from the Home Assistant select.
  Turning off the profile in use changes it to *Normal*, which is always available.

## 2.29.1

- **Priority has its own place:** below Mode and Occupancy, in the header and as buttons on the Overview, no longer
  inside the status tile. *Settings → General → Appearance* has a switch for each. Until you choose, it is shown where
  Mode is.
- **Object card:** measured temperature, target and setpoint are shown separately, each with its own label. *Target* is
  what the room should have now; *Setpoint* is what the device is set to. A tank shows its nominal temperature as target.
- **Object card:** the text in the header is no longer cut off next to the *Committed* badge.

## 2.29.0

### Before an arrival
- **Extra heating time:** the rooms reach their target some hours *before* the arrival, so walls and floors get
  warm too. A straight line over the outdoor temperature: +15 °C → 0 h, −10 °C → 6 h, colder up to 12 h. Set
  both points under *Settings → Schedules → Before an arrival*. After less than 24 hours away a part of it applies.
- Mode changes to *Arriving* when the plan starts the warm-up. Heat stored in a cheap hour days before no longer counts.
- An arrival while the house schedule says sleeping: living rooms are at comfort for the first 3 hours.
- *Mode changed automatically*: a notification for every change that Power Controller makes itself. A change
  during the quiet hours is sent when they end.

### Hot water
- Each water heater has its own **legionella temperature** and **hold time** (default 70 °C, 2 hours, as before).
  A tank that gets there in normal use needs no separate cycle. The cycle is now long enough to heat the tank up as well.

### Rooms with a fireplace
- New setting per thermal zone, *Other heat source*: learn only when the house is empty (a cabin), or pause the
  learning while heat is detected that the heaters did not give (a lived-in house).

### Overview
- A tile with the status text, and the priority profile next to it.

### Notifications
- A room that will not be warm in time, a room or tank that does not reach its temperature, and a heater that is
  told to heat but draws no power.

### Logbook
- Commands are signed *Power Controller*, with what was sent and why, on the controlled entity.

### EV
- Switching the deadline on sets *Ready by* to 08:00 the next day when the time is missing or over. An old time is
  also replaced when the car is plugged in.
- The date and time dialog on the card is no longer closed by an update of the card (Android).

### Fixed
- Adding a **pipe heater** failed with *Unknown error occurred*. The *general* and *period* pages of the grid tariff
  editor failed the same way.

## 2.28.0

New optional fields on the EV charger for what the car itself tells. Power Controller only reads them. Left
empty, everything works as before.

### Location
- Charging and preheating are only planned and given power while the car is home. When the location is
  unavailable, the plug decides as before. *Priority now* does not charge while the car is away; a charger set to
  *Uncommitted* can still be started by hand (a guest's car).

### The car's own charge timer
- With the timer on, the plan and the live control only charge between its start and stop time (also across
  midnight). When the target cannot be reached within it, the *EV will not reach its target in time*
  notification says so. Preheating is not limited by the timer.

### Preheating
- **Calendar:** an event starts when the car must be warm. The 30 minutes before it are planned as a fixed load,
  on top of the charge, and the rest of the house is planned around it.
- **Running now:** climate on together with the request type `timer` or `now_from_remote`, car home and plugged
  in. The charger then offers power, also when the car is full or the charge plan has a pause. It goes before
  heaters and hot water, but never above the hour allowance, main fuse or phases.
- A full car keeps its charging session paused (0 A) while a preheating is planned in the next 72 hours.
  Without one, a new session is started when the preheating starts.
- The expected power follows the outdoor temperature (settings *EV Preheat Power Mild* and *Cold*) and is
  corrected by what the charger's power sensor measures.

### Outdoor temperature from the car
- Used for the charging loss and the preheating power: the car's reading now, fading into the forecast over
  6 hours. Readings older than 3 hours are not used.

## 2.27.0

### Unlikely hourly value after a meter outage
- When the kWh meter has been unavailable and comes back with an hour above the capacity step minus buffer,
  the hour is marked *unlikely – please check*. You are asked to check it: a notification with *Value is
  correct* / *Value is wrong*, a banner on the Overview, and the *Daily peaks this month* card.
- Until you answer, the hour stays out of the daily peaks, so it cannot lead to a proposal for a higher
  capacity step. Its energy and cost count as before. Confirmed: the hour counts, and a higher step is
  proposed only if the top-3 average is then above the step in use. Wrong: it never counts. The answer can be
  changed for the rest of the month.
- An outage is 5 minutes or more without a value, also within an hour and while Home Assistant was off. The
  grid operator's own hourly values are never questioned.

### Acknowledge messages
- Faults and warnings have an **Acknowledge** button, on the phone and under *Settings → Notifications →
  Active now*. An acknowledged message is not sent again until the fault has been gone and comes back; it also
  survives a restart. Decisions keep their own buttons (*Accept*, *Keep*, *Value is correct* …).
- When a dead tank sensor led to hot-water safe mode, a *Water heater sensor back* message was sent although
  the sensor was still dead. Fixed.

### Legionella symbol
- The water heater's card shows a green shield when the tank has been at 70 °C for two hours within the last
  7 days (the normal time between two cycles), by a planned cycle or by normal operation. The tooltip has the
  time.

## 2.26.0

### Uncontrolled loads count in the live distribution
- What the rest of the house draws right now (devices that are not controlled, and the baseload) now comes
  out of the hour budget before the controlled devices get their share. With a washing machine and a
  dishwasher running, the controlled heaters with the lowest distribution priority wait (eco setpoint /
  switch off) instead of running on top of them. Before, only the phase limits took these loads into
  account, so the warning was sent but a heater that already had power kept it.
- The load is averaged over up to 5 minutes, so a short peak does not switch heaters. The EV is as before: its
  current already followed the measured house load.
- *Distribution* page: the Distribution box shows these *other loads*. The decision log has them as `unc_kw`.

### EV without a deadline: waits for the second cheap night
- A charge that needs more than one cheap night no longer goes on through the dear daytime hours. Waiting
  is free for 24 hours as before; from 24 to 48 hours only a fifth of *EV Delay Penalty* counts, and after
  48 hours all of it. Before, the full penalty from 24 hours made the next night look dearer than the day.

### Forecast of the plan made just before the hour
- A running or waiting appliance, and the learned hot-water use, came one hour late in the plan made at
  hh:59 – a running washing machine was missing in the hour that started. Fixed.
- The plan made at 23:59 no longer counts the ending day's runtime / hot-water energy as already done for the
  new day.

### Primary residence or cabin / part-time house
- New hub setting *How the house is used*. **Primary residence:** Departure is shown before Arrival.
  **Cabin / part-time house:** Arrival before Departure – in the header's Mode menu, on the Overview, under
  *Settings → General* and on the house card. Not chosen yet: a house with a booking calendar counts as
  part-time, others as primary.
- The plan uses both times: a trip (Mode Home, Departure, a later Arrival) is Away only until the arrival,
  so the house is warm again; a stay (Mode Away, Arrival, a later Departure) is Away again after it.
- Cabin / part-time house: an EV without a *Ready by* time is charged by the departure.

### Heating
- A learned thermal model whose response to heat is more than 8 times away from the start value is not used
  any more (*Unreliable*, the plan uses the start values). It happened with floor sensors that report whole
  degrees: the plan booked full power all day and still expected the floor to cool.
- When full power is planned for a comfort period within 3 hours but the target will not be reached, the
  setpoint is the comfort temperature. Before it was the predicted temperature, which could be below the
  room's, and the heater did not start.

## 2.25.7

### Booking calendar: departure of the next stay
- Between stays, the Departure time is now set from the next stay too (its end), not only the Arrival
  time. While Mode is *Away* the departure is not used; at the arrival Mode turns *Home* and the
  departure is already right.
- Moving only the end of the next stay in the calendar now updates the Departure time as well.
- After updating, the first calendar read sets Mode, Arrival and Departure from the calendar once (also if
  they were changed by hand).

## 2.25.6

### Booking calendar: follow the calendar again
- After Mode, Arrival or Departure was changed by hand, **Follow the calendar again** hands them back to
  the booking calendar at once (before, only the next arrival or departure did). The button is shown
  while a change by hand is in effect: on the Overview's Mode buttons, in the header's Mode menu, under
  *Settings → Presence → Booking calendar* and on the house card.
- New service `power_controller.booking_release` does the same (e.g. from an automation).

### Overview tiles
- The coloured bars in the tiles are at the same height across a row (they followed the length of each
  tile's text).

### Larger small text
- The smallest text on the panel, the object card and the house card (tile labels and subtitles, hints,
  chips, chart axes, legends, table headings …) is 1 px larger; the normal text is unchanged.

## 2.25.5

### Panel: Mode and Occupancy buttons
- The Mode / Occupancy buttons on the Overview are now under the tiles, above *Arrivals, stays &
  departures*.
- With the buttons on, the header menu for the same control is hidden on **every** page (it was only
  hidden on the Overview).

## 2.25.4

### Panel: choose where Mode and Occupancy are shown
- *Settings → General → Appearance* has two new rows, each with a separate switch for Mode and for
  Occupancy:
  - **Menus in the header** – show or hide the Mode and the Occupancy menu at the top of every page.
    E.g. a cabin: only Mode, and the schedule decides Occupancy without anyone seeing it.
  - **Buttons on the Overview** – Mode (with the Arrival and Departure times) and / or Occupancy as
    large buttons on the Overview. There they replace the header menu.
- These choices are saved in Home Assistant and apply to every user and browser (style and light / dark
  are still per browser).

### House card
- The *Away* mode button had no icon (the icon name did not exist); it is now a locked house.

## 2.25.3

### House card
- **What is going on now** at the top: the same text as the *Power Controller Status* sensor (charging,
  appliances, limiting, safe mode …), hidden when there is nothing to tell.
- No heading by default (the *House* title is gone); set `title` for one.
- New icons: *Away* (mode) is a locked house instead of a plane – it fits a cabin too – and *Away*
  (occupancy) a house with an arrow out instead of a briefcase.
- *Arrival* and *Departure* are now in the bookings section, Arrival first, each with the time left.
- **Visual editor**: every option can be set in the dashboard editor (title, what is going on now,
  Mode and Occupancy, bookings, Arrival and Departure, plan). New option `show_info`.

## 2.25.2

### Booking calendar: 30 days ahead
- The booking calendar is read 30 days ahead (was 4), so the coming stays show up on the Overview, the
  house card and *Settings → Presence* well in advance, and the Arrival time is set as soon as the next
  stay is known. The plan still uses the stays in its 72 hours.

## 2.25.1

### New house card
- **`custom:power-controller-house-card`** for everyday dashboards, for every user (not only admins):
  - *Mode* buttons (Home / Away / Arriving), the Departure and Arrival times, each with *Clear*.
  - *Occupancy* buttons (Home and awake / Sleeping / Away), with what is in effect now and what the
    schedule says.
  - *Bookings*: the coming stays from the booking calendar (now / next / later, gaps kept at eco, empty
    periods). Without a calendar it shows the Departure / Arrival times.
  - *Plan*: the next 24 h on a high level – planned kWh and the estimated cost, kWh per category
    (heating, hot water, EV charging, …), what starts next, occupancy per hour, and energy that cannot
    be planned in time.
- Options `title`, `show_modes`, `show_times`, `show_bookings`, `show_plan`.

### Panel header and phone menus
- On a phone the Occupancy and Mode menus in the header open right under the header (they opened far
  down the page).
- The *Price model* and *Plan* pills are gone from the status line; when and how the plan was made is
  now on the date line at the top. The price model is still shown on the Price page.

### Object card: EV settings always shown
- The car's current limit, the target SoC, *Ready by* and the deadline / minimum SoC chips are no longer
  inside *Details*; *Details* keeps the session information and the sensors.

### Doors and windows: one searchable list
- *Settings → Learned models → Doors and windows* is now one list of every door / window sensor with its
  name, area, entity id and open / closed state, with search and *In use* / *Not used* filters. For each
  sensor choose *Not used*, *Outdoor window / door of* a zone, or *Door between two zones* (then the two
  zones). The free-text sensor field is gone.
- Outdoor openings chosen here are saved in the zone's own settings (the same as the zone form).
  *Eco hold when open* is a tick on each outdoor sensor's row.

### Overview: arrivals, stays & departures; compact tiles
- A new section under the tiles lists the coming stays from the booking calendar (arrival and departure
  with the time left, the stay in progress, gaps kept at eco, empty periods). Without a calendar it shows
  the Departure / Arrival times when set, and is hidden when nothing is planned.
- The KPI tiles are smaller (narrower, smaller numbers, less padding) and fit in one row on a wide screen.

## 2.25.0

### Panel: new look and a left menu
- The pages are in a **menu on the left** (icons and names). Settings opens its sections (General,
  Schedules, Presence, …) right under it in the menu. *Collapse* at the bottom shrinks the menu to icons;
  the choice is kept in the browser. With the menu collapsed, the Settings sections are shown on the page.
- **On a phone** the menu is a bar at the bottom: Overview, Price, Plan, Devices and *More* (Distribution,
  Reports, Settings).
- Each page has a header with the date, the page title and a one-line summary. The status line under it
  keeps start-up, *SAFE MODE*, *Step approval needed*, *Step accepted*, the price model and when and how
  the plan was made.
- **Occupancy and Mode can be changed from the header**: each opens a small menu with the choices and
  their explanation. Occupancy shows what the schedule says and what is in effect now, and that it is
  ignored while Mode is Away. Mode has the Departure and Arrival time (with *Clear*).
- KPI tiles are one panel split by thin lines, with large light numbers; all the text of the tiles is
  kept. Cards, legends, section headings and buttons are calmer and more spacious.
- Chart colours are clearer and have their own light and dark set (devices, phases, measured, forecast,
  categories, live flow).

### Appearance: Nordic or your Home Assistant theme
- *Settings → General → Appearance* (kept per browser):
  - **Style** – *Nordic*: Power Controller's own calm light and dark style with the Inter font
    (bundled, works offline). *Home Assistant theme*: colours, cards and font from your theme, as before.
  - **Light or dark** (Nordic) – *Auto* follows Home Assistant's dark mode, or always *Light* / *Dark*.
    With the Home Assistant theme it follows the theme.
- The device cards on the Devices page follow the chosen style.

### Booking calendar – a house used now and then
- New optional hub field **Booking calendar** (a `calendar` entity). Each event is a stay: the house is
  Away before it and heats up to be warm at its start, is Home during it, and goes back to Away at its
  end. Without a calendar nothing changes.
- The plan sees **all** stays in the next 72 hours. Overlapping stays count as one. A gap shorter than
  *gap kept at eco* (12 h) keeps the house at eco instead of Away, warm again for the next arrival.
- An all-day event is a stay from 12:00 on the first day to 16:00 on the last day (both can be set).
- Changing Mode, Arrival or Departure by hand lasts until the next arrival or departure.
- *Settings → Presence* shows the calendar and the coming stays; the Mode menu shows the next stay.

### Grid system: single-phase 230 V IT
- New hub setting **Grid system**: *230 V IT, three-phase* (default, unchanged) or *230 V IT,
  single-phase* (one conductor pair L1-L2).
- Single-phase: only the L1 current sensor is needed (L2 optional; both conductors carry the same
  current), every device is on L1-L2, the device form only offers L1-L2, and the panel shows L1 and L2
  only (phase bars, live flow, overload acceptance, phase history).
- The L2 and L3 current sensors are now optional fields; a three-phase grid still requires them (the form
  says so).

### Presence: follow the schedule without a presence input
- *Settings → Presence* has a three-way choice for automatic change: **Manual**, **Presence input** (what
  *Auto change* was – an existing setting is kept) or **Follow the schedule**. With *Follow the schedule*
  the Occupancy select takes the house schedule's state at every scheduled change, so a house with no
  presence input still sleeps and wakes up by the schedule. A change by hand lasts until the next
  scheduled change. Mode is not touched.

### New device type: pipe heating
- A frost-protection heating cable on water pipes, on a switch. It is a fixed load in the plan, not
  moved by price.
- **With a pipe thermometer:** a thermostat (on below 2 °C, off above 5 °C).
- **Without one:** hours per day from the outdoor temperature and wind, using a table you can edit
  (default 0 °C → 2 h, −5 °C → 6 h, −10 °C → 12 h, −15 °C → 24 h). The hours run as 15-minute blocks
  spread evenly over the day, each on the cheapest quarter in its part of the day.
- **Switching limits:** most switchings per hour and per day. Blocks get longer when the limit needs it.
  A pipe below its critical temperature may always be switched on.
- The capacity step is never exceeded for the cable. A pipe below its critical temperature with the
  cable off for 5 minutes gives the notification *Water pipe near freezing – heating cable held off*.
- Its own card text, a *Frost protection* group on the Devices page, and a *Frost protection* category
  in Reports. Wind is now read from the weather forecast.

### Smaller database: plan and price attributes are no longer recorded
- The plan sensor of each device (`sensor.pc_<device>_plan`) carried the whole card data – 72-hour arrays
  and more – as attributes. They change every cycle, and Home Assistant's recorder stored a new copy
  each time, so the database grew by a lot per device. The attributes are now left out of the recorder;
  the state (planned kW now) is still recorded, and cards, the panel and templates read the attributes
  as before. The same applies to *Total Plan*, *Energy Price*, *Grid Tariff*, *Norgespris Benefit This
  Month*, *Occupancy* and *Status*.
- Rows already stored are removed by the recorder's normal purge (`purge_keep_days`, 10 days by
  default). To get the disk space back at once, run `recorder.purge` with `repack: true`.

### Bedroom Sleeping / Awake stays until you change it
- A bedroom set to *Sleeping* or *Awake* no longer goes back to *Follow the house* by itself (when the
  house reached the same state, or after 12 h). It stays until it is changed on the card or by an
  automation (`select.select_option` on `select.pc_<device>_bedroom_state`).

## 2.24.1

### EV charger: no more pause at the top of every hour
- The car paused at hh:59 and charged again at hh:15, every hour of the night. With about 3.6 kW of
  room per hour (just below the optimal 16 A = 3.68 kW) the last plan step moved the weak first
  quarter of the charging block into the rest of the hour. That first quarter is "now", and each hourly
  plan cut it again. A charge that is running now keeps the quarter that starts now; a charge that has
  not started may still begin a quarter later.

### Plan made at hh:59: prices and baseload of the right hour
- The plan made at hh:59 starts with the next hour (2.23.3), but it used the price series and the
  baseload built for the hour that was ending: every price and every baseload value one hour late. For
  example, the 06:00 hour was planned at the night price, and the night's last hour at the day price.
  The hh:59 plan now gets its own prices and baseload from the planned hour on (also the shadow,
  benchmark and capacity-step-advice plans made with it). The live price series stays with the current
  hour until the hour is booked.

### Charts and card
- Plan and history charts: the kWh/h axis labels show their real value. With a 6 kWh/h scale the
  lines are 1.5 apart and were labelled rounded (2, 3, 5, 6), so the 4.5 line read "5" and bars just under
  5 kWh/h looked like they went above 5. The bars themselves were drawn to scale.
- EV card: *Ready by* (date and time) has its own full-width row under the target; next to the target it
  was wider than the card and squeezed the target stepper.

### Decision log
- Each plan snapshot now has every heated zone's model (alpha, beta) the plan used, to compare the
  planned heating energy with the measured one.

## 2.24.0

### Plan: never above the hour allowance
- Switches (relays) run in whole 15-minute slots. The plan rounded their energy up to whole slots
  after the optimisation without looking at the hour allowance, so an hour could be planned at e.g.
  5.3 kWh with an allowance of 4.85 – bars above the line in the plan diagrams. A whole slot is now only
  placed where the hour has room for it. An EV's share that no longer fits after that gives back its
  dearest part first, and that energy is planned again elsewhere.

### Heating: comfort tolerance
- New setting **Comfort Tolerance At Start** (°C, default 0.5, *Settings → General → Heating comfort*):
  how far below the comfort temperature a room may be when a comfort period starts (and during it).
  Below that the plan pays a very high price per °C and hour, so a slow heater (e.g. a heat pump on a
  cold night) is kept warm enough overnight instead of being planned to reach comfort hours after the
  period starts. Within the tolerance the room's priority decides, as before. Bedrooms still wait for
  the wake-up while someone sleeps.
- The learned warm-up margin now also learns from mornings where the plan expected to land within the
  tolerance (before, a plan that expected to be more than 0.3 °C short was skipped – so a late plan
  never taught the room to start earlier).

### EV charger: one even current through the hour
- When the hour allowance leaves little room for the car (e.g. 2.3 kWh per hour at night), the plan
  put each hour's EV energy into one or two quarters at full power: charging and pausing inside every
  hour. Each hour's energy is now spread over the whole hour as one even (lower) current, so the charge
  runs on through the night. A small amount for one hour gets a few quarters next to the neighbouring
  charging hour. An hour is only reshaped when that costs less than the **EV Pause Penalty** (15-minute
  prices can differ within the hour).
- A charge that is running now is no longer paused by a new plan to continue later for a small
  saving: the later block is moved to go on from now when that costs less than the pause penalty.

### EV charger: charging losses and the optimal current range
- New settings (*Settings → General → EV charging*): **EV Optimal Current From** (A, default 16), **EV
  Optimal Current To** (A, default 25), **EV Charging Loss Warm** (%, default 8, at +15 °C) and **EV
  Charging Loss Cold** (%, default 20, at −10 °C).
- The plan now buys the charging loss: the energy needed for the battery (from the state of charge) is
  divided by the efficiency from the outdoor temperature forecast. Right after plug-in the battery is
  still warm from driving (the warm value), moving to the outdoor-based value over 3 hours without
  charging. Before, the plan bought only the battery energy, so the car ended below its target and the
  rest was planned again as small blocks.
- The plan charges at the optimal current or more where the hour allowance has room: the ends of a
  block give up their weakest quarters to the rest of the block (blocks only get shorter, no new
  pause). Above the optimal "to" current the plan pays a little extra (more losses). Lower currents
  are only used to keep a charge going instead of pausing it.
- While charging, room in the hour that nobody else uses tops the car up to the optimal current.
- The EV settings are collected in the new group **EV charging** (pause penalty, minimum block, delay
  penalty and current minimum step moved there).

### EV charger: calmer control while charging
- The EV's share of the hour used the house load *right now*. A heat pump or oven switching on and
  off made the charger pause and resume with it. The house load is now averaged over the last 5
  minutes (shorter near the end of the hour); the phase protection still uses the instantaneous
  currents.
- After a pause for the hour allowance the charge resumes only with 2 A of margin above the minimum
  current, so the next small load does not pause it again at once.
- The card's EV details list the last starts, pauses, resumes and stops with the reason (plan, hour
  allowance, phase current, safe mode, target reached). They are kept over a restart and written to
  the log.

### Decision log
- New: Power Controller writes what the plan intended, what the distributor granted and what each
  device did – one line per minute (averaged over the 10-second cycles), a snapshot of every new plan
  (per device the next 24 hours, with its inputs and the settings) and every EV start / pause / resume
  / stop with the reason. Daily files in `/config/power_controller_log/`, kept **Decision Log Days**
  (default 14, 0 = off).
- *Settings → General → Decision log*: download the last 1–14 days as one packed file
  (`.jsonl.gz`, admins only) to hand over for an evaluation. Nothing leaves Home Assistant otherwise.

### Object card
- The EV deadline (**Ready by**) is set with date and time, and shown with its date
  (e.g. "ready Sun 14.12 07:00").
- Heaters: the external room sensor (or floor sensor) is shown in the card's top line – the reading
  the plan and the regulator use – with the device's own reading next to it ("room 20.8 °C → 22.0 °C ·
  device 22.5 °C"). Before, the top line showed the device's own reading and the room sensor was only
  in the regulator details.

## 2.23.3

### EV charger: a started charge goes on to the target
- The plan gave the last percent (79 → 80 %) one 15-minute block of exactly the missing 0.75 kWh. A
  cold battery takes energy to warm up before its level rises, so the block ended at 79 % and the
  charger was paused, although nothing limited it. A charge that is running, is below the target
  (state-of-charge sensor) and needs at most one hour at the charger's power now goes on until the
  target is reached. The hour allowance, the main fuse and the phases still limit it. The block's end
  is not a pause: no 0 A is sent and Charge Control stays on. A short pause by the car itself
  (SuspendedEV, up to 15 minutes) while current is offered does not end it either.
- When the state of charge reaches the target, charging ends (Charge Control off) even if the plan
  still had energy for it.

### EV charger: fewer charging blocks
- Two new settings (*Settings → General → Limits & command patience*):
  - **EV Pause Penalty** (NOK, default 3): the plan only splits a charge into separate blocks when the
    split saves more than this per extra pause. Two night periods with nearly the same price now give
    one block instead of two.
  - **EV Minimum Charging Block** (h, default 1): a block shorter than this is always merged into
    another block, whatever the price – a short block spends much of its energy warming a cold battery.
    A charge smaller than one block stays one short block.
- The blocks are merged after the plan is made: the energy of a block is moved into the other blocks
  (their slots first, then widening them at the cheaper edge). The hour allowance, the charger's
  minimum power and a deadline are kept; a block that cannot be moved within them stays. 0 turns
  each rule off.

### EV charger: no one-minute starts at hh:59
- The scheduled plan at hh:59 was made from the start of the hour that was ending. Since 2.23.2 the
  running quarter could take energy, so a small need went into the last minute of the hour: the
  charger started at hh:59 and paused at hh:00, every hour of the night. A plan made 55 minutes or
  more into the hour now starts with the next hour, and a quarter with less than 5 minutes left takes
  no new EV energy.

## 2.23.2

### Capacity: later days are kept inside the step after a high day
- The hour allowance used to be the step minus the buffer (4.85 kWh at 5 kW) for every day, even when
  an earlier day was higher. With one day at 5.42 kWh, two more days at 4.85 would give a top-3 average
  of 5.04 – over the step. Each remaining day of the month now gets the level that keeps the average at
  or below the step minus the buffer: (5.42 + 2 × 4.565) / 3 = 4.85, so 4.565 kWh. Today's own peak and
  a level at or below the 3rd-highest finished day stay allowed as before; it never goes above the step
  minus the buffer.

### Capacity step buffer is a setting
- The margin below the step (0.15 kWh per hour) can be changed: *Settings → Prices → Grid prices →
  Capacity step → Capacity Step Buffer* (`number.…_capacity_buffer`, 0–1 kWh, default 0.15). It is
  used for the hour allowance, the plan's hourly caps and the month's top-3 target.

### EV charger: the last part of a charge was dropped
- The plan starts at the top of the hour. A small remaining need (e.g. 0.75 kWh for the last percent)
  was planned into the hour's first quarter, also when that quarter was already over – so nothing was
  left to charge, the session was ended, and the rest only came back when another hour became the
  cheapest (the owner's car stopped at 79 % of 80 % at 00:30 and waited for 22:00). Quarters of the
  running hour that are over no longer take EV energy.
- With a state-of-charge sensor, Charge Control is only switched off when the target is reached (or
  the car is unplugged). Below the target the charger is paused at 0 A and the session is kept, even
  when the plan has no slot right now.

### EV charger: a pause is not mistaken for charging
- After 0 A the Wallbox stops sending meter values, so its power sensor kept the last reading of the
  ramp-down (e.g. 1.4 kW). The pause check could take that as "still charging" and switch Charge
  Control off after 5 minutes, which ends the session. Now only a power or current reading reported after the
  0 A command counts; without one, the connector status (SuspendedEVSE) decides.

## 2.23.1

### Panel: the page no longer jumps up
- Every 10 s the panel re-renders its sections. For a moment the page got shorter and the browser
  moved a scrolled-down page back up. The panel now holds its height and the scroll position across
  each update. Thermal zones are redrawn only when something changed, so an open section stays open.

### Status text: empty when all is normal
- `sensor.power_controller_status` no longer says "Alt normalt." – when there is nothing to tell, the
  state (and the `text` attribute) is empty.

## 2.23.0

### EV charger: a pause keeps the session
- Charging currents are now sent as a **TxDefaultProfile** (one profile id, replaced each time) instead
  of a TxProfile on the running transaction. A TxProfile at 0 A made the Wallbox Pulsar Plus **end the
  OCPP transaction** (transaction id 0, the session energy restarted, and later currents were refused
  because the transaction was gone). At 0 A the charger now pauses (SuspendedEVSE) with the session,
  its transaction id and its energy counter kept; a higher current resumes the same session.
- The current no longer needs a transaction id: it is also sent while the sensor shows 0, and **before**
  Charge Control is switched on, so a session starts at the planned current. A charger that refuses a
  current before the session is not reported as an error; the current is sent again once it runs.
- Never `limit_amps` / the charger's *Maximum Current* (ChargePointMaxProfile) – unchanged.
- When a charger is set to *Uncommitted* it is handed back at the manual current (full current unless
  set on the card), so a stored 0 A never leaves it paused.

### EV charger: Charge Control off when the charger does not pause
- If the car still charges after 0 A – measured power above 1 kW (else measured current above 2 A, else
  status *Charging*) – Power Controller switches **Charge Control off**: after **1 minute** in safe mode
  or when the hour or a phase is at risk, after 5 minutes after a planned pause. If the charger refuses
  0 A while it is urgent, Charge Control goes off at once. New notification *EV charger did not pause –
  Charge Control switched off*. Safe mode now also skips the 10-minute restart pause for a pause.

### EV charger: manual control while uncommitted
- The object card of an uncommitted charger has **Start**, **Pause / Resume** and **Stop** buttons and a
  **Current offered** stepper (minimum … maximum A). Pause and the current keep the session; Stop switches
  Charge Control off. New service `power_controller.ev_manual` (`device_id`, `action`: start, stop, pause,
  resume, set_current; `current_a`). Refused while the charger is committed.

### Energy plan chart: baseload one hour off
- Fix: for most of each hour the chart drew each hour's baseload from the **next** hour (the baseload
  forecast is rebuilt at every hour change, the plan only at :59). An hour could then look above the
  hour allowance although the plan kept it (e.g. 05:00 drawn with the awake baseload of 06:00). The
  chart and the plan-vs-actual history now use the baseload the plan was made with. The expected load
  used for the Norgespris volume in the price series no longer counts the baseload twice.

### Grid operator's hourly values (e.g. the Elvia integration)
- New optional hub setting *Grid operator's hourly values*: a long-term statistic with the operator's
  metered hours (e.g. `elvia:…` from Home Assistant's Elvia integration – a dropdown lists statistics
  imported by integrations, an id can also be typed). Up to the operator's last published hour the month's
  energy and cost, daily peaks, top-3 and capacity step use the operator's values; the meter (with the
  outage handling below) fills the hours after. A day where the meter differed (> 0.2 kWh and 10 % in an
  hour) gives the warning *Meter corrected from the grid operator's values* (once per day, for the last
  3 days). The Month to date tile shows up to when the operator's values are used. Manual peak
  corrections still win.

### Meter outage: no false daily peak after it
- Fix: when the grid meter was offline, the first hour it reports again holds the energy of the whole
  outage. That hour was only spread over the outage when it was more than the main fuse allows (~14 kWh);
  a short outage at normal use (e.g. 2 h → 5.4 kWh in one hour) became a false daily peak – it raised the
  top-3 and that day's hour allowance. Now every catch-up hour after a gap of up to 12 hours (hours
  missing from the statistics, or hours without any change) is spread evenly over the gap; the month's
  energy is unchanged. A meter added mid-month is not spread back to the 1st.

### Correct the month's daily peaks (top-3)
- *Settings → Prices → Grid prices → Daily peaks this month*: every day's highest hour, the top-3 days
  marked. Type the grid operator's value for a day the meter got wrong (e.g. after an outage) – it is
  kept through the hourly rebuild from the meter statistics, the measured value stays shown, *Measured*
  goes back to it. Finished days of the current month only; cleared when the month ends. Websocket
  `power_controller/peaks` (list / set / clear).

### Thermal zones: outdoor openings, doors between zones, eco hold
- A zone's window/door sensors are now its **outdoor** openings. **Doors between zones** are entered once
  on *Settings → Learned models → Doors between zones* (sensor + the two zones). Open with the zones within
  1 °C: learning goes on (before: always paused); with a larger difference: learning pauses in **both**
  zones (before: only the zone that listed the sensor). The same check gates the warm-up learning and the
  "room too cold" check of a heater's mode / fan. A sensor entered as an inner door is no longer an
  outdoor opening, even if a zone still lists it. Websocket `power_controller/doors`.
- **Eco hold:** an outdoor window/door open longer than *Window Open Eco Hold Delay* (new number, default
  5 min, 0 = off) sets the zone's heaters to eco at once, and back to the plan at once when it closes (no
  regulator correction meanwhile). Card: *Window open – held at eco*. The Learned models page shows per
  zone why learning is paused.
- **Per window:** *Settings → Learned models → Doors and windows → Outdoor windows and doors* – untick a
  window left open for airing: it never triggers the eco hold (the room keeps its planned temperature),
  learning still pauses while it is open. All windows are ticked by default. Settings key `eco_hold_off`.

### Notifications: back to normal
- When **safe mode**, **water-heater safe mode**, a water-heater sensor, a dead device, the planner
  fallback or a phase overload is over, a *back to normal* message follows – to the same receivers, with
  the same tag, so it replaces the alarm on the phone. Only after the alarm itself was sent (not when it
  was ignored today); a cleared warning in the quiet hours gives no message. Shown in the panel's message
  log as *Back to normal*.

## 2.22.2

### Relays are switched gently
- A water heater's relay changes at most once per **15 minutes**, counted from its last change by
  anyone (other switches: 2 minutes). Only an overload may switch it off sooner. Hot-water safe mode no
  longer bypasses this.
- **Two controllers on one relay** are detected: if something else (an automation, a thermostat helper
  such as Generic Thermostat, the device) switches the relay back 3 times within an hour, Power
  Controller leaves it alone for an hour and sends the warning *Relay switched by something else*.
  Before, Power Controller switched it back every 5 minutes – a relay switched on and off all night.

### Price page
- **Energy part** tile: the main value is the price under your price model (named in the tile); the two
  other models are shown small next to it – all with mark-up and VAT. No more ex-VAT spot.
- **All-in price · 72 h**: forecast hours (not published by Nord Pool) are drawn in amber – energy bars
  and the spot line.

## 2.22.1

### Price page: energy price with strømstøtte and the raw spot price
- The **Energy part** tile also shows what the energy price would be **with electricity support
  (strømstøtte)** – whatever price model you use (with Norgespris: what spot + support would have
  cost now) – and the **raw spot price** now, ex VAT and incl. VAT (marked when it is a forecast).
- Fix: the energy part now includes the supplier's mark-up, as its subtitle and the chart's energy
  bars already said; before, the mark-up was counted in the grid part. Price now is unchanged.

## 2.22.0

### Floor heating with its own floor sensor
A floor-heating thermostat regulates on its **floor** sensor, so comfort and eco are floor temperatures.
Planned as a room, such a floor looked like a room at 28–29 °C losing heat to the outdoors – the plan
ran the heater at full power in every hour.
- New heating device option **Floor heating: the room temperature sensor is the thermostat's floor
  sensor**, and an optional **Room air temperature sensor**.
- The zone's model is then the **floor**: it is warmed by the cable and gives its heat to the **room
  air** (the air sensor; 20 °C without one) – not to the outdoors. Start values for a floor:
  0.025 kWh/°C and 10 W/°C per m² (10 m²: 0.25 kWh/°C, 100 W/°C, ~2.5 h). Switching a zone to or from
  floor mode starts its model again with the right start values.
- **Plan:** the hours the thermostat only holds the floor get the learned holding power – part of each
  hour (e.g. floor 28 °C, air 21 °C: ≈ 0.7 kWh per hour), not full hours. Pre-heating a floor is
  limited to 1.5 °C above its target.
- **Learning:** only from steps where the floor temperature really changes (≥ 0.1 °C per step); steps
  where the thermostat just holds the floor teach nothing and are skipped.
- *Settings → Learned models* shows *Floor now* with the air temperature and *Floor 7 °C above air*;
  the object card shows "floor … °C · air … °C".

### All rooms: heat averaged over each learning step
- The heat a zone got in a 15-minute learning step is now the **average** of the power read every
  minute. Before, the power was read once at the end of the step – for an on/off heater that is full
  power or nothing by chance, which made the models noisy.

### Panel: click a value for its history
- Tiles on *Overview* and *Price* (grid power, this hour, capacity step, price now, month to date,
  Norgespris, capacity charge, grid part), the legends of the live power, phases and history charts,
  the phase currents and the devices' live power open Home Assistant's **history dialog** for the
  entity behind the value.

### Grid power: sensor status dot
- A dot in the upper right corner of the *Grid power* tile: **green** = the grid sensor reported within
  the last 10 seconds, **yellow** = 10–60 seconds, **red** = older or unavailable. Hover for the age.

### Reports: five years of history
- The consumption ledger now keeps **five years** (was 800 days), and the meter's daily totals are
  read from Home Assistant's long-term statistics as far back as they go, up to five years (was 400
  days). Runs once after the update; days already in the report are not changed.

## 2.21.1

### Room models: guards against learning something impossible
Seen in operation: a bathroom's *room temperature* was the floor sensor of its floor-heating thermostat.
The thermostat keeps that reading nearly constant, so the model learned that the room reacts to nothing –
heat capacity and time constant ran to their limits (20 kWh/°C, 500 h), the status still said *Stable*,
and the plan ran the 0.95 kW heater at full power in nearly every hour.
- **Unreliable models are not used:** a learned value stuck at its limit gives the status **Unreliable**
  (with an explanation on *Settings → Learned models*). The plan then uses the zone's start values (from
  area and insulation) and, for a living room, starts the comfort period earlier as while learning.
- **A new room sensor resets the model:** when a zone's room temperature sensor is changed, its learned
  model and warm-up margin start again from the start values (not for manual values).
- **No learning from assumed power:** a heater without a power sensor and without *heating / idle* from
  its climate entity (`hvac_action`) only has the power the plan allows – not what it really used. Steps
  with such a heater are skipped instead of confirming the plan's own guess.

## 2.21.0

### Hot water: the tank is used as a store
- **Before:** the plan kept the tank at its *nominal* temperature in every hour you were home and awake,
  so it reheated after every draw – often in dear hours.
- **Now:** the *minimum* temperature is the floor in every hour and the *nominal* temperature is the
  ceiling (the most the heater's own thermostat gives when it is switched on). The heat between them
  is used as storage: the tank is filled in cheap hours and the draws use the stored heat through the
  dear ones. Heating in a dear hour is only planned when the stored heat cannot cover the use until
  the next cheap hours.
- The plan never counts on the tank going above nominal, except during a legionella cycle (and while
  it cools down afterwards).
- In a test with a 200 l tank, 50–65 °C and night prices of 0.30 vs. 2.00 NOK/kWh by day, the plan's
  cost over 72 h went from 39.7 to 19.0 NOK (less standby loss too: 17.5 vs. 22.3 kWh).
- Set the *Minimum Operating Temperature* to the lowest temperature you accept at the tap.

### Notification: device not reporting
- New warning **Device not reporting** for heaters, EV chargers, switches and appliances: the control
  entity (climate / Charge Control / switch), the power sensor, the connector status or a simple
  appliance's state entity has been *unavailable* (or *unknown* / missing) for 30 minutes, or a room
  thermometer has sent no reading for 3 hours. Also shown on the device's card.
- Power and switch entities that only report on change are not counted as dead when they are quiet.
  Household appliances are watched by their power sensor only (their own entities are often
  unavailable while switched off). Water heaters keep their own sensor watch.

## 2.20.1

### Arrival and departure time
- **Can be cleared:** emptying the field on Settings → General (the browser's clear button, or the new
  *Clear* link next to a time that is set) now removes the time. Before, the old time came back at the
  next refresh – Home Assistant's date-time entities cannot be set to "no value".
- New service `power_controller.clear_time` (`which`: arrival, departure or both), e.g. for automations.
- **Departure is listed above Arrival** (Settings → General and on the Power Controller device).

### Documentation
- **User manual** ([docs/USER_MANUAL.md](docs/USER_MANUAL.md), owner's item #18), in English:
  installation, setup step by step per device type, key ideas, everyday use, the panel page by page,
  the object card, prices, occupancy and presence, notifications (what each message means and what to
  do), services with examples, an entity reference, troubleshooting / FAQ and a glossary.
- README: links to the manual; notifications and installation steps brought up to date.

## 2.20.0

Follow-up – the owner's items #19 and #20, on a new **Reports** page in the panel.

### Consumption report (#19)
- **Per day, week, month and year:** what the house used (kWh) and what it cost (energy after the price
  model + supplier mark-up + grid energy charge + fees, incl. VAT), the highest hour, and a stacked
  chart by category (Heating, Hot water, EV charging, Appliances, Switches, *Other (not configured)* =
  the part of the meter's total no device explains).
- **Per device:** tap a bar for that period's table – kWh, NOK and share per device.
- Recorded every hour from the grid meter and each device's power (its sensor, or the estimate used
  elsewhere). Days before the update are filled once from the grid meter's statistics in Home Assistant
  (last 400 days, the total only). Kept for about two years. The fixed monthly parts (capacity charge,
  supplier's monthly fee) are not in the hourly cost – the Price page and the benchmark include them.

### Benchmark (#20)
- **Reference run:** every plan, the planner also plans the same house and comfort **without prices and
  without the capacity step** (flat price, only the main fuse): the least energy, EV charged at once.
  Each hour is booked like the Norgespris vs. spot comparison (the plan valid when the hour started,
  the reference's own room temperatures and EV balance carried forward, postponed energy still owed).
- **KPIs this month:** NOK saved in total and in % of the reference, split into *cheaper hours* (energy
  + grid energy) and *lower peaks* (capacity charge from each run's own top-3); the **energy used extra**
  (pre-heating losses); **kWh moved in time** and **øre saved per kWh moved**; earlier months.
- **What studies found:** quoted findings from published studies (predictive heating control field test,
  Norwegian hot-water tank and heating studies, Norwegian smart EV charging) as context – with sources,
  not as targets.

## 2.19.0

Better planning – the owner's items #21 and #22.

### Is a higher capacity step worth it? (#21)
- Once a day from 14:00 (when tomorrow's prices are known) the planner also plans the next 72 hours
  with the **next capacity step** and compares: the energy cost of the controlled devices (energy an EV
  would miss is valued at the average price, so "charging less" is not a saving), EV kWh missing and
  room degree-hours too cold with each step.
- The saving per day is averaged over the last 7 checks and multiplied by the days left in the month.
  The extra cost is the full difference in the monthly capacity charge (it is charged for the whole
  month however late it is accepted).
- **Worth it** → a notification *A higher capacity step would pay off* with an **Accept** button
  (once a day). The step is accepted for the rest of the month only.
- Settings → Prices → Grid prices: a card with the verdict (worth it / better comfort but costs more /
  not worth it / not holding anything back / highest step), the numbers, **Check now** and **Accept**.

### Better spot price forecast (#22)
- The hours Nord Pool has not published are forecast by a local model (no outside service):
  the **shape** of recent days of the same kind (workday vs. weekend / public holiday), a **level** that
  starts at the latest known 24 hours and drifts towards the last two weeks' level, the usual
  difference between workdays and days off, and – after two weeks of stored outdoor temperatures – the
  effect of a **colder or milder** day ahead (from the weather forecast).
- **Accuracy is tracked:** each forecast day is compared with Nord Pool's prices when they arrive. The
  Price page shows which hours are forecast and the average error of the last 14 days.
- Optional **Spot price forecast sensor** (Configure → Sensors and general settings): hours it provides
  are used as they are (a list of hourly prices in the attribute `forecast`, `prices` or `data`;
  NOK/kWh, øre/kWh or NOK/MWh excl. VAT).
- 35 days of spot prices and daily outdoor means are kept (was 15 days of prices).

## 2.18.0

### Heater mode and fan while controlled
- **Normal mode and fan per heater** (Configure the heating device): *Heater mode while controlled*
  (default *heat*) and *Fan speed while controlled* (default *auto*). Leave a field empty and Power
  Controller never changes it. Values the device does not have are ignored (e.g. no fan on a panel heater).
- **Set when Power Controller takes over:** switching a heater to Committed sets its normal mode and fan.
- **Manual fan or mode is allowed** – e.g. *Low* or *Silent* for less noise – as long as the room keeps
  its temperature. The card shows "Manual: fan Silent …".
- **Too cold → set back and warn:** if the room is more than *Heater Mode Shortfall Limit* (default
  0.5 °C) below its target for 30 minutes while the heater is in another mode / fan, Power Controller
  sets the normal mode and fan again and sends a warning (*Heater set back to its normal mode / fan*).
  Not when Power Controller itself is holding the heat back (capacity step, safe mode, no power granted)
  or a window is open.
- **Every night** at *Nightly Heater Mode Reset Hour* (default 03:00) every committed heater gets its
  normal mode and fan again, so a quiet setting is never forgotten.
- **Learning pauses** while a heater in the room is in another mode or fan speed – the heat it delivers
  is not what the room's thermal model assumes (also the learned warm-up margin).
- The two new settings are on Settings → General → *Heater mode & fan*.

## 2.17.3

### Norgespris vs. spot
- **"Shadow evaluation is off" while it was on:** after it is switched on, reset, or restarted by an
  update (2.17.2 restarted the running month once), there is no result until the first full hour is
  booked. The Price page and the Overview tile now say *starting* and when the first result comes,
  instead of *off*. The "off" text points to Settings → Prices → Energy price.

## 2.17.2

### Norgespris vs. spot comparison (fix)
- **Spot looked too cheap.** The "optimised for spot" scenario got its own capacity charge from its own
  peaks. Early in the month those peaks are low mostly because it has *postponed* load (e.g. EV
  charging it still owes), which would raise its peak later – worth 100+ NOK on a full month's capacity
  charge. The capacity charge is now the actual one in all three scenarios: the same limiter keeps every
  hour inside the same capacity step whatever the price model.
- **No hindsight:** each hour is booked with the spot plan that was valid when the hour started. Before,
  it used a plan made at xx:59 of the same hour, after the real house had already been heated – the
  spot plan then "needed" less heat.
- **Breakdown** under the bars (Price page): kWh, energy, grid energy, capacity, supplier fee, EV settled
  and still owed per scenario.
- The running month's comparison starts again once after the update (it was counted the old way);
  earlier months are kept.

### Settings → Prices (was Grid tariff)
- **All prices in one place**, in three sections: **Energy price** (price model, VAT, the Norgespris vs.
  spot comparison settings and the Norgespris / strømstøtte lists), **Grid prices** (capacity step and
  the grid tariff lists) and **Supplier mark-up** (the supplier agreements). The General tab no longer
  has price fields.

### Supplier mark-up and monthly fee
- **Supplier agreements with a valid-from date** (Settings → Prices → Supplier mark-up): *Mark-up*
  (NOK/kWh, påslag) and, new, *Monthly fee* (NOK/month, fastbeløp), both excl. VAT. They are separate
  from the Norgespris / strømstøtte lists, since a supplier agreement changes on its own dates – a new
  agreement can be entered in advance.
- The **mark-up** is added to every hour in all price models (Norgespris, spot, spot with strømstøtte),
  on top of the grid cost – as before; your current value is kept.
- The **monthly fee** is counted in the month's cost (*Monthly Energy Cost* sensor and the panel; new
  attribute `supplier_fee_nok`) and on both sides of the Norgespris vs. spot comparison. It is not in the
  hourly prices the plan uses, since it does not change with consumption. *Shadow Extra Monthly Fee* is
  now what the alternative agreement costs on top of your own supplier's fee.
- Your current mark-up becomes the first agreement. The number entity still works (today's agreement).

### Status text
- **Device names in Nynorsk:** common English names become the Nynorsk word (Dishwasher →
  Oppvaskmaskin, Washing machine → Vaskemaskin, EV charger → Elbillader, Hot water tank →
  Varmtvassberedar, …). Names that are not known (e.g. "Tesla") are kept.
- **Own name per device:** new optional field *Name in the status text* in each device's settings
  (Configure). When filled in, it is always used.
- **Program names:** common program words are translated (Cotton → Bomull, Intensive → Intensiv,
  Quick → Hurtig, …); your own program names are kept.

## 2.17.1

### Cards
- **Manual controls follow the device:** the card editor reads the control entity and lists only the
  controls it really has (e.g. a panel heater: Modes and Target temperature; a heat pump also Fan
  speed). Before, it listed a fixed set, including controls the device does not have.
- **Choose the modes:** a second list, *Modes offered on the card*, shows the device's own modes (or a
  water heater's operations) – tick e.g. only Heat and Off (`manual_modes`). Default: all.

## 2.17.0

### Energy price lists
- **Norgespris and strømstøtte as price lists with a valid-from date** (Settings → General → Energy
  price lists), the same way as the grid tariff: Norgespris price, Norgespris volume, strømstøtte
  threshold, share and volume. Create next year's list in advance (e.g. from 1 January 2027) – it is a
  copy of the list in effect on that date; change the values and save. The plan, the bill and the
  shadow comparison use, hour by hour, the list valid on that day (a 72 h plan across New Year uses both).
- Your current values become the first list. The number entities (Norgespris, strømstøtte threshold …)
  still work and change the list in effect today; they are no longer shown in the Price group.

### Cards
- **Target temperature in the plan strip** (heating): a green line for the target (comfort / eco /
  out-of-town) next to the white planned setpoint, which can be higher before a comfort period or while
  storing cheap heat. The tooltip shows both.
- **Choose the controls shown in manual** (card option *Controls shown when not controlled*,
  `manual_features`): modes, target temperature, preset, fan speed, swing, on/off. Default: all.

### Status text
- `sensor.power_controller_status` is now in **Norwegian Nynorsk** (e.g. "Elbil ladar med 7,2 kW,
  ferdig om 2 t 10 min (kl. 06:40)."; "Alt normalt." when nothing to tell). The rest of the integration
  stays in English.

## 2.16.0

### Presence from your own automation
- **New optional setting:** *Presence state from your presence automation* (Configure → Sensors and
  general settings). Choose the input_text your presence automation writes to.
- **New page Settings → Presence:** for each choice of **Mode** (Home, Away, Arriving) and **Occupancy**
  (Home and awake, Sleeping, Away), list the texts that mean it. Recently seen texts are suggested while
  you type. A text belongs to one choice per select (adding it elsewhere moves it); the same text may set
  both Mode and Occupancy. Case and surrounding spaces are ignored.
- **Auto change** toggle: when on, Power Controller sets Mode and/or Occupancy as soon as the text
  changes to a listed value, and replans at once (the new setpoints go out without command patience).
  Turning it on applies the current text immediately. Manual changes of the selects still work; the next
  change of the text wins. The page shows the text now, what it means, and the last change it caused.
- The setting is stored with the other panel settings (`presence` in the store: auto, map, seen).

## 2.15.2

Fix found right after 2.15.1, on the heating cards.

### Heating plan
- **Planned heat now matches the setpoint** (most visible on on/off heaters). The plan could top up a
  slowly cooling room during eco hours, while the setpoint sent was only eco + 2 °C – the thermostat never
  switched on, so the bars on the card showed energy that was never used. Now a room that is warmer than
  its requirement just cools; extra heat is only stored up to 2 °C above the requirement.
- **Warm-up setpoint:** heat planned before a comfort period is sent with the temperature the plan aims
  for (e.g. the comfort temperature), not capped at eco + 2 °C. Before, an on/off thermostat could not
  start a warm-up larger than 2 °C until the comfort period itself began.

## 2.15.1

Review of 2.15.0 in the panel and on the cards.

### Panel
- **Capacity step selector** moved from General → Price to Settings → Grid tariff, next to the price lists.
- **Devices page, new layout:** each group (Heating, EV charging, Appliances, Hot water, Switches) is a
  framed block with an icon, its name and the number of devices; its cards are packed in columns inside
  it. Small groups sit side by side in one row, so the page stays compact and it is clear where a card
  belongs.
- **Schedules:** own schedules are painted like the house schedule – *Awake · comfort* (green) and
  *Sleep · eco* (blue) instead of on/off. Both grids show every hour (00–23) on top.

### Cards
- **Card options are separate:** the bedroom buttons (*Follow the house / Sleeping / Awake*) have their own
  card option *Show bedroom sleep buttons* (`show_room_state`, on by default) – before, they were shown or
  hidden together with Comfort / Eco (*Show target controls*).

### Notifications
- **Receivers are chosen on the panel** (Settings → Notifications): add any number of notify services
  from a list of the ones Home Assistant has, remove them, and mark a receiver *Errors only*. Nothing is
  hard-coded; the single service field in the integration options is gone – a service entered there
  before becomes the first receiver. The test message goes to every receiver.

## 2.15.0

Second round of the owner's operating experience. Also contains the last two 2.14.5 changes, which
were not in the merged 2.14.5 release: immediate setpoints after household changes, and EV pauses that
keep Charge Control on (see 2.14.5 below).

### Panel
- **Settings has its own menu:** General · Schedules · Priorities · Grid tariff · Learned models (thermal,
  hot water, appliance registers) · Notifications. *Priorities* and *Schedules* moved there from the top
  bar, which now has Overview · Price · Plan · Distribution · Devices · Settings.

### House schedule (replaces the wake / leave / return / bedtime times)
- **A week grid on the Schedules page** with three states – *Home & awake*, *Away*, *Sleeping* – painted in
  30-minute cells, with *Copy Mon to Tue–Fri* and *Copy Sat to Sun*. Devices without their own schedule
  (or Home Assistant schedule) follow it. The old times are converted into it automatically on the first
  start; the six *time* entities (Workday Wake Time … Day Off Bedtime) are removed.
- **Home-office days for every day of the week** (Mon–Sun): on those days *Away* means working from
  home. One-off days (today / tomorrow) as before on the Plan page.
- **Public holidays follow Sunday's pattern** (also other days off on a weekday, from the workday
  calendar). The next public holidays are listed under the house schedule.
- **The occupancy select has three live states:** *Home and awake*, *Sleeping*, *Away*. *Home office* is
  no longer a live state (right now it is the same as Home and awake); a stored *Home office* becomes
  *Home and awake*. This makes it easier to drive the select from presence detection.
- **A bedroom with its own schedule wakes up with its schedule**, not at the house's wake-up time: the
  house's sleeping hours count for it only outside its comfort blocks. Its *Sleeping / Awake* selector
  still decides the next hours.
- **Zones with mixed schedules:** the Schedules page warns when devices in one thermal zone follow
  different schedules (they share one room temperature, so the warmest request decides).

### Grid tariff
- **The accepted capacity step ends with the month.** The plan used this month's step in use (incl. an
  accepted higher step) also for the hours of the next month. Hours in the next month now use the
  selected step, as the counters reset at midnight.

### EV / OCPP
- **Transaction id remembered during the session.** Older versions of the OCPP integration lose the
  transaction id (the sensor shows 0) after an HA restart or a reconnect while the charger keeps
  charging; Power Controller then could not change the current ("waiting for the transaction id").
  The last valid id of the plug-in session is now remembered (also across restarts) and used while
  Charge Control is on and the connector is Charging / Suspended. If the charger rejects it, it is
  forgotten; it is also forgotten when the session ends (Available / Finishing / unplugged). Changes of the
  id are written to the log. Tip: newer OCPP integration versions restore the id from the meter values.

### Heating
- **Warmer / colder correction (± 2.5 °C).** A new number per heating device,
  `number.pc_<device>_temp_offset` (0.5 °C steps), is added to both comfort and eco – the comfort and eco
  settings themselves stay as configured. A change replans and is sent at once. The correction is reset
  to 0 when the room goes to sleep: the house for living rooms, the bedroom itself for bedrooms. The
  object card shows − / + for it when the card option *Show warmer / colder* (`show_correction: true`) is
  on – off by default, so it can be offered on some dashboards only. Comfort / eco stay on the card.
- **On/off heaters: energy vs power.** An on/off heater runs at full power while its own thermostat has
  it on, but over the hour it only uses its planned energy. The hour's energy budget (distribution and
  the end-of-hour projection) now counts the planned energy, while the phase limits still count the full
  power. Before, a heater that was on counted as full power for the rest of the hour, which held other
  devices back and could trigger *Power is limited* although the hour was fine.
- **Learned warm-up margin per zone (cold mornings).** At the start of each comfort period Power
  Controller checks how far below the comfort temperature the room was. Too cold: the warm-up starts
  15 min earlier per 0.5 °C (up to 30 min per morning, at most 2 h); warm in time: 5 min later again.
  It applies to all room types and is shown under Settings → Thermal models (*Warm-up margin*). Not
  learned with open windows, in Away mode, while power is limited, or when the plan already knew it
  could not make it.
- **Expected room temperature on the card.** The plan chart of a heating device shows the expected room
  temperature (dashed line) next to the setpoint; the tooltip shows both.
- **Comfort / eco changes replan at once.** A change of a comfort, eco, out-of-town or hot-water
  temperature entity starts a new plan about 15 s after the last change and sends the new setpoint at
  once – before, it waited for the next hourly plan.

### Appliances
- **No raw Home Connect keys on the card** (e.g. `BSH.Common.EnumType.OperationState.DelayedStart`):
  only friendly texts ("Delayed start", "Finished"). The raw value stays available in the attributes.

## 2.14.5

### Heating
- **New setpoints at once after a household change.** When the house is set to *Sleeping* (or another
  occupancy state), a bedroom is set to *Sleeping / Awake*, or the mode changes, every device gets its
  new setpoint right after the new plan – command patience (e.g. 30 min for a heat pump) is skipped for
  that first command. Example: the heat pump goes from 26 to 21 °C at once instead of at 14:10.
- **A sleeping bedroom is not heated above eco.** While the bedroom sleeps, the planner neither
  pre-heats it because power is cheap (e.g. 21 °C from 04:15 in a bedroom whose own schedule only asks
  for comfort 15–18) nor warms it up for a comfort period that starts later: comfort from 07:00 in a
  schedule starts the heating at 07:00 when the room is awake, not before. Comfort hours in an own or
  Home Assistant schedule do not count while the bedroom sleeps, and a sleeping bedroom is never
  commanded above eco.
  - Sleeping comes from the house's occupancy times and the bedroom's own *Sleeping / Awake* selector.
  - Once the bedroom is awake (follows an awake house, or *Awake*), it is treated like any room: warm-up
    for comfort, and cheap heat may be stored before the next comfort period (up to 2 °C above the target).
- **"Device does not follow its setpoint"** is now clearer:
  - The setpoint is sent to the configured climate entity, as before, and Power Controller now waits for
    the answer. If the device or Home Assistant rejects the value, the notification says so, with the
    reason (e.g. outside the device's range).
  - If the device accepted the value but reports another one 15 minutes later, the notification names the
    entity and its preset, and says that something else changes it back: the device's own schedule,
    eco/away preset, window detection, or another automation.
  - Setpoints are kept within the device's own `min_temp`/`max_temp` and rounded to its
    `target_temp_step`, so a device with 1 °C steps is not counted as "not following".

### EV / OCPP
- **Charge Control stays on during pauses.** A pause between planned charging slots is now a 0 A
  TxProfile on the running session; the session (and the charger's energy counter since plug-in)
  continues. Charge Control is switched off only when no more charging is planned for this plug-in
  (or there is no transaction id to send 0 A to). The card shows *pause hh:mm (0 A, Charge Control stays
  on, next hh:mm)*.

## 2.14.4

### EV / OCPP
- **"The charger offers 11 A, but Power Controller set 22 A"**: before a session, Power Controller sent
  the current with `limit_amps`. In the OCPP integration that is the same as the charger's
  *Maximum Current* number: a *ChargePointMaxProfile* for the whole charger, stored on the charger and
  not meant as an operational setting. It stayed there and capped every later session.
- Power Controller now uses **one** OCPP command only: `ocpp.set_charge_rate` with a **TxProfile** on
  the running transaction (as in the owner's own automation). A TxProfile ends with its session.
  - Nothing is sent before the session: Charge Control on, then the TxProfile as soon as the
    transaction id appears. Stop: TxProfile 0 A, then Charge Control off.
  - Never `limit_amps` / `limit_watts`, never a TxDefaultProfile, never the Maximum Current number.
  - Without a transaction id the card says *waiting for the transaction id – no current sent*.
- The card's warning now also mentions limits on the charger itself (its own maximum, load balancing).
- **Once, by hand:** the 11 A ceiling that is already on the charger is not removed automatically – see
  the 2.14.4 checklist.

## 2.14.3

### EV / OCPP
- **Charge Control was still not switched on** (owner's report: "last command 12 A" while Charge
  Control had been off for two hours). The OCPP integration keeps showing the last transaction id
  after a session has ended, and some chargers keep reporting *SuspendedEVSE*. Power Controller took
  that as a running session and only sent new currents to it. Now Charge Control **off** means there is
  no session (unless the connector really reports *Charging*): Power Controller switches Charge Control
  on first and sends the current when the new session exists.

## 2.14.2

Fixes after the owner's review of 2.14.0. (The release tagged v2.14.1 contains the 2.14.0 code –
the 2.14.1 pull request was merged into the 2.14.0 branch, not into main. All fixes are in 2.14.2.)

### Panel and cards
- **Live flow:** the lines to waiting devices were black / invisible in dark themes – they now use the
  theme's text colour (faded, dashed). Theme colours of the flow lines are set as CSS style instead of
  SVG attributes, so they work in every browser and in the companion app (wide and phone layout).
- **Devices page:** the groups (Heating, EV charging, Appliances, Hot water, Switches) run in one
  compact masonry layout – each card goes into the shortest column, so there is no empty space below
  short cards and a group does not start a new row. The layout changes only when devices are added
  or removed or the window width changes – never while values update.
- **Object card:** the values of the plan strip (time · kWh · °C) show as a floating tooltip over the
  chart instead of a new line, so the card no longer grows and moves when you point at the plan.
- **Devices page no longer jumps** when values update: a card put the focus back on the last tapped
  button after every update, which scrolled the page (now without scrolling), and the cards are
  rebuilt only when the list of devices changes.

### Grid tariff
- Public holidays are visible where they matter: each period's description says whether it applies
  on public holidays ("Not on public holidays – they are priced as Sunday"), the setting has a help
  text, and the next public holidays are listed under the price list.

### EV charger (OCPP)
- **Start sequence revised:** availability on → **Charge Control on first** (RemoteStartTransaction,
  result checked) → wait until the session exists (transaction id, or connector status Charging /
  SuspendedEV / SuspendedEVSE) → then the charging current as a TxProfile on the transaction. Before,
  `set_charge_rate` was sent before Charge Control, which chargers that need a session first reject –
  that caused the "set_charge_rate was not accepted" notification and charging did not start.
- If the charger does not start within 60 s, Charge Control is switched on again (max 3 tries); then a
  clear notification *EV charger did not start charging* and the normal restart pause.
- A current before the session is tried once, quietly; a charger that rejects it is not asked again.
  *Not accepted* is now only reported when the charger rejects the current during a running session.
- Every new session gets its own TxProfile (before, only the first session after a restart did).

### Simple appliance
- A smart plug is always on: with a power sensor, **only the measured power** decides whether the
  appliance is in use (more than 30 % of the power per run). The on/off entity is used only when
  there is no power reading.

### Notifications
- Large icon in the expanded notification on Android (`icon_url`, one PNG per category: alarm, error,
  irregular, early warning, decision, info). `notification_icon` only sets the small status-bar icon.

## 2.14.0

Improvements from the first 24 hours in operation (items 1–17 of the owner's list).

### Capacity step needs your approval
- A higher step that the month's top-3 points to is **pending** – it is never taken by itself (a
  measurement error can fake a high peak). Notification with **Accept X kW step** / **Keep current
  step** (reminder once a day), a banner and header pill on the panel, and the new action
  `power_controller.capacity_step` (`accept` / `keep`). While a step is pending the hour allowance
  stays inside the step in use. An accepted step is kept for the month (also across restarts and
  meter-statistics rebuilds). *After updating:* a step that 2.13 raised by itself this month shows as
  pending – check the peaks in the grid operator's app and accept it if it is right.

### Heating
- **Cold mornings fixed.** The occupancy select (still *Sleeping*) overrode the first two plan
  hours, so the plan solved the hour before wake-up dropped the pre-heating. The select now applies
  only until the next scheduled change.
- **Room type** per heater: *Living room* – comfort temperature reached when the comfort period
  starts, starting 60 min earlier while the zone's thermal model is learning (30 min while settling);
  *Bedroom* – lowered temperature while sleeping, comfort when everyone is up.
- **Bedroom select** `select.pc_<room>_bedroom_state`: Follow the house / Sleeping / Awake (also as
  buttons on the object card). Falls back to Follow the house when the house reaches the same state,
  or after 12 h. Changing a heater's room type reloads that device.
- On/off climate devices without a power sensor: live power from `hvac_action` (heating = nominal
  power, idle = 0 W) when the device has reported within 5 minutes.
- Heat pumps (external room sensor): in the first 30 minutes after commit or start-up, up to 3
  setpoint corrections at the 5-minute interval; then the 30-minute rule again.

### Hot water
- Warning when the switch or the tank temperature sensor has not reported for 30 minutes (also for
  uncommitted heaters). After **2 hours without a temperature: hot-water safe mode** – the heater is
  switched on (climate: nominal temperature) regardless of the last reading; only an overload can
  hold it back. Old readings are ignored by the planner, the learning tank model and legionella.

### EV
- "Done ≈ hh:mm" from the plan (card contract `planned_finish`, `planned_kwh`, `planned_target_reached`).

### Grid tariff on the Settings page
- Price lists with valid from / to and status (in use, upcoming, past). Create a new list as a copy
  starting on a date of your choice (e.g. next year's prices from 1 January), delete lists that are
  not in use, edit name, valid from, price for other hours, energy fee, VAT, holidays and capacity
  steps, and add / delete / reorder / edit all periods. New websocket `power_controller/tariff`; the
  hub reloads only when the list in use gets new periods or steps.
- No hard-coded grid operator or year: the default list is a neutral template valid from 1 January
  of the current year; the Price page names the price list in use. (A stored list keeps its name –
  rename it in the editor.)

### Devices and appliances
- **Simple appliance** (new type): coffee maker, kettle … – power per run, energy per run, runs per
  day, optional power sensor or on/off entity. Planned as a small forecast; while a **short run**
  (≤ 1 h) is in progress the hour projection counts only its remaining energy, so it no longer
  triggers capacity warnings or shedding (phase limits still use the measured current).
- Washing machines: program register **per temperature** ("Cotton 40 °C"), with a new
  *temperature* role (auto-detected for Home Connect). Until a temperature is learned the program's
  overall values are used.
- Thermal zones: **several door/window sensors**; learning pauses while any is open.

### New
- **Own schedules** – a *Schedules* page in the panel: a week grid (tap or drag 30-minute blocks,
  copy Monday to weekdays / all days), assigned to heating, hot-water and switch devices. A device's
  own schedule wins over a Home Assistant schedule helper and over occupancy. Websocket
  `power_controller/schedule`.
- **Status text** `sensor.power_controller_status` for everyday dashboards: what the household
  notices (EV charging and when it is done, appliances running / starting / finished, safe mode,
  power being limited, a step waiting for approval, Away / Arriving). Attributes `text`, `lines`,
  `items`, `alarm`.

### Panel and notifications
- Devices page grouped by type (Heating, EV charging, Appliances, Hot water, Switches).
- Notifications carry an icon and colour per category (alarm, error, irregular, early warning,
  decision, info) in the companion app and in the message log.
- Help texts brought up to date for production; no entity ids on device cards (still on the Settings
  page and in the configuration).

### Tests
- 26 new tests (154 total). Frontend syntax checked with `node --check`; not yet run in Chromium for
  this release.

## 2.13.1

### Live power flow (Distribution page)
- The right half is ordered top-down: **Baseload** (arrow from Grid), then the **devices that are not
  controlled** directly below it (each with a dashed arrow from Grid and its measured kW), then the
  **controlled devices** fed from Distribution as before. The separate "Not controlled" box is removed –
  the devices stand there themselves. The narrow (phone) layout follows the same order.

### Appliance card
- Collapsible *Details* like the EV card: the plan strip and progress bar stay visible; state, program,
  start/finish, expected energy, power and register size are in *Details* with a one-line summary
  ("Bomull 40 · 0.95 kWh · 0.00 kW"). Open/closed is remembered per card in the browser.

### EV card
- **Warning when status and measurement disagree** (shown when it has lasted 2 minutes, removed as soon
  as it is resolved): status *Charging* but ~0 kW measured; status not charging but the car draws power;
  power sensor and charging-current sensor do not match (P ≠ I × 230 V – typically a sensor from another
  device); the charger offers a different current than Power Controller set (committed only).
- **Sensors in the configuration** under *Details*: every sensor/switch chosen for the charger with its
  entity id and its value now (live from Home Assistant); *unavailable* / *not found* in red; tap a row to
  open the entity. Also on the uncommitted card.
- Card contract: `entities.charge_switch`, `entities.transaction`, `entities.availability_switch` and
  `ev_warnings` (list of messages).

### Grid tariff on the Settings page
- New section *Grid tariff periods*: for each period of a price list edit **name, price, from/to hour,
  days and months** (none = all year), with a plain summary ("Applies Mon–Fri, 06:00–22:00, all year.").
  Save per period; unsaved periods are marked and not overwritten by the 10-s refresh. Price-list
  selector when there is more than one version. No reload – the period keeps its id and its price
  entity. Adding/removing periods, capacity steps and new price lists stay under Configure → Grid tariff.
  New admin websocket command `power_controller/tariff_period`.

### Program names (household appliances)
- Readable names instead of keys: `Dishcare.Dishwasher.Program.Eco50` → "Eco 50",
  `LaundryCare.Washer.Program.Cotton` → "Cotton", `quick_wash` → "Quick wash". Numeric codes stay.
- **Own name per program** in the register on the Settings page (e.g. the code "22" → "Bomull 40"),
  saved when you leave the field; the current program can be named before it has been learned. The name
  is used on the card, in the panel and in the register; the key is shown small underneath.
- Service `power_controller.appliance_program`: new action `name` and field `name` (also accepted by `set`).

### Tests
- 5 new tests (128 total): program names and persistence, tariff period edit and validation, EV
  status/measurement checks, coordinator end-to-end (warning only after 2 min, sensor entities in the
  contract, program name, tariff edit + error). Frontend checked in Chromium with a mock hass (wide and
  390 px flow, tariff editor incl. save/validation, register rename, cards light/dark).

## 2.13.0

### Safe mode after a restart (fix)
- Start-up grace period of 3 minutes: while waiting for the first grid reading after a restart
  there is no safe mode and nothing is switched (no more power is granted, nothing is cut). The
  hour's energy is continued from storage. The Overview shows "STARTING · waiting for the first
  grid reading" and a pill in the header.
- Safe mode is latched to the end of the hour only after a real outage (grid reading missing for
  more than 2 minutes while running). A short gap gives the safe budget only while it lasts.
- With an *Energy this hour sensor* configured the hour's energy is known, so safe mode is released
  as soon as the measurement is back.

### Household appliances (new device type, read only)
- New type *Household appliance* for dishwasher, oven, washing machine … Power Controller never
  controls or interrupts it; it plans the other devices around it.
- Home Connect Alt: choose the HA device and the entities are found automatically (operation state,
  active/selected program, start time / start in relative, finish at, remaining time, progress,
  door, remote start …). Every role can be overridden, so devices from other integrations (e.g.
  a washer from LocalThings) can be set up manually; extra state values for "running" and
  "delayed start" can be added.
- Home Connect "Start time" 17:42 is read as *starts in 17 h 42 min*; numbers use the sensor's unit
  (oven "Start In Relative" in seconds). Unavailable sensors (normal for Home Connect when idle) mean
  "not in use", not an error.
- **Program energy register** per appliance: every finished run is recorded per program with
  energy, duration and the power profile over the run, from a power sensor that may belong to
  another device (e.g. a smart plug). Until a program is learned a configurable default
  (kWh and hours) is used; programs can be added or adjusted manually and deleted.
- Planning: a program waiting for its delayed start, or running, is added as a fixed load with the
  program's learned profile (from the start time, or the remaining part from progress / remaining
  time). The plan is recalculated when a program is set, starts, ends or the start time moves.
- Object card: state, program, start and finish time, progress, expected energy (learned / manual /
  default), live power and the expected load in the 24 h strip; "Read only" instead of the
  Committed badge.
- Settings page: program register per appliance (runs, kWh, hours, last run), manual entry, delete,
  reset, and the list of entities used. Service `power_controller.appliance_program`.

### Tests
- 6 new tests (123 total): start-up grace and latching after a real outage, state/time parsing,
  role detection from Home Connect names, program register learning, expected load for delayed and
  running programs, planner around a delayed dishwasher, coordinator end-to-end (delayed start →
  run measured on a plug → register).

## 2.12.1

### Live power was replaced by an estimate (bug fix)
- **Cause:** a reading counted as stale when HA's `last_updated` was older than 2 minutes. HA only
  moves `last_updated` when the VALUE changes, so a stable reading (e.g. the EV at a steady
  1.73 kW) – or a sensor that only reports on change – was thrown away and silently replaced by
  the commanded current × 230 V (25 A → 5.75 kW). The card still said "Power".
- Freshness now uses `last_reported` (HA 2024.3+), with `last_updated` as fallback. This also
  protects the grid meter against false safe mode.
- Device power sensors have no staleness gate any more: a value is valid until the sensor is
  unavailable. Only the grid meter keeps the gate (needed for safe mode).
- New `power_source` per device: measured · measured current · offered current · commanded ·
  assumed · off. The card and panel label estimates (`*` and a tooltip) instead of pretending.
- EV without a power sensor: estimate from the new optional *Measured charging current* sensor,
  then the offered current, and only then the current Power Controller sent.

### Live values update when they change in Home Assistant
- The object card reads power, charging current, offered current, connector status and session
  energy directly from HA states (re-renders on change). The 10-s plan-sensor values are only the
  fallback.
- Panel: grid power KPI, the power-per-device legend and the device table's *Now* column are
  updated from HA states within a second of a change.

### Layout
- EV card: actual power, plan strip and SoC bar always visible; everything else in a collapsible
  *Details* section with a one-line summary ("Charging · 7.6 A · 1.73 kW · 0.31 kWh"). Open/closed
  is remembered per card in the browser. About 380 px tall collapsed (was ~660 px).
- Devices page: masonry columns – a tall card no longer leaves empty space next to it.

### Tests
- 1 new test (117 total): stable/on-change power readings stay measured; estimate chain measured
  current → offered current → commanded; off when the connector status says so.

## 2.12.0

### Capacity step selector stays fixed
- The *Tariff* select is the **desired** step and is never changed by Power Controller. The step
  in use is internal: the higher of the selection and what the month's top-3 has locked.
- When they differ, the Capacity-step KPI shows "selected 2–5 kW · in use 5–10 kW (locked by this
  month's top-3)" in warning colour, and the header shows a *Step locked* pill. Attributes
  `active_kw` / `locked_by_month` on the select.

### Safe mode
- Safe mode is held until the end of the clock hour, also when the grid measurement comes back
  (the energy of the missing period is unknown). Clear indicators: red banner on the Overview
  (since when, sensor back or not), *SAFE MODE* pill in the header, red tariff-limiter box on the
  Distribution page; the Warning binary sensor is on during safe mode.

### Hot-water model (new, learning)
- With a tank temperature sensor **and** a power sensor the water heater learns: standby loss
  (W/°C, from quiet periods), heat-up rate, and the hourly hot-water use profile for workdays and
  days off. The planner uses the learned loss and profile instead of the fixed 0.8 %/h and
  40 % morning / 60 % evening defaults.
- Settings page: one card per water heater with status, values, the hourly use profile, manual
  adjustment (loss, daily use; pauses learning), pause/resume and reset. Service
  `power_controller.hotwater_model`.

### EV charger
- New optional sensors: *Connector status* (OCPP: Charging, SuspendedEV, SuspendedEVSE,
  Preparing, Available …), *Current offered to EV*, *Energy this session*. The connector status
  decides whether the car is plugged in and charging (shown as readable text).
- New optional *Car's current limiter* (number entity): shown and adjustable on the card (+/−),
  and the plan and distribution never assume more current than this limit.
- The card shows connector status, offered current, current set by Power Controller, car limit,
  power and session energy. Power without a sensor is marked with * (estimated = set current × 230 V).

### Dashboards
- All panel charts are zoomable: scroll or pinch to zoom the time axis, drag to pan, scroll or drag
  on the left axis (or Shift+scroll) to stretch the value axis, double-click or *Reset zoom*.
- Power per device · last hour: fine resolution (step values ~every 5 s plus live samples between
  history fetches), stacked by plan priority, live value of each device in the legend.
- Phases · last 24 h: half width next to the power chart; 5-minute means from the recorder
  statistics (no more "filled band" from fast voltage swings).
- Energy plan device list sorted by plan priority (1 on top).
- Live power flow: Baseload and Not controlled at the top of the right half, fed from the Grid box;
  controlled devices below; uncommitted devices listed separately at the bottom. Arrowheads no
  longer scale with the line width.
- Object card: grid lines visible in dark themes.

### Tests
- 5 new tests (116 total): hot-water learning (loss, profile, heat-up), manual/reset/persistence,
  planner using the learned profile, safe-mode latch to the end of the hour + fixed selector,
  EV connector status / car current limit.

## 2.11.1

### Capacity step jumped to the top step (bug fix)
- **Cause:** the month is rebuilt from the meter's recorder statistics. After Home Assistant has
  been down (restarts, updates) the statistics put the energy of the whole outage into the first
  hour afterwards. Three such hours on three days gave a top-3 average of 31 kWh/h, which locked
  the 25–50 kW step: limit now ≈ 60 kW, hour allowance 49.85 kWh.
- **Plausibility check:** an hour can never exceed what the main fuse delivers
  (√3 × 230 V × fuse current, +10 %; 32 A ≈ 14 kWh/h).
  - An implausible hour right after missing hours is spread evenly over the gap.
  - Power Controller's own fully measured hours are kept (per month, persisted) and replace an
    implausible statistics hour or fill a missing one.
  - An implausible hour that cannot be explained counts for energy and cost, but not for daily
    peaks / top-3 / capacity step.
  - Start-up hours (observed only partly) are never trusted as peaks.
- Stored peaks from 2.11.0 above the fuse limit are dropped at start-up and the active step is
  re-derived; the statistics rebuild then gives the exact month.
- The Month-to-date KPI shows how many hours were corrected; a warning with the details is written
  to the log.
- `manifest.json`: `after_dependencies: [recorder]` (hassfest).

### Tests
- 5 new tests (111 total): fuse limit, lumped hours after gaps (the reported case), implausible
  hour without gap, own measured hours replacing/filling statistics, partial start-up hours.

## 2.11.0

### Energy this hour, month to date, top-3 and Norgespris (bug fix)
- **Cause:** "this hour" was the delta of the total import meter. HAN/AMS meters publish the
  register about once per hour, just after the hour, and the hour was closed at :00:05 – after
  the counter had already been reset. "This hour" therefore contained the previous hour (e.g.
  3.64 instead of 0.59 kWh), "projected" and "limit now" were wrong, and every finished hour was
  booked with ~0 kWh, so Month to date, the top-3 average and the Norgespris volume never counted
  (and seemed to restart after a restart).
- **This hour** now integrates the grid power every 10 s (like a kW→kWh utility meter that resets
  every hour). Optional hub field *Energy this hour sensor*: your own hourly utility meter is used
  directly (only after it has really reset in the new hour).
- The hour is closed in the **same step** that sees the new hour, with the energy of the hour
  that ended. A restart inside an hour continues that hour.
- **Rebuilt from the meter's history:** at start-up and 6 minutes after every hour the month
  (energy, cost, daily peaks, top-3, capacity step, Norgespris used/remaining) is rebuilt from the
  recorder's hourly statistics of the total meter. Correct after every restart and self-healing.
  The KPI shows "from meter statistics" (and missing hours) or "live".
- *P Average 60 min* is now a true rolling 60-minute average.

### Configuration changes no longer reload the integration
- Device and zone settings are re-read and replanned in place; hub settings re-subscribe the
  sensors and apply overload/notification settings in place. Only saving the grid tariff still
  reloads (it rebuilds the per-period price entities).

### Notifications (new)
- Hub settings: *Notification service* (e.g. `notify.mobile_app_pixel`), quiet hours (default
  23:00–07:00, only errors are sent). Same message at most once per hour (daily events once a day).
- Errors: grid sensor stale (safe mode), OCPP command not accepted, planner fallback, device not
  following its setpoint for 15 min, tomorrow's prices missing after 15:00.
- Early warnings: the hour will exceed the step even with all controlled devices off, new capacity
  step locked, EV will not reach its minimum/target in time, phase overload limiting, Norgespris
  volume runs out this month.
- Buttons in the app: *Ignore today* on every message, *Priority now* for an EV that will not make
  it. Settings page: notification log, active conditions, *Send test* (service `test_notification`).
- OCPP commands are now sent as blocking calls so a rejection is detected.

### Plan and cards
- EV without deadline: waiting is free for the first 24 h; the delay cost only applies to waiting
  beyond 24 h (so tonight's cheaper hours are used even with a small price difference).
- "Next …" on the cards uses the 15-minute plan ("next 21:30", "planned now" when the block has
  started) – no more "Next 21:00" at 21:35.
- Devices that are not controlled show only measured power ("0.75 kW measured" / "no power
  sensor") instead of "0.00 / 0.00 kW".
- "Lent" renamed to "Lent out" (power a device does not use and gives to others); a running
  stepless device shows "lends x kW".

### Tests
- 9 new tests (106 total): integrated hour and closing, the meter-after-the-hour bug scenario,
  hourly sensor reset handling, restart inside an hour, month rebuild from statistics,
  notification dedupe/quiet/snooze/re-arm, daily events, quarter-based next action, and a
  coordinator test that runs the real fast loop across an hour change.

## 2.10.2

### EV charger: start/stop fixed
- **Bug fix:** after a stop the next start ramped from 0 A in 2 A steps, so the first command was
  2 A – below the minimum current – and the charger never started. A start now always begins at
  least at the minimum current, and the charging current goes straight to the granted value
  (command patience limits how often it changes; the slow ramp is no longer used).
- Start sequence: availability switch on (if configured and off) → current limit (`limit_amps`, no
  transaction yet) → charge switch on. *Priority now* skips the restart pause.
- As soon as a transaction id appears, the current is re-sent at once as a TxProfile on it.
- Stop: 0 A on the transaction, then charge switch off.
- Without a power sensor the EV's live power is 0 while the charge switch is off (it showed the
  nominal power, e.g. "5.00 / 5.0 kW", although nothing was charging).
- The card shows the last EV action (start / stop / waiting for restart pause).

### EV: the car's own target SoC
- New optional field *Car's target SoC* (number / input_number). When set, it is the charge target
  for the plan, the card's +/- buttons change it (label "Car target"), and the Power Controller
  *Target SoC* number mirrors it.

### Includes 2.10.1
- OCPP current as a TxProfile on the active transaction (as the owner's automation), `limit_amps`
  fallback before a transaction exists.
- EV settings form: optional transaction/availability/power/SoC fields, robust numeric defaults;
  the settings dialog shows the real error instead of "Unknown error".

### Tests
- 5 new tests (97 total): TxProfile, transaction id, start never below minimum, full start
  sequence with Priority now (limit → switch → TxProfile), car target SoC.

## 2.10.0

### Redistribution: the unused part is lent
- Previously a heater only lent its reservation when it used less than 15 % of it – and then all of
  it. Now a **stepless** heater lends the unused part: grant − live − margin (margin = max(0.2 kW,
  15 % of the grant)). A heat pump using 0.6 of 1.5 kW lends about 0.7 kW. **On/off** heaters still
  lend everything while their own thermostat has switched them off, and nothing while running.
- The lender keeps its grant; when it needs more, the next 10-second cycle shrinks the loan.
- Each allocation reports the amount actually lent (`lent_kw`).

### Calmer heat pump (heaters regulated by an external room sensor)
- Own minimum interval between setpoint changes: **30 minutes** (number *Regulated Heater Minimum
  Interval*). Other devices keep *Command Minimum Interval*. Urgent reductions (tariff step / phase)
  still go out at once.
- PI regulator hysteresis: the offset is held in 0.5 °C steps and only moves when the PI output has
  drifted ≥ 0.75 °C away – no more 21.0 ↔ 21.5 flipping every 10 s. Target changes pass through.
- The plan changes a setpoint at most once per clock hour (highest quarter of the hour), and a
  pre-heat block is one step to its highest value instead of a 0.5 °C staircase.

### Thermal models (new view on the Settings page)
- One card per zone: status (learning / settling / stable / manual), room temperature, window state,
  heaters with type and heating coefficient, and the learned values in plain units:
  heat loss (W/°C), heat capacity (kWh/°C), time constant (h), power to hold 21 °C at 0/−10 °C,
  cooling in 2 h without heat, prediction error and number of learning steps – each compared with
  the start values and explained with a "?".
- 7-day learning history chart (heat loss and time constant).
- **Adjust manually** (heat capacity + heat loss; pauses learning), **pause/resume learning** and
  **reset to start values**. New service `power_controller.thermal_model` (reset/set/freeze/unfreeze).
- The model stores its bookkeeping (start values, samples, skipped steps, error, history).
  Zones stored by older versions get their start values from area and insulation.

### Settings page
- A **?** next to every parameter with an explanation (hover, tap or keyboard).
- Selects with profiles (price model, shadow model, mode, occupancy, priority profile) list every
  option with a description in the help box, and show the description of the selected option.

### Dashboards
- Energy plan stacked bottom-up: baseload, devices that are not controlled, then **priority 1, 2, …**
  The legend and tooltip follow the same order.
- Distribution decisions: columns **Grant / Live / Lent** (kW).
- Phase chart: voltages below 100 V are treated as missing (a dead or faulty sensor can no longer
  squash the 215–230 V window). A series without valid values is marked "no data" with a warning.

### Tests
- 11 new tests (92 total): partial lending, PI hysteresis, one-step pre-heat, setpoint changes per
  hour, regulated-heater interval, thermal model bookkeeping/reset/manual/persistence, payload.

## 2.9.0

### 15-minute planning
- The planner works in 15-minute slots over the whole 72 hours (288 slots) using the Nord Pool
  quarter prices. The capacity charge is still enforced per clock hour (sum of the four quarters
  ≤ hour allowance), as the grid operator bills it. Hourly inputs are expanded to quarters.
- Temperatures are now explicit state variables (sparse model): 10 heaters + EV in ~0.3 s.
- The real-time loop uses the current quarter of the plan; the dashboards keep the hourly view
  (kWh per hour). The Price page shows 15-minute prices.

### Command patience
- New setpoints / charging currents are only sent when the change is meaningful (EV ≥ 2 A,
  setpoint ≥ 0.5 °C) and at most every 5 minutes. Reductions go out at once only when the hour
  allowance or a phase is at risk; increases are always patient. Common settings as number
  entities: *Command Minimum Interval*, *EV Current Minimum Step*, *Setpoint Minimum Step*.
- The object card shows the last command and when the next change is allowed.

### EV: no deadline and minimum state of charge
- New switch *Deadline enabled* per EV. Off = no deadline: charge to the target as cheaply as
  possible within 72 h, with a small cost per hour of delay (*EV Delay Penalty*, default
  2 øre/kWh/h) so it does not wait days for a few øre.
- New *Minimum state of charge* (default 30 %, switch + number): reached within 24 h of plugging
  in. The deadline is fixed per session (or from when it was switched on), so it cannot slide.

### Heater type
- Heating devices have a *Heater type*: **stepless** (modulates, e.g. heat pump) or **on/off**
  (full power or nothing). The distribution grants stepless heaters part-load power, assumes
  on/off heaters at full power, and detects idle reservations accordingly.

### Dashboards
- Full-screen button on every chart and on the power-flow diagram.
- Distribution flow: limiters in the left half, devices in the right half; connections run in the
  gap between them and are drawn below the boxes. Lending arcs on the right.
- Phase chart: voltage axis fixed to 215–230 V and widened only when a phase leaves the window.
- New **Settings** page in the panel for the values you change often (price model and rates,
  grid-tariff prices, times, mode/occupancy, baseload, limits and command patience) with full
  entity IDs; link to the integration for sensors, devices and the full tariff editor.

### Tests
- 9 new tests (81 total): quarter prices, hour cap with quarters, quarter vs. hourly steady state,
  planner speed at 288 slots, EV without deadline, minimum SoC, fixed session deadline,
  command patience, stepless vs. on/off distribution.

## 2.8.0

### Plan includes every device
- Devices that are **not committed** are now part of the 72 h plan as a flat, never-shifted
  forecast (previously they were ignored, so plan and capacity were too optimistic):
  heating = steady-state power for the device's own setpoint, hot water / switches = daily amount
  spread evenly, EV = only when connected **and** charging. The forecast is treated like baseload,
  so committed devices are planned in the capacity that is really left.
- Object card and panel show the forecast for uncommitted devices (lighter colour).

### Occupancy selector (new) – separate from Mode
- New select **Power Controller Occupancy**: Home and awake / Sleeping / Away (work) / Home office.
  Meant to be set by the user or an automation; it stays until changed and is persisted.
- The selector decides the current hour(s), the Power Controller times decide later hours.
  Home and awake never lowers rooms that need comfort (also in real time); Away (work) after the
  scheduled return keeps the house warm; Mode Away ignores the selector. On first start the
  selector takes the schedule's current state.

### Price
- Norgespris remaining this month: new sensor *Norgespris Remaining* (used, remaining, average per
  day, projected month total and the date the volume is expected to run out).

### Distribution diagnostics
- The distributor records **who lends to whom** (free headroom first, then idle reservations) and a
  summary (budget, reserved, lent, unused).
- PI regulator diagnostics per device (room temperature, target, error, P/I terms, offset,
  saturation, setpoint sent). The regulator state is now per device instead of per zone.

### Panel (super user) – one page per module
- **Overview** split into *Now & history* (KPIs, power per device last hour incl. "Other",
  phase currents and voltages last 24 h, consumption 3 days back / 3 days ahead) and *Plan*.
- **Price**: price split, 72 h price, Norgespris volume gauge and projection, grid tariff,
  Norgespris vs. spot.
- **Plan**: 72 h plan incl. forecasts, occupancy selector, 7-day occupancy schedule (home-office
  switches for today and tomorrow), **plan vs. actual** (7 days, stored by Power Controller).
- **Distribution**: live flow diagram grid → grid limiter → tariff limiter → overload acceptance →
  distribution → devices, with lending arrows, phases and the decision per device.
- "How this module works" diagrams on each page (also in the README).

### Object card
- 24 h strip now has an axis, units (kWh per hour), the setpoint line (°C) for heating/hot water
  and shows the value for the hour you tap or hover.
- Expandable **Regulator** section when an external room sensor controls the device.

### Configuration
- **Bug fix:** optional entity fields (e.g. the zone's window/door sensor) could not be left empty
  because they were given an empty default. All optional entity fields are now truly optional
  and can also be cleared again.
- The configure dialogs list the selected entities with their **full entity ID**.
- Optional phase voltage sensors (L1-L2, L2-L3, L3-L1) on the hub for the history charts.

### Documentation
- README rewritten around the three modules; technical block diagrams in `docs/img/`.
- 6 new tests (72 total).

## 2.6.1

### Validation fixes (hassfest / HACS)
- Translations: `EV Battery SoC Sensor [%]` → `(%)` (hassfest read `[%` as a combined
  translation) and the `{name}` placeholder in the delete-version text is no longer in quotes.
- `manifest.json`: correct repository links (`documentation`, new `issue_tracker`), codeowner
  `@Kjelljk`, version 2.6.1.
- Repository link in the object card's card-picker entry updated.
- Brand icon added: `custom_components/power_controller/brand/icon.png` (256 px) and
  `icon@2x.png` (512 px). Logo as SVG in `docs/logo/` (with background, transparent, square).

## 2.6.0 (draft)

### Object card for everyday dashboards (new)
- `custom:power-controller-object-card` – one card per device, designed after the owner's own
  template cards: header with icon, name and state line; Committed/Uncommitted badge (tap to toggle).
- New **distribution status line**: Running, Idle · capacity lent, Waiting (next start), Blocked,
  Shedding, Priority now, Manual – with live kW against granted kW.
- Committed: 24-hour plan strip, next action ("Next heat 03:00–06:00 to 22.0 °C", legionella,
  EV charging window, switch runtime), target controls (comfort/eco via the configured
  input_number/number entities, nominal hot-water temperature, required runtime, EV target %
  and ready-by time), *Priority now*, anti-cycling countdown.
- Uncommitted: full manual controls built from the entity's own attributes (HVAC modes,
  setpoint, presets, fan, swing, water-heater operation, on/off).
- Visual editor (entity pickers), stub config for the card picker, more-info on tap.
- Steppers are debounced (one service call after 0.7 s) with optimistic display.
- Loaded automatically via `add_extra_js_url` (cache-busted per version).

### Overview panel (new, admin only)
- Sidebar panel *Power Controller*: KPIs, 72-hour stacked plan with all-in price, spot and hour
  allowance, phases with overload-acceptance state, device table, occupancy with home-office
  toggles, Norgespris vs. spot, grid tariff and capacity steps.
- Tabs: *Devices* (all object cards) and *Priorities* (drag/arrow reordering → `set_priorities`).
- Data via new admin websocket command `power_controller/overview` (one JSON message, every 10 s).
- Everything uses Home Assistant theme variables only – custom themes are respected.

### Backend
- **Bug fix:** plans are solved at xx:59 with hour 0 = the current hour, but the real-time loop,
  setpoints and Away→Arriving used index 0 during the *next* hour (one hour late). New
  `plan_start` + `plan_idx()` select the right hour everywhere.
- New pure module `card_model.py` (status mapping, next action, 24 h windows) with tests.
- `sensor.pc_<device>_plan` attributes extended (single card contract): `name`, `ui_status`,
  `dist_reason`, `next_action`, `window_start`, `plan_24h`, `setpoint_24h`, `predicted_temp_24h`,
  `plan_start`, related `entities`, and per-type values (temperatures, SoC/target/finish-by,
  runtime). Full 72-hour arrays are kept.
- `manifest.json`: dependencies `frontend`, `http`, `panel_custom`, `websocket_api`.
- 7 new tests (66 total) incl. an HA-stub smoke test of the card contract and the panel feed.
  The JavaScript was exercised in Chromium with a mock `hass` (all actions, light/dark/custom themes,
  phone width) – not yet in a real Home Assistant.

## 2.5.0 (draft)

### Occupancy-based planning and home office
- New module `occupancy.py`: per 15 minutes `sleep`, `home_awake`, `away_work` or `home_office`
  from workday/day-off clock times, the holiday calendar, the workday sensor and home-office days.
- Heating devices get *Comfort temperature during*. A device's own schedule helper still wins.
- Hot water nominal temperature and the baseload follow occupancy.
- *Home Office Today/Tomorrow* switches, recurring weekdays (options flow), `set_home_office` service.
- Six time entities; sensor *Occupancy*. 8 new tests.

## 2.4.0 (draft)

### Shadow evaluation: Norgespris vs. spot
- New module `shadow.py`: second, non-actuating planner for spot + electricity support (or spot).
- Three ledgers per hour (actual, passive spot, optimised spot) with own capacity peaks.
- Carried shadow state (zone/tank offsets, EV balance, daily counters); EV settled at unplug;
  open balances valued at the current shadow price.
- Sensor *Norgespris Benefit This Month*, select *Shadow Comparison Model*, number *Shadow Extra
  Monthly Fee*, service `reset_shadow_evaluation`. 6 new tests.

## 2.3.0 (draft)

### Overload acceptance (new)
- New module `overload.py`: per-phase state machine (ok → accepting → limiting).
  - Small overloads are tolerated longer than large ones (default: 5 % for 10 min, 20 % for 2 min).
  - Then the limit ramps down to the rated current (10 min / 5 min).
  - At ≥ 1.5 × rated current the limit is applied immediately.
  - The budget refills faster the lower the load.
- While an overload is being accepted, nothing is cut, but no additional power is granted.
- Replaces the old "overload credit" counter, which used a fixed dt and was hard to tune.
- All parameters are configurable under *Sensors and general settings*; per-phase status is an
  attribute on the warning binary sensor.

### Project
- Project is English only (UI, code, docs). Norwegian translation removed.
- README, GitHub Actions (pytest, hassfest, HACS) and `.gitignore`.

## 2.2.0 (draft)

### Editable grid tariff (nothing hard-coded)
- New module `grid_tariff.py`: the tariff is a list of **price-list versions**, each with a
  valid-from date, so next year's prices can be entered in advance. The 72-hour plan switches
  version at midnight (e.g. 1 January).
- Each version has:
  - a default price for all hours not covered by a period
  - **price periods** with name, price, weekdays, hours (from–to, may cross midnight) and
    months (season). The first matching period wins; order is adjustable.
  - consumption tax + Enova fee
  - public holidays: "same as Sunday" or "normal weekday"
  - prices entered incl. or excl. VAT (converted automatically)
  - **capacity steps** (upper kW limit and monthly price, any number of steps) and whether
    hitting the limit exactly counts in the next step
- Editing: *Settings → Devices & services → Power Controller → Configure → Grid tariff*.
  Changes are stored on "Save and close", after which the integration reloads.
- Quick price changes from the dashboard: one `number` entity per period of the active version,
  plus "Grid Price Other Hours" and "Grid Energy Fee".
- New sensors: `sensor.power_controller_grid_tariff` (current energy charge + period; all
  periods and steps as attributes) and `sensor.power_controller_capacity_charge_this_month`.
- The capacity step selector gets its options from the active price list.
- Templates: "BKK 2026", "Day/night" and "Flat" – starting points only.

### Price model (works without Norgespris)
- New `select`: Norgespris / Spot + electricity support / Spot. Rates and volume caps editable.
- Spot price forecast for unknown hours: same weekday last week, scaled by today's level.
- Supplier mark-up can be entered.

### Planner
- MILP replaced by LP (HiGHS) with a time limit. 10 heaters + EV: < 1 s (previously minutes or hang).
- One shared temperature model per zone. The plan produces per-hour setpoints (pre-heating),
  not just comfort/eco.
- Water heater: tank model with sensor, daily energy quota without sensor, legionella in the
  cheapest 2-hour block.
- Independent fallback for all device types.

### Power and real-time control
- Cost-neutral hourly limit: uses today's peak and the 3rd-highest peak of other days.
- No capacity step-up before three distinct days exist.
- Unplanned loads no longer get "free" power.

### Robustness in Home Assistant
- All settings and runtime state survive a restart.
- `ConfigEntryNotReady` when the hub entry is not loaded yet.
- Service calls (OCPP, climate, switch) can no longer stop the control loop.
- Schedules are read per hour via `schedule.get_schedule`; weather forecast via `weather.get_forecasts`.

### Not done yet
- Lovelace cards and dashboard YAML are not yet updated to the new entity contract.
- Coordinator and entity platforms have not been run against a real Home Assistant
  (only syntax/name checks and the options flow with stubs).
