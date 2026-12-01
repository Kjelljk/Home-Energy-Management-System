# 2.19.0 – checklist for the first run in Home Assistant

Restart Home Assistant after the update and hard-refresh the browser. If something fails: note the item
and copy the log lines (*Settings → System → Logs*, filter `power_controller`).

## Right after the update
- [ ] The integration loads without errors; the panel footer says 2.19.0.
- [ ] Configure → Sensors and general settings: the optional *Spot price forecast sensor* field is there.

## Spot forecast (#22)
- [ ] Price page → *All-in price · 72 h*: the hint says from when the prices are forecast; the tooltip of a
      forecast hour says "Spot incl. VAT · forecast".
- [ ] The forecast day ahead has a sensible daily shape (dearer in the day, cheaper at night) and a level
      near today's prices – not a copy of last week.
- [ ] The day after a forecast day: the hint shows "average error … øre/kWh incl. VAT, last 1 days".

## Step advice (#21)
- [ ] Settings → Prices → Grid prices: the card *Is a higher step worth it?* After 14:00 (or *Check now*)
      it shows a verdict, the extra capacity charge, the saving per day / rest of month, EV kWh missing and
      rooms too cold with each step.
- [ ] *Check now* updates the card within a few seconds (log: "Step advice: …").
- [ ] When the verdict is *Worth it*: a notification with **Accept** arrives (at most once a day). Accept
      → the step in use goes up for this month only (next month starts at your selected step again).
- [ ] With a pending step (the month's peaks already higher) the card says *Approval needed* and no extra
      advice notification is sent.
