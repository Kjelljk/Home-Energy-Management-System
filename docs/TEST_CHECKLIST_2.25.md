# 2.25.0 – checklist

Restart Home Assistant after the update and hard-refresh the browser (the panel and the font are cached).

## Menu and header
- [ ] Wide screen: the pages are in the menu on the left; the current page is marked. Settings opens its sections under it; each section opens and the title says e.g. "Settings · Presence".
- [ ] *Collapse* shrinks the menu to icons and *Expand* brings it back; the choice is kept after a reload. Collapsed: Settings shows its sections as a bar on the page.
- [ ] Phone: no left menu; a bottom bar with Overview, Price, Plan, Devices, More. *More* opens Distribution, Reports, Settings; tapping outside closes it. Settings shows its sections as a bar on the page.
- [ ] The Home Assistant menu button (when HA's sidebar is hidden or on a phone) opens HA's sidebar.
- [ ] Header: date and time, page title and summary. The status line shows the price model and the plan time; *SAFE MODE* / step approval / step accepted appear when they apply.

## Occupancy and Mode from the header
- [ ] *Occupancy* opens a menu with the three choices and their explanation, "Schedule says … · effective now …". Choosing one changes the select (Settings → General shows the same) and the plan is made again.
- [ ] Mode *Away*: the Occupancy button is faded and the menu says it is ignored.
- [ ] *Mode* opens Home / Away / Arriving with explanations and the Departure / Arrival fields. Setting Arrival with Mode Away → the button reads "Away · back <day> <time>"; *Clear* empties the time.
- [ ] Escape or a click outside closes the menus; the 10-s update does not close a menu or wipe a time being typed.

## Look and appearance
- [ ] Settings → General → Appearance: Style *Nordic* (default) – warm light page, Inter font, KPI tiles as one panel with thin lines, all tile texts as before (sources, warnings, the grid dot and its colours).
- [ ] Light or dark: *Auto* follows Home Assistant's dark mode (switch it in your HA profile); *Light* / *Dark* fixed. Kept after a reload.
- [ ] Style *Home Assistant theme*: colours, cards and font from the HA theme; *Light or dark* is greyed out and the panel follows the theme's dark mode.
- [ ] Charts in light and dark: device colours, phases (L1 / L2 / L3 and the three voltages), measured, forecast (amber), report categories and the live flow are clear and easy to tell apart.
- [ ] Devices page: the object cards follow the chosen style.
- [ ] Clicking a tile value, a legend entry or a live value still opens Home Assistant's history.

## Database size
- [ ] Developer tools → States: `sensor.pc_<device>_plan` still has all its attributes; the cards and the panel work as before.
- [ ] History of a plan sensor shows the state (kW); its attributes are not in the recorder (e.g. the `states_meta` / `state_attributes` rows for it stay small). Optional: `recorder.purge` with `repack: true` and compare the database file size.

## Bedroom select
- [ ] Set a bedroom to *Sleeping*, then the house to *Sleeping*: the bedroom stays *Sleeping*. Wake the house: the bedroom still says *Sleeping* (kept cool) until you choose *Follow the house* or an automation does.

## Booking calendar (second house – or test with a local calendar)
- [ ] Without a booking calendar: Mode, Arrival and Departure behave exactly as before; Settings → Presence shows no booking card.
- [ ] Choose a local calendar on the hub; add a stay tomorrow 15:00–Sunday 11:00. Within 5 min: Mode Away, Arrival = tomorrow 15:00; the plan heats up before 15:00 (Plan page).
- [ ] At 15:00: Mode Home, Departure = Sunday 11:00. At 11:00 Sunday: Mode Away, Arrival = the next stay (or empty).
- [ ] Two stays 4 h apart: in the gap the occupancy is *Away at work* (eco), Mode stays Home, and the house is warm at the second arrival.
- [ ] An all-day event: stay 12:00 on its first day to 16:00 on its last day.
- [ ] Set Mode by hand during a stay: it stays until the next arrival or departure; the booking card says *Changed by hand*.
- [ ] The Mode menu in the header shows the next stay.

## Pipe heating
- [ ] Add a *Pipe heating* object (switch, 0.2 kW, no pipe sensor). The card shows hours per day at the effective temperature; the plan has 15-minute blocks spread over the day (2 h → 8 blocks at about 0 °C).
- [ ] Set most switchings per day to 8: the blocks become fewer and longer.
- [ ] Add a pipe temperature sensor: the card says *Thermostat*; the cable goes on below 2 °C and off above 5 °C; the switchings are counted on the card.
- [ ] Pipe below the critical temperature while the cable is held off (e.g. the capacity step has no room): the notification *Water pipe near freezing* after 5 minutes; *back to normal* when it is on again.
- [ ] Devices page: a *Frost protection* group; Reports: a *Frost protection* category.

## Presence – automatic change
- [ ] Settings → Presence shows *Manual / Presence input / Follow the schedule*. An existing *Auto change on* shows as *Presence input* after the update.
- [ ] *Follow the schedule*: Occupancy is set to the schedule's state at once, and again at the next change in the house schedule (e.g. bedtime → Sleeping, wake-up → Home and awake).
- [ ] Set Occupancy by hand: it stays until the next change in the schedule.
- [ ] *Manual*: Occupancy is no longer changed automatically.

## Grid system
- [ ] Existing installation: *Configure → Sensors and general settings* shows *Grid system: 230 V IT, three-phase*; saving without L2 or L3 shows *A three-phase grid needs the current sensors for L1, L2 and L3*.
- [ ] Single-phase (new location): only L1 current set; Overview and Distribution show L1 and L2 (the same current), no L3; the live flow and overload acceptance list L1 and L2 only.
- [ ] Single-phase: adding a device offers only the phase pair L1-L2; an EV / heater is limited by the main fuse on L1-L2.

# 2.25.1

## Doors and windows
- [ ] Settings → Learned models → Doors and windows: every door / window sensor is listed with name, area, entity id and open / closed; the ones in use first.
- [ ] Search by part of a name, an area or an entity id; *In use* / *Not used* filter; *Also other binary sensors* adds sensors without the door/window type.
- [ ] Set a sensor to *Outdoor window / door of* a zone and save: the zone's own settings (Configure on the zone) show it too. Untick *Eco hold when open* and save: it stays unticked after a reload.
- [ ] *Door between two zones* without two different zones: Save says which sensor needs zones. With zones: saved, and the thermal model card shows the inner door.
- [ ] An edit is not lost by the 10-s update; *Undo changes* restores the saved state.

## Overview
- [ ] The tiles fit in one row on a wide screen (two or three rows on a tablet, one column on a phone) and every text is still there.
- [ ] With a booking calendar: *Arrivals, stays & departures* shows the stay now / next / later, gaps kept at eco and empty periods, with the time left. Without a calendar: the Departure / Arrival times when set; hidden with nothing planned.

## House card
- [ ] *Add card → Power Controller house* shows the card; it also works for a non-admin user.
- [ ] Mode buttons change the Mode select; Occupancy buttons change the Occupancy select (greyed out while Away).
- [ ] Departure / Arrival: setting a time updates the datetime entity; *Clear* empties it.
- [ ] With a booking calendar: Bookings lists the stays like the Overview; the hint says *follows the booking calendar* or *changed by hand*.
- [ ] Plan: total kWh / NOK, kWh per category, the occupancy strip and *Next* match the panel's plan.

## Header and object card
- [ ] Phone: the Occupancy and Mode menus open right under the header, fully visible.
- [ ] No *Price model* / *Plan* pill; the date line ends with *· Plan hh:mm · solver n ms*.
- [ ] EV card: current limit, target SoC and *Ready by* are shown without opening *Details*.

# 2.25.2

## Booking calendar
- [ ] Booking calendar: a booking 2–4 weeks ahead is listed on the Overview, the house card and Settings → Presence within 5 minutes; with no stay now, the Arrival time is that booking's start.


# 2.25.3

## House card
- [ ] No *House* heading; with `title` set in the editor the heading is shown.
- [ ] *What is going on now* shows the same text as the Power Controller Status sensor (alarms in red); hidden when the sensor is empty.
- [ ] Mode *Away* shows a locked house, Occupancy *Away* a house with an arrow out.
- [ ] Arrival (first) and Departure are under Bookings, with the time left; setting and *Clear* work.
- [ ] Visual editor: every switch and the title change the card at once; the YAML only lists the options that differ from the default.

# 2.25.4

## House card
- [ ] The Mode *Away* button shows a locked-house icon (and the Occupancy line while Away).

## Mode and Occupancy on the panel
- [ ] Settings → General → Appearance: *Menus in the header* Mode / Occupancy each hide and show their header menu on every page.
- [ ] *Buttons on the Overview* Mode: buttons with Arrival / Departure at the top of the Overview, and no Mode menu in the header there (other pages keep it). The same for Occupancy (disabled while Away).
- [ ] The choices survive a restart and are the same in another browser / for another admin user.
- [ ] Typing a time in the Overview's Arrival field is not lost by the 10-s update.

# 2.25.5

## Mode and Occupancy buttons
- [ ] The Overview buttons are under the tiles and above *Arrivals, stays & departures*.
- [ ] With *Buttons on the Overview* Mode on, no Mode menu in the header on any page (Price, Plan, Settings …); the same for Occupancy. Turning the buttons off brings the menu back (if *Menus in the header* is on).

# 2.25.6

## Booking calendar: follow the calendar again
- [ ] With a booking calendar, change Mode by hand: *Changed by hand* and **Follow the calendar again** appear on the Overview buttons, in the header's Mode menu, in Settings → Presence and on the house card.
- [ ] Press it: Mode / Arrival / Departure are set from the calendar at once (Away with the next arrival, or Home with the departure during a stay); the button disappears and *Follows the booking calendar* is shown.
- [ ] Developer tools → Actions: `power_controller.booking_release` does the same; without a booking calendar it gives an error message.
- [ ] A non-admin user can press the button on the house card.

## Overview tiles
- [ ] The coloured bars (This hour, Capacity step, Norgespris left …) are on one line across a row of tiles, also on the Price page and on a narrow screen.

## Text size
- [ ] The small text (tile labels and subtitles, chart axes, chips, Settings field notes) is easier to read; nothing overlaps or wraps badly – check the tiles, the plan and price charts, the capacity-step ladder, the header menus and a phone.

# 2.25.7

## Booking calendar
- [ ] No stay now, next stay in a week: Mode Away, Arrival = its start and Departure = its end (panel, house card, the datetime entities).
- [ ] Move only the next stay's end in the calendar: the Departure time follows within 5 minutes.
- [ ] At the arrival Mode turns Home and the Departure time stays at the stay's end.
