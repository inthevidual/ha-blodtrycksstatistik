"""Collector, db and export against history captured from a real install."""
import datetime as dt
import io
import os
import sys
import tempfile
import zipfile
from zoneinfo import ZoneInfo

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "blodtrycksstatistik", "app"))
os.environ["BLODTRYCK_DB"] = os.path.join(tempfile.mkdtemp(), "t.sqlite3")

import categories  # noqa: E402
import collector  # noqa: E402
import db  # noqa: E402
import export  # noqa: E402

DEV = "0123456789abcdef0123456789abcdef"
REGISTRY = [
    {"entity_id": "sensor.huset_omron_systoliskt", "platform": "omron", "device_id": DEV,
     "unique_id": "hem_7188t1_leo_abcd_none_blood_pressure_systolic"},
    {"entity_id": "sensor.huset_omron_diastoliskt", "platform": "omron", "device_id": DEV,
     "unique_id": "hem_7188t1_leo_abcd_none_blood_pressure_diastolic"},
    {"entity_id": "sensor.huset_omron_puls", "platform": "omron", "device_id": DEV,
     "unique_id": "hem_7188t1_leo_abcd_none_heart_rate"},
    {"entity_id": "sensor.huset_omron_matt_klockan", "platform": "omron", "device_id": DEV,
     "unique_id": "hem_7188t1_leo_abcd_none_measurement_timestamp"},
    {"entity_id": "binary_sensor.huset_omron_manschettpassning", "platform": "omron",
     "device_id": DEV, "unique_id": "hem_7188t1_leo_abcd_none_cuff_fit"},
    {"entity_id": "binary_sensor.huset_omron_oregelbunden_puls", "platform": "omron",
     "device_id": DEV, "unique_id": "hem_7188t1_leo_abcd_none_irregular_pulse"},
    {"entity_id": "sensor.huset_omron_pulstryck", "platform": "omron", "device_id": DEV,
     "unique_id": "hem_7188t1_leo_abcd_none_pulse_pressure"},
    {"entity_id": "button.huset_omron_uppdatera_data", "platform": "omron", "device_id": DEV,
     "unique_id": "hem_7188t1_leo_abcd_none_refresh_data"},
    {"entity_id": "sensor.other", "platform": "hue", "device_id": "x", "unique_id": "heart_rate"},
]


def rows(*pairs):
    return [{"state": s, "last_changed": t} for s, t in pairs]


# Synthetic values, recorder timing as on a real install (local +01:00), as returned by the recorder
HISTORY = {
    "sensor.huset_omron_systoliskt": rows(
        ("unknown", "2026-03-14T23:50:43.455939+01:00"),
        ("118", "2026-03-14T23:50:48.305539+01:00"),
        ("118", "2026-03-14T23:50:56.758049+01:00"),
        ("136", "2026-03-14T23:55:21.624713+01:00"),
        ("124", "2026-03-15T00:00:16.997793+01:00"),
    ),
    "sensor.huset_omron_diastoliskt": rows(
        ("unknown", "2026-03-14T23:50:43.456450+01:00"),
        ("72", "2026-03-14T23:50:48.305601+01:00"),
        ("72", "2026-03-14T23:50:56.758663+01:00"),
        ("84", "2026-03-14T23:55:21.624767+01:00"),
        ("78", "2026-03-15T00:00:16.997881+01:00"),
    ),
    "sensor.huset_omron_puls": rows(
        ("unknown", "2026-03-14T23:50:43.456952+01:00"),
        ("64", "2026-03-14T23:50:48.305655+01:00"),
        ("64", "2026-03-14T23:50:56.759230+01:00"),
        ("66", "2026-03-14T23:55:21.624807+01:00"),
        ("61", "2026-03-15T00:00:16.997946+01:00"),
    ),
    "sensor.huset_omron_matt_klockan": rows(
        ("unknown", "2026-03-14T23:50:43.460328+01:00"),
        ("2023-12-31T23:00:59+00:00", "2026-03-14T23:50:48.305964+01:00"),
        ("2023-12-31T23:00:59+00:00", "2026-03-14T23:50:56.762489+01:00"),
        ("2026-03-14T22:54:13+00:00", "2026-03-14T23:55:21.625070+01:00"),
        ("2026-03-14T22:59:53+00:00", "2026-03-15T00:00:16.998279+01:00"),
    ),
    "binary_sensor.huset_omron_manschettpassning": rows(
        ("off", "2026-03-14T23:50:43.5+01:00"),
        ("on", "2026-03-14T23:55:21.6251+01:00"),
        ("off", "2026-03-15T00:00:16.9983+01:00"),
    ),
    "binary_sensor.huset_omron_oregelbunden_puls": rows(("off", "2026-03-14T23:50:43.5+01:00")),
}


def test_map_entities():
    devices = collector.map_entities(REGISTRY, {DEV: "Omron"})
    assert list(devices) == [DEV]
    roles = devices[DEV]["roles"]
    assert roles["sys"] == "sensor.huset_omron_systoliskt"
    assert roles["cuff_loose"] == "binary_sensor.huset_omron_manschettpassning"
    assert "pulse_pressure" not in roles.values()
    assert roles["refresh"] == "button.huset_omron_uppdatera_data"


def test_build_readings():
    devices = collector.map_entities(REGISTRY, {DEV: "Omron"})
    readings = collector.build_readings(DEV, devices[DEV], HISTORY)
    assert [(r["sys"], r["dia"], r["bpm"]) for r in readings] == [
        (118, 72, 64), (136, 84, 66), (124, 78, 61)
    ]
    first, second, third = readings
    assert first["clock_ok"] == 0  # cuff clock at its 2024-01-01 epoch
    assert second["clock_ok"] == 1 and third["clock_ok"] == 1
    assert second["device_time"] == "2026-03-14T22:54:13.000000Z"
    assert second["cuff_loose"] == 1 and third["cuff_loose"] == 0
    assert all(r["body_movement"] is None for r in readings)  # entity not mapped
    return readings


def test_db_roundtrip_and_dedupe():
    db.init()
    readings = test_build_readings()
    assert db.insert_readings(readings) == 3
    assert db.insert_readings(readings) == 0  # replayed history adds nothing
    stored = db.readings()
    # the unset-clock reading sorts by when HA got it
    assert stored[0]["taken_at"] == "2026-03-14T22:50:48.305964Z"
    db.set_hidden(stored[0]["id"], True)
    assert len(db.readings(include_hidden=False)) == 2
    db.set_hidden(stored[0]["id"], False)


def test_categories():
    assert categories.classify("acc_aha", 130, 75) == "stage1"
    assert categories.classify("acc_aha", 125, 79) == "elevated"
    assert categories.classify("acc_aha", 119, 80) == "stage1"
    assert categories.classify("acc_aha", 181, 70) == "crisis"
    assert categories.classify("esc_esh", 130, 75) == "high_normal"
    assert categories.classify("esc_esh", 125, 82) == "normal"
    assert categories.classify("esc_esh", 150, 70) == "grade1"
    assert categories.classify("none", 150, 70) is None


def test_export_has_cached_values(path=None):
    db.init()
    zone = ZoneInfo("Europe/Stockholm")
    data, name = export.build(
        db.readings(include_hidden=False), dt.date(2026, 3, 14), dt.date(2026, 3, 15),
        "sv", "acc_aha", zone, now=dt.datetime(2026, 3, 15, 1, 45, tzinfo=zone),
    )
    assert name == "Blodtryck 2026-03-14 – 2026-03-15.xlsx"
    if path:
        open(path, "wb").write(data)
    sheet = zipfile.ZipFile(io.BytesIO(data)).read("xl/worksheets/sheet1.xml").decode()
    assert "<f>D5-E5</f><v>46</v>" in sheet  # 111-61, cached for previewers
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(data), data_only=True)
    ws = wb["Mätningar"]
    assert ws["D6"].value == 136 and ws["H6"].value == 101  # MAP 84+52/3=101.3
    assert ws["I6"].value == "Hypertoni steg 1" and ws["I7"].value == "Förhöjt"
    assert "Manschetten satt för löst" in ws["J6"].value
    assert "klocka" in ws["J5"].value
    summary = wb["Sammanfattning"]
    assert summary["B4"].value == 3
    return data


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    test_export_has_cached_values(sys.argv[1] if len(sys.argv) > 1 else "/tmp/blodtryck.xlsx")
