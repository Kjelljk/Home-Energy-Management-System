# 2.16.0 – checklist for the first run in Home Assistant

Tick each line after updating. If something fails: note the item and copy the log lines
(*Settings → System → Logs*, filter `power_controller`). Restart Home Assistant after the update and
hard-refresh the browser.

## Right after the update
- [ ] The integration loads without errors; the panel footer says 2.16.0.
- [ ] Configure → Sensors and general settings: the field *Presence state from your presence automation*
      is there; choose your input_text and save (no reload needed).

## Settings → Presence
- [ ] The page shows the entity, the text now and *Means: nothing* while no texts are listed.
- [ ] Add a text to Mode → Away and to Occupancy → Away (e.g. the value your automation writes when
      everyone leaves). Add texts for Home, Home and awake and Sleeping.
- [ ] While typing in a field, the recently seen texts are offered.
- [ ] Adding a text that is already under another choice of the same select moves it (message says so).
- [ ] Remove a text with × – it is gone after a page refresh too.
- [ ] *Auto change* off: change the input_text by hand → the page shows the new text, Mode and Occupancy
      do not change.
- [ ] *Auto change* on: the current text is applied at once (see *Last change from presence*).
- [ ] Change the input_text to an *away* text → Mode and Occupancy switch within seconds; heaters get
      their new setpoints within a minute.
- [ ] Change it to a *sleep* text → Occupancy Sleeping; bedrooms go to eco.
- [ ] Change Mode by hand, then change the text again → the text wins.
- [ ] Restart Home Assistant: the lists and the Auto change toggle are kept.
