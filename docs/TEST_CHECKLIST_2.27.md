# 2.27.0 – checklist

Restart Home Assistant after the update and hard-refresh the browser.

## Unlikely hourly value after a meter outage
- [ ] After a real outage with a high hour: the Overview shows *UNLIKELY HOURLY VALUE*, and a notification comes about 10 minutes after the hour. No higher step is proposed.
- [ ] *Value is wrong*: the banner goes away; *Settings → Prices → Grid prices → Daily peaks this month* shows the hour as *wrong – not counted*.
- [ ] *Change answer* → *Value is correct*: the day's peak is the hour's value. A higher step is proposed only if the top-3 average is above the step in use.
- [ ] A normal restart of Home Assistant gives no question.

## Acknowledge
- [ ] Make a heater or its switch unavailable for more than 30 minutes: the message has *Acknowledge* and *Ignore today*.
- [ ] Press *Acknowledge*: no new message the next hours, nor after a restart. *Settings → Notifications → Active now* shows *Acknowledged*.
- [ ] Bring the device back: *Device reporting again*. Make it unavailable again: a new message.
- [ ] *Acknowledge* and *Undo* under *Active now* work.

## Legionella symbol
- [ ] The water heater's card shows a green shield when the last cycle (or two hours at 70 °C) is less than 7 days old; the tooltip shows when.
