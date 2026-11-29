"""Blodtrycksstatistik: Omron readings from Home Assistant, exported to Excel."""
import datetime as dt
import logging
import os
import urllib.parse
from zoneinfo import ZoneInfo

from flask import Flask, Response, jsonify, request

import categories
import collector
import db
import export
import ha

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
log = logging.getLogger("blodtryck")

APP_VERSION = "0.1.2"  # keep in sync with config.yaml

app = Flask(__name__, static_folder="static", static_url_path="")
# Revalidate static files on every load: without this, browsers cache app.js
# heuristically and an updated app runs a stale script.
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0


def tz():
    try:
        return ZoneInfo(ha.status.time_zone)
    except Exception:
        return dt.timezone.utc


def scheme():
    value = db.get_setting("category_scheme", "acc_aha")
    return value if value in categories.SCHEMES else "acc_aha"


def parse_day(value):
    try:
        return dt.date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def day_bounds(start_day, end_day):
    """UTC bounds for local days start..end inclusive."""
    zone = tz()
    start = dt.datetime.combine(start_day, dt.time(), zone)
    end = dt.datetime.combine(end_day + dt.timedelta(days=1), dt.time(), zone)
    return collector.iso(start), collector.iso(end)


def range_args():
    start_day = parse_day(request.args.get("from"))
    end_day = parse_day(request.args.get("to"))
    if not start_day or not end_day or end_day < start_day:
        return None
    return start_day, end_day


def present(row):
    """A db row as the UI wants it."""
    local = dt.datetime.fromisoformat(row["taken_at"].replace("Z", "+00:00")).astimezone(tz())
    key = categories.classify(scheme(), row["sys"], row["dia"])
    lang = ha.status.language
    return {
        "id": row["id"],
        "date": local.date().isoformat(),
        "time": local.strftime("%H:%M"),
        "weekday": export.texts(lang)["weekdays"][local.weekday()],
        "sys": row["sys"],
        "dia": row["dia"],
        "bpm": row["bpm"],
        "category": key,
        "category_label": categories.label(key, lang),
        "level": categories.LEVEL.get(key),
        "notes": export.notes_for(row, lang),
        "clock_ok": bool(row["clock_ok"]),
        "hidden": bool(row["hidden"]),
        "device": row["device_name"],
    }


@app.get("/")
def index():
    """index.html with versioned asset URLs, never cached."""
    with open(os.path.join(app.static_folder, "index.html"), encoding="utf-8") as f:
        html = f.read().replace("__VERSION__", APP_VERSION)
    return Response(html, mimetype="text/html", headers={"Cache-Control": "no-store"})


@app.get("/api/health")
def health():
    return jsonify({"status": "ok"})


def bootstrap_payload():
    stats = db.stats()
    zone = tz()

    def local_day(value):
        if not value:
            return None
        return dt.datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(zone).date().isoformat()

    lang = ha.status.language
    return {
        "language": lang,
        "version": APP_VERSION,
        "time_zone": ha.status.time_zone,
        "today": dt.datetime.now(zone).date().isoformat(),
        "scheme": scheme(),
        "schemes": [
            {"id": s, "name": categories.SCHEME_NAMES.get(lang, categories.SCHEME_NAMES["en"])[s]}
            for s in categories.SCHEMES
        ],
        "stats": {**stats, "first_day": local_day(stats["first"]), "last_day": local_day(stats["last"])},
        "status": ha.status.snapshot(),
    }


@app.get("/api/bootstrap")
def bootstrap():
    return jsonify(bootstrap_payload())


@app.post("/api/sync")
def sync_now():
    new = ha.sync(full=bool((request.get_json(silent=True) or {}).get("full")))
    return jsonify({"new": new, **bootstrap_payload()})


@app.post("/api/fetch")
def fetch_now():
    """Ask the monitor for its latest reading via Home Assistant."""
    result = ha.fetch_from_device()
    return jsonify({**result, **bootstrap_payload()})


@app.get("/api/readings")
def list_readings():
    bounds = range_args()
    if not bounds:
        return jsonify({"error": "invalid_range"}), 400
    start, end = day_bounds(*bounds)
    rows = db.readings(start, end, include_hidden=True)
    return jsonify({"readings": [present(r) for r in rows]})


@app.post("/api/readings/<int:reading_id>/hidden")
def hide_reading(reading_id):
    data = request.get_json(force=True) or {}
    row = db.set_hidden(reading_id, bool(data.get("hidden")))
    if not row:
        return jsonify({"error": "not_found"}), 404
    return jsonify(present(row))


@app.post("/api/settings")
def settings():
    data = request.get_json(force=True) or {}
    if "scheme" in data:
        if data["scheme"] not in categories.SCHEMES:
            return jsonify({"error": "invalid_scheme"}), 400
        db.set_setting("category_scheme", data["scheme"])
    return jsonify({"scheme": scheme()})


@app.get("/api/export.xlsx")
def export_xlsx():
    bounds = range_args()
    if not bounds:
        return jsonify({"error": "invalid_range"}), 400
    start, end = day_bounds(*bounds)
    rows = db.readings(start, end, include_hidden=False)
    data, name = export.build(rows, *bounds, ha.status.language, scheme(), tz())
    ascii_name = name.encode("ascii", "replace").decode().replace("?", "-")
    disposition = (
        f'attachment; filename="{ascii_name}"; '
        f"filename*=UTF-8''{urllib.parse.quote(name)}"
    )
    return Response(
        data,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": disposition, "Cache-Control": "no-store"},
    )


def main():
    db.init()
    ha.load_config()
    ha.start_sync_loop()
    port = int(os.environ.get("PORT", "8099"))
    log.info("Blodtrycksstatistik %s listening on %d", APP_VERSION, port)
    from waitress import serve

    serve(app, host="0.0.0.0", port=port, threads=4)


if __name__ == "__main__":
    main()
