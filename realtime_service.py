"""
Traffic Intelligence V53 — Real-time comms backend.
Socket.io for push (ambulance coords, Green Wave); MQTT for Grid/Sensors and V2X.
Run: python realtime_service.py  (default port 5001)
"""
import os
import sys
import json
import time
import threading
import random
from collections import deque
from datetime import datetime

_APP_DIR = os.path.dirname(os.path.abspath(__file__))
if _APP_DIR not in sys.path:
    sys.path.insert(0, _APP_DIR)

# In-memory log buffer (max 500); append-only for real-time UI
REALTIME_LOGS = deque(maxlen=500)
DRIVER_POSITIONS = {}
SENSOR_LAST = {}
GREEN_WAVE_ACTIVE = {}

def _log(source, message):
    entry = {
        "ts": datetime.utcnow().isoformat() + "Z",
        "source": source,
        "message": message,
    }
    REALTIME_LOGS.append(entry)
    return entry

# MQTT
try:
    import paho.mqtt.client as mqtt
    MQTT_AVAILABLE = True
except ImportError:
    MQTT_AVAILABLE = False

MQTT_BROKER = os.environ.get("MQTT_BROKER", "broker.hivemq.com")
MQTT_PORT = int(os.environ.get("MQTT_PORT", "1883"))
MQTT_TOPIC_SENSORS = "city/grid/sensor"
MQTT_TOPIC_SIGNALS = "city/signals"

def _on_mqtt_connect(client, userdata, flags, rc):
    if rc == 0:
        client.subscribe(f"{MQTT_TOPIC_SENSORS}/+")
        _log("MQTT", "Connected to broker; subscribed to city/grid/sensor/+")

def _on_mqtt_message(client, userdata, msg):
    """Update sensor cache only; do not log every message (avoids flooding Communications)."""
    try:
        payload = msg.payload.decode("utf-8") if isinstance(msg.payload, bytes) else str(msg.payload)
        data = json.loads(payload) if payload.strip().startswith("{") else {"raw": payload}
        sensor_id = (msg.topic or "").split("/")[-1]
        SENSOR_LAST[sensor_id] = data
    except Exception:
        pass

def _run_mqtt():
    if not MQTT_AVAILABLE:
        _log("MQTT", "paho-mqtt not installed; sensor feed disabled")
        return
    client = mqtt.Client(client_id="titan-v53-grid")
    client.on_connect = _on_mqtt_connect
    client.on_message = _on_mqtt_message
    try:
        client.connect(MQTT_BROKER, MQTT_PORT, 60)
        client.loop_start()
    except Exception as e:
        _log("MQTT", f"Broker connect failed: {e}")
        return
    # No continuous sensor simulation — avoids flooding the Communications log.
    # Grid/Sensors pages use app's get_sensors_data(). External MQTT publishers can still send to city/grid/sensor/+.

# Flask + Socket.IO (required to run this service)
try:
    from flask import Flask, request, jsonify
    from flask_socketio import SocketIO, emit
except ImportError as e:
    print("Missing dependency. Install with: pip install flask flask-socketio paho-mqtt eventlet")
    raise SystemExit(1) from e

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("REALTIME_SECRET", "titan-v53-secret")
try:
    import eventlet
    _async = "eventlet"
except ImportError:
    _async = "threading"
socketio = SocketIO(app, cors_allowed_origins="*", async_mode=_async)

@app.route("/api/health")
def health():
    return jsonify({"status": "ok", "service": "titan-realtime-v53"})

@app.route("/api/realtime-logs")
def get_realtime_logs():
    since = request.args.get("since", "")
    limit = min(100, int(request.args.get("limit", 50)))
    out = list(REALTIME_LOGS)[-limit:]
    if since:
        try:
            out = [e for e in out if e.get("ts", "") > since]
        except Exception:
            pass
    return jsonify({"logs": out})

@app.route("/api/driver-positions")
def get_driver_positions():
    return jsonify(DRIVER_POSITIONS)

@app.route("/api/sensors")
def get_sensors():
    return jsonify(SENSOR_LAST)

@app.route("/api/driver/location", methods=["POST"])
def post_driver_location():
    try:
        data = request.get_json() or {}
        driver_id = data.get("driver_id") or data.get("driverId")
        lat = data.get("lat") or data.get("latitude")
        lon = data.get("lon") or data.get("longitude")
        if driver_id is not None and lat is not None and lon is not None:
            DRIVER_POSITIONS[str(driver_id)] = {
                "lat": float(lat), "lon": float(lon),
                "ts": time.time(),
                "driver_id": str(driver_id),
            }
            socketio.emit("ambulance_coords", {"driver_id": driver_id, "lat": float(lat), "lon": float(lon)})
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 400

@app.route("/api/preemption-request", methods=["POST"])
def preemption_request():
    """Driver app calls when < 200m from intersection. Server broadcasts GREEN_WAVE via MQTT and Socket.io."""
    try:
        data = request.get_json() or {}
        driver_id = data.get("driver_id") or data.get("driverId")
        intersection_id = data.get("intersection_id") or data.get("intersectionId") or data.get("intersection", "?")
        lat = data.get("lat")
        lon = data.get("lon")
        _log("Socket.io", f"Driver Edge-Trigger: Intersection {intersection_id} approaching")
        GREEN_WAVE_ACTIVE[str(intersection_id)] = {"ts": time.time(), "driver_id": driver_id}
        if MQTT_AVAILABLE:
            try:
                import paho.mqtt.client as mqtt
                c = mqtt.Client(client_id="titan-preempt-pub")
                c.connect(MQTT_BROKER, MQTT_PORT, 60)
                payload = json.dumps({
                    "event": "GREEN_WAVE_ACTIVE",
                    "intersection_id": str(intersection_id),
                    "duration_seconds": 15,
                    "driver_id": driver_id,
                })
                c.publish(f"{MQTT_TOPIC_SIGNALS}/{intersection_id}", payload, qos=0)
                c.disconnect()
            except Exception:
                pass
        _log("V2X", f"SPaT Message: Light {intersection_id} forced GREEN for 15s")
        socketio.emit("GREEN_WAVE_ACTIVE", {"intersection_id": str(intersection_id), "driver_id": driver_id})
        return jsonify({"ok": True, "intersection_id": str(intersection_id)})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 400

@socketio.on("connect")
def on_connect():
    emit("connected", {"message": "TITAN V53 Realtime"})

@socketio.on("PREEMPTION_REQUEST")
def on_preemption_request(data):
    driver_id = data.get("driver_id")
    intersection_id = data.get("intersection_id", "?")
    _log("Socket.io", f"Driver Edge-Trigger: Intersection {intersection_id} approaching")
    GREEN_WAVE_ACTIVE[str(intersection_id)] = {"ts": time.time(), "driver_id": driver_id}
    if MQTT_AVAILABLE:
        try:
            import paho.mqtt.client as mqtt
            c = mqtt.Client(client_id="titan-preempt-ws")
            c.connect(MQTT_BROKER, MQTT_PORT, 60)
            c.publish(f"{MQTT_TOPIC_SIGNALS}/{intersection_id}", json.dumps({"event": "GREEN_WAVE_ACTIVE", "intersection_id": str(intersection_id), "duration_seconds": 15}), qos=0)
            c.disconnect()
        except Exception:
            pass
    _log("V2X", f"SPaT Message: Light {intersection_id} forced GREEN for 15s")
    emit("GREEN_WAVE_ACTIVE", {"intersection_id": str(intersection_id)}, broadcast=True)

@socketio.on("driver_location")
def on_driver_location(data):
    driver_id = data.get("driver_id")
    lat = data.get("lat")
    lon = data.get("lon")
    if driver_id is not None and lat is not None and lon is not None:
        DRIVER_POSITIONS[str(driver_id)] = {"lat": float(lat), "lon": float(lon), "ts": time.time(), "driver_id": str(driver_id)}
        emit("ambulance_coords", {"driver_id": driver_id, "lat": float(lat), "lon": float(lon)}, broadcast=True)

def run():
    _log("SYSTEM", "Traffic Intelligence V53 Realtime service starting")
    _run_mqtt()
    port = int(os.environ.get("REALTIME_PORT", "5001"))
    host = os.environ.get("REALTIME_HOST", "0.0.0.0")
    print(f"Realtime service (Socket.io + MQTT) on http://{host}:{port}")
    socketio.run(app, host=host, port=port, debug=False)

if __name__ == "__main__":
    run()
