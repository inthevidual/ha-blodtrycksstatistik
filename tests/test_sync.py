"""ha.sync() end to end with HA's REST and websocket calls stubbed."""
import os, sys, tempfile, urllib.parse
HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "blodtrycksstatistik", "app"))
sys.path.insert(0, HERE)
os.environ["BLODTRYCK_DB"] = os.path.join(tempfile.mkdtemp(), "s.sqlite3")
os.environ["HA_URL"] = "http://ha.test:8123"
os.environ["HA_TOKEN"] = "x"
import db, ha  # noqa: E402
from test_core import REGISTRY, HISTORY, DEV  # noqa: E402

calls = []

def fake_get(path):
    calls.append(path)
    assert path.startswith("/history/period/")
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(path).query, keep_blank_values=True)
    assert q["significant_changes_only"] == ["0"] and "no_attributes" in q
    ids = q["filter_entity_id"][0].split(",")
    return [[{"entity_id": e, **row} for row in HISTORY[e]] for e in ids if e in HISTORY]

def fake_ws(*commands):
    assert [c["type"] for c in commands] == ["config/entity_registry/list", "config/device_registry/list"]
    return [REGISTRY, [{"id": DEV, "name": "Omron", "name_by_user": None}]]

ha._get = fake_get
ha._ws = fake_ws
db.init()
assert ha.sync(full=True) == 3
assert ha.sync() == 0  # second pass: overlap window, nothing new
assert ha.status.last_error is None and ha.status.devices
assert "%2B00%3A00" in calls[0]  # start time's "+" survives the URL
assert all("button." not in c for c in calls)  # the button has no history to read

# fetch: the press reaches HA, and an unresponsive monitor is reported
import urllib.error  # noqa: E402
pressed = []
def fake_post(path, payload):
    pressed.append((path, payload))
    return []
ha._post = fake_post
ha.FETCH_WAIT = 0
r = ha.fetch_from_device()
assert pressed == [("/services/button/press", {"entity_id": "button.huset_omron_uppdatera_data"})]
assert r == {"new": 0, "error": None}
def failing_post(path, payload):
    raise urllib.error.HTTPError(path, 500, "err", {}, None)
ha._post = failing_post
assert ha.fetch_from_device()["error"] == "device_unreachable"
print("sync ok:", len(db.readings()), "readings;", len(calls), "history calls")
