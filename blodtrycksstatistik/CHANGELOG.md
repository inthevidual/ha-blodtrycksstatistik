# Changelog

## 0.1.0

- First version: reading log from the Omron integration, date-range list,
  hide/unhide, Excel export with summary sheet, ACC/AHA or ESC/ESH
  classification.

## 0.1.1

- "Hämta senaste" button: asks the monitor for its newest reading through the
  Omron integration's refresh button and shows it as soon as it lands.
- Syncs every 30 seconds instead of two minutes; the open page picks up new
  readings by itself.
- Shorter title on narrow screens.

## 0.1.2

- Fix: a browser that had opened an earlier version could keep running its
  cached script after an update. Assets are now versioned and revalidated.
