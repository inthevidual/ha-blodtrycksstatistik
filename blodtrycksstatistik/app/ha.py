"""Home Assistant access through the Supervisor: config, registries, history.

Outside the add-on, set HA_URL (e.g. http://homeassistant.local:8123) and
HA_TOKEN (a long-lived access token) to run against a real instance.
"""
import datetime as dt
import json
import logging
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import collector
import db

log = logging.getLogger("blodtryck.ha")

TIMEOUT = 30
SYNC_INTERVAL = 30  # seconds between history reconciles
FIRST_SYNC_LOOKBACK = dt.timedelta(days=60)  # recorder keeps 10 days by default
OVERLAP = dt.timedelta(minutes=30)
REGISTRY_REFRESH = 3600

SUPPORTED_LANGUAGES = ("sv", "en")


def _base():
    if os.environ.get("SUPERVISOR_TOKEN"):
        return "http://supervisor/core", os.environ["SUPERVISOR_TOKEN"]
    if os.environ.get("HA_URL") and os.environ.get("HA_TOKEN"):
        return os.environ["HA_URL"].rstrip("/"), os.environ["HA_TOKEN"]
    return None, None


def available():
    return _base()[0] is not None


def _get(path):
    base, token = _base()
    if not base:
        return None
    req = urllib.request.Request(
        base + "/api" + path, headers={"Authorization": f"Bearer {token}"}
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return json.load(resp)


def _post(path, payload):
    base, token = _base()
    if not base:
        return None
    req = urllib.request.Request(
        base + "/api" + path,
        method="POST",
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=90) as resp:
        return json.load(resp)


def _ws(*commands):
    """Run commands over one websocket session; return their results."""
    import websocket  # websocket-client

    base, token = _base()
    url = base.replace("http", "ws", 1) + (
        "/websocket" if base.endswith("/core") else "/api/websocket"
    )
    conn = websocket.create_connection(url, timeout=TIMEOUT)
    try:
        json.loads(conn.recv())  # auth_required
        conn.send(json.dumps({"type": "auth", "access_token": token}))
        auth = json.loads(conn.recv())
        if auth.get("type") != "auth_ok":
            raise RuntimeError(f"websocket auth failed: {auth.get('message')}")
        results = []
        for i, command in enumerate(commands, start=1):
            conn.send(json.dumps({"id": i, **command}))
            while True:
                msg = json.loads(conn.recv())
                if msg.get("id") == i and msg.get("type") == "result":
                    break
            if not msg.get("success"):
                raise RuntimeError(f"{command['type']}: {msg.get('error')}")
            results.append(msg["result"])
        return results
    finally:
        conn.close()


class Status:
    """What the UI shows about the link to Home Assistant."""

    def __init__(self):
        self.lock = threading.Lock()
        self.last_sync = None
        self.last_error = None
        self.devices = {}
        self.devices_at = 0
        self.time_zone = os.environ.get("TZ") or "UTC"
        self.language = "sv"

    def snapshot(self):
        return {
            "connected": available(),
            "last_sync": self.last_sync,
            "last_error": self.last_error,
            "devices": [
                {"id": dev_id, "name": dev["name"], "entities": dev["roles"]}
                for dev_id, dev in self.devices.items()
            ],
        }


status = Status()
_sync_lock = threading.Lock()


def load_config():
    """Language and time zone from Home Assistant."""
    override = os.environ.get("BLODTRYCK_LANG")
    try:
        config = _get("/config") or {}
    except (urllib.error.URLError, OSError, ValueError) as e:
        log.warning("could not read HA config: %s", e)
        config = {}
    lang = (override or config.get("language") or "sv").split("-")[0].lower()
    status.language = lang if lang in SUPPORTED_LANGUAGES else "en"
    if config.get("time_zone"):
        status.time_zone = config["time_zone"]


def discover(force=False):
    if not force and status.devices and time.time() - status.devices_at < REGISTRY_REFRESH:
        return status.devices
    entities, devices = _ws(
        {"type": "config/entity_registry/list"},
        {"type": "config/device_registry/list"},
    )
    names = {d["id"]: d.get("name_by_user") or d.get("name") for d in devices}
    found = collector.map_entities(entities, names)
    if found != status.devices:
        log.info(
            "Omron devices: %s",
            ", ".join(f"{d['name']} ({len(d['roles'])} entities)" for d in found.values())
            or "none",
        )
    status.devices = found
    status.devices_at = time.time()
    return found


def _history(entity_ids, start, end):
    query = urllib.parse.urlencode(
        {
            "filter_entity_id": ",".join(entity_ids),
            "end_time": end.isoformat(),
            "no_attributes": "",
            "significant_changes_only": "0",
        }
    )
    path = f"/history/period/{urllib.parse.quote(start.isoformat())}?{query}"
    result = _get(path) or []
    by_entity = {}
    for rows in result:
        if rows:
            by_entity[rows[0]["entity_id"]] = rows
    return by_entity


def sync(full=False):
    """Pull recorder history since the last sync into the database.

    Returns the number of new readings.
    """
    if not available():
        return 0
    with _sync_lock:
        now = dt.datetime.now(dt.timezone.utc)
        last = db.get_setting("synced_until")
        if full or not last:
            start = now - FIRST_SYNC_LOOKBACK
        else:
            start = collector.parse_time(last) - OVERLAP
        try:
            devices = discover(force=full)
            new = 0
            for dev_id, dev in devices.items():
                history = _history(
                    [e for r, e in dev["roles"].items() if r != "refresh"], start, now
                )
                new += db.insert_readings(collector.build_readings(dev_id, dev, history))
            db.set_setting("synced_until", collector.iso(now))
            with status.lock:
                status.last_sync = collector.iso(now)
                status.last_error = None
            if new:
                log.info("stored %d new reading(s)", new)
            return new
        except Exception as e:  # keep the loop alive; show it in the UI
            log.warning("sync failed: %s", e)
            with status.lock:
                status.last_error = str(e)
            return 0


FETCH_WAIT = 20  # seconds to wait for a polled reading to reach the recorder


def fetch_from_device():
    """Press the integration's refresh button(s), then sync until a reading lands.

    Returns {"new": n, "error": str|None}.
    """
    if not available():
        return {"new": 0, "error": "no_connection"}
    try:
        devices = discover()
    except Exception as e:
        return {"new": 0, "error": str(e)}
    buttons = [d["roles"]["refresh"] for d in devices.values() if "refresh" in d["roles"]]
    error = None
    for entity_id in buttons:
        try:
            _post("/services/button/press", {"entity_id": entity_id})
        except urllib.error.HTTPError as e:
            # The integration raises when the monitor does not answer
            error = "device_unreachable" if e.code in (400, 500) else str(e)
        except (urllib.error.URLError, OSError, ValueError) as e:
            error = str(e)
    new = sync()
    deadline = time.time() + (FETCH_WAIT if not error else 0)
    while not new and time.time() < deadline:
        time.sleep(2)
        new = sync()
    return {"new": new, "error": error if not new else None}


def start_sync_loop():
    if not available():
        log.info("no Home Assistant connection configured; sync disabled")
        return

    def loop():
        sync(full=True)
        while True:
            time.sleep(SYNC_INTERVAL)
            sync()

    threading.Thread(target=loop, name="sync", daemon=True).start()
