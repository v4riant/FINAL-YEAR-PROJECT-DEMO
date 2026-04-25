"""
Thin client for TITAN realtime service. Use for posting driver location, preemption, and fetching real-time logs.
"""
import os
import time
import requests

REALTIME_BASE = os.environ.get("REALTIME_SERVICE_URL", "http://127.0.0.1:5001")
TIMEOUT = 5

def _url(path):
    return REALTIME_BASE.rstrip("/") + path

def post_driver_location(driver_id, lat, lon):
    try:
        r = requests.post(
            _url("/api/driver/location"),
            json={"driver_id": driver_id, "lat": lat, "lon": lon},
            timeout=TIMEOUT,
        )
        return r.ok
    except Exception:
        return False

def post_preemption_request(driver_id, intersection_id, lat=None, lon=None):
    try:
        r = requests.post(
            _url("/api/preemption-request"),
            json={"driver_id": driver_id, "intersection_id": intersection_id, "lat": lat, "lon": lon},
            timeout=TIMEOUT,
        )
        return r.ok and (r.json() or {}).get("ok", False)
    except Exception:
        return False

def get_realtime_logs(limit=50, since=None):
    try:
        params = {"limit": limit}
        if since:
            params["since"] = since
        r = requests.get(_url("/api/realtime-logs"), params=params, timeout=TIMEOUT)
        if r.ok:
            data = r.json()
            return data.get("logs", [])
        return []
    except Exception:
        return []

def get_driver_positions():
    try:
        r = requests.get(_url("/api/driver-positions"), timeout=TIMEOUT)
        if r.ok:
            return r.json()
        return {}
    except Exception:
        return {}

def get_sensors_from_realtime():
    try:
        r = requests.get(_url("/api/sensors"), timeout=TIMEOUT)
        if r.ok:
            return r.json()
        return {}
    except Exception:
        return {}

def is_realtime_available():
    try:
        r = requests.get(_url("/api/health"), timeout=2)
        return r.ok
    except Exception:
        return False
