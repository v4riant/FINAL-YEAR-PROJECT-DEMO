# Traffic Intelligence V53 — Real-time & HERE

## 1. Real-time service (Socket.io + MQTT)

Run the backend **before** using the dashboard or driver app for real-time features:

```bash
# Install deps
pip install flask-socketio paho-mqtt eventlet

# Start realtime service (default http://127.0.0.1:5001)
python realtime_service.py
```

Optional env:
- `REALTIME_PORT` — default 5001
- `MQTT_BROKER` — default broker.hivemq.com
- `REALTIME_SERVICE_URL` — in App/driverapp: default http://127.0.0.1:5001

The service:
- Pushes ambulance coordinates and Green Wave over Socket.io
- Subscribes to MQTT `city/grid/sensor/+` and simulates sensor data on `city/grid/sensor/01` … `10`
- On PREEMPTION_REQUEST (driver < 200 m from intersection), publishes `GREEN_WAVE_ACTIVE` to MQTT and broadcasts to clients
- Exposes REST: `/api/realtime-logs`, `/api/driver/location`, `/api/preemption-request`, `/api/sensors`

## 2. Edge geofencing (driver app)

When the driver is **EN_ROUTE** with a selected route:
- Distance to the **next intersection** (from `SENSORS_GRID`) is computed on the client.
- If distance **< 200 m**, the app sends a **PREEMPTION_REQUEST** to the realtime service (HTTP POST).
- The server then broadcasts **GREEN_WAVE_ACTIVE** via MQTT to that traffic light and logs a V2X SPaT message.

Throttle: one preemption per intersection per 60 s.

## 3. HERE Maps

Set `HERE_API_KEY` (or `HERE_ACCESS_KEY_ID`):

- **Mission Center**: uses HERE Routing API (car) for route alternatives when the key is set.
- **Live Tracking**: 5-minute HERE Isoline (reachability) is drawn around the tracked ambulance when the key is set.

HERE Vector Tiles (dark) can be wired in `map_pydeck` by setting a HERE map style URL when the key is present (optional).

## 4. Communications log

The **Communications** tab shows:
- Existing driver/HQ messages (comms_store + driver_comms)
- **Real-time lines** from the realtime service, e.g.:
  - `[MQTT] Sensor 04: Density 85% - Updating Grid`
  - `[Socket.io] Driver Edge-Trigger: Intersection 09 approaching`
  - `[V2X] SPaT Message: Light 09 forced GREEN for 15s`

Logs are polled from `GET /api/realtime-logs` every 3 s (with the existing comms fragment).

## 5. Run order for review

1. Start **realtime service**: `python realtime_service.py`
2. Start **dashboard**: `streamlit run App.py`
3. Start **driver app**: `streamlit run driverapp.py` (e.g. in another terminal)
4. Optional: set `HERE_API_KEY` and `GOOGLE_GEOCODING_API_KEY` for HERE routing/isolines and precise hospital locations.

UI layouts and existing flows are unchanged; only data fetching and movement logic are extended.
