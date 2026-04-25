"""
Ambulance-safe routing and hospital location for AI-powered traffic control (India).

- Hospital coordinates: Google Places API only (no Mapbox POI).
- Verified emergency-gate schema with road snapping before routing.
- Mapbox Directions for routing; alternates filtered (quality, continuity, destination).
- ETA correction for green corridor and congestion.
"""

import os
import json
import math
import requests
from typing import Any, Optional
from dataclasses import dataclass, field, asdict

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
GOOGLE_PLACES_API_KEY = os.environ.get("GOOGLE_PLACES_API_KEY", "") or os.environ.get("GOOGLE_GEOCODING_API_KEY", "") or os.environ.get("GOOGLE_MAPS_API_KEY", "")
MAPBOX_ACCESS_TOKEN = os.environ.get("MAPBOX_ACCESS_TOKEN", "") or os.environ.get("MAPBOX_API_KEY", "")

# Path for storing verified hospital emergency-gate coordinates (Google Places + snapped).
VERIFIED_HOSPITALS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "verified_hospitals.json")

# Validation constants (Indian road conditions: avoid trusting broken geometry).
MIN_ALTERNATE_DISTANCE_RATIO = 0.70   # Alternate must be >= 70% of primary distance (avoid shortcuts through invalid segments).
MAX_GEOMETRY_JUMP_METERS = 50.0       # Consecutive points > 50m apart = discontinuity (reject route).
DESTINATION_REACHED_TOLERANCE_M = 80   # Last point must be within 80m of destination.
GREEN_CORRIDOR_SAVINGS_SEC = 90       # Typical savings from signal priority (configurable).
CONGESTION_PENALTY_SEC = 30           # Extra seconds for unexpected stops/congestion (configurable).


def _mapbox_configured() -> bool:
    t = (MAPBOX_ACCESS_TOKEN or "").strip()
    return bool(t) and t != "[PASTE YOUR TOKEN HERE]"


def _google_configured() -> bool:
    return bool((GOOGLE_PLACES_API_KEY or "").strip())


# ---------------------------------------------------------------------------
# 1. Schema: Verified hospital emergency-gate coordinates
# ---------------------------------------------------------------------------
@dataclass
class VerifiedHospital:
    """Single verified hospital entry: Google Places location + snapped-to-road coords for routing."""
    place_id: str
    name: str
    # Raw from Google Places (building/entrance vicinity).
    emergency_gate_lat: float
    emergency_gate_lon: float
    # Snapped to nearest drivable road (used for routing).
    snapped_lat: float
    snapped_lon: float
    address: str = ""
    verified_at_iso: str = ""
    source: str = "google_places"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "VerifiedHospital":
        return cls(
            place_id=d.get("place_id", ""),
            name=d.get("name", ""),
            emergency_gate_lat=float(d.get("emergency_gate_lat", 0)),
            emergency_gate_lon=float(d.get("emergency_gate_lon", 0)),
            snapped_lat=float(d.get("snapped_lat", d.get("emergency_gate_lat", 0))),
            snapped_lon=float(d.get("snapped_lon", d.get("emergency_gate_lon", 0))),
            address=d.get("address", ""),
            verified_at_iso=d.get("verified_at_iso", ""),
            source=d.get("source", "google_places"),
        )


def load_verified_hospitals() -> dict[str, VerifiedHospital]:
    """Load verified hospital records from disk. Key = place_id or name."""
    out = {}
    if not os.path.exists(VERIFIED_HOSPITALS_FILE):
        return out
    try:
        with open(VERIFIED_HOSPITALS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        items = data.get("hospitals", data) if isinstance(data, dict) else (data if isinstance(data, list) else [])
        for item in items:
            if isinstance(item, dict):
                h = VerifiedHospital.from_dict(item)
                out[h.place_id] = h
                out[h.name] = h
    except Exception:
        pass
    return out


def save_verified_hospitals(hospitals: list[VerifiedHospital]) -> None:
    """Persist verified hospital list to disk."""
    try:
        with open(VERIFIED_HOSPITALS_FILE, "w", encoding="utf-8") as f:
            json.dump({"hospitals": [h.to_dict() for h in hospitals]}, f, indent=2, ensure_ascii=False)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# 2. Google Places API – fetch hospital coordinates (ONLY source for hospital location)
# ---------------------------------------------------------------------------
def fetch_hospital_coords_google_places(hospital_name: str, city: str = "Kochi", state: str = "Kerala") -> Optional[tuple[float, float, str, str]]:
    """
    Use Google Places API (Text Search) to get hospital location. Returns (lat, lon, place_id, address) or None.
    We do NOT use Mapbox POI so that we get a consistent, single source of truth for emergency gate vicinity.
    """
    if not _google_configured():
        return None
    query = f"{hospital_name} {city} {state} India"
    try:
        # Text Search: find place
        url = "https://maps.googleapis.com/maps/api/place/textsearch/json"
        r = requests.get(url, params={
            "query": query,
            "key": GOOGLE_PLACES_API_KEY,
            "region": "in",
        }, timeout=10)
        if not r.ok:
            return None
        data = r.json()
        if data.get("status") not in ("OK", "ZERO_RESULTS"):
            return None
        results = data.get("results", [])
        if not results:
            return None
        # Prefer first result (best match). Get geometry and place_id.
        first = results[0]
        geo = first.get("geometry", {}).get("location", {})
        lat = geo.get("lat")
        lng = geo.get("lng")
        if lat is None or lng is None:
            return None
        place_id = first.get("place_id", "")
        address = first.get("formatted_address", "")
        return (float(lat), float(lng), place_id, address)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# 3. Road snapping – snap hospital (or any) point to nearest drivable road
# ---------------------------------------------------------------------------
def snap_to_drivable_road(lat: float, lon: float) -> Optional[tuple[float, float]]:
    """
    Snap a single point to the nearest drivable road using Mapbox Map Matching API.
    Necessary because routing engines need origin/destination on the road network;
    placing a pin at building center can produce invalid or circuitous routes.
    API requires at least 2 points; we use a minimal two-point trace (point + 10m north).
    Returns (snapped_lat, snapped_lon) or None on failure (then caller should use original).
    """
    if not _mapbox_configured():
        return None
    try:
        # Map Matching requires >= 2 coordinates. Use (lon,lat) and (lon, lat+delta) for minimal trace.
        delta_deg = 10.0 / 111320.0  # ~10 m in degrees latitude
        lat2 = lat + delta_deg
        coords = f"{lon},{lat};{lon},{lat2}"
        url = f"https://api.mapbox.com/matching/v5/mapbox/driving-traffic/{coords}"
        r = requests.get(url, params={
            "access_token": MAPBOX_ACCESS_TOKEN,
            "geometries": "geojson",
        }, timeout=8)
        if not r.ok:
            return None
        data = r.json()
        matchings = data.get("matchings", [])
        if not matchings:
            return None
        geom = matchings[0].get("geometry", {})
        coords_list = geom.get("coordinates", [])
        if not coords_list:
            return None
        # Return first point of matched geometry [lon, lat] -> (lat, lon)
        c = coords_list[0]
        return (float(c[1]), float(c[0]))
    except Exception:
        return None


def get_verified_or_snapped_hospital_coords(hospital_name: str, city: str = "Kochi") -> Optional[tuple[float, float]]:
    """
    Return [lat, lon] for routing: from verified store (snapped), or fetch from Google Places and snap.
    Call this for origin/destination when the location is a hospital; never use Mapbox POI for hospitals.
    """
    verified = load_verified_hospitals()
    if hospital_name in verified:
        h = verified[hospital_name]
        return (h.snapped_lat, h.snapped_lon)
    # Fetch from Google Places and snap
    result = fetch_hospital_coords_google_places(hospital_name, city=city)
    if not result:
        return None
    lat, lon, place_id, address = result
    snapped = snap_to_drivable_road(lat, lon)
    if snapped:
        s_lat, s_lon = snapped
    else:
        s_lat, s_lon = lat, lon
    return (s_lat, s_lon)


# ---------------------------------------------------------------------------
# 4. Route validation – geometry continuity and destination reach
# ---------------------------------------------------------------------------
def haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Approximate distance in meters between two WGS84 points."""
    R = 6371000
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2) ** 2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return R * c


def validate_route_geometry(
    coords: list[list[float]],
    dest_lat: float,
    dest_lon: float,
    max_jump_m: float = MAX_GEOMETRY_JUMP_METERS,
    dest_tolerance_m: float = DESTINATION_REACHED_TOLERANCE_M,
) -> tuple[bool, Optional[str]]:
    """
    Validate route polyline for ambulance use: no teleport jumps, and route reaches destination.
    Returns (is_valid, rejection_reason). rejection_reason is None when valid.
    """
    if not coords or len(coords) < 2:
        return False, "insufficient_geometry"
    for i in range(1, len(coords)):
        a, b = coords[i - 1], coords[i]
        if len(a) < 2 or len(b) < 2:
            return False, "malformed_coordinates"
        jump = haversine_meters(a[0], a[1], b[0], b[1])
        if jump > max_jump_m:
            return False, f"geometry_discontinuity_{jump:.0f}m"
    last = coords[-1]
    dist_to_dest = haversine_meters(last[0], last[1], dest_lat, dest_lon)
    if dist_to_dest > dest_tolerance_m:
        return False, f"destination_not_reached_{dist_to_dest:.0f}m"
    return True, None


# ---------------------------------------------------------------------------
# 5. Alternate route filtering – reject low-quality or invalid alternates
# ---------------------------------------------------------------------------
def filter_alternate_routes(
    primary_route: dict,
    alternate_candidates: list[dict],
    dest_lat: float,
    dest_lon: float,
    min_distance_ratio: float = MIN_ALTERNATE_DISTANCE_RATIO,
) -> list[dict]:
    """
    Validate alternates and mark each with rejection_reason if discarded. Reject if:
    - Distance < 70% of primary (suspicious shortcut / broken segment).
    - Geometry has discontinuities > 50m.
    - Route does not reach destination.
    Returns all candidates (accepted and rejected) with rejection_reason set; accepted have rejection_reason None.
    """
    primary_dist_km = primary_route.get("distance_km") or primary_route.get("dist") or 0
    if primary_dist_km <= 0:
        primary_dist_km = 1e-6
    result = []
    for cand in alternate_candidates:
        coords = cand.get("geometry") or cand.get("coords") or []
        dist_km = cand.get("distance_km") or cand.get("dist") or 0
        ratio = dist_km / primary_dist_km if primary_dist_km else 0
        if ratio < min_distance_ratio:
            cand["rejection_reason"] = f"distance_too_short_ratio_{ratio:.2f}"
            result.append(cand)
            continue
        valid, reason = validate_route_geometry(coords, dest_lat, dest_lon)
        if not valid:
            cand["rejection_reason"] = reason
            result.append(cand)
            continue
        cand["rejection_reason"] = None
        result.append(cand)
    return result


# ---------------------------------------------------------------------------
# 6. ETA correction – green corridor savings and congestion penalty
# ---------------------------------------------------------------------------
def correct_eta_minutes(
    mapbox_eta_minutes: float,
    green_corridor_savings_sec: float = GREEN_CORRIDOR_SAVINGS_SEC,
    congestion_penalty_sec: float = CONGESTION_PENALTY_SEC,
) -> float:
    """
    Start with Mapbox ETA, subtract green corridor signal priority savings, add penalty for unexpected stops.
    In production, green_corridor_savings could be dynamic (e.g. from V2X); congestion from real-time events.
    """
    eta_sec = max(0, mapbox_eta_minutes * 60.0 - green_corridor_savings_sec + congestion_penalty_sec)
    return max(1, round(eta_sec / 60.0, 1))


# ---------------------------------------------------------------------------
# 7. Mapbox Directions – fetch up to 3 routes (1 primary + 2 alternates)
# ---------------------------------------------------------------------------
def _coords_from(x: Any) -> tuple[Optional[float], Optional[float]]:
    """Extract (lat, lon) from list, dict with lat/lon keys, or (lat, lon) tuple."""
    if isinstance(x, (list, tuple)) and len(x) >= 2:
        return float(x[0]), float(x[1])
    if isinstance(x, dict):
        lat = x.get("lat") or x.get("latitude")
        lon = x.get("lon") or x.get("longitude") or x.get("lng")
        if lat is not None and lon is not None:
            return float(lat), float(lon)
    return None, None


def fetch_mapbox_directions_ambulance(
    start_lat: float,
    start_lon: float,
    end_lat: float,
    end_lon: float,
    max_routes: int = 3,
) -> list[dict]:
    """
    Call Mapbox Directions API with alternatives=true. Returns raw route list (geometry as GeoJSON coords).
    Does not validate or filter; that is done in get_ambulance_routes.
    """
    if not _mapbox_configured():
        return []
    try:
        coords_param = f"{start_lon},{start_lat};{end_lon},{end_lat}"
        url = f"https://api.mapbox.com/directions/v5/mapbox/driving-traffic/{coords_param}"
        params = {
            "geometries": "geojson",
            "overview": "full",
            "alternatives": "true",
            "access_token": MAPBOX_ACCESS_TOKEN,
        }
        r = requests.get(url, params=params, timeout=15)
        if not r.ok:
            return []
        data = r.json()
        if data.get("code") != "Ok":
            return []
        routes = data.get("routes", [])[:max_routes]
        out = []
        for route in routes:
            geom = route.get("geometry", {})
            coords_geojson = geom.get("coordinates") or []
            # GeoJSON is [lon, lat]; we store as [lat, lon] for consistency with rest of app
            coords = [[float(c[1]), float(c[0])] for c in coords_geojson if len(c) >= 2]
            duration_sec = route.get("duration") or 0
            dist_m = route.get("distance") or 0
            dist_km = dist_m / 1000.0
            eta_min = max(1, round(duration_sec / 60.0)) if duration_sec else max(1, round(dist_km * 60 / 40))
            out.append({
                "geometry": coords,
                "coords": coords,
                "distance_km": round(dist_km, 2),
                "dist": round(dist_km, 1),
                "duration_sec": duration_sec,
                "eta_minutes_raw": eta_min,
                "eta": eta_min,
            })
        return out
    except Exception:
        return []


# ---------------------------------------------------------------------------
# 7b. Ambulance-safe routing: road priority and re-routing
# ---------------------------------------------------------------------------
# Mapbox Directions does not expose road class (trunk/primary/secondary) per segment in the response.
# In production, prioritising trunk/primary and avoiding narrow residential/school zones would require:
# - Custom routing engine (e.g. OSRM with custom profile excluding service/living_street), or
# - Post-processing route geometry against a road-class layer. Here we rely on driving-traffic profile
#   (prefers main roads) and validation (discontinuity, destination reach) to avoid bad routes.
def get_ambulance_routes_reroute(
    current_position: Any,
    destination: Any,
    dest_is_hospital: bool = False,
    hospital_city: str = "Kochi",
    **kwargs: Any,
) -> dict:
    """
    Dynamic re-routing when congestion or signal blockage is detected. Same as get_ambulance_routes
    with origin = current_position (ambulance location). Call periodically or on congestion event.
    """
    return get_ambulance_routes(
        current_position,
        destination,
        origin_is_hospital=False,
        dest_is_hospital=dest_is_hospital,
        hospital_city=hospital_city,
        **kwargs,
    )


# ---------------------------------------------------------------------------
# 8. Main API – structured ambulance routes with validation and ETA correction
# ---------------------------------------------------------------------------
def get_ambulance_routes(
    origin: Any,
    destination: Any,
    origin_is_hospital: bool = False,
    dest_is_hospital: bool = False,
    hospital_city: str = "Kochi",
    max_routes: int = 3,
    green_corridor_savings_sec: float = GREEN_CORRIDOR_SAVINGS_SEC,
    congestion_penalty_sec: float = CONGESTION_PENALTY_SEC,
) -> dict:
    """
    Return structured JSON for ambulance routing:
    - Uses Google Places + road snapping for hospital endpoints (never Mapbox POI).
    - Mapbox Directions for routing; max 3 routes (1 primary + 2 alternates).
    - Validates geometry (no jumps > 50m, reaches destination).
    - Rejects alternates with distance < 70% of primary.
    - Applies ETA correction (green corridor, congestion).
    """
    start_lat, start_lon = _coords_from(origin)
    end_lat, end_lon = _coords_from(destination)

    # Resolve hospital coordinates from Google Places + snap (do not use Mapbox POI)
    if origin_is_hospital and isinstance(origin, str):
        coords = get_verified_or_snapped_hospital_coords(origin, city=hospital_city)
        if coords:
            start_lat, start_lon = coords
    if dest_is_hospital and isinstance(destination, str):
        coords = get_verified_or_snapped_hospital_coords(destination, city=hospital_city)
        if coords:
            end_lat, end_lon = coords

    if start_lat is None or start_lon is None or end_lat is None or end_lon is None:
        return {
            "ok": False,
            "error": "invalid_origin_or_destination",
            "routes": [],
        }

    raw_routes = fetch_mapbox_directions_ambulance(start_lat, start_lon, end_lat, end_lon, max_routes=max_routes)
    if not raw_routes:
        return {
            "ok": False,
            "error": "no_routes_from_mapbox",
            "routes": [],
        }

    primary = raw_routes[0]
    primary_coords = primary.get("geometry") or primary.get("coords") or []
    valid_primary, primary_reason = validate_route_geometry(primary_coords, end_lat, end_lon)
    if not valid_primary:
        return {
            "ok": False,
            "error": f"primary_route_invalid_{primary_reason}",
            "routes": [],
        }

    # Build primary route output with corrected ETA
    primary_dist = primary.get("distance_km") or primary.get("dist") or 0
    primary_eta_raw = primary.get("eta_minutes_raw") or primary.get("eta") or 0
    corrected_eta_primary = correct_eta_minutes(primary_eta_raw, green_corridor_savings_sec, congestion_penalty_sec)

    routes_out = [
        {
            "route_type": "primary",
            "distance_km": primary_dist,
            "distance": primary_dist,
            "eta_minutes_raw": primary_eta_raw,
            "corrected_eta": corrected_eta_primary,
            "geometry": primary_coords,
            "rejection_reason": None,
        }
    ]

    # Validate and add alternates (all returned; rejected have rejection_reason set)
    alternates = filter_alternate_routes(
        {"distance_km": primary_dist, "dist": primary_dist},
        raw_routes[1:],
        end_lat,
        end_lon,
        min_distance_ratio=MIN_ALTERNATE_DISTANCE_RATIO,
    )
    for alt in alternates[: max_routes - 1]:
        if alt.get("rejection_reason"):
            routes_out.append({
                "route_type": "alternate",
                "distance_km": alt.get("distance_km") or alt.get("dist"),
                "corrected_eta": None,
                "geometry": alt.get("geometry") or alt.get("coords"),
                "rejection_reason": alt.get("rejection_reason"),
            })
        else:
            eta_raw = alt.get("eta_minutes_raw") or alt.get("eta") or 0
            routes_out.append({
                "route_type": "alternate",
                "distance_km": alt.get("distance_km") or alt.get("dist"),
                "eta_minutes_raw": eta_raw,
                "corrected_eta": correct_eta_minutes(eta_raw, green_corridor_savings_sec, congestion_penalty_sec),
                "geometry": alt.get("geometry") or alt.get("coords"),
                "rejection_reason": None,
            })

    return {
        "ok": True,
        "origin": [start_lat, start_lon],
        "destination": [end_lat, end_lon],
        "routes": routes_out,
    }


# ---------------------------------------------------------------------------
# 9. Helper: Register a hospital in verified store (Google Places + snap)
# ---------------------------------------------------------------------------
def verify_and_store_hospital(hospital_name: str, city: str = "Kochi") -> Optional[VerifiedHospital]:
    """
    Fetch hospital from Google Places, snap to road, and append to verified_hospitals.json.
    Call during onboarding or periodic refresh. Returns VerifiedHospital or None.
    """
    result = fetch_hospital_coords_google_places(hospital_name, city=city)
    if not result:
        return None
    lat, lon, place_id, address = result
    snapped = snap_to_drivable_road(lat, lon)
    s_lat, s_lon = snapped if snapped else (lat, lon)
    from datetime import datetime
    h = VerifiedHospital(
        place_id=place_id,
        name=hospital_name,
        emergency_gate_lat=lat,
        emergency_gate_lon=lon,
        snapped_lat=s_lat,
        snapped_lon=s_lon,
        address=address,
        verified_at_iso=datetime.utcnow().isoformat() + "Z",
        source="google_places",
    )
    all_h = list(load_verified_hospitals().values())
    # Dedupe by place_id
    by_id = {x.place_id: x for x in all_h}
    by_id[h.place_id] = h
    save_verified_hospitals(list(by_id.values()))
    return h
