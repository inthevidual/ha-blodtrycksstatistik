# Blodtrycksstatistik

## What it does

- Finds every blood pressure monitor set up with the
  [Omron integration](https://github.com/eigger/hass-omron) (eigger/hass-omron).
- Every 30 seconds, reads the recorder history of the monitor's sensors and
  stores each new reading in its own SQLite database (`/data`, included in
  Home Assistant backups). Home Assistant's own history is purged after 10
  days by default and its long-term statistics are hourly averages, so this
  is what keeps individual readings for good.
- Lists readings by day for a chosen period (7/30/90 days, this or last
  month, this year, everything, or any dates).
- **Download Excel** gives one reading per row: date, weekday, time,
  systolic, diastolic, pulse, pulse pressure, mean arterial pressure,
  classification and notes (irregular heartbeat, body movement, loose cuff,
  wrong position). A second sheet summarises the period: mean, standard
  deviation, lowest and highest of every value, counts per classification
  and per-day averages. Derived values are live Excel formulas, with their
  results also stored so the file reads correctly in previewers.
- **Hämta senaste** asks the monitor for its newest reading right away (it
  presses the integration's *Refresh data* button) and shows it when it
  arrives. The monitor has to be awake and within Bluetooth range.
- Readings can be hidden (the eye button), which leaves them out of the
  list totals and the export. Nothing is deleted.

## Notes

- **Only what Home Assistant saw is stored.** On monitors without a record
  counter (for example HEM-7188T1 / X2+ / M2+) the integration surfaces only
  the newest reading per Bluetooth poll; readings taken out of Bluetooth range
  and overwritten in between are not seen. On monitors that support it, turn
  on *Publish every measurement stored since the last poll* in the
  integration's options and those readings are stored too.
- When the app is first started it imports whatever the recorder still has
  (10 days by default).
- A reading whose monitor clock had not been set (it reports a time around
  1 January 2024) is stored with the time Home Assistant received it and
  marked in the notes.
- Classification is per single reading, using ACC/AHA 2017 by default;
  ESC/ESH 2018 or none can be chosen under Settings. These thresholds are for
  office measurement; home measurement is commonly assessed against
  135/85 mmHg.
- The interface follows Home Assistant's language (Swedish or English) and
  theme.
