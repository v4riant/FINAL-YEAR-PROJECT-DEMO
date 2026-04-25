# TITAN Project Workflow (Current State)

This document describes the workflow of the project as built so far: two Streamlit apps (HQ server and Driver), shared database, comms, routing/maps, and how missions move from creation to completion.

---

## 1. High-Level Architecture

```mermaid
flowchart LR
    subgraph apps [Applications]
        HQ[App.py HQ Server]
        DRV[driverapp.py Driver]
    end
    subgraph shared [Shared Layer]
        DB[(db.py SQLite or PostgreSQL)]
        COMMS[comms_store.json / driver_comms]
        SHARED[shared_utils.py]
    end
    subgraph external [External]
        HERE[HERE API]
        MAPBOX[Mapbox]
        TOMTOM[TomTom ETA]
    end
    HQ --> DB
    HQ --> COMMS
    HQ --> SHARED
    DRV --> DB
    DRV --> COMMS
    DRV --> SHARED
    SHARED --> HERE
    SHARED --> MAPBOX
    SHARED --> TOMTOM
```

- **App.py**: HQ operator dashboard (login, 5 tabs). Uses same DB and comms as driver app.
- **driverapp.py**: Driver mobile-style UI (auth, status, missions, route selection, EN_ROUTE, complete).
- **db.py**: Single DB (SQLite locally or PostgreSQL via `DATABASE_URL`). Tables include `missions`, `drivers`, `driver_state`, `driver_comms`, `mission_declines`, `hazards`, `mission_logs`, etc.
- **comms_store.py**: JSON file + in-memory fallback for HQ→driver messages (Streamlit Cloud–friendly); `send_hq_message` in App.py also writes to `driver_comms` when DB is used.
- **shared_utils.py**: Routing (`fetch_route_alternatives_4`, HERE/Mapbox), geocoding, `HOSPITAL_NAMES_CANONICAL`, `get_mission_expiry_sec`, ETA parsing, map helpers, sensors grid config.
- **map_pydeck.py**: Builds PyDeck route map (origin, destination, multiple routes, highlight, Mapbox/HERE tiles).
- **realtime_client.py / realtime_service.py**: Optional; driver location and preemption to an external service. Core mission flow does not depend on it.

---

## 2. HQ Server (App.py) Workflow

After login, the dashboard shows **5 tabs**:

| Tab  | Name               | Purpose                                                                                                                                                      |
| ---- | ------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| tab1 | MISSION CENTER     | Define mission (origin, destination, priority), Get Routes (4 alternatives), route map, assign driver, DISPATCH MISSION                                      |
| tab2 | MISSION CONTROL    | Alerts strip, focus/search/filters, live tracking card, live map, Units & Missions tables, Mission Queue + Manage Selected Mission (assign/reassign, cancel) |
| tab3 | SENSOR GRID        | `render_sensor_grid_fragment()` only (sensors visualization)                                                                                                 |
| tab4 | ENGINEERING REPORT | KPIs, mission/fleet/hazard analytics, charts                                                                                                                 |
| tab5 | COMMUNICATIONS     | Comms log, send messages to drivers, green wave / standby / location requests                                                                                |

**Mission Center (tab1) flow**

1. Operator selects **origin** and **destination** (hospital dropdowns or custom address geocoded via `geocode_address`).
2. Optionally sets **priority** (STANDARD / MEDIUM / HIGH / CRITICAL) and clicks **Get Routes** → `fetch_route_alternatives_4` or HERE emergency route; up to 4 routes stored in `st.session_state.mc_routes`; ETA/distance and map reflect selected route.
3. **Route Preview**: 4 route cards with ETA/dist; operator selects one (used for dispatch ETA and map highlight). Map via `build_route_map` (highlight_route_index), plus "Open route in Google Maps" link.
4. **Available Drivers**: `get_available_drivers()`; list sorted by IDLE first, then ETA to origin + route ETA; base_hospital bonus.
5. **Dispatch Mission** form: assign driver (or "AUTO (Closest IDLE)"), optional notes, optional "Force create". On submit: `generate_unique_mission_id()` → `create_mission(...)` → `send_hq_message(..., "HQ_DISPATCH")` → clear `mc_routes` and rerun.

**Mission Control (tab2) flow**

1. **Alerts strip**: Stale DISPATCHED (>5 min not accepted), driver offline alerts, green wave pending; actions: Grant/Deny clearance per driver.
2. **Focus row**: Select "Focus map on" (unit) or "Or focus by mission"; search box; filters (mission status, priority, unit status).
3. **Live tracking card**: Focused unit/mission shown with ETA/distance (HTML built with escaped values; single `st.markdown(..., unsafe_allow_html=True)`).
4. **Live map**: `render_live_tracking_map(active_org, active_dst, ..., focus_driver_id)` using driver_state/drivers and mission data; route from driver position or origin to destination.
5. **Units & Missions**: `get_drivers_for_live_map(60)` and `list_missions()` filtered by status/priority/search; two dataframes (units, missions with SLA column).
6. **Mission Queue**: List missions (status filter), mission cards (priority, origin→destination, driver, status, notes). **Manage Selected Mission**: select mission → Assign/Reassign driver (`update_mission_assignment`, `send_hq_message` to old/new driver) or Cancel with reason (`update_mission_cancel`, notify assigned driver).

**Engineering Report (tab4)**  
Uses `get_mission_analytics()`, `get_fleet_metrics()`, `get_hazard_analytics()`; displays KPIs and charts.

**Communications (tab5)**  
`get_driver_comms()`; send message to driver or all; quick actions (Green Wave, Standby, Share location). `send_hq_message` writes to DB and/or comms_store.

---

## 3. Driver App (driverapp.py) Workflow

**Auth**  
Login/Sign up; session stores `driver_id`, `driver_username`, `driver_authenticated`. If not authenticated, login/signup screen only.

**Status selection (once per session)**  
If not `status_set_on_login`: user picks IDLE, BREAK, or INACTIVE → sets `st.session_state.status` and `availability`; heartbeat updates `drivers` table.

**Main loop (IDLE, ACTIVE)**

1. **Heartbeat**: On run, upsert `drivers` (driver_id, status, current_lat, current_lon, last_seen, speed, origin, destination, active_mission_id, clearance_status, selected_route_id). If EN_ROUTE and org/dst set, also push to `driver_state` (throttled) so HQ map updates.
2. **Poll for mission**: `check_orders()` returns oldest DISPATCHED mission for this driver (or unassigned), excluding declined. If new mission id != `last_poll_mission_id`, rerun to show mission card.
3. **Mission card (DISPATCHED)**
   - **Accept**: Button "Accept mission" → `UPDATE missions SET status='ACCEPTED', accepted_at=?, assigned_driver_id=? WHERE mission_id=? AND (assigned_driver_id IS NULL OR assigned_driver_id=?)`; then driver goes to route selection.
   - **Decline**: "Decline" → confirm with reason → insert `mission_declines`, update mission (e.g. unassign), `send_msg("DECLINE", ...)` to comms; add to `declined_missions` so same mission is not shown again.
4. **Route selection (after ACCEPTED)**
   - Origin/destination from accepted mission; "Get Routes" → `fetch_route_alternatives_4` (or HERE) stored in `route_alternatives`; map with `highlight_route_index` and "Open in Google Maps".
   - Driver picks one of 4 routes; "Start Run" sets `selected_route_id`, `active_org`, `active_dst`, `active_mission_id`, `status = "EN_ROUTE"`, `route_selection_pending = False`; heartbeat and driver_state push start.
5. **EN_ROUTE**
   - Map: current position → destination; selected route highlighted; ETA/distance; "Open in Google Maps".
   - Auto ETA push: when EN_ROUTE and has `active_mission_id`, periodically call TomTom (or similar) ETA and push to comms so `process_eta_updates_from_comms()` on server can update `missions.eta_minutes`.
   - Auto route refresh: every 60s or when GPS moves >100m, refresh routes from current position.
   - Green wave: driver can request signal clearance; HQ grants/denies in Mission Control or Communications; driver sees GRANTED/DENIED banner.
   - "Complete trip": `UPDATE missions SET status='COMPLETED', completed_at=?`; clear active_mission_id, org, dst; set status back to IDLE.
6. **Start New Run (IDLE)**
   - Driver can start a manual run: pick origin/destination from hospital list, Get Routes, select route, Start Run → creates driver-initiated mission (ACCEPTED, notes "Driver-initiated") and goes EN_ROUTE.

**Comms**  
Driver reads HQ messages from comms_store / driver_comms; "Recent from HQ" on dashboard. Driver can send status messages (e.g. WARNING) via `send_msg` → `driver_comms` and comms_store.

---

## 4. Mission and Driver State Flow

```mermaid
stateDiagram-v2
    direction LR
    [*] --> DISPATCHED: HQ create_mission + send_hq_message
    DISPATCHED --> ACCEPTED: Driver Accept
    DISPATCHED --> DISPATCHED: HQ reassign
    DISPATCHED --> CANCELLED: HQ cancel
    DISPATCHED --> EXPIRED: mark_expired_missions (time)
    ACCEPTED --> EN_ROUTE: Driver Start Run (route selected)
    EN_ROUTE --> COMPLETED: Driver Complete trip
    ACCEPTED --> CANCELLED: HQ cancel
```

- **Missions**: `missions` table (mission_id, origin, destination, priority, assigned_driver_id, status, created_at, accepted_at, completed_at, eta_minutes, notes, etc.). Status values: DISPATCHED → ACCEPTED → COMPLETED; or CANCELLED / EXPIRED.
- **Drivers**: `drivers` table (driver_id, status, current_lat, current_lon, last_seen, clearance_status, etc.). Driver app heartbeat keeps this updated.
- **Telemetry**: `driver_state` (driver_id, origin, destination, current_lat, current_lon, speed, status, timestamp). Driver pushes rows when EN_ROUTE; server uses latest per driver for live map and ETA.
- **ETA**: Driver sends ETA in message; server `process_eta_updates_from_comms()` parses and updates `missions.eta_minutes` and `eta_updated_at`.

---

## 5. Key Files and Responsibilities

| File | Role |
| ---- | ---- |
| App.py | HQ dashboard: login, Mission Center (define + dispatch), Mission Control (alerts, map, units, mission queue, manage), Sensor Grid, Engineering Report, Communications |
| driverapp.py | Driver UI: auth, status, poll mission, accept/decline, route selection, EN_ROUTE map/ETA/complete, manual "Start New Run", comms |
| db.py | DB connection (SQLite/PostgreSQL); schema and init in App.py `init_db()` |
| shared_utils.py | Hospitals, routing (HERE/Mapbox), ETA, mission expiry, map helpers, sensors config |
| map_pydeck.py | Build PyDeck map with routes, origin, destination, highlight, Mapbox/HERE style |
| comms_store.py | JSON + in-memory message store for HQ↔driver (Streamlit Cloud safe) |
| realtime_client.py / realtime_service.py | Optional realtime location/preemption service |

---

## How to Run

- **HQ server**: From the project root, run `streamlit run App.py`. Open the URL in a browser; sign up or log in as an operator to access the dashboard (Mission Center, Mission Control, Sensor Grid, Engineering Report, Communications).
- **Driver app**: From the project root, run `streamlit run driverapp.py` (in a separate terminal or on another port). Drivers sign up or log in, set status (IDLE/Break/Inactive), and receive missions from HQ. Both apps share the same database (default: SQLite `titan.db` in the project directory); for production, set `DATABASE_URL` for PostgreSQL.

Optional: set `MAPBOX_ACCESS_TOKEN`, `HERE_API_KEY`, or `TOMTOM_API_KEY` in the environment (or in Streamlit secrets) for routing and maps. See `requirements.txt` for Python dependencies.

---

**PDF export:** A PDF version with flowcharts rendered is generated by `scripts/workflow_to_pdf.py`. From the project root, run: `python3 scripts/workflow_to_pdf.py` (requires `reportlab`; use a venv and `pip install reportlab` if needed). Output: `WORKFLOW.pdf`.
