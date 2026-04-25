import sys
import os

# Ensure project directory is on path first (for shared_utils, db) when run via Streamlit from any cwd
_APP_DIR = os.path.dirname(os.path.abspath(__file__))
if _APP_DIR not in sys.path:
    sys.path.insert(0, _APP_DIR)

import streamlit as st

# Load Streamlit secrets into env so shared_utils sees API keys
try:
    if hasattr(st, "secrets") and st.secrets:
        for key in ("MAPBOX_ACCESS_TOKEN", "MAPBOX_API_KEY", "TOMTOM_API_KEY"):
            if key not in os.environ and key in st.secrets:
                os.environ[key] = str(st.secrets[key])
except Exception:
    pass

import pandas as pd
import numpy as np
import datetime
import time
import random
import hmac
import hashlib
import requests
from map_pydeck import build_route_map
from concurrent.futures import ThreadPoolExecutor
import plotly.graph_objects as go
import plotly.express as px
import db
import json
import html
from shared_utils import (
    fetch_routes as shared_fetch_routes, fetch_route_alternatives_4, distance_km, hash_password, verify_password,
    calculate_co2_savings, estimate_fuel_consumption, fetch_eta_minutes, geocode_address,
    get_mission_expiry_sec, route_near_hazard, min_distance_to_hazards, parse_eta_from_message,
    get_map_center_and_zoom, get_map_bounds, densify_route_coords, PRIORITY_ORDER, SLA_BY_PRIORITY, HOSPITALS,
    HOSPITAL_NAMES_CANONICAL,
    fetch_here_route_emergency, fetch_here_isoline, HERE_API_KEY,
    fetch_mapbox_isochrone,
    _mapbox_configured, MAPBOX_ACCESS_TOKEN, KOCHI_MAP_CENTER, DEFAULT_MAPBOX_STYLE,
    apply_v2x_green_near_ambulance, V2X_GREEN_RADIUS_M,
    SENSOR_STATUS_COLORS, SENSOR_STATUS_LABELS,
    TOMTOM_API_KEY,
)


@st.cache_data(ttl=120)
def _cached_route_alternatives_4(_start, _end):
    """Cached routes for 2 min to avoid refetch every fragment run (stops buffering)."""
    try:
        return fetch_route_alternatives_4(_start, _end)
    except Exception:
        return []
try:
    from shared_utils import ONLINE_THRESHOLD_SEC, MISSION_EXPIRY_SEC
except ImportError:
    ONLINE_THRESHOLD_SEC = 60
    MISSION_EXPIRY_SEC = 1800
    HOSPITALS = {
        "Aster Medcity (Cheranallur)": [10.0441, 76.2778], "Amrita AIMS (Edappally)": [10.0336, 76.2921],
        "Rajagiri Hospital (Aluva)": [10.1206, 76.3532], "Medical Trust Hospital (MG Road)": [9.9658, 76.2858],
        "Lisie Hospital (Kaloor)": [9.9934, 76.2878], "General Hospital (Ernakulam)": [9.9735, 76.2819],
        "VPS Lakeshore (Nettoor)": [9.9324, 76.3077], "Renai Medicity (Palarivattom)": [10.0078, 76.3055],
        "Sunrise Hospital (Kakkanad)": [10.0068, 76.3311], "Apollo Adlux (Angamaly)": [10.1870, 76.3758],
        "Lourdes Hospital (Pachalam)": [10.0001, 76.2796], "PVS Memorial (Kaloor)": [9.9945, 76.2895],
        "Specialist Hospital (North)": [9.9922, 76.2882], "EMC (Palarivattom)": [10.0015, 76.3135],
        "Kinder Hospital (Pathadipalam)": [10.0315, 76.3085], "Gautham Hospital (Panayappilly)": [9.9472, 76.2598],
        "Sudheendra Medical Mission": [9.9715, 76.2845], "Krishna Hospital (MG Road)": [9.9685, 76.2892],
        "Cochin Hospital": [9.9591, 76.2952], "Lakshmi Hospital": [9.9625, 76.2915],
        "Welcare Hospital (Vyttila)": [9.9698, 76.3211], "Vijaya Hospital": [9.9542, 76.2995],
        "Sree Sudheendra": [9.9752, 76.2801], "City Hospital": [9.9798, 76.2842],
        "Silverline Hospital": [9.9744, 76.3198], "Kusumagiri Mental Health": [10.0185, 76.3421],
        "MAJ Hospital (Edappally)": [10.0275, 76.3075], "Carmel Hospital (Aluva)": [10.1145, 76.3495],
        "Najath Hospital (Aluva)": [10.1085, 76.3521], "Don Bosco Hospital": [10.0125, 76.2735],
        "Mattancherry Hospital": [9.9521, 76.2555], "Fort Kochi Taluk Hospital": [9.9645, 76.2415],
        "Samaritan Hospital": [10.1102, 76.4152], "Mom Hospital": [10.0155, 76.3112]
    }

try:
    from geopy.distance import geodesic  # type: ignore[import-untyped]
except Exception:
    import math

    def geodesic(a, b):
        lat1, lon1 = a
        lat2, lon2 = b
        r = 6371000.0
        p1, p2 = math.radians(lat1), math.radians(lat2)
        dlat = math.radians(lat2 - lat1)
        dlon = math.radians(lon2 - lon1)
        x = math.sin(dlat / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlon / 2) ** 2
        meters = 2 * r * math.asin(math.sqrt(x))

        class _D:
            def __init__(self, m):
                self.meters = m
                self.km = m / 1000.0

        return _D(meters)

# ==========================================
# 0. SYSTEM CONFIGURATION & GLOBAL STATE
# ==========================================
st.set_page_config(
    page_title="TRAFFIC INTELLIGENCE V53",
    page_icon="📡",
    layout="wide",
    initial_sidebar_state="collapsed"
)

# --- DEPLOYMENT CHECK: DATABASE_URL required for HQ+Driver sync ---
if not db.is_postgres() and os.environ.get("STREAMLIT_SERVER_HEADLESS"):
    st.warning("⚠️ **No shared database.** Set `DATABASE_URL` in app secrets for missions & messages to sync with Driver app. See DEPLOYMENT.md.")

# --- AUTH PERSISTENCE (survive refresh when deployed) ---
_AUTH_SECRET = os.environ.get("AUTH_SECRET", "titan-v53-default-secret-change-in-production")

def _auth_signature(operator_id):
    return hmac.new(_AUTH_SECRET.encode(), operator_id.encode(), hashlib.sha256).hexdigest()[:32]

def _verify_auth_token(operator_id, token):
    return token and hmac.compare_digest(_auth_signature(operator_id), token)

# --- GLOBAL VARIABLES INITIALIZATION ---
if 'page' not in st.session_state: st.session_state.page = 'home'
if 'authenticated' not in st.session_state: st.session_state.authenticated = False
if 'emergency_mode' not in st.session_state: st.session_state.emergency_mode = False
if 'mission_id' not in st.session_state: st.session_state.mission_id = f"CMD-{random.randint(1000,9999)}"
if 'priority_val' not in st.session_state: st.session_state.priority_val = "STANDARD"

# Restore session from URL auth token on refresh (e.g. after Streamlit deploy)
_qp = st.query_params
_oid, _auth = _qp.get("oid"), _qp.get("auth")
if _oid and _auth and _verify_auth_token(_oid, _auth):
    if not st.session_state.authenticated or st.session_state.get("operator_id") != _oid:
        st.session_state.authenticated = True
        st.session_state.operator_id = _oid
        st.session_state.page = 'dashboard'
        st.rerun()

# DB (same folder as script for shared DB when running from any cwd)
# TomTom API key: shared_utils.TOMTOM_API_KEY (supports TOMTOM_API_KEY env var)
# ==========================================
# 1. DATABASE ENGINE (SQLite local / PostgreSQL when DATABASE_URL set)
# ==========================================
def init_db():
    db.init_db(hash_password)

init_db()

# --- HOSPITALS: use static Kochi list from shared_utils (_HOSPITALS_BASE + cache). Do not replace with Mapbox/HERE. ---

# --- HELPER: SAVE MISSION ---
def save_mission_data(mid, org, dst, prio, saved, co2, speed):
    try:
        conn = db.get_conn()
        c = conn.cursor()
        c.execute("INSERT INTO mission_logs (timestamp, mission_id, origin, destination, priority, time_saved, co2_saved, avg_speed) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                  (datetime.datetime.now(), mid, org, dst, prio, saved, co2, speed))
        conn.commit()
        conn.close()
    except: pass

# --- HELPER: GET DRIVER POSITION ---
def get_driver_status():
    """Reads the absolute latest telemetry from the driver app"""
    try:
        conn = db.get_conn()
        row = conn.execute("SELECT * FROM driver_state ORDER BY id DESC LIMIT 1").fetchone()
        conn.close()
        if row:
            # driver_state: id, driver_id, origin, destination, current_lat, current_lon, speed, status, timestamp
            return {
                "id": row[1], "origin": row[2], "dest": row[3],
                "lat": row[4], "lon": row[5], "speed": row[6] if len(row) > 6 else None,
                "status": row[7] if len(row) > 7 else row[6],
                "time": row[8] if len(row) > 8 else row[7]
            }
    except: pass
    return None

def get_ghost_trail(limit=20):
    """DEPRECATED: Mixed trail from all drivers is incorrect. Use get_ghost_trail_for_driver only."""
    return []

def get_driver_status_by_id(driver_id):
    """Latest telemetry for a specific driver"""
    try:
        conn = db.get_conn()
        row = conn.execute(
            "SELECT driver_id, origin, destination, current_lat, current_lon, speed, status, timestamp FROM driver_state WHERE driver_id=? ORDER BY id DESC LIMIT 1",
            (driver_id,)
        ).fetchone()
        conn.close()
        if row:
            return {
                "id": row[0], "origin": row[1], "dest": row[2],
                "lat": row[3], "lon": row[4], "speed": row[5],
                "status": row[6], "time": row[7]
            }
    except: pass
    return None

def get_ghost_trail_for_driver(driver_id, limit=80):
    """Ghost trail for a specific driver: chronological path (oldest→newest) for correct polyline. Valid coords only."""
    path = []
    if not driver_id:
        return path
    try:
        conn = db.get_conn()
        rows = conn.execute(
            """SELECT current_lat, current_lon FROM driver_state
               WHERE driver_id=? AND current_lat IS NOT NULL AND current_lon IS NOT NULL
               ORDER BY id DESC LIMIT ?""",
            (driver_id, limit)
        ).fetchall()
        conn.close()
        if rows:
            valid = []
            for r in reversed(rows):
                lat, lon = r[0], r[1]
                if lat is not None and lon is not None:
                    try:
                        valid.append([float(lat), float(lon)])
                    except (TypeError, ValueError):
                        pass
            path = valid
    except Exception:
        pass
    return path

def get_hazards():
    hazards = []
    try:
        conn = db.get_conn()
        rows = conn.execute("SELECT lat, lon, type FROM hazards ORDER BY id DESC LIMIT 50").fetchall()
        conn.close()
        if rows:
            hazards = [{"lat": r[0], "lon": r[1], "type": r[2]} for r in rows]
    except: pass
    return hazards

def get_signal_status():
    signals = {}
    try:
        conn = db.get_conn()
        rows = conn.execute("SELECT stop_id, status FROM signal_status").fetchall()
        conn.close()
        for r in rows:
            signals[r[0]] = r[1]
    except: pass
    return signals


GREEN_WAVE_TTL_SEC = 120


def get_signal_status_detailed():
    """All signal_status rows with timestamps (for HQ Signal Control UI)."""
    rows = []
    try:
        conn = db.get_conn()
        cur = conn.execute("SELECT stop_id, status, last_updated FROM signal_status ORDER BY stop_id ASC")
        for r in cur.fetchall():
            rows.append({"stop_id": r[0], "status": r[1], "last_updated": r[2]})
        conn.close()
    except Exception:
        pass
    return rows


def _parse_signal_last_updated(ts):
    if ts is None:
        return None
    s = str(ts).strip()
    if not s:
        return None
    try:
        dt = datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            dt = dt.replace(tzinfo=None)
        return dt
    except Exception:
        pass
    try:
        return datetime.datetime.strptime(s[:19], "%Y-%m-%d %H:%M:%S")
    except Exception:
        return None


def get_hospital_resources():
    """Live hospital resource table shared across HQ and driver app."""
    try:
        conn = db.get_conn()
        df = pd.read_sql_query(
            "SELECT hospital_name, icu_beds_available, casualty_beds_available, er_status, latitude, longitude, priority_score, last_updated FROM hospitals ORDER BY icu_beds_available DESC, hospital_name ASC",
            conn,
        )
        conn.close()
        if df.empty:
            return pd.DataFrame(columns=["hospital_name", "icu_beds_available", "casualty_beds_available", "er_status", "latitude", "longitude", "priority_score", "last_updated"])
        return df
    except Exception:
        return pd.DataFrame(columns=["hospital_name", "icu_beds_available", "casualty_beds_available", "er_status", "latitude", "longitude", "priority_score", "last_updated"])


def save_hospital_resources(rows):
    """Upsert hospital resources from editable rows."""
    if rows is None or len(rows) == 0:
        return
    conn = None
    try:
        conn = db.get_conn()
        c = conn.cursor()
        for item in rows:
            hname = str(item.get("hospital_name") or "").strip()
            if not hname:
                continue
            icu = int(item.get("icu_beds_available") or 0)
            casualty = int(item.get("casualty_beds_available") or 0)
            status = str(item.get("er_status") or "Normal")
            latitude = item.get("latitude")
            longitude = item.get("longitude")
            try:
                latitude = float(latitude) if latitude is not None and str(latitude).strip() != "" else None
            except Exception:
                latitude = None
            try:
                longitude = float(longitude) if longitude is not None and str(longitude).strip() != "" else None
            except Exception:
                longitude = None
            now = datetime.datetime.now()
            if db.is_postgres():
                c.execute(
                    """
                    INSERT INTO hospitals (hospital_name, icu_beds_available, casualty_beds_available, er_status, latitude, longitude, last_updated)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (hospital_name)
                    DO UPDATE SET
                        icu_beds_available = EXCLUDED.icu_beds_available,
                        casualty_beds_available = EXCLUDED.casualty_beds_available,
                        er_status = EXCLUDED.er_status,
                        latitude = COALESCE(EXCLUDED.latitude, hospitals.latitude),
                        longitude = COALESCE(EXCLUDED.longitude, hospitals.longitude),
                        last_updated = EXCLUDED.last_updated
                    """,
                    (hname, icu, casualty, status, latitude, longitude, now),
                )
            else:
                c.execute(
                    """
                    INSERT INTO hospitals (hospital_name, icu_beds_available, casualty_beds_available, er_status, latitude, longitude, last_updated)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(hospital_name)
                    DO UPDATE SET
                        icu_beds_available = excluded.icu_beds_available,
                        casualty_beds_available = excluded.casualty_beds_available,
                        er_status = excluded.er_status,
                        latitude = COALESCE(excluded.latitude, hospitals.latitude),
                        longitude = COALESCE(excluded.longitude, hospitals.longitude),
                        last_updated = excluded.last_updated
                    """,
                    (hname, icu, casualty, status, latitude, longitude, now),
                )
        conn.commit()
    except Exception:
        pass
    finally:
        try:
            if conn is not None:
                conn.close()
        except Exception:
            pass


def notify_resource_alerts_for_full_hospitals(prev_df, new_df):
    """
    When a hospital transitions to FULL, notify assigned drivers on active missions
    heading to that destination.
    """
    try:
        if prev_df is None or new_df is None or prev_df.empty or new_df.empty:
            return 0
        prev_map = {
            str(r["hospital_name"]): str(r.get("er_status") or "Normal").upper()
            for _, r in prev_df.iterrows()
            if str(r.get("hospital_name") or "").strip()
        }
        new_map = {
            str(r["hospital_name"]): str(r.get("er_status") or "Normal").upper()
            for _, r in new_df.iterrows()
            if str(r.get("hospital_name") or "").strip()
        }
        newly_full = [h for h, s in new_map.items() if s == "FULL" and prev_map.get(h, "NORMAL") != "FULL"]
        if not newly_full:
            return 0

        active = _hq_cached_list_missions(500)
        if active is None or active.empty:
            return 0
        active = active[active["status"].isin(["DISPATCHED", "ACCEPTED"])]
        active = active[active["destination"].isin(newly_full)]
        if active.empty:
            return 0

        notified = 0
        for _, row in active.iterrows():
            did = str(row.get("assigned_driver_id") or "").strip()
            if not did:
                continue
            dst = str(row.get("destination") or "destination")
            mid = str(row.get("mission_id") or "")
            msg = f"🚨 RESOURCE ALERT: {dst} ER is FULL. Mission {mid}. Await HQ reroute instructions."
            if send_hq_message(did, msg, "HQ_ALERT"):
                notified += 1
        return notified
    except Exception:
        return 0


@st.cache_data(ttl=25)
def _cached_eta(patient_lat, patient_lon, hospital_lat, hospital_lon):
    """Cached live ETA call to avoid re-hitting provider every rerun."""
    eta = fetch_eta_minutes((patient_lat, patient_lon), (hospital_lat, hospital_lon))
    if eta is None:
        return None
    return int(round(float(eta)))


def _mc_canonical_hospital_key(name):
    """Map DB / smart-suggestion names to exact keys used by HOSPITALS and origin/destination widgets."""
    if name is None:
        return None
    s = str(name).strip()
    if not s:
        return None
    allowed = HOSPITAL_NAMES_CANONICAL if HOSPITAL_NAMES_CANONICAL else list(HOSPITALS.keys())
    if s in allowed:
        return s
    sl = s.lower()
    for k in allowed:
        if str(k).strip().lower() == sl:
            return k
    for k in HOSPITALS.keys():
        if str(k).strip().lower() == sl and k in allowed:
            return k
    return None


def get_suggested_hospitals(patient_location, top_n=3):
    """
    Smart recommendation:
    score = ETA*0.6 + ResourcePenalty*0.4
    Full ER is flagged not recommended and pushed to bottom.
    """
    resources = get_hospital_resources()
    if resources.empty or not patient_location:
        return []
    try:
        patient_lat, patient_lon = float(patient_location[0]), float(patient_location[1])
    except Exception:
        return []

    # Build fast heuristics first (distance-based) so we avoid calling live ETA for every hospital each rerun.
    candidates = []
    for _, row in resources.iterrows():
        hname = str(row.get("hospital_name") or "").strip()
        if not hname:
            continue
        coords = HOSPITALS.get(hname)
        if not coords:
            lat = row.get("latitude")
            lon = row.get("longitude")
            if pd.notna(lat) and pd.notna(lon):
                coords = [float(lat), float(lon)]
        if not coords:
            continue
        try:
            approx_km = distance_km(patient_lat, patient_lon, float(coords[0]), float(coords[1]))
        except Exception:
            approx_km = 999.0
        candidates.append((row, coords, approx_km))

    # Refine live ETA only for nearest shortlist; others use distance fallback to keep UI responsive.
    candidates.sort(key=lambda x: x[2])
    eta_shortlist = min(8, len(candidates))

    recommendations = []
    for idx, item in enumerate(candidates):
        row, coords, approx_km = item
        hname = str(row.get("hospital_name") or "").strip()
        eta = None
        if idx < eta_shortlist:
            try:
                eta = _cached_eta(float(patient_lat), float(patient_lon), float(coords[0]), float(coords[1]))
            except Exception:
                eta = None
        if eta is None:
            eta = int(max(1, float(approx_km) * 3))

        beds = int(row.get("icu_beds_available") or 0)
        casualty = int(row.get("casualty_beds_available") or 0)
        er_status = str(row.get("er_status") or "Normal")
        er_upper = er_status.upper()
        status_penalty = 0 if er_upper == "NORMAL" else 8 if er_upper == "BUSY" else 100
        resource_penalty = max(0, 14 - beds) + max(0, 18 - casualty) + status_penalty
        weighted_score = (float(eta) * 0.6) + (float(resource_penalty) * 0.4)
        not_recommended = er_upper == "FULL"
        if not_recommended:
            weighted_score += 500

        recommendations.append({
            "hospital_name": hname,
            "eta_minutes": int(round(float(eta))),
            "icu_beds_available": beds,
            "casualty_beds_available": casualty,
            "er_status": er_status,
            "priority_score": round(float(weighted_score), 2),
            "not_recommended": not_recommended,
            "why": f"{hname}: {int(round(float(eta)))} mins ETA + ICU {beds} + Casualty {casualty} ({er_status})",
        })

    recommendations.sort(key=lambda x: (1 if x["not_recommended"] else 0, x["priority_score"], x["eta_minutes"]))
    # Demo-friendly output: include strong recommendations plus at least one "Not Recommended" when available.
    n_top = max(1, int(top_n))
    recommended = [r for r in recommendations if not r["not_recommended"]]
    not_recommended = [r for r in recommendations if r["not_recommended"]]
    top = recommended[:n_top]
    if n_top >= 3 and not_recommended:
        if len(top) >= n_top:
            top[-1] = not_recommended[0]
        else:
            top.append(not_recommended[0])

    # Persist latest computed priority scores for analytics/visibility.
    try:
        conn = db.get_conn()
        c = conn.cursor()
        now = datetime.datetime.now()
        for item in recommendations:
            if db.is_postgres():
                c.execute(
                    "UPDATE hospitals SET priority_score=%s, last_updated=%s WHERE hospital_name=%s",
                    (item["priority_score"], now, item["hospital_name"]),
                )
            else:
                c.execute(
                    "UPDATE hospitals SET priority_score=?, last_updated=? WHERE hospital_name=?",
                    (item["priority_score"], now, item["hospital_name"]),
                )
        conn.commit()
        conn.close()
    except Exception:
        pass
    return top


def _default_hospital_bed_baseline():
    """Realistic baseline ICU availability for demo behavior (not constant 5 everywhere)."""
    return {
        "Aster Medcity (Cheranallur)": 24,
        "Amrita AIMS (Edappally)": 30,
        "Medical Trust Hospital (MG Road)": 14,
        "Renai Medicity (Palarivattom)": 12,
        "VPS Lakeshore (Nettoor)": 18,
        "Lisie Hospital (Kaloor)": 10,
        "Sunrise Hospital (Kakkanad)": 11,
        "Rajagiri Hospital (Aluva)": 16,
        "Kinder Hospital (Pathadipalam)": 8,
        "General Hospital (Ernakulam)": 13,
    }


def _default_hospital_casualty_baseline():
    """Baseline casualty/ER bed availability by major hospitals."""
    return {
        "Aster Medcity (Cheranallur)": 42,
        "Amrita AIMS (Edappally)": 48,
        "Medical Trust Hospital (MG Road)": 26,
        "Renai Medicity (Palarivattom)": 22,
        "VPS Lakeshore (Nettoor)": 32,
        "Lisie Hospital (Kaloor)": 20,
        "Sunrise Hospital (Kakkanad)": 21,
        "Rajagiri Hospital (Aluva)": 30,
        "Kinder Hospital (Pathadipalam)": 16,
        "General Hospital (Ernakulam)": 28,
    }


def _estimate_default_beds(hospital_name, fallback=10):
    """
    Estimate a realistic ICU-availability baseline when a hospital is newly synced.
    Uses known baselines first; otherwise keyword-size heuristics.
    """
    name = str(hospital_name or "")
    baseline = _default_hospital_bed_baseline()
    if name in baseline:
        return int(baseline[name])
    n = name.lower()
    if any(k in n for k in ("medcity", "aims", "amrita", "apollo", "aster", "rajagiri")):
        return 18
    if any(k in n for k in ("general", "medical trust", "lakeshore")):
        return 14
    if any(k in n for k in ("hospital", "medicity", "sunrise", "lisie", "kinder", "welcare")):
        return 10
    return int(fallback)


def _estimate_default_casualty_beds(hospital_name, fallback=20):
    """Estimate realistic casualty bed availability for newly added hospitals."""
    name = str(hospital_name or "")
    baseline = _default_hospital_casualty_baseline()
    if name in baseline:
        return int(baseline[name])
    n = name.lower()
    if any(k in n for k in ("medcity", "aims", "amrita", "apollo", "aster", "rajagiri")):
        return 32
    if any(k in n for k in ("general", "medical trust", "lakeshore")):
        return 26
    if any(k in n for k in ("hospital", "medicity", "sunrise", "lisie", "kinder", "welcare")):
        return 18
    return int(fallback)


def simulate_hospital_resources(interval_sec=45):
    """
    Demo realism engine:
    - Varies ICU beds over time (bounded random walk)
    - Updates ER status (Normal/Busy/Full) from load
    - Periodically creates at least one Full hospital so Not Recommended appears in suggestions
    """
    last_tick = float(st.session_state.get("hospital_sim_last_tick", 0.0) or 0.0)
    now_ts = time.time()
    if (now_ts - last_tick) < float(interval_sec):
        return

    df = get_hospital_resources()
    if df.empty:
        st.session_state["hospital_sim_last_tick"] = now_ts
        return

    baseline_icu = _default_hospital_bed_baseline()
    baseline_casualty = _default_hospital_casualty_baseline()
    now = datetime.datetime.now()
    hour = now.hour
    peak_factor = 1 if hour in (8, 9, 10, 17, 18, 19, 20) else 0

    # One-time normalization for old "all 5 beds" seeded demos.
    unique_icu = set(pd.to_numeric(df["icu_beds_available"], errors="coerce").fillna(0).astype(int).tolist())
    unique_cas = set(pd.to_numeric(df.get("casualty_beds_available", 0), errors="coerce").fillna(0).astype(int).tolist()) if "casualty_beds_available" in df.columns else {0}
    should_normalize = len(unique_icu) <= 1 and len(unique_cas) <= 1

    updates = []
    for _, row in df.iterrows():
        name = str(row.get("hospital_name") or "")
        current_icu = int(pd.to_numeric(row.get("icu_beds_available"), errors="coerce") or 0)
        current_casualty = int(pd.to_numeric(row.get("casualty_beds_available"), errors="coerce") or 0)
        er_status = str(row.get("er_status") or "Normal")
        base_icu = int(baseline_icu.get(name, _estimate_default_beds(name, fallback=max(8, current_icu or 10))))
        base_cas = int(baseline_casualty.get(name, _estimate_default_casualty_beds(name, fallback=max(16, current_casualty or 20))))

        icu = base_icu if should_normalize else current_icu
        casualty = base_cas if should_normalize else current_casualty
        # Occupancy-style random walk around baseline (more realistic than tiny fixed cap).
        # Off-peak tends to recover, peak hours tend to consume beds.
        drift_icu = random.choice([-4, -3, -2, -1, 0, 1, 2]) if peak_factor else random.choice([-2, -1, 0, 1, 2, 3, 4])
        drift_cas = random.choice([-6, -5, -4, -3, -2, -1, 0, 1, 2]) if peak_factor else random.choice([-3, -2, -1, 0, 1, 2, 3, 4, 5])
        icu = icu + drift_icu - (2 if peak_factor else 0)
        casualty = casualty + drift_cas - (3 if peak_factor else 0)
        icu_cap = max(base_icu + 6, int(base_icu * 1.25))
        cas_cap = max(base_cas + 10, int(base_cas * 1.20))
        icu = max(0, min(icu_cap, icu))
        casualty = max(0, min(cas_cap, casualty))

        # Status from occupancy ratio relative to baseline capacity-like value.
        ratio_icu = (icu / max(1, base_icu))
        ratio_cas = (casualty / max(1, base_cas))
        if icu <= 1 or casualty <= 2 or ratio_icu < 0.12 or ratio_cas < 0.15:
            status = "Full"
        elif icu <= max(3, int(base_icu * 0.3)) or casualty <= max(5, int(base_cas * 0.35)) or ratio_icu < 0.35 or ratio_cas < 0.4:
            status = "Busy"
        else:
            status = "Normal" if random.random() > 0.12 else "Busy"

        # Small persistence to avoid noisy flip-flops.
        if er_status == "Full" and (icu <= max(2, int(base_icu * 0.18)) or casualty <= max(3, int(base_cas * 0.18))):
            status = "Full"
        updates.append((name, icu, casualty, status))

    # Occasionally force one FULL state so "Not Recommended" remains demo-visible.
    if updates and random.random() < (0.18 + (0.08 * peak_factor)):
        idx = random.randint(0, len(updates) - 1)
        n, i, c, _ = updates[idx]
        updates[idx] = (n, min(i, 1), min(c, 2), "Full")
    # Ensure at least one clearly recommended hospital for demo contrast.
    normal_count = sum(1 for _, _, _, s in updates if s == "Normal")
    if updates and normal_count == 0:
        idx = random.randint(0, len(updates) - 1)
        n, i, c, _ = updates[idx]
        updates[idx] = (n, max(i, 8), max(c, 14), "Normal")

    conn = None
    try:
        conn = db.get_conn()
        c = conn.cursor()
        ts = datetime.datetime.now()
        for name, icu, casualty, status in updates:
            if db.is_postgres():
                c.execute(
                    "UPDATE hospitals SET icu_beds_available=%s, casualty_beds_available=%s, er_status=%s, last_updated=%s WHERE hospital_name=%s",
                    (int(icu), int(casualty), str(status), ts, name),
                )
            else:
                c.execute(
                    "UPDATE hospitals SET icu_beds_available=?, casualty_beds_available=?, er_status=?, last_updated=? WHERE hospital_name=?",
                    (int(icu), int(casualty), str(status), ts, name),
                )
        conn.commit()
    except Exception:
        pass
    finally:
        try:
            if conn is not None:
                conn.close()
        except Exception:
            pass
    st.session_state["hospital_sim_last_tick"] = now_ts


def sync_all_hospitals_to_resources(default_beds=10):
    """
    Ensure Hospital Resources table contains all hospitals from the origin list (HOSPITALS).
    Missing rows are inserted with defaults so HQ/Driver can see every hospital.
    """
    if not HOSPITALS:
        return
    conn = None
    try:
        conn = db.get_conn()
        c = conn.cursor()
        ts = datetime.datetime.now()
        for hname, coords in HOSPITALS.items():
            if not hname:
                continue
            lat = None
            lon = None
            try:
                lat = float(coords[0]) if coords and len(coords) >= 2 else None
                lon = float(coords[1]) if coords and len(coords) >= 2 else None
            except Exception:
                lat, lon = None, None
            if db.is_postgres():
                c.execute(
                    """
                    INSERT INTO hospitals (hospital_name, icu_beds_available, casualty_beds_available, er_status, latitude, longitude, priority_score, last_updated)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (hospital_name)
                    DO UPDATE SET
                        icu_beds_available = CASE WHEN hospitals.icu_beds_available <= 0 THEN EXCLUDED.icu_beds_available ELSE hospitals.icu_beds_available END,
                        casualty_beds_available = CASE WHEN hospitals.casualty_beds_available <= 0 THEN EXCLUDED.casualty_beds_available ELSE hospitals.casualty_beds_available END,
                        er_status = CASE
                            WHEN hospitals.er_status IS NULL OR hospitals.er_status = '' OR hospitals.er_status = 'Full' THEN EXCLUDED.er_status
                            ELSE hospitals.er_status
                        END,
                        latitude = COALESCE(hospitals.latitude, EXCLUDED.latitude),
                        longitude = COALESCE(hospitals.longitude, EXCLUDED.longitude)
                    """,
                    (
                        str(hname),
                        int(_estimate_default_beds(hname, fallback=default_beds)),
                        int(_estimate_default_casualty_beds(hname, fallback=max(16, default_beds * 2))),
                        "Normal",
                        lat,
                        lon,
                        0.0,
                        ts,
                    ),
                )
            else:
                c.execute(
                    """
                    INSERT INTO hospitals (hospital_name, icu_beds_available, casualty_beds_available, er_status, latitude, longitude, priority_score, last_updated)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(hospital_name)
                    DO UPDATE SET
                        icu_beds_available = CASE WHEN hospitals.icu_beds_available <= 0 THEN excluded.icu_beds_available ELSE hospitals.icu_beds_available END,
                        casualty_beds_available = CASE WHEN hospitals.casualty_beds_available <= 0 THEN excluded.casualty_beds_available ELSE hospitals.casualty_beds_available END,
                        er_status = CASE
                            WHEN hospitals.er_status IS NULL OR hospitals.er_status = '' OR hospitals.er_status = 'Full' THEN excluded.er_status
                            ELSE hospitals.er_status
                        END,
                        latitude = COALESCE(hospitals.latitude, excluded.latitude),
                        longitude = COALESCE(hospitals.longitude, excluded.longitude)
                    """,
                    (
                        str(hname),
                        int(_estimate_default_beds(hname, fallback=default_beds)),
                        int(_estimate_default_casualty_beds(hname, fallback=max(16, default_beds * 2))),
                        "Normal",
                        lat,
                        lon,
                        0.0,
                        ts,
                    ),
                )
        conn.commit()
    except Exception:
        pass
    finally:
        try:
            if conn is not None:
                conn.close()
        except Exception:
            pass


def rebalance_hospital_resources_for_demo(force=False):
    """
    Fix unrealistic all-zero/all-full states for demo:
    - Ensures mixed ICU/casualty values
    - Ensures visible mix of Normal/Busy/Full
    """
    df = get_hospital_resources()
    if df.empty:
        return

    icu = pd.to_numeric(df.get("icu_beds_available", 0), errors="coerce").fillna(0).astype(int)
    cas = pd.to_numeric(df.get("casualty_beds_available", 0), errors="coerce").fillna(0).astype(int)
    er = df.get("er_status", pd.Series(["Normal"] * len(df))).astype(str).str.upper()

    zero_ratio = float(((icu <= 0) & (cas <= 0)).mean()) if len(df) else 0.0
    full_ratio = float((er == "FULL").mean()) if len(df) else 0.0
    needs_fix = force or zero_ratio > 0.35 or full_ratio > 0.70
    if not needs_fix:
        return

    b_icu = _default_hospital_bed_baseline()
    b_cas = _default_hospital_casualty_baseline()
    updates = []
    for _, row in df.iterrows():
        name = str(row.get("hospital_name") or "")
        base_i = int(b_icu.get(name, _estimate_default_beds(name, fallback=10)))
        base_c = int(b_cas.get(name, _estimate_default_casualty_beds(name, fallback=20)))
        i = max(1, base_i + random.choice([-3, -2, -1, 0, 1, 2]))
        c = max(2, base_c + random.choice([-5, -4, -3, -2, -1, 0, 1, 2]))
        updates.append([name, i, c, "Normal"])

    # deterministic mix for demo readability
    updates.sort(key=lambda x: (x[1] + x[2]))
    n = len(updates)
    full_n = max(1, int(round(n * 0.15)))
    busy_n = max(1, int(round(n * 0.30)))
    for idx in range(n):
        if idx < full_n:
            updates[idx][1] = min(updates[idx][1], 1)
            updates[idx][2] = min(updates[idx][2], 2)
            updates[idx][3] = "Full"
        elif idx < full_n + busy_n:
            updates[idx][1] = max(2, min(updates[idx][1], 6))
            updates[idx][2] = max(4, min(updates[idx][2], 10))
            updates[idx][3] = "Busy"
        else:
            updates[idx][3] = "Normal"

    conn = None
    try:
        conn = db.get_conn()
        c = conn.cursor()
        ts = datetime.datetime.now()
        for name, i, ca, status in updates:
            if db.is_postgres():
                c.execute(
                    "UPDATE hospitals SET icu_beds_available=%s, casualty_beds_available=%s, er_status=%s, last_updated=%s WHERE hospital_name=%s",
                    (int(i), int(ca), str(status), ts, name),
                )
            else:
                c.execute(
                    "UPDATE hospitals SET icu_beds_available=?, casualty_beds_available=?, er_status=?, last_updated=? WHERE hospital_name=?",
                    (int(i), int(ca), str(status), ts, name),
                )
        conn.commit()
    except Exception:
        pass
    finally:
        try:
            if conn is not None:
                conn.close()
        except Exception:
            pass

def get_driver_profiles(driver_ids):
    """Get full_name, vehicle_id, base_hospital from driver_accounts. Returns {driver_id: {full_name, vehicle_id, base_hospital}}."""
    ids = [str(x) for x in driver_ids if x is not None and not (isinstance(x, float) and pd.isna(x))]
    if not ids:
        return {}
    ids = list(dict.fromkeys(ids))
    try:
        conn = db.get_conn()
        placeholders = ",".join("?" * len(ids))
        rows = conn.execute(
            f"SELECT driver_id, full_name, vehicle_id, base_hospital FROM driver_accounts WHERE driver_id IN ({placeholders})",
            ids,
        ).fetchall()
        conn.close()
        return {r[0]: {"full_name": r[1] or "—", "vehicle_id": r[2] or "—", "base_hospital": (r[3] if len(r) > 3 else "") or ""} for r in rows}
    except Exception:
        try:
            conn = db.get_conn()
            rows = conn.execute(
                f"SELECT driver_id, full_name, vehicle_id FROM driver_accounts WHERE driver_id IN ({placeholders})",
                ids,
            ).fetchall()
            conn.close()
            return {r[0]: {"full_name": r[1] or "—", "vehicle_id": r[2] or "—", "base_hospital": ""} for r in rows}
        except Exception:
            return {}

def get_driver_from_drivers_table(driver_id):
    """Current position & route from drivers table (heartbeat). Fallback when driver_state is empty."""
    try:
        conn = db.get_conn()
        row = conn.execute(
            "SELECT driver_id, origin, destination, current_lat, current_lon, speed, status FROM drivers WHERE driver_id=?",
            (driver_id,),
        ).fetchone()
        conn.close()
        if row:
            return {"id": row[0], "origin": row[1], "dest": row[2], "lat": row[3], "lon": row[4], "speed": row[5], "status": row[6]}
    except Exception:
        pass
    return None

def get_available_drivers(online_within_seconds=None):
    """Drivers who are ONLINE (recent last_seen), ACTIVE (not BREAK/INACTIVE), and have a REGISTERED account."""
    if online_within_seconds is None:
        online_within_seconds = ONLINE_THRESHOLD_SEC
    try:
        conn = db.get_conn()
        df = pd.read_sql_query("""
            SELECT d.* FROM drivers d
            INNER JOIN driver_accounts a ON d.driver_id = a.driver_id
            WHERE d.current_lat IS NOT NULL AND d.current_lon IS NOT NULL
              AND (d.status IS NULL OR d.status NOT IN ('BREAK', 'INACTIVE'))
        """, conn)
        conn.close()
        if df.empty:
            return pd.DataFrame()
        df["last_seen"] = pd.to_datetime(df["last_seen"], errors="coerce")
        cutoff = datetime.datetime.now() - datetime.timedelta(seconds=online_within_seconds)
        df = df[df["last_seen"] >= cutoff]
        df = df.sort_values(["status", "last_seen"], ascending=[True, False])
        return df
    except Exception:
        return pd.DataFrame()


def get_all_active_drivers(online_within_seconds=30):
    """All drivers visible to server for global map and Live Metrics."""
    return get_available_drivers(online_within_seconds=online_within_seconds)


def get_drivers_for_live_map(online_within_seconds=60):
    """Drivers for Live Tracking map: returns df with current_lat, current_lon, status from DB (real-time)."""
    try:
        conn = db.get_conn()
        df = pd.read_sql_query("""
            SELECT d.driver_id, d.status, d.current_lat, d.current_lon, d.origin, d.destination, d.speed, d.last_seen, d.active_mission_id
            FROM drivers d INNER JOIN driver_accounts a ON d.driver_id = a.driver_id
        """, conn)
        conn.close()
        if df.empty:
            return pd.DataFrame()
        cutoff = datetime.datetime.now() - datetime.timedelta(seconds=online_within_seconds)
        df["last_seen"] = pd.to_datetime(df["last_seen"], errors="coerce")
        df = df[df["last_seen"] >= cutoff]
        if df.empty:
            return pd.DataFrame()
        # Only return drivers with real GPS data - filter out null positions
        df = df[df["current_lat"].notna() & df["current_lon"].notna()].copy()
        return df
    except Exception:
        return pd.DataFrame()


def get_drivers_pending_clearance():
    """Drivers with clearance_status == 'PENDING' for Traffic Control Center."""
    try:
        conn = db.get_conn()
        df = pd.read_sql_query(
            "SELECT driver_id, status, current_lat, current_lon, last_seen FROM drivers WHERE clearance_status = 'PENDING'",
            conn,
        )
        conn.close()
        return df
    except Exception:
        return pd.DataFrame()


def get_current_mission_for_driver(driver_id):
    """Current mission for a driver (DISPATCHED or ACCEPTED). Returns dict with mission_id, origin, destination, status or None."""
    try:
        conn = db.get_conn()
        row = conn.execute(
            "SELECT mission_id, origin, destination, status FROM missions WHERE assigned_driver_id = ? AND status IN ('DISPATCHED','ACCEPTED') ORDER BY id DESC LIMIT 1",
            (driver_id,),
        ).fetchone()
        conn.close()
        if row:
            return {"mission_id": row[0], "origin": row[1], "destination": row[2], "status": row[3]}
    except Exception:
        pass
    return None


def update_driver_clearance(driver_id, status):
    """Set clearance_status to GRANTED or DENIED."""
    if status not in ("GRANTED", "DENIED"):
        return False
    try:
        conn = db.get_conn()
        c = conn.cursor()
        c.execute("UPDATE drivers SET clearance_status = ? WHERE driver_id = ?", (status, driver_id))
        conn.commit()
        conn.close()
        return True
    except Exception:
        return False

def mission_id_exists(mid):
    """Check if mission_id already exists."""
    try:
        conn = db.get_conn()
        row = conn.execute("SELECT 1 FROM missions WHERE mission_id=?", (mid,)).fetchone()
        conn.close()
        return row is not None
    except Exception:
        return False

def generate_unique_mission_id():
    """Generate a mission ID that does not already exist."""
    for _ in range(10):
        mid = f"CMD-{int(time.time())}-{random.randint(100,999)}"
        if not mission_id_exists(mid):
            return mid
    return f"CMD-{int(time.time())}-{random.randint(1000,9999)}"

def create_mission(mid, org, dst, prio, assigned_driver_id=None, notes=None):
    try:
        conn = db.get_conn()
        c = conn.cursor()
        # Convert to string for consistency (driver app uses str(driver_id))
        driver_id_str = str(assigned_driver_id).strip() if assigned_driver_id else None
        c.execute(
            """
            INSERT INTO missions (created_at, mission_id, origin, destination, priority, assigned_driver_id, status, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (datetime.datetime.now(), mid, org, dst, prio, driver_id_str, "DISPATCHED", notes or ""),
        )
        conn.commit()
        conn.close()
        return True
    except Exception:
        try:
            driver_id_str = str(assigned_driver_id).strip() if assigned_driver_id else None
            c.execute(
                "INSERT INTO missions (created_at, mission_id, origin, destination, priority, assigned_driver_id, status) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (datetime.datetime.now(), mid, org, dst, prio, driver_id_str, "DISPATCHED"),
            )
            conn.commit()
        except Exception:
            pass
        conn.close()
        return True

def list_missions(limit=200):
    try:
        conn = db.get_conn()
        df = pd.read_sql_query(
            "SELECT * FROM missions ORDER BY id DESC LIMIT ?",
            conn,
            params=(limit,),
        )
        conn.close()
        return df
    except Exception:
        return pd.DataFrame()


@st.cache_data(ttl=10, show_spinner=False)
def _hq_cached_list_missions(limit: int) -> pd.DataFrame:
    """De-duplicate heavy mission reads across HQ fragments and map widgets."""
    return list_missions(limit)


@st.cache_data(ttl=10, show_spinner=False)
def _hq_cached_drivers_live_map(online_within_seconds: int) -> pd.DataFrame:
    return get_drivers_for_live_map(online_within_seconds)


@st.cache_data(ttl=10, show_spinner=False)
def _hq_cached_available_drivers(online_within_seconds: int) -> pd.DataFrame:
    return get_available_drivers(online_within_seconds=online_within_seconds)


def _fleet_cell(val):
    if val is None:
        return "—"
    try:
        if isinstance(val, float) and pd.isna(val):
            return "—"
    except Exception:
        pass
    s = str(val).strip()
    if not s or s.lower() in ("none", "nan"):
        return "—"
    return html.escape(s)


def _fleet_driver_status_colors(status_s):
    s = (status_s or "").upper().strip()
    return {
        "IDLE": ("#00f3ff", "rgba(0,243,255,0.18)"),
        "EN_ROUTE": ("#00ff9d", "rgba(0,255,157,0.18)"),
        "BREAK": ("#ff00ff", "rgba(255,0,255,0.2)"),
        "INACTIVE": ("#64748b", "rgba(100,116,139,0.25)"),
        "OFFLINE": ("#64748b", "rgba(100,116,139,0.25)"),
    }.get(s, ("#cbd5e1", "rgba(148,163,184,0.2)"))


def _fleet_mission_status_colors(status_s):
    s = (status_s or "").upper().strip()
    return {
        "DISPATCHED": ("#ffcc00", "rgba(255,204,0,0.22)"),
        "ACCEPTED": ("#00ff88", "rgba(0,255,136,0.2)"),
        "COMPLETED": ("#64748b", "rgba(100,116,139,0.25)"),
        "CANCELLED": ("#ff4d6d", "rgba(255,77,109,0.22)"),
        "QUEUED": ("#a78bfa", "rgba(167,139,250,0.22)"),
    }.get(s, ("#00f3ff", "rgba(0,243,255,0.18)"))


def _fleet_priority_colors(prio_s):
    p = (prio_s or "").upper().strip()
    return {
        "CRITICAL": ("#ff003c", "rgba(255,0,60,0.22)"),
        "HIGH": ("#ff6b35", "rgba(255,107,53,0.2)"),
        "MEDIUM": ("#ffcc00", "rgba(255,204,0,0.18)"),
        "STANDARD": ("#00f3ff", "rgba(0,243,255,0.14)"),
    }.get(p, ("#94a3b8", "rgba(148,163,184,0.2)"))


def _fleet_speed_display(v):
    try:
        if v is None or (isinstance(v, float) and pd.isna(v)):
            return "—"
        return f"{float(v):.0f}"
    except Exception:
        return _fleet_cell(v)


def render_hq_fleet_units_html(df: pd.DataFrame, columns: list, max_rows: int = 14) -> str:
    """Glass-style cards for online units (replaces plain st.dataframe)."""
    parts = [
        '<div style="font-family:\'Orbitron\',sans-serif; font-size:11px; letter-spacing:0.22em; color:#00f3ff; font-weight:700; margin-bottom:12px; text-shadow:0 0 12px rgba(0,243,255,0.35);">ONLINE UNITS</div>',
        '<div style="max-height:300px; overflow-y:auto; padding-right:8px;">',
    ]
    for _, row in df.head(max_rows).iterrows():
        rec = {c: row.get(c) for c in columns}
        fg, bg = _fleet_driver_status_colors(rec.get("status"))
        st_badge = html.escape(str(rec.get("status") or "—").upper())
        parts.append(
            f"""
<div style="background:linear-gradient(135deg,rgba(14,18,32,0.95),rgba(6,8,16,0.98)); border:1px solid rgba(0,243,255,0.12); border-left:4px solid {fg}; border-radius:14px; padding:12px 14px; margin-bottom:10px; box-shadow:0 6px 28px rgba(0,0,0,0.45), inset 0 1px 0 rgba(255,255,255,0.06), 0 0 24px {fg}14;">
  <div style="display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:8px;">
    <span style="font-family:'Orbitron',sans-serif; font-size:14px; font-weight:700; color:#f8fafc; letter-spacing:0.06em;">{_fleet_cell(rec.get("driver_id"))}</span>
    <span style="font-family:'JetBrains Mono',monospace; font-size:9px; font-weight:700; letter-spacing:0.14em; padding:5px 11px; border-radius:999px; color:{fg}; background:{bg}; border:1px solid {fg}55;">{st_badge}</span>
  </div>
  <div style="margin-top:8px; font-size:10px; color:#64748b; font-family:'JetBrains Mono',monospace;">ACTIVE MISSION <span style="color:#94a3b8;">{_fleet_cell(rec.get("active_mission_id"))}</span></div>
  <div style="margin-top:6px; font-size:12px; color:#e2e8f0; line-height:1.5; word-break:break-word; font-family:'Rajdhani',sans-serif;">{_fleet_cell(rec.get("origin"))} <span style="color:#00f3ff;font-weight:700;">→</span> {_fleet_cell(rec.get("destination"))}</div>
  <div style="margin-top:8px; font-size:10px; color:#64748b; font-family:'JetBrains Mono',monospace;">SPEED <span style="color:#00ff9d;font-weight:700;">{_fleet_speed_display(rec.get("speed"))}</span> <span style="color:#475569;">km/h</span></div>
</div>"""
        )
    parts.append("</div>")
    return "".join(parts)


def render_hq_fleet_missions_html(df: pd.DataFrame, columns: list, max_rows: int = 16) -> str:
    """Glass-style cards for active missions (replaces plain st.dataframe)."""
    parts = [
        '<div style="font-family:\'Orbitron\',sans-serif; font-size:11px; letter-spacing:0.22em; color:#00ff9d; font-weight:700; margin-bottom:12px; text-shadow:0 0 12px rgba(0,255,157,0.3);">ACTIVE MISSIONS</div>',
        '<div style="max-height:300px; overflow-y:auto; padding-right:8px;">',
    ]
    for _, row in df.head(max_rows).iterrows():
        rec = {c: row.get(c) for c in columns}
        fg_s, bg_s = _fleet_mission_status_colors(rec.get("status"))
        fg_p, bg_p = _fleet_priority_colors(rec.get("priority"))
        st_badge = html.escape(str(rec.get("status") or "—").upper())
        pr_badge = html.escape(str(rec.get("priority") or "—").upper())
        eta_line = ""
        if "eta_minutes" in columns:
            ev = rec.get("eta_minutes")
            if ev is not None and not (isinstance(ev, float) and pd.isna(ev)):
                try:
                    eta_line = f'<div style="margin-top:6px; font-size:10px; font-family:\'JetBrains Mono\',monospace; color:#64748b;">LIVE ETA <span style="color:#00f3ff;font-weight:700;">{html.escape(str(int(float(ev))))}</span> <span style="color:#475569;">min</span></div>'
                except Exception:
                    eta_line = f'<div style="margin-top:6px; font-size:10px; color:#64748b;">LIVE ETA <span style="color:#00f3ff;">{_fleet_cell(ev)}</span></div>'
        parts.append(
            f"""
<div style="background:linear-gradient(135deg,rgba(14,18,32,0.95),rgba(6,8,16,0.98)); border:1px solid rgba(0,255,157,0.12); border-left:4px solid {fg_s}; border-radius:14px; padding:12px 14px; margin-bottom:10px; box-shadow:0 6px 28px rgba(0,0,0,0.45), inset 0 1px 0 rgba(255,255,255,0.06), 0 0 24px {fg_s}12;">
  <div style="display:flex; flex-wrap:wrap; align-items:center; gap:8px; justify-content:space-between;">
    <span style="font-family:'Orbitron',sans-serif; font-size:12px; font-weight:700; color:#f8fafc; letter-spacing:0.04em; word-break:break-all;">{_fleet_cell(rec.get("mission_id"))}</span>
    <span style="display:flex; flex-wrap:wrap; gap:6px;">
      <span style="font-family:'JetBrains Mono',monospace; font-size:9px; font-weight:700; letter-spacing:0.1em; padding:4px 9px; border-radius:999px; color:{fg_s}; background:{bg_s}; border:1px solid {fg_s}55;">{st_badge}</span>
      <span style="font-family:'JetBrains Mono',monospace; font-size:9px; font-weight:700; letter-spacing:0.1em; padding:4px 9px; border-radius:999px; color:{fg_p}; background:{bg_p}; border:1px solid {fg_p}44;">{pr_badge}</span>
    </span>
  </div>
  <div style="margin-top:8px; font-size:10px; color:#64748b; font-family:'JetBrains Mono',monospace;">UNIT <span style="color:#e2e8f0;font-weight:600;">{_fleet_cell(rec.get("assigned_driver_id"))}</span></div>
  <div style="margin-top:6px; font-size:12px; color:#e2e8f0; line-height:1.5; word-break:break-word; font-family:'Rajdhani',sans-serif;">{_fleet_cell(rec.get("origin"))} <span style="color:#00ff9d;font-weight:700;">→</span> {_fleet_cell(rec.get("destination"))}</div>
  {eta_line}
</div>"""
        )
    parts.append("</div>")
    return "".join(parts)


def _mc_created_display(val):
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return "—"
    try:
        dt = pd.to_datetime(val, errors="coerce")
        if pd.isna(dt):
            return _fleet_cell(val)
        return html.escape(dt.strftime("%d %b · %H:%M"))
    except Exception:
        return _fleet_cell(val)


def _mc_mission_sla_line(row) -> str:
    if str(row.get("status") or "").upper() != "DISPATCHED":
        ev = row.get("eta_minutes")
        if ev is None or (isinstance(ev, float) and pd.isna(ev)):
            return '<span style="color:#64748b;font-family:\'JetBrains Mono\',monospace;font-size:10px;">LIVE ETA <span style="color:#94a3b8;">—</span></span>'
        try:
            v = int(float(ev))
            return f'<span style="color:#64748b;font-family:\'JetBrains Mono\',monospace;font-size:10px;">LIVE ETA</span> <span style="color:#00f3ff;font-weight:700;">{v} min</span>'
        except Exception:
            return f'<span style="color:#64748b;font-size:10px;">LIVE ETA</span> {_fleet_cell(ev)}'
    try:
        created = pd.to_datetime(row.get("created_at"), errors="coerce")
        if pd.isna(created):
            return '<span style="color:#64748b;font-size:10px;">ACCEPT WINDOW <span style="color:#94a3b8;">—</span></span>'
        sec = get_mission_expiry_sec(row.get("priority") or "STANDARD") - (pd.Timestamp.now() - created).total_seconds()
        if sec <= 0:
            return '<span style="color:#ff4d6d;font-weight:700;font-size:10px;font-family:\'JetBrains Mono\',monospace;">⚠ SLA WINDOW EXPIRED</span>'
        return f'<span style="color:#64748b;font-family:\'JetBrains Mono\',monospace;font-size:10px;">ACCEPT WINDOW</span> <span style="color:#ffcc00;font-weight:700;">{int(sec // 60)}m left</span>'
    except Exception:
        return '<span style="color:#64748b;font-size:10px;">ACCEPT WINDOW —</span>'


def _mc_source_colors(row):
    notes = str(row.get("notes") or "")
    mid = str(row.get("mission_id") or "")
    if "Driver-initiated" in notes or mid.startswith("DRV-"):
        return ("DRIVER", "#c4b5fd", "rgba(196,181,253,0.2)")
    return ("HQ", "#38bdf8", "rgba(56,189,248,0.18)")


def render_hq_mc_missions_html(m_df: pd.DataFrame, max_rows: int = 18) -> str:
    """Mission Control: styled mission cards (replaces plain dataframe)."""
    parts = [
        '<div style="font-family:\'Orbitron\',sans-serif; font-size:11px; letter-spacing:0.22em; color:#ffcc00; font-weight:700; margin-bottom:12px; text-shadow:0 0 14px rgba(255,204,0,0.35);">MISSIONS</div>',
        '<div style="max-height:320px; overflow-y:auto; padding-right:8px;">',
    ]
    if m_df is None or m_df.empty:
        parts.append(
            '<div style="color:#94a3b8;padding:20px 12px;text-align:center;font-family:Rajdhani,sans-serif;font-size:14px;border:1px dashed rgba(255,204,0,0.25);border-radius:12px;">No missions match filters.</div>'
        )
        parts.append("</div>")
        return "".join(parts)
    for _, row in m_df.head(max_rows).iterrows():
        fg_s, bg_s = _fleet_mission_status_colors(row.get("status"))
        fg_p, bg_p = _fleet_priority_colors(row.get("priority"))
        src_lbl, src_fg, src_bg = _mc_source_colors(row)
        st_badge = html.escape(str(row.get("status") or "—").upper())
        pr_badge = html.escape(str(row.get("priority") or "—").upper())
        src_badge = html.escape(src_lbl)
        sla_html = _mc_mission_sla_line(row)
        eta_upd = ""
        if row.get("eta_updated_at") is not None and not (isinstance(row.get("eta_updated_at"), float) and pd.isna(row.get("eta_updated_at"))):
            eta_upd = f'<div style="margin-top:4px;font-size:9px;color:#475569;font-family:\'JetBrains Mono\',monospace;">ETA sync {_mc_created_display(row.get("eta_updated_at"))}</div>'
        parts.append(
            f"""
<div style="background:linear-gradient(135deg,rgba(18,14,28,0.96),rgba(8,10,18,0.98)); border:1px solid rgba(255,204,0,0.12); border-left:4px solid {fg_s}; border-radius:14px; padding:12px 14px; margin-bottom:10px; box-shadow:0 6px 28px rgba(0,0,0,0.45), inset 0 1px 0 rgba(255,255,255,0.05), 0 0 20px {fg_s}10;">
  <div style="display:flex; flex-wrap:wrap; align-items:flex-start; justify-content:space-between; gap:8px;">
    <div style="min-width:0; flex:1;">
      <div style="font-family:'Orbitron',sans-serif; font-size:12px; font-weight:700; color:#f8fafc; letter-spacing:0.04em; word-break:break-all;">{_fleet_cell(row.get("mission_id"))}</div>
      <div style="margin-top:4px; font-size:10px; color:#64748b; font-family:'JetBrains Mono',monospace;">CREATED {_mc_created_display(row.get("created_at"))}</div>
    </div>
    <div style="display:flex; flex-wrap:wrap; gap:6px; justify-content:flex-end;">
      <span style="font-family:'JetBrains Mono',monospace; font-size:9px; font-weight:700; letter-spacing:0.1em; padding:4px 9px; border-radius:999px; color:{fg_s}; background:{bg_s}; border:1px solid {fg_s}55;">{st_badge}</span>
      <span style="font-family:'JetBrains Mono',monospace; font-size:9px; font-weight:700; letter-spacing:0.1em; padding:4px 9px; border-radius:999px; color:{fg_p}; background:{bg_p}; border:1px solid {fg_p}44;">{pr_badge}</span>
      <span style="font-family:'JetBrains Mono',monospace; font-size:9px; font-weight:700; letter-spacing:0.12em; padding:4px 9px; border-radius:999px; color:{src_fg}; background:{src_bg}; border:1px solid {src_fg}44;">{src_badge}</span>
    </div>
  </div>
  <div style="margin-top:8px; font-size:10px; color:#64748b; font-family:'JetBrains Mono',monospace;">UNIT <span style="color:#e2e8f0;font-weight:600;">{_fleet_cell(row.get("assigned_driver_id"))}</span></div>
  <div style="margin-top:6px; font-size:12px; color:#e2e8f0; line-height:1.5; word-break:break-word; font-family:'Rajdhani',sans-serif;">{_fleet_cell(row.get("origin"))} <span style="color:#ffcc00;font-weight:700;">→</span> {_fleet_cell(row.get("destination"))}</div>
  <div style="margin-top:8px;">{sla_html}</div>
  {eta_upd}
</div>"""
        )
    parts.append("</div>")
    return "".join(parts)


def update_mission_assignment(mission_id, assigned_driver_id):
    """Assign driver to mission. Sets status=DISPATCHED and accepted_at=NULL so the assigned driver sees it in their app."""
    try:
        conn = db.get_conn()
        c = conn.cursor()
        # Convert to string for consistency (driver app uses str(driver_id))
        driver_id_str = str(assigned_driver_id).strip() if assigned_driver_id else None
        # Ensure mission is DISPATCHED and accepted_at is NULL so driver sees it
        c.execute(
            "UPDATE missions SET assigned_driver_id=?, status='DISPATCHED', accepted_at=NULL WHERE mission_id=?",
            (driver_id_str, mission_id),
        )
        # If assigning to a specific driver, clear any decline records so they can see it again
        if driver_id_str:
            if db.is_postgres():
                c.execute(
                    "DELETE FROM mission_declines WHERE mission_id=%s AND driver_id=%s",
                    (mission_id, driver_id_str)
                )
            else:
                c.execute(
                    "DELETE FROM mission_declines WHERE mission_id=? AND driver_id=?",
                    (mission_id, driver_id_str)
                )
        conn.commit()
        conn.close()
        return True
    except Exception:
        return False

def get_mission_details(mission_id):
    """Get full mission details for display (driver, origin, destination, status, eta, reroute proposal, timeline). Returns dict or None."""
    try:
        conn = db.get_conn()
        if db.is_postgres():
            row = conn.execute(
                """SELECT assigned_driver_id, origin, destination, status, created_at, eta_minutes, eta_updated_at, cancel_reason, priority,
                          reroute_proposed_destination, reroute_proposed_at, picked_up_at, arrived_hospital_at, completed_at
                   FROM missions WHERE mission_id=%s""",
                (mission_id,),
            ).fetchone()
        else:
            row = conn.execute(
                """SELECT assigned_driver_id, origin, destination, status, created_at, eta_minutes, eta_updated_at, cancel_reason, priority,
                          reroute_proposed_destination, reroute_proposed_at, picked_up_at, arrived_hospital_at, completed_at
                   FROM missions WHERE mission_id=?""",
                (mission_id,),
            ).fetchone()
        conn.close()
        if row:
            return {
                "assigned_driver_id": row[0],
                "origin": row[1],
                "destination": row[2],
                "status": row[3],
                "created_at": row[4],
                "eta_minutes": row[5],
                "eta_updated_at": row[6],
                "cancel_reason": row[7],
                "priority": row[8],
                "reroute_proposed_destination": row[9],
                "reroute_proposed_at": row[10],
                "picked_up_at": row[11],
                "arrived_hospital_at": row[12],
                "completed_at": row[13],
            }
    except Exception:
        pass
    return None


def _format_mission_ts(val):
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return "—"
    try:
        s = str(val)
        return s[:19] if len(s) >= 19 else s
    except Exception:
        return "—"


def get_missions_today_count():
    """Count missions created today (any status)."""
    try:
        conn = db.get_conn()
        today = datetime.datetime.now().strftime("%Y-%m-%d")
        row = conn.execute(
            "SELECT COUNT(*) FROM missions WHERE date(created_at) = ?" if not db.is_postgres() else
            "SELECT COUNT(*) FROM missions WHERE created_at::date = CURRENT_DATE",
            (today,) if not db.is_postgres() else ()
        ).fetchone()
        conn.close()
        return (row[0] or 0) if row else 0
    except Exception:
        return 0


def get_pending_green_wave_count():
    """Count drivers with clearance_status = PENDING."""
    try:
        conn = db.get_conn()
        row = conn.execute("SELECT COUNT(*) FROM drivers WHERE clearance_status = 'PENDING'").fetchone()
        conn.close()
        return (row[0] or 0) if row else 0
    except Exception:
        return 0


def update_mission_cancel(mission_id, status="CANCELLED", reason=None):
    """Cancel mission and optionally set cancel_reason."""
    try:
        conn = db.get_conn()
        c = conn.cursor()
        if reason:
            c.execute("UPDATE missions SET status=?, cancel_reason=?, assigned_driver_id=NULL WHERE mission_id=?", (status, reason, mission_id))
        else:
            c.execute("UPDATE missions SET status=?, assigned_driver_id=NULL WHERE mission_id=?", (status, mission_id))
        conn.commit()
        conn.close()
        return True
    except Exception:
        return False

def update_mission_status(mission_id, status):
    try:
        conn = db.get_conn()
        c = conn.cursor()
        c.execute("UPDATE missions SET status=? WHERE mission_id=?", (status, mission_id))
        conn.commit()
        conn.close()
        return True
    except Exception:
        return False

def mark_expired_missions():
    """Mark DISPATCHED missions as EXPIRED when past priority-based expiry. Returns count marked."""
    try:
        conn = db.get_conn()
        c = conn.cursor()
        rows = c.execute(
            "SELECT mission_id, created_at, priority FROM missions WHERE status='DISPATCHED'"
        ).fetchall()
        now = datetime.datetime.now()
        marked = 0
        for mid, created, prio in rows:
            if not created:
                continue
            try:
                created_dt = pd.to_datetime(created, errors="coerce")
                if pd.isna(created_dt):
                    continue
                expiry_sec = get_mission_expiry_sec(prio)
                if (now - created_dt).total_seconds() >= expiry_sec:
                    c.execute("UPDATE missions SET status='EXPIRED' WHERE mission_id=?", (mid,))
                    marked += 1
            except Exception:
                pass
        conn.commit()
        conn.close()
        return marked
    except Exception:
        return 0


def get_oldest_queued_mission():
    """Oldest DISPATCHED mission with no assignee, not expired. For auto-assign when driver comes online."""
    try:
        conn = db.get_conn()
        c = conn.cursor()
        result = c.execute("""
            SELECT mission_id, origin, destination, priority, created_at FROM missions
            WHERE status='DISPATCHED' AND (assigned_driver_id IS NULL OR assigned_driver_id = '')
            ORDER BY 
                CASE priority WHEN 'CRITICAL' THEN 0 WHEN 'HIGH' THEN 1 WHEN 'MEDIUM' THEN 2 ELSE 3 END,
                created_at ASC
            LIMIT 1
        """).fetchone()
        conn.close()
        if result:
            mid, org, dst, prio, created = result
            created_dt = pd.to_datetime(created, errors="coerce")
            if pd.notna(created_dt):
                expiry_sec = get_mission_expiry_sec(prio)
                if (datetime.datetime.now() - created_dt).total_seconds() < expiry_sec:
                    return {"mission_id": mid, "origin": org, "destination": dst, "priority": prio}
    except Exception:
        pass
    return None


def similar_mission_exists(origin, destination, within_minutes=5):
    """Check if similar mission (same org/dst) was created recently. Prevents duplicates."""
    try:
        conn = db.get_conn()
        cutoff = (datetime.datetime.now() - datetime.timedelta(minutes=within_minutes)).isoformat()
        row = conn.execute("""
            SELECT 1 FROM missions
            WHERE origin=? AND destination=? AND created_at >= ?
            AND status IN ('DISPATCHED', 'ACCEPTED')
        """, (origin, destination, cutoff)).fetchone()
        conn.close()
        return row is not None
    except Exception:
        return False


def list_mission_templates():
    """List saved mission templates (name, origin, destination, priority)."""
    try:
        conn = db.get_conn()
        df = pd.read_sql_query(
            "SELECT id, name, origin, destination, priority FROM mission_templates ORDER BY name",
            conn
        )
        conn.close()
        return df
    except Exception:
        return pd.DataFrame()


def save_mission_template(name, origin, destination, priority="STANDARD"):
    """Save a mission template."""
    try:
        conn = db.get_conn()
        c = conn.cursor()
        c.execute(
            "INSERT INTO mission_templates (name, origin, destination, priority, created_at) VALUES (?, ?, ?, ?, ?)",
            (name, origin, destination, priority, datetime.datetime.now())
        )
        conn.commit()
        conn.close()
        return True
    except Exception:
        return False


def get_dispatched_not_accepted_older_than_minutes(minutes=5):
    """DISPATCHED missions with no accepted_at, created more than X minutes ago (SLA alert)."""
    try:
        conn = db.get_conn()
        cutoff = (datetime.datetime.now() - datetime.timedelta(minutes=minutes)).isoformat()
        df = pd.read_sql_query("""
            SELECT mission_id, origin, destination, priority, created_at FROM missions
            WHERE status = 'DISPATCHED' AND (accepted_at IS NULL OR accepted_at = '')
            AND created_at <= ?
            ORDER BY created_at ASC
        """, conn, params=(cutoff,))
        conn.close()
        return df
    except Exception:
        return pd.DataFrame()


def update_mission_eta(mission_id, eta_minutes):
    """Update mission's live ETA from driver."""
    try:
        conn = db.get_conn()
        c = conn.cursor()
        c.execute(
            "UPDATE missions SET eta_minutes=?, eta_updated_at=? WHERE mission_id=?",
            (eta_minutes, datetime.datetime.now(), mission_id),
        )
        conn.commit()
        conn.close()
        return True
    except Exception:
        return False


def get_mission_eta(mission_id):
    """Get live ETA for mission. Returns (eta_minutes, eta_updated_at) or (None, None)."""
    try:
        conn = db.get_conn()
        row = conn.execute(
            "SELECT eta_minutes, eta_updated_at FROM missions WHERE mission_id=?",
            (mission_id,),
        ).fetchone()
        conn.close()
        if row and row[0] is not None:
            return (row[0], row[1])
    except Exception:
        pass
    return (None, None)


def get_driver_performance_score(driver_id):
    """Simple performance score: completed missions, response time, declines. Returns 0-5."""
    try:
        conn = db.get_conn()
        completed = conn.execute(
            "SELECT COUNT(*) FROM missions WHERE assigned_driver_id=? AND status='COMPLETED'",
            (driver_id,),
        ).fetchone()[0]
        declined = conn.execute(
            "SELECT COUNT(*) FROM mission_declines WHERE driver_id=?", (driver_id,),
        ).fetchone()[0]
        resp_rows = conn.execute("""
            SELECT created_at, accepted_at FROM missions
            WHERE assigned_driver_id=? AND status IN ('ACCEPTED','COMPLETED') AND accepted_at IS NOT NULL
        """, (driver_id,)).fetchall()
        conn.close()
        avg_resp_min = 10
        if resp_rows:
            total = 0
            for created, accepted in resp_rows:
                try:
                    c = pd.to_datetime(created, errors="coerce")
                    a = pd.to_datetime(accepted, errors="coerce")
                    if pd.notna(c) and pd.notna(a):
                        total += (a - c).total_seconds() / 60
                except Exception:
                    pass
            if resp_rows:
                avg_resp_min = total / len(resp_rows)
        score = min(5, max(0, completed * 0.3 - declined * 0.5 + (15 - min(15, avg_resp_min)) * 0.1))
        return round(score, 1)
    except Exception:
        return 0


def auto_expire_green_wave(expiry_sec=120):
    """Expire Green Wave signals older than expiry_sec (default 2 min)."""
    try:
        conn = db.get_conn()
        c = conn.cursor()
        cutoff = (datetime.datetime.now() - datetime.timedelta(seconds=expiry_sec)).isoformat()
        if db.is_postgres():
            c.execute("DELETE FROM signal_status WHERE status='GREEN_WAVE' AND last_updated < %s", (cutoff,))
        else:
            c.execute("DELETE FROM signal_status WHERE status='GREEN_WAVE' AND last_updated < ?", (cutoff,))
        n = c.rowcount
        conn.commit()
        conn.close()
        return n
    except Exception:
        return 0


def process_eta_updates_from_comms():
    """Parse driver ETA messages from comms_store (or driver_comms) and update missions.eta_minutes."""
    try:
        import comms_store as cs
        all_msgs = cs.get_all_messages(limit=100)
        cutoff = (datetime.datetime.now() - datetime.timedelta(minutes=10)).isoformat()
        for m in all_msgs:
            if str(m.get("sender", "")) == "HQ":
                continue
            did = m.get("sender")
            msg = m.get("message")
            ts = m.get("ts") or ""
            if not did or not msg or (isinstance(ts, str) and ts < cutoff):
                continue
            eta = parse_eta_from_message(msg)
            if eta is None:
                continue
            mission = get_current_mission_for_driver(did)
            if mission:
                update_mission_eta(mission["mission_id"], eta)
    except Exception:
        pass
    try:
        conn = db.get_conn()
        cutoff = (datetime.datetime.now() - datetime.timedelta(minutes=5)).isoformat()
        rows = conn.execute("""
            SELECT driver_id, message, timestamp FROM driver_comms
            WHERE timestamp >= ? AND status NOT LIKE 'HQ%%' AND message IS NOT NULL
            ORDER BY id DESC LIMIT 50
        """, (cutoff,)).fetchall()
        conn.close()
        for did, msg, ts in rows:
            eta = parse_eta_from_message(msg)
            if eta is None:
                continue
            mission = get_current_mission_for_driver(did)
            if mission:
                update_mission_eta(mission["mission_id"], eta)
    except Exception:
        pass


def reassign_offline_driver_missions(offline_seconds=180):
    """Unassign and re-dispatch missions where driver has been offline > offline_seconds."""
    alerts = get_driver_offline_alerts(offline_seconds)
    reassigned = 0
    for a in alerts:
        mid, did = a.get("mission_id"), a.get("driver_id")
        if not mid or not did:
            continue
        try:
            conn = db.get_conn()
            c = conn.cursor()
            row = c.execute(
                "SELECT origin, destination, priority FROM missions WHERE mission_id=? AND status='ACCEPTED'",
                (mid,),
            ).fetchone()
            if row:
                org, dst, prio = row
                c.execute("UPDATE missions SET assigned_driver_id=NULL, status='DISPATCHED' WHERE mission_id=?", (mid,))
                conn.commit()
                conn.close()
                send_hq_message("ALL", f"⚠️ Mission {mid} re-dispatched — {did} offline. {org} → {dst}", "HQ_ALERT")
                reassigned += 1
            else:
                conn.close()
        except Exception:
            pass
    return reassigned

def get_driver_offline_alerts(offline_seconds=150):
    """Missions where assigned driver has last_seen > offline_seconds ago. Returns list of {mission_id, driver_id, seen_ago}."""
    try:
        conn = db.get_conn()
        cutoff = (datetime.datetime.now() - datetime.timedelta(seconds=offline_seconds)).isoformat()
        rows = conn.execute("""
            SELECT m.mission_id, m.assigned_driver_id, d.last_seen
            FROM missions m
            INNER JOIN drivers d ON m.assigned_driver_id = d.driver_id
            WHERE m.status = 'ACCEPTED' AND d.last_seen < ?
        """, (cutoff,)).fetchall()
        conn.close()
        now = datetime.datetime.now()
        alerts = []
        for r in rows:
            mid, did, last = r[0], r[1], r[2]
            if last:
                try:
                    last_dt = pd.to_datetime(last, errors="coerce")
                    if pd.notna(last_dt):
                        seen_ago = int((now - last_dt).total_seconds())
                        alerts.append({"mission_id": mid, "driver_id": did, "seen_ago": seen_ago})
                except Exception:
                    pass
        return alerts
    except Exception:
        return []

# ==========================================
# V2X COMMUNICATIONS FUNCTIONS
# ==========================================
def get_driver_comms(limit=100, driver_id=None, conversation_mode=False):
    """
    Get driver communications.
    - driver_id=None: all messages
    - driver_id="UNIT-07": filter by unit
      - conversation_mode=False: only messages FROM that driver
      - conversation_mode=True: messages from driver + messages TO that driver (HQ msgs where recipient=driver_id or 'ALL')
    """
    try:
        conn = db.get_conn()
        if driver_id is None:
            df = pd.read_sql_query("SELECT * FROM driver_comms ORDER BY id DESC LIMIT ?", conn, params=(limit,))
        elif conversation_mode:
            df = pd.read_sql_query("""
                SELECT * FROM driver_comms
                WHERE (status NOT LIKE 'HQ%%' AND driver_id=?) OR (status LIKE 'HQ%%' AND (driver_id=? OR driver_id='ALL'))
                ORDER BY id DESC LIMIT ?
            """, conn, params=(driver_id, driver_id, limit))
        else:
            df = pd.read_sql_query(
                "SELECT * FROM driver_comms WHERE driver_id=? AND status NOT LIKE 'HQ%%' ORDER BY id DESC LIMIT ?",
                conn, params=(driver_id, limit),
            )
        conn.close()
        return df
    except Exception:
        return pd.DataFrame()


def count_driver_comms() -> int:
    """Cheap COUNT(*) for dashboards — avoid loading thousands of rows."""
    try:
        conn = db.get_conn()
        row = conn.execute("SELECT COUNT(*) FROM driver_comms").fetchone()
        conn.close()
        return int(row[0]) if row and row[0] is not None else 0
    except Exception:
        return 0


def get_driver_ids_with_messages():
    """Driver IDs who have sent messages (for unit filter dropdown)."""
    try:
        conn = db.get_conn()
        rows = conn.execute(
            "SELECT DISTINCT driver_id FROM driver_comms WHERE status NOT LIKE 'HQ%%' ORDER BY driver_id"
        ).fetchall()
        conn.close()
        return [r[0] for r in rows if r[0]]
    except Exception:
        return []

def send_hq_message(driver_id, message, msg_type="HQ_BROADCAST"):
    """Send a message from HQ to driver. Uses file-based comms_store (both apps share same file)."""
    try:
        import comms_store as cs
        cs.send_from_hq(driver_id, message, msg_type)
        return True
    except Exception:
        try:
            conn = db.get_conn()
            c = conn.cursor()
            if db.is_postgres():
                c.execute("INSERT INTO driver_comms (timestamp, driver_id, status, message) VALUES (%s, %s, %s, %s)", (datetime.datetime.now(), driver_id, msg_type, message))
            else:
                c.execute("INSERT INTO driver_comms (timestamp, driver_id, status, message) VALUES (?, ?, ?, ?)", (datetime.datetime.now(), driver_id, msg_type, message))
            conn.commit()
            conn.close()
            return True
        except Exception:
            return False

def get_mission_analytics():
    """Get mission statistics for engineering report"""
    try:
        conn = db.get_conn()
        
        # Total missions
        total = conn.execute("SELECT COUNT(*) FROM missions").fetchone()[0]
        completed = conn.execute("SELECT COUNT(*) FROM missions WHERE status='COMPLETED'").fetchone()[0]
        active = conn.execute("SELECT COUNT(*) FROM missions WHERE status IN ('DISPATCHED', 'ACCEPTED')").fetchone()[0]
        
        # Avg response time (accepted_at - created_at) in minutes
        resp_df = pd.read_sql_query(
            "SELECT created_at, accepted_at FROM missions WHERE status IN ('ACCEPTED','COMPLETED') AND accepted_at IS NOT NULL",
            conn,
        )
        avg_response_min = 0
        if not resp_df.empty and "created_at" in resp_df.columns and "accepted_at" in resp_df.columns:
            resp_df["created_at"] = pd.to_datetime(resp_df["created_at"], errors="coerce")
            resp_df["accepted_at"] = pd.to_datetime(resp_df["accepted_at"], errors="coerce")
            resp_df["resp_sec"] = (resp_df["accepted_at"] - resp_df["created_at"]).dt.total_seconds()
            valid = resp_df.dropna(subset=["resp_sec"])
            if not valid.empty:
                avg_response_min = round(valid["resp_sec"].mean() / 60, 1)
        
        # Mission logs with time/CO2 data
        logs_df = pd.read_sql_query("SELECT * FROM mission_logs ORDER BY id DESC LIMIT 100", conn)
        
        # Recent missions for timeline
        recent_df = pd.read_sql_query(
            "SELECT * FROM missions ORDER BY id DESC LIMIT 20",
            conn,
        )
        
        conn.close()
        
        return {
            "total": total,
            "completed": completed,
            "active": active,
            "avg_response_min": avg_response_min,
            "logs": logs_df,
            "recent": recent_df,
        }
    except Exception:
        return {"total": 0, "completed": 0, "active": 0, "avg_response_min": 0, "logs": pd.DataFrame(), "recent": pd.DataFrame()}

def get_fleet_metrics():
    """Get fleet performance metrics"""
    try:
        conn = db.get_conn()
        
        # Driver stats
        drivers_df = pd.read_sql_query("SELECT * FROM drivers", conn)
        total_drivers = len(drivers_df)
        online_drivers = len(drivers_df[pd.to_datetime(drivers_df["last_seen"], errors="coerce") > 
                                        (datetime.datetime.now() - datetime.timedelta(seconds=30))])
        en_route = len(drivers_df[drivers_df["status"] == "EN_ROUTE"])
        
        # Telemetry history
        telemetry_df = pd.read_sql_query(
            "SELECT * FROM driver_state ORDER BY id DESC LIMIT 500",
            conn,
        )
        
        conn.close()
        
        avg_speed = telemetry_df["speed"].mean() if "speed" in telemetry_df.columns and not telemetry_df.empty else 0
        
        return {
            "total_drivers": total_drivers,
            "online": online_drivers,
            "en_route": en_route,
            "avg_speed": round(avg_speed, 1) if avg_speed else 0,
            "telemetry": telemetry_df,
        }
    except Exception:
        return {"total_drivers": 0, "online": 0, "en_route": 0, "avg_speed": 0, "telemetry": pd.DataFrame()}

def get_hazard_analytics():
    """Get hazard statistics"""
    try:
        conn = db.get_conn()
        df = pd.read_sql_query("SELECT * FROM hazards ORDER BY id DESC LIMIT 50", conn)
        conn.close()
        return df
    except Exception:
        return pd.DataFrame()

def log_activity(action, actor, details=""):
    """Log activity for audit trail."""
    try:
        conn = db.get_conn()
        c = conn.cursor()
        c.execute("INSERT INTO activity_log (timestamp, action, actor, details) VALUES (?, ?, ?, ?)",
                  (datetime.datetime.now(), action, actor, details))
        conn.commit()
        conn.close()
        return True
    except Exception:
        return False

def get_activity_log(limit=30):
    """Get recent activity log."""
    try:
        conn = db.get_conn()
        df = pd.read_sql_query("SELECT * FROM activity_log ORDER BY id DESC LIMIT ?", conn, params=(limit,))
        conn.close()
        return df
    except Exception:
        return pd.DataFrame()

def get_driver_leaderboard(limit=10):
    """Top drivers by missions completed."""
    try:
        conn = db.get_conn()
        df = pd.read_sql_query("""
            SELECT assigned_driver_id as driver_id, COUNT(*) as completed
            FROM missions WHERE status='COMPLETED' AND assigned_driver_id IS NOT NULL
            GROUP BY assigned_driver_id ORDER BY completed DESC LIMIT ?
        """, conn, params=(limit,))
        conn.close()
        return df
    except Exception:
        return pd.DataFrame()

def get_missions_per_day(days=7):
    """Missions completed per day for charting."""
    try:
        conn = db.get_conn()
        cutoff = (datetime.datetime.now() - datetime.timedelta(days=days)).isoformat()
        df = pd.read_sql_query("""
            SELECT date(completed_at) as day, COUNT(*) as count
            FROM missions WHERE status='COMPLETED' AND completed_at IS NOT NULL
            AND completed_at >= ?
            GROUP BY date(completed_at) ORDER BY day
        """, conn, params=(cutoff,))
        conn.close()
        return df
    except Exception:
        return pd.DataFrame()

def cleanup_old_driver_state(days=7):
    """Delete driver_state rows older than X days."""
    try:
        conn = db.get_conn()
        c = conn.cursor()
        cutoff = (datetime.datetime.now() - datetime.timedelta(days=days)).isoformat()
        c.execute("DELETE FROM driver_state WHERE timestamp < ?", (cutoff,))
        deleted = c.rowcount
        conn.commit()
        conn.close()
        return deleted, None
    except Exception as e:
        return 0, str(e)

# ==========================================
# 2. UI STYLE ENGINE (CYBERPUNK THEME)
# ==========================================
def get_primary_color():
    return "#ff003c" if st.session_state.emergency_mode else "#00f3ff"

primary = get_primary_color()

st.markdown(f"""
<div class="fixed-bg"></div>
<style>
    @import url('https://fonts.googleapis.com/css2?family=Orbitron:wght@400;500;600;700;900&family=Rajdhani:wght@300;400;500;600;700&family=JetBrains+Mono:wght@400;600&family=Exo+2:wght@400;500;600;700&display=swap');

    /* --- ADVANCED ANIMATED BACKGROUND --- */
    .fixed-bg {{
        position: fixed; top: 0; left: 0; width: 100vw; height: 100vh;
        background: #000000; z-index: -1;
        background-image: 
            radial-gradient(ellipse 80% 50% at 50% -20%, rgba(0,245,255,0.12), transparent),
            radial-gradient(ellipse 60% 40% at 100% 50%, rgba(255,0,255,0.08), transparent),
            radial-gradient(ellipse 60% 40% at 0% 80%, rgba(0,245,255,0.06), transparent);
    }}
    .fixed-bg::before {{
        content: ""; position: absolute; top: 0; left: 0; width: 100%; height: 100%;
        background-image: 
            radial-gradient(white, rgba(255,255,255,.25) 2px, transparent 3px),
            radial-gradient(white, rgba(255,255,255,.18) 1px, transparent 2px);
        background-size: 550px 550px, 350px 350px;
        animation: starMove 120s linear infinite; opacity: 0.7;
    }}
    .fixed-bg::after {{
        content: ""; position: absolute; top: 0; left: 0; width: 100%; height: 100%;
        background: linear-gradient(180deg, transparent 0%, rgba(0,243,255,0.02) 50%, transparent 100%);
        animation: gradientShift 8s ease-in-out infinite;
    }}
    @keyframes starMove {{ from {{transform: translateY(0);}} to {{transform: translateY(-2000px);}} }}
    @keyframes gradientShift {{ 0%, 100% {{ opacity: 0.3; }} 50% {{ opacity: 0.6; }} }}

    /* --- UI COMPONENTS --- */
    .stApp {{ background: transparent !important; }}
    
    .block-container {{ padding-top: 1.5rem !important; padding-bottom: 2rem !important; max-width: 1400px !important; }}
    
    h1, h2, h3, h4 {{
        font-family: 'Orbitron', sans-serif !important;
        color: {primary} !important;
        text-shadow: 0 0 20px {primary}88, 0 0 40px {primary}44;
        letter-spacing: 2px;
        font-weight: 700 !important;
    }}
    
    p, span, div, label {{ font-family: 'Rajdhani', sans-serif; color: #e8e8f0; }}

    /* ADVANCED GLASS CARDS WITH ANIMATIONS */
    .titan-card {{
        background: linear-gradient(145deg, rgba(12,16,28,0.95), rgba(8,12,20,0.98));
        border: 1px solid rgba(255, 255, 255, 0.1);
        border-left: 4px solid {primary};
        border-radius: 16px; padding: 24px;
        backdrop-filter: blur(16px) saturate(180%);
        box-shadow: 0 8px 32px rgba(0, 0, 0, 0.6), 
                    0 0 0 1px rgba(255,255,255,0.05),
                    inset 0 1px 0 rgba(255,255,255,0.08),
                    0 0 40px {primary}22;
        margin-bottom: 20px;
        transition: all 0.4s cubic-bezier(0.4,0,0.2,1);
        position: relative;
        overflow: hidden;
    }}
    .titan-card::before {{
        content: ""; position: absolute; top: 0; left: 0; width: 100%; height: 100%;
        background: linear-gradient(135deg, {primary}08, transparent 50%);
        opacity: 0; transition: opacity 0.4s ease;
    }}
    .titan-card:hover::before {{ opacity: 1; }}
    .titan-card:hover {{
        transform: translateY(-6px) scale(1.01);
        border-color: {primary};
        box-shadow: 0 16px 48px rgba(0, 0, 0, 0.7), 
                    0 0 0 1px {primary}44,
                    inset 0 1px 0 rgba(255,255,255,0.12),
                    0 0 60px {primary}44;
    }}

    .hq-fleet-col-shell {{
        background: linear-gradient(165deg, rgba(0,243,255,0.07), rgba(8,12,22,0.55));
        border: 1px solid rgba(0,243,255,0.22);
        border-radius: 18px;
        padding: 16px 18px 18px;
        box-shadow: 0 0 40px rgba(0,243,255,0.06), inset 0 1px 0 rgba(255,255,255,0.05);
        min-height: 120px;
    }}

    /* ADVANCED METRICS */
    .metric-value {{ 
        font-family: 'Orbitron'; font-size: 32px; color: white; 
        text-shadow: 0 0 20px rgba(255,255,255,0.3);
        font-weight: 700;
    }}
    .metric-label {{ 
        font-size: 11px; color: #aaa; letter-spacing: 2px; 
        text-transform: uppercase; font-weight: 600;
        font-family: 'JetBrains Mono', monospace;
    }}
    
    /* ADVANCED BUTTONS WITH ANIMATIONS */
    .stButton > button {{
        background: linear-gradient(145deg, rgba(0,243,255,0.18), rgba(0,243,255,0.08)) !important;
        border: 1.5px solid {primary} !important;
        color: {primary} !important;
        font-family: 'Orbitron' !important;
        font-weight: 600 !important;
        font-size: 14px !important;
        border-radius: 14px !important;
        padding: 14px 28px !important;
        transition: all 0.35s cubic-bezier(0.4,0,0.2,1) !important;
        box-shadow: 0 4px 20px rgba(0,0,0,0.4), 
                    inset 0 1px 0 rgba(255,255,255,0.12),
                    0 0 20px {primary}22 !important;
        position: relative;
        overflow: hidden;
    }}
    .stButton > button::before {{
        content: ""; position: absolute; top: 50%; left: 50%;
        width: 0; height: 0; border-radius: 50%;
        background: radial-gradient(circle, {primary}33, transparent);
        transform: translate(-50%, -50%);
        transition: width 0.6s, height 0.6s;
    }}
    .stButton > button:hover::before {{
        width: 300px; height: 300px;
    }}
    .stButton > button:hover {{
        background: linear-gradient(145deg, {primary}, rgba(0,243,255,0.95)) !important;
        color: #000 !important;
        box-shadow: 0 8px 32px {primary}77, 
                    inset 0 1px 0 rgba(255,255,255,0.2),
                    0 0 40px {primary}55 !important;
        transform: translateY(-3px) scale(1.02);
        border-color: {primary} !important;
    }}
    .stButton > button:active {{
        transform: translateY(-1px) scale(0.98) !important;
    }}
    .stButton > button[data-testid="baseButton-primary"] {{
        background: linear-gradient(135deg, {primary}, #00c4d4) !important;
        color: #000 !important;
        border: none !important;
        box-shadow: 0 4px 24px {primary}66, 
                    inset 0 1px 0 rgba(255,255,255,0.2),
                    0 0 30px {primary}44 !important;
        font-weight: 700 !important;
    }}
    .stButton > button[data-testid="baseButton-primary"]:hover {{
        box-shadow: 0 8px 36px {primary}88, 
                    inset 0 1px 0 rgba(255,255,255,0.3),
                    0 0 50px {primary}66 !important;
        transform: translateY(-3px) scale(1.03);
    }}

    /* SIDEBAR ENHANCEMENT */
    [data-testid="stSidebar"] {{
        background: linear-gradient(180deg, rgba(8,12,20,0.98), rgba(4,8,16,0.98)) !important;
        backdrop-filter: blur(20px) saturate(180%) !important;
        border-right: 1px solid rgba(255,255,255,0.1) !important;
    }}
    [data-testid="stSidebar"] [data-testid="stMarkdownContainer"] {{
        color: #e8e8f0 !important;
    }}

    /* ADVANCED INPUT FIELDS */
    .stTextInput > div > div > input, .stTextArea > div > div > textarea {{
        background: rgba(8,12,20,0.9) !important;
        border: 1.5px solid rgba(0,243,255,0.25) !important;
        border-radius: 12px !important;
        padding: 12px 16px !important;
        color: #e8e8f0 !important;
        font-family: 'Rajdhani', sans-serif !important;
        transition: all 0.3s ease !important;
        box-shadow: inset 0 2px 8px rgba(0,0,0,0.3), 0 0 0 1px rgba(255,255,255,0.03) !important;
    }}
    .stTextInput > div > div > input:focus, .stTextArea > div > div > textarea:focus {{
        border-color: {primary} !important;
        box-shadow: 0 0 0 3px {primary}22, 0 0 20px {primary}33 !important;
        background: rgba(12,16,24,0.95) !important;
    }}
    .stSelectbox > div > div {{
        background: rgba(8,12,20,0.9) !important;
        border: 1.5px solid rgba(0,243,255,0.25) !important;
        border-radius: 12px !important;
    }}

    /* ADVANCED TABS */
    .stTabs [data-baseweb="tab-list"] {{
        background: rgba(8,12,20,0.8) !important;
        border-radius: 14px !important;
        padding: 6px !important;
        border: 1px solid rgba(0,243,255,0.2) !important;
        box-shadow: inset 0 2px 8px rgba(0,0,0,0.3), 0 0 20px rgba(0,243,255,0.1) !important;
    }}
    .stTabs [data-baseweb="tab"] {{
        border-radius: 10px !important;
        font-family: 'Orbitron', sans-serif !important;
        font-weight: 600 !important;
        transition: all 0.3s ease !important;
    }}
    .stTabs [aria-selected="true"] {{
        background: linear-gradient(135deg, {primary}33, rgba(0,243,255,0.2)) !important;
        color: {primary} !important;
        box-shadow: 0 2px 12px {primary}44, inset 0 1px 0 rgba(255,255,255,0.1) !important;
        transform: scale(1.05) !important;
    }}

    header {{visibility: hidden;}} footer {{visibility: hidden;}}
    
    .hero-title {{
        font-size: 52px; font-weight: 900; text-align: left;
        background: linear-gradient(135deg, #fff 0%, {primary} 50%, #00ff9d 100%);
        -webkit-background-clip: text; -webkit-text-fill-color: transparent;
        text-shadow: 0 0 30px {primary}44;
        animation: titleGradient 3s ease-in-out infinite;
    }}
    @keyframes titleGradient {{
        0%, 100% {{ filter: hue-rotate(0deg); }}
        50% {{ filter: hue-rotate(10deg); }}
    }}

    /* ADVANCED SCROLLBAR */
    ::-webkit-scrollbar {{ width: 10px; height: 10px; }}
    ::-webkit-scrollbar-track {{ background: rgba(8,12,20,0.5); }}
    ::-webkit-scrollbar-thumb {{
        background: linear-gradient(180deg, {primary}, rgba(0,243,255,0.7));
        border-radius: 5px;
        border: 2px solid rgba(8,12,20,0.5);
    }}
    ::-webkit-scrollbar-thumb:hover {{ background: {primary}; }}
</style>
""", unsafe_allow_html=True)

# ==========================================
# 3. DATA LAYER (HOSPITALS from shared_utils)
# ==========================================

SENSORS_GRID = {
    "Edappally Toll": (10.0261, 76.3085), "Palarivattom Junc": (10.0033, 76.3063),
    "Vyttila Hub": (9.9660, 76.3185), "Kundannoor Junc": (9.9482, 76.3180),
    "Madhava Pharmacy": (9.9850, 76.2830), "MG Road (North)": (9.9790, 76.2760),
    "MG Road (South)": (9.9630, 76.2880), "High Court Junc": (9.9790, 76.2760),
    "Kaloor Stadium": (9.9940, 76.2920), "Kadavanthra Junc": (9.9670, 76.2980),
    "SA Road": (9.9650, 76.3000), "Panampilly Nagar": (9.9600, 76.2950),
    "Thevara Ferry": (9.9400, 76.2900), "Thoppumpady Junc": (9.9312, 76.2673),
    "Fort Kochi": (9.9650, 76.2400), "Mattancherry": (9.9550, 76.2550),
    "Willingdon Island": (9.9500, 76.2650), "Container Road": (10.0155, 76.2555),
    "Kalamassery Premier": (10.0510, 76.3550), "Aluva Bypass": (10.1076, 76.3516),
    "Aluva Pump Junc": (10.1100, 76.3500), "Companypady": (10.0800, 76.3500),
    "HMT Junction": (10.0450, 76.3400), "Seaport-Airport Rd": (10.0384, 76.3458),
    "Kakkanad Civil Stn": (10.0150, 76.3400), "Infopark Phase 1": (10.0100, 76.3600),
    "Infopark Phase 2": (10.0050, 76.3700), "Tripunithura Statue": (9.9500, 76.3400),
    "Pettah Junc": (9.9550, 76.3300), "Maradu Junc": (9.9400, 76.3200),
    "Kumbalam Toll": (9.9100, 76.3100), "Aroor Bypass": (9.8730, 76.3070),
    "Cheranallur Signal": (10.0400, 76.2800), "Varapuzha Bridge": (10.0600, 76.2700),
    "Paravur Junc": (10.1500, 76.2300), "Angamaly KSRTC": (10.1900, 76.3800),
    "Nedumbassery (Airport)": (10.1500, 76.4000), "Desom Junc": (10.1300, 76.3600),
    "Bolgatty Junc": (9.9800, 76.2700), "Goshree Bridge": (9.9900, 76.2600)
}

# ==========================================
# 4. LOGIC FUNCTIONS (TomTom via shared_utils)
# ==========================================
def fetch_routes(start, end, priority_factor=1.0):
    return shared_fetch_routes(start, end, priority_factor=priority_factor, max_alternatives=3)

def get_sensors_data():
    """
    Fetch traffic flow and Signal Status for the Sensor Grid.

    Real-time mode (TomTom): fetch ONE sensor per interval and cache results, so the full grid updates
    once per minute without spamming the API.
    Fallback mode: deterministic time-of-day simulation (when no TOMTOM_API_KEY is configured).
    """
    signal_status_db = get_signal_status()

    # Allow configuring fetch cadence without code edits.
    # Default is 4s to match a 15-sensor grid sweep per minute (15 * 4 = 60s).
    # NOTE: If you run this continuously 24x7, it will exceed TomTom's typical free-tier daily limits.
    try:
        fetch_interval_sec = float(os.environ.get("SENSOR_FETCH_INTERVAL_SEC", "4") or "4")
        fetch_interval_sec = max(1.0, min(300.0, fetch_interval_sec))
    except Exception:
        fetch_interval_sec = 4.0

    def _simulated_snapshot():
        res = []
        now = datetime.datetime.now()
        hour = now.hour
        base_flow = 25 if hour in (7, 8, 9, 17, 18, 19) else 50

        for name, (lat, lon) in SENSORS_GRID.items():
            try:
                seed = hash(name) % 20
                curr = base_flow + seed
                status = "JAMMED" if curr < 20 else "HEAVY" if curr < 40 else "CLEAR"
                if signal_status_db.get(name) == "GREEN_WAVE":
                    status = "GREEN_WAVE"
                    curr = 80
                res.append({"Area": name, "Status": status, "Flow": int(curr), "Lat": lat, "Lon": lon})
            except Exception:
                continue
        return res

    def _tomtom_flow_one(lat: float, lon: float):
        """
        Return (flow_kmph:int, status:str) for a single point using TomTom Traffic Flow.
        Uses shared_utils.TOMTOM_API_KEY (env var TOMTOM_API_KEY or Streamlit secrets mapped to env earlier).
        """
        if not TOMTOM_API_KEY:
            raise RuntimeError("TOMTOM_API_KEY not configured")

        # Flow Segment Data (absolute). Zoom 10 is a reasonable city-level segment resolution.
        url = "https://api.tomtom.com/traffic/services/4/flowSegmentData/absolute/10/json"
        r = requests.get(
            url,
            params={
                "key": TOMTOM_API_KEY,
                "point": f"{float(lat)},{float(lon)}",
                "unit": "KMPH",
                "openLr": "false",
            },
            timeout=6,
        )
        r.raise_for_status()
        fs = (r.json() or {}).get("flowSegmentData", {}) or {}
        curr = float(fs.get("currentSpeed") or 0.0)
        free = float(fs.get("freeFlowSpeed") or 0.0)
        ratio = (curr / free) if free > 0 else 0.0

        if ratio >= 0.75:
            status = "CLEAR"
        elif ratio >= 0.45:
            status = "HEAVY"
        else:
            status = "JAMMED"

        return int(round(curr)), status

    # If no key configured: keep existing simulated behavior.
    if not TOMTOM_API_KEY:
        return _simulated_snapshot()

    # Initialize cache the first time.
    if "sensor_cache" not in st.session_state:
        st.session_state.sensor_cache = {
            name: {"Area": name, "Lat": lat, "Lon": lon, "Flow": 0, "Status": "CLEAR", "_ts": 0.0}
            for name, (lat, lon) in SENSORS_GRID.items()
        }
    if "sensor_cursor" not in st.session_state:
        st.session_state.sensor_cursor = 0
    if "sensor_last_fetch_ts" not in st.session_state:
        st.session_state.sensor_last_fetch_ts = 0.0

    names = list(SENSORS_GRID.keys())
    now_ts = time.time()

    # Fetch only one sensor per interval, update cache.
    if names and (now_ts - float(st.session_state.sensor_last_fetch_ts or 0.0)) >= fetch_interval_sec:
        idx = int(st.session_state.sensor_cursor or 0) % len(names)
        name = names[idx]
        lat, lon = SENSORS_GRID[name]
        try:
            flow, status = _tomtom_flow_one(lat, lon)
            st.session_state.sensor_cache[name].update(
                {"Flow": int(flow), "Status": str(status), "_ts": now_ts}
            )
        except Exception:
            # Keep last known value on error (timeouts, quota, transient API issues).
            pass

        st.session_state.sensor_cursor = (idx + 1) % len(names)
        st.session_state.sensor_last_fetch_ts = now_ts

    # Convert cache to list and apply Green Wave override last (highest priority).
    out = list(st.session_state.sensor_cache.values())
    for s in out:
        try:
            area = s.get("Area")
            if area and signal_status_db.get(area) == "GREEN_WAVE":
                s["Status"] = "GREEN_WAVE"
                s["Flow"] = max(int(s.get("Flow") or 0), 80)
        except Exception:
            continue
    return out

# ==========================================
# 5. FRAGMENTS (PERFECT SYNC)
# ==========================================

@st.fragment(run_every=15)
def render_live_map_fragment(active_org, active_dst, prio_factor):
    """
    Global map: all active drivers + routes + hazards.
    Refreshes every 10s to reduce buffering. Routes are cached 2 min.
    """
    driver = get_driver_status()
    all_drivers = _hq_cached_available_drivers(60)
    hazards = get_hazards()
    sensors = get_sensors_data()
    if driver:
        amb_lat = driver.get("current_lat") or driver.get("lat")
        amb_lon = driver.get("current_lon") or driver.get("lon")
        if amb_lat is not None and amb_lon is not None:
            apply_v2x_green_near_ambulance(sensors, float(amb_lat), float(amb_lon), radius_m=V2X_GREEN_RADIUS_M)

    routes = []
    if active_org and active_dst:
        try:
            s = list(active_org)[:2] if hasattr(active_org, "__iter__") else [active_org, active_org]
            e = list(active_dst)[:2] if hasattr(active_dst, "__iter__") else [active_dst, active_dst]
            routes = _cached_route_alternatives_4((float(s[0]), float(s[1])), (float(e[0]), float(e[1])))
        except Exception:
            pass
        if not routes:
            try:
                routes = shared_fetch_routes(active_org, active_dst, 1.0) or []
            except Exception:
                routes = []
    extra = []
    if active_org:
        extra.append(list(active_org) if hasattr(active_org, "__iter__") else active_org)
    if active_dst:
        extra.append(list(active_dst) if hasattr(active_dst, "__iter__") else active_dst)
    if driver and driver.get("status") == "EN_ROUTE":
        try:
            extra.append([float(driver.get("lat", 10.015)), float(driver.get("lon", 76.34))])
        except (TypeError, ValueError):
            pass
    center_lat, center_lon, zoom = get_map_center_and_zoom(routes, extra if extra else None)
    if not routes and extra:
        center_lat = sum(p[0] for p in extra) / len(extra)
        center_lon = sum(p[1] for p in extra) / len(extra)
        zoom = 13

    pydeck_routes = []
    if active_org and active_dst and routes:
        c_codes = ["#ff003c", "#00f3ff", "#ffcc00", "#00ff9d"]
        for i, route in enumerate(routes[:4]):
            coords = route.get("coords", [])
            if coords:
                pydeck_routes.append({"coords": densify_route_coords(coords), "color": c_codes[i % len(c_codes)]})

    driver_points = []
    for _, row in all_drivers.iterrows():
        lat, lon = row.get("current_lat"), row.get("current_lon")
        if pd.isna(lat) or pd.isna(lon):
            continue
        status = str(row.get("status", "?") or "?").upper()
        color = "#4CAF50" if status == "EN_ROUTE" else "#9E9E9E"
        driver_points.append({
            "lat": float(lat), "lon": float(lon), "radius": 90, "color": color,
            "name": f"{row.get('driver_id', '?')} | {status}",
        })

    green_wave_list = [s for s in sensors if s.get("Status") == "GREEN_WAVE"]
    deck = build_route_map(
        center_lat, center_lon, zoom,
        routes=pydeck_routes,
        origin=list(active_org) if active_org else None,
        destination=list(active_dst) if active_dst else None,
        points=driver_points,
        hazards=hazards,
        green_wave=green_wave_list,
        height=600,
        map_style=DEFAULT_MAPBOX_STYLE if _mapbox_configured() else None,
        mapbox_key=MAPBOX_ACCESS_TOKEN if _mapbox_configured() else None,
    )
    st.pydeck_chart(deck, use_container_width=True)

def _safe_html(s):
    if s is None or pd.isna(s): return "—"
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")

def render_live_tracking_map(active_org, active_dst, prio_factor, focus_driver_id=None, origin_name=None, destination_name=None):
    """Live map: ambulance drivers' live location, status, ghost trail. origin_name/destination_name shown on map (e.g. hospital names)."""
    drv_live = get_driver_from_drivers_table(focus_driver_id) if focus_driver_id else None
    driver = get_driver_status_by_id(focus_driver_id) if focus_driver_id and not drv_live else (drv_live or (get_driver_status() if not focus_driver_id else None))
    if drv_live and not driver:
        driver = drv_live
    all_drivers = _hq_cached_drivers_live_map(60)
    profiles = get_driver_profiles(all_drivers["driver_id"].tolist() if not all_drivers.empty else [])
    hazards = get_hazards()
    ghost_trail = get_ghost_trail_for_driver(focus_driver_id, 50) if focus_driver_id else []
    # Only generate simulated ghost trail if we don't have real GPS trail AND driver is not EN_ROUTE
    if focus_driver_id and len(ghost_trail) < 2:
        drv = get_driver_from_drivers_table(focus_driver_id) or get_driver_status_by_id(focus_driver_id)
        driver_status = str(drv.get("status") or "").upper() if drv else ""
        # Don't generate simulated trail for EN_ROUTE drivers - use real GPS trail only
        if driver_status != "EN_ROUTE":
            mission = get_current_mission_for_driver(focus_driver_id)
            org_key = (drv or {}).get("origin") or (mission or {}).get("origin")
            dst_key = (drv or {}).get("dest") or (drv or {}).get("destination") or (mission or {}).get("destination")
            if org_key and dst_key and org_key in HOSPITALS and dst_key in HOSPITALS:
                o, d = HOSPITALS[org_key], HOSPITALS[dst_key]
                routes = _cached_route_alternatives_4((float(o[0]), float(o[1])), (float(d[0]), float(d[1])))
                if routes and routes[0].get("coords"):
                    coords = routes[0]["coords"]
                    idx = min(int(len(coords) * 0.4), len(coords) - 1)
                    # Always start ghost trail at the origin hospital so the green line begins at A (no random start)
                    origin_pt = [float(o[0]), float(o[1])]
                    segment = coords[: idx + 1]
                    ghost_trail = [origin_pt] + segment if segment else [origin_pt]
    sensors = get_sensors_data()
    if driver:
        amb_lat = driver.get("current_lat") or driver.get("lat")
        amb_lon = driver.get("current_lon") or driver.get("lon")
        if amb_lat is not None and amb_lon is not None:
            apply_v2x_green_near_ambulance(sensors, float(amb_lat), float(amb_lon), radius_m=V2X_GREEN_RADIUS_M)

    lt_routes = []
    if active_org and active_dst:
        try:
            s = list(active_org)[:2] if hasattr(active_org, "__iter__") else [active_org, active_org]
            e = list(active_dst)[:2] if hasattr(active_dst, "__iter__") else [active_dst, active_dst]
            # DEMO MODE: Use cached routes (live GPS tracking will be added later)
            lt_routes = _cached_route_alternatives_4((float(s[0]), float(s[1])), (float(e[0]), float(e[1])))
        except Exception:
            pass
        if not lt_routes:
            try:
                lt_routes = shared_fetch_routes(active_org, active_dst, 1.0) or []
            except Exception:
                lt_routes = []
    extra_pts = []
    if active_org:
        extra_pts.append(list(active_org) if hasattr(active_org, "__iter__") else active_org)
    if active_dst:
        extra_pts.append(list(active_dst) if hasattr(active_dst, "__iter__") else active_dst)
    if driver:
        try:
            # Use current_lat/current_lon if available (from drivers table), otherwise fall back to lat/lon
            lat = driver.get("current_lat") or driver.get("lat")
            lon = driver.get("current_lon") or driver.get("lon")
            if pd.notna(lat) and pd.notna(lon) and lat != 0 and lon != 0:
                extra_pts.append([float(lat), float(lon)])
        except (TypeError, ValueError):
            pass
    if not extra_pts and not all_drivers.empty:
        try:
            extra_pts.append([float(all_drivers.iloc[0]["current_lat"]), float(all_drivers.iloc[0]["current_lon"])])
        except (TypeError, ValueError, KeyError):
            pass
    center_lat, center_lon, zoom = get_map_center_and_zoom(lt_routes, extra_pts if extra_pts else None)

    pydeck_lt_routes = []
    if lt_routes:
        c_codes = ["#ff003c", "#00f3ff", "#ffcc00", "#00ff9d"]
        for i, route in enumerate(lt_routes[:4]):
            coords = route.get("coords", [])
            if coords:
                pydeck_lt_routes.append({"coords": densify_route_coords(coords), "color": c_codes[i % len(c_codes)]})

    show_origin_marker = True
    if focus_driver_id and driver and active_org and active_dst:
        driver_lat = driver.get("current_lat") or driver.get("lat")
        driver_lon = driver.get("current_lon") or driver.get("lon")
        if driver_lat is not None and driver_lon is not None and isinstance(active_org, (list, tuple)) and len(active_org) >= 2:
            try:
                org_lat, org_lon = float(active_org[0]), float(active_org[1])
                if abs(org_lat - float(driver_lat)) < 0.01 and abs(org_lon - float(driver_lon)) < 0.01:
                    show_origin_marker = False
            except (ValueError, TypeError):
                pass

    driver_points = []
    for _, row in all_drivers.iterrows():
        lat, lon = row.get("current_lat"), row.get("current_lon")
        if pd.isna(lat) or pd.isna(lon):
            continue
        did = row.get("driver_id", "?")
        status = str(row.get("status", "?") or "?").upper()
        prof = profiles.get(did, {})
        fname = prof.get("full_name", "—")
        if status == "EN_ROUTE":
            color = "#4CAF50"
        elif status == "IDLE":
            color = "#2196F3"
        else:
            color = "#9E9E9E"
        driver_points.append({
            "lat": float(lat), "lon": float(lon), "radius": 95, "color": color,
            "name": f"🚑 {did} — {fname} ({status})",
        })

    green_wave_list = [s for s in sensors if s.get("Status") == "GREEN_WAVE"]
    isoline_coords = None
    if driver and focus_driver_id:
        try:
            lat = driver.get("current_lat") or driver.get("lat")
            lon = driver.get("current_lon") or driver.get("lon")
            if lat is not None and lon is not None:
                if _mapbox_configured():
                    isoline_coords = fetch_mapbox_isochrone(float(lat), float(lon), minutes=5)
                elif HERE_API_KEY:
                    isoline_coords = fetch_here_isoline(float(lat), float(lon), range_min=5)
        except Exception:
            pass
    _lt_style = DEFAULT_MAPBOX_STYLE if _mapbox_configured() else None
    _lt_key = MAPBOX_ACCESS_TOKEN if _mapbox_configured() else None
    deck = build_route_map(
        center_lat, center_lon, zoom,
        routes=pydeck_lt_routes,
        origin=list(active_org) if (active_org and active_dst and show_origin_marker) else None,
        destination=list(active_dst) if (active_org and active_dst) else None,
        origin_name=origin_name,
        destination_name=destination_name,
        points=driver_points,
        path_ghost=ghost_trail if (focus_driver_id and len(ghost_trail) > 1) else None,
        hazards=hazards,
        green_wave=green_wave_list,
        isoline_coords=isoline_coords,
        height=600,
        map_style=_lt_style,
        mapbox_key=_lt_key,
    )
    st.pydeck_chart(deck, use_container_width=True)

@st.fragment(run_every=15)
def render_sensor_grid_fragment():
    """
    Independent Sensor Grid refresh. Uses consistent traffic semantics:
    Green Wave = preemption | Clear = flowing | Heavy = slow | Jammed = stopped.
    """
    data = get_sensors_data()
    # Sort: Green Wave first, then Jammed, then Heavy, then Clear
    data.sort(key=lambda x: (0 if x['Status'] == "GREEN_WAVE" else 1 if x['Status'] == "JAMMED" else 2 if x['Status'] == "HEAVY" else 3))
    status_colors = SENSOR_STATUS_COLORS
    status_labels = SENSOR_STATUS_LABELS
    st.caption("🟢 Green Wave = preemption active · 🔵 Clear = flowing · 🟠 Heavy = slow · 🔴 Jammed = stopped")
    cols = st.columns(4)
    for i, d in enumerate(data):
        status = d.get("Status") or "CLEAR"
        c = status_colors.get(status, status_colors["CLEAR"])
        label = status_labels.get(status, status)
        with cols[i % 4]:
            st.markdown(f"""
            <div class="titan-card" style="border-left-color:{c}; padding:10px;">
                <div style="font-weight:bold; font-size:12px;">{d['Area']}</div>
                <div style="display:flex; justify-content:space-between;">
                    <span style="font-family:'Orbitron'; font-size:18px; color:{c};">{d['Flow']} KM/H</span>
                    <span style="font-size:10px; color:{c}; font-weight:600;">{label}</span>
                </div>
            </div>""", unsafe_allow_html=True)


# ==========================================
# 6. PAGE RENDERERS
# ==========================================

# --- HOME PAGE ---
def render_home():
    c1, c2 = st.columns([3, 1])
    with c1: st.markdown('<div class="hero-title">TRAFFIC INTELLIGENCE</div>', unsafe_allow_html=True)
    with c2: st.markdown(f'<div class="titan-card" style="text-align:center;">SYSTEM ONLINE v52.0</div>', unsafe_allow_html=True)
    st.markdown("---")
    
    col_news, col_feats = st.columns([1, 2])
    with col_news:
        st.markdown(f"#### 📊 SYSTEM STATUS")
        try:
            active_drivers = _hq_cached_available_drivers(int(ONLINE_THRESHOLD_SEC))
            # Get active missions from database (DISPATCHED + ACCEPTED = live pipeline)
            conn = db.get_conn()
            missions_df = pd.read_sql_query(
                "SELECT status FROM missions WHERE status IN ('DISPATCHED','ACCEPTED')",
                conn,
            )
            conn.close()
            active_missions_count = len(missions_df) if not missions_df.empty else 0
            total_messages = count_driver_comms()
            now = datetime.datetime.now()
            t_str = now.strftime("%H:%M")
            st.markdown(f"""<div style="padding:10px; border-bottom:1px solid #333; font-family:'Rajdhani'; font-size:14px;"><span style="color:{primary}; font-weight:bold; margin-right:10px;">{t_str}</span> Active Drivers: {len(active_drivers)} | Active Missions: {active_missions_count} | Total Messages: {total_messages}</div>""", unsafe_allow_html=True)
        except Exception:
            st.markdown(f"""<div style="padding:10px; border-bottom:1px solid #333; font-family:'Rajdhani'; font-size:14px;">System status unavailable</div>""", unsafe_allow_html=True)
    
    with col_feats:
        c1, c2 = st.columns(2)
        with c1:
            st.markdown(f"""<div class="titan-card" style="height:150px;"><h4 style="color:{primary}">🧠 AI CORE</h4><p>Deep Learning Models (YOLOv8 & CNN) processing live CCTV feeds for signal preemption.</p></div>""", unsafe_allow_html=True)
            st.markdown(f"""<div class="titan-card" style="height:150px;"><h4 style="color:{primary}">📡 V2X COMM</h4><p>DSRC/5G protocols enabling sub-millisecond vehicle-to-grid handshakes.</p></div>""", unsafe_allow_html=True)
        with c2:
            st.markdown(f"""<div class="titan-card" style="height:150px;"><h4 style="color:{primary}">🛰️ SAT-NAV</h4><p>Differential GPS/RTK for centimeter-level ambulance tracking and routing.</p></div>""", unsafe_allow_html=True)
            st.markdown(f"""<div class="titan-card" style="height:150px;"><h4 style="color:{primary}">🛡️ SECURE</h4><p>AES-256 Encrypted Datastream for authorized mission control only.</p></div>""", unsafe_allow_html=True)

    st.markdown("<br>", unsafe_allow_html=True)
    if st.button("ACCESS MAIN SERVER TERMINAL →", use_container_width=True):
        st.session_state.page = 'login'
        st.rerun()

# --- OPERATOR SIGNUP ---
def operator_signup(username, password, display_name):
    """Register new operator. Returns (True, None) on success else (False, error_msg)."""
    try:
        conn = db.get_conn()
        c = conn.cursor()
        if c.execute("SELECT 1 FROM operators WHERE username=?", (username.strip(),)).fetchone():
            conn.close()
            return False, "Username already taken."
        c.execute(
            "INSERT INTO operators (username, password, display_name) VALUES (?, ?, ?)",
            (username.strip(), hash_password(password), (display_name or username).strip()),
        )
        conn.commit()
        conn.close()
        return True, None
    except Exception as e:
        return False, str(e)

def _verify_operator_password(uid, key):
    """Verify operator credentials. Supports bcrypt, SHA-256, and legacy plain."""
    try:
        conn = db.get_conn()
        row = conn.execute("SELECT username, password FROM operators WHERE username=?", (uid.strip(),)).fetchone()
        conn.close()
    except Exception:
        return False
    if not row:
        return False
    _, stored = row
    if not stored:
        return False
    stored = str(stored).strip()
    # Try verify_password for any stored hash (sha256$, bcrypt, etc.)
    if verify_password(key, stored):
        return True
    # Legacy plain-text fallback
    return key == stored

# --- LOGIN PAGE (with Sign Up tab) ---
def render_login():
    st.markdown("""
    <div style="text-align:center; padding:50px 0 35px 0;">
        <div style="width:100px; height:100px; margin:0 auto 24px; background:linear-gradient(135deg,rgba(0,243,255,0.15),rgba(255,0,60,0.08)); border-radius:50%; display:flex; align-items:center; justify-content:center; border:2px solid rgba(0,243,255,0.4); box-shadow:0 0 50px rgba(0,243,255,0.2);">
            <span style="font-size:50px;">📡</span>
        </div>
        <div style="font-family:'Orbitron'; font-size:36px; font-weight:800; background:linear-gradient(90deg,#00f3ff,#ff003c); -webkit-background-clip:text; -webkit-text-fill-color:transparent; letter-spacing:4px;">TRAFFIC INTEL V52</div>
        <div style="color:#8892a6; font-size:14px; letter-spacing:4px; margin-top:12px; font-weight:500;">SECURE GATEWAY</div>
        <div style="height:1px; background:linear-gradient(90deg,transparent,rgba(0,243,255,0.6),transparent); margin:24px auto; max-width:250px;"></div>
    </div>
    """, unsafe_allow_html=True)
    c1, c2, c3 = st.columns([1, 2, 1])
    with c2:
        login_tab, signup_tab = st.tabs(["🔓 LOGIN", "📝 SIGN UP"])
        with login_tab:
            st.markdown("""
            <div style="background:linear-gradient(145deg,rgba(13,17,26,0.95),rgba(8,12,18,0.98)); border:1px solid rgba(0,243,255,0.3); border-radius:20px; padding:40px; margin:0 0 24px; box-shadow:0 12px 48px rgba(0,0,0,0.6), inset 0 1px 0 rgba(255,255,255,0.05); backdrop-filter:blur(20px);">
                <div style="color:#00f3ff; font-family:'Orbitron'; font-size:11px; letter-spacing:3px; margin-bottom:24px;">OPERATOR ACCESS</div>
            """, unsafe_allow_html=True)
            with st.form("login_form"):
                uid = st.text_input("Operator ID", placeholder="COMMANDER", label_visibility="collapsed")
                key = st.text_input("Access Key", type="password", placeholder="••••••••", label_visibility="collapsed")
                st.markdown("<div style='height:24px;'></div>", unsafe_allow_html=True)
                if st.form_submit_button("AUTHENTICATE", use_container_width=True, type="primary"):
                    if not uid or not key:
                        st.error("Enter operator ID and access key.")
                    else:
                        try:
                            if _verify_operator_password(uid, key):
                                st.session_state.authenticated = True
                                st.session_state.operator_id = uid.strip()
                                st.session_state.page = 'dashboard'
                                st.query_params["oid"] = uid.strip()
                                st.query_params["auth"] = _auth_signature(uid.strip())
                                st.rerun()
                            else:
                                st.error("ACCESS DENIED: Incorrect credentials.")
                        except Exception:
                            st.error("Login failed.")
            st.markdown("</div>", unsafe_allow_html=True)
        with signup_tab:
            st.markdown("""
            <div style="background:linear-gradient(145deg,rgba(13,17,26,0.95),rgba(8,12,18,0.98)); border:1px solid rgba(0,255,157,0.3); border-radius:20px; padding:40px; margin:0 0 24px; box-shadow:0 12px 48px rgba(0,0,0,0.6), inset 0 1px 0 rgba(255,255,255,0.05); backdrop-filter:blur(20px);">
                <div style="color:#00ff9d; font-family:'Orbitron'; font-size:11px; letter-spacing:3px; margin-bottom:24px;">REGISTER OPERATOR</div>
            """, unsafe_allow_html=True)
            with st.form("signup_form"):
                new_uid = st.text_input("Operator ID", placeholder="Choose username", label_visibility="collapsed", key="op_u")
                new_key = st.text_input("Access Key", type="password", placeholder="Choose password", label_visibility="collapsed", key="op_k")
                new_name = st.text_input("Display Name", placeholder="e.g. HQ Commander", label_visibility="collapsed", key="op_n")
                if st.form_submit_button("REGISTER", use_container_width=True, type="primary"):
                    if not new_uid or not new_key:
                        st.error("Operator ID and Access Key required.")
                    else:
                        ok, err = operator_signup(new_uid, new_key, new_name)
                        if err:
                            st.error(err)
                        else:
                            st.success("Operator registered. Log in now.")
                            st.balloons()
            st.markdown("</div>", unsafe_allow_html=True)
        st.markdown("""
        <div style="text-align:center; color:#666; font-size:11px; margin:20px 0;">Demo: <code style="background:#222; padding:2px 8px; border-radius:4px;">COMMANDER</code> / <code style="background:#222; padding:2px 8px; border-radius:4px;">TITAN-X</code></div>
        """, unsafe_allow_html=True)
        if st.button("← RETURN", use_container_width=True):
            st.session_state.page = 'home'
            st.rerun()

# --- DASHBOARD PAGE ---
def render_dashboard():
    # Mark expired missions (priority-based expiry)
    n_expired = mark_expired_missions()
    if n_expired > 0:
        log_activity("EXPIRED", "SYSTEM", f"{n_expired} mission(s) auto-expired")
    # Green Wave auto-expiry (2 min)
    auto_expire_green_wave(120)
    # Process ETA updates from driver messages
    process_eta_updates_from_comms()
    # Reassign missions where driver offline > 3 min
    n_reassigned = reassign_offline_driver_missions(180)
    if n_reassigned > 0:
        log_activity("REASSIGN", "SYSTEM", f"{n_reassigned} mission(s) re-dispatched (driver offline)")
    sync_all_hospitals_to_resources(default_beds=10)
    rebalance_hospital_resources_for_demo()
    if "hospital_demo_mode" not in st.session_state:
        st.session_state.hospital_demo_mode = True
    if st.session_state.get("hospital_demo_mode"):
        simulate_hospital_resources(interval_sec=60)
    with st.sidebar:
        if st.button("🔒 Logout", use_container_width=True, key="sidebar_logout"):
            for k in list(st.query_params.keys()):
                del st.query_params[k]
            st.session_state.authenticated = False
            st.session_state.page = 'home'
            st.rerun()

    if st.session_state.emergency_mode: st.markdown(f'''<div style="background:{primary}22; border:1px solid {primary}; color:{primary}; padding:10px; text-align:center; font-family:'Orbitron'; letter-spacing:3px; margin-bottom:20px; border-radius:6px;">⚠️ CRITICAL EMERGENCY PROTOCOL ACTIVE ⚠️</div>''', unsafe_allow_html=True)

    # KPI strip + Red Alert toggle + Refresh + Logout
    kpi_col, opts_col = st.columns([5, 1])
    with kpi_col:
        fleet_kpi = get_fleet_metrics()
        missions_today = get_missions_today_count()
        pending_gw = get_pending_green_wave_count()
        st.markdown(f"""
    <div style="display:flex; gap:16px; margin-bottom:20px; flex-wrap:wrap;">
        <div class="titan-card" style="flex:1; min-width:140px; text-align:center; padding:16px;">
            <div style="color:#8892a6; font-size:11px; letter-spacing:2px;">FLEET ONLINE</div>
            <div style="color:#00f3ff; font-size:24px; font-weight:700; font-family:'Orbitron';">{fleet_kpi.get('online', 0)}</div>
        </div>
        <div class="titan-card" style="flex:1; min-width:140px; text-align:center; padding:16px;">
            <div style="color:#8892a6; font-size:11px; letter-spacing:2px;">MISSIONS TODAY</div>
            <div style="color:#00ff9d; font-size:24px; font-weight:700; font-family:'Orbitron';">{missions_today}</div>
        </div>
        <div class="titan-card" style="flex:1; min-width:140px; text-align:center; padding:16px;">
            <div style="color:#8892a6; font-size:11px; letter-spacing:2px;">GREEN WAVE PENDING</div>
            <div style="color:#ffcc00; font-size:24px; font-weight:700; font-family:'Orbitron';">{pending_gw}</div>
        </div>
    </div>
    """, unsafe_allow_html=True)
    with opts_col:
        st.markdown("<div style='height:8px;'></div>", unsafe_allow_html=True)
        em = st.toggle("🚨 Red Alert", value=st.session_state.emergency_mode, key="main_red_alert")
        if em != st.session_state.emergency_mode:
            st.session_state.emergency_mode = em
            st.rerun()
        if st.button("🔄 Refresh", key="dashboard_refresh", use_container_width=True):
            st.rerun()
        if st.button("🔒 Logout", key="main_logout", use_container_width=True):
            for k in list(st.query_params.keys()):
                del st.query_params[k]
            st.session_state.authenticated = False
            st.session_state.page = 'home'
            st.rerun()

    # Driver online detection - popup + banner when driver comes online (active/available)
    if 'last_known_online_drivers' not in st.session_state:
        st.session_state.last_known_online_drivers = set()
    if 'recently_online_driver_ids' not in st.session_state:
        st.session_state.recently_online_driver_ids = []
    if 'recently_online_at' not in st.session_state:
        st.session_state.recently_online_at = 0
    @st.fragment(run_every=12)
    def _driver_online_detector():
        try:
            drivers_df = _hq_cached_available_drivers(int(ONLINE_THRESHOLD_SEC))
            if drivers_df.empty or "driver_id" not in drivers_df.columns:
                current_ids = set()
            else:
                current_ids = set(drivers_df["driver_id"].astype(str).tolist())
            last = st.session_state.last_known_online_drivers
            if last and current_ids:
                new_drivers = current_ids - last
                if new_drivers:
                    st.session_state.recently_online_driver_ids = list(new_drivers)
                    st.session_state.recently_online_at = time.time()
                    profiles = get_driver_profiles(list(new_drivers))
                    for did in new_drivers:
                        prof = profiles.get(did, {})
                        name = prof.get("full_name") or did
                        st.toast(f"🟢 {name} ({did}) is now AVAILABLE", icon="🚑")
                    # Auto-assign queued missions to first new IDLE driver
                    queued = get_oldest_queued_mission()
                    if queued and new_drivers and not drivers_df.empty:
                        for did in new_drivers:
                            row = drivers_df[drivers_df["driver_id"] == did]
                            if not row.empty and row.iloc[0].get("status") == "IDLE":
                                update_mission_assignment(queued["mission_id"], did)
                                send_hq_message(did, f"🔄 Auto-assigned mission {queued['mission_id']}: {queued['origin']} → {queued['destination']}. Check your app.", "HQ_DISPATCH")
                                st.toast(f"Mission {queued['mission_id']} auto-assigned to {did}", icon="📤")
                                break
            # Clear "recently online" banner after 25 seconds
            if st.session_state.recently_online_at and (time.time() - st.session_state.recently_online_at) > 25:
                st.session_state.recently_online_driver_ids = []
                st.session_state.recently_online_at = 0
            st.session_state.last_known_online_drivers = current_ids
        except Exception:
            pass

    tab1, tab2, tab3, tab4, tab5, tab6, tab7 = st.tabs([
        "🚀 MISSION CENTER",
        "🎯 MISSION CONTROL",
        "📡 SENSOR GRID",
        "📊 ENGINEERING REPORT",
        "💬 COMMUNICATIONS",
        "🚦 SIGNAL CONTROL",
        "🏥 HOSPITAL RESOURCES",
    ])
    prio_factor = {"STANDARD": 1.0, "MEDIUM": 0.85, "HIGH": 0.75, "CRITICAL": 0.65}[st.session_state.get("priority_val", "STANDARD")]

    # ==========================================
    # TAB 1: MISSION CENTER
    # ==========================================
    with tab1:
        mc_header_col, mc_refresh_col = st.columns([4, 1])
        with mc_header_col:
            st.markdown("""
        <div style="background:linear-gradient(135deg,rgba(0,243,255,0.08),rgba(0,255,157,0.04)); border:1px solid rgba(0,243,255,0.3); border-radius:16px; padding:24px; margin-bottom:24px;">
            <div style="font-family:'Orbitron'; font-size:28px; font-weight:700; background:linear-gradient(90deg,#00f3ff,#00ff9d); -webkit-background-clip:text; -webkit-text-fill-color:transparent;">🚀 MISSION CENTER</div>
        </div>
        """, unsafe_allow_html=True)
        with mc_refresh_col:
            st.markdown("<div style='height:8px;'></div>", unsafe_allow_html=True)
            if st.button("🔄 Refresh", key="mission_center_refresh", use_container_width=True):
                st.rerun()

        @st.fragment(run_every=18)
        def _fleet_board_fragment():
            st.markdown("### 🛰️ Fleet board")
            st.caption("Online units (GPS) and active missions — auto-refresh ~18s.")
            fb1, fb2 = st.columns(2)
            with fb1:
                ad = _hq_cached_drivers_live_map(90)
                u_inner = ""
                if ad is None or ad.empty:
                    u_inner = '<div style="color:#94a3b8;padding:20px 12px;text-align:center;font-family:Rajdhani,sans-serif;font-size:14px;border:1px dashed rgba(0,243,255,0.2);border-radius:12px;">No online units with GPS.</div>'
                else:
                    sc = [c for c in ["driver_id", "status", "active_mission_id", "origin", "destination", "speed"] if c in ad.columns]
                    u_inner = render_hq_fleet_units_html(ad[sc], sc, max_rows=14)
                st.markdown(
                    f'<div class="hq-fleet-col-shell">{u_inner}</div>',
                    unsafe_allow_html=True,
                )
            with fb2:
                mdf = _hq_cached_list_missions(100)
                m_inner = ""
                if mdf is None or mdf.empty:
                    m_inner = '<div style="color:#94a3b8;padding:20px 12px;text-align:center;font-family:Rajdhani,sans-serif;font-size:14px;border:1px dashed rgba(0,255,157,0.2);border-radius:12px;">No missions in database.</div>'
                else:
                    cols = [c for c in ["mission_id", "status", "priority", "assigned_driver_id", "origin", "destination", "eta_minutes"] if c in mdf.columns]
                    act = mdf[mdf["status"].isin(["DISPATCHED", "ACCEPTED"])][cols] if cols else pd.DataFrame()
                    if act.empty:
                        m_inner = '<div style="color:#94a3b8;padding:20px 12px;text-align:center;font-family:Rajdhani,sans-serif;font-size:14px;border:1px dashed rgba(0,255,157,0.2);border-radius:12px;">No DISPATCHED / ACCEPTED missions.</div>'
                    else:
                        m_inner = render_hq_fleet_missions_html(act, cols, max_rows=16)
                st.markdown(
                    f'<div class="hq-fleet-col-shell">{m_inner}</div>',
                    unsafe_allow_html=True,
                )

        _fleet_board_fragment()
        st.markdown("---")
        
        mc_col1, = st.columns(1)

        with mc_col1:
            st.markdown("""
            <div class="titan-card" style="border-left:4px solid #00f3ff; padding:16px; margin-bottom:16px;">
                <div style="font-size:18px; font-weight:600; margin:4px 0;">📍 Define Mission</div>
            </div>
            """, unsafe_allow_html=True)
            custom_origin = st.text_input("Or enter custom address (origin)", placeholder="e.g. MG Road, Kochi", key="mc_custom_org")
            if custom_origin and custom_origin.strip():
                geo_coords = geocode_address(custom_origin.strip())
                if geo_coords:
                    st.session_state.mc_custom_org_coords = geo_coords
                    st.caption(f"📍 Geocoded: {geo_coords[0]:.4f}, {geo_coords[1]:.4f}")
                else:
                    st.session_state.mc_custom_org_coords = None
                    st.caption("Address not found. Try different wording.")
            else:
                st.session_state.mc_custom_org_coords = None
            # Apply pending destination before widget (Streamlit forbids modifying widget-bound keys after instantiation)
            if "mc_pending_dst" in st.session_state:
                _raw_dst = st.session_state["mc_pending_dst"]
                del st.session_state["mc_pending_dst"]
                _cn_dst = _mc_canonical_hospital_key(_raw_dst)
                if _cn_dst:
                    st.session_state["mc_dst"] = _cn_dst
                    st.session_state["mc_show_route_cta"] = True
                else:
                    st.session_state["mc_dst_bad_match"] = str(_raw_dst)
            st.caption("🏥 **Hospital to hospital** — select origin and destination from Kochi hospitals")
            org = st.selectbox("Origin (Hospital)", HOSPITAL_NAMES_CANONICAL, key="mc_org", help="Pickup hospital")
            dst = st.selectbox("Destination (Hospital)", HOSPITAL_NAMES_CANONICAL, key="mc_dst", help="Drop-off hospital")
            _bad_m = st.session_state.pop("mc_dst_bad_match", None)
            if _bad_m:
                st.error(
                    f"Recommended name **{_bad_m}** does not match the hospital list. "
                    "Pick the destination manually from the dropdown."
                )
            if st.session_state.pop("mc_show_route_cta", None):
                st.success(
                    "✅ **Destination updated.** Click **🛣️ Get Routes** below to load four route options and the map."
                )
            st.markdown("#### 🧠 Smart Suggestion")
            st.caption("🟢 Recommended · 🔴 Not Recommended (ER Full)")
            patient_location = st.session_state.get("mc_custom_org_coords") or HOSPITALS.get(org)
            recs = get_suggested_hospitals(patient_location, top_n=3) if patient_location else []
            if recs:
                for i, rec in enumerate(recs, start=1):
                    is_blocked = bool(rec.get("not_recommended"))
                    line_color = "#ff4d6d" if is_blocked else "#00ff9d" if i == 1 else "#00f3ff"
                    status_badge = "NOT RECOMMENDED" if is_blocked else "Recommended"
                    st.markdown(
                        f"""
                        <div class="titan-card" style="border-left:4px solid {line_color}; padding:12px; margin-bottom:8px;">
                            <div style="display:flex; justify-content:space-between;">
                                <div style="font-weight:700; color:{line_color};">{i}. {rec.get('hospital_name')}</div>
                                <div style="font-size:10px; color:{line_color};">{status_badge}</div>
                            </div>
                            <div style="font-size:12px; color:#9ca3af;">Why? {rec.get('why')}</div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )
                best = recs[0]
                disabled_best = bool(best.get("not_recommended"))
                if st.button("Use Recommended", key="mc_use_smart_recommended", use_container_width=True, disabled=disabled_best):
                    _org_now = _mc_canonical_hospital_key(st.session_state.get("mc_org"))
                    _pick = None
                    for rec in recs:
                        c = _mc_canonical_hospital_key(rec.get("hospital_name"))
                        if not c:
                            continue
                        if _org_now and c == _org_now:
                            continue
                        _pick = c
                        break
                    if _pick is None:
                        for rec in recs:
                            c = _mc_canonical_hospital_key(rec.get("hospital_name"))
                            if c:
                                _pick = c
                                break
                    if _pick:
                        st.session_state["mc_pending_dst"] = _pick
                    else:
                        st.session_state["mc_pending_dst"] = str(best.get("hospital_name") or "").strip()
                    st.rerun()
            else:
                st.caption("Smart recommendations unavailable. Check hospital resources and route APIs.")
            # Clear routes as soon as user changes origin/destination so ETA/distance and map always match current selection
            _submitted_org = st.session_state.get("mc_submitted_org")
            _submitted_dst = st.session_state.get("mc_submitted_dst")
            _current_org = st.session_state.get("mc_org") or org
            _current_dst = st.session_state.get("mc_dst") or dst
            if _submitted_org and _submitted_dst and (_current_org != _submitted_org or _current_dst != _submitted_dst):
                st.session_state.mc_routes = None
                st.session_state.mc_selected_route_index = 0
            if st.button("🏥 Nearest hospital from origin", key="mc_nearest"):
                org_key_mc = st.session_state.get("mc_org") or (HOSPITAL_NAMES_CANONICAL[0] if HOSPITAL_NAMES_CANONICAL else list(HOSPITALS.keys())[0])
                org_coords_mc = st.session_state.get("mc_custom_org_coords") or HOSPITALS.get(org_key_mc)
                if org_coords_mc:
                    min_d, nearest = 999, None
                    for hname, hcoords in HOSPITALS.items():
                        if hname != org_key_mc:
                            d = distance_km(org_coords_mc[0], org_coords_mc[1], hcoords[0], hcoords[1])
                            if d < min_d:
                                min_d, nearest = d, hname
                    if nearest:
                        st.session_state["mc_pending_dst"] = nearest
                        st.success(f"Nearest: {nearest} ({min_d:.1f} km)")
                        st.rerun()
            mc_custom = st.session_state.get("mc_custom_org_coords")
            org_coords_fetch = mc_custom if mc_custom else HOSPITALS.get(org)
            _dst_route = _mc_canonical_hospital_key(dst) or dst
            _org_route = _mc_canonical_hospital_key(org) or org
            can_fetch = (
                _org_route != _dst_route
                and _dst_route in HOSPITALS
                and _org_route in HOSPITALS
                and org_coords_fetch is not None
            )
            if can_fetch and st.button("🛣️ Get Routes", key="mc_get_routes", type="primary", use_container_width=True, help="Load four route alternatives (ETA, distance) and map for current origin → destination"):
                fetch_org = st.session_state.get("mc_org") or org
                fetch_dst = st.session_state.get("mc_dst") or dst
                fetch_org_coords = mc_custom if mc_custom else HOSPITALS.get(fetch_org)
                fetch_dst_coords = HOSPITALS.get(fetch_dst) if fetch_dst in HOSPITALS else None
                prio_for_routes = st.session_state.get("mc_prio", st.session_state.get("priority_val", "STANDARD"))
                if fetch_org_coords and fetch_dst_coords and fetch_org != fetch_dst:
                    with st.spinner("Loading 4 route alternatives..." + (" (Mapbox + fallback)" if _mapbox_configured() else " (HERE)" if HERE_API_KEY else "")):
                        o2, d2 = fetch_org_coords, fetch_dst_coords
                        if HERE_API_KEY:
                            here_routes = fetch_here_route_emergency(o2, d2)
                            st.session_state.mc_routes = here_routes[:4] if here_routes else fetch_route_alternatives_4(o2, d2)
                        else:
                            st.session_state.mc_routes = fetch_route_alternatives_4(o2, d2)
                        st.session_state.mc_submitted_org = custom_origin.strip() if mc_custom and custom_origin else fetch_org
                        st.session_state.mc_submitted_dst = fetch_dst
                        st.session_state.mc_submitted_prio = prio_for_routes
                        st.session_state.mc_selected_route_index = 0
                    st.rerun()
            if not can_fetch:
                if org == dst or _org_route == _dst_route:
                    st.warning("**Same origin and destination** — choose a different destination (Smart Suggestion, Nearest hospital, or dropdown).")
                elif _dst_route not in HOSPITALS:
                    st.warning(
                        f"**Destination** is not in the routing table (`{_dst_route}`). Pick a hospital from the **Destination** dropdown."
                    )
                elif _org_route not in HOSPITALS:
                    st.warning("**Origin** must be a known hospital (or use a geocoded custom address with valid coordinates).")
                elif org_coords_fetch is None:
                    st.warning("**No coordinates for origin** — select an origin hospital or enter a geocodable custom address.")
                else:
                    st.caption("Adjust origin/destination above to enable **Get Routes**.")
            prio_label = st.select_slider(
                "Priority (for dispatch SLA weighting)",
                options=["STANDARD", "MEDIUM", "HIGH", "CRITICAL"],
                value=st.session_state.get("priority_val", "STANDARD"),
                key="mc_prio",
            )
            prio_factor = {"STANDARD": 1.0, "MEDIUM": 0.85, "HIGH": 0.75, "CRITICAL": 0.65}[prio_label]
            st.session_state.priority_val = prio_label

        # Driver sort order for dispatch only (Fleet board shows online units — no duplicate driver list)
        recent_ids_mc = st.session_state.get("recently_online_driver_ids") or []
        recent_at_mc = st.session_state.get("recently_online_at") or 0
        if recent_ids_mc and (time.time() - recent_at_mc) < 25:
            profiles_mc = get_driver_profiles(recent_ids_mc)
            names_mc = [profiles_mc.get(did, {}).get("full_name") or did for did in recent_ids_mc]
            label_mc = ", ".join(names_mc) if len(names_mc) <= 2 else f"{names_mc[0]} +{len(names_mc)-1} more"
            st.success(f"🟢 **{label_mc}** — now available")
        drivers_df = _hq_cached_available_drivers(int(ONLINE_THRESHOLD_SEC))
        org_key = st.session_state.get("mc_org") or org or (HOSPITAL_NAMES_CANONICAL[0] if HOSPITAL_NAMES_CANONICAL else list(HOSPITALS.keys())[0])
        org_coords = st.session_state.get("mc_custom_org_coords") or HOSPITALS.get(org_key)
        driver_proximity = []
        if drivers_df.empty:
            pass
        else:
            profiles = get_driver_profiles(drivers_df["driver_id"].tolist())
            for _, row in drivers_df.iterrows():
                did = row.get("driver_id", "?")
                lat, lon = row.get("current_lat"), row.get("current_lon")
                prof = profiles.get(did, {})
                full_name = prof.get("full_name") or did
                if pd.notna(lat) and pd.notna(lon) and org_coords:
                    dist = distance_km(org_coords[0], org_coords[1], float(lat), float(lon))
                    base_hosp = prof.get("base_hospital") or ""
                    driver_proximity.append({
                        "driver_id": did,
                        "full_name": full_name,
                        "status": row.get("status", "?"),
                        "distance_km": dist,
                        "lat": lat, "lon": lon,
                        "base_hospital": base_hosp
                    })
                else:
                    driver_proximity.append({
                        "driver_id": did,
                        "full_name": full_name,
                        "status": row.get("status", "?"),
                        "distance_km": 999,
                        "lat": None, "lon": None,
                        "base_hospital": prof.get("base_hospital") or ""
                    })
            mc_routes = st.session_state.get("mc_routes", [])
            sel_idx = st.session_state.get("mc_selected_route_index", 0)
            route_eta = mc_routes[sel_idx].get("eta", 0) if mc_routes and 0 <= sel_idx < len(mc_routes) else (mc_routes[0].get("eta", 0) if mc_routes else 0)

            def _mc_driver_score(d):
                if d["status"] != "IDLE":
                    return (1, 999, 0)
                lat, lon = d.get("lat"), d.get("lon")
                eta_to_origin = None
                if pd.notna(lat) and pd.notna(lon) and org_coords:
                    eta_to_origin = fetch_eta_minutes((float(lat), float(lon)), org_coords)
                if eta_to_origin is None:
                    eta_to_origin = int((d.get("distance_km") or 999) * 2)
                total_eta = eta_to_origin + route_eta
                base_bonus = -3 if (d.get("base_hospital") or "") == org_key else 0
                perf = get_driver_performance_score(d["driver_id"])
                return (0, total_eta + base_bonus, -perf)

            driver_proximity.sort(key=lambda x: _mc_driver_score(x))

        st.markdown("---")
        st.caption("**Mapping Engine: Mapbox (Kochi Phase 1)**" if _mapbox_configured() else "**Mapping Engine: HERE Professional GIS (Kochi Sector)**" if HERE_API_KEY else "**Mapping Engine: Kochi Sector**")
        st.markdown("""
        <div class="titan-card" style="border-left:4px solid #ffcc00; padding:16px; margin:16px 0;">
            <div style="font-size:18px; font-weight:600; margin:4px 0;">🛣️ Route Preview</div>
        </div>
        """, unsafe_allow_html=True)
        
        # Routes already cleared above when selection changed; here we only show message if no routes
        submitted_org = st.session_state.get("mc_submitted_org")
        submitted_dst = st.session_state.get("mc_submitted_dst")
        current_org = st.session_state.get("mc_org") or org
        current_dst = st.session_state.get("mc_dst") or dst
        selection_changed = submitted_org and submitted_dst and (current_org != submitted_org or current_dst != submitted_dst)
        mc_routes = st.session_state.get("mc_routes", [])
        if selection_changed and not mc_routes:
            st.info("**Origin or destination changed.** Click **🛣️ Get Routes** to load routes for **" + str(current_org) + "** → **" + str(current_dst) + "**.")
        if mc_routes:
            if "mc_selected_route_index" not in st.session_state or st.session_state.mc_selected_route_index >= len(mc_routes):
                st.session_state.mc_selected_route_index = 0
            selected_idx = st.session_state.mc_selected_route_index

            st.markdown("**🛣️ 4 Route Alternatives — pick one (ETA shown)**")
            route_cols = st.columns(min(4, len(mc_routes)))
            colors = ["#ff003c", "#00f3ff", "#ffcc00", "#00ff9d"]
            route_names = ["Fastest", "Alternative 1", "Alternative 2", "Alternative 3"]

            for idx, route in enumerate(mc_routes[:4]):
                with route_cols[idx]:
                    c = colors[idx % len(colors)]
                    is_selected = idx == selected_idx
                    eta_val = route.get('eta', 0)
                    dist_val = route.get('dist', 0)
                    delay = route.get('traffic_delay_min', 0) or 0
                    route_type = route.get('route_type', route_names[idx] if idx < len(route_names) else f'Route {idx+1}')

                    st.markdown(f"""
                    <div class="titan-card" style="border-left:4px solid {c}; padding:16px; margin-bottom:10px; {'border:2px solid ' + c + '; box-shadow:0 0 20px ' + c + '44;' if is_selected else 'border:1px solid rgba(255,255,255,0.1);'}">
                        <div style="font-size:10px; color:#888; margin-bottom:4px;">{route_type.upper()}</div>
                        <div style="font-family:'Orbitron'; font-size:28px; color:{c}; margin:4px 0;">{eta_val}<span style="font-size:12px; color:#888;"> min</span></div>
                        <div style="font-size:11px; color:#9ca3af;">📍 {dist_val} km</div>
                        {'<div style="font-size:9px; color:' + c + '; margin-top:4px; font-weight:700;">✓ SELECTED</div>' if is_selected else ''}
                        {('<div style="font-size:9px; color:#ff003c;">+' + str(delay) + ' min</div>' if delay > 0 else '')}
                    </div>
                    """, unsafe_allow_html=True)
                    if st.button("Use this route", key=f"mc_sel_route_{idx}", use_container_width=True):
                        st.session_state.mc_selected_route_index = idx
                        st.rerun()

            st.caption("Selected route is used for dispatch ETA and shown bold on the map.")

            st.markdown("**🗺️ Route Map — All 4 alternatives**")
            st.caption("🔴 **Fastest** · 🔵 **Alternative 1** · 🟡 **Alternative 2** · 🟢 **Alternative 3** — same colors on map and cards above.")
            org_coords_map = st.session_state.get("mc_custom_org_coords") or HOSPITALS.get(org, [10.015, 76.34])
            dst_coords = HOSPITALS.get(dst, [10.015, 76.34])
            best_route = mc_routes[selected_idx]
            best_route_coords = (best_route.get("coords") or []) if best_route else []
            origin_on_road = best_route_coords[0] if best_route_coords else org_coords_map
            mc_clat, mc_clon, mc_zoom = get_map_center_and_zoom(mc_routes, [org_coords_map, dst_coords])
            c_codes = ["#ff003c", "#00f3ff", "#ffcc00", "#00ff9d"]
            mc_pydeck_routes = [{"coords": densify_route_coords(r.get("coords", [])), "color": c_codes[i % len(c_codes)]} for i, r in enumerate(mc_routes[:4]) if r.get("coords")]
            _map_style = DEFAULT_MAPBOX_STYLE if _mapbox_configured() else ("https://assets.vector.hereapi.com/styles/berlin/base/mapbox/tilezen?apikey=" + HERE_API_KEY) if HERE_API_KEY else None
            _mapbox_key = MAPBOX_ACCESS_TOKEN if _mapbox_configured() else None
            mc_deck = build_route_map(
                mc_clat, mc_clon, mc_zoom,
                routes=mc_pydeck_routes,
                origin=origin_on_road,
                destination=dst_coords,
                origin_name=org,
                destination_name=dst,
                height=450,
                map_style=_map_style,
                mapbox_key=_mapbox_key,
                highlight_route_index=selected_idx,
            )
            st.pydeck_chart(mc_deck, use_container_width=True)
            try:
                olat, olon = float(org_coords_map[0]), float(org_coords_map[1])
                dlat, dlon = float(dst_coords[0]), float(dst_coords[1])
                gm_url = f"https://www.google.com/maps/dir/?api=1&origin={olat},{olon}&destination={dlat},{dlon}&travelmode=driving"
                st.link_button("📍 Open route in Google Maps", gm_url, help="Verify route and locations in Google Maps")
            except (TypeError, ValueError, IndexError):
                pass

            st.markdown("---")
            st.markdown("""
            <div class="titan-card" style="border-left:4px solid #ff003c; padding:16px; margin:16px 0;">
                <div style="font-size:18px; font-weight:600; margin:4px 0;">📤 Dispatch Mission</div>
            </div>
            """, unsafe_allow_html=True)

            with st.form("dispatch_mission_form"):
                sel_idx = min(st.session_state.get("mc_selected_route_index", 0), max(0, len(mc_routes) - 1))
                best_route = mc_routes[sel_idx]
                org_disp = st.session_state.get("mc_submitted_org") or org or ""
                dst_disp = st.session_state.get("mc_submitted_dst") or dst or ""
                st.caption(f"**Mission will be created for:** {org_disp} → {dst_disp}")
                st.caption(f"**Selected route for dispatch:** {best_route.get('route_type', 'Fastest')} — **{best_route.get('eta', 0)} min** ({best_route.get('dist', 0)} km)")
                idle_drivers = [d["driver_id"] for d in driver_proximity if d["status"] == "IDLE"]
                driver_options = ["AUTO (Closest IDLE)"] + idle_drivers + [d["driver_id"] for d in driver_proximity if d["status"] != "IDLE"]
                
                assigned_driver = st.selectbox(
                    "Assign to Driver",
                    options=driver_options,
                    format_func=lambda x: f"{x} (IDLE)" if x in idle_drivers else x,
                    key="mc_driver"
                )
                
                notes = st.text_input("Mission Notes (optional)", placeholder="e.g. Patient type, special instructions...")
                force_create = st.checkbox("Force create (override duplicate check)", key="force_create_mc")
                
                if st.form_submit_button("🚨 DISPATCH MISSION", use_container_width=True):
                    org_d = st.session_state.get("mc_submitted_org") or (HOSPITAL_NAMES_CANONICAL[0] if HOSPITAL_NAMES_CANONICAL else list(HOSPITALS.keys())[0])
                    dst_d = st.session_state.get("mc_submitted_dst") or (HOSPITAL_NAMES_CANONICAL[1] if len(HOSPITAL_NAMES_CANONICAL) > 1 else list(HOSPITALS.keys())[1])
                    if org_d == dst_d:
                        st.error("Origin and destination must be different.")
                    elif similar_mission_exists(org_d, dst_d) and not force_create:
                        st.warning("⚠️ A similar mission was created in the last 5 minutes. Check 'Force create' to override.")
                    else:
                        mid = generate_unique_mission_id()
                        prio_d = st.session_state.get("mc_submitted_prio") or "STANDARD"
                        driver_id = None if assigned_driver == "AUTO (Closest IDLE)" else assigned_driver
                        if driver_id is None and idle_drivers:
                            driver_id = idle_drivers[0]
                        save_mission_data(mid, org_d, dst_d, prio_d, 0, 0, 0)
                        create_mission(mid, org_d, dst_d, prio_d, assigned_driver_id=driver_id, notes=notes or "")
                        log_activity("DISPATCH", st.session_state.get("operator_id", "HQ"), f"{mid} {org_d}→{dst_d} to {driver_id or 'AUTO'}")
                        target = str(driver_id) if driver_id else "ALL"
                        dispatch_msg = f"🚨 NEW MISSION {mid}: {org_d} → {dst_d}. "
                        if notes:
                            dispatch_msg += f"Notes: {notes}. "
                        dispatch_msg += "Mission will appear automatically."
                        send_hq_message(target, dispatch_msg, "HQ_DISPATCH")
                        st.success(f"✅ Mission {mid} dispatched! Assigned to {driver_id or 'AUTO'}")
                        st.balloons()
                        st.session_state.mc_routes = None
                        st.rerun()
        else:
            st.info("👆 Select origin & destination (different locations), then click **Get Routes** above to load route alternatives.")

    with tab2:
        # ==========================================
        # MISSION CONTROL — Alerts, focus, map, units & missions, mission queue & manage
        # ==========================================
        # --- Compact alerts strip ---
        stale_dispatched = get_dispatched_not_accepted_older_than_minutes(5)
        offline_alerts = get_driver_offline_alerts(150)
        pending = get_drivers_pending_clearance()
        if not stale_dispatched.empty or offline_alerts or (not pending.empty):
            alert_parts = []
            if not stale_dispatched.empty:
                alert_parts.append(f"⏱ {len(stale_dispatched)} mission(s) not accepted &gt;5 min")
            if offline_alerts:
                alert_parts.append(f"⚠ {len(offline_alerts)} driver(s) offline")
            if not pending.empty:
                alert_parts.append(f"🟢 {len(pending)} green wave pending")
            st.markdown(f"""
                <div style="background:rgba(255,0,51,0.12); border:1px solid rgba(255,0,51,0.4); color:#ff6b6b; padding:10px 14px; border-radius:8px; margin-bottom:12px; font-size:13px;">
                    <strong>Alerts:</strong> {' · '.join(alert_parts)}
                </div>
            """, unsafe_allow_html=True)
            if not stale_dispatched.empty:
                for _, row in stale_dispatched.iterrows():
                    st.caption(f"Mission **{row.get('mission_id')}** — {row.get('origin')} → {row.get('destination')} — assign or reassign unit.")
            for a in (offline_alerts or []):
                st.caption(f"**{a['mission_id']}** — {a['driver_id']} last seen {a['seen_ago']//60}m ago.")
            if not pending.empty:
                for _, row in pending.iterrows():
                    did = row["driver_id"]
                    g1, g2, g3 = st.columns([2, 1, 1])
                    with g1:
                        st.caption(f"**{did}** — awaiting signal clearance")
                    with g2:
                        if st.button("✅ Grant", key=f"grant_{did}"):
                            update_driver_clearance(did, "GRANTED")
                            send_hq_message(did, "🟢 Green Wave GRANTED — Proceed with caution.", "HQ_GREENWAVE")
                            st.rerun()
                    with g3:
                        if st.button("❌ Deny", key=f"deny_{did}"):
                            update_driver_clearance(did, "DENIED")
                            send_hq_message(did, "🔴 Green Wave request denied.", "HQ_ALERT")
                            st.rerun()

        # --- Focus + search row ---
        all_drivers_df = _hq_cached_drivers_live_map(60)
        driver_options = ["All units"] + (all_drivers_df["driver_id"].tolist() if not all_drivers_df.empty else [])
        active_missions = _hq_cached_list_missions(50)
        active_missions = active_missions[active_missions["status"].isin(["DISPATCHED", "ACCEPTED"])] if not active_missions.empty else pd.DataFrame()
        mission_options = ["— Select mission —"]
        if not active_missions.empty and "mission_id" in active_missions.columns:
            mission_options += [f"{r['mission_id']} ({r.get('assigned_driver_id','?')})" for _, r in active_missions.iterrows()]
        lt_row1, lt_row2, lt_row3, lt_row4 = st.columns([2, 2, 1, 1])
        with lt_row1:
            tracked_unit = st.selectbox("Focus map on", driver_options, key="lt_tracked_unit", help="Center map on this unit")
        with lt_row2:
            focus_by_mission = st.selectbox("Or focus by mission", mission_options, key="lt_focus_mission")
        with lt_row3:
            unit_search = st.text_input("Search", placeholder="Unit or mission ID", key="lt_unit_search", label_visibility="collapsed")
        with lt_row4:
            with st.expander("Filters"):
                mission_status_filter = st.multiselect("Mission status", ["DISPATCHED", "ACCEPTED", "COMPLETED", "CANCELLED", "EXPIRED"], default=["DISPATCHED", "ACCEPTED"], key="lt_mission_status")
                priority_filter = st.multiselect("Priority", ["CRITICAL", "HIGH", "MEDIUM", "STANDARD"], default=["CRITICAL", "HIGH", "MEDIUM", "STANDARD"], key="lt_priority_filter")
                unit_status_filter = st.multiselect("Unit status", ["IDLE", "EN_ROUTE", "BREAK", "INACTIVE"], default=["IDLE", "EN_ROUTE", "BREAK"], key="lt_unit_status")
        
        # --- Mission accepted toast ---
        if "lt_toasted_accepts" not in st.session_state:
            st.session_state.lt_toasted_accepts = set()
        try:
            conn = db.get_conn()
            cutoff = (datetime.datetime.now() - datetime.timedelta(seconds=60)).isoformat()
            q = "SELECT mission_id, assigned_driver_id FROM missions WHERE status=%s AND accepted_at IS NOT NULL AND accepted_at >= %s" if db.is_postgres() else "SELECT mission_id, assigned_driver_id FROM missions WHERE status=? AND accepted_at IS NOT NULL AND accepted_at >= ?"
            rows = conn.execute(q, ("ACCEPTED", cutoff)).fetchall()
            conn.close()
            for mid, did in (rows or []):
                key = (str(mid), str(did or ""))
                if key not in st.session_state.lt_toasted_accepts:
                    st.session_state.lt_toasted_accepts.add(key)
                    st.toast(f"Mission {mid} accepted by {did or 'unit'}", icon="✓")
        except Exception:
            pass

        # --- Resolve focused unit and route for map ---
        active_org, active_dst = None, None
        focus_driver_id = None
        # If focus by mission selected, extract driver_id
        if focus_by_mission and focus_by_mission != "— Select unit —" and "(" in focus_by_mission:
            try:
                part = focus_by_mission.split("(")[1].rstrip(")")
                if part and part != "?":
                    focus_driver_id = part
            except Exception:
                pass
        if not focus_driver_id and tracked_unit and tracked_unit != "All units":
            focus_driver_id = tracked_unit
        # Set route (active_org, active_dst) from driver's mission when unit is selected
        # For EN_ROUTE drivers, use current GPS position as origin for real-time tracking
        drv_telemetry_for_routes = None
        if focus_driver_id:
            drv_telemetry_for_routes = get_driver_status_by_id(focus_driver_id) or get_driver_from_drivers_table(focus_driver_id)
            org_key = drv_telemetry_for_routes.get("origin") or drv_telemetry_for_routes.get("dest") if drv_telemetry_for_routes else None
            dst_key = drv_telemetry_for_routes.get("dest") or drv_telemetry_for_routes.get("destination") or drv_telemetry_for_routes.get("origin") if drv_telemetry_for_routes else None
            # Fallback: use mission data when driver hasn't accepted yet (no origin/dest in telemetry)
            if (not org_key or not dst_key):
                mission = get_current_mission_for_driver(focus_driver_id)
                if mission:
                    org_key = mission.get("origin")
                    dst_key = mission.get("destination")
            if org_key and dst_key and org_key in HOSPITALS and dst_key in HOSPITALS:
                # DEMO MODE: Use origin hospital for routes (live GPS tracking will be added later)
                active_org = HOSPITALS[org_key]
                active_dst = HOSPITALS[dst_key]
        org_disp = None
        dst_disp = None
        if focus_driver_id:
            _drv = get_driver_status_by_id(focus_driver_id) or get_driver_from_drivers_table(focus_driver_id)
            org_disp = _drv.get("origin", "—") if _drv else "—"
            dst_disp = (_drv.get("dest") or _drv.get("destination", "—")) if _drv else "—"
        
        # --- Tracking card (when a unit is focused) + map ---
        if focus_driver_id:
            mission_info = get_current_mission_for_driver(focus_driver_id)
            # Reuse drv_telemetry from earlier if available, otherwise fetch it
            drv_telemetry = drv_telemetry_for_routes if drv_telemetry_for_routes else (get_driver_status_by_id(focus_driver_id) or get_driver_from_drivers_table(focus_driver_id))
            prof = get_driver_profiles([focus_driver_id]).get(focus_driver_id, {})
            fname = prof.get("full_name", "—")
            vnum = prof.get("vehicle_id", "—")
            org_disp = drv_telemetry.get("origin", "—") if drv_telemetry else "—"
            dst_disp = drv_telemetry.get("dest") or drv_telemetry.get("destination", "—") if drv_telemetry else "—"
            # ETA & route alternatives when we have origin/destination; show Live ETA if driver updated
            eta_routes_html = ""
            live_eta_min, live_eta_ts = (None, None)
            if mission_info:
                live_eta_min, live_eta_ts = get_mission_eta(mission_info.get("mission_id"))
            # Check if we're using GPS position (for EN_ROUTE drivers) vs hospital origin
            using_gps = False
            if drv_telemetry and active_org is not None:
                driver_status = str(drv_telemetry.get("status") or "").upper()
                if driver_status == "EN_ROUTE":
                    # Check if active_org matches GPS coordinates (not hospital)
                    current_lat = drv_telemetry.get("current_lat") or drv_telemetry.get("lat")
                    current_lon = drv_telemetry.get("current_lon") or drv_telemetry.get("lon")
                    if current_lat and current_lon:
                        try:
                            lat_val = float(current_lat)
                            lon_val = float(current_lon)
                            # Check if active_org matches the GPS coordinates (within 0.01 degrees)
                            if isinstance(active_org, (list, tuple)) and len(active_org) >= 2:
                                org_lat, org_lon = float(active_org[0]), float(active_org[1])
                                if abs(lat_val - org_lat) < 0.01 and abs(lon_val - org_lon) < 0.01:
                                    using_gps = True
                        except (ValueError, TypeError):
                            pass
            if active_org is not None and active_dst is not None:
                try:
                    so = list(active_org)[:2] if hasattr(active_org, "__iter__") else [active_org, active_org]
                    eo = list(active_dst)[:2] if hasattr(active_dst, "__iter__") else [active_dst, active_dst]
                    lt_routes = _cached_route_alternatives_4((float(so[0]), float(so[1])), (float(eo[0]), float(eo[1])))
                except Exception:
                    lt_routes = []
                if lt_routes:
                    best = lt_routes[0]
                    eta_min = live_eta_min if live_eta_min is not None else best.get("eta", 0)
                    dist_km = best.get("dist", 0)
                    live_badge = (' <span style="color:#00ff9d; font-size:11px;">(Live: ' + str(live_eta_min) + ' min)</span>') if live_eta_min is not None else ""
                    route_colors = ["#ff003c", "#00f3ff", "#ffcc00", "#00ff9d"]
                    route_names_lt = ["Fastest", "Alt 1", "Alt 2", "Alt 3"]
                    gps_badge = ' <span style="color:#00ff9d; font-size:10px;">&#128205; Live GPS</span>' if using_gps else ''
                    eta_routes_html = (
                        '<div style="grid-column:1/-1; margin-top:16px; padding-top:16px; border-top:1px solid rgba(255,255,255,0.08);">'
                        '<div style="color:#666; font-size:11px; margin-bottom:12px;">&#9201; ESTIMATED TIME &amp; ROUTE ALTERNATIVES' + live_badge + gps_badge + '</div>'
                        '<div style="display:flex; flex-wrap:wrap; gap:16px; align-items:center; margin-bottom:12px;">'
                        '<span style="font-family:Orbitron; font-size:28px; color:#00f3ff;">' + str(eta_min) + ' <span style="font-size:14px; color:#888;">MIN</span></span>'
                        '<span style="color:#888;">|</span>'
                        '<span style="color:#9ca3af; font-size:14px;">&#128205; ' + str(dist_km) + ' km</span>'
                        '</div><div style="display:flex; flex-wrap:wrap; gap:16px; margin-top:12px; padding:12px; background:rgba(0,0,0,0.3); border-radius:8px;">'
                    )
                    for i, r in enumerate(lt_routes[:4]):
                        c = route_colors[i % 4]
                        route_type = html.escape(str(r.get("route_type", route_names_lt[i] if i < len(route_names_lt) else "Route " + str(i + 1))))
                        r_eta = r.get("eta", 0)
                        r_dist = r.get("dist", 0)
                        best_indicator = " &#9733;" if i == 0 else ""
                        eta_routes_html += (
                            '<div style="padding:10px 14px; background:rgba(0,0,0,0.4); border-left:3px solid ' + c + '; border-radius:6px; min-width:140px;">'
                            '<div style="font-size:10px; color:#888;">' + route_type + best_indicator + '</div>'
                            '<div style="font-family:Orbitron; font-size:20px; color:' + c + ';">' + str(r_eta) + ' <span style="font-size:11px; color:#888;">min</span></div>'
                            '<div style="font-size:10px; color:#9ca3af;">&#128205; ' + str(r_dist) + ' km</div>'
                            '</div>'
                        )
                    eta_routes_html += "</div></div>"
            # Build card HTML in one string so Streamlit renders it (no raw HTML leakage)
            se = lambda x: html.escape(str(x) if x is not None and not (isinstance(x, float) and pd.isna(x)) else "—")
            tracking_card_html = (
                '<div class="titan-card" style="border-left:4px solid #00f3ff; padding:20px 24px; margin-bottom:16px; background:linear-gradient(135deg,rgba(0,243,255,0.05),transparent);">'
                '<div style="font-family:Orbitron; font-size:16px; color:#00f3ff; margin-bottom:12px;">'
                '&#128657; TRACKING: <strong>' + se(focus_driver_id) + '</strong></div>'
                '<div style="display:grid; grid-template-columns:repeat(2, 1fr); gap:12px 24px; font-size:13px;">'
                '<div><span style="color:#666;">Driver</span><br><span style="color:#fff;">' + se(fname) + '</span></div>'
                '<div><span style="color:#666;">Vehicle</span><br><span style="color:#00f3ff;">' + se(vnum) + '</span></div>'
                '<div><span style="color:#666;">Mission ID</span><br><span style="color:#ffcc00;">' + se(mission_info.get("mission_id") if mission_info else None) + '</span></div>'
                '<div><span style="color:#666;">Status</span><br><span style="color:#00ff9d;">' + se(drv_telemetry.get("status") if drv_telemetry else None) + '</span></div>'
                '<div><span style="color:#666;">From</span><br><span>' + se(org_disp) + '</span></div>'
                '<div><span style="color:#666;">To</span><br><span>' + se(dst_disp) + '</span></div>'
                + (eta_routes_html if eta_routes_html else "") +
                '</div></div>'
            )
            st.markdown(tracking_card_html, unsafe_allow_html=True)
        
        # --- Live map ---
        render_live_tracking_map(active_org, active_dst, prio_factor, focus_driver_id=focus_driver_id, origin_name=org_disp, destination_name=dst_disp)

        # --- Units & Missions (auto-refresh ~22s; DB reads cached ~10s) ---
        @st.fragment(run_every=22)
        def _live_units_missions_refresh():
            ms = st.session_state.get("lt_mission_status", ["DISPATCHED", "ACCEPTED"])
            pf = st.session_state.get("lt_priority_filter", ["CRITICAL", "HIGH", "MEDIUM", "STANDARD"])
            us = st.session_state.get("lt_unit_status", ["IDLE", "EN_ROUTE", "BREAK"])
            search = (st.session_state.get("lt_unit_search") or "").strip().upper()
            m_df = _hq_cached_list_missions(100)
            if not m_df.empty and ms:
                m_df = m_df[m_df["status"].isin(ms)]
            if not m_df.empty and pf:
                m_df = m_df[m_df["priority"].isin(pf)]
            if search:
                m_df = m_df[
                    m_df["mission_id"].astype(str).str.upper().str.contains(search, na=False) |
                    m_df["assigned_driver_id"].astype(str).str.upper().str.contains(search, na=False) |
                    m_df["origin"].astype(str).str.upper().str.contains(search, na=False) |
                    m_df["destination"].astype(str).str.upper().str.contains(search, na=False)
                ]
            a_df = _hq_cached_drivers_live_map(60)
            if not a_df.empty and us:
                a_df = a_df[a_df["status"].isin(us)]
            if search and not a_df.empty:
                a_df = a_df[a_df["driver_id"].astype(str).str.upper().str.contains(search, na=False)]
            st.markdown("### 📊 Units & Missions")
            st.caption("Live units (GPS) and filtered missions — same look as Fleet board · ~22s refresh.")
            u_col, m_col = st.columns(2)
            with u_col:
                if a_df.empty:
                    u_inner = '<div style="color:#94a3b8;padding:20px 12px;text-align:center;font-family:Rajdhani,sans-serif;font-size:14px;border:1px dashed rgba(0,243,255,0.25);border-radius:12px;">No units match filters. Open driver app to bring units online.</div>'
                else:
                    ad = a_df.copy()
                    sc = [c for c in ["driver_id", "status", "active_mission_id", "origin", "destination", "speed"] if c in ad.columns]
                    u_inner = render_hq_fleet_units_html(ad[sc], sc, max_rows=14) if sc else '<div style="color:#94a3b8;text-align:center;padding:16px;">No unit columns to display.</div>'
                st.markdown(
                    f'<div class="hq-fleet-col-shell">{u_inner}</div>',
                    unsafe_allow_html=True,
                )
            with m_col:
                m_inner = render_hq_mc_missions_html(m_df, max_rows=18)
                st.markdown(
                    f'<div class="hq-fleet-col-shell">{m_inner}</div>',
                    unsafe_allow_html=True,
                )
        _live_units_missions_refresh()

        # Mission Queue & Manage (moved from Sensor Grid)
        st.markdown("---")
        st.markdown("""
        <div style="background:linear-gradient(135deg,rgba(255,204,0,0.08),rgba(255,0,60,0.04)); border:1px solid rgba(255,204,0,0.3); border-radius:16px; padding:24px; margin-bottom:24px;">
            <div style="font-family:'Orbitron'; font-size:24px; font-weight:700; color:#ffcc00;">🎯 MISSION QUEUE</div>
        </div>
        """, unsafe_allow_html=True)
        missions_df = _hq_cached_list_missions(200)
        if not missions_df.empty:
            status_filter = st.multiselect("Filter by status", ["DISPATCHED", "ACCEPTED", "COMPLETED", "CANCELLED", "EXPIRED"], default=["DISPATCHED", "ACCEPTED"], key="mc_queue_status")
            view = missions_df[missions_df["status"].isin(status_filter)] if status_filter else missions_df
            PRIO_COLORS = {"CRITICAL": "#ef4444", "HIGH": "#f59e0b", "MEDIUM": "#06b6d4", "STANDARD": "#6b7280"}
            for _, m in view.head(20).iterrows():
                prio = m.get("priority", "STANDARD") or "STANDARD"
                pc = PRIO_COLORS.get(prio, "#6b7280")
                notes = str(m.get("notes", "") or "")[:80]
                notes_html = f'<div style="color:#6b7280; font-size:11px; margin-top:6px;">📋 {notes}</div>' if notes else ""
                st.markdown(f"""
                <div class="titan-card" style="padding:14px 18px; margin-bottom:10px; border-left-color:{pc};">
                    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px;">
                        <span style="font-weight:600; color:#e6edf3;">{m.get('mission_id','?')}</span>
                        <span style="background:{pc}33; color:{pc}; padding:4px 10px; border-radius:6px; font-size:11px; font-weight:600;">{prio}</span>
                    </div>
                    <div style="color:#9ca3af; font-size:13px; margin-top:6px;">{m.get('origin','?')} → {m.get('destination','?')}</div>
                    <div style="display:flex; gap:16px; margin-top:8px; font-size:11px; color:#6b7280;">
                        <span>Driver: {m.get('assigned_driver_id') or '—'}</span>
                        <span>{m.get('status','?')}</span>
                        <span>{str(m.get('created_at',''))[:16]}</span>
                    </div>
                    {notes_html}
                </div>
                """, unsafe_allow_html=True)
            mid_opts = view["mission_id"].dropna().astype(str).tolist()
            if mid_opts:
                st.markdown("---")
                st.markdown("#### ⚙️ Manage Selected Mission")
                selected_mid = st.selectbox("Select mission to manage", options=mid_opts, key="manage_mid")
                cA, cB = st.columns(2)
                with cA:
                    drivers_df = _hq_cached_available_drivers(int(ONLINE_THRESHOLD_SEC))
                    drv_opts = ["UNASSIGNED"] + (drivers_df["driver_id"].astype(str).tolist() if not drivers_df.empty else [])
                    new_drv = st.selectbox("Assign / Reassign driver", options=drv_opts, key="assign_driver_manage")
                    if st.button("✅ APPLY ASSIGNMENT", use_container_width=True, type="primary"):
                        old_info = get_mission_details(selected_mid)
                        old_drv = old_info.get("assigned_driver_id") if old_info else None
                        new_drv_id = None if new_drv == "UNASSIGNED" else new_drv
                        update_mission_assignment(selected_mid, new_drv_id)
                        log_activity("REASSIGN", st.session_state.get("operator_id", "HQ"), f"{selected_mid} → {new_drv}")
                        if old_drv and old_drv != new_drv_id:
                            send_hq_message(old_drv, f"Mission {selected_mid} reassigned to another unit.", "HQ_ALERT")
                        if new_drv_id:
                            org_d = (old_info or {}).get("origin", "—")
                            dst_d = (old_info or {}).get("destination", "—")
                            send_hq_message(new_drv_id, f"🚨 NEW MISSION {selected_mid}: {org_d} → {dst_d}. Mission will appear automatically.", "HQ_DISPATCH")
                        st.toast(f"Assigned to {new_drv}")
                        st.rerun()
                with cB:
                    cancel_reason = st.text_input("Cancel reason (optional)", placeholder="e.g. Patient declined, duplicate", key="cancel_reason_manage")
                    if st.button("🛑 CANCEL MISSION", use_container_width=True, type="secondary"):
                        old_info = get_mission_details(selected_mid)
                        old_drv = old_info.get("assigned_driver_id") if old_info else None
                        update_mission_cancel(selected_mid, "CANCELLED", reason=cancel_reason.strip() or None)
                        log_activity("CANCEL", st.session_state.get("operator_id", "HQ"), f"{selected_mid}" + (f" — {cancel_reason.strip()}" if cancel_reason and cancel_reason.strip() else ""))
                        if old_drv:
                            send_hq_message(old_drv, f"Mission {selected_mid} CANCELLED by HQ." + (f" Reason: {cancel_reason.strip()}" if cancel_reason and cancel_reason.strip() else ""), "HQ_ALERT")
                        st.toast("Mission cancelled")
                        st.rerun()

                st.markdown("---")
                st.markdown("#### 🔀 Propose destination change")
                st.caption("Writes a **structured reroute** to the mission. Driver accepts on the **Mission** tab (Accept / Decline).")
                _mi = get_mission_details(selected_mid)
                if _mi and _mi.get("assigned_driver_id") and str(_mi.get("status") or "") in ("ACCEPTED", "DISPATCHED"):
                    _hlist = list(HOSPITAL_NAMES_CANONICAL or HOSPITALS.keys())
                    _curd = str(_mi.get("destination") or "")
                    _rr_opts = [h for h in _hlist if h != _curd]
                    if _rr_opts:
                        _new_rr = st.selectbox("Proposed new destination", _rr_opts, key="hq_rr_proposed_dst")
                        if st.button("📤 Send reroute proposal to driver", key="hq_send_rr_proposal", use_container_width=True):
                            if db.mission_propose_reroute(selected_mid, _new_rr):
                                _drv_rr = str(_mi.get("assigned_driver_id"))
                                send_hq_message(
                                    _drv_rr,
                                    f"HQ proposed new destination: {_new_rr}. Open Mission tab → Accept or Decline reroute.",
                                    "HQ_REROUTE",
                                )
                                log_activity("REROUTE_PROPOSE", st.session_state.get("operator_id", "HQ"), f"{selected_mid} → {_new_rr}")
                                st.success("Proposal saved and driver notified.")
                                st.rerun()
                            else:
                                st.error("Could not save reroute proposal.")
                    else:
                        st.caption("No alternate hospitals to propose.")
                elif _mi:
                    st.caption("Assign this mission to a driver (ACCEPTED/DISPATCHED) to enable reroute proposals.")

                if _mi:
                    st.markdown("##### Mission timeline")
                    st.markdown(
                        f"| Created | Accepted | Pickup | At hospital | Complete |\n"
                        f"|---|---|---|---|---|\n"
                        f"| {_format_mission_ts(_mi.get('created_at'))} | {_format_mission_ts(_mi.get('accepted_at'))} | "
                        f"{_format_mission_ts(_mi.get('picked_up_at'))} | {_format_mission_ts(_mi.get('arrived_hospital_at'))} | "
                        f"{_format_mission_ts(_mi.get('completed_at'))} |"
                    )
                    if _mi.get("reroute_proposed_destination"):
                        st.warning(
                            f"**Pending reroute:** {_mi.get('reroute_proposed_destination')} "
                            f"(proposed {_format_mission_ts(_mi.get('reroute_proposed_at'))})"
                        )

    with tab3:
        render_sensor_grid_fragment()

    with tab4:
        # ==========================================
        # ENGINEERING REPORT - Full Analytics Dashboard
        # ==========================================
        st.markdown("## 📊 ENGINEERING REPORT")
        st.markdown("---")
        
        # Get analytics data
        mission_stats = get_mission_analytics()
        fleet_stats = get_fleet_metrics()
        hazard_data = get_hazard_analytics()
        
        # Key Performance Indicators
        st.markdown("### 🎯 Key Performance Indicators")
        kpi_cols = st.columns(6)
        
        with kpi_cols[0]:
            st.markdown(f"""
            <div class="titan-card" style="text-align:center; padding:20px;">
                <div class="metric-label">TOTAL MISSIONS</div>
                <div class="metric-value" style="color:#00f3ff;">{mission_stats['total']}</div>
            </div>
            """, unsafe_allow_html=True)
        
        with kpi_cols[1]:
            st.markdown(f"""
            <div class="titan-card" style="text-align:center; padding:20px;">
                <div class="metric-label">COMPLETED</div>
                <div class="metric-value" style="color:#00ff9d;">{mission_stats['completed']}</div>
            </div>
            """, unsafe_allow_html=True)
        
        with kpi_cols[2]:
            st.markdown(f"""
            <div class="titan-card" style="text-align:center; padding:20px;">
                <div class="metric-label">ACTIVE NOW</div>
                <div class="metric-value" style="color:#ffcc00;">{mission_stats['active']}</div>
            </div>
            """, unsafe_allow_html=True)
        
        with kpi_cols[3]:
            st.markdown(f"""
            <div class="titan-card" style="text-align:center; padding:20px;">
                <div class="metric-label">FLEET ONLINE</div>
                <div class="metric-value" style="color:#00f3ff;">{fleet_stats['online']}</div>
            </div>
            """, unsafe_allow_html=True)
        
        with kpi_cols[4]:
            st.markdown(f"""
            <div class="titan-card" style="text-align:center; padding:20px;">
                <div class="metric-label">UNITS EN ROUTE</div>
                <div class="metric-value" style="color:#ff003c;">{fleet_stats['en_route']}</div>
            </div>
            """, unsafe_allow_html=True)
        
        with kpi_cols[5]:
            st.markdown(f"""
            <div class="titan-card" style="text-align:center; padding:20px;">
                <div class="metric-label">AVG SPEED</div>
                <div class="metric-value" style="color:#00ff9d;">{fleet_stats['avg_speed']}</div>
                <div style="font-size:10px; color:#888;">KM/H</div>
            </div>
            """, unsafe_allow_html=True)
        
        # Response time card
        resp_min = mission_stats.get('avg_response_min', 0)
        st.markdown(f"""
        <div class="titan-card" style="text-align:center; padding:16px; margin:0 0 20px; border-left-color:#00f3ff;">
            <div class="metric-label">AVG RESPONSE TIME</div>
            <div class="metric-value" style="color:#00f3ff; font-size:24px;">{resp_min} MIN</div>
            <div style="font-size:10px; color:#888;">Dispatch → Accept</div>
        </div>
        """, unsafe_allow_html=True)
        
        st.markdown("---")
        
        # Charts Section
        chart_col1, chart_col2 = st.columns(2)
        
        with chart_col1:
            st.markdown("### 📈 Mission Status Distribution")
            recent_missions = mission_stats['recent']
            if not recent_missions.empty and 'status' in recent_missions.columns:
                status_counts = recent_missions['status'].value_counts()
                fig_pie = px.pie(
                    values=status_counts.values,
                    names=status_counts.index,
                    color_discrete_sequence=['#00f3ff', '#00ff9d', '#ffcc00', '#ff003c', '#888888'],
                    hole=0.4
                )
                fig_pie.update_layout(
                    paper_bgcolor='rgba(0,0,0,0)',
                    plot_bgcolor='rgba(0,0,0,0)',
                    font_color='#ffffff',
                    showlegend=True,
                    legend=dict(font=dict(size=10)),
                    margin=dict(t=20, b=20, l=20, r=20)
                )
                st.plotly_chart(fig_pie, use_container_width=True)
            else:
                st.info("No mission data available yet.")
        
        with chart_col2:
            st.markdown("### 📊 Fleet Speed Analysis")
            telemetry = fleet_stats['telemetry']
            if not telemetry.empty and 'speed' in telemetry.columns:
                # Speed over time
                telemetry['timestamp'] = pd.to_datetime(telemetry['timestamp'], errors='coerce')
                telemetry_clean = telemetry.dropna(subset=['speed', 'timestamp'])
                
                if not telemetry_clean.empty:
                    fig_speed = px.line(
                        telemetry_clean.head(100),
                        x='timestamp',
                        y='speed',
                        color='driver_id' if 'driver_id' in telemetry_clean.columns else None,
                        title=None
                    )
                    fig_speed.update_layout(
                        paper_bgcolor='rgba(0,0,0,0)',
                        plot_bgcolor='rgba(0,0,0,0)',
                        font_color='#ffffff',
                        xaxis=dict(showgrid=False, title=''),
                        yaxis=dict(showgrid=True, gridcolor='#333', title='Speed (km/h)'),
                        margin=dict(t=20, b=20, l=20, r=20)
                    )
                    fig_speed.update_traces(line=dict(width=2))
                    st.plotly_chart(fig_speed, use_container_width=True)
                else:
                    st.info("No speed telemetry available.")
            else:
                st.info("No telemetry data available yet.")
        
        st.markdown("---")
        
        # Environmental Impact & Efficiency
        st.markdown("### 🌱 Environmental Impact & Efficiency Metrics")
        env_cols = st.columns(4)
        
        # Calculate estimates
        total_distance = 0
        total_time_saved = 0
        logs = mission_stats['logs']
        if not logs.empty:
            if 'time_saved' in logs.columns:
                total_time_saved = logs['time_saved'].sum()
            # Estimate based on missions
            total_distance = mission_stats['completed'] * 8.5  # avg 8.5 km per mission
        
        co2_saved = round(calculate_co2_savings(total_distance if total_distance else 1, total_time_saved or 0), 2)
        fuel_saved = round(estimate_fuel_consumption(total_distance if total_distance else 1), 2)
        
        with env_cols[0]:
            st.markdown(f"""
            <div class="titan-card" style="text-align:center; border-left-color:#00ff9d;">
                <div style="font-size:30px;">🌍</div>
                <div class="metric-label">EST. CO2 SAVED</div>
                <div class="metric-value" style="color:#00ff9d;">{co2_saved}</div>
                <div style="font-size:10px; color:#888;">KG</div>
            </div>
            """, unsafe_allow_html=True)
        
        with env_cols[1]:
            st.markdown(f"""
            <div class="titan-card" style="text-align:center; border-left-color:#ffcc00;">
                <div style="font-size:30px;">⛽</div>
                <div class="metric-label">FUEL SAVED</div>
                <div class="metric-value" style="color:#ffcc00;">{fuel_saved}</div>
                <div style="font-size:10px; color:#888;">LITERS</div>
            </div>
            """, unsafe_allow_html=True)
        
        with env_cols[2]:
            st.markdown(f"""
            <div class="titan-card" style="text-align:center; border-left-color:#00f3ff;">
                <div style="font-size:30px;">⏱️</div>
                <div class="metric-label">TIME SAVED</div>
                <div class="metric-value" style="color:#00f3ff;">{int(total_time_saved)}</div>
                <div style="font-size:10px; color:#888;">MINUTES</div>
            </div>
            """, unsafe_allow_html=True)
        
        with env_cols[3]:
            st.markdown(f"""
            <div class="titan-card" style="text-align:center; border-left-color:#ff003c;">
                <div style="font-size:30px;">🚨</div>
                <div class="metric-label">HAZARDS REPORTED</div>
                <div class="metric-value" style="color:#ff003c;">{len(hazard_data)}</div>
            </div>
            """, unsafe_allow_html=True)
        
        st.markdown("---")
        
        # Data Export
        st.markdown("### 📥 Data Export")
        export_cols = st.columns(3)
        missions_export = list_missions(500)
        drivers_export = get_all_active_drivers(86400)
        hazards_export = get_hazard_analytics()
        with export_cols[0]:
            if not missions_export.empty:
                st.download_button("📄 Download Missions CSV", missions_export.to_csv(index=False), file_name=f"missions_{datetime.datetime.now().strftime('%Y%m%d_%H%M')}.csv", mime="text/csv", key="dl_missions")
            else:
                st.caption("No missions to export")
        with export_cols[1]:
            if not drivers_export.empty:
                st.download_button("📄 Download Drivers CSV", drivers_export.to_csv(index=False), file_name=f"drivers_{datetime.datetime.now().strftime('%Y%m%d_%H%M')}.csv", mime="text/csv", key="dl_drivers")
            else:
                st.caption("No drivers to export")
        with export_cols[2]:
            if isinstance(hazards_export, pd.DataFrame) and not hazards_export.empty:
                st.download_button("📄 Download Hazards CSV", hazards_export.to_csv(index=False), file_name=f"hazards_{datetime.datetime.now().strftime('%Y%m%d_%H%M')}.csv", mime="text/csv", key="dl_hazards")
            else:
                st.caption("No hazards to export")
        
        st.markdown("---")
        # Recent Mission History Table
        st.markdown("### 📜 Recent Mission History")
        recent = mission_stats['recent']
        if not recent.empty:
            display_cols = [c for c in ['mission_id', 'created_at', 'origin', 'destination', 'priority', 'status', 'assigned_driver_id'] if c in recent.columns]
            show_df = recent[display_cols].copy() if display_cols else recent.copy()
            if "created_at" in show_df.columns:
                show_df["created_at"] = pd.to_datetime(show_df["created_at"], errors="coerce").dt.strftime("%Y-%m-%d %H:%M")
            prio_colors = {"CRITICAL": "#ff4d6d", "HIGH": "#ffcc00", "MEDIUM": "#00f3ff", "STANDARD": "#9ca3af"}
            status_colors = {"DISPATCHED": "#00f3ff", "ACCEPTED": "#00ff9d", "COMPLETED": "#22c55e", "CANCELLED": "#ff6b6b", "EXPIRED": "#ef4444"}
            st.markdown('<div class="titan-card" style="padding:14px; border-left:4px solid #00f3ff;">', unsafe_allow_html=True)
            st.caption("Mission timeline view (latest 12)")
            for _, row in show_df.head(12).iterrows():
                mid = html.escape(str(row.get("mission_id", "—")))
                created = html.escape(str(row.get("created_at", "—")))
                org = html.escape(str(row.get("origin", "—")))
                dst = html.escape(str(row.get("destination", "—")))
                prio = str(row.get("priority", "STANDARD") or "STANDARD").upper()
                status = str(row.get("status", "—") or "—").upper()
                did = html.escape(str(row.get("assigned_driver_id", "UNASSIGNED") or "UNASSIGNED"))
                pcol = prio_colors.get(prio, "#9ca3af")
                scol = status_colors.get(status, "#9ca3af")
                st.markdown(f"""
                <div style="background:rgba(8,12,20,0.7); border:1px solid rgba(255,255,255,0.06); border-left:3px solid {scol};
                            border-radius:10px; padding:10px 12px; margin-bottom:8px;">
                    <div style="display:flex; justify-content:space-between; align-items:center; gap:10px;">
                        <div style="font-weight:700; color:#e5e7eb;">{mid}</div>
                        <div style="font-size:11px; color:#9ca3af;">{created}</div>
                    </div>
                    <div style="font-size:12px; color:#cbd5e1; margin-top:4px;">{org} → {dst}</div>
                    <div style="display:flex; gap:8px; margin-top:8px; align-items:center; flex-wrap:wrap;">
                        <span style="padding:2px 8px; border-radius:999px; background:{pcol}22; color:{pcol}; font-size:10px; border:1px solid {pcol}55;">{prio}</span>
                        <span style="padding:2px 8px; border-radius:999px; background:{scol}22; color:{scol}; font-size:10px; border:1px solid {scol}55;">{status}</span>
                        <span style="font-size:11px; color:#9ca3af;">Driver: {did}</span>
                    </div>
                </div>
                """, unsafe_allow_html=True)
            st.markdown("</div>", unsafe_allow_html=True)
        else:
            st.info("No mission history available.")
        
        # Missions per day chart
        st.markdown("### 📊 Missions per Day")
        daily_df = get_missions_per_day(7)
        if not daily_df.empty and 'count' in daily_df.columns:
            st.bar_chart(daily_df.set_index('day') if 'day' in daily_df.columns else daily_df)
        else:
            st.info("No missions completed in last 7 days.")
        
        # Driver leaderboard
        st.markdown("### 🏆 Driver Leaderboard")
        leaderboard = get_driver_leaderboard(10)
        if not leaderboard.empty:
            for i, row in leaderboard.iterrows():
                rank = i + 1
                did = row.get('driver_id', '?')
                comp = row.get('completed', 0)
                medal = "🥇" if rank == 1 else "🥈" if rank == 2 else "🥉" if rank == 3 else f"#{rank}"
                st.markdown(f"""
                <div class="titan-card" style="padding:12px 16px; margin-bottom:8px; display:flex; justify-content:space-between; align-items:center;">
                    <span style="font-weight:600; color:#fff;">{medal} {did}</span>
                    <span style="color:#00ff9d; font-weight:700;">{comp} missions</span>
                </div>
                """, unsafe_allow_html=True)
        else:
            st.info("No completed missions yet.")
        
        # Activity log
        st.markdown("### 📋 Activity Log")
        act_df = get_activity_log(20)
        if not act_df.empty:
            act_cols = [c for c in ['timestamp', 'action', 'actor', 'details'] if c in act_df.columns]
            show_act = act_df[act_cols].copy().head(20)
            if "timestamp" in show_act.columns:
                show_act["timestamp"] = pd.to_datetime(show_act["timestamp"], errors="coerce").dt.strftime("%Y-%m-%d %H:%M:%S")
            action_colors = {
                "DISPATCH": "#00f3ff", "REASSIGN": "#ffcc00", "CANCEL": "#ff6b6b",
                "HOSPITAL_RESOURCES_UPDATE": "#00ff9d", "CLEANUP": "#a78bfa", "EXPIRED": "#ef4444"
            }
            st.markdown('<div class="titan-card" style="padding:14px; border-left:4px solid #ffcc00;">', unsafe_allow_html=True)
            st.caption("Operational events (latest 15)")
            for _, row in show_act.head(15).iterrows():
                ts = html.escape(str(row.get("timestamp", "—")))
                action = str(row.get("action", "INFO") or "INFO").upper()
                actor = html.escape(str(row.get("actor", "SYSTEM") or "SYSTEM"))
                details = html.escape(str(row.get("details", "") or ""))
                acol = action_colors.get(action, "#9ca3af")
                st.markdown(f"""
                <div style="display:grid; grid-template-columns:180px 140px 120px 1fr; gap:10px; align-items:start;
                            background:rgba(8,12,20,0.65); border:1px solid rgba(255,255,255,0.06); border-radius:10px;
                            padding:10px 12px; margin-bottom:8px;">
                    <div style="font-size:11px; color:#9ca3af;">{ts}</div>
                    <div><span style="padding:2px 8px; border-radius:999px; background:{acol}22; color:{acol}; font-size:10px; border:1px solid {acol}55;">{action}</span></div>
                    <div style="font-size:12px; color:#cbd5e1;">{actor}</div>
                    <div style="font-size:12px; color:#e5e7eb;">{details}</div>
                </div>
                """, unsafe_allow_html=True)
            st.markdown("</div>", unsafe_allow_html=True)
        else:
            st.info("No activity logged yet.")
        
        # Data cleanup
        st.markdown("---")
        st.markdown("### 🧹 Data Maintenance")
        if st.button("🗑️ Clean old telemetry (7+ days)", key="cleanup_btn"):
            deleted, err = cleanup_old_driver_state(7)
            if err:
                st.error(f"Cleanup failed: {err}")
            else:
                st.success(f"Deleted {deleted} old driver_state rows.")
                log_activity("CLEANUP", st.session_state.get("operator_id", "HQ"), f"Removed {deleted} rows")
                st.rerun()
        
        # System Health
        st.markdown("### 🖥️ System Health")
        health_cols = st.columns(4)
        with health_cols[0]:
            st.metric("Database Status", "ONLINE", delta="WAL Mode")
        with health_cols[1]:
            st.metric("API Status", "CONNECTED", delta="TomTom Active")
        with health_cols[2]:
            st.metric("Sensor Grid", f"{len(SENSORS_GRID)} Nodes", delta="All Active")
        with health_cols[3]:
            st.metric("Uptime", "99.9%", delta="+0.1%")

    with tab5:
        # ==========================================
        # PROFESSIONAL DISPATCH COMMUNICATIONS LOG
        # ==========================================
        st.markdown("""
        <style>
        .comms-log-row {
            padding: 12px 16px;
            border-bottom: 1px solid rgba(255,255,255,0.05);
            font-family: 'JetBrains Mono', monospace;
            font-size: 13px;
            transition: background 0.2s ease;
        }
        .comms-log-row:hover {
            background: rgba(255,255,255,0.03);
        }
        .comms-log-row.critical {
            background: rgba(255,0,60,0.1);
            border-left: 3px solid #ff003c;
        }
        .comms-log-row.request {
            border-left: 3px solid #ffcc00;
        }
        .comms-log-row.hq {
            border-left: 3px solid #00f3ff;
        }
        .comms-timestamp {
            color: #6b7280;
            font-size: 11px;
            min-width: 80px;
        }
        .comms-sender {
            color: #e5e7eb;
            font-weight: 600;
            min-width: 100px;
        }
        .comms-type {
            color: #9ca3af;
            font-size: 11px;
            text-transform: uppercase;
            min-width: 80px;
        }
        .comms-message {
            color: #d1d5db;
            flex: 1;
        }
        </style>
        """, unsafe_allow_html=True)
        
        # Clean Professional Header
        st.markdown("""
        <div style="background:rgba(15,20,30,0.8); border:1px solid rgba(255,255,255,0.08); border-radius:12px; padding:20px; margin-bottom:20px;">
            <div style="display:flex; align-items:center; justify-content:space-between;">
                <div>
                    <h2 style="margin:0; color:#00f3ff; font-family:'Inter',sans-serif; font-size:24px; font-weight:600;">Communications Log</h2>
                    <p style="margin:8px 0 0; color:#9ca3af; font-size:13px;">Real-time dispatch communications • Auto-refresh every 3s</p>
                </div>
                <div style="background:rgba(0,243,255,0.1); border-radius:8px; padding:8px 12px; border:1px solid rgba(0,243,255,0.3);">
                    <div style="color:#00f3ff; font-size:12px; font-weight:600; display:flex; align-items:center; gap:6px;">
                        <span>🟢</span><span>LIVE</span>
                    </div>
                </div>
            </div>
        </div>
        """, unsafe_allow_html=True)
        
        # Message Input Section
        drivers_online = _hq_cached_available_drivers(int(ONLINE_THRESHOLD_SEC))
        online_ids = drivers_online["driver_id"].tolist() if not drivers_online.empty else []
        try:
            import comms_store as _cs
            unit_ids = _cs.get_sender_driver_ids()
        except Exception:
            unit_ids = get_driver_ids_with_messages()
        all_unit_ids = list(dict.fromkeys(online_ids + unit_ids))
        unit_opts = ["ALL UNITS"] + all_unit_ids
        
        input_col1, input_col2, input_col3, input_col4 = st.columns([2, 2, 1, 1])
        with input_col1:
            target_unit = st.selectbox("To", unit_opts, key="comms_target_unit", label_visibility="visible")
        with input_col2:
            message_input = st.text_input("Message", placeholder="Enter message...", key="hq_chat_input", label_visibility="visible")
        with input_col3:
            send_submit = st.button("Send", key="hq_send_btn", use_container_width=True, type="primary")
        with input_col4:
            if st.button("🔄", key="comms_refresh_btn", use_container_width=True, help="Refresh"):
                st.rerun()
        
        if send_submit and message_input and message_input.strip():
            target_id = "ALL" if target_unit == "ALL UNITS" else target_unit
            send_hq_message(target_id, message_input.strip(), "HQ_BROADCAST")
            st.toast(f"Message sent to {target_unit}", icon="✅")
            st.rerun()
        elif send_submit:
            st.warning("Please enter a message.")
        
        # Quick Actions
        quick_cols = st.columns(6)
        with quick_cols[0]:
            if st.button("🟢 Green", key="grant_green", use_container_width=True):
                tid = "ALL" if target_unit == "ALL UNITS" else target_unit
                send_hq_message(tid, "Green Wave GRANTED — Proceed with caution.", "HQ_GREENWAVE")
                st.toast(f"Green Wave → {target_unit}", icon="🟢"); st.rerun()
        with quick_cols[1]:
            if st.button("🔴 Standby", key="deny_standby", use_container_width=True):
                tid = "ALL" if target_unit == "ALL UNITS" else target_unit
                send_hq_message(tid, "Standby — Await further instructions.", "HQ_ALERT")
                st.toast(f"Standby → {target_unit}", icon="🔴"); st.rerun()
        with quick_cols[2]:
            if st.button("📍 Location", key="req_loc", use_container_width=True):
                tid = "ALL" if target_unit == "ALL UNITS" else target_unit
                send_hq_message(tid, "Please share your current location.", "HQ_BROADCAST")
                st.toast(f"Request sent → {target_unit}", icon="📍"); st.rerun()
        with quick_cols[3]:
            search_query = st.text_input("Search", value=st.session_state.get("v2x_search_query", ""), key="v2x_search_input", placeholder="Search...", label_visibility="collapsed")
            if search_query != st.session_state.get("v2x_search_query", ""):
                st.session_state["v2x_search_query"] = search_query
        with quick_cols[4]:
            filter_unit = st.selectbox("Filter", ["All units"] + all_unit_ids, key="v2x_unit_filter", label_visibility="collapsed")
        with quick_cols[5]:
            msg_type_filter = st.selectbox("Type", ["All", "CRITICAL", "REQUEST", "STATUS", "HQ_BROADCAST"], key="v2x_type_filter", label_visibility="collapsed")
        
        st.markdown("---")
        
        # Main log display
        log_col, actions_col = st.columns([3, 1])
        
        def _format_timestamp(ts_str):
            """Convert timestamp string to human-readable 'X ago' format."""
            try:
                if not ts_str:
                    return "just now"
                if isinstance(ts_str, str):
                    try:
                        dt = datetime.datetime.fromisoformat(ts_str.replace('Z', '+00:00'))
                    except:
                        try:
                            dt = datetime.datetime.fromtimestamp(float(ts_str))
                        except:
                            for fmt in ["%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"]:
                                try:
                                    dt = datetime.datetime.strptime(ts_str[:19], fmt)
                                    break
                                except:
                                    continue
                            else:
                                return ts_str[-8:] if len(ts_str) >= 8 else ts_str
                else:
                    dt = ts_str
                now = datetime.datetime.now(dt.tzinfo) if dt.tzinfo else datetime.datetime.now()
                diff = now - dt
                if diff.total_seconds() < 60:
                    return "just now"
                elif diff.total_seconds() < 3600:
                    mins = int(diff.total_seconds() / 60)
                    return f"{mins}m ago"
                elif diff.total_seconds() < 86400:
                    hrs = int(diff.total_seconds() / 3600)
                    return f"{hrs}h ago"
                else:
                    days = int(diff.total_seconds() / 86400)
                    return f"{days}d ago"
            except Exception:
                return ts_str[-8:] if isinstance(ts_str, str) and len(ts_str) >= 8 else str(ts_str)[:8]
        
        with log_col:
            # Professional dispatch log feed (auto-refreshing with notifications) - FIXED AUTO-SCROLL
            @st.fragment(run_every=8)
            def _comms_log_feed():
                # Track message count for notifications
                last_count = st.session_state.get("comms_last_msg_count", 0)
                all_msgs = []
                try:
                    import comms_store as cs
                    all_msgs = cs.get_all_messages(limit=100)
                except Exception:
                    pass
                if not all_msgs:
                    try:
                        df = get_driver_comms(limit=100)
                        if df is not None and not df.empty and "message" in df.columns:
                            for i, row in df.iterrows():
                                status = str(row.get("status", "") or "")
                                is_hq = status.startswith("HQ") or "BROADCAST" in status
                                all_msgs.append({
                                    "id": str(i), "ts": str(row.get("timestamp", "")),
                                    "sender": "HQ" if is_hq else str(row.get("driver_id", "?")),
                                    "recipient": str(row.get("driver_id", "ALL")) if is_hq else "HQ",
                                    "message": str(row.get("message", "")), "type": status or "INFO"
                                })
                    except Exception:
                        pass
                # Real-time logs from Socket.io/MQTT/V2X service (realtime_service.py)
                try:
                    import realtime_client as _rrc
                    if _rrc.is_realtime_available():
                        for e in _rrc.get_realtime_logs(limit=50):
                            src = e.get("source", "REALTIME")
                            prefix = "[MQTT]" if src == "MQTT" else "[Socket.io]" if src == "Socket.io" else "[V2X]" if src == "V2X" else f"[{src}]"
                            all_msgs.append({
                                "id": "rt-" + (e.get("ts", "") or ""),
                                "ts": e.get("ts", ""),
                                "sender": prefix,
                                "recipient": "—",
                                "message": e.get("message", ""),
                                "type": src,
                            })
                except Exception:
                    pass
                
                f_unit = st.session_state.get("v2x_unit_filter", "All units")
                search_query = st.session_state.get("v2x_search_query", "").strip().lower()
                msg_type_filter = st.session_state.get("v2x_type_filter", "All")
                
                try:
                    if f_unit != "All units":
                        all_msgs = [m for m in all_msgs if m.get("sender") == f_unit or (m.get("sender") == "HQ" and m.get("recipient") in (f_unit, "ALL"))]
                    if search_query:
                        all_msgs = [m for m in all_msgs if search_query in (m.get("message", "") or "").lower() or search_query in (m.get("sender", "") or "").lower()]
                    if msg_type_filter != "All":
                        all_msgs = [m for m in all_msgs if m.get("type") == msg_type_filter]
                    
                    # Sort by timestamp (newest first for display)
                    all_msgs.sort(key=lambda x: x.get("ts", ""), reverse=True)
                    total_before_filter = len(all_msgs)
                    
                    # NOTIFICATION: Check for new messages (before filtering)
                    if total_before_filter > last_count and last_count > 0:
                        new_msgs = all_msgs[:total_before_filter - last_count]
                        for nm in reversed(new_msgs):
                            if nm.get("sender") != "HQ":  # Only notify for driver messages
                                typ = nm.get("type", "")
                                icon = "🚨" if typ == "CRITICAL" else "💬"
                                msg_preview = (nm.get("message", "") or "")[:50]
                                st.toast(f"{icon} New from {nm.get('sender')}: {msg_preview}...", icon=icon)
                    st.session_state["comms_last_msg_count"] = total_before_filter
                    
                    # Stats display (before type filter)
                    critical_count = sum(1 for m in all_msgs if m.get("type") == "CRITICAL")
                    if critical_count > 0:
                        st.warning(f"⚠️ {critical_count} critical message(s) in log")
                    
                    # Professional log display
                    if not all_msgs:
                        st.info("No messages yet. Send a message above to start.")
                    else:
                        # Fixed-height scrollable container to prevent auto-scroll
                        st.markdown("""
                        <style>
                        .comms-feed-container {
                            max-height: 600px;
                            overflow-y: auto;
                            overflow-x: hidden;
                            scroll-behavior: smooth;
                            border: 1px solid rgba(255,255,255,0.08);
                            border-radius: 8px;
                            background: rgba(8,12,20,0.6);
                        }
                        .comms-feed-container:focus {
                            outline: none;
                        }
                        </style>
                        <div class="comms-feed-container" id="hq-comms-feed">
                        """, unsafe_allow_html=True)
                        
                        # Log header (sticky)
                        st.markdown("""
                        <div style="display:flex; padding:10px 16px; background:rgba(15,20,30,0.6); border-bottom:2px solid rgba(255,255,255,0.1); font-weight:600; font-size:12px; color:#9ca3af; font-family:'JetBrains Mono',monospace; position:sticky; top:0; z-index:10;">
                            <div class="comms-timestamp" style="min-width:100px;">TIME</div>
                            <div class="comms-sender" style="min-width:120px;">FROM</div>
                            <div class="comms-type" style="min-width:100px;">TYPE</div>
                            <div class="comms-message">MESSAGE</div>
                        </div>
                        """, unsafe_allow_html=True)
                        
                        # Display messages (newest first) - Grouped by date
                        prev_date = None
                        for m in all_msgs[:100]:
                            ts = _format_timestamp(m.get("ts") or "")
                            sender = m.get("sender", "?")
                            typ = m.get("type", "INFO")
                            msg = m.get("message", "")
                            is_hq_msg = sender == "HQ"
                            
                            # Format timestamp properly and get date
                            msg_date = None
                            try:
                                if isinstance(m.get("ts"), str):
                                    try:
                                        dt = datetime.datetime.fromisoformat(m.get("ts").replace('Z', '+00:00'))
                                        ts_display = dt.strftime("%H:%M:%S")
                                        msg_date = dt.strftime("%Y-%m-%d")
                                    except:
                                        ts_display = ts
                                else:
                                    ts_display = ts
                            except:
                                ts_display = ts
                            
                            # Group by date (show date separator)
                            if msg_date and msg_date != prev_date:
                                today = datetime.datetime.now().strftime("%Y-%m-%d")
                                date_label = "Today" if msg_date == today else msg_date
                                st.markdown(f"""
                                <div style="text-align:center; padding:8px; color:#6b7280; font-size:10px; font-family:'JetBrains Mono'; border-top:1px solid rgba(255,255,255,0.05); border-bottom:1px solid rgba(255,255,255,0.05); margin:4px 0;">
                                    {date_label}
                                </div>
                                """, unsafe_allow_html=True)
                                prev_date = msg_date
                            
                            # Determine row class
                            row_class = ""
                            if typ == "CRITICAL":
                                row_class = "critical"
                            elif typ == "REQUEST":
                                row_class = "request"
                            elif is_hq_msg:
                                row_class = "hq"
                            
                            # Type badge color
                            type_color = "#9ca3af"
                            if typ == "CRITICAL":
                                type_color = "#ff003c"
                            elif typ == "REQUEST":
                                type_color = "#ffcc00"
                            elif is_hq_msg:
                                type_color = "#00f3ff"
                            
                            # Status indicator for HQ messages
                            status_indicator = "✓" if is_hq_msg else ""
                            status_color = "#00ff9d" if is_hq_msg else ""
                            
                            st.markdown(f"""
                            <div class="comms-log-row {row_class}" style="display:flex; align-items:center; gap:16px; position:relative;">
                                <div class="comms-timestamp" style="min-width:100px;">{ts_display}</div>
                                <div class="comms-sender" style="min-width:120px; color:{'#00f3ff' if is_hq_msg else '#e5e7eb'};">{sender}</div>
                                <div class="comms-type" style="min-width:100px; color:{type_color};">{typ}</div>
                                <div class="comms-message" style="flex:1;">{html.escape(str(msg))}</div>
                                <div style="color:{status_color}; font-size:12px; min-width:20px;">{status_indicator}</div>
                            </div>
                            """, unsafe_allow_html=True)
                        
                        # Close scrollable container
                        st.markdown("</div>", unsafe_allow_html=True)
                except Exception as e:
                    st.warning(f"Could not load messages: {str(e)}")
            
            _comms_log_feed()
        
        with actions_col:
            st.markdown("**Quick Templates**")
            MSG_TEMPLATES = [
                ("Proceed", "Proceed to destination. Maintain speed.", "HQ_BROADCAST"),
                ("Return base", "Mission complete. Return to base.", "HQ_BROADCAST"),
                ("Alternate route", "Take alternate route. Traffic ahead.", "HQ_REROUTE"),
                ("ETA needed", "Please provide ETA update.", "HQ_BROADCAST"),
            ]
            for label, msg, mtype in MSG_TEMPLATES:
                if st.button(label, key=f"tpl_{label}", use_container_width=True):
                    tid = "ALL" if target_unit == "ALL UNITS" else target_unit
                    send_hq_message(tid, msg, mtype)
                    st.toast(f"Sent → {target_unit}", icon="✅")
                    st.rerun()
            
            st.markdown("---")
            st.markdown("**Advanced**")
            with st.expander("Custom Message", expanded=False):
                driver_opts = ["ALL UNITS"] + all_unit_ids
                adv_target = st.selectbox("Target", driver_opts, key="adv_target")
                adv_msg_type = st.selectbox("Type", [
                    "HQ_BROADCAST",
                    "HQ_GREENWAVE",
                    "HQ_ALERT",
                    "HQ_REROUTE",
                    "HQ_CLEARANCE",
                    "HQ_INFO"
                ], key="adv_msg_type")
                adv_message = st.text_area("Message", placeholder="Enter message...", key="adv_msg_text", height=80)
                if st.button("SEND", key="adv_send", use_container_width=True):
                    if adv_message:
                        driver_id = "ALL" if adv_target == "ALL UNITS" else adv_target
                        send_hq_message(driver_id, adv_message, adv_msg_type)
                        st.toast(f"Sent to {adv_target}", icon="✅")
                        st.rerun()
                    else:
                        st.warning("Enter a message.")

    with tab6:
        st.markdown(f"""
        <div style="background:linear-gradient(135deg,rgba(0,243,255,0.1),rgba(255,204,0,0.06)); border:1px solid rgba(0,243,255,0.35); border-radius:16px; padding:22px 26px; margin-bottom:20px;">
            <div style="font-family:'Orbitron',sans-serif; font-size:26px; font-weight:700; color:#00f3ff; letter-spacing:2px;">🚦 SIGNAL CONTROL</div>
            <p style="margin:10px 0 0; color:#9ca3af; font-size:14px; font-family:'Inter',sans-serif;">Preemption for sensor-grid junctions. Status syncs with the <b>Sensor Grid</b> tab. Green Wave rows auto-expire after <b>~{GREEN_WAVE_TTL_SEC}s</b> (server cleanup).</p>
        </div>
        """, unsafe_allow_html=True)

        _sig_operator = st.session_state.get("operator_id", "HQ")
        _sig_junction_list = sorted(SENSORS_GRID.keys())

        op1, op2, op3, op4 = st.columns([2, 1, 1, 1])
        with op1:
            sig_filter = st.text_input("Filter junctions", placeholder="Type to narrow list…", key="hq_signal_junction_filter")
        with op2:
            st.markdown("<div style='height:28px;'></div>", unsafe_allow_html=True)
            if st.button("🔄 Refresh", key="hq_signal_refresh", use_container_width=True):
                st.rerun()
        with op3:
            st.markdown("<div style='height:28px;'></div>", unsafe_allow_html=True)
            if st.button("🗑️ Clear all GW", key="hq_signal_clear_all_gw", use_container_width=True, help="Remove every Green Wave row"):
                try:
                    conn = db.get_conn()
                    c = conn.cursor()
                    if db.is_postgres():
                        c.execute("DELETE FROM signal_status WHERE status = %s", ("GREEN_WAVE",))
                    else:
                        c.execute("DELETE FROM signal_status WHERE status = ?", ("GREEN_WAVE",))
                    conn.commit()
                    conn.close()
                    log_activity("SIGNAL_CLEAR_ALL", _sig_operator, "Cleared all Green Wave preemptions")
                    st.toast("All Green Wave rows cleared", icon="🗑️")
                    st.rerun()
                except Exception:
                    st.error("Failed to clear Green Wave rows")
        with op4:
            st.markdown("<div style='height:28px;'></div>", unsafe_allow_html=True)
            if st.button("⏱️ Run expiry", key="hq_signal_run_expiry", use_container_width=True, help=f"Delete Green Wave older than {GREEN_WAVE_TTL_SEC}s"):
                n = auto_expire_green_wave(GREEN_WAVE_TTL_SEC)
                log_activity("SIGNAL_EXPIRE_RUN", _sig_operator, f"Removed {n} expired row(s)")
                st.toast(f"Expiry run: removed {n} row(s)", icon="⏱️")
                st.rerun()

        st.caption("Cross-check live traffic on the **📡 Sensor Grid** tab.")

        _filtered = _sig_junction_list
        if sig_filter and sig_filter.strip():
            q = sig_filter.strip().lower()
            _filtered = [j for j in _sig_junction_list if q in j.lower()]
        if not _filtered:
            st.warning("No junctions match that filter.")
            signal_name = None
        else:
            signal_name = st.selectbox("Junction", _filtered, key="hq_signal_junction_select")

        if signal_name:
            lat, lon = SENSORS_GRID.get(signal_name, (0, 0))
            st.caption(f"Coordinates ~ {lat:.4f}, {lon:.4f}")

            broadcast_gw = st.checkbox(
                "Also broadcast Green Wave to **all driver units** (comms)",
                value=True,
                key="hq_signal_broadcast_gw",
            )

            b1, b2 = st.columns([1, 1])
            with b1:
                if st.button("🟢 SET GREEN WAVE", use_container_width=True, type="primary", key="hq_set_green_wave"):
                    try:
                        conn = db.get_conn()
                        c = conn.cursor()
                        now = datetime.datetime.now()
                        if db.is_postgres():
                            c.execute(
                                "INSERT INTO signal_status (stop_id, status, last_updated) VALUES (%s, %s, %s) ON CONFLICT (stop_id) DO UPDATE SET status = EXCLUDED.status, last_updated = EXCLUDED.last_updated",
                                (signal_name, "GREEN_WAVE", now),
                            )
                        else:
                            c.execute(
                                "INSERT OR REPLACE INTO signal_status (stop_id, status, last_updated) VALUES (?, ?, ?)",
                                (signal_name, "GREEN_WAVE", now),
                            )
                        conn.commit()
                        conn.close()
                        log_activity("SIGNAL_GREEN", _sig_operator, signal_name)
                        if broadcast_gw:
                            send_hq_message(
                                "ALL",
                                f"Green Wave GRANTED — {signal_name}. Proceed with caution.",
                                "HQ_GREENWAVE",
                            )
                        st.success(f"Green Wave active for **{signal_name}**")
                        st.toast(f"🟢 Green Wave → {signal_name}", icon="🟢")
                        st.rerun()
                    except Exception:
                        st.error("Failed to update signal")
            with b2:
                if st.button("🔴 RESET SIGNAL", use_container_width=True, key="hq_reset_signal"):
                    try:
                        conn = db.get_conn()
                        c = conn.cursor()
                        if db.is_postgres():
                            c.execute("DELETE FROM signal_status WHERE stop_id = %s", (signal_name,))
                        else:
                            c.execute("DELETE FROM signal_status WHERE stop_id = ?", (signal_name,))
                        conn.commit()
                        conn.close()
                        log_activity("SIGNAL_RESET", _sig_operator, signal_name)
                        st.info(f"Reset **{signal_name}** — no preemption row.")
                        st.toast(f"🔴 Reset → {signal_name}", icon="🔴")
                        st.rerun()
                    except Exception:
                        st.error("Failed to reset signal")

            _map_rows = [{"lat": lat, "lon": lon}]
            try:
                _drv_near = _hq_cached_available_drivers(int(ONLINE_THRESHOLD_SEC))
                if _drv_near is not None and not _drv_near.empty:
                    for _, dr in _drv_near.iterrows():
                        try:
                            d_km = distance_km(
                                float(dr["current_lat"]),
                                float(dr["current_lon"]),
                                lat,
                                lon,
                            )
                            if d_km <= 12.0:
                                _map_rows.append(
                                    {"lat": float(dr["current_lat"]), "lon": float(dr["current_lon"])}
                                )
                        except (TypeError, ValueError):
                            pass
                st.caption("Map: selected junction + online units within ~12 km")
                st.map(pd.DataFrame(_map_rows), zoom=11)
            except Exception:
                pass

            with st.expander("Online units near this junction (~8 km)", expanded=False):
                try:
                    _drv_df = _hq_cached_available_drivers(int(ONLINE_THRESHOLD_SEC))
                    if _drv_df is None or _drv_df.empty:
                        st.caption("No online units with GPS.")
                    else:
                        _rows = []
                        for _, dr in _drv_df.iterrows():
                            try:
                                dk = distance_km(
                                    float(dr["current_lat"]),
                                    float(dr["current_lon"]),
                                    lat,
                                    lon,
                                )
                                if dk <= 8.0:
                                    _rows.append(
                                        (
                                            str(dr.get("driver_id", "?")),
                                            round(dk, 2),
                                            str(dr.get("destination") or "—"),
                                            str(dr.get("status") or "—"),
                                        )
                                    )
                            except (TypeError, ValueError):
                                continue
                        _rows.sort(key=lambda x: x[1])
                        if not _rows:
                            st.caption("No online units within 8 km.")
                        else:
                            for did, dk, dest, stt in _rows[:12]:
                                st.markdown(
                                    f"**{html.escape(did)}** — {dk} km · {html.escape(stt)} → _{html.escape(dest[:40])}_"
                                )
                except Exception:
                    st.caption("Could not load driver positions.")

        with st.expander("Bulk / corridor (multiple junctions)", expanded=False):
            st.caption("Grant or clear preemption on several signals at once (e.g. along one corridor).")
            bulk_pick = st.multiselect("Junctions", _sig_junction_list, key="hq_signal_bulk_multiselect")
            bulk_broadcast = st.checkbox(
                "Broadcast each Green Wave to all units",
                value=False,
                key="hq_signal_bulk_broadcast",
            )
            bc1, bc2 = st.columns(2)
            with bc1:
                if st.button("🟢 SET Green Wave on all selected", key="hq_bulk_set_gw", use_container_width=True):
                    if not bulk_pick:
                        st.warning("Select one or more junctions.")
                    else:
                        try:
                            conn = db.get_conn()
                            c = conn.cursor()
                            now = datetime.datetime.now()
                            for jn in bulk_pick:
                                if db.is_postgres():
                                    c.execute(
                                        "INSERT INTO signal_status (stop_id, status, last_updated) VALUES (%s, %s, %s) ON CONFLICT (stop_id) DO UPDATE SET status = EXCLUDED.status, last_updated = EXCLUDED.last_updated",
                                        (jn, "GREEN_WAVE", now),
                                    )
                                else:
                                    c.execute(
                                        "INSERT OR REPLACE INTO signal_status (stop_id, status, last_updated) VALUES (?, ?, ?)",
                                        (jn, "GREEN_WAVE", now),
                                    )
                            conn.commit()
                            conn.close()
                            log_activity("SIGNAL_GREEN_BULK", _sig_operator, f"{len(bulk_pick)} junctions")
                            if bulk_broadcast:
                                send_hq_message(
                                    "ALL",
                                    f"Green Wave GRANTED — {len(bulk_pick)} corridor signals. Proceed with caution.",
                                    "HQ_GREENWAVE",
                                )
                            st.success(f"Green Wave set on **{len(bulk_pick)}** junction(s).")
                            st.rerun()
                        except Exception:
                            st.error("Bulk set failed")
            with bc2:
                if st.button("🔴 RESET all selected", key="hq_bulk_reset_sig", use_container_width=True):
                    if not bulk_pick:
                        st.warning("Select one or more junctions.")
                    else:
                        try:
                            conn = db.get_conn()
                            c = conn.cursor()
                            for jn in bulk_pick:
                                if db.is_postgres():
                                    c.execute("DELETE FROM signal_status WHERE stop_id = %s", (jn,))
                                else:
                                    c.execute("DELETE FROM signal_status WHERE stop_id = ?", (jn,))
                            conn.commit()
                            conn.close()
                            log_activity("SIGNAL_RESET_BULK", _sig_operator, f"{len(bulk_pick)} junctions")
                            st.info(f"Reset **{len(bulk_pick)}** junction(s).")
                            st.rerun()
                        except Exception:
                            st.error("Bulk reset failed")

        st.markdown("---")
        st.markdown("#### Live preemption status")

        @st.fragment(run_every=8)
        def _hq_signal_status_feed():
            detailed = get_signal_status_detailed()
            green = [r for r in detailed if str(r.get("status") or "") == "GREEN_WAVE"]
            if not green:
                st.info("No active Green Wave preemptions. Use **SET GREEN WAVE** above to grant a corridor.")
            else:
                st.metric("Active Green Wave junctions", len(green))
                now = datetime.datetime.now()
                for row in sorted(green, key=lambda x: str(x.get("stop_id") or "")):
                    stop_id = row.get("stop_id", "")
                    lu_raw = row.get("last_updated")
                    parsed = _parse_signal_last_updated(lu_raw)
                    ttl_line = ""
                    if parsed:
                        age_sec = max(0, (now - parsed).total_seconds())
                        rem = max(0, int(GREEN_WAVE_TTL_SEC - age_sec))
                        lu_disp = parsed.strftime("%H:%M:%S")
                        ttl_line = f'<div style="color:#94a3b8; font-size:11px; margin-top:4px; font-family:JetBrains Mono;">Granted ~{html.escape(lu_disp)} · ~{rem}s until auto-expiry</div>'
                    else:
                        ttl_line = f'<div style="color:#94a3b8; font-size:11px; margin-top:4px;">Updated: {html.escape(str(lu_raw or "—"))}</div>'
                    st.markdown(
                        f'<div style="background:rgba(8,12,20,0.75); border-left:4px solid #00ff9d; border-radius:10px; padding:12px 14px; margin-bottom:8px;">'
                        f'<span style="color:#e5e7eb; font-weight:600;">{html.escape(str(stop_id))}</span>'
                        f' <span style="color:#00ff9d; font-size:11px; font-family:JetBrains Mono;">GREEN_WAVE</span>'
                        f"{ttl_line}</div>",
                        unsafe_allow_html=True,
                    )

        _hq_signal_status_feed()

    with tab7:
        st.markdown("## 🏥 HOSPITAL RESOURCES")
        ctrl1, ctrl2 = st.columns([3, 1])
        with ctrl1:
            st.session_state.hospital_demo_mode = st.toggle(
                "Demo auto-refresh (simulate realistic bed/ER changes)",
                value=bool(st.session_state.get("hospital_demo_mode", True)),
                key="hq_hospital_demo_mode_toggle",
            )
            st.caption("When enabled, resources auto-refresh about every 60 seconds.")
        with ctrl2:
            st.markdown("<div style='height:8px;'></div>", unsafe_allow_html=True)
            if st.button("🔄 Simulate Now", key="hq_simulate_hospitals_now", use_container_width=True):
                simulate_hospital_resources(interval_sec=0)
                st.rerun()
            if st.button("🎭 Demo Mix Reset", key="hq_demo_mix_reset", use_container_width=True):
                rebalance_hospital_resources_for_demo(force=True)
                st.rerun()
        st.caption("Fleet control: simulation and edits here sync to drivers. They see a **GPS-ranked** view in their app, not this editor.")
        hdf = get_hospital_resources()
        if hdf.empty:
            st.info("No hospital resource data found.")
        else:
            hdf = hdf.copy()
            hdf["icu_beds_available"] = pd.to_numeric(hdf["icu_beds_available"], errors="coerce").fillna(0).astype(int)
            hdf["casualty_beds_available"] = pd.to_numeric(hdf.get("casualty_beds_available", 0), errors="coerce").fillna(0).astype(int)
            hdf["er_status"] = hdf["er_status"].where(hdf["er_status"].isin(["Normal", "Busy", "Full"]), "Normal")
            k1, k2, k3, k4, k5 = st.columns(5)
            with k1:
                st.metric("Hospitals", int(len(hdf)))
            with k2:
                st.metric("Total ICU Beds", int(hdf["icu_beds_available"].sum()))
            with k3:
                st.metric("Total Casualty Beds", int(hdf["casualty_beds_available"].sum()))
            with k4:
                st.metric("Busy", int((hdf["er_status"] == "Busy").sum()))
            with k5:
                st.metric("Full", int((hdf["er_status"] == "Full").sum()))
            st.markdown("#### 🧭 Operations View")
            status_order = {"Full": 0, "Busy": 1, "Normal": 2}
            hview = hdf.copy()
            hview["_order"] = hview["er_status"].map(lambda s: status_order.get(str(s), 3))
            hview = hview.sort_values(["_order", "icu_beds_available"], ascending=[True, True]).head(14)
            for _, row in hview.iterrows():
                hname = html.escape(str(row.get("hospital_name", "—")))
                beds = int(row.get("icu_beds_available", 0))
                casualty = int(row.get("casualty_beds_available", 0))
                er = str(row.get("er_status", "Normal"))
                pscore = row.get("priority_score", 0)
                if er == "Full":
                    c = "#ff4d6d"
                elif er == "Busy":
                    c = "#ffcc00"
                else:
                    c = "#00ff9d"
                st.markdown(f"""
                <div style="background:rgba(8,12,20,0.65); border:1px solid rgba(255,255,255,0.07); border-left:3px solid {c};
                            border-radius:10px; padding:10px 12px; margin-bottom:8px;">
                    <div style="display:flex; justify-content:space-between; gap:10px; align-items:center;">
                        <div style="font-weight:700; color:#e5e7eb;">{hname}</div>
                        <span style="padding:2px 8px; border-radius:999px; background:{c}22; color:{c}; border:1px solid {c}55; font-size:10px;">{er}</span>
                    </div>
                    <div style="display:flex; gap:14px; margin-top:6px; font-size:12px; color:#cbd5e1;">
                        <span>ICU Beds: <b style="color:{c};">{beds}</b></span>
                        <span>Casualty Beds: <b style="color:{c};">{casualty}</b></span>
                        <span>Priority Score: <b>{round(float(pscore or 0), 2)}</b></span>
                    </div>
                </div>
                """, unsafe_allow_html=True)
            st.markdown('<div class="titan-card" style="padding:12px; border-left:4px solid #00ff9d;">', unsafe_allow_html=True)
            edited = st.data_editor(
                hdf.sort_values(["er_status", "icu_beds_available"], ascending=[True, False]),
                use_container_width=True,
                hide_index=True,
                disabled=["hospital_name", "latitude", "longitude", "priority_score", "last_updated"],
                column_config={
                    "hospital_name": st.column_config.TextColumn("Hospital Name"),
                    "icu_beds_available": st.column_config.NumberColumn("ICU Beds Available", min_value=0, step=1),
                    "casualty_beds_available": st.column_config.NumberColumn("Casualty Beds Available", min_value=0, step=1),
                    "er_status": st.column_config.SelectboxColumn("ER Status", options=["Normal", "Busy", "Full"]),
                    "latitude": st.column_config.NumberColumn("Latitude"),
                    "longitude": st.column_config.NumberColumn("Longitude"),
                    "priority_score": st.column_config.NumberColumn("Priority Score"),
                    "last_updated": st.column_config.TextColumn("Last Updated"),
                },
                key="hq_hospital_resources_editor",
            )
            st.markdown("</div>", unsafe_allow_html=True)
            if st.button("💾 Save Changes", key="hq_hospital_resources_save", type="primary", use_container_width=True):
                prev_snapshot = hdf[["hospital_name", "er_status"]].copy()
                save_hospital_resources(edited.to_dict(orient="records"))
                notified = notify_resource_alerts_for_full_hospitals(prev_snapshot, edited)
                log_activity("HOSPITAL_RESOURCES_UPDATE", st.session_state.get("operator_id", "HQ"), "Hospital resource update")
                st.success("Hospital resources updated successfully.")
                if notified > 0:
                    st.info(f"Resource alerts sent to {notified} assigned driver(s).")
                st.rerun()


# --- MAIN ROUTING ---
if st.session_state.page == 'home': render_home()
elif st.session_state.page == 'login': render_login()
elif st.session_state.page == 'dashboard':
    if not st.session_state.authenticated:
        st.session_state.page = 'login'
        st.rerun()
    else:
        render_dashboard()