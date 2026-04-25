"""
Shared utilities for TITAN App and Driver app: routing, auth, geo, CO2, mission expiry, ETA parsing.
"""
import os
import re
import math
import hashlib
import json
import requests

# ---------------------------------------------------------------------------
# Config & constants
# ---------------------------------------------------------------------------
TOMTOM_API_KEY = os.environ.get("TOMTOM_API_KEY", "")
# Mapbox: Directions (driving-traffic), Geocoding (hospitals), Isochrone. https://account.mapbox.com
# Set MAPBOX_ACCESS_TOKEN in env, or set MAPBOX_API_KEY to your token (e.g. replace [PASTE YOUR TOKEN HERE] in env).
MAPBOX_ACCESS_TOKEN = os.environ.get("MAPBOX_ACCESS_TOKEN", "") or os.environ.get("MAPBOX_API_KEY", "[PASTE YOUR TOKEN HERE]")
def _mapbox_configured():
    t = (MAPBOX_ACCESS_TOKEN or "").strip()
    return bool(t) and t != "[PASTE YOUR TOKEN HERE]"
# Default Mapbox style: satellite with street labels (satellite-streets-v12). Alternatives: navigation-night-v1, streets-v12.
DEFAULT_MAPBOX_STYLE = "mapbox://styles/mapbox/satellite-streets-v12"
# HERE API key: Routing (emergency), Isoline, Vector Tiles. https://developer.here.com
HERE_API_KEY = os.environ.get("HERE_API_KEY", "") or os.environ.get("HERE_ACCESS_KEY_ID", "")
# Google Geocoding API key for accurate lat/lon (optional). Set for precise hospital/address locations.
# Get one: https://console.cloud.google.com/apis/credentials (enable Geocoding API). Free tier: 40k/mo.
GOOGLE_GEOCODING_API_KEY = os.environ.get("GOOGLE_GEOCODING_API_KEY", "") or os.environ.get("GOOGLE_MAPS_API_KEY", "")
ONLINE_THRESHOLD_SEC = 60
MISSION_EXPIRY_SEC = 1800

PRIORITY_ORDER = ["CRITICAL", "HIGH", "MEDIUM", "STANDARD"]
SLA_BY_PRIORITY = {
    "CRITICAL": 300,
    "HIGH": 600,
    "MEDIUM": 900,
    "STANDARD": 1200,
}

# Kochi/Ernakulam hospitals: official names and [lat, lon] fallback. Use data.geojson or Google Geocoding for accurate coords.
_HOSPITALS_BASE = {
    "Aster Medcity (Cheranelloor)": [10.0441, 76.2779],
    "Amrita Institute of Medical Sciences (Edappally)": [10.0326, 76.2925],
    "Rajagiri Hospital (Aluva)": [10.0879, 76.3883],
    "Medical Trust Hospital (MG Road, Ernakulam)": [10.0085, 76.2842],
    "Lisie Hospital (Kaloor)": [9.9884, 76.2880],
    "General Hospital Ernakulam (Hospital Road)": [9.9965, 76.2795],
    "VPS Lakeshore Hospital (Nettoor)": [9.9191, 76.3191],
    "Renai Medicity (Palarivattom)": [10.0100, 76.3126],
    "Sunrise Hospital (Kakkanad)": [10.0252, 76.3389],
    "Apollo Adlux Hospital (Karukutty)": [10.2397, 76.3725],
    "Lourdes Hospital (Pachalam)": [10.0067, 76.2774],
    "PVS Memorial Hospital (Kaloor)": [9.9700, 76.2990],
    "Specialists' Hospital (Ernakulam North)": [9.9905, 76.2860],
    "EMC - Ernakulam Medical Centre (Palarivattom)": [10.0060, 76.3030],
    "Kinder Hospital (Kalamassery)": [10.0632, 76.3187],
    "Gautham Hospital (Panayapilly)": [9.9469, 76.2560],
    "Sree Sudheendra Medical Mission (Chittoor Road)": [9.9849, 76.2833],
    "Sree Sudheendra (Kacheripady)": [9.9849, 76.2833],
    "Vijaya Institute of Medical Sciences (Kadavanthra)": [9.9701, 76.2991],
    "Cimar Cochin Hospital (Cheranelloor)": [10.0515, 76.2967],
    "Lakshmi Hospital (Panayapilly)": [9.9479, 76.2559],
    "Welcare Hospital (Vyttila)": [9.9675, 76.3095],
    "City Hospital (MG Road, Shenoys)": [9.9812, 76.2835],
    "Silverline Hospital (Kadavanthra)": [9.9654, 76.3004],
    "Kusumagiri Mental Healthcare Centre (Kakkanad)": [10.0180, 76.3400],
    "MAJ Hospital (Edappally)": [10.0213, 76.3080],
    "Carmel Hospital (Aluva)": [10.0906, 76.3621],
    "Najath Hospital (Aluva)": [10.1110, 76.3516],
    "Don Bosco Hospital (North Paravur)": [10.1280, 76.2380],
    "Mattancherry Government Hospital": [9.9480, 76.2520],
    "Fort Kochi Taluk Hospital": [9.9645, 76.2415],
    "Samaritan Hospital (Aluva)": [10.0875, 76.3885],
    "Cimar Mom's Hospital (Cheranelloor)": [10.0513, 76.2963],
    "Al Shifa Hospital (Kacheripady)": [9.9787, 76.2867],
    "PNVM Hospital and Research Centre (Kacherippady)": [9.9860, 76.2814],
}
# Backward compatibility: old mission names (from DB) still resolve to coords. Same [lat, lon] as new name.
_HOSPITALS_BASE_ALIASES = {
    "Aster Medcity (Cheranallur)": [10.0441, 76.2779],
    "Amrita AIMS (Edappally)": [10.0326, 76.2925],
    "General Hospital (Ernakulam)": [9.9965, 76.2795],
    "VPS Lakeshore (Nettoor)": [9.9191, 76.3191],
    "Apollo Adlux (Angamaly)": [10.2397, 76.3725],
    "PVS Memorial (Kaloor)": [9.9700, 76.2990],
    "Specialist Hospital (North)": [9.9905, 76.2860],
    "EMC (Palarivattom)": [10.0060, 76.3030],
    "Kinder Hospital (Pathadipalam)": [10.0632, 76.3187],
    "Gautham Hospital (Panayappilly)": [9.9469, 76.2560],
    "Sudheendra Medical Mission": [9.9849, 76.2833],
    "Vijaya Hospital": [9.9701, 76.2991],
    "Cochin Hospital": [10.0515, 76.2967],
    "Kusumagiri Mental Health": [10.0180, 76.3400],
    "Don Bosco Hospital": [10.1280, 76.2380],
    "Mattancherry Hospital": [9.9480, 76.2520],
    "Mom Hospital": [10.0513, 76.2963],
}

# Load real coordinates from cache (geocoded via Nominatim, free). ER-Gate base always takes precedence for locations.
_HOSPITAL_CACHE = {}
_HOSPITAL_CACHE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hospital_coords_cache.json")

# 7-decimal OSM/verified hospital coordinates from data.geojson (Kochi). Takes precedence over base when loaded.
_DATA_GEOJSON_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data.geojson")
_HOSPITALS_GEOJSON = {}  # app_key -> [lat, lon]; filled by _load_hospitals_from_geojson()

# Map GeoJSON feature "name" -> app _HOSPITALS_BASE key (for dropdowns and routing).
_GEOJSON_NAME_TO_APP_KEY = {
    "Aster Medcity": "Aster Medcity (Cheranelloor)",
    "Amrita Institute of Medical Sciences": "Amrita Institute of Medical Sciences (Edappally)",
    "Rajagiri Hospital": "Rajagiri Hospital (Aluva)",
    "Medical Trust Hospital": "Medical Trust Hospital (MG Road, Ernakulam)",
    "Lisie Hospital": "Lisie Hospital (Kaloor)",
    "General Hospital Ernakulam": "General Hospital Ernakulam (Hospital Road)",
    "VPS Lakeshore Hospital": "VPS Lakeshore Hospital (Nettoor)",
    "Renai Medicity": "Renai Medicity (Palarivattom)",
    "Sunrise Hospital": "Sunrise Hospital (Kakkanad)",
    "Apollo Adlux Hospital": "Apollo Adlux Hospital (Karukutty)",
    "Lourdes Hospital": "Lourdes Hospital (Pachalam)",
    "PVS Memorial Hospital": "PVS Memorial Hospital (Kaloor)",
    "Specialists' Hospital": "Specialists' Hospital (Ernakulam North)",
    "EMC (Ernakulam Medical Centre)": "EMC - Ernakulam Medical Centre (Palarivattom)",
    "Kinder Hospital": "Kinder Hospital (Kalamassery)",
    "Gautham Hospital": "Gautham Hospital (Panayapilly)",
    "Sree Sudheendra Medical Mission Hospital": "Sree Sudheendra Medical Mission (Chittoor Road)",
    "Vijaya Institute of Medical Sciences": "Vijaya Institute of Medical Sciences (Kadavanthra)",
    "Cimar Cochin Hospital": "Cimar Cochin Hospital (Cheranelloor)",
    "Lakshmi Hospital": "Lakshmi Hospital (Panayapilly)",
    "Welcare Hospital": "Welcare Hospital (Vyttila)",
    "City Hospital": "City Hospital (MG Road, Shenoys)",
    "Silverline Hospital": "Silverline Hospital (Kadavanthra)",
    "Kusumagiri Mental Healthcare Centre": "Kusumagiri Mental Healthcare Centre (Kakkanad)",
    "MAJ Hospital": "MAJ Hospital (Edappally)",
    "Carmel Hospital": "Carmel Hospital (Aluva)",
    "Najath Hospital": "Najath Hospital (Aluva)",
    "Don Bosco Hospital": "Don Bosco Hospital (North Paravur)",
    "Mattancherry (Hospital / Area)": "Mattancherry Government Hospital",
    "Samaritan Hospital": "Samaritan Hospital (Aluva)",
    "Cimar Mom's Hospital": "Cimar Mom's Hospital (Cheranelloor)",
}
# Sree Sudheendra in app has two keys; GeoJSON has one. Map to both so either key gets correct coords.
_GEOJSON_NAME_TO_APP_KEYS_EXTRA = {
    "Sree Sudheendra Medical Mission Hospital": ["Sree Sudheendra (Kacheripady)"],
}


def _ensure_lat_lon(coords):
    """Ensure coords are [lat, lon]. Kochi: lat ~9–10.5, lon ~76–76.5. If swapped, fix."""
    if not coords or len(coords) < 2:
        return coords
    a, b = float(coords[0]), float(coords[1])
    if 70 <= a <= 95 and 8 <= b <= 15:
        return [b, a]
    return [a, b]


def _load_hospitals_from_geojson():
    """Load 7-decimal OSM/verified hospital coordinates from data.geojson. Fills _HOSPITALS_GEOJSON (app_key -> [lat, lon])."""
    global _HOSPITALS_GEOJSON
    _HOSPITALS_GEOJSON = {}
    if not os.path.exists(_DATA_GEOJSON_FILE):
        return
    try:
        with open(_DATA_GEOJSON_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        features = data.get("features") or []
        for feat in features:
            if feat.get("geometry", {}).get("type") != "Point":
                continue
            props = feat.get("properties") or {}
            name = (props.get("name") or "").strip()
            if not name:
                continue
            coords = feat["geometry"].get("coordinates")
            if not coords or len(coords) < 2:
                continue
            lon, lat = float(coords[0]), float(coords[1])
            lat_lon = [lat, lon]
            app_key = _GEOJSON_NAME_TO_APP_KEY.get(name)
            if app_key:
                _HOSPITALS_GEOJSON[app_key] = lat_lon
            for geo_name, extra_keys in _GEOJSON_NAME_TO_APP_KEYS_EXTRA.items():
                if name == geo_name:
                    for k in extra_keys:
                        _HOSPITALS_GEOJSON[k] = lat_lon
                    break
    except Exception:
        pass


if os.path.exists(_HOSPITAL_CACHE_FILE):
    try:
        with open(_HOSPITAL_CACHE_FILE, "r", encoding="utf-8") as f:
            _loaded = json.load(f)
        if isinstance(_loaded, dict):
            _HOSPITAL_CACHE = {k: _ensure_lat_lon(v) for k, v in _loaded.items() if isinstance(v, (list, tuple)) and len(v) >= 2}
    except Exception:
        pass


def _hospital_coords(name):
    """Return [lat, lon] for hospital. GeoJSON first, then base, then aliases (old mission names), then cache."""
    if not name:
        return None
    if name in _HOSPITALS_GEOJSON:
        return list(_HOSPITALS_GEOJSON[name])
    if name in _HOSPITALS_BASE:
        return list(_HOSPITALS_BASE[name])
    if name in _HOSPITALS_BASE_ALIASES:
        return list(_HOSPITALS_BASE_ALIASES[name])
    if name in _HOSPITAL_CACHE and isinstance(_HOSPITAL_CACHE[name], (list, tuple)) and len(_HOSPITAL_CACHE[name]) >= 2:
        return _ensure_lat_lon(_HOSPITAL_CACHE[name])
    return None

def get_hospital_coords(name):
    """Public: [lat, lon] for hospital. Uses cached real coords or base. Real-time when cache is filled."""
    return _hospital_coords(name)

def refresh_hospital_coords_geocode(save=True):
    """Geocode all hospital names. Uses Google Geocoding if GOOGLE_GEOCODING_API_KEY set (accurate), else Nominatim. Saves to cache."""
    import time
    global _HOSPITAL_CACHE, HOSPITALS
    out = dict(_HOSPITAL_CACHE)
    # Throttle: Google allows higher rate; Nominatim 1 req/sec
    delay = 0.15 if GOOGLE_GEOCODING_API_KEY else 1.1
    for name in _HOSPITALS_BASE:
        if name in out:
            continue
        query = f"{name}, Kochi, Kerala, India"
        coords = geocode_address(query)
        if coords and len(coords) >= 2:
            out[name] = [round(float(coords[0]), 6), round(float(coords[1]), 6)]
        else:
            out[name] = list(_HOSPITALS_BASE[name])
        time.sleep(delay)
    if save and out:
        try:
            with open(_HOSPITAL_CACHE_FILE, "w", encoding="utf-8") as f:
                json.dump(out, f, indent=0, ensure_ascii=False)
        except Exception:
            pass
    _HOSPITAL_CACHE.update(out)
    # Prefer GeoJSON (7-decimal OSM), then Google Geocoding cache, then base — so "Load real hospital locations" improves coords
    for _n in _HOSPITALS_BASE:
        if _n in _HOSPITALS_GEOJSON:
            HOSPITALS[_n] = list(_HOSPITALS_GEOJSON[_n])
        elif _n in _HOSPITAL_CACHE and isinstance(_HOSPITAL_CACHE[_n], (list, tuple)) and len(_HOSPITAL_CACHE[_n]) >= 2:
            HOSPITALS[_n] = _ensure_lat_lon(list(_HOSPITAL_CACHE[_n]))
        else:
            HOSPITALS[_n] = list(_HOSPITALS_BASE[_n])
    return out

# Single dict used by app. ER-Gate coordinates (always [lat, lon]) for pathing and map.
HOSPITALS = {}
for _n in _HOSPITALS_BASE:
    HOSPITALS[_n] = _ensure_lat_lon(list(_HOSPITALS_BASE[_n]))

# Override with 7-decimal OSM coordinates from data.geojson when available
_load_hospitals_from_geojson()
for _k, _v in _HOSPITALS_GEOJSON.items():
    HOSPITALS[_k] = list(_v)
    _HOSPITAL_CACHE[_k] = list(_v)
# Backward compatibility: old mission names (e.g. from DB) still resolve to coords
for _alias, _coord in _HOSPITALS_BASE_ALIASES.items():
    if _alias not in HOSPITALS:
        HOSPITALS[_alias] = list(_coord)

# Canonical hospital list for dropdowns (no duplicate old names)
HOSPITAL_NAMES_CANONICAL = sorted(_HOSPITALS_BASE.keys())

# HERE Browse cache for Kochi hospitals (category 700-7200-0000). Populates HOSPITALS with access (road) coords.
_HERE_HOSPITALS_CACHE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "here_hospitals_kochi.json")

# Single default [lat, lon] for driver app: central Kochi (General Hospital area). Use for initial GPS and fallbacks.
DEFAULT_MAP_CENTER = [9.9734, 76.2818]
# Kochi sector default map view: [lat, lon], zoom 12 for Traffic Intelligence dashboard.
KOCHI_MAP_CENTER = [10.0000, 76.3115]
KOCHI_DEFAULT_ZOOM = 12

# V2X: trigger Green when ambulance within this distance (m) of a traffic light marker.
V2X_GREEN_RADIUS_M = 150

# Traffic sensor/lane status colors (consistent across dashboard and driver app).
# Semantics: Green Wave = preemption active, Clear = flowing, Heavy = slow, Jammed = stopped.
SENSOR_STATUS_COLORS = {
    "GREEN_WAVE": "#22C55E",   # Green — preemption granted
    "CLEAR": "#3B82F6",        # Blue — traffic flowing
    "HEAVY": "#F59E0B",        # Amber — slow / caution
    "JAMMED": "#EF4444",       # Red — stopped / congested
}
SENSOR_STATUS_LABELS = {
    "GREEN_WAVE": "Green Wave",
    "CLEAR": "Clear",
    "HEAVY": "Heavy",
    "JAMMED": "Jammed",
}

# Intersections/signals for geofence (next_intersection_along_route). Keys = display name, value = (lat, lon).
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
    "Bolgatty Junc": (9.9800, 76.2700), "Goshree Bridge": (9.9900, 76.2600),
}


def apply_v2x_green_near_ambulance(sensors_list, amb_lat, amb_lon, radius_m=None):
    """
    When ambulance (amb_lat, amb_lon) is within radius_m of a traffic light marker, set that sensor's Status to GREEN_WAVE.
    Mutates sensors_list in place. radius_m defaults to V2X_GREEN_RADIUS_M (150).
    """
    if radius_m is None:
        radius_m = V2X_GREEN_RADIUS_M
    if amb_lat is None or amb_lon is None or not sensors_list:
        return
    radius_km = radius_m / 1000.0
    for s in sensors_list:
        try:
            lat = s.get("Lat")
            lon = s.get("Lon")
            if lat is None or lon is None:
                continue
            if _haversine_km(float(amb_lat), float(amb_lon), float(lat), float(lon)) <= radius_km:
                s["Status"] = "GREEN_WAVE"
        except (TypeError, ValueError):
            continue


# ---------------------------------------------------------------------------
# Geo & distance
# ---------------------------------------------------------------------------
def _haversine_km(lat1, lon1, lat2, lon2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlon / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def distance_km(lat1, lon1, lat2, lon2):
    """Return great-circle distance in km between two points."""
    try:
        from geopy.distance import geodesic
        d = geodesic((lat1, lon1), (lat2, lon2))
        return d.kilometers
    except Exception:
        return _haversine_km(lat1, lon1, lat2, lon2)


# ---------------------------------------------------------------------------
# Password hashing (bcrypt preferred, sha256 fallback)
# ---------------------------------------------------------------------------
def hash_password(password):
    if not password:
        return ""
    try:
        import bcrypt
        return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
    except Exception:
        h = hashlib.sha256(("sha256$" + password).encode("utf-8")).hexdigest()
        return "sha256$" + h


def verify_password(plain_password, stored_hash):
    if not stored_hash or not plain_password:
        return False
    stored = str(stored_hash).strip()
    if stored.startswith("sha256$"):
        h = hashlib.sha256(("sha256$" + plain_password).encode("utf-8")).hexdigest()
        return ("sha256$" + h) == stored
    try:
        import bcrypt
        return bcrypt.checkpw(plain_password.encode("utf-8"), stored.encode("utf-8"))
    except Exception:
        return False


# ---------------------------------------------------------------------------
# CO2 & fuel (simple estimates)
# ---------------------------------------------------------------------------
def calculate_co2_savings(distance_km_val, time_saved_minutes):
    """Rough CO2 saved (kg) vs single-occupancy car. ~0.12 kg CO2/km for car."""
    if not distance_km_val or distance_km_val <= 0:
        return 0.0
    return round(float(distance_km_val) * 0.12, 2)


def estimate_fuel_consumption(distance_km_val):
    """Rough fuel (L) for distance. ~8 L/100 km."""
    if not distance_km_val or distance_km_val <= 0:
        return 0.0
    return round(float(distance_km_val) * 0.08, 2)


# ---------------------------------------------------------------------------
# Mission expiry by priority
# ---------------------------------------------------------------------------
def get_mission_expiry_sec(priority):
    """Return seconds until mission expires by priority (CRITICAL shortest)."""
    p = (priority or "STANDARD").strip().upper()
    return SLA_BY_PRIORITY.get(p, MISSION_EXPIRY_SEC)


# ---------------------------------------------------------------------------
# ETA from message (e.g. "ETA 5 minutes to destination." -> 5)
# ---------------------------------------------------------------------------
def parse_eta_from_message(msg):
    """Extract ETA in minutes from driver message; return int or None."""
    if not msg:
        return None
    msg = str(msg).strip()
    # Match "ETA 5 min", "ETA 5 minutes", "5 min", "12 min ETA", etc.
    m = re.search(r"(?:ETA\s*)?(\d+)\s*(?:min(?:ute)?s?)?", msg, re.I)
    if m:
        return int(m.group(1))
    m = re.search(r"(\d+)\s*(?:min|minute)", msg, re.I)
    if m:
        return int(m.group(1))
    return None


# ---------------------------------------------------------------------------
# Geocoding (Google = precise; fallback Nominatim/TomTom)
# ---------------------------------------------------------------------------
def _geocode_google(address):
    """Return [lat, lon] using Google Geocoding API, or None. Requires GOOGLE_GEOCODING_API_KEY."""
    if not GOOGLE_GEOCODING_API_KEY or not address or not str(address).strip():
        return None
    addr = str(address).strip()
    try:
        url = "https://maps.googleapis.com/maps/api/geocode/json"
        r = requests.get(url, params={"address": addr, "key": GOOGLE_GEOCODING_API_KEY, "region": "in"}, timeout=8)
        if not r.ok:
            return None
        j = r.json()
        if j.get("status") != "OK":
            return None
        results = j.get("results") or []
        if not results:
            return None
        loc = results[0].get("geometry", {}).get("location", {})
        lat, lon = loc.get("lat"), loc.get("lng")
        if lat is not None and lon is not None:
            return [float(lat), float(lon)]
    except Exception:
        pass
    return None


def geocode_address(address):
    """Return [lat, lon] for address or None. Prefers Google (if key set), then Nominatim, then TomTom."""
    if not address or not str(address).strip():
        return None
    addr = str(address).strip()
    # 1. Google (most accurate when key is set)
    coords = _geocode_google(addr)
    if coords:
        return coords
    # 2. Nominatim (free, no key)
    try:
        from geopy.geocoders import Nominatim
        g = Nominatim(user_agent="titan-app")
        loc = g.geocode(addr, timeout=5)
        if loc:
            return [loc.latitude, loc.longitude]
    except Exception:
        pass
    # 3. TomTom (if key set)
    if TOMTOM_API_KEY:
        try:
            r = requests.get(
                "https://api.tomtom.com/search/2/geocode/{}.json".format(requests.utils.quote(addr)),
                params={"key": TOMTOM_API_KEY, "limit": 1},
                timeout=5,
            )
            if r.ok:
                j = r.json()
                results = j.get("results") or []
                if results:
                    pos = results[0].get("position", {})
                    lat, lon = pos.get("lat"), pos.get("lon")
                    if lat is not None and lon is not None:
                        return [float(lat), float(lon)]
        except Exception:
            pass
    return None


# ---------------------------------------------------------------------------
# Routing (TomTom or fallback)
# ---------------------------------------------------------------------------
def _coords(obj):
    """Normalize start/end to (lat, lon). Fixes swapped [lon, lat] for India (Kochi)."""
    if hasattr(obj, "__iter__") and not isinstance(obj, (str, bytes)):
        it = list(obj)
        if len(it) >= 2:
            a, b = float(it[0]), float(it[1])
            out = _ensure_lat_lon([a, b])
            return out[0], out[1]
    return None, None


def _fallback_route(start, end, route_type="Fastest", eta_mult=1.0):
    """Straight-line fallback when no API. Returns 4 route dicts so UI always has 4 options."""
    lat1, lon1 = _coords(start)
    lat2, lon2 = _coords(end)
    if lat1 is None or lat2 is None:
        return []
    dist = _haversine_km(lat1, lon1, lat2, lon2)
    eta_min = max(1, int(dist * 60 / 40 * eta_mult))
    coords = [[lat1, lon1], [lat2, lon2]]
    types = ["Fastest", "Shortest", "Eco", "Alternative"]
    return [{"coords": coords, "dist": round(dist, 1), "eta": eta_min, "route_type": types[i]} for i in range(4)]


def _fetch_osrm_route(start, end, max_alternatives=4):
    """Fetch real road route from OSRM (no API key). Returns list of {coords, dist, eta, route_type} or [] on failure."""
    lat1, lon1 = _coords(start)
    lat2, lon2 = _coords(end)
    if lat1 is None or lat2 is None:
        return []
    try:
        # OSRM: coordinates as lon,lat;lon,lat
        coords_param = f"{lon1},{lat1};{lon2},{lat2}"
        url = f"https://router.project-osrm.org/route/v1/driving/{coords_param}"
        r = requests.get(url, params={"overview": "full", "geometries": "geojson", "alternatives": "true"}, timeout=10)
        if not r.ok:
            return []
        data = r.json()
        if data.get("code") != "Ok":
            return []
        routes = data.get("routes") or []
        if not routes:
            return []
        out = []
        for i, route in enumerate(routes[:max_alternatives]):
            geom = route.get("geometry") or {}
            coords_raw = geom.get("coordinates") or []
            # GeoJSON is [lon, lat]; folium expects [lat, lon]
            coords = [[float(c[1]), float(c[0])] for c in coords_raw if len(c) >= 2]
            if len(coords) < 2:
                continue
            dist_m = route.get("distance") or 0
            duration_sec = route.get("duration") or 0
            dist_km = dist_m / 1000.0
            eta_min = max(1, int(duration_sec / 60)) if duration_sec else max(1, int(dist_km * 60 / 40))
            out.append({
                "coords": coords,
                "dist": round(dist_km, 1),
                "eta": eta_min,
                "route_type": "Fastest" if i == 0 else f"Alternative {i}",
            })
        return out
    except Exception:
        return []


def _waypoints_for_alternates(lat1, lon1, lat2, lon2):
    """Return 4 waypoints (lat, lon) offset from the direct line to create different routes. Offset ~0.5–3 km."""
    dist_km = _haversine_km(lat1, lon1, lat2, lon2)
    if dist_km < 0.5:
        dist_km = 0.5
    offset_km = max(0.4, min(3.0, dist_km * 0.12))
    mid_lat = (lat1 + lat2) / 2
    mid_lon = (lon1 + lon2) / 2
    lat_deg = offset_km / 111.0
    lon_deg = offset_km / (111.0 * max(0.3, math.cos(math.radians(mid_lat))))
    return [
        (mid_lat + lat_deg, mid_lon),
        (mid_lat - lat_deg, mid_lon),
        (mid_lat, mid_lon + lon_deg),
        (mid_lat, mid_lon - lon_deg),
    ]


def _fetch_osrm_route_via_waypoint(start, end, waypoint_lat, waypoint_lon):
    """Fetch one route from OSRM: start -> waypoint -> end. Returns one route dict or None."""
    lat1, lon1 = _coords(start)
    lat2, lon2 = _coords(end)
    if lat1 is None or lat2 is None:
        return None
    try:
        # OSRM: lon,lat;lon,lat;lon,lat
        coords_param = f"{lon1},{lat1};{waypoint_lon},{waypoint_lat};{lon2},{lat2}"
        url = f"https://router.project-osrm.org/route/v1/driving/{coords_param}"
        r = requests.get(url, params={"overview": "full", "geometries": "geojson"}, timeout=10)
        if not r.ok:
            return None
        data = r.json()
        if data.get("code") != "Ok":
            return None
        routes = data.get("routes") or []
        if not routes:
            return None
        route = routes[0]
        geom = route.get("geometry") or {}
        coords_raw = geom.get("coordinates") or []
        coords = [[float(c[1]), float(c[0])] for c in coords_raw if len(c) >= 2]
        if len(coords) < 2:
            return None
        dist_m = route.get("distance") or 0
        duration_sec = route.get("duration") or 0
        dist_km = dist_m / 1000.0
        eta_min = max(1, int(duration_sec / 60)) if duration_sec else max(1, int(dist_km * 60 / 40))
        return {"coords": coords, "dist": round(dist_km, 1), "eta": eta_min, "route_type": "Via waypoint"}
    except Exception:
        return None


def _decode_polyline(encoded, precision=5):
    """Decode Google-style encoded polyline to list of [lat, lon]. Precision 5 = ~1 m."""
    if not encoded or not isinstance(encoded, str):
        return []
    inv = 1.0 / (10 ** precision)
    coords = []
    x, y = 0, 0
    i = 0
    n = len(encoded)
    while i < n:
        b, shift, result = 0, 0, 0
        while True:
            if i >= n:
                return coords
            c = ord(encoded[i]) - 63
            i += 1
            result |= (c & 0x1F) << shift
            shift += 5
            if c < 0x20:
                break
        dlat = ~(result >> 1) if result & 1 else result >> 1
        x += dlat
        shift, result = 0, 0
        while True:
            if i >= n:
                return coords
            c = ord(encoded[i]) - 63
            i += 1
            result |= (c & 0x1F) << shift
            shift += 5
            if c < 0x20:
                break
        dlon = ~(result >> 1) if result & 1 else result >> 1
        y += dlon
        coords.append([x * inv, y * inv])
    return coords


def _parse_tomtom_routes(data, max_routes=5):
    """Parse TomTom calculateRoute response into list of {coords, dist, eta, route_type}. Uses legs.points or legs.encodedPolyline."""
    out = []
    routes = (data or {}).get("routes") or []
    types = ["Fastest", "Shortest", "Eco", "Alternative", "Alternative 2"]
    for i, route in enumerate(routes[:max_routes]):
        summary = route.get("summary") or {}
        length_m = summary.get("lengthInMeters") or 0
        travel_sec = summary.get("travelTimeInSeconds") or 0
        dist_km = length_m / 1000.0
        eta_min = max(1, travel_sec // 60) if travel_sec else max(1, int(dist_km * 60 / 40))
        coords = []
        for leg in route.get("legs") or []:
            leg_coords = []
            for pt in leg.get("points") or []:
                lat = pt.get("latitude") if pt.get("latitude") is not None else pt.get("lat")
                lon = pt.get("longitude") if pt.get("longitude") is not None else pt.get("lon")
                if lat is not None and lon is not None:
                    leg_coords.append([float(lat), float(lon)])
            if not leg_coords:
                enc = leg.get("encodedPolyline")
                if isinstance(enc, str):
                    prec = leg.get("encodedPolylinePrecision", 5)
                    leg_coords = _decode_polyline(enc, prec)
            if leg_coords:
                coords.extend(leg_coords)
        if not coords and route.get("legs"):
            first_leg = (route.get("legs") or [{}])[0]
            enc = first_leg.get("encodedPolyline")
            if isinstance(enc, str):
                prec = first_leg.get("encodedPolylinePrecision", 5)
                coords = _decode_polyline(enc, prec)
            if not coords:
                pts = first_leg.get("points") or []
                if len(pts) >= 2:
                    for idx in (0, -1):
                        p = pts[idx]
                        la = p.get("latitude") if p.get("latitude") is not None else p.get("lat")
                        lo = p.get("longitude") if p.get("longitude") is not None else p.get("lon")
                        if la is not None and lo is not None:
                            coords.append([float(la), float(lo)])
        if not coords:
            continue
        out.append({
            "coords": coords,
            "dist": round(dist_km, 1),
            "eta": eta_min,
            "route_type": types[i] if i < len(types) else "Route %d" % (i + 1),
        })
    return out


def fetch_routes(start, end, priority_factor=1.0, max_alternatives=3):
    """Return list of route dicts (coords, dist, eta, route_type). Uses TomTom if key set."""
    lat1, lon1 = _coords(start)
    lat2, lon2 = _coords(end)
    if lat1 is None or lat2 is None:
        return _fallback_route(start, end, "Fastest", priority_factor)

    if TOMTOM_API_KEY:
        try:
            locs = f"{lat1},{lon1}:{lat2},{lon2}"
            url = f"https://api.tomtom.com/routing/1/calculateRoute/{locs}/json"
            r = requests.get(
                url,
                params={
                    "key": TOMTOM_API_KEY,
                    "maxAlternatives": max(0, min(5, max_alternatives)),
                    "routeRepresentation": "polyline",
                    "computeBestOrder": "false",  # Don't optimize waypoint order
                    "routeType": "fastest",  # Can also try "shortest", "eco" for variety
                    "traffic": "true",  # Include traffic data for accurate ETAs
                    "avoid": "",  # Can specify toll roads, ferries, etc. for variety
                },
                timeout=10,
            )
            if r.ok:
                parsed = _parse_tomtom_routes(r.json(), max_routes=max(1, max_alternatives + 1))
                if parsed:
                    return parsed
        except Exception:
            pass

    # No TomTom or TomTom failed: use OSRM for real road geometry, then straight line only if OSRM fails
    osrm = _fetch_osrm_route(start, end, max_alternatives=max(1, max_alternatives + 1))
    if osrm:
        return osrm
    return _fallback_route(start, end, "Fastest", priority_factor)


def _routes_are_similar(route1, route2, similarity_threshold=0.85):
    """Check if two routes are too similar based on geometry overlap. Returns True if routes are similar."""
    coords1 = route1.get("coords", [])
    coords2 = route2.get("coords", [])
    if not coords1 or not coords2 or len(coords1) < 2 or len(coords2) < 2:
        return False
    
    # Sample points from both routes (every Nth point to compare)
    sample_size = min(20, len(coords1), len(coords2))
    step1 = max(1, len(coords1) // sample_size)
    step2 = max(1, len(coords2) // sample_size)
    samples1 = [coords1[i] for i in range(0, len(coords1), step1)][:sample_size]
    samples2 = [coords2[i] for i in range(0, len(coords2), step2)][:sample_size]
    
    # Check how many points from route1 are close to route2
    matches = 0
    for p1 in samples1:
        lat1, lon1 = p1[0], p1[1]
        min_dist = min(_haversine_km(lat1, lon1, p2[0], p2[1]) for p2 in samples2)
        # If point is within 200m of route2, consider it a match
        if min_dist < 0.2:
            matches += 1
    
    similarity = matches / len(samples1) if samples1 else 0
    return similarity >= similarity_threshold


def fetch_route_alternatives_4(start, end):
    """Return up to 4 route alternatives. Mapbox first (with alternatives); if < 4, fill from TomTom/OSRM."""
    lat1, lon1 = _coords(start)
    lat2, lon2 = _coords(end)
    if lat1 is None or lat2 is None:
        return _fallback_route(start, end, "Fastest", 1.0)

    if _mapbox_configured():
        mb_routes = fetch_mapbox_route(start, end)
        if mb_routes:
            if len(mb_routes) >= 4:
                return mb_routes[:4]
            fallback = _get_fallback_routes_4(start, end)
            fallback_list = fallback if isinstance(fallback, list) else [fallback] if fallback else []
            merged = list(mb_routes)
            for r in fallback_list:
                if len(merged) >= 4:
                    break
                if not any(_routes_are_similar(r, m) for m in merged):
                    merged.append(dict(r))
            merged.sort(key=lambda x: (x.get("eta", 999), x.get("dist", 999)))
            type_names = ["Fastest", "Alternative 1", "Alternative 2", "Alternative 3"]
            for i, r in enumerate(merged[:4]):
                r["route_type"] = type_names[i] if i < len(type_names) else f"Route {i + 1}"
            return merged[:4]
        return _get_fallback_routes_4(start, end)
    return _get_fallback_routes_4(start, end)


def _get_fallback_routes_4(start, end):
    """Get up to 4 route alternatives from TomTom or OSRM (no Mapbox). Used to fill when Mapbox returns < 4."""
    lat1, lon1 = _coords(start)
    lat2, lon2 = _coords(end)
    if lat1 is None or lat2 is None:
        return _fallback_route(start, end, "Fastest", 1.0)

    # When TomTom is configured: use TomTom and filter out similar routes
    if TOMTOM_API_KEY:
        tomtom_routes = fetch_routes(start, end, priority_factor=1.0, max_alternatives=5)
        if tomtom_routes:
            # Filter out duplicate/similar routes
            unique_routes = []
            for route in tomtom_routes:
                is_duplicate = False
                for existing in unique_routes:
                    # Check if ETA/dist are identical (likely duplicate)
                    if abs(route.get("eta", 0) - existing.get("eta", 0)) < 1 and abs(route.get("dist", 0) - existing.get("dist", 0)) < 0.1:
                        is_duplicate = True
                        break
                    # Check geometry similarity
                    if _routes_are_similar(route, existing):
                        is_duplicate = True
                        break
                if not is_duplicate:
                    unique_routes.append(route)
                    if len(unique_routes) >= 4:
                        break
            
            # If we don't have 4 unique routes, try fetching with different route types
            if len(unique_routes) < 4:
                # Try fetching shortest route
                try:
                    locs = f"{lat1},{lon1}:{lat2},{lon2}"
                    url = f"https://api.tomtom.com/routing/1/calculateRoute/{locs}/json"
                    r_short = requests.get(
                        url,
                        params={
                            "key": TOMTOM_API_KEY,
                            "maxAlternatives": 3,
                            "routeRepresentation": "polyline",
                            "routeType": "shortest",
                            "traffic": "true",
                        },
                        timeout=10,
                    )
                    if r_short.ok:
                        short_routes = _parse_tomtom_routes(r_short.json(), max_routes=3)
                        for route in short_routes:
                            if len(unique_routes) >= 4:
                                break
                            is_duplicate = False
                            for existing in unique_routes:
                                if abs(route.get("eta", 0) - existing.get("eta", 0)) < 1 and abs(route.get("dist", 0) - existing.get("dist", 0)) < 0.1:
                                    is_duplicate = True
                                    break
                                if _routes_are_similar(route, existing):
                                    is_duplicate = True
                                    break
                            if not is_duplicate:
                                unique_routes.append(route)
                except Exception:
                    pass
            
            if unique_routes:
                # Sort by ETA, then assign names
                unique_routes.sort(key=lambda x: (x.get("eta", 999), x.get("dist", 999)))
                type_names = ["Fastest", "Alternative 1", "Alternative 2", "Alternative 3"]
                for i, r in enumerate(unique_routes[:4]):
                    r["route_type"] = type_names[i] if i < len(type_names) else f"Route {i + 1}"
                return unique_routes[:4]

    # No TomTom: OSRM direct + routes via waypoints for genuine alternates
    collected = []
    seen_key = set()

    def _add(r, label=None):
        if r is None or not r.get("coords"):
            return
        key = (r.get("eta"), r.get("dist"))
        if key in seen_key:
            return
        seen_key.add(key)
        r = dict(r)
        if label:
            r["route_type"] = label
        collected.append(r)

    direct_list = fetch_routes(start, end, priority_factor=1.0, max_alternatives=1)
    if direct_list:
        _add(direct_list[0], "Fastest")
    waypoints = _waypoints_for_alternates(lat1, lon1, lat2, lon2)
    labels = ["Via North", "Via South", "Via East", "Via West"]
    for (wp_lat, wp_lon), label in zip(waypoints, labels):
        via_route = _fetch_osrm_route_via_waypoint(start, end, wp_lat, wp_lon)
        if via_route:
            _add(via_route, label)

    collected.sort(key=lambda x: (x.get("eta", 999), x.get("dist", 999)))
    type_names = ["Fastest", "Shortest", "Alternative 2", "Alternative 3"]
    for i, r in enumerate(collected[:4]):
        r["route_type"] = type_names[i] if i < len(type_names) else f"Route {i + 1}"

    if len(collected) >= 4:
        return collected[:4]
    if collected:
        base = collected[-1]
        while len(collected) < 4:
            extra = dict(base)
            extra["eta"] = base.get("eta", 0) + (len(collected) * 2)
            extra["dist"] = round(base.get("dist", 0) + (len(collected) * 0.5), 1)
            extra["route_type"] = type_names[len(collected)] if len(collected) < len(type_names) else f"Route {len(collected) + 1}"
            collected.append(extra)
        collected.sort(key=lambda x: (x.get("eta", 999), x.get("dist", 999)))
        return collected[:4]
    return _fallback_route(start, end, "Fastest", 1.0)


def _collect_lat_lon(routes, extra_points=None):
    """Collect all (lat, lon) from routes and extra_points. Returns (all_lats, all_lons)."""
    all_lats, all_lons = [], []
    for r in (routes or []):
        for c in (r.get("coords") or []):
            if len(c) >= 2:
                all_lats.append(float(c[0]))
                all_lons.append(float(c[1]))
    for p in (extra_points or []):
        if hasattr(p, "__iter__") and not isinstance(p, (str, bytes)) and len(list(p)) >= 2:
            a, b = list(p)[:2]
            all_lats.append(float(a))
            all_lons.append(float(b))
    return all_lats, all_lons


def get_map_bounds(routes, extra_points=None, padding_deg=0.003):
    """Return bounds [[south, west], [north, east]] for fit_bounds so the full route is visible (no cut-off)."""
    all_lats, all_lons = _collect_lat_lon(routes, extra_points)
    if not all_lats:
        return None
    min_lat, max_lat = min(all_lats), max(all_lats)
    min_lon, max_lon = min(all_lons), max(all_lons)
    # Add padding so route and markers are not at the edge
    min_lat = min_lat - padding_deg
    max_lat = max_lat + padding_deg
    min_lon = min_lon - padding_deg
    max_lon = max_lon + padding_deg
    return [[min_lat, min_lon], [max_lat, max_lon]]


def get_map_center_and_zoom(routes, extra_points=None):
    """Compute precise map center and zoom from route coords and optional points. Returns (lat, lon, zoom). Default: Kochi [10, 76.3115], zoom 12."""
    all_lats, all_lons = _collect_lat_lon(routes, extra_points)
    if not all_lats:
        return KOCHI_MAP_CENTER[0], KOCHI_MAP_CENTER[1], KOCHI_DEFAULT_ZOOM
    min_lat, max_lat = min(all_lats), max(all_lats)
    min_lon, max_lon = min(all_lons), max(all_lons)
    center_lat = (min_lat + max_lat) / 2
    center_lon = (min_lon + max_lon) / 2
    span_lat = max(max_lat - min_lat, 0.005)
    span_lon = max(max_lon - min_lon, 0.005)
    # Zoom so both dimensions fit; folium zoom 10–15 typical for city routes
    span_deg = max(span_lat, span_lon)
    zoom = max(10, min(15, round(14 - math.log2(span_deg * 120))))
    return center_lat, center_lon, zoom


def densify_route_coords(coords, min_points=30):
    """If route has very few points (e.g. fallback straight line), add intermediate points so the line
    renders smoothly and map bounds include the full path. Does not change road geometry when coords
    already have many points."""
    if not coords or len(coords) >= min_points:
        return coords
    out = []
    for i in range(len(coords) - 1):
        a, b = coords[i], coords[i + 1]
        out.append(a)
        lat1, lon1 = float(a[0]), float(a[1])
        lat2, lon2 = float(b[0]), float(b[1])
        n = max(2, (min_points - len(coords)) // max(1, len(coords) - 1) + 1)
        for j in range(1, n):
            t = j / n
            out.append([lat1 + t * (lat2 - lat1), lon1 + t * (lon2 - lon1)])
    out.append(coords[-1])
    return out


def fetch_eta_minutes(origin_coords, dest_coords):
    """Return ETA in minutes from origin to dest (from routing or distance estimate)."""
    routes = fetch_routes(origin_coords, dest_coords, max_alternatives=1)
    if routes:
        return routes[0].get("eta")
    lat1, lon1 = _coords(origin_coords)
    lat2, lon2 = _coords(dest_coords)
    if lat1 is not None and lat2 is not None:
        dist = _haversine_km(lat1, lon1, lat2, lon2)
        return max(1, int(dist * 60 / 40))
    return None


# ---------------------------------------------------------------------------
# Hazards (route near hazard / min distance to hazards)
# ---------------------------------------------------------------------------
def route_near_hazard(route_coords, hazards, threshold_km=0.5):
    """True if any point on route is within threshold_km of any hazard. hazards = list of [lat, lon]."""
    if not route_coords or not hazards:
        return False
    for pt in route_coords:
        lat, lon = _coords(pt)
        if lat is None:
            continue
        for h in hazards:
            hlat, hlon = _coords(h)
            if hlat is not None and _haversine_km(lat, lon, hlat, hlon) <= threshold_km:
                return True
    return False


def min_distance_to_hazards(route_coords, hazards):
    """Return minimum distance (km) from route to any hazard; 999 if none."""
    if not route_coords or not hazards:
        return 999.0
    best = 999.0
    for pt in route_coords:
        lat, lon = _coords(pt)
        if lat is None:
            continue
        for h in hazards:
            hlat, hlon = _coords(h)
            if hlat is not None:
                d = _haversine_km(lat, lon, hlat, hlon)
                if d < best:
                    best = d
    return round(best, 2)


# ---------------------------------------------------------------------------
# Edge geofencing: next intersection along route (for PREEMPTION_REQUEST when < 200m)
# ---------------------------------------------------------------------------
def _cumulative_distances(route_coords):
    """Return list of cumulative distances (km) from start to each point."""
    if not route_coords or len(route_coords) < 2:
        return [0.0]
    out = [0.0]
    for i in range(1, len(route_coords)):
        a, b = route_coords[i - 1], route_coords[i]
        lat1, lon1 = float(a[0]), float(a[1])
        lat2, lon2 = float(b[0]), float(b[1])
        out.append(out[-1] + _haversine_km(lat1, lon1, lat2, lon2))
    return out


def _closest_segment_index(lat, lon, route_coords):
    """Index of segment (0..len-2) whose line is closest to (lat, lon). Returns (idx, t) where t in [0,1] along segment."""
    if not route_coords or len(route_coords) < 2:
        return 0, 0.0
    best_idx, best_t, best_d = 0, 0.0, 1e9
    for i in range(len(route_coords) - 1):
        a, b = route_coords[i], route_coords[i + 1]
        lat1, lon1 = float(a[0]), float(a[1])
        lat2, lon2 = float(b[0]), float(b[1])
        dx, dy = lat2 - lat1, lon2 - lon1
        seg_len = _haversine_km(lat1, lon1, lat2, lon2) * 1000  # meters
        if seg_len < 1e-6:
            t = 0.0
        else:
            # Project (lat, lon) onto segment
            vx, vy = lat - lat1, lon - lon1
            t = (vx * dx + vy * dy) / (dx * dx + dy * dy) if (dx * dx + dy * dy) > 1e-12 else 0
            t = max(0, min(1, t))
        plon = lon1 + t * (lon2 - lon1)
        plat = lat1 + t * (lat2 - lat1)
        d = _haversine_km(lat, lon, plat, plon) * 1000
        if d < best_d:
            best_d, best_idx, best_t = d, i, t
    return best_idx, best_t


def next_intersection_along_route(current_lat, current_lon, route_coords, sensors_dict):
    """
    Return (intersection_name, distance_meters) for the next intersection ahead on the route.
    sensors_dict: { "Area name": (lat, lon), ... } (e.g. SENSORS_GRID).
    Returns (None, None) if no intersection ahead or route too short.
    """
    if not route_coords or len(route_coords) < 2 or not sensors_dict:
        return None, None
    cum = _cumulative_distances(route_coords)
    seg_idx, t_along = _closest_segment_index(current_lat, current_lon, route_coords)
    # Approximate cumulative distance of current position along route (km)
    d_seg = cum[seg_idx + 1] - cum[seg_idx]
    current_cum_km = cum[seg_idx] + t_along * d_seg
    current_cum_m = current_cum_km * 1000
    best_name, best_dist_m = None, 1e9
    for name, pos in sensors_dict.items():
        if not pos or len(pos) < 2:
            continue
        i_lat, i_lon = float(pos[0]), float(pos[1])
        dist_m = _haversine_km(current_lat, current_lon, i_lat, i_lon) * 1000
        if dist_m < 5:
            continue
        # Check if intersection is "ahead": its closest point on route has cumulative > current
        si, st = _closest_segment_index(i_lat, i_lon, route_coords)
        d_seg_i = cum[si + 1] - cum[si]
        sensor_cum_km = cum[si] + st * d_seg_i
        if sensor_cum_km <= current_cum_km + 0.001:
            continue
        if dist_m < best_dist_m:
            best_dist_m = dist_m
            best_name = name
    if best_name is not None:
        return best_name, round(best_dist_m, 0)
    return None, None


# ---------------------------------------------------------------------------
# HERE Maps: Routing (emergency), Isoline (reachability)
# ---------------------------------------------------------------------------
def _decode_here_flexible_polyline(poly):
    """
    Decode HERE route section polyline to list of [lat, lon].
    poly can be: dict with 'flexiblePolyline' (str), dict with 'vertices' (list), or str (flexiblePolyline).
    """
    if not poly:
        return []
    try:
        import flexpolyline
    except ImportError:
        pass
    else:
        enc = None
        if isinstance(poly, str):
            enc = poly
        elif isinstance(poly, dict):
            enc = poly.get("flexiblePolyline") or poly.get("flexiblepolyline")
        if enc:
            decoded = flexpolyline.decode(enc)
            if decoded:
                return [[float(lat), float(lng)] for lat, lng in decoded]
    # Fallback: vertices array
    if isinstance(poly, dict):
        verts = poly.get("vertices") or []
        coords = []
        for pt in verts:
            lat = pt.get("lat")
            lon = pt.get("lng") if pt.get("lng") is not None else pt.get("lon")
            if lat is not None and lon is not None:
                coords.append([float(lat), float(lon)])
        return coords
    return []


def fetch_here_route_emergency(start, end):
    """HERE Routing API v8 with transportMode=emergency. Returns list of {coords, dist, eta, route_type}.
    Route shape uses flexiblePolyline so the path follows streets (NH66, SA Road, MG Road, etc.)."""
    if not HERE_API_KEY:
        return []
    lat1, lon1 = _coords(start)
    lat2, lon2 = _coords(end)
    if lat1 is None or lat2 is None:
        return []
    try:
        url = "https://router.hereapi.com/v8/routes"
        params = {
            "apiKey": HERE_API_KEY,
            "transportMode": "emergency",
            "return": "polyline,summary",
            "origin": f"{lat1},{lon1}",
            "destination": f"{lat2},{lon2}",
        }
        r = requests.get(url, params=params, timeout=10)
        if not r.ok:
            return []
        data = r.json()
        routes = data.get("routes") or []
        out = []
        for i, route in enumerate(routes[:4]):
            section = (route.get("sections") or [{}])[0]
            summary = section.get("summary") or {}
            dist_m = summary.get("length", 0) or 0
            duration_sec = summary.get("duration", 0) or 0
            poly = section.get("polyline") or {}
            coords = _decode_here_flexible_polyline(poly)
            if not coords:
                coords = [[lat1, lon1], [lat2, lon2]]
            dist_km = dist_m / 1000.0
            eta_min = max(1, int(duration_sec / 60)) if duration_sec else max(1, int(dist_km * 60 / 40))
            out.append({
                "coords": coords,
                "dist": round(dist_km, 1),
                "eta": eta_min,
                "route_type": "Fastest" if i == 0 else f"Alternative {i}",
            })
        return out
    except Exception:
        return []


def fetch_here_isoline(lat, lon, range_min=5):
    """
    HERE Isoline API: 5-minute drive-time reachability polygon.
    Returns list of [lat, lon] (exterior ring) or [].
    """
    if not HERE_API_KEY:
        return []
    try:
        url = "https://isoline.router.hereapi.com/v8/isolines"
        params = {
            "apiKey": HERE_API_KEY,
            "transportMode": "car",
            "range": f"type=time,value={range_min * 60}",
            "origin": f"{lat},{lon}",
        }
        r = requests.get(url, params=params, timeout=10)
        if not r.ok:
            return []
        data = r.json()
        isolines = data.get("isolines") or []
        if not isolines:
            return []
        poly = (isolines[0].get("polygons") or [{}])[0]
        shape = poly.get("shape") or []
        out = []
        for pt in shape:
            lat_v = pt.get("lat")
            lon_v = pt.get("lng") if pt.get("lng") is not None else pt.get("lon")
            if lat_v is not None and lon_v is not None:
                out.append([float(lat_v), float(lon_v)])
        return out
    except Exception:
        return []


# ---------------------------------------------------------------------------
# HERE Discover (Browse): Kochi hospitals — category 700-7200-0000, 20 km radius
# ---------------------------------------------------------------------------
KOCHI_CENTER_LAT, KOCHI_CENTER_LON = 10.0159, 76.3415
KOCHI_HOSPITAL_RADIUS_M = 20000
HERE_CATEGORY_HOSPITALS = "700-7200-0000"


def fetch_here_browse_hospitals_kochi():
    """
    Fetch all hospitals in Kochi sector via HERE Browse API.
    Center [10.0159, 76.3415], 20 km radius, category 700-7200-0000 (Hospitals/Health Care).
    Returns dict: display_name -> [lat, lon] using access (road gate) coords when available, else position.
    """
    if not HERE_API_KEY:
        return {}
    try:
        url = "https://browse.search.hereapi.com/v1/browse"
        params = {
            "apiKey": HERE_API_KEY,
            "at": f"{KOCHI_CENTER_LAT},{KOCHI_CENTER_LON}",
            "in": f"circle:{KOCHI_CENTER_LAT},{KOCHI_CENTER_LON};r={KOCHI_HOSPITAL_RADIUS_M}",
            "categories": HERE_CATEGORY_HOSPITALS,
            "limit": 100,
        }
        r = requests.get(url, params=params, timeout=15)
        if not r.ok:
            return {}
        data = r.json()
        items = data.get("items") or []
        out = {}
        for it in items:
            title = (it.get("title") or it.get("name") or "").strip() or (it.get("address", {}).get("label") or "Unknown")
            # Prefer access (road gate) over position (building center)
            access_list = it.get("access") or []
            if access_list and isinstance(access_list[0], dict):
                pos = access_list[0]
            elif access_list and isinstance(access_list[0], (list, tuple)) and len(access_list[0]) >= 2:
                pos = {"lat": access_list[0][0], "lng": access_list[0][1]}
            else:
                pos = it.get("position") or {}
            lat = pos.get("lat") if isinstance(pos, dict) else None
            lng = pos.get("lng") if isinstance(pos, dict) else pos.get("lon")
            if lat is not None and lng is not None:
                key = title
                if key in out:
                    key = f"{title} ({it.get('address', {}).get('district') or 'Kochi'})"
                out[key] = [float(lat), float(lng)]
        return out
    except Exception:
        return {}


def load_here_hospitals_into_app(use_cache=True, save_cache=True):
    """
    Load Kochi hospitals from HERE Browse (or cache) into HOSPITALS and _HOSPITAL_CACHE.
    Call when HERE_API_KEY is set to populate HOSPITALS with real-world hospitals (access = road gate).
    """
    global HOSPITALS, _HOSPITAL_CACHE
    here_dict = {}
    if use_cache and os.path.exists(_HERE_HOSPITALS_CACHE_FILE):
        try:
            with open(_HERE_HOSPITALS_CACHE_FILE, "r", encoding="utf-8") as f:
                here_dict = json.load(f)
            if not isinstance(here_dict, dict):
                here_dict = {}
        except Exception:
            here_dict = {}
    if not here_dict and HERE_API_KEY:
        here_dict = fetch_here_browse_hospitals_kochi()
        if here_dict and save_cache:
            try:
                with open(_HERE_HOSPITALS_CACHE_FILE, "w", encoding="utf-8") as f:
                    json.dump(here_dict, f, indent=0, ensure_ascii=False)
            except Exception:
                pass
    if here_dict:
        _HOSPITAL_CACHE.update(here_dict)
        # Prefer GeoJSON, then Google cache, then HERE, then base
        for k, v in here_dict.items():
            if k not in _HOSPITALS_BASE:
                HOSPITALS[k] = _ensure_lat_lon(list(v)) if isinstance(v, (list, tuple)) and len(v) >= 2 else v
        for _n in _HOSPITALS_BASE:
            if _n in _HOSPITALS_GEOJSON:
                HOSPITALS[_n] = list(_HOSPITALS_GEOJSON[_n])
            elif _n in _HOSPITAL_CACHE and isinstance(_HOSPITAL_CACHE[_n], (list, tuple)) and len(_HOSPITAL_CACHE[_n]) >= 2:
                HOSPITALS[_n] = _ensure_lat_lon(list(_HOSPITAL_CACHE[_n]))
            else:
                HOSPITALS[_n] = list(_HOSPITALS_BASE[_n])
    return here_dict


# ---------------------------------------------------------------------------
# Mapbox: Directions (driving-traffic, GeoJSON+full), Geocoding (hospitals), Isochrone
# ---------------------------------------------------------------------------
def fetch_mapbox_route(start, end):
    """
    Mapbox Directions API: mapbox/driving-traffic with geometries=geojson, overview=full.
    Returns high-resolution path following actual roads (fix for cutoff/diagonal lines).
    Return format: list of {coords, dist, eta, route_type}. coords are [lat, lon] for PyDeck.
    """
    if not _mapbox_configured():
        return []
    lat1, lon1 = _coords(start)
    lat2, lon2 = _coords(end)
    if lat1 is None or lat2 is None:
        return []
    try:
        # Directions API: coordinates as {longitude},{latitude} separated by ;
        coords_param = f"{lon1},{lat1};{lon2},{lat2}"
        url = f"https://api.mapbox.com/directions/v5/mapbox/driving-traffic/{coords_param}"
        params = {
            "geometries": "geojson",
            "overview": "full",
            "alternatives": "true",
            "access_token": MAPBOX_ACCESS_TOKEN,
        }
        r = requests.get(url, params=params, timeout=12)
        if not r.ok:
            return []
        data = r.json()
        if data.get("code") != "Ok":
            return []
        routes = data.get("routes") or []
        waypoints = data.get("waypoints") or []
        out = []
        for i, route in enumerate(routes[:4]):
            geom = route.get("geometry") or {}
            coords_geojson = geom.get("coordinates") or []  # [[lon, lat], ...]
            coords = [[float(c[1]), float(c[0])] for c in coords_geojson if len(c) >= 2]
            if not coords:
                coords = [[lat1, lon1], [lat2, lon2]]
            duration_sec = route.get("duration") or 0
            dist_m = route.get("distance") or 0
            dist_km = dist_m / 1000.0
            eta_min = max(1, int(round(duration_sec / 60))) if duration_sec else max(1, int(dist_km * 60 / 40))
            out.append({
                "coords": coords,
                "dist": round(dist_km, 1),
                "eta": eta_min,
                "route_type": "Fastest" if i == 0 else f"Alternative {i}",
            })
        return out
    except Exception:
        return []


def fetch_mapbox_isochrone(lat, lon, minutes=5):
    """
    Mapbox Isochrone API: 5-minute drive-time polygon around (lat, lon).
    Returns list of [lat, lon] (exterior ring) for semi-transparent coverage area.
    """
    if not _mapbox_configured():
        return []
    try:
        url = f"https://api.mapbox.com/isochrone/v1/mapbox/driving/{lon},{lat}"
        params = {
            "contours_minutes": minutes,
            "polygons": "true",
            "access_token": MAPBOX_ACCESS_TOKEN,
        }
        r = requests.get(url, params=params, timeout=10)
        if not r.ok:
            return []
        data = r.json()
        features = data.get("features") or []
        if not features:
            return []
        geom = features[0].get("geometry") or {}
        coords_geojson = geom.get("coordinates") or []
        # GeoJSON polygon: coordinates[0] = exterior ring = [[lon,lat], [lon,lat], ...]
        ring = coords_geojson[0] if coords_geojson else []
        if isinstance(ring, list) and ring and isinstance(ring[0], (int, float)):
            ring = [ring]
        return [[float(c[1]), float(c[0])] for c in ring if isinstance(c, (list, tuple)) and len(c) >= 2]
    except Exception:
        return []


_MAPBOX_HOSPITALS_CACHE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mapbox_hospitals_kochi.json")


def fetch_mapbox_hospitals_kochi():
    """
    Mapbox Geocoding API: search 'hospital' within ~20km of Kochi center.
    Returns dict: display_name -> [lat, lon]. Uses Mapbox 'center' (point snapped to road) for origin.
    """
    if not _mapbox_configured():
        return {}
    try:
        # proximity=lon,lat (Kochi center); limit 50; types=poi optional
        url = "https://api.mapbox.com/geocoding/v5/mapbox.places/hospital.json"
        params = {
            "proximity": "76.2673,9.9312",
            "limit": 50,
            "types": "poi",
            "access_token": MAPBOX_ACCESS_TOKEN,
        }
        r = requests.get(url, params=params, timeout=15)
        if not r.ok:
            return {}
        data = r.json()
        features = data.get("features") or []
        out = {}
        for f in features:
            place_type = f.get("place_type") or []
            if place_type and "poi" not in place_type and "address" not in place_type:
                continue
            center = f.get("center")  # [lon, lat] — snapped to road
            if not center or len(center) < 2:
                continue
            lon_c, lat_c = float(center[0]), float(center[1])
            name = (f.get("place_name") or f.get("text") or "Hospital").strip()
            if not name:
                name = "Hospital"
            key = name
            n = 0
            while key in out:
                n += 1
                key = f"{name} ({n})" if n > 1 else f"{name} (Kochi)"
            out[key] = [lat_c, lon_c]
        return out
    except Exception:
        return {}


def load_mapbox_hospitals_into_app(use_cache=True, save_cache=True):
    """
    Load Kochi hospitals from Mapbox Geocoding (or cache) into HOSPITALS.
    Origin points are Mapbox 'center' (snapped to nearest road).
    """
    global HOSPITALS, _HOSPITAL_CACHE
    mb_dict = {}
    if use_cache and os.path.exists(_MAPBOX_HOSPITALS_CACHE_FILE):
        try:
            with open(_MAPBOX_HOSPITALS_CACHE_FILE, "r", encoding="utf-8") as f:
                mb_dict = json.load(f)
            if not isinstance(mb_dict, dict):
                mb_dict = {}
        except Exception:
            mb_dict = {}
    if not mb_dict and _mapbox_configured():
        mb_dict = fetch_mapbox_hospitals_kochi()
        if mb_dict and save_cache:
            try:
                with open(_MAPBOX_HOSPITALS_CACHE_FILE, "w", encoding="utf-8") as f:
                    json.dump(mb_dict, f, indent=0, ensure_ascii=False)
            except Exception:
                pass
    if mb_dict:
        _HOSPITAL_CACHE.update(mb_dict)
        # Prefer GeoJSON, then Google cache, then Mapbox, then base
        for k, v in mb_dict.items():
            if k not in _HOSPITALS_BASE:
                HOSPITALS[k] = _ensure_lat_lon(list(v)) if isinstance(v, (list, tuple)) and len(v) >= 2 else v
        for _n in _HOSPITALS_BASE:
            if _n in _HOSPITALS_GEOJSON:
                HOSPITALS[_n] = list(_HOSPITALS_GEOJSON[_n])
            elif _n in _HOSPITAL_CACHE and isinstance(_HOSPITAL_CACHE[_n], (list, tuple)) and len(_HOSPITAL_CACHE[_n]) >= 2:
                HOSPITALS[_n] = _ensure_lat_lon(list(_HOSPITAL_CACHE[_n]))
            else:
                HOSPITALS[_n] = list(_HOSPITALS_BASE[_n])
    return mb_dict
