"""Turn Home Assistant recorder history of the Omron sensors into readings.

The Omron integration (eigger/hass-omron) updates the systolic, diastolic,
pulse, flag and "measured at" entities together for every reading it pulls
from the cuff. Each new "measured at" state is therefore one reading; the
values are the latest state of each value entity at that moment.

On cuffs without a record counter (e.g. HEM-7188T1) a poll only surfaces the
newest reading, so this is everything Home Assistant ever saw. Where the
integration's ``omron_measurement`` event exists, those readings arrive here
too, as separate state changes.
"""
import bisect
import datetime as dt
import logging

log = logging.getLogger("blodtryck.collector")

# Suffix of the entity registry unique_id -> role. Unique ids look like
# "hem_7188t1_leo_1ff3_none_blood_pressure_systolic".
ROLE_SUFFIXES = {
    "measurement_timestamp": "measured_at",
    "blood_pressure_systolic": "sys",
    "blood_pressure_diastolic": "dia",
    "heart_rate": "bpm",
    "irregular_pulse": "irregular_pulse",
    "body_movement": "body_movement",
    "cuff_fit": "cuff_loose",  # problem class: on = cuff too loose
    "improper_position": "improper_position",
    "refresh_data": "refresh",  # button: poll the monitor now
}
VALUE_ROLES = ("sys", "dia", "bpm")
FLAG_ROLES = ("irregular_pulse", "body_movement", "cuff_loose", "improper_position")

# A cuff whose clock was never set counts from its factory epoch
# (2024-01-01 00:00 local). Anything before this, or later than Home
# Assistant received it, is not a real time.
CLOCK_EPOCH_LIMIT = dt.datetime(2024, 1, 2, tzinfo=dt.timezone.utc)
FUTURE_TOLERANCE = dt.timedelta(minutes=10)

# The value entities are written within milliseconds of "measured at", in
# either order; look this far past it for the matching values.
JOIN_TOLERANCE = dt.timedelta(seconds=5)

INVALID_STATES = ("unknown", "unavailable", "", None)


def map_entities(registry_entries, device_names):
    """Group omron entities by device into {device_id: {name, roles}}.

    Entities of per-user sub-entries are skipped: they duplicate the
    device's own sensors.
    """
    devices = {}
    for entry in registry_entries:
        if entry.get("platform") != "omron" or entry.get("disabled_by"):
            continue
        if entry.get("config_subentry_id"):
            continue
        unique_id = entry.get("unique_id") or ""
        role = next(
            (r for suffix, r in ROLE_SUFFIXES.items() if unique_id.endswith(suffix)),
            None,
        )
        device_id = entry.get("device_id")
        if not role or not device_id:
            continue
        dev = devices.setdefault(
            device_id, {"name": device_names.get(device_id) or "Omron", "roles": {}}
        )
        dev["roles"].setdefault(role, entry["entity_id"])
    # Only devices that can produce a reading
    return {
        dev_id: dev
        for dev_id, dev in devices.items()
        if all(r in dev["roles"] for r in ("measured_at", "sys", "dia"))
    }


def parse_time(value):
    if not value or value in INVALID_STATES:
        return None
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc)


def iso(moment):
    """Fixed-width UTC string, so stored times sort and compare as text."""
    return moment.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _number(value):
    if value in INVALID_STATES:
        return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


def _flag(value):
    if value == "on":
        return 1
    if value == "off":
        return 0
    return None


class _Series:
    """States of one entity, searchable by time."""

    def __init__(self, rows):
        pairs = []
        for row in rows or ():
            changed = parse_time(row.get("last_changed") or row.get("last_updated"))
            if changed is not None:
                pairs.append((changed, row.get("state")))
        pairs.sort(key=lambda p: p[0])
        self.times = [p[0] for p in pairs]
        self.states = [p[1] for p in pairs]

    def at(self, moment):
        """Latest state at or before ``moment``."""
        i = bisect.bisect_right(self.times, moment)
        return self.states[i - 1] if i else None


def build_readings(device_id, device, history):
    """Readings for one device from {entity_id: [state rows]}."""
    roles = device["roles"]
    series = {role: _Series(history.get(eid)) for role, eid in roles.items()}
    stamps = series["measured_at"]
    readings = []
    seen = set()
    for received, state in zip(stamps.times, stamps.states):
        device_time = parse_time(state)
        if device_time is None or device_time in seen:
            continue
        look = received + JOIN_TOLERANCE
        values = {role: _number(series[role].at(look)) for role in VALUE_ROLES if role in series}
        if values.get("sys") is None or values.get("dia") is None:
            continue
        seen.add(device_time)
        clock_ok = (
            device_time >= CLOCK_EPOCH_LIMIT
            and device_time <= received + FUTURE_TOLERANCE
        )
        reading = {
            "device_id": device_id,
            "device_name": device["name"],
            "device_time": iso(device_time),
            "received_at": iso(received),
            "clock_ok": int(clock_ok),
            "sys": values["sys"],
            "dia": values["dia"],
            "bpm": values.get("bpm"),
        }
        for role in FLAG_ROLES:
            reading[role] = _flag(series[role].at(look)) if role in series else None
        readings.append(reading)
    return readings
