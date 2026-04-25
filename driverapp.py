import streamlit as st
import pandas as pd
import db
import datetime
import time
import random
import requests
import html
import sys
import os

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
                self.km = m / 1000.0

        return _D(meters)

# ==========================================
# 0. MOBILE CONFIGURATION
# ==========================================
st.set_page_config(
    page_title="TITAN DRIVER OS",
    page_icon="🚑",
    layout="centered",
    initial_sidebar_state="collapsed"
)

# SHARED DATABASE (MUST MATCH SERVER — same path as App.py)
_APP_DIR = os.path.dirname(os.path.abspath(__file__))
if _APP_DIR not in sys.path:
    sys.path.insert(0, _APP_DIR)
# Load Streamlit secrets into env so shared_utils sees MAPBOX_ACCESS_TOKEN
try:
    if hasattr(st, "secrets") and st.secrets:
        for key in ("MAPBOX_ACCESS_TOKEN", "MAPBOX_API_KEY"):
            if key not in os.environ and key in st.secrets:
                os.environ[key] = str(st.secrets[key])
except Exception:
    pass
from shared_utils import fetch_route_alternatives_4, distance_km, hash_password, verify_password, calculate_co2_savings, get_mission_expiry_sec, parse_eta_from_message, get_map_center_and_zoom, get_map_bounds, densify_route_coords, fetch_eta_minutes, next_intersection_along_route, SENSORS_GRID, _mapbox_configured, MAPBOX_ACCESS_TOKEN, DEFAULT_MAPBOX_STYLE
try:
    from shared_utils import HERE_API_KEY
except ImportError:
    HERE_API_KEY = ""
from map_pydeck import build_route_map
try:
    import realtime_client as _rc
except ImportError:
    _rc = None
try:
    from shared_utils import HOSPITALS, DEFAULT_MAP_CENTER, HOSPITAL_NAMES_CANONICAL
except ImportError:
    DEFAULT_MAP_CENTER = [9.9734, 76.2818]  # Central Kochi when shared_utils missing
    HOSPITAL_NAMES_CANONICAL = []
    MISSION_EXPIRY_SEC = 1800
    # Fallback: same keys as shared_utils._HOSPITALS_BASE so mission names match
    HOSPITALS = {
        "Aster Medcity (Cheranelloor)": [10.0441, 76.2779], "Amrita Institute of Medical Sciences (Edappally)": [10.0326, 76.2925],
        "Rajagiri Hospital (Aluva)": [10.0879, 76.3883], "Medical Trust Hospital (MG Road, Ernakulam)": [10.0085, 76.2842],
        "Lisie Hospital (Kaloor)": [9.9884, 76.2880], "General Hospital Ernakulam (Hospital Road)": [9.9965, 76.2795],
        "VPS Lakeshore Hospital (Nettoor)": [9.9191, 76.3191], "Renai Medicity (Palarivattom)": [10.0100, 76.3126],
        "Sunrise Hospital (Kakkanad)": [10.0252, 76.3389], "Apollo Adlux Hospital (Karukutty)": [10.2397, 76.3725],
        "Lourdes Hospital (Pachalam)": [10.0067, 76.2774], "PVS Memorial Hospital (Kaloor)": [9.9700, 76.2990],
        "Specialists' Hospital (Ernakulam North)": [9.9905, 76.2860], "EMC - Ernakulam Medical Centre (Palarivattom)": [10.0060, 76.3030],
        "Kinder Hospital (Kalamassery)": [10.0632, 76.3187], "Gautham Hospital (Panayapilly)": [9.9469, 76.2560],
        "Sree Sudheendra Medical Mission (Chittoor Road)": [9.9849, 76.2833], "Sree Sudheendra (Kacheripady)": [9.9849, 76.2833],
        "Vijaya Institute of Medical Sciences (Kadavanthra)": [9.9701, 76.2991], "Cimar Cochin Hospital (Cheranelloor)": [10.0515, 76.2967],
        "Lakshmi Hospital (Panayapilly)": [9.9479, 76.2559], "Welcare Hospital (Vyttila)": [9.9675, 76.3095],
        "City Hospital (MG Road, Shenoys)": [9.9812, 76.2835], "Silverline Hospital (Kadavanthra)": [9.9654, 76.3004],
        "Kusumagiri Mental Healthcare Centre (Kakkanad)": [10.0180, 76.3400], "MAJ Hospital (Edappally)": [10.0213, 76.3080],
        "Carmel Hospital (Aluva)": [10.0906, 76.3621], "Najath Hospital (Aluva)": [10.1110, 76.3516],
        "Don Bosco Hospital (North Paravur)": [10.1280, 76.2380], "Mattancherry Government Hospital": [9.9480, 76.2520],
        "Fort Kochi Taluk Hospital": [9.9645, 76.2415], "Samaritan Hospital (Aluva)": [10.0875, 76.3885],
        "Cimar Mom's Hospital (Cheranelloor)": [10.0513, 76.2963], "Al Shifa Hospital (Kacheripady)": [9.9787, 76.2867],
        "PNVM Hospital and Research Centre (Kacherippady)": [9.9860, 76.2814],
    }
    HOSPITAL_NAMES_CANONICAL = sorted(HOSPITALS.keys())

@st.cache_data(ttl=120)
def _cached_route_alternatives_4(_start, _end):
    """Cached routes 2 min to reduce refetches and buffering."""
    try:
        return fetch_route_alternatives_4(_start, _end)
    except Exception:
        return []

# Database via db.py (SQLite local / PostgreSQL when DATABASE_URL set)

# HOSPITALS from shared_utils (single source of truth)

st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Orbitron:wght@400;500;600;700;900&family=JetBrains+Mono:wght@400;600&family=Exo+2:wght@400;500;600;700&family=Rajdhani:wght@300;400;500;600;700&display=swap');
    
    @keyframes gradientShift { 0%, 100% { opacity: 0.3; } 50% { opacity: 0.6; } }
    @keyframes pulse-glow {
        0%, 100% { box-shadow: 0 0 20px rgba(0,245,255,0.3), 0 0 40px rgba(0,245,255,0.1); }
        50% { box-shadow: 0 0 30px rgba(0,245,255,0.6), 0 0 60px rgba(0,245,255,0.3); }
    }
    @keyframes shimmer {
        0% { transform: translateX(-100%); }
        100% { transform: translateX(100%); }
    }
    
    .stApp { 
        background: #050508 !important;
        background-image: 
            radial-gradient(ellipse 80% 50% at 50% -20%, rgba(0,245,255,0.12), transparent),
            radial-gradient(ellipse 60% 40% at 100% 50%, rgba(255,0,255,0.08), transparent),
            radial-gradient(ellipse 60% 40% at 0% 80%, rgba(0,245,255,0.06), transparent),
            radial-gradient(white, rgba(255,255,255,.15) 1px, transparent 2px) !important;
        background-size: 100% 100%, 100% 100%, 100% 100%, 350px 350px !important;
        background-position: 0 0, 0 0, 0 0, 0 0 !important;
        color: #e8e8f0 !important;
    }
    
    #MainMenu, footer, header { visibility: hidden; }
    .stDeployButton { display: none; }
    
    .block-container { padding-top: 1rem !important; padding-bottom: 1.5rem !important; max-width: 720px !important; margin: 0 auto !important; }
    .stTabs [data-baseweb="tab-list"] { 
        gap: 6px !important; background: rgba(8,8,16,0.95) !important; padding: 6px !important; 
        border-radius: 16px !important; border: 1.5px solid rgba(0,245,255,0.3) !important;
        box-shadow: 0 4px 24px rgba(0,0,0,0.5), inset 0 2px 8px rgba(0,0,0,0.3), 0 0 20px rgba(0,245,255,0.1) !important;
        backdrop-filter: blur(16px) saturate(180%) !important;
    }
    .stTabs [data-baseweb="tab"] { 
        padding: 10px 16px !important; font-size: 12px !important; 
        font-family: 'Orbitron' !important; font-weight: 600 !important; 
        border-radius: 12px !important; transition: all 0.3s ease !important;
    }
    .stTabs [aria-selected="true"] { 
        background: linear-gradient(135deg, rgba(0,245,255,0.28), rgba(255,0,255,0.15)) !important; 
        color: #00f5ff !important; border: 1.5px solid rgba(0,245,255,0.45) !important;
        box-shadow: 0 0 18px rgba(0,245,255,0.2), inset 0 1px 0 rgba(255,255,255,0.1) !important;
    }
    
    /* ADVANCED FLOATING HEADER */
    .mobile-header {
        background: linear-gradient(135deg, rgba(8,8,16,0.95), rgba(4,4,12,0.98));
        backdrop-filter: blur(24px) saturate(180%); -webkit-backdrop-filter: blur(24px);
        padding: 22px 26px;
        display: flex; justify-content: space-between; align-items: center;
        margin-bottom: 22px;
        border: 1.5px solid rgba(0,245,255,0.4);
        border-radius: 18px;
        box-shadow: 0 8px 32px rgba(0,0,0,0.6), 0 0 50px rgba(0,245,255,0.12), inset 0 1px 0 rgba(255,255,255,0.08), 0 0 0 1px rgba(255,255,255,0.05);
        position: relative;
        overflow: hidden;
    }
    .mobile-header::before {
        content: ""; position: absolute; top: 0; left: -100%; width: 100%; height: 100%;
        background: linear-gradient(90deg, transparent, rgba(255,255,255,0.05), transparent);
        animation: shimmer 3s infinite;
    }
    
    /* ADVANCED SPEEDOMETER */
    .speed-circle {
        width: 200px; height: 200px; border-radius: 50%;
        margin: 0 auto; display: flex; flex-direction: column; justify-content: center; align-items: center;
        background: linear-gradient(145deg, rgba(8,8,16,0.8), rgba(4,4,12,0.9));
        border: 2.5px solid rgba(0,245,255,0.6);
        box-shadow: 0 12px 40px rgba(0,0,0,0.6), 0 0 80px rgba(0,245,255,0.2), inset 0 0 80px rgba(0,245,255,0.05), 0 0 0 1px rgba(255,255,255,0.05);
        border-radius: 50%;
        animation: pulse-glow 3s ease-in-out infinite;
        position: relative;
    }
    .speed-circle::before {
        content: ""; position: absolute; top: -2px; left: -2px; right: -2px; bottom: -2px;
        border-radius: 50%; border: 2px solid rgba(0,245,255,0.3);
        animation: rotate 4s linear infinite;
    }
    @keyframes rotate { from { transform: rotate(0deg); } to { transform: rotate(360deg); } }
    .speed-val { font-family: 'Orbitron'; font-size: 54px; font-weight: 900; color: #00f5ff; line-height: 1; letter-spacing: -2px; text-shadow: 0 0 40px rgba(0,245,255,0.8), 0 0 80px rgba(0,245,255,0.4); }
    .speed-unit { font-family: 'JetBrains Mono'; font-size: 10px; color: rgba(0,245,255,0.7); letter-spacing: 4px; margin-top: 6px; font-weight: 600; }
    
    /* ADVANCED WIDGET CARDS */
    .widget-box { 
        background: linear-gradient(145deg, rgba(8,8,16,0.85), rgba(4,4,12,0.9));
        backdrop-filter: blur(16px) saturate(180%);
        border-radius: 18px;
        padding: 20px;
        text-align: center;
        border: 1.5px solid rgba(0,245,255,0.3);
        box-shadow: 0 8px 28px rgba(0,0,0,0.5), 0 0 30px rgba(0,245,255,0.08), inset 0 1px 0 rgba(255,255,255,0.06), 0 0 0 1px rgba(255,255,255,0.03);
        transition: all 0.4s cubic-bezier(0.4,0,0.2,1);
        position: relative;
        overflow: hidden;
    }
    .widget-box::before {
        content: ""; position: absolute; top: 0; left: 0; width: 100%; height: 100%;
        background: linear-gradient(135deg, rgba(0,245,255,0.1), transparent);
        opacity: 0; transition: opacity 0.4s ease;
    }
    .widget-box:hover::before { opacity: 1; }
    .widget-box:hover { 
        border-color: rgba(0,245,255,0.45); 
        box-shadow: 0 10px 28px rgba(0,0,0,0.5), 0 0 24px rgba(0,245,255,0.12), inset 0 1px 0 rgba(255,255,255,0.08); 
    }
    .w-title { color: rgba(0,245,255,0.8); font-size: 10px; letter-spacing: 3px; text-transform: uppercase; font-family: 'JetBrains Mono'; font-weight: 700; }
    .w-val { color: #00f5ff; font-size: 24px; font-family: 'Orbitron'; font-weight: 900; margin-top: 8px; text-shadow: 0 0 30px rgba(0,245,255,0.5); }
    
    /* Buttons: light touch only — avoid width 100% / heavy transforms (breaks columns & piles layout) */
    .stButton > button {
        min-height: 44px !important;
        border-radius: 12px !important;
        font-family: 'Exo 2', sans-serif !important;
        font-size: 14px !important;
        font-weight: 600 !important;
        background: rgba(12,14,22,0.92) !important;
        color: #e8e8f0 !important;
        border: 1px solid rgba(0,245,255,0.35) !important;
        transition: border-color 0.2s ease, box-shadow 0.2s ease !important;
    }
    .stButton > button:hover {
        border-color: rgba(0,245,255,0.55) !important;
        box-shadow: 0 0 16px rgba(0,245,255,0.15) !important;
    }
    
    /* ADVANCED ROUTE CARDS */
    .route-card {
        background: linear-gradient(145deg, rgba(8,8,16,0.85), rgba(4,4,12,0.9));
        backdrop-filter: blur(16px) saturate(180%);
        border-left: 4px solid rgba(0,245,255,0.4);
        padding: 20px; margin-bottom: 16px; border-radius: 18px;
        border: 1.5px solid rgba(0,245,255,0.2);
        box-shadow: 0 8px 28px rgba(0,0,0,0.5), inset 0 1px 0 rgba(255,255,255,0.04), 0 0 0 1px rgba(255,255,255,0.03);
        transition: all 0.4s cubic-bezier(0.4,0,0.2,1);
        position: relative;
    }
    .route-card:hover { 
        transform: translateY(-4px) scale(1.01); 
        box-shadow: 0 16px 40px rgba(0,0,0,0.6), 0 0 40px rgba(0,245,255,0.15), inset 0 1px 0 rgba(255,255,255,0.08); 
    }
    .route-card-best {
        border-left: 4px solid #00f5ff;
        border-color: rgba(0,245,255,0.5);
        box-shadow: 0 8px 32px rgba(0,0,0,0.5), 0 0 50px rgba(0,245,255,0.2), inset 0 1px 0 rgba(255,255,255,0.08);
        animation: pulse-glow 3s ease-in-out infinite;
    }
    
    /* ADVANCED MISSION ALERT */
    .mission-alert {
        background: linear-gradient(135deg, rgba(8,8,16,0.95), rgba(4,4,12,0.98));
        backdrop-filter: blur(24px) saturate(180%);
        border: 2px solid rgba(255,0,255,0.5);
        border-radius: 22px;
        padding: 32px 28px;
        margin: 28px 0;
        box-shadow: 0 16px 48px rgba(0,0,0,0.6), 0 0 80px rgba(255,0,255,0.2), inset 0 1px 0 rgba(255,255,255,0.08), 0 0 0 1px rgba(255,255,255,0.05);
        animation: cyber-pulse 2.5s ease-in-out infinite;
        position: relative;
        overflow: hidden;
    }
    .mission-alert::before {
        content: ""; position: absolute; top: 0; left: -100%; width: 100%; height: 100%;
        background: linear-gradient(90deg, transparent, rgba(255,0,255,0.1), transparent);
        animation: shimmer 3s infinite;
    }
    @keyframes cyber-pulse { 
        0%, 100% { box-shadow: 0 16px 48px rgba(0,0,0,0.6), 0 0 80px rgba(255,0,255,0.2), inset 0 1px 0 rgba(255,255,255,0.08); } 
        50% { box-shadow: 0 16px 48px rgba(0,0,0,0.6), 0 0 100px rgba(255,0,255,0.35), inset 0 1px 0 rgba(255,255,255,0.12); } 
    }
    
    /* ADVANCED INPUT FIELDS */
    .stTextInput > div > div > input, .stTextArea > div > div > textarea { 
        background: rgba(8,8,16,0.9) !important; 
        border-radius: 14px !important;
        border: 1.5px solid rgba(0,245,255,0.3) !important; 
        padding: 14px 18px !important;
        font-family: 'Rajdhani' !important;
        color: #e8e8f0 !important;
        transition: all 0.3s ease !important;
        box-shadow: inset 0 2px 8px rgba(0,0,0,0.3), 0 0 0 1px rgba(255,255,255,0.03) !important;
    }
    .stTextInput > div > div > input:focus, .stTextArea > div > div > textarea:focus { 
        border-color: rgba(0,245,255,0.7) !important; 
        box-shadow: 0 0 0 3px rgba(0,245,255,0.2), 0 0 25px rgba(0,245,255,0.3) !important; 
        background: rgba(12,12,24,0.95) !important;
    }
    
    /* ADVANCED FORM SUBMIT */
    [data-testid="stFormSubmitButton"] button { 
        background: linear-gradient(135deg, rgba(0,245,255,0.25), rgba(255,0,255,0.15)) !important;
        color: #00f5ff !important; font-weight: 700 !important; font-family: 'Orbitron' !important;
        border: 1.5px solid rgba(0,245,255,0.5) !important; border-radius: 14px !important;
        box-shadow: 0 4px 20px rgba(0,245,255,0.3), inset 0 1px 0 rgba(255,255,255,0.1), 0 0 20px rgba(0,245,255,0.15) !important;
        transition: all 0.35s cubic-bezier(0.4,0,0.2,1) !important;
    }
    [data-testid="stFormSubmitButton"] button:hover { 
        box-shadow: 0 8px 32px rgba(0,245,255,0.5), inset 0 1px 0 rgba(255,255,255,0.15), 0 0 40px rgba(0,245,255,0.3) !important; 
        transform: translateY(-3px) scale(1.02) !important;
    }
    
    /* ADVANCED FLOATING CARD */
    .float-card { 
        background: linear-gradient(145deg, rgba(8,8,16,0.85), rgba(4,4,12,0.9)); 
        backdrop-filter: blur(16px) saturate(180%);
        border: 1.5px solid rgba(0,245,255,0.3); border-radius: 18px;
        box-shadow: 0 8px 28px rgba(0,0,0,0.5), inset 0 1px 0 rgba(255,255,255,0.04), 0 0 0 1px rgba(255,255,255,0.03);
        padding: 24px; margin-bottom: 20px;
        transition: all 0.4s cubic-bezier(0.4,0,0.2,1);
        position: relative;
    }
    .float-card::before {
        content: ""; position: absolute; top: 0; left: 0; width: 100%; height: 100%;
        background: linear-gradient(135deg, rgba(0,245,255,0.1), transparent);
        opacity: 0; transition: opacity 0.4s ease;
        border-radius: 18px;
    }
    .float-card:hover::before { opacity: 1; }
    .float-card:hover {
        transform: translateY(-6px) scale(1.01);
        box-shadow: 0 16px 40px rgba(0,0,0,0.6), 0 0 40px rgba(0,245,255,0.15), inset 0 1px 0 rgba(255,255,255,0.08);
    }

    /* MISSION TAB POLISH */
    .mission-shell {
        background: linear-gradient(135deg, rgba(8,12,20,0.82), rgba(6,8,16,0.88));
        border: 1px solid rgba(0,245,255,0.22);
        border-radius: 18px;
        padding: 18px 18px 14px;
        margin-bottom: 16px;
        box-shadow: 0 10px 30px rgba(0,0,0,0.45), inset 0 1px 0 rgba(255,255,255,0.04);
    }
    .mission-shell .title {
        color: #00f5ff;
        font-size: 20px;
        font-weight: 800;
        font-family: 'Orbitron', sans-serif;
        letter-spacing: 1.2px;
        margin-bottom: 6px;
    }
    .mission-shell .sub {
        color: rgba(0,245,255,0.75);
        font-size: 12.5px;
        font-family: 'Exo 2', sans-serif;
    }
    .mission-side-card {
        background: linear-gradient(145deg, rgba(10,14,24,0.88), rgba(8,10,18,0.9));
        border: 1px solid rgba(0,245,255,0.18);
        border-radius: 14px;
        padding: 12px 12px;
        margin-bottom: 10px;
    }
    .mission-side-card .k { color: #8ea3b6; font-size: 10px; letter-spacing: .8px; text-transform: uppercase; }
    .mission-side-card .v { color: #e8eef6; font-size: 13px; font-weight: 700; margin-top: 2px; line-height: 1.3; }
    .mission-badge {
        display:inline-block; padding:3px 8px; border-radius:999px;
        border:1px solid rgba(0,245,255,0.35); background:rgba(0,245,255,0.12);
        color:#00f5ff; font-size:10px; font-weight:700; margin-left:6px;
    }
    
    /* ADVANCED SCROLLBAR */
    ::-webkit-scrollbar { width: 10px; height: 10px; }
    ::-webkit-scrollbar-track { background: rgba(8,8,16,0.5); }
    ::-webkit-scrollbar-thumb {
        background: linear-gradient(180deg, rgba(0,245,255,0.9), rgba(0,245,255,0.6));
        border-radius: 5px;
        border: 2px solid rgba(8,8,16,0.5);
    }
    ::-webkit-scrollbar-thumb:hover { background: rgba(0,245,255,1); }
</style>
""", unsafe_allow_html=True)

# ==========================================
# 2. LOGIC ENGINE
# ==========================================
if 'driver_id' not in st.session_state: st.session_state.driver_id = "UNIT-07"
if 'gps_lat' not in st.session_state: st.session_state.gps_lat = DEFAULT_MAP_CENTER[0]
if 'gps_lon' not in st.session_state: st.session_state.gps_lon = DEFAULT_MAP_CENTER[1]
if 'status' not in st.session_state: st.session_state.status = "IDLE"
if 'active_org' not in st.session_state: st.session_state.active_org = None
if 'active_dst' not in st.session_state: st.session_state.active_dst = None
if 'shift_start' not in st.session_state: st.session_state.shift_start = time.time()
if 'active_mission_id' not in st.session_state: st.session_state.active_mission_id = None
if 'driver_authenticated' not in st.session_state: st.session_state.driver_authenticated = False
if 'driver_username' not in st.session_state: st.session_state.driver_username = ""
if 'selected_route_id' not in st.session_state: st.session_state.selected_route_id = 0
if 'clearance_status' not in st.session_state: st.session_state.clearance_status = None  # PENDING / GRANTED / DENIED
if 'route_selection_pending' not in st.session_state: st.session_state.route_selection_pending = False
if 'route_alternatives' not in st.session_state: st.session_state.route_alternatives = []  # 4 routes after accept
if 'manual_route_alternatives' not in st.session_state: st.session_state.manual_route_alternatives = []  # 4 routes for manual trip
if 'manual_route_org' not in st.session_state: st.session_state.manual_route_org = None
if 'manual_route_dst' not in st.session_state: st.session_state.manual_route_dst = None
if 'auto_pilot_active' not in st.session_state: st.session_state.auto_pilot_active = False
if 'auth_tab' not in st.session_state: st.session_state.auth_tab = "Login"  # Login | Sign Up
if 'availability' not in st.session_state: st.session_state.availability = "ACTIVE"  # ACTIVE | BREAK | INACTIVE
if 'status_set_on_login' not in st.session_state: st.session_state.status_set_on_login = False
if 'declined_missions' not in st.session_state: st.session_state.declined_missions = set()
if 'last_poll_mission_id' not in st.session_state: st.session_state.last_poll_mission_id = None
if 'pending_end_trip' not in st.session_state: st.session_state.pending_end_trip = False
if 'pending_decline_mid' not in st.session_state: st.session_state.pending_decline_mid = None
if 'favourite_hospitals' not in st.session_state: st.session_state.favourite_hospitals = []
if 'last_seen_hq_message_id' not in st.session_state: st.session_state.last_seen_hq_message_id = 0
if 'toast_shown_for_mission' not in st.session_state: st.session_state.toast_shown_for_mission = None
if 'resource_alerted_full_for' not in st.session_state: st.session_state.resource_alerted_full_for = None
if 'driving_mode' not in st.session_state:
    st.session_state.driving_mode = False

# MUST run before any DB access (including restore) - uses shared db.py
db.init_db(hash_password)


def get_hospital_resources_map():
    """Return {hospital_name: {icu_beds_available, casualty_beds_available, er_status, last_updated}} from shared DB."""
    out = {}
    try:
        conn = db.get_conn()
        rows = conn.execute(
            "SELECT hospital_name, icu_beds_available, casualty_beds_available, er_status, last_updated FROM hospitals"
        ).fetchall()
        conn.close()
        for r in rows or []:
            out[str(r[0])] = {
                "icu_beds_available": int(r[1] or 0),
                "casualty_beds_available": int(r[2] or 0),
                "er_status": str(r[3] or "Normal"),
                "last_updated": r[4],
            }
    except Exception:
        return {}
    return out


def _build_hospital_resource_rows():
    """Sorted hospital rows for the driver tab (uses session GPS). No Streamlit widgets."""
    data = get_hospital_resources_map()
    hq_capacity = bool(data)

    def _row_inner(hname, info):
        icu = int(info.get("icu_beds_available", 0) or 0)
        casualty = int(info.get("casualty_beds_available", 0) or 0)
        er = str(info.get("er_status", "Normal"))
        coords = HOSPITALS.get(hname)
        eta = None
        km = None
        lat, lon = st.session_state.get("gps_lat"), st.session_state.get("gps_lon")
        if coords is not None and lat is not None and lon is not None:
            try:
                km = round(float(distance_km(lat, lon, coords[0], coords[1])), 1)
            except Exception:
                km = None
            try:
                eta = fetch_eta_minutes((lat, lon), coords)
            except Exception:
                eta = None
        if eta is None:
            eta = 999
        if hq_capacity:
            penalty = max(0, 14 - icu) + max(0, 18 - casualty) + (100 if er.upper() == "FULL" else 8 if er.upper() == "BUSY" else 0)
            score = (float(eta) * 0.6) + (float(penalty) * 0.4)
            blocked = er.upper() == "FULL"
        else:
            score = float(eta)
            blocked = False
            er = "No HQ data"
            icu, casualty = 0, 0
        return {
            "hospital": hname,
            "eta": int(eta),
            "km": km,
            "icu": icu,
            "casualty": casualty,
            "er": er,
            "score": round(score, 2),
            "blocked": blocked,
        }

    rows = []
    if hq_capacity:
        for hname, info in data.items():
            if hname not in HOSPITALS:
                continue
            rows.append(_row_inner(hname, info))
    else:
        for hname in sorted(HOSPITALS.keys()):
            rows.append(_row_inner(hname, {}))

    rows.sort(key=lambda x: (1 if x["blocked"] else 0, x["score"], x["eta"]))
    return rows, hq_capacity


def hospital_badge_html(name, resources_map=None):
    resources_map = resources_map if resources_map is not None else get_hospital_resources_map()
    info = resources_map.get(name)
    if not info:
        return f'<span style="font-size:11px; color:rgba(0,245,255,0.6);">{html.escape(str(name))} - Resource data unavailable</span>'
    er = str(info.get("er_status", "Normal"))
    beds = int(info.get("icu_beds_available", 0))
    casualty = int(info.get("casualty_beds_available", 0))
    if er == "Full":
        bg, bd, fg = "rgba(255,0,80,0.15)", "rgba(255,0,80,0.5)", "#ff4d6d"
    elif er == "Busy":
        bg, bd, fg = "rgba(255,204,0,0.12)", "rgba(255,204,0,0.45)", "#ffcc00"
    else:
        bg, bd, fg = "rgba(0,255,157,0.12)", "rgba(0,255,157,0.35)", "#00ff9d"
    return (
        f'<span style="display:inline-block; margin-top:8px; padding:6px 10px; border-radius:8px; '
        f'background:{bg}; border:1px solid {bd}; color:{fg}; font-size:11px; font-family:JetBrains Mono,sans-serif;">'
        f'{html.escape(str(name))}: ICU {beds} | Casualty {casualty} | ER {html.escape(er)}</span>'
    )


def hospital_mission_attention_badges_html(names, resources_map=None):
    """Show capacity badges only when something needs attention: missing HQ data or ER Busy.
    Normal = no pill (avoids duplicating Hospital Resources). ER Full = no pill here — callers use st.error."""
    resources_map = resources_map if resources_map is not None else get_hospital_resources_map()
    parts = []
    for name in names:
        if not name:
            continue
        info = resources_map.get(name)
        if not info:
            parts.append(hospital_badge_html(name, resources_map))
            continue
        er = str(info.get("er_status", "Normal")).upper()
        if er == "BUSY":
            parts.append(hospital_badge_html(name, resources_map))
    if not parts:
        return ""
    return "<div style='margin:8px 0 0 0;'>" + "&nbsp;&nbsp;".join(parts) + "</div>"


# Deployment check: DATABASE_URL required for sync with HQ
if not db.is_postgres() and os.environ.get("STREAMLIT_SERVER_HEADLESS"):
    st.warning("⚠️ **No shared database.** Set `DATABASE_URL` in app secrets for missions & messages from HQ. See DEPLOYMENT.md.")

# ==========================================
# PERSISTENT LOGIN - survive page refresh (smooth, no crash)
# ==========================================
def _restore_session_from_url():
    """Restore login from URL query params on refresh. Safe, no exceptions."""
    try:
        params = st.query_params
        did = params.get("driver_id")
        uname = params.get("username")
        if not did or not uname or not isinstance(did, str) or not isinstance(uname, str):
            return False
        did, uname = str(did).strip(), str(uname).strip()
        if not did or not uname:
            return False
        conn = db.get_conn()
        row = conn.execute(
            "SELECT driver_id FROM driver_accounts WHERE driver_id = ? AND username = ?",
            (did, uname),
        ).fetchone()
        conn.close()
        if row:
            st.session_state.driver_authenticated = True
            st.session_state.driver_id = did
            st.session_state.driver_username = uname
            st.session_state.status_set_on_login = True  # Skip status screen on restore
            return True
    except Exception:
        pass
    return False

def _save_session_to_url():
    """Save login to URL for persistence. Only on successful login."""
    try:
        if st.session_state.get("driver_authenticated") and st.session_state.get("driver_id") and st.session_state.get("driver_username"):
            st.query_params["driver_id"] = str(st.session_state.driver_id)
            st.query_params["username"] = str(st.session_state.driver_username)
    except Exception:
        pass

def _clear_session_url():
    """Clear URL params on logout."""
    try:
        st.query_params.clear()
    except Exception:
        try:
            for key in list(st.query_params.keys()):
                del st.query_params[key]
        except Exception:
            pass

# Restore session on load (after DB is ready)
if not st.session_state.driver_authenticated:
    _restore_session_from_url()

def get_driver_profile(driver_id):
    """Fetch full driver profile from driver_accounts: id, username, full_name, phone, vehicle_id, base_hospital."""
    try:
        conn = db.get_conn()
        row = conn.execute(
            "SELECT driver_id, username, full_name, phone, vehicle_id, base_hospital FROM driver_accounts WHERE driver_id = ?",
            (driver_id,),
        ).fetchone()
        conn.close()
        if row:
            return {
                "driver_id": row[0],
                "username": row[1] or "",
                "full_name": row[2] or "",
                "phone": row[3] or "",
                "vehicle_id": row[4] or "",
                "base_hospital": row[5] or "",
            }
    except Exception:
        pass
    return None

def driver_signup(username, password, full_name, phone="", vehicle_id="", base_hospital=""):
    """Register new driver. Returns (driver_id, None) on success else (None, error_msg)."""
    try:
        conn = db.get_conn()
        c = conn.cursor()
        existing = c.execute("SELECT driver_id FROM driver_accounts WHERE username=?", (username.strip(),)).fetchone()
        if existing:
            conn.close()
            return None, "Username already taken."
        driver_id = f"UNIT-{random.randint(100, 999)}"
        pwd_hash = hash_password(password)
        c.execute(
            "INSERT INTO driver_accounts (driver_id, username, password, full_name, phone, vehicle_id, base_hospital, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (driver_id, username.strip(), pwd_hash, full_name.strip(), phone.strip() or None, (vehicle_id or "").strip() or None, (base_hospital or "").strip() or None, datetime.datetime.now()),
        )
        conn.commit()
        conn.close()
        return driver_id, None
    except Exception as e:
        return None, str(e)

def driver_login_screen():
    st.markdown("""
    <div style="text-align:center; padding:48px 24px 40px;">
        <div style="width:96px; height:96px; margin:0 auto 28px; background:rgba(8,8,16,0.8); border-radius:24px; display:flex; align-items:center; justify-content:center; border:1px solid rgba(0,245,255,0.4); box-shadow:0 12px 40px rgba(0,0,0,0.5), 0 0 50px rgba(0,245,255,0.15), inset 0 1px 0 rgba(255,255,255,0.05);">
            <span style="font-size:44px;">🚑</span>
        </div>
        <div style="font-family:'Orbitron', sans-serif; font-size:38px; font-weight:700; color:#00f5ff; letter-spacing:10px; text-shadow:0 0 30px rgba(0,245,255,0.5);">TITAN DRIVER</div>
        <div style="color:rgba(255,0,255,0.8); font-size:11px; letter-spacing:8px; margin-top:10px; font-family:'JetBrains Mono';">FLEET OPERATIONS</div>
        <div style="height:2px; background:linear-gradient(90deg, transparent, #00f5ff, #ff00ff, transparent); margin:32px auto; max-width:180px; border-radius:2px; opacity:0.8;"></div>
    </div>
    """, unsafe_allow_html=True)
    
    auth_tab1, auth_tab2 = st.tabs(["Sign In", "Create Account"])
    
    with auth_tab1:
        st.markdown("""
        <div style="background:rgba(8,8,16,0.8); backdrop-filter:blur(12px); border:1px solid rgba(0,245,255,0.25); border-radius:16px; padding:28px; margin:0 0 24px; box-shadow:0 8px 32px rgba(0,0,0,0.4), 0 0 30px rgba(0,245,255,0.06);">
            <div style="color:rgba(0,245,255,0.9); font-family:'JetBrains Mono'; font-size:10px; letter-spacing:5px; margin-bottom:20px;">SIGN IN</div>
        </div>
        """, unsafe_allow_html=True)
        with st.form("driver_login"):
            u = st.text_input("Username", placeholder="Enter username", label_visibility="collapsed")
            st.markdown("<div style='height:16px;'></div>", unsafe_allow_html=True)
            p = st.text_input("Password", type="password", placeholder="Enter password", label_visibility="collapsed")
            st.markdown("<div style='height:24px;'></div>", unsafe_allow_html=True)
            if st.form_submit_button("Sign In", use_container_width=True, type="primary"):
                if not u or not p:
                    st.error("Enter username and password.")
                else:
                    try:
                        conn = db.get_conn()
                        row = conn.execute(
                            "SELECT driver_id, full_name, password FROM driver_accounts WHERE username=?",
                            (u.strip(),),
                        ).fetchone()
                        conn.close()
                        if row:
                            stored_hash = row[2] if len(row) > 2 else None
                            if stored_hash:
                                stored_hash = str(stored_hash).strip()
                                ok = verify_password(p, stored_hash) or (p == stored_hash)
                            else:
                                ok = False
                            if ok:
                                st.session_state.driver_authenticated = True
                                st.session_state.driver_id = row[0]
                                st.session_state.driver_username = u.strip()
                                st.session_state.status_set_on_login = False
                                _save_session_to_url()
                                st.rerun()
                            else:
                                st.error("Invalid username or password")
                        else:
                            st.error("Invalid username or password")
                    except Exception:
                        st.error("Login failed.")
        st.markdown("""
        <div style="text-align:center; color:rgba(0,245,255,0.6); font-size:11px; margin-top:20px; font-family:'JetBrains Mono';">Demo: <span style="color:#00f5ff;">UNIT-07</span> / <span style="color:#ff00ff;">TITAN-DRIVER</span></div>
        """, unsafe_allow_html=True)
    
    with auth_tab2:
        st.markdown("""
        <div style="background:rgba(8,8,16,0.8); backdrop-filter:blur(12px); border:1px solid rgba(0,245,255,0.25); border-radius:16px; padding:28px; margin:0 0 24px; box-shadow:0 8px 32px rgba(0,0,0,0.4), 0 0 30px rgba(0,245,255,0.06);">
            <div style="color:rgba(0,245,255,0.9); font-family:'JetBrains Mono'; font-size:10px; letter-spacing:5px; margin-bottom:20px;">CREATE ACCOUNT</div>
        </div>
        """, unsafe_allow_html=True)
        with st.form("driver_signup"):
            new_username = st.text_input("Username", placeholder="Choose username", label_visibility="collapsed", key="su_u")
            new_password = st.text_input("Password", type="password", placeholder="Choose password", label_visibility="collapsed", key="su_p")
            new_full_name = st.text_input("Full Name", placeholder="Full name", label_visibility="collapsed", key="su_n")
            new_phone = st.text_input("Phone", placeholder="Phone (optional)", label_visibility="collapsed", key="su_ph")
            new_vehicle = st.text_input("Vehicle", placeholder="Vehicle number", label_visibility="collapsed", key="su_v")
            new_place = st.text_input("Base", placeholder="Base / Location", label_visibility="collapsed", key="su_pl")
            if st.form_submit_button("Create Account", use_container_width=True, type="primary"):
                if not new_username or not new_password or not new_full_name:
                    st.error("Username, password, and full name required.")
                else:
                    driver_id, err = driver_signup(new_username, new_password, new_full_name, new_phone, new_vehicle, new_place)
                    if err:
                        st.error(err)
                    else:
                        st.success(f"Account created! Unit ID: **{driver_id}**. Log in now.")
                        st.balloons()

def _current_speed():
    return 52 if st.session_state.status == "EN_ROUTE" else 0  # deterministic speed (km/h) for precise display

def heartbeat():
    """Push telemetry to server. Retries 3x with backoff on failure."""
    for attempt in range(3):
        try:
            conn = db.get_conn()
            c = conn.cursor()
            speed = _current_speed()
            org = st.session_state.active_org or ""
            dst = st.session_state.active_dst or ""
            mid = st.session_state.active_mission_id
            rid = st.session_state.selected_route_id
            clearance = st.session_state.clearance_status or ""
            c.execute(
                """
                INSERT INTO drivers (driver_id, status, current_lat, current_lon, last_seen, speed, origin, destination, active_mission_id, clearance_status, selected_route_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(driver_id) DO UPDATE SET
                  status=excluded.status,
                  current_lat=excluded.current_lat,
                  current_lon=excluded.current_lon,
                  last_seen=excluded.last_seen,
                  speed=excluded.speed,
                  origin=excluded.origin,
                  destination=excluded.destination,
                  active_mission_id=excluded.active_mission_id,
                  clearance_status=excluded.clearance_status,
                  selected_route_id=excluded.selected_route_id
                """,
                (st.session_state.driver_id, st.session_state.status, st.session_state.gps_lat, st.session_state.gps_lon, datetime.datetime.now(), speed, org, dst, mid, clearance, rid),
            )
            conn.commit()
            conn.close()
            if st.session_state.status == "EN_ROUTE" and org and dst:
                last_push = st.session_state.get("_last_driver_state_push")
                now = datetime.datetime.now()
                if last_push is None or (now - last_push).total_seconds() >= 5:
                    update_server(org, dst, "EN_ROUTE")
                    st.session_state._last_driver_state_push = now
            return
        except Exception:
            time.sleep(2 ** attempt)


def get_my_clearance():
    """Poll server for this driver's clearance_status (GRANTED / DENIED / PENDING)."""
    try:
        conn = db.get_conn()
        row = conn.execute("SELECT clearance_status FROM drivers WHERE driver_id = ?", (st.session_state.driver_id,)).fetchone()
        conn.close()
        return row[0] if row and row[0] else None
    except Exception:
        return None


def get_unread_hq_message_count():
    """Count new HQ messages (comms_store first for Streamlit Cloud, else DB)."""
    try:
        import comms_store as _cs
        recent = _cs.get_recent_for_driver(st.session_state.driver_id, limit=50)
        last_seen = st.session_state.get("last_seen_hq_message_id", "")
        count = sum(1 for m in recent if m.get("id") != last_seen)
        return count
    except Exception:
        pass
    try:
        last_id = st.session_state.get("last_seen_hq_message_id", 0) or 0
        conn = db.get_conn()
        row = conn.execute(
            "SELECT COUNT(*) FROM driver_comms WHERE (driver_id = ? OR driver_id = 'ALL') AND (status LIKE 'HQ%' OR status = 'HQ_BROADCAST') AND id > ?",
            (st.session_state.driver_id, last_id)
        ).fetchone()
        conn.close()
        return (row[0] or 0) if row else 0
    except Exception:
        return 0

def update_server(org, dst, stat):
    """Push telemetry to driver_state (lat, lon, speed) so server map updates instantly."""
    try:
        conn = db.get_conn()
        c = conn.cursor()
        speed = _current_speed()
        try:
            c.execute(
                "INSERT INTO driver_state (driver_id, origin, destination, current_lat, current_lon, speed, status, timestamp) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (st.session_state.driver_id, org, dst, st.session_state.gps_lat, st.session_state.gps_lon, speed, stat, datetime.datetime.now()),
            )
        except Exception:
            c.execute(
                "INSERT INTO driver_state (driver_id, origin, destination, current_lat, current_lon, status, timestamp) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (st.session_state.driver_id, org, dst, st.session_state.gps_lat, st.session_state.gps_lon, stat, datetime.datetime.now()),
            )
        conn.commit()
        conn.close()
    except Exception:
        pass

def send_msg(stat, msg):
    """Send message to HQ. Uses comms_store first (works on Streamlit Cloud), then DB fallback."""
    try:
        import comms_store as cs
        cs.send_from_driver(st.session_state.driver_id, msg, stat)
        return True
    except Exception:
        pass
    try:
        conn = db.get_conn()
        c = conn.cursor()
        if db.is_postgres():
            c.execute("INSERT INTO driver_comms (timestamp, driver_id, status, message) VALUES (%s, %s, %s, %s)",
                      (datetime.datetime.now(), st.session_state.driver_id, stat, msg))
        else:
            c.execute("INSERT INTO driver_comms (timestamp, driver_id, status, message) VALUES (?, ?, ?, ?)",
                      (datetime.datetime.now(), st.session_state.driver_id, stat, msg))
        conn.commit()
        conn.close()
        return True
    except Exception:
        return False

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

def report_hazard(hazard_type="OTHER"):
    """Inserts a hazard record at current location with specified type."""
    try:
        conn = db.get_conn()
        c = conn.cursor()
        type_str = f"{hazard_type}: {st.session_state.driver_id}" if hazard_type else "OTHER"
        if db.is_postgres():
            c.execute("INSERT INTO hazards (lat, lon, type, timestamp) VALUES (%s, %s, %s, %s)",
                      (st.session_state.gps_lat, st.session_state.gps_lon, type_str, datetime.datetime.now()))
        else:
            c.execute("INSERT INTO hazards (lat, lon, type, timestamp) VALUES (?, ?, ?, ?)",
                      (st.session_state.gps_lat, st.session_state.gps_lon, type_str, datetime.datetime.now()))
        conn.commit()
        conn.close()
        st.toast("Hazard Reported Successfully!", icon="⚠️")
        return True
    except Exception:
        return False

def update_mission_eta_local(mission_id, eta_minutes):
    """Update mission's live ETA (driver app)."""
    try:
        conn = db.get_conn()
        conn.execute(
            "UPDATE missions SET eta_minutes=?, eta_updated_at=? WHERE mission_id=?",
            (eta_minutes, datetime.datetime.now(), mission_id),
        )
        conn.commit()
        conn.close()
        return True
    except Exception:
        return False


def check_orders():
    """Fetch pending mission assigned to this driver (or unassigned). Priority-based expiry. Sorted by priority."""
    try:
        conn = db.get_conn()
        driver_id = str(st.session_state.get("driver_id", ""))
        dfm = pd.read_sql_query(
            """
            SELECT m.* FROM missions m
            WHERE m.status = 'DISPATCHED'
              AND (m.assigned_driver_id IS NULL OR m.assigned_driver_id = ?)
              AND NOT EXISTS (SELECT 1 FROM mission_declines d WHERE d.mission_id = m.mission_id AND d.driver_id = ?)
            ORDER BY
              CASE m.priority WHEN 'CRITICAL' THEN 0 WHEN 'HIGH' THEN 1 WHEN 'MEDIUM' THEN 2 ELSE 3 END,
              m.created_at ASC
            LIMIT 5
            """,
            conn,
            params=(driver_id, driver_id),
        )
        conn.close()
        declined = st.session_state.get("declined_missions") or set()
        for _, row in dfm.iterrows():
            mid = row.get("mission_id")
            if mid and mid in declined:
                continue
            created = pd.to_datetime(row.get("created_at"), errors="coerce")
            prio = row.get("priority") or "STANDARD"
            expiry_sec = get_mission_expiry_sec(prio)
            if pd.notna(created):
                age_sec = (datetime.datetime.now() - created).total_seconds()
                if age_sec < expiry_sec:
                    return row.to_dict()
    except Exception:
        pass
    return None

def fetch_all_routes(s, e):
    """Fetches 4 route alternatives (cached 2 min). Uses exact coordinates so ETA/routes match locations."""
    try:
        sa = list(s)[:2] if hasattr(s, "__iter__") and not isinstance(s, (str, bytes)) else [s, s]
        ea = list(e)[:2] if hasattr(e, "__iter__") and not isinstance(e, (str, bytes)) else [e, e]
        out = _cached_route_alternatives_4((float(sa[0]), float(sa[1])), (float(ea[0]), float(ea[1])))
        return out if out else fetch_route_alternatives_4(s, e)
    except Exception:
        return fetch_route_alternatives_4(s, e)

def run_auto_pilot(route_coords):
    """Simulates driving along the route"""
    progress_bar = st.progress(0)
    status_text = st.empty()
    
    # Decimate coordinates for smoother fast-forward
    step_size = max(1, len(route_coords) // 20)
    
    status_text.write("🚀 AUTO-PILOT ENGAGED")
    
    for i, point in enumerate(route_coords[::step_size]):
        # Update State
        st.session_state.gps_lat, st.session_state.gps_lon = point[0], point[1]
        
        # Update Server
        update_server(st.session_state.active_org, st.session_state.active_dst, "EN_ROUTE")
        heartbeat()
        
        # UI Feedback
        progress = min(1.0, (i + 1) / (len(route_coords) / step_size))
        progress_bar.progress(progress)
        
        time.sleep(1) # 1 second delay
    
    progress_bar.empty()
    status_text.success("🏁 AUTO-PILOT: DESTINATION REACHED")
    st.session_state.auto_pilot_active = False

# ==========================================
# 3. INTERFACE
# ==========================================
if not st.session_state.driver_authenticated:
    driver_login_screen()
    st.stop()

# ==========================================
# STATUS SELECTION - Set availability on login
# ==========================================
def status_selection_screen():
    st.markdown("""
    <div style="text-align:center; padding:44px 24px 40px;">
        <div style="font-family:'Orbitron', sans-serif; font-size:26px; letter-spacing:6px; color:#00f5ff; text-shadow:0 0 20px rgba(0,245,255,0.4);">SET AVAILABILITY</div>
        <div style="color:rgba(0,245,255,0.6); font-size:13px; margin-top:10px; font-family:'Exo 2';">How are you starting your shift?</div>
    </div>
    """, unsafe_allow_html=True)
    
    opt1, opt2, opt3 = st.columns([1, 1, 1])
    with opt1:
        if st.button("Active", use_container_width=True, key="stat_active", help="Ready for missions"):
            try:
                st.session_state.availability = "ACTIVE"
                st.session_state.status = "IDLE"
                st.session_state.status_set_on_login = True
                heartbeat()
            except Exception:
                pass
            st.rerun()
    with opt2:
        if st.button("Break", use_container_width=True, key="stat_break", help="On break"):
            try:
                st.session_state.availability = "BREAK"
                st.session_state.status = "BREAK"
                st.session_state.status_set_on_login = True
                st.session_state.break_start_time = time.time()
                heartbeat()
            except Exception:
                pass
            st.rerun()
    with opt3:
        if st.button("Inactive", use_container_width=True, key="stat_inactive", help="Off duty"):
            try:
                st.session_state.availability = "INACTIVE"
                st.session_state.status = "INACTIVE"
                st.session_state.status_set_on_login = True
                heartbeat()
            except Exception:
                pass
            st.rerun()
    
    st.markdown(f"""
    <div style="text-align:center; color:rgba(0,245,255,0.6); font-size:11px; margin-top:20px; font-family:'JetBrains Mono';">Logged in as <span style="color:#00f5ff;">{st.session_state.driver_id}</span></div>
    """, unsafe_allow_html=True)

if not st.session_state.status_set_on_login:
    status_selection_screen()
    st.stop()

# Keep driver online when idle - heartbeat every 30s
@st.fragment(run_every=30)
def _keep_online():
    if st.session_state.get("driver_authenticated") and st.session_state.get("availability") == "ACTIVE":
        heartbeat()

# Auto ETA push: when EN_ROUTE, periodically update mission ETA so HQ sees live ETA (uses real TomTom ETA)
@st.fragment(run_every=30)
def _eta_pusher():
    if not st.session_state.get("driver_authenticated"):
        return
    if st.session_state.get("status") != "EN_ROUTE" or not st.session_state.get("active_mission_id"):
        return
    mid = st.session_state.active_mission_id
    d_coords = HOSPITALS.get(st.session_state.get("active_dst"))
    if not d_coords:
        return
    try:
        current_pos = [st.session_state.gps_lat, st.session_state.gps_lon]
        # Use real TomTom ETA from current GPS position to destination
        eta_min = fetch_eta_minutes(current_pos, d_coords)
        if eta_min:
            update_mission_eta_local(mid, eta_min)
        else:
            # Fallback: simple distance calculation if TomTom fails
            dist_km = geodesic((st.session_state.gps_lat, st.session_state.gps_lon), d_coords).km
            eta_min = max(1, int(dist_km * 60 / 40))
            update_mission_eta_local(mid, eta_min)
    except Exception:
        pass

# Auto route refresh: when EN_ROUTE, periodically refresh routes from current GPS position (every 60s or when GPS moves >100m)
@st.fragment(run_every=60)
def _route_refresher():
    if not st.session_state.get("driver_authenticated"):
        return
    if st.session_state.get("status") != "EN_ROUTE" or not st.session_state.get("active_dst"):
        return
    try:
        dest = HOSPITALS.get(st.session_state.active_dst)
        if not dest:
            return
        start_pt = [st.session_state.gps_lat, st.session_state.gps_lon]
        # Check if GPS position changed significantly (more than 100m)
        last_route_pos = st.session_state.get("last_route_gps_pos", None)
        gps_changed = False
        if last_route_pos:
            try:
                dist_moved = geodesic(start_pt, last_route_pos).meters
                gps_changed = dist_moved > 100  # Refresh if moved >100m
            except Exception:
                gps_changed = True
        else:
            gps_changed = True
        
        # Refresh routes if GPS changed significantly or routes are stale (older than 2 min)
        if gps_changed:
            st.session_state.route_alternatives = fetch_all_routes(start_pt, dest)
            st.session_state.last_route_gps_pos = start_pt.copy() if hasattr(start_pt, 'copy') else list(start_pt)
    except Exception:
        pass


# Live mission poller - checks every 5s to reduce buffering (missions still show promptly)
@st.fragment(run_every=5)
def _mission_poller():
    if not st.session_state.get("driver_authenticated"):
        return
    if st.session_state.get("status") != "IDLE" or st.session_state.get("availability") != "ACTIVE":
        return
    m = check_orders()
    if m is None:
        return
    mid = m.get("mission_id")
    if not mid:
        return
    declined = st.session_state.get("declined_missions") or set()
    if mid in declined:
        return
    last_poll = st.session_state.get("last_poll_mission_id")
    # If this is a new mission (different from last poll), trigger rerun to show mission card
    if mid != last_poll:
        st.session_state.last_poll_mission_id = mid
        st.rerun()

# Poll clearance on load
try:
    _clearance = get_my_clearance()
    if _clearance:
        st.session_state.clearance_status = _clearance
except Exception:
    pass

# HEADER (driver info + Online/status)
try:
    _profile = get_driver_profile(st.session_state.get("driver_id", ""))
    _display_name = (_profile.get("full_name") or st.session_state.driver_username or st.session_state.driver_id) if _profile else (st.session_state.driver_username or st.session_state.driver_id or "Driver")
    _vehicle = (_profile.get("vehicle_id") or "—") if _profile else "—"
    _place = (_profile.get("base_hospital") or "—") if _profile else "—"
except Exception:
    _display_name = st.session_state.driver_username or st.session_state.driver_id or "Driver"
    _vehicle = _place = "—"
shift_dur = int((time.time() - st.session_state.get("shift_start", time.time())) / 60)
break_mins = 0
if st.session_state.get("availability") == "BREAK" and st.session_state.get("break_start_time"):
    break_mins = int((time.time() - st.session_state["break_start_time"]) / 60)
# Status badge: Online (ACTIVE), Break, Inactive, or En Route
_av = st.session_state.get("availability", "ACTIVE")
_st = st.session_state.get("status", "IDLE")
if _st == "EN_ROUTE":
    _status_badge = "EN ROUTE"
    _status_bg = "rgba(0,255,136,0.3)"
    _status_border = "1px solid rgba(0,255,136,0.5)"
    _status_text = "#00ff88"
elif _av == "ACTIVE" and _st == "IDLE":
    _status_badge = "ONLINE"
    _status_bg = "rgba(0,245,255,0.25)"
    _status_border = "1px solid rgba(0,245,255,0.5)"
    _status_text = "#00f5ff"
elif _av == "BREAK":
    _status_badge = "BREAK"
    _status_bg = "rgba(255,0,255,0.25)"
    _status_border = "1px solid rgba(255,0,255,0.5)"
    _status_text = "#ff00ff"
elif _av == "INACTIVE":
    _status_badge = "INACTIVE"
    _status_bg = "rgba(100,100,120,0.3)"
    _status_border = "1px solid rgba(100,100,120,0.4)"
    _status_text = "#888"
else:
    _status_badge = str(_st)
    _status_bg = "rgba(100,100,120,0.3)"
    _status_border = "1px solid rgba(100,100,120,0.4)"
    _status_text = "#888"
st.markdown(f"""
<div class="mobile-header">
    <div>
        <div style="font-family:'Orbitron', sans-serif; font-size:22px; letter-spacing:4px; color:#00f5ff; text-shadow:0 0 15px rgba(0,245,255,0.3);">{st.session_state.driver_id}</div>
        <div style="font-size:13px; color:#e8e8f0; font-weight:600; margin-top:4px; font-family:'Exo 2';">{_display_name}</div>
        <div style="font-size:11px; color:rgba(0,245,255,0.6); margin-top:4px; font-family:'JetBrains Mono';">{_vehicle} • {_place} • {shift_dur}m</div>
    </div>
    <div style="background:{_status_bg}; color:{_status_text}; padding:10px 18px; border-radius:12px; font-weight:700; font-size:11px; font-family:'JetBrains Mono'; letter-spacing:2px; border:{_status_border}; box-shadow:0 0 20px rgba(0,245,255,0.1);">
        {_status_badge}
    </div>
</div>
<div style="display:flex; justify-content:flex-end; margin-top:-4px; margin-bottom:8px; align-items:center;">
    <span style="color:rgba(0,255,136,0.9); font-size:10px; font-family:'JetBrains Mono'; letter-spacing:2px;">● SYNCED</span>
</div>
""", unsafe_allow_html=True)
if st.session_state.clearance_status == "GRANTED":
    st.markdown("""
    <div style="background:rgba(0,255,136,0.1); backdrop-filter:blur(8px); border:1px solid rgba(0,255,136,0.5); border-radius:14px; padding:14px 20px; color:#00ff88; font-weight:700; font-family:'JetBrains Mono'; letter-spacing:2px; box-shadow:0 0 30px rgba(0,255,136,0.15);">
        ✓ GREEN WAVE GRANTED
    </div>
    """, unsafe_allow_html=True)
    st.session_state.clearance_status = None  # reset after showing so we can request again later
    try:
        conn = db.get_conn()
        try:
            conn.execute("UPDATE drivers SET clearance_status = NULL WHERE driver_id = ?", (st.session_state.driver_id,))
            conn.commit()
        finally:
            conn.close()
    except Exception:
        pass
elif st.session_state.clearance_status == "DENIED":
    st.markdown("""
    <div style="background:rgba(255,0,80,0.1); backdrop-filter:blur(8px); border:1px solid rgba(255,0,80,0.5); border-radius:14px; padding:14px 20px; color:#ff0050; font-weight:700; font-family:'JetBrains Mono'; letter-spacing:2px; box-shadow:0 0 30px rgba(255,0,80,0.15);">
        ✗ REQUEST DENIED
    </div>
    """, unsafe_allow_html=True)
    st.session_state.clearance_status = None
    try:
        conn = db.get_conn()
        conn.execute("UPDATE drivers SET clearance_status = NULL WHERE driver_id = ?", (st.session_state.driver_id,))
        conn.commit()
        conn.close()
    except Exception:
        pass

# Action bar — aligned layout
st.markdown("<div style='height:12px;'></div>", unsafe_allow_html=True)
bar1, bar2, bar3 = st.columns([1, 2, 1])
with bar1:
    if st.button("🔄 Refresh", key="manual_refresh", use_container_width=True, help="Check for new missions"):
        st.rerun()
with bar2:
    if st.session_state.status != "EN_ROUTE":
        b1, b2, b3 = st.columns(3)
        with b1:
            if st.button("Online", key="set_active", use_container_width=True):
                st.session_state.availability = "ACTIVE"
                st.session_state.status = "IDLE"
                heartbeat()
                st.rerun()
        with b2:
            if st.button("Break", key="set_break", use_container_width=True):
                st.session_state.availability = "BREAK"
                st.session_state.status = "BREAK"
                st.session_state.break_start_time = time.time()
                heartbeat()
                st.rerun()
        with b3:
            if st.button("Inactive", key="set_inactive", use_container_width=True):
                st.session_state.availability = "INACTIVE"
                st.session_state.status = "INACTIVE"
                st.session_state.break_start_time = None
                heartbeat()
                st.rerun()
    else:
        st.caption("En route")
with bar3:
    if st.session_state.status != "EN_ROUTE" and st.button("🏁 End shift", key="end_shift_btn", use_container_width=True, help="Set Inactive and end shift"):
        st.session_state.availability = "INACTIVE"
        st.session_state.status = "INACTIVE"
        st.session_state.break_start_time = None
        heartbeat()
        st.toast("Shift ended. You are now Inactive.")
        st.rerun()
    if st.button("🚪 Logout", key="logout_btn", use_container_width=True):
        # Clean up: mark driver offline in DB
        try:
            conn = db.get_conn()
            try:
                conn.execute("UPDATE drivers SET status='OFFLINE', last_seen=? WHERE driver_id=?", (datetime.datetime.now(), st.session_state.driver_id))
                conn.commit()
            finally:
                conn.close()
        except Exception:
            pass
        st.session_state.driver_authenticated = False
        st.session_state.driver_id = ""
        st.session_state.driver_username = ""
        st.session_state.status = "IDLE"
        st.session_state.active_org = None
        st.session_state.active_dst = None
        st.session_state.active_mission_id = None
        _clear_session_url()
        st.rerun()

# 1. MISSION ALERT (or listening indicator)
heartbeat()
# Check if current mission was cancelled by HQ
if st.session_state.active_mission_id:
    try:
        conn = db.get_conn()
        try:
            row = conn.execute("SELECT status FROM missions WHERE mission_id=?", (st.session_state.active_mission_id,)).fetchone()
        finally:
            conn.close()
    except Exception:
        row = None
    if row and row[0] == "CANCELLED":
        mid_cancelled = st.session_state.active_mission_id
        st.session_state.active_mission_id = None
        st.session_state.active_org = None
        st.session_state.active_dst = None
        st.session_state.status = "IDLE"
        st.session_state.route_alternatives = []
        st.session_state.route_selection_pending = False
        st.error(f"Mission {mid_cancelled} was CANCELLED by HQ.")
        st.rerun()
new_mission = check_orders()


def _render_post_accept_route_selection_ui():
    """4-route picker after mission accept. Call only from **Mission** tab — widgets outside a tab context repeat under every tab."""
    if not (
        st.session_state.get("route_selection_pending")
        and st.session_state.get("route_alternatives")
        and st.session_state.get("status") == "EN_ROUTE"
    ):
        return
    st.markdown("""
    <div style="background:rgba(0,245,255,0.1); border:1px solid rgba(0,245,255,0.3); border-radius:12px; padding:20px; margin-bottom:20px;">
        <div style="color:#00f5ff; font-size:18px; font-weight:700; font-family:Orbitron,sans-serif; letter-spacing:2px; margin-bottom:8px;">✓ MISSION ACCEPTED</div>
        <div style="color:rgba(0,245,255,0.7); font-size:13px; font-family:Exo 2,sans-serif;">Select your preferred route below</div>
    </div>
    """, unsafe_allow_html=True)

    routes = st.session_state.route_alternatives
    dest = HOSPITALS.get(st.session_state.active_dst, DEFAULT_MAP_CENTER)
    start_pt = [st.session_state.gps_lat, st.session_state.gps_lon]
    org_name = st.session_state.get("active_org", "Origin")
    dst_name = st.session_state.get("active_dst", "Destination")
    route_hospital_resources = get_hospital_resources_map()
    _att_r = hospital_mission_attention_badges_html([org_name, dst_name], route_hospital_resources)
    if _att_r:
        st.markdown(_att_r, unsafe_allow_html=True)
    else:
        st.caption("Capacity from HQ → **🏥 Hospital Resources**. Below: pick a route.")
    if str(route_hospital_resources.get(dst_name, {}).get("er_status", "")).upper() == "FULL":
        st.error(f"⚠ Destination ER is FULL at {dst_name}. Please coordinate with HQ before finalizing route.")

    st.markdown("**🛣️ Choose Your Route (4 Different Options)**")
    st.caption("Each route has different ETA and distance — select the one that works best for you")
    route_cols = st.columns(4)
    colors = ["#ff003c", "#00f3ff", "#ffcc00", "#00ff9d"]
    route_names = ["Fastest", "Alternative 1", "Alternative 2", "Alternative 3"]

    for idx, route in enumerate(routes[:4]):
        with route_cols[idx]:
            c = colors[idx % len(colors)]
            is_best = idx == 0
            eta_val = route.get("eta", 0)
            dist_val = route.get("dist", 0)
            route_type = route.get("route_type", route_names[idx] if idx < len(route_names) else f"Route {idx+1}")

            st.markdown(f"""
            <div style="border-left:4px solid {c}; padding:18px; background:rgba(0,0,0,0.5); border-radius:10px; margin-bottom:12px; {'border:2px solid ' + c + '; box-shadow:0 0 25px ' + c + '55;' if is_best else 'border:1px solid rgba(255,255,255,0.1);'}">
                <div style="font-size:10px; color:#888; margin-bottom:6px; font-family:'JetBrains Mono',sans-serif; letter-spacing:1px;">{route_type.upper()}</div>
                <div style="font-family:'Orbitron',sans-serif; font-size:36px; color:{c}; margin:8px 0; text-shadow:0 0 20px {c}77; font-weight:700;">{eta_val}<span style="font-size:14px; color:#888; font-weight:400;"> min</span></div>
                <div style="font-size:12px; color:#9ca3af; margin-top:8px; font-family:'JetBrains Mono',sans-serif;">📍 {dist_val} km</div>
                {'<div style="font-size:10px; color:' + c + '; margin-top:6px; font-weight:700; letter-spacing:1px;">★ RECOMMENDED</div>' if is_best else '<div style="font-size:9px; color:#666; margin-top:6px;">Alternative</div>'}
            </div>
            """, unsafe_allow_html=True)

    st.markdown("**🗺️ Route Map — All 4 Alternatives**")
    st.caption("🔴 **Fastest** · 🔵 **Alt 1** · 🟡 **Alt 2** · 🟢 **Alt 3** — selected route shown bold on map.")
    center_lat, center_lon, zoom = get_map_center_and_zoom(routes, [start_pt, dest])
    pydeck_routes = []
    for i, r in enumerate(routes[:4]):
        coords = r.get("coords", [])
        if coords:
            pydeck_routes.append({"coords": densify_route_coords(coords), "color": colors[i % len(colors)]})
    _map_style = DEFAULT_MAPBOX_STYLE if _mapbox_configured() else ("https://assets.vector.hereapi.com/styles/berlin/base/mapbox/tilezen?apikey=" + HERE_API_KEY) if HERE_API_KEY else None
    _map_key = MAPBOX_ACCESS_TOKEN if _mapbox_configured() else None
    deck = build_route_map(center_lat, center_lon, zoom, routes=pydeck_routes, origin=start_pt, destination=dest, origin_name=org_name, destination_name=dst_name, height=450, map_style=_map_style, mapbox_key=_map_key, highlight_route_index=0)
    st.pydeck_chart(deck, use_container_width=True)
    best_route = routes[0] if routes else {}
    st.caption(f"💡 Recommended: {best_route.get('route_type', 'Fastest')} — {best_route.get('eta', 0)} min • {best_route.get('dist', 0)} km")
    try:
        olat, olon = float(start_pt[0]), float(start_pt[1])
        dlat, dlon = float(dest[0]), float(dest[1])
        gm_url = f"https://www.google.com/maps/dir/?api=1&origin={olat},{olon}&destination={dlat},{dlon}&travelmode=driving"
        st.link_button("📍 Open route in Google Maps", gm_url, help="Navigate with Google Maps")
    except (TypeError, ValueError, IndexError):
        pass
    st.markdown("---")

    st.markdown("**👉 Select Your Preferred Route:**")
    st.caption("Click 'Select' next to the route you want to use")

    for i, r in enumerate(routes[:4]):
        c = colors[i % len(colors)]
        route_type = r.get("route_type", route_names[i] if i < len(route_names) else f"Route {i+1}")
        eta_val = r.get("eta", 0)
        dist_val = r.get("dist", 0)
        is_best = i == 0

        sel_col1, sel_col2, sel_col3 = st.columns([4, 1.5, 1.5])
        with sel_col1:
            best_badge = " ⭐ RECOMMENDED" if is_best else ""
            st.markdown(f"""
            <div style="padding:16px; background:rgba(0,0,0,0.4); border-radius:10px; border-left:4px solid {c}; margin-bottom:12px; {'border:2px solid ' + c + '; box-shadow:0 0 20px ' + c + '44;' if is_best else ''}">
                <div style="display:flex; align-items:center; gap:12px; margin-bottom:8px;">
                    <div style="width:12px; height:12px; background:{c}; border-radius:50%; box-shadow:0 0 10px {c}77;"></div>
                    <div style="font-weight:700; color:#e8e8f0; font-size:16px; font-family:Orbitron,sans-serif;">{route_type}{best_badge}</div>
                </div>
                <div style="display:flex; align-items:center; gap:20px; font-size:13px; font-family:JetBrains Mono,sans-serif; margin-top:8px;">
                    <div><span style="color:{c}; font-weight:700; font-size:18px;">{eta_val}</span> <span style="color:rgba(255,255,255,0.6);">min</span></div>
                    <div style="color:rgba(255,255,255,0.3);">|</div>
                    <div><span style="color:rgba(255,255,255,0.8);">{dist_val}</span> <span style="color:rgba(255,255,255,0.5);">km</span></div>
                </div>
            </div>
            """, unsafe_allow_html=True)
        with sel_col2:
            button_label = "✓ SELECT" if not is_best else "✓ SELECT BEST"
            button_type = "primary" if is_best else "secondary"
            if st.button(button_label, key=f"sel_route_{i}", use_container_width=True, type=button_type):
                st.session_state.selected_route_id = i
                st.session_state.route_selection_pending = False
                st.session_state.route_alternatives = routes
                heartbeat()
                st.success(f"✅ Route selected: {route_type} ({eta_val} min, {dist_val} km)")
                st.rerun()
        with sel_col3:
            if dst_name in HOSPITALS:
                nav_url = f"https://www.google.com/maps/dir/?api=1&destination={dest[0]},{dest[1]}&travelmode=driving"
                st.link_button("📍 Maps", nav_url, use_container_width=True)


# Main tabs
# Global notification checker - toast + sound for new HQ messages. Runs every 8s to avoid buffering; no full rerun.
@st.fragment(run_every=8)
def _global_hq_notify():
    if not st.session_state.get("driver_authenticated"):
        return
    try:
        import comms_store as _cs
        messages = _cs.get_messages_for_driver(st.session_state.driver_id, limit=20)
        last_in = None
        for m in reversed(messages):
            if m.get("direction") == "in":
                last_in = m
                break
        if last_in:
            msg_id = last_in.get("id", "")
            msg_text = (last_in.get("message") or "")[:50]
            msg_type = last_in.get("type", "")
            last_seen = st.session_state.get("last_seen_hq_message_id", "")
            if last_seen == "":
                st.session_state.last_seen_hq_message_id = msg_id
            elif msg_id != last_seen:
                st.session_state.last_seen_hq_message_id = msg_id
                st.toast(f"📬 New from HQ: {msg_text}...", icon="🟢" if "GREEN" in msg_type else "📡")
                # No st.rerun() — avoids full page refresh and map rebuffer
    except Exception:
        pass

tab_drive, tab_mission, tab_comms, tab_alerts, tab_missions, tab_stats, tab_hresources, tab_settings = st.tabs([
    "🏠 Home", "🎯 Mission", "📶 Comms", "⚠️ Alerts", "📋 History", "📊 Stats", "🏥 Hospital Resources", "⚙️ Settings"
])

# Invoke fragments so they run (mission poller, HQ notify, heartbeat, route refresher)
_keep_online()
_mission_poller()
_eta_pusher()
_route_refresher()
_global_hq_notify()

with tab_drive:
    st.session_state.driving_mode = st.toggle(
        "Driving mode — large navigation, hide dashboard extras",
        value=bool(st.session_state.get("driving_mode", False)),
        key="drv_driving_mode_toggle",
    )
    # Incoming dispatch — must live inside Home tab only (Streamlit repeats pre-tab main widgets under every tab).
    if st.session_state.status == "IDLE" and st.session_state.get("availability") == "ACTIVE" and new_mission is None:
        st.markdown("""
        <div style="background:rgba(8,8,16,0.8); backdrop-filter:blur(12px); border:1px solid rgba(0,245,255,0.3); border-radius:16px; padding:22px 24px; margin:20px 0; color:rgba(0,245,255,0.7); font-size:14px; font-family:'Exo 2'; box-shadow:0 8px 32px rgba(0,0,0,0.4), 0 0 30px rgba(0,245,255,0.06);">
            <span style="color:#00f5ff; font-weight:700; text-shadow:0 0 15px rgba(0,245,255,0.4);">● LISTENING</span> — Updates every 2s. No refresh needed.
        </div>
        """, unsafe_allow_html=True)
        if st.session_state.declined_missions:
            if st.button("Undo decline", key="undo_decline"):
                st.session_state.declined_missions.clear()
                st.rerun()

    if new_mission is not None and st.session_state.status == "IDLE" and st.session_state.get("availability") == "ACTIVE":
        org = new_mission.get("origin") or ""
        dst = new_mission.get("destination") or ""
        hospital_resources = get_hospital_resources_map()
        mid = new_mission.get("mission_id") or ""
        prio = new_mission.get("priority") or "STANDARD"
        org_esc = html.escape(str(org))
        dst_esc = html.escape(str(dst))
        mid_esc = html.escape(str(mid))
        prio_esc = html.escape(str(prio))

        prio_color = "#ff0050" if prio == "CRITICAL" else "#ff00ff" if prio == "HIGH" else "#00f5ff"

        created = pd.to_datetime(new_mission.get("created_at"), errors="coerce")
        mins_left = "—"
        if pd.notna(created):
            age_sec = (datetime.datetime.now() - created).total_seconds()
            remaining = max(0, 1800 - age_sec)
            mins_left = f"{int(remaining // 60)} min"
        countdown_part = f'<div style="color:rgba(255,0,255,0.9); font-size:11px; margin-top:12px; font-family:JetBrains Mono,sans-serif;">⏱ EXPIRES: {mins_left}</div>'
        notes_part = ""
        if new_mission.get("notes"):
            notes_escaped = html.escape(str(new_mission.get("notes", "") or ""))
            notes_part = f'<div style="color:rgba(0,245,255,0.7); font-size:12px; margin-top:14px; padding:14px; background:rgba(0,0,0,0.3); border-radius:12px; text-align:left; font-family:Exo 2,sans-serif; border:1px solid rgba(0,245,255,0.15);">📋 {notes_escaped}</div>'
        mission_card_html = (
            f'<div class="mission-alert">'
            f'<div style="text-align:center;">'
            f'<div style="color:{prio_color}; font-family:JetBrains Mono,sans-serif; font-size:10px; letter-spacing:5px; font-weight:700;">{prio_esc} PRIORITY</div>'
            f'<div style="color:#e8e8f0; font-family:Orbitron,sans-serif; font-size:22px; margin:14px 0; letter-spacing:2px;">{org_esc}</div>'
            f'<div style="color:#00f5ff; font-size:20px; text-shadow:0 0 20px rgba(0,245,255,0.4);">↓</div>'
            f'<div style="color:#e8e8f0; font-family:Orbitron,sans-serif; font-size:22px; margin:14px 0; letter-spacing:2px;">{dst_esc}</div>'
            f'<div style="color:rgba(0,245,255,0.7); font-size:11px; margin-top:10px; font-family:JetBrains Mono,sans-serif;">{mid_esc}</div>'
            f'{countdown_part}{notes_part}'
            f'</div></div>'
        )
        if st.session_state.get("toast_shown_for_mission") != mid:
            st.session_state.toast_shown_for_mission = mid
            st.toast("🔔 New mission — check Home tab!", icon="🚨")
        st.markdown(mission_card_html, unsafe_allow_html=True)
        _att_m = hospital_mission_attention_badges_html([org, dst], hospital_resources)
        if _att_m:
            st.markdown(_att_m, unsafe_allow_html=True)
        else:
            st.caption("Full ICU / casualty / ER grid → **🏥 Hospital Resources**. Here: accept or decline.")
        if str(hospital_resources.get(dst, {}).get("er_status", "")).upper() == "FULL":
            st.error(f"⚠ Destination ER is FULL at {dst}. Consider reroute / HQ confirmation before transport.")
        s_coords = HOSPITALS.get(org, DEFAULT_MAP_CENTER)
        d_coords = HOSPITALS.get(dst, DEFAULT_MAP_CENTER)
        st.markdown("<div style='height:16px;'></div>", unsafe_allow_html=True)
        col_acc, col_ign = st.columns([1, 1])
        with col_acc:
            if st.button("✓ Accept mission", key="accept_mission_btn", use_container_width=True):
                try:
                    conn = db.get_conn()
                    c = conn.cursor()
                    c.execute(
                        "UPDATE missions SET status='ACCEPTED', accepted_at=?, assigned_driver_id=? WHERE mission_id=? AND (assigned_driver_id IS NULL OR assigned_driver_id=?)",
                        (datetime.datetime.now(), st.session_state.driver_id, mid, st.session_state.driver_id),
                    )
                    rows = c.rowcount
                    conn.commit()
                    conn.close()
                    if rows == 0:
                        st.warning("Mission was already accepted by another unit.")
                        st.rerun()
                except Exception as e:
                    st.error("Database update failed. Mission may not sync with HQ.")
                    st.rerun()
                log_activity("ACCEPT", st.session_state.driver_id, mid)
                st.session_state.active_org = org
                st.session_state.active_dst = dst
                st.session_state.status = "EN_ROUTE"
                st.session_state.active_mission_id = mid
                coords = HOSPITALS.get(org, DEFAULT_MAP_CENTER)
                st.session_state.gps_lat, st.session_state.gps_lon = coords[0], coords[1]
                update_server(org, dst, "EN_ROUTE")
                if s_coords and d_coords:
                    with st.spinner("Loading route options..."):
                        st.session_state.route_alternatives = _cached_route_alternatives_4((float(s_coords[0]), float(s_coords[1])), (float(d_coords[0]), float(d_coords[1]))) or fetch_route_alternatives_4(s_coords, d_coords)
                    st.session_state.route_selection_pending = True
                heartbeat()
                st.rerun()
        with col_ign:
            if st.session_state.pending_decline_mid == mid:
                decline_reason = st.selectbox("Reason (optional)", ["—", "Too far", "On break", "Vehicle issue", "Other"], key="decline_reason")
                c1, c2 = st.columns([1, 1])
                with c1:
                    if st.button("Confirm decline", key="confirm_decline", use_container_width=True):
                        reason = decline_reason if decline_reason != "—" else ""
                        try:
                            conn = db.get_conn()
                            try:
                                c = conn.cursor()
                                c.execute("UPDATE missions SET decline_reason=? WHERE mission_id=?", (reason, mid))
                                c.execute("UPDATE missions SET assigned_driver_id=NULL WHERE mission_id=?", (mid,))
                                if db.is_postgres():
                                    c.execute(
                                        "INSERT INTO mission_declines (mission_id, driver_id, declined_at, reason) VALUES (%s, %s, %s, %s) ON CONFLICT (mission_id, driver_id) DO UPDATE SET declined_at = EXCLUDED.declined_at, reason = EXCLUDED.reason",
                                        (mid, st.session_state.driver_id, datetime.datetime.now(), reason),
                                    )
                                else:
                                    c.execute(
                                        "INSERT OR REPLACE INTO mission_declines (mission_id, driver_id, declined_at, reason) VALUES (?, ?, ?, ?)",
                                        (mid, st.session_state.driver_id, datetime.datetime.now(), reason),
                                    )
                                conn.commit()
                            finally:
                                conn.close()
                        except Exception:
                            st.error("Failed to update mission status.")
                        send_msg("DECLINE", f"Mission {mid} declined by {st.session_state.driver_id}. Reason: {reason}".strip())
                        log_activity("DECLINE", st.session_state.driver_id, f"{mid} {reason}".strip())
                        st.session_state.declined_missions.add(mid)
                        st.session_state.pending_decline_mid = None
                        st.rerun()
                with c2:
                    if st.button("← Back", key="cancel_decline", use_container_width=True):
                        st.session_state.pending_decline_mid = None
                        st.rerun()
            elif st.button("✕ Decline", key="decline_mission_btn", use_container_width=True):
                st.session_state.pending_decline_mid = mid
                st.rerun()

    _drv_minimal = (
        st.session_state.driving_mode
        and st.session_state.get("status") == "EN_ROUTE"
        and bool(st.session_state.get("active_dst"))
    )
    if _drv_minimal:
        st.markdown("#### 🚑 Driving mode")
        _dn = str(st.session_state.active_dst or "Destination")
        st.markdown(f"# → {html.escape(_dn[:48])}")
        _dc = HOSPITALS.get(st.session_state.active_dst)
        if _dc and len(_dc) >= 2:
            st.link_button(
                "📍 Open in Google Maps",
                f"https://www.google.com/maps/dir/?api=1&destination={_dc[0]},{_dc[1]}&travelmode=driving",
                use_container_width=True,
                type="primary",
                help="Navigate to current mission destination",
            )
        if st.button("🆘 SOS", use_container_width=True, type="secondary", key="drv_mode_sos"):
            send_msg("CRITICAL", f"SOS — {st.session_state.driver_id} EMERGENCY ASSISTANCE REQUIRED")
            st.toast("SOS sent to HQ!", icon="🚨")
            st.rerun()
        st.caption("Use **Mission** tab for map and route. Turn off Driving mode on Home for the full dashboard.")

    else:
        # === DASHBOARD: Rich, professional layout ===
        if (
            st.session_state.get("route_selection_pending")
            and st.session_state.get("route_alternatives")
            and st.session_state.get("status") == "EN_ROUTE"
        ):
            st.info("🛣️ **Choose your route** — open the **🎯 Mission** tab to pick from 4 options (map + Select).")
        current_speed = 52 if st.session_state.status == "EN_ROUTE" else 0
        shift_dur = int((time.time() - st.session_state.get("shift_start", time.time())) / 60)
        completed = 0
        try:
            conn = db.get_conn()
            try:
                row = conn.execute(
                    "SELECT COUNT(*) FROM missions WHERE assigned_driver_id=? AND status='COMPLETED'",
                    (st.session_state.driver_id,)
                ).fetchone()
                completed = row[0] if row else 0
            finally:
                conn.close()
        except Exception:
            pass

        # Row 1: Speedometer + Active mission / status
        dash_col1, dash_col2 = st.columns([1, 1])
        with dash_col1:
            st.markdown(f"""
            <div style="padding:16px 0;">
                <div class="speed-circle">
                    <div class="speed-val">{current_speed}</div>
                    <div class="speed-unit">KM/H</div>
                </div>
            </div>
            """, unsafe_allow_html=True)
        with dash_col2:
            if st.session_state.status == "EN_ROUTE" and st.session_state.active_dst:
                d_coords = HOSPITALS.get(st.session_state.active_dst)
                dist = geodesic((st.session_state.gps_lat, st.session_state.gps_lon), d_coords).km if d_coords else 0
                current_pos = [st.session_state.gps_lat, st.session_state.gps_lon]
                eta = fetch_eta_minutes(current_pos, d_coords) if d_coords else None
                if not eta:
                    eta = int(dist * 60 / 40) if dist > 0 else 0
                org_short = (st.session_state.active_org or "—")[:20]
                dst_short = (st.session_state.active_dst or "—")[:20]
                st.markdown(f"""
                <div style="background:rgba(8,8,16,0.8); backdrop-filter:blur(12px); border:1px solid rgba(0,245,255,0.3); border-radius:16px; padding:22px; margin:18px 0; box-shadow:0 8px 32px rgba(0,0,0,0.4), 0 0 30px rgba(0,245,255,0.08);">
                    <div style="color:rgba(0,245,255,0.9); font-size:9px; letter-spacing:4px; margin-bottom:12px; font-family:JetBrains Mono,sans-serif;">ACTIVE MISSION</div>
                    <div style="color:#e8e8f0; font-family:Orbitron,sans-serif; font-size:16px; margin:6px 0; letter-spacing:1px;">{html.escape(org_short)}</div>
                    <div style="color:#00f5ff; font-size:16px; text-shadow:0 0 15px rgba(0,245,255,0.4);">↓</div>
                    <div style="color:#e8e8f0; font-family:Orbitron,sans-serif; font-size:16px; margin:6px 0; letter-spacing:1px;">{html.escape(dst_short)}</div>
                    <div style="display:flex; justify-content:space-between; margin-top:16px; padding-top:14px; border-top:1px solid rgba(0,245,255,0.15);">
                        <div style="text-align:center;"><span style="color:rgba(0,245,255,0.6); font-size:9px; font-family:JetBrains Mono,sans-serif;">REMAINING</span><br><span style="color:#00ff88; font-weight:700; font-family:JetBrains Mono,sans-serif;">{dist:.1f} km</span></div>
                        <div style="text-align:center;"><span style="color:rgba(0,245,255,0.6); font-size:9px; font-family:JetBrains Mono,sans-serif;">ETA</span><br><span style="color:#00f5ff; font-weight:700; font-family:JetBrains Mono,sans-serif;">{eta} min</span></div>
                        <div style="text-align:center;"><span style="color:rgba(0,245,255,0.6); font-size:9px; font-family:JetBrains Mono,sans-serif;">ARRIVAL</span><br><span style="color:#e8e8f0; font-weight:700; font-family:JetBrains Mono,sans-serif;">{(datetime.datetime.now() + datetime.timedelta(minutes=eta)).strftime('%H:%M')}</span></div>
                    </div>
                </div>
                """, unsafe_allow_html=True)
                if d_coords and len(d_coords) >= 2:
                    nav_url = f"https://www.google.com/maps/dir/?api=1&destination={d_coords[0]},{d_coords[1]}&travelmode=driving"
                    st.link_button("📍 Open in Google Maps", nav_url, help="Navigate to destination")
            else:
                st.markdown(f"""
                <div style="background:rgba(8,8,16,0.8); backdrop-filter:blur(12px); border:1px solid rgba(0,245,255,0.2); border-radius:16px; padding:28px; margin:18px 0; text-align:center; box-shadow:0 8px 32px rgba(0,0,0,0.4), 0 0 25px rgba(0,245,255,0.05);">
                    <div style="font-size:40px; margin-bottom:12px;">🚑</div>
                    <div style="color:#00f5ff; font-weight:700; font-size:18px; font-family:Orbitron,sans-serif; letter-spacing:3px; text-shadow:0 0 20px rgba(0,245,255,0.3);">READY FOR DISPATCH</div>
                    <div style="color:rgba(0,245,255,0.6); font-size:13px; margin-top:8px; font-family:Exo 2,sans-serif;">Awaiting mission assignment</div>
                    <div style="color:rgba(0,245,255,0.9); font-size:11px; margin-top:14px; font-family:JetBrains Mono,sans-serif; letter-spacing:2px;">● LISTENING 2s</div>
                </div>
                """, unsafe_allow_html=True)

        # Row 2: Quick stats strip
        st.markdown("<div style='height:12px;'></div>", unsafe_allow_html=True)
        q1, q2, q3, q4 = st.columns(4)
        with q1:
            if st.session_state.get("availability") == "BREAK" and break_mins >= 0:
                st.markdown(f"""<div class="widget-box"><div class="w-title">Break</div><div class="w-val">{break_mins}m</div></div>""", unsafe_allow_html=True)
            else:
                st.markdown(f"""<div class="widget-box"><div class="w-title">Shift</div><div class="w-val">{shift_dur}m</div></div>""", unsafe_allow_html=True)
        with q2:
            st.markdown(f"""<div class="widget-box"><div class="w-title">Missions</div><div class="w-val">{completed}</div></div>""", unsafe_allow_html=True)
        with q3:
            status_txt = "En route" if st.session_state.status == "EN_ROUTE" else "Idle"
            status_c = "#00ff88" if st.session_state.status == "EN_ROUTE" else "#00f5ff"
            st.markdown(f"""<div class="widget-box"><div class="w-title">Status</div><div class="w-val" style="color:{status_c};">{status_txt}</div></div>""", unsafe_allow_html=True)
        with q4:
            avg_s = 55 if st.session_state.status == "EN_ROUTE" else 0
            st.markdown(f"""<div class="widget-box"><div class="w-title">Avg</div><div class="w-val">{avg_s} km/h</div></div>""", unsafe_allow_html=True)

        # Row 3: Quick actions
        st.markdown("<div style='height:16px;'></div>", unsafe_allow_html=True)
        _qa_lbl = "color:#8e8e93; font-size:10px; letter-spacing:4px; margin-bottom:8px"
        st.markdown(f"<div style='{_qa_lbl}; font-family:JetBrains Mono,sans-serif'>QUICK ACTIONS</div>", unsafe_allow_html=True)
        qa1, qa2, qa3, qa4 = st.columns(4)
        with qa1:
            if st.button("🆘 SOS", use_container_width=True, key="dash_sos"):
                send_msg("CRITICAL", f"SOS — {st.session_state.driver_id} EMERGENCY ASSISTANCE REQUIRED")
                st.toast("SOS sent to HQ!", icon="🚨")
                st.rerun()
        with qa2:
            if st.button("🟢 Green", use_container_width=True, key="dash_green"):
                send_msg("GREENWAVE", f"Green Wave request from {st.session_state.driver_id}")
                st.toast("Green Wave requested", icon="🟢")
                st.rerun()
        with qa3:
            if st.session_state.status == "EN_ROUTE" and st.button("👤 Patient", use_container_width=True, key="dash_patient"):
                send_msg("STATUS", f"PATIENT SECURED - {st.session_state.driver_id} en route to {st.session_state.active_dst or 'destination'}")
                st.toast("Status sent", icon="✅")
                st.rerun()
            elif st.session_state.status != "EN_ROUTE":
                st.button("👤 Patient", use_container_width=True, key="dash_patient", disabled=True)
        with qa4:
            if st.button("🚧 Obstruction", use_container_width=True, key="dash_obst"):
                send_msg("WARNING", f"TRAFFIC OBSTRUCTION - {st.session_state.driver_id}")
                st.toast("Reported to HQ", icon="⚠️")
                st.rerun()

        # Row 4: Recent activity feed
        st.markdown("<div style='height:20px;'></div>", unsafe_allow_html=True)
        unread_hq = get_unread_hq_message_count()
        _rfh_lbl = "color:#8e8e93; font-size:10px; letter-spacing:4px; margin-bottom:8px"
        rfh_title = f"RECENT FROM HQ{' — ' + str(unread_hq) + ' new' if unread_hq else ''}"
        st.markdown(f"<div style='{_rfh_lbl}; font-family:JetBrains Mono,sans-serif'>{rfh_title}</div>", unsafe_allow_html=True)
        msgs = []
        try:
            import comms_store as _cs
            msgs = _cs.get_recent_for_driver(st.session_state.driver_id, limit=6)
        except Exception:
            try:
                conn = db.get_conn()
                try:
                    msgs = conn.execute(
                        "SELECT message, status, timestamp FROM driver_comms WHERE (status LIKE 'HQ%' OR driver_id='ALL' OR driver_id=?) ORDER BY id DESC LIMIT 6",
                        (st.session_state.driver_id,)
                    ).fetchall()
                    msgs = [{"message": r[0], "type": r[1], "ts": r[2]} for r in msgs]
                finally:
                    conn.close()
            except Exception:
                pass
        if msgs:
            for m in msgs:
                msg_txt = (m.get("message") or "")[:60] + ("..." if len(str(m.get("message") or "")) > 60 else "")
                msg_type = str(m.get("type") or "")
                ts_val = m.get("ts")
                if isinstance(ts_val, datetime.datetime):
                    msg_time = ts_val.strftime("%H:%M:%S")
                elif ts_val:
                    msg_time = str(ts_val)[-8:] if len(str(ts_val)) >= 8 else str(ts_val)
                else:
                    msg_time = ""
                icon = "🟢" if "GREEN" in msg_type else "📡"
                st.markdown(f"""
                <div style="background:rgba(8,8,16,0.7); backdrop-filter:blur(8px); padding:14px 18px; border-radius:14px; margin-bottom:10px; border-left:4px solid rgba(0,245,255,0.5); font-size:13px; border:1px solid rgba(0,245,255,0.15); box-shadow:0 4px 20px rgba(0,0,0,0.3);">
                    <span style="color:#00f5ff;">{icon}</span> <span style="color:#e8e8f0; font-family:Exo 2,sans-serif;">{html.escape(msg_txt)}</span>
                    <span style="color:rgba(0,245,255,0.5); font-size:10px; float:right; font-family:JetBrains Mono,sans-serif;">{msg_time}</span>
                </div>
                """, unsafe_allow_html=True)
        else:
            st.markdown("""
            <div style="background:rgba(8,8,16,0.6); backdrop-filter:blur(8px); padding:24px; border-radius:14px; color:rgba(0,245,255,0.5); font-size:13px; text-align:center; border:1px solid rgba(0,245,255,0.15); font-family:Exo 2,sans-serif; box-shadow:0 4px 20px rgba(0,0,0,0.3);">
                No messages yet — HQ will appear here
            </div>
            """, unsafe_allow_html=True)

with tab_mission:
    st.markdown("### 🎯 Mission")
    if st.session_state.status == "EN_ROUTE":
        _mid_rr = st.session_state.get("active_mission_id")
        _prop_dst = db.mission_get_reroute_proposal(_mid_rr) if _mid_rr else None
        if _prop_dst and str(_prop_dst).strip() != str(st.session_state.get("active_dst") or "").strip():
            st.error(f"🔀 **HQ proposed a new destination:** {html.escape(str(_prop_dst))}")
            st.caption("Accept to update your route and mission record, or decline to keep the current hospital.")
            rr_a, rr_b = st.columns(2)
            with rr_a:
                if st.button("✅ Accept reroute", use_container_width=True, type="primary", key="drv_accept_rr"):
                    if db.mission_accept_reroute(_mid_rr, st.session_state.driver_id):
                        st.session_state.active_dst = str(_prop_dst).strip()
                        update_server(st.session_state.active_org, st.session_state.active_dst, "EN_ROUTE")
                        st.session_state.route_alternatives = []
                        st.session_state.last_route_gps_pos = None
                        st.session_state.route_selection_pending = False
                        send_msg("STATUS", f"REROUTE ACCEPTED — {st.session_state.driver_id} now heading to {st.session_state.active_dst}")
                        log_activity("REROUTE_ACCEPT", st.session_state.driver_id, str(_mid_rr))
                        st.toast("Destination updated from HQ proposal", icon="✅")
                        st.rerun()
                    else:
                        st.warning("Could not apply reroute (check mission still assigned to you).")
            with rr_b:
                if st.button("✕ Decline", use_container_width=True, key="drv_decline_rr"):
                    db.mission_decline_reroute(_mid_rr, st.session_state.driver_id)
                    send_msg("STATUS", f"REROUTE DECLINED — {st.session_state.driver_id} keeps current destination")
                    log_activity("REROUTE_DECLINE", st.session_state.driver_id, str(_mid_rr))
                    st.rerun()
            st.markdown("---")

        _render_post_accept_route_selection_ui()

        with st.expander("Mission timeline", expanded=False):
            _tl = db.mission_get_timeline(_mid_rr) if _mid_rr else None
            if _tl:
                st.caption("Created → Accepted → Pickup → Hospital → Complete")
                st.write(
                    f"**Created:** {_tl.get('created_at') or '—'}  \n"
                    f"**Accepted:** {_tl.get('accepted_at') or '—'}  \n"
                    f"**Pickup:** {_tl.get('picked_up_at') or '—'}  \n"
                    f"**At hospital:** {_tl.get('arrived_hospital_at') or '—'}  \n"
                    f"**Complete:** {_tl.get('completed_at') or '—'}"
                )
            else:
                st.caption("No timeline data.")

        live_resources = get_hospital_resources_map()
        active_dst_name = st.session_state.get("active_dst")
        dst_resource = live_resources.get(active_dst_name, {}) if active_dst_name else {}
        if str(dst_resource.get("er_status", "")).upper() == "FULL":
            if st.session_state.get("resource_alerted_full_for") != active_dst_name:
                st.session_state.resource_alerted_full_for = active_dst_name
                st.toast(f"🚨 Resource Alert: {active_dst_name} ER is now FULL", icon="🚨")
            st.error(f"🚨 Resource Alert: Destination {active_dst_name} ER is FULL. Contact HQ for reroute.")
            ra1, ra2 = st.columns([1, 1])
            with ra1:
                if st.button("📡 Request HQ Reroute", key="req_hq_reroute_btn", use_container_width=True):
                    send_msg("REQUEST", f"RESOURCE ALERT - {st.session_state.driver_id}: destination {active_dst_name} ER FULL. Request reroute.")
                    st.toast("Reroute request sent to HQ", icon="📡")
            with ra2:
                if st.button("🔁 Show Alternate Hospitals", key="show_alt_hospitals_btn", use_container_width=True):
                    st.session_state.show_alt_hospitals = True
            if st.session_state.get("show_alt_hospitals"):
                curr_lat = st.session_state.get("gps_lat")
                curr_lon = st.session_state.get("gps_lon")
                alternates = []
                for hname, info in live_resources.items():
                    if hname == active_dst_name:
                        continue
                    if str(info.get("er_status", "")).upper() == "FULL":
                        continue
                    if hname not in HOSPITALS:
                        continue
                    eta = fetch_eta_minutes((curr_lat, curr_lon), HOSPITALS[hname]) if curr_lat is not None and curr_lon is not None else None
                    if eta is None:
                        eta = int(distance_km(curr_lat, curr_lon, HOSPITALS[hname][0], HOSPITALS[hname][1]) * 3) if curr_lat is not None and curr_lon is not None else 999
                    alternates.append((
                        hname,
                        int(info.get("icu_beds_available", 0)),
                        int(info.get("casualty_beds_available", 0)),
                        str(info.get("er_status", "Normal")),
                        int(eta),
                    ))
                alternates.sort(key=lambda x: (x[4], -(x[1] + x[2])))
                if alternates:
                    st.markdown("**Suggested alternates (non-Full):**")
                    for hname, beds, casualty, er, eta in alternates[:3]:
                        st.markdown(f"- `{hname}` - ETA `{eta} min` - ICU `{beds}` - Casualty `{casualty}` - ER `{er}`")
                else:
                    st.warning("No alternate hospitals currently available.")
        elif st.session_state.get("resource_alerted_full_for") == active_dst_name:
            st.session_state.resource_alerted_full_for = None

        dest = HOSPITALS.get(st.session_state.active_dst, DEFAULT_MAP_CENTER)
        start_pt = [st.session_state.gps_lat, st.session_state.gps_lon]
        _route_pick_pending = bool(
            st.session_state.get("route_selection_pending") and st.session_state.get("route_alternatives")
        )
        # While choosing among the 4 post-accept alternatives, keep that set (do not replace with fetch_all_routes).
        if not _route_pick_pending:
            # Always refresh routes from current GPS position to destination for accurate real-time routes
            # Check if GPS position changed significantly (more than 100m) or routes are stale
            last_route_pos = st.session_state.get("last_route_gps_pos", None)
            gps_changed = False
            if last_route_pos:
                try:
                    dist_moved = geodesic(start_pt, last_route_pos).meters
                    gps_changed = dist_moved > 100  # Refresh if moved >100m
                except Exception:
                    gps_changed = True
            else:
                gps_changed = True

            # Refresh routes if GPS changed significantly or routes don't exist
            if gps_changed or not st.session_state.route_alternatives:
                with st.spinner("🔄 Updating routes from current position..."):
                    st.session_state.route_alternatives = fetch_all_routes(start_pt, dest)
                    st.session_state.last_route_gps_pos = start_pt.copy() if hasattr(start_pt, 'copy') else list(start_pt)

        routes = (
            st.session_state.route_alternatives
            if st.session_state.route_alternatives
            else fetch_all_routes(start_pt, dest)
        )
        rid = min(st.session_state.selected_route_id, len(routes) - 1) if routes and st.session_state.selected_route_id is not None else 0
        best = routes[rid] if routes else {"coords": [start_pt, dest], "dist": 0, "eta": 0, "route_type": "—"}
        # Push driver location to realtime service (Socket.io backend)
        if _rc and _rc.is_realtime_available():
            _rc.post_driver_location(st.session_state.driver_id, st.session_state.gps_lat, st.session_state.gps_lon)
        # Geofence: when < 200m from next intersection, emit PREEMPTION_REQUEST (high-priority)
        route_coords = best.get("coords") or []
        if route_coords and SENSORS_GRID and _rc and _rc.is_realtime_available():
            next_name, dist_m = next_intersection_along_route(st.session_state.gps_lat, st.session_state.gps_lon, route_coords, SENSORS_GRID)
            if next_name is not None and dist_m is not None and dist_m < 200:
                last_preempt = st.session_state.get("last_preemption_intersection")
                last_ts = st.session_state.get("last_preemption_ts") or 0
                if last_preempt != next_name or (time.time() - last_ts) > 60:
                    if _rc.post_preemption_request(st.session_state.driver_id, next_name, st.session_state.gps_lat, st.session_state.gps_lon):
                        st.session_state["last_preemption_intersection"] = next_name
                        st.session_state["last_preemption_ts"] = time.time()

        org_name = st.session_state.get("active_org", "Origin")
        dst_name = st.session_state.get("active_dst", "Destination")
        colors = ["#ff003c", "#00f3ff", "#ffcc00", "#00ff9d"]
        if not _route_pick_pending:
            center_lat, center_lon, zoom = get_map_center_and_zoom(routes, [start_pt, dest])
            pydeck_routes_en = []
            for i, route in enumerate(routes[:4] if routes else []):
                coords = route.get("coords", [])
                if coords:
                    pydeck_routes_en.append({"coords": densify_route_coords(coords), "color": colors[i % len(colors)]})
            current_gps = [st.session_state.gps_lat, st.session_state.gps_lon]
            gps_point = [{"lat": current_gps[0], "lon": current_gps[1], "radius": 100, "color": "#4CAF50", "name": "📍 CURRENT LOCATION"}]
            _map_style_en = DEFAULT_MAPBOX_STYLE if _mapbox_configured() else ("https://assets.vector.hereapi.com/styles/berlin/base/mapbox/tilezen?apikey=" + HERE_API_KEY) if HERE_API_KEY else None
            _map_key_en = MAPBOX_ACCESS_TOKEN if _mapbox_configured() else None
            deck_en = build_route_map(center_lat, center_lon, zoom, routes=pydeck_routes_en, origin=start_pt, destination=dest, origin_name=org_name, destination_name=dst_name, points=gps_point, height=450, map_style=_map_style_en, mapbox_key=_map_key_en, highlight_route_index=rid)
            st.pydeck_chart(deck_en, use_container_width=True)
            st.caption("🔴 Fastest · 🔵 Alt 1 · 🟡 Alt 2 · 🟢 Alt 3 — your selected route is bold.")
            try:
                olat, olon = float(start_pt[0]), float(start_pt[1])
                dlat, dlon = float(dest[0]), float(dest[1])
                st.link_button("📍 Open route in Google Maps", f"https://www.google.com/maps/dir/?api=1&origin={olat},{olon}&destination={dlat},{dlon}&travelmode=driving", help="Navigate with Google Maps")
            except (TypeError, ValueError, IndexError):
                pass

            # Selected route info card
            st.markdown(f"""
        <div style="background:rgba(8,8,16,0.8); backdrop-filter:blur(12px); padding:22px; border-radius:16px; margin:16px 0; border:1px solid rgba(0,245,255,0.25); border-left:4px solid {colors[rid % len(colors)]}; box-shadow:0 8px 32px rgba(0,0,0,0.4), 0 0 25px rgba(0,245,255,0.06);">
            <div style="display:flex; justify-content:space-between; align-items:center;">
                <div>
                    <div style="color:rgba(0,245,255,0.6); font-size:10px; font-family:JetBrains Mono,sans-serif;">SELECTED ROUTE</div>
                    <div style="color:{colors[rid % len(colors)]}; font-family:Orbitron,sans-serif; font-size:18px; letter-spacing:2px;">{best.get('route_type', 'FASTEST')}</div>
                </div>
                <div style="text-align:right;">
                    <div style="color:rgba(0,245,255,0.6); font-size:10px; font-family:JetBrains Mono,sans-serif;">DELAY</div>
                    <div style="color:#ff00ff; font-size:14px; font-family:JetBrains Mono,sans-serif; font-weight:700;">+{best.get('traffic_delay_min', 0)} min</div>
                </div>
            </div>
            <div style="display:flex; justify-content:space-around; margin-top:18px; padding-top:16px; border-top:1px solid rgba(0,245,255,0.15);">
                <div style="text-align:center;">
                    <div style="color:#00ff88; font-family:JetBrains Mono,sans-serif; font-size:22px; font-weight:700;">{best.get('dist', 0)}</div>
                    <div style="color:rgba(0,245,255,0.5); font-size:10px; font-family:JetBrains Mono,sans-serif;">km</div>
                </div>
                <div style="text-align:center;">
                    <div style="color:#00f5ff; font-family:JetBrains Mono,sans-serif; font-size:22px; font-weight:700;">{best.get('eta', 0)}</div>
                    <div style="color:rgba(0,245,255,0.5); font-size:10px; font-family:JetBrains Mono,sans-serif;">min ETA</div>
                </div>
                <div style="text-align:center;">
                    <div style="color:#e8e8f0; font-family:JetBrains Mono,sans-serif; font-size:22px; font-weight:700;">{(datetime.datetime.now() + datetime.timedelta(minutes=best.get('eta', 0))).strftime('%H:%M')}</div>
                    <div style="color:rgba(0,245,255,0.5); font-size:10px; font-family:JetBrains Mono,sans-serif;">arrival</div>
                </div>
            </div>
        </div>
        """, unsafe_allow_html=True)

            # Display all route alternatives (up to 4)
            if routes:
                n = min(len(routes), 4)
                st.markdown(f"**🛣️ Route alternatives ({n} route{'s' if n != 1 else ''})**")
                route_info_cols = st.columns(max(1, n))
                for idx, route in enumerate(routes[:n]):
                    with route_info_cols[idx]:
                        c = colors[idx % len(colors)]
                        is_selected = idx == rid
                        st.markdown(f"""
                    <div style="border-left:3px solid {c}; padding:12px; background:rgba(0,0,0,0.3); border-radius:6px; margin-bottom:8px; {'border:2px solid ' + c + '; box-shadow:0 0 15px ' + c + '44;' if is_selected else ''}">
                        <div style="font-size:8px; color:#888; margin-bottom:3px; font-family:'JetBrains Mono',sans-serif;">{route.get('route_type', 'Route')}</div>
                        <div style="font-family:'Orbitron',sans-serif; font-size:20px; color:{c}; margin:4px 0;">{route.get('eta', 0)} <span style="font-size:9px; color:#888;">MIN</span></div>
                        <div style="font-size:9px; color:#9ca3af; margin-top:4px;">📍 {route.get('dist', 0)} km</div>
                        {'<div style="font-size:8px; color:' + c + '; margin-top:3px; font-weight:700;">✓ SELECTED</div>' if is_selected else ''}
                    </div>
                    """, unsafe_allow_html=True)
        else:
            st.caption("Pick a route in the **Choose Your Route** section at the top of this tab. The live map and turn-by-turn appear below after you tap **Select**.")

        # Turn-by-turn directions (collapsible)
        with st.expander("Turn-by-turn directions"):
            instructions = best.get('instructions', [])
            if instructions:
                for i, ins in enumerate(instructions[:8]):
                    msg = ins if isinstance(ins, str) else (ins.get('message', '') if isinstance(ins, dict) else str(ins))
                    icon = "➡️" if "right" in msg.lower() else "⬅️" if "left" in msg.lower() else "⬆️"
                    st.markdown(f"""
                    <div style="padding:10px 8px; border-bottom:1px solid #222; display:flex; align-items:center; font-family:'Space Grotesk';">
                        <span style="font-size:16px; margin-right:10px;">{icon}</span>
                        <span style="color:#f5f5f5; font-size:12px;">{msg}</span>
                    </div>
                    """, unsafe_allow_html=True)
            else:
                st.info("Follow the highlighted route on the map.")

        # Navigate to destination
        if dest and len(dest) >= 2:
            nav_url = f"https://www.google.com/maps/dir/?api=1&destination={dest[0]},{dest[1]}&travelmode=driving"
            st.link_button("📍 Open in Google Maps", nav_url, help="Navigate to destination")
        # Change route: re-show 4 alternatives and let driver select a different one
        if st.button("🛣️ Change route", key="change_route_btn", use_container_width=True, help="Choose a different route from 4 alternatives"):
            st.session_state.route_alternatives = _cached_route_alternatives_4((float(start_pt[0]), float(start_pt[1])), (float(dest[0]), float(dest[1]))) or fetch_route_alternatives_4(start_pt, dest)
            st.session_state.route_selection_pending = True
            st.toast("Select your new route below")
            st.rerun()
        st.markdown("#### Status updates")
        arr1, arr2 = st.columns([1, 1])
        with arr1:
            if st.button("Arrived at pickup", use_container_width=True, key="arr_pickup"):
                if st.session_state.get("active_mission_id"):
                    db.mission_mark_picked_up(st.session_state.active_mission_id, st.session_state.driver_id)
                send_msg("STATUS", f"ARRIVED AT PICKUP - {st.session_state.driver_id} at {st.session_state.active_org}")
                st.toast("Arrival at pickup reported to HQ", icon="📍")
                st.rerun()
        with arr2:
            if st.button("Arrived at hospital", use_container_width=True, key="arr_hospital"):
                if st.session_state.get("active_mission_id"):
                    db.mission_mark_arrived_hospital(st.session_state.active_mission_id, st.session_state.driver_id)
                send_msg("STATUS", f"ARRIVED AT HOSPITAL - {st.session_state.driver_id} at {st.session_state.active_dst}")
                st.toast("Arrival at hospital reported", icon="🏥")
                st.rerun()
        st.markdown("---")
        c_sim, c_end = st.columns([1, 1])
        with c_sim:
            if st.button("Move forward"):
                st.session_state.gps_lat += (dest[0] - st.session_state.gps_lat) * 0.15
                st.session_state.gps_lon += (dest[1] - st.session_state.gps_lon) * 0.15
                update_server(st.session_state.active_org, st.session_state.active_dst, "EN_ROUTE")
                heartbeat()
                st.rerun()
            if st.button("Auto-pilot"):
                run_auto_pilot(best["coords"])
                st.rerun()
        with c_end:
            if st.session_state.pending_end_trip:
                st.warning("End trip?")
                c1, c2 = st.columns(2)
                with c1:
                    if st.button("Yes, end trip", key="confirm_end"):
                        st.session_state.pending_end_trip = False
                        st.session_state.status = "IDLE"
                        st.session_state.route_alternatives = []
                        st.session_state.route_selection_pending = False
                        update_server("NONE", "NONE", "IDLE")
                        if st.session_state.active_mission_id:
                            mid_complete = st.session_state.active_mission_id
                            org_d = st.session_state.active_org or "—"
                            dst_d = st.session_state.active_dst or "—"
                            try:
                                with db.get_conn() as conn:
                                    conn.execute("UPDATE missions SET status='COMPLETED', completed_at=? WHERE mission_id=?", (datetime.datetime.now(), mid_complete))
                                    row = conn.execute("SELECT accepted_at FROM missions WHERE mission_id=?", (mid_complete,)).fetchone()
                                    if row and row[0] and org_d in HOSPITALS and dst_d in HOSPITALS:
                                        accepted = pd.to_datetime(row[0], errors="coerce")
                                        if pd.notna(accepted):
                                            actual_min = (datetime.datetime.now() - accepted).total_seconds() / 60
                                            dist = distance_km(HOSPITALS[org_d][0], HOSPITALS[org_d][1], HOSPITALS[dst_d][0], HOSPITALS[dst_d][1])
                                            avg_speed = round(dist / (actual_min / 60), 1) if actual_min > 0 else 0
                                            time_saved = max(0, round(actual_min * 0.1, 1))
                                            co2_saved = round(calculate_co2_savings(dist, time_saved), 2)
                                            conn.execute(
                                                "UPDATE mission_logs SET time_saved=?, co2_saved=?, avg_speed=? WHERE mission_id=?",
                                                (time_saved, co2_saved, avg_speed, mid_complete),
                                            )
                                    conn.commit()
                                send_msg("STATUS", f"MISSION COMPLETE - {mid_complete} by {st.session_state.driver_id}. {org_d} → {dst_d}")
                            except Exception:
                                pass
                            log_activity("COMPLETE", st.session_state.driver_id, mid_complete)
                        st.session_state.active_mission_id = None
                        heartbeat()
                        st.rerun()
                with c2:
                    if st.button("Cancel", key="cancel_end"):
                        st.session_state.pending_end_trip = False
                        st.rerun()
            elif st.button("End trip", key="end_trip_btn"):
                st.session_state.pending_end_trip = True
                st.rerun()
        if st.button("❌ Cancel mission", key="cancel_mission_btn", use_container_width=True):
            mid = st.session_state.active_mission_id
            if mid:
                try:
                    with db.get_conn() as conn:
                        conn.execute("UPDATE missions SET status='CANCELLED', assigned_driver_id=NULL WHERE mission_id=? AND assigned_driver_id=?", (mid, st.session_state.driver_id))
                        conn.commit()
                    send_msg("WARNING", f"⚠️ MISSION CANCELLED by driver - {mid} ({st.session_state.driver_id})")
                except Exception:
                    pass
                st.session_state.active_mission_id = None
                st.session_state.active_org = None
                st.session_state.active_dst = None
                st.session_state.status = "IDLE"
                st.session_state.route_alternatives = []
                st.session_state.route_selection_pending = False
                update_server("NONE", "NONE", "IDLE")
                heartbeat()
                st.warning("Mission cancelled.")
                st.rerun()
    
    else:
        # --- IDLE: Start new run (driver-initiated) — same flow as server Mission Center ---
        if st.session_state.status == "IDLE" and st.session_state.get("availability") == "ACTIVE":
            st.markdown("""
            <div class="mission-shell">
                <div class="title">🚀 Start New Run <span class="mission-badge">Driver Console</span></div>
                <div class="sub">Create a mission from your app — HQ sees it live. Pick origin and destination, then load routes.</div>
            </div>
            """, unsafe_allow_html=True)
            hospital_names = HOSPITAL_NAMES_CANONICAL if HOSPITAL_NAMES_CANONICAL else list(HOSPITALS.keys())
            mission_hospital_resources = get_hospital_resources_map()
            st.caption("Pick origin & destination. Bed counts + **ETA from your GPS** → **🏥 Hospital Resources** (not repeated here when ER is normal).")
            org_start = st.selectbox(
                "📍 Origin (Hospital)",
                hospital_names,
                key="drv_start_org_mission",
            )
            dst_opts = [h for h in hospital_names if h != org_start] or hospital_names
            dst_start = st.selectbox(
                "🏁 Destination (Hospital)",
                dst_opts,
                key="drv_start_dst_mission",
            )
            prio_start = st.selectbox("⚡ Priority", ["STANDARD", "MEDIUM", "HIGH", "CRITICAL"], key="drv_start_prio_mission", help="Higher priority = faster routing")
            if org_start == dst_start:
                st.warning("Select different origin and destination.")
            else:
                _att_s = hospital_mission_attention_badges_html([org_start, dst_start], mission_hospital_resources)
                if _att_s:
                    st.markdown(_att_s, unsafe_allow_html=True)
                if str(mission_hospital_resources.get(dst_start, {}).get("er_status", "")).upper() == "FULL":
                    st.error("Destination ER is FULL. Choose another hospital or confirm with HQ.")
            can_fetch = org_start != dst_start and org_start in HOSPITALS and dst_start in HOSPITALS
            if can_fetch and st.button("🛣️ Get Routes", key="drv_get_routes_btn", type="primary", use_container_width=True, help="Load 4 route alternatives for the selected origin and destination"):
                s_coords = HOSPITALS.get(org_start, DEFAULT_MAP_CENTER)
                d_coords = HOSPITALS.get(dst_start, DEFAULT_MAP_CENTER)
                with st.spinner("Loading 4 route alternatives..." + (" (Mapbox)" if _mapbox_configured() else " (HERE)" if HERE_API_KEY else "")):
                    # Bypass cache so ETA/distance always match current selection and map
                    st.session_state.drv_start_routes = fetch_route_alternatives_4(s_coords, d_coords)
                st.session_state.drv_routes_fetch_key = (org_start, dst_start, prio_start)
                st.rerun()
            if org_start != dst_start and org_start in HOSPITALS and dst_start in HOSPITALS:
                s_coords = HOSPITALS.get(org_start, DEFAULT_MAP_CENTER)
                d_coords = HOSPITALS.get(dst_start, DEFAULT_MAP_CENTER)
                drv_fetch_key = (org_start, dst_start, prio_start)
                # When user changes origin/destination, clear old routes and fetch fresh (no cache) so ETA/distance match map
                if st.session_state.get("drv_routes_fetch_key") != drv_fetch_key:
                    st.session_state.drv_start_routes = None
                    with st.spinner("🔄 Loading 4 route alternatives..."):
                        st.session_state.drv_start_routes = fetch_route_alternatives_4(s_coords, d_coords)
                    st.session_state.drv_routes_fetch_key = drv_fetch_key
                drv_routes = st.session_state.get("drv_start_routes", [])
                if drv_routes:
                    colors_drv = ["#ff003c", "#00f3ff", "#ffcc00", "#00ff9d"]
                    route_names_drv = ["Fastest", "Alternative 1", "Alternative 2", "Alternative 3"]
                    _best = drv_routes[0]
                    _best_eta = int(_best.get("eta", 0) or 0)
                    _best_dist = _best.get("dist", 0)
                    _best_label = html.escape(str(_best.get("route_type", route_names_drv[0])))
                    _alt_cells = []
                    for idx in range(1, min(4, len(drv_routes))):
                        route = drv_routes[idx]
                        c = colors_drv[idx % len(colors_drv)]
                        rtype = html.escape(str(route.get("route_type", route_names_drv[idx] if idx < len(route_names_drv) else f"Route {idx+1}")))
                        eta_v = int(route.get("eta", 0) or 0)
                        dist_v = route.get("dist", 0)
                        _alt_cells.append(
                            f"""<div style="position:relative; overflow:hidden; border-radius:14px; padding:14px 16px;
                                background:linear-gradient(165deg, rgba(12,14,24,0.92), rgba(6,8,16,0.96));
                                border:1px solid rgba(255,255,255,0.08); box-shadow:0 8px 32px rgba(0,0,0,0.45), 0 0 0 1px {c}33, inset 0 1px 0 rgba(255,255,255,0.06);">
                                <div style="position:absolute; left:0; top:0; bottom:0; width:3px; background:linear-gradient(180deg,{c},{c}88); border-radius:14px 0 0 14px;"></div>
                                <div style="font-size:9px; letter-spacing:0.12em; color:{c}; font-weight:700; font-family:JetBrains Mono,sans-serif; margin-bottom:6px;">{rtype.upper()}</div>
                                <div style="font-family:Orbitron,sans-serif; font-size:24px; font-weight:700; color:#f1f5f9; line-height:1;">{eta_v}<span style="font-size:11px; color:#64748b; font-weight:500;"> min</span></div>
                                <div style="font-size:11px; color:#94a3b8; margin-top:4px; font-family:JetBrains Mono,sans-serif;">{dist_v} km</div>
                            </div>"""
                        )
                    _alt_row = "".join(_alt_cells)
                    st.markdown(
                        f"""
                        <div style="margin:18px 0 8px 0;">
                            <div style="font-size:11px; letter-spacing:0.2em; color:#64748b; font-weight:600; margin-bottom:10px; font-family:JetBrains Mono,sans-serif;">ROUTE OPTIONS</div>
                            <div style="border-radius:22px; padding:24px 26px; position:relative; overflow:hidden;
                                background:linear-gradient(135deg, rgba(255,0,60,0.18) 0%, rgba(15,12,28,0.94) 45%, rgba(0,40,50,0.9) 100%);
                                border:1px solid rgba(255,0,80,0.35);
                                box-shadow:0 0 60px rgba(255,0,60,0.12), 0 20px 50px rgba(0,0,0,0.5), inset 0 1px 0 rgba(255,255,255,0.1);">
                                <div style="position:absolute; top:-40px; right:-40px; width:140px; height:140px; border-radius:50%; background:radial-gradient(circle, rgba(255,0,80,0.25), transparent 70%); pointer-events:none;"></div>
                                <div style="position:relative; display:flex; justify-content:space-between; align-items:flex-end; flex-wrap:wrap; gap:20px;">
                                    <div>
                                        <div style="display:inline-flex; align-items:center; gap:8px; margin-bottom:8px;">
                                            <span style="background:linear-gradient(90deg,#ff0050,#ff4080); color:#fff; font-size:9px; font-weight:800; letter-spacing:0.15em; padding:4px 10px; border-radius:999px; font-family:JetBrains Mono,sans-serif;">OPTIMAL</span>
                                            <span style="color:#94a3b8; font-size:12px; font-family:Exo 2,sans-serif;">{_best_label}</span>
                                        </div>
                                        <div style="font-family:Orbitron,sans-serif; font-size:clamp(36px,8vw,52px); font-weight:800; color:#fff; line-height:1; text-shadow:0 0 40px rgba(255,0,80,0.45), 0 2px 20px rgba(0,0,0,0.8);">
                                            {_best_eta}<span style="font-size:18px; font-weight:500; color:#cbd5e1; margin-left:4px;">min</span>
                                        </div>
                                    </div>
                                    <div style="text-align:right; min-width:120px;">
                                        <div style="font-size:10px; letter-spacing:0.2em; color:#64748b; font-family:JetBrains Mono,sans-serif;">DISTANCE</div>
                                        <div style="font-size:26px; font-weight:700; color:#e2e8f0; font-family:Orbitron,sans-serif;">{_best_dist}<span style="font-size:13px; color:#64748b; margin-left:4px;">km</span></div>
                                    </div>
                                </div>
                                <p style="position:relative; margin:16px 0 0 0; padding-top:14px; border-top:1px solid rgba(255,255,255,0.07); color:#94a3b8; font-size:13px; line-height:1.5; font-family:Exo 2,sans-serif;">
                                    Best ETA for this origin → destination. Map below shows all four paths; <strong style="color:#f472b6;">red</strong> is this run.
                                </p>
                            </div>
                            <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(148px, 1fr)); gap:12px; margin-top:14px;">
                                {_alt_row}
                            </div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )
                    st.caption("Compare times above — scroll the map to see how alternates differ.")
                    st.markdown("**🗺️ Route map — all 4 alternatives**")
                    st.caption("🔴 Fastest · 🔵 Alt 1 · 🟡 Alt 2 · 🟢 Alt 3 — recommended route shown bold.")
                    drv_clat, drv_clon, drv_zoom = get_map_center_and_zoom(drv_routes, [s_coords, d_coords])
                    drv_pydeck_routes = []
                    for i, route in enumerate(drv_routes[:4]):
                        coords = route.get("coords", [])
                        if coords:
                            drv_pydeck_routes.append({"coords": densify_route_coords(coords), "color": colors_drv[i % len(colors_drv)]})
                    current_gps = [st.session_state.gps_lat, st.session_state.gps_lon]
                    drv_gps_point = [{"lat": current_gps[0], "lon": current_gps[1], "radius": 90, "color": "#4CAF50", "name": "📍 CURRENT LOCATION"}]
                    _map_style_drv = DEFAULT_MAPBOX_STYLE if _mapbox_configured() else ("https://assets.vector.hereapi.com/styles/berlin/base/mapbox/tilezen?apikey=" + HERE_API_KEY) if HERE_API_KEY else None
                    _map_key_drv = MAPBOX_ACCESS_TOKEN if _mapbox_configured() else None
                    drv_deck = build_route_map(drv_clat, drv_clon, drv_zoom, routes=drv_pydeck_routes, origin=s_coords, destination=d_coords, origin_name=org_start, destination_name=dst_start, points=drv_gps_point, height=450, map_style=_map_style_drv, mapbox_key=_map_key_drv, highlight_route_index=0)
                    st.pydeck_chart(drv_deck, use_container_width=True)
                    st.caption(f"💡 Best: {drv_routes[0].get('route_type', 'Fastest')} — {drv_routes[0].get('eta', 0)} min • {drv_routes[0].get('dist', 0)} km")
                    try:
                        gm_url = f"https://www.google.com/maps/dir/?api=1&origin={s_coords[0]},{s_coords[1]}&destination={d_coords[0]},{d_coords[1]}&travelmode=driving"
                        st.link_button("📍 Open route in Google Maps", gm_url, help="Navigate with Google Maps")
                    except (TypeError, ValueError, IndexError):
                        pass
                    st.markdown("---")
                    best_route = drv_routes[0]
                    quick_eta = best_route.get("eta", 0)
                    quick_dist = best_route.get("dist", 0)
                    st.markdown(f"""
                    <div class="mission-shell" style="padding:12px 14px; margin-top:6px;">
                        <div style="display:flex; gap:18px; flex-wrap:wrap; align-items:center;">
                            <div><span class="k">Recommended</span><div class="v">{html.escape(str(best_route.get('route_type', 'Fastest')))}</div></div>
                            <div><span class="k">ETA</span><div class="v">{quick_eta} min</div></div>
                            <div><span class="k">Distance</span><div class="v">{quick_dist} km</div></div>
                        </div>
                    </div>
                    """, unsafe_allow_html=True)
                    btn_col1, btn_col2, btn_col3 = st.columns([2, 1, 1])
                    with btn_col1:
                        if st.button("🚀 Start Run", key="drv_start_btn_mission", use_container_width=True, type="primary"):
                            mid_drv = f"DRV-{int(time.time())}"
                            try:
                                conn = db.get_conn()
                                c = conn.cursor()
                                now = datetime.datetime.now()
                                if db.is_postgres():
                                    c.execute("""INSERT INTO missions (created_at, mission_id, origin, destination, priority, assigned_driver_id, status, notes, accepted_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""", (now, mid_drv, org_start, dst_start, prio_start, st.session_state.driver_id, "ACCEPTED", "Driver-initiated", now))
                                else:
                                    c.execute("""INSERT INTO missions (created_at, mission_id, origin, destination, priority, assigned_driver_id, status, notes, accepted_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""", (now, mid_drv, org_start, dst_start, prio_start, st.session_state.driver_id, "ACCEPTED", "Driver-initiated", now))
                                conn.commit()
                                conn.close()
                                log_activity("START_RUN", st.session_state.driver_id, mid_drv)
                                send_msg("STATUS", f"Driver-initiated run: {mid_drv} — {st.session_state.driver_id} {org_start} → {dst_start}")
                                st.session_state.active_org = org_start
                                st.session_state.active_dst = dst_start
                                st.session_state.status = "EN_ROUTE"
                                st.session_state.active_mission_id = mid_drv
                                # Keep current GPS location, don't override with hospital coords
                                # coords = HOSPITALS.get(org_start, DEFAULT_MAP_CENTER)
                                # st.session_state.gps_lat, st.session_state.gps_lon = coords[0], coords[1]
                                update_server(org_start, dst_start, "EN_ROUTE")
                                st.session_state.route_alternatives = drv_routes
                                st.session_state.route_selection_pending = True
                                st.session_state.drv_start_routes = None
                                st.session_state.drv_routes_fetch_key = None
                                heartbeat()
                                st.success(f"✅ Run {mid_drv} started! HQ can see it.")
                                st.balloons()
                                st.rerun()
                            except Exception as e:
                                st.error(f"Failed to start run: {str(e)}")
                                st.rerun()
                    with btn_col2:
                        nav_url = f"https://www.google.com/maps/dir/?api=1&origin={s_coords[0]},{s_coords[1]}&destination={d_coords[0]},{d_coords[1]}&travelmode=driving"
                        st.link_button("📍 Maps", nav_url)
                    with btn_col3:
                        if st.button("🔄 Refresh Routes", key="refresh_drv_routes_mission", use_container_width=True):
                            st.session_state.drv_routes_fetch_key = None
                            st.rerun()
                else:
                    st.info("No routes yet. Click **Get Routes** above to load 4 route alternatives.")
            else:
                st.info("👆 Select origin & destination (different), then click **Get Routes**.")

with tab_comms:
    st.markdown("""
    <style>
    .comms-log-row {
        padding: 10px 14px;
        border-bottom: 1px solid rgba(255,255,255,0.05);
        font-family: 'JetBrains Mono', monospace;
        font-size: 12px;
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
        min-width: 70px;
    }
    .comms-sender {
        color: #e5e7eb;
        font-weight: 600;
        min-width: 80px;
    }
    .comms-type {
        color: #9ca3af;
        font-size: 10px;
        text-transform: uppercase;
        min-width: 70px;
    }
    .comms-message {
        color: #d1d5db;
        flex: 1;
    }
    </style>
    """, unsafe_allow_html=True)
    
    # Clean Professional Header
    st.markdown("""
    <div style="background:rgba(15,20,30,0.8); border:1px solid rgba(255,255,255,0.08); border-radius:12px; padding:18px; margin-bottom:18px;">
        <div style="display:flex; align-items:center; justify-content:space-between;">
            <div>
                <h2 style="margin:0; color:#00f3ff; font-family:'Inter',sans-serif; font-size:22px; font-weight:600;">Communications</h2>
                <p style="margin:6px 0 0; color:#9ca3af; font-size:12px;">Real-time dispatch log • Auto-refresh every 3s</p>
            </div>
            <div style="background:rgba(0,243,255,0.1); border-radius:8px; padding:6px 10px; border:1px solid rgba(0,243,255,0.3);">
                <div style="color:#00f3ff; font-size:11px; font-weight:600; display:flex; align-items:center; gap:4px;">
                    <span>🟢</span><span>LIVE</span>
                </div>
            </div>
        </div>
    </div>
    """, unsafe_allow_html=True)

    if (
        st.session_state.get("route_selection_pending")
        and st.session_state.get("route_alternatives")
        and st.session_state.get("status") == "EN_ROUTE"
    ):
        st.info("🛣️ **Route not selected yet** — go to **🎯 Mission** to choose a route (this tab is Comms only).")

    try:
        import comms_store as cs
    except Exception:
        cs = None

    # Message Input
    input_col1, input_col2 = st.columns([3, 1])
    with input_col1:
        custom_text = st.text_input("Message", placeholder="Enter message to send to HQ...", key="custom_msg", label_visibility="visible")
    with input_col2:
        send_btn = st.button("Send", key="send_msg_btn", use_container_width=True, type="primary")
    
    if send_btn and custom_text and custom_text.strip():
        if cs:
            cs.send_from_driver(st.session_state.driver_id, custom_text.strip(), "STATUS")
        send_msg("STATUS", custom_text.strip())
        st.toast("Message sent to HQ", icon="✅")
        st.rerun()
    elif send_btn:
        st.warning("Please enter a message.")
    
    # Quick Actions
    quick_cols = st.columns(4)
    with quick_cols[0]:
        if st.button("Copy", key="qc1", use_container_width=True):
            if cs:
                cs.send_from_driver(st.session_state.driver_id, "Copy. Acknowledged.", "STATUS")
            send_msg("STATUS", "Copy. Acknowledged.")
            st.toast("Copy sent", icon="✅"); st.rerun()
    with quick_cols[1]:
        if st.button("SOS", key="qsos", use_container_width=True, type="primary"):
            if cs:
                cs.send_from_driver(st.session_state.driver_id, f"SOS - EMERGENCY at ({st.session_state.gps_lat:.4f}, {st.session_state.gps_lon:.4f})", "CRITICAL")
            send_msg("CRITICAL", f"SOS - EMERGENCY at ({st.session_state.gps_lat:.4f}, {st.session_state.gps_lon:.4f})")
            st.toast("SOS sent to HQ!", icon="🆘"); st.rerun()
    with quick_cols[2]:
        if st.button("Green Wave", key="qgreen", use_container_width=True):
            if cs:
                cs.send_from_driver(st.session_state.driver_id, "GREEN WAVE REQUEST", "REQUEST")
            send_msg("REQUEST", "GREEN WAVE REQUEST")
            st.toast("Green Wave requested", icon="🟢"); st.rerun()
    with quick_cols[3]:
        if st.button("Location", key="qloc", use_container_width=True):
            if cs:
                cs.send_from_driver(st.session_state.driver_id, f"LOCATION: ({st.session_state.gps_lat:.4f}, {st.session_state.gps_lon:.4f})", "STATUS")
            send_msg("STATUS", f"LOCATION: ({st.session_state.gps_lat:.4f}, {st.session_state.gps_lon:.4f})")
            st.toast("Location shared", icon="📍"); st.rerun()
    
    st.markdown("---")
    
    # Professional log feed (auto-refreshing with notifications) - FIXED AUTO-SCROLL
    @st.fragment(run_every=3)
    def _comms_log_driver():
        # Track message count for notifications
        last_count = st.session_state.get("driver_comms_last_msg_count", 0)
        
        if cs:
            messages = cs.get_messages_for_driver(st.session_state.driver_id, limit=50)
            
            # NOTIFICATION: Check for new messages
            if len(messages) > last_count and last_count > 0:
                new_msgs = messages[:len(messages) - last_count]
                for nm in reversed(new_msgs):
                    if nm.get("direction") == "in":  # Only notify for incoming HQ messages
                        typ = nm.get("type", "")
                        icon = "🚨" if typ == "CRITICAL" else "🟢" if "GREEN" in typ else "📡"
                        msg_preview = (nm.get("message", "") or "")[:50]
                        st.toast(f"{icon} New from HQ: {msg_preview}...", icon=icon)
            st.session_state["driver_comms_last_msg_count"] = len(messages)
            
            if not messages:
                st.info("No messages yet. Send a message above to start.")
            else:
                # Fixed-height scrollable container to prevent auto-scroll
                st.markdown("""
                <style>
                .comms-feed-container {
                    max-height: 500px;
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
                <div class="comms-feed-container" id="driver-comms-feed">
                """, unsafe_allow_html=True)
                
                # Log header
                st.markdown("""
                <div style="display:flex; padding:8px 14px; background:rgba(15,20,30,0.6); border-bottom:2px solid rgba(255,255,255,0.1); font-weight:600; font-size:11px; color:#9ca3af; font-family:'JetBrains Mono',monospace; position:sticky; top:0; z-index:10;">
                    <div class="comms-timestamp" style="min-width:80px;">TIME</div>
                    <div class="comms-sender" style="min-width:100px;">FROM</div>
                    <div class="comms-type" style="min-width:80px;">TYPE</div>
                    <div class="comms-message">MESSAGE</div>
                </div>
                """, unsafe_allow_html=True)
                
                # Display messages (newest first) - Grouped by time
                prev_date = None
                for m in messages:
                    ts = m.get("ts") or ""
                    try:
                        if isinstance(ts, str):
                            try:
                                dt = datetime.datetime.fromisoformat(ts.replace('Z', '+00:00'))
                                ts_display = dt.strftime("%H:%M:%S")
                                msg_date = dt.strftime("%Y-%m-%d")
                            except:
                                try:
                                    dt = datetime.datetime.fromtimestamp(float(ts))
                                    ts_display = dt.strftime("%H:%M:%S")
                                    msg_date = dt.strftime("%Y-%m-%d")
                                except:
                                    ts_display = str(ts)[:8] if len(ts) >= 8 else "—"
                                    msg_date = None
                        else:
                            dt = ts
                            ts_display = dt.strftime("%H:%M:%S") if hasattr(dt, 'strftime') else "—"
                            msg_date = dt.strftime("%Y-%m-%d") if hasattr(dt, 'strftime') else None
                    except:
                        ts_display = str(ts)[:8] if isinstance(ts, str) and len(ts) >= 8 else "—"
                        msg_date = None
                    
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
                    
                    direction = m.get("direction", "in")
                    typ = m.get("type", "")
                    msg = m.get("message", "")
                    sender = "HQ" if direction == "in" else "You"
                    
                    # Determine row class
                    row_class = ""
                    if typ == "CRITICAL":
                        row_class = "critical"
                    elif typ == "REQUEST":
                        row_class = "request"
                    elif direction == "in":
                        row_class = "hq"
                    
                    # Type badge color
                    type_color = "#9ca3af"
                    if typ == "CRITICAL":
                        type_color = "#ff003c"
                    elif typ == "REQUEST":
                        type_color = "#ffcc00"
                    elif direction == "in":
                        type_color = "#00f3ff"
                    
                    # Status indicator (sent/delivered)
                    status_indicator = "✓" if direction == "out" else ""
                    status_color = "#00ff9d" if direction == "out" else ""
                    
                    st.markdown(f"""
                    <div class="comms-log-row {row_class}" style="display:flex; align-items:center; gap:12px; position:relative;">
                        <div class="comms-timestamp" style="min-width:80px;">{ts_display}</div>
                        <div class="comms-sender" style="min-width:100px; color:{'#00f3ff' if direction == 'in' else '#e5e7eb'};">{sender}</div>
                        <div class="comms-type" style="min-width:80px; color:{type_color};">{typ}</div>
                        <div class="comms-message" style="flex:1;">{html.escape(str(msg))}</div>
                        <div style="color:{status_color}; font-size:12px; min-width:20px;">{status_indicator}</div>
                    </div>
                    """, unsafe_allow_html=True)
                
                # Close scrollable container
                st.markdown("</div>", unsafe_allow_html=True)
        else:
            st.info("💡 Comms store unavailable. Messages will be saved to database if connected.")
    
    _comms_log_driver()

# ==========================================
# TAB: STATS - Shift & Performance
# ==========================================
with tab_stats:
    st.markdown("### Shift statistics")
    
    shift_dur = int((time.time() - st.session_state.shift_start) / 60)
    
    try:
        conn = db.get_conn()
        completed = conn.execute(
            "SELECT COUNT(*) FROM missions WHERE status='COMPLETED' AND assigned_driver_id=?",
            (st.session_state.driver_id,)
        ).fetchone()[0]
        conn.close()
    except Exception:
        completed = 0
    
    stats_cols = st.columns([1, 1, 1, 1])
    with stats_cols[0]:
        st.markdown(f"""
        <div class="widget-box">
            <div class="w-title">Shift time</div>
            <div class="w-val">{shift_dur} min</div>
        </div>
        """, unsafe_allow_html=True)
    with stats_cols[1]:
        st.markdown(f"""
        <div class="widget-box">
            <div class="w-title">Missions done</div>
            <div class="w-val">{completed}</div>
        </div>
        """, unsafe_allow_html=True)
    with stats_cols[2]:
        status_label = "En route" if st.session_state.status == "EN_ROUTE" else "Idle"
        status_color = "#00ff88" if st.session_state.status == "EN_ROUTE" else "#00f5ff"
        st.markdown(f"""
        <div class="widget-box">
            <div class="w-title">Status</div>
            <div class="w-val" style="color:{status_color};">{status_label}</div>
        </div>
        """, unsafe_allow_html=True)
    with stats_cols[3]:
        avg_speed = 55 if st.session_state.status == "EN_ROUTE" else 0
        st.markdown(f"""
        <div class="widget-box">
            <div class="w-title">Avg speed</div>
            <div class="w-val">{avg_speed} km/h</div>
        </div>
        """, unsafe_allow_html=True)
    
    st.markdown("---")
    st.markdown("#### Performance")
    st.progress(min(0.95, 0.3 + completed * 0.15))
    st.caption("Performance score based on mission completion rate")
    
    st.markdown("---")
    st.markdown("#### Today's summary")
    st.info("Complete more missions to unlock detailed analytics.")

# ==========================================
# TAB: ALERTS - Nearby Hazards & Traffic
# ==========================================
with tab_alerts:
    st.markdown("### Nearby alerts")
    st.caption("Updates automatically every 5 seconds.")
    
    @st.fragment(run_every=5)
    def _alerts_live():
        try:
            conn = db.get_conn()
            hazards = pd.read_sql_query(
                "SELECT * FROM hazards ORDER BY id DESC LIMIT 15",
                conn
            )
            conn.close()
            
            if not hazards.empty:
                hazards["dist_km"] = hazards.apply(
                    lambda r: distance_km(st.session_state.gps_lat, st.session_state.gps_lon, r["lat"], r["lon"]),
                    axis=1
                )
                hazards = hazards.sort_values("dist_km")
                
                for _, h in hazards.head(8).iterrows():
                    dist = h.get("dist_km", 0)
                    if dist < 2:
                        color = "#ff0050"
                        badge = "CRITICAL"
                    elif dist < 5:
                        color = "#ff00ff"
                        badge = "NEARBY"
                    else:
                        color = "#00f5ff"
                        badge = "AHEAD"
                    h_type = str(h.get('type', 'Hazard'))[:60]
                    st.markdown(f"""
                    <div style="background:rgba(8,8,16,0.7); backdrop-filter:blur(8px); border-left:4px solid {color}; border-radius:14px; padding:18px; margin-bottom:14px; border:1px solid rgba(0,245,255,0.15); display:flex; align-items:center; justify-content:space-between; gap:16px; flex-wrap:wrap; box-shadow:0 4px 20px rgba(0,0,0,0.3);">
                        <div style="display:flex; align-items:flex-start; gap:14px; flex:1; min-width:200px;">
                            <span style="width:44px; height:44px; background:{color}22; border-radius:12px; display:flex; align-items:center; justify-content:center; font-size:22px; flex-shrink:0;">⚠️</span>
                            <div>
                                <div style="color:#e8e8f0; font-weight:700; font-size:14px; font-family:Exo 2,sans-serif;">{h_type}</div>
                                <div style="color:rgba(0,245,255,0.5); font-size:11px; margin-top:4px; font-family:JetBrains Mono,sans-serif;">Reported by driver</div>
                            </div>
                        </div>
                        <div style="display:flex; align-items:center; gap:10px; flex-shrink:0;">
                            <span style="background:{color}33; color:{color}; padding:8px 14px; border-radius:10px; font-size:10px; font-weight:700; font-family:JetBrains Mono,sans-serif; letter-spacing:2px;">{badge}</span>
                            <span style="color:{color}; font-weight:700; font-size:15px; font-family:JetBrains Mono,sans-serif;">{dist:.1f} km</span>
                        </div>
                    </div>
                    """, unsafe_allow_html=True)
            else:
                st.markdown("""
                <div style="background:rgba(8,8,16,0.7); backdrop-filter:blur(12px); border:1px solid rgba(0,255,136,0.4); border-left:4px solid #00ff88; border-radius:16px; padding:36px; text-align:center; box-shadow:0 8px 32px rgba(0,0,0,0.4), 0 0 30px rgba(0,255,136,0.08);">
                    <div style="font-size:44px; margin-bottom:14px;">✅</div>
                    <div style="color:#00ff88; font-weight:700; font-size:18px; font-family:Orbitron,sans-serif; letter-spacing:3px;">NO HAZARDS NEARBY</div>
                    <div style="color:rgba(0,245,255,0.6); font-size:14px; margin-top:8px; font-family:Exo 2,sans-serif;">Clear roads ahead</div>
                </div>
                """, unsafe_allow_html=True)
        except Exception:
            st.info("Unable to fetch hazards.")
    
    _alerts_live()
    
    st.markdown("---")
    st.markdown("#### Traffic status")
    st.markdown("""
    <div style="background:rgba(8,8,16,0.7); backdrop-filter:blur(8px); border:1px solid rgba(0,245,255,0.2); border-radius:16px; padding:20px; box-shadow:0 4px 20px rgba(0,0,0,0.3);">
        <div style="color:#00ff88; font-weight:700; font-size:15px; font-family:Orbitron,sans-serif; letter-spacing:3px;">LIVE TRAFFIC</div>
        <div style="color:rgba(0,245,255,0.6); font-size:13px; margin-top:8px; font-family:Exo 2,sans-serif;">Green Wave & V2X synced with HQ</div>
    </div>
    """, unsafe_allow_html=True)

# ==========================================
# TAB: MISSION HISTORY
# ==========================================
with tab_missions:
    st.markdown("### 📋 Mission History")
    
    try:
        conn = db.get_conn()
        my_missions = pd.read_sql_query(
            """
            SELECT mission_id, created_at, origin, destination, priority, status, completed_at, notes
            FROM missions
            WHERE assigned_driver_id = ?
            ORDER BY id DESC
            LIMIT 20
            """,
            conn,
            params=(st.session_state.driver_id,)
        )
        conn.close()
        
        if not my_missions.empty:
            for i, (_, m) in enumerate(my_missions.iterrows()):
                status = m.get("status", "?")
                status_color = "#00ff88" if status == "COMPLETED" else "#00f5ff" if status == "ACCEPTED" else "#ff00ff" if status == "DISPATCHED" else "#888"
                dst_name = m.get("destination", "?")
                dst_coords = HOSPITALS.get(dst_name)
                notes_raw = m.get("notes", "")
                prio = m.get("priority", "STANDARD")
                prio_colors = {"CRITICAL": "#ff003c", "HIGH": "#ffcc00", "MEDIUM": "#00f3ff", "STANDARD": "#888"}
                prio_color = prio_colors.get(prio, "#888")
                mid_s = html.escape(str(m.get("mission_id", "?")))
                prio_s = html.escape(str(prio))
                status_s = html.escape(str(status))
                org_s = html.escape(str(m.get("origin", "?")))
                dst_s = html.escape(str(dst_name))
                ct = m.get("created_at")
                created_s = html.escape(str(ct)) if pd.notna(ct) else ""
                if pd.notna(notes_raw) and str(notes_raw).strip():
                    notes_part = (
                        f'<div style="color:rgba(0,245,255,0.5); font-size:11px; margin-top:4px; font-style:italic;">'
                        f"📝 {html.escape(str(notes_raw))}</div>"
                    )
                else:
                    notes_part = ""
                # No leading spaces on HTML lines — Streamlit markdown treats 4+ space indent as a code block.
                card_html = f"""<div class="route-card" style="border-left-color:{status_color};">
<div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
<span style="color:#e8e8f0; font-weight:700; font-family:JetBrains Mono,sans-serif;">{mid_s}</span>
<div style="display:flex; gap:8px; align-items:center;">
<span style="color:{prio_color}; font-size:9px; font-family:JetBrains Mono,sans-serif; padding:2px 6px; background:rgba(0,0,0,0.3); border-radius:4px;">{prio_s}</span>
<span style="color:{status_color}; font-size:10px; font-family:JetBrains Mono,sans-serif; letter-spacing:2px;">{status_s}</span>
</div>
</div>
<div style="color:rgba(0,245,255,0.7); font-size:14px; margin-top:6px; font-family:Exo 2,sans-serif;">{org_s} → {dst_s}</div>
{notes_part}
<div style="color:rgba(0,245,255,0.4); font-size:11px; margin-top:6px; font-family:JetBrains Mono,sans-serif;">{created_s}</div>
</div>"""
                st.markdown(card_html, unsafe_allow_html=True)
                if dst_coords and len(dst_coords) >= 2:
                    nav_url = f"https://www.google.com/maps/dir/?api=1&destination={dst_coords[0]},{dst_coords[1]}&travelmode=driving"
                    st.link_button("📍 Navigate", nav_url)
        else:
            st.info("No mission history yet. Accept a mission or start a new run to get started!")
    except Exception as e:
        st.info(f"Unable to load mission history: {str(e)}")

# ==========================================
# Hospital Resources panel (dataframe first — HTML cards alone can be easy to miss / below fold)
# ==========================================
def _render_driver_hospital_resources_feed():
    try:
        rows, hq_capacity = _build_hospital_resource_rows()
        if not hq_capacity:
            st.info(
                "No bed/ER rows from HQ in the database yet — listing all known hospitals by **estimated drive time**. Sync hospital resources from **HQ** for ICU / casualty / ER."
            )
        if not HOSPITALS:
            st.error("Hospital directory is empty (HOSPITALS). Check shared_utils / import.")
            return
        if not rows:
            st.warning("No hospitals to show — HQ names may not match the driver hospital list.")
            return

        tbl = []
        for r in rows:
            eta_disp = r["eta"] if r["eta"] < 900 else None
            tbl.append(
                {
                    "Hospital": r["hospital"],
                    "ETA (min)": eta_disp,
                    "km": r.get("km"),
                    "ICU": r["icu"],
                    "Casualty": r["casualty"],
                    "ER": r["er"],
                    "ER full": "yes" if r["blocked"] else "—",
                }
            )
        st.markdown("#### 📍 Ranked list")
        st.dataframe(pd.DataFrame(tbl), use_container_width=True, hide_index=True)

        recommended = [r for r in rows if not r["blocked"]][:12]
        not_recommended = [r for r in rows if r["blocked"]][:12]

        cap = (
            "Sorted for **you** from last GPS. ICU / casualty / ER come from HQ when synced."
            if hq_capacity
            else "Sorted by **drive ETA** only until HQ publishes capacity."
        )
        st.caption(cap)

        def _eta_km_line(r):
            eta_ok = r["eta"] < 900
            eta_s = f"{r['eta']} min drive" if eta_ok else "ETA unavailable (set GPS / network)"
            if r.get("km") is not None:
                return f'<span>From you: <b>~{r["km"]} km</b></span><span> · </span><span>{eta_s}</span>'
            return f"<span>{eta_s}</span>"

        c1, c2, c3, c4 = st.columns(4)
        with c1:
            st.metric("Hospitals", len(rows))
        with c2:
            st.metric("OK to route", len([r for r in rows if not r["blocked"]]))
        with c3:
            st.metric("ER full (avoid)", len([r for r in rows if r["blocked"]]))
        best_eta_txt = "—"
        if recommended:
            be = recommended[0]["eta"]
            best_eta_txt = f"{be} min" if be < 900 else "—"
        with c4:
            st.metric("Quickest drive (est.)", best_eta_txt)

        st.markdown("#### ✅ Quick cards")
        if recommended:
            for i, r in enumerate(recommended):
                el = _eta_km_line(r)
                cap_line = (
                    f'<span>ICU <b>{r["icu"]}</b></span><span> · </span><span>Casualty <b>{r["casualty"]}</b></span><span> · </span><span>ER <b>{html.escape(r["er"])}</b></span>'
                    if hq_capacity
                    else '<span style="color:#94a3b8;">Bed/ER status will appear after HQ syncs the hospitals table.</span>'
                )
                card = f"""<div class="mission-side-card" style="border-left:3px solid #00ff9d;">
<div style="display:flex; justify-content:space-between; align-items:center; gap:10px;">
<div class="v">{html.escape(r["hospital"])}</div>
<span style="padding:2px 8px; border-radius:999px; border:1px solid #00ff9d55; background:#00ff9d22; color:#00ff9d; font-size:10px; font-weight:700;">FOR YOU</span>
</div>
<div style="display:flex; gap:12px; margin-top:8px; font-size:12px; color:#94a3b8; flex-wrap:wrap; font-family:JetBrains Mono,sans-serif;">{el}</div>
<div style="display:flex; gap:12px; margin-top:6px; font-size:12px; color:#cbd5e1; flex-wrap:wrap;">{cap_line}</div>
</div>"""
                st.markdown(card, unsafe_allow_html=True)
                _hc = HOSPITALS.get(r["hospital"])
                if _hc and len(_hc) >= 2:
                    st.link_button(
                        "📍 Navigate",
                        f"https://www.google.com/maps/dir/?api=1&destination={_hc[0]},{_hc[1]}&travelmode=driving",
                        use_container_width=True,
                    )
        elif rows:
            st.caption("No non–ER-full picks in the top list — see **ER full** section or the table above.")
        else:
            st.info("No hospitals to show (check HOSPITALS config).")

        if hq_capacity:
            st.markdown("#### 🚫 ER full — do not divert here")
            if not_recommended:
                for i, r in enumerate(not_recommended):
                    el = _eta_km_line(r)
                    card = f"""<div class="mission-side-card" style="border-left:3px solid #ff4d6d;">
<div style="display:flex; justify-content:space-between; align-items:center; gap:10px;">
<div class="v">{html.escape(r["hospital"])}</div>
<span style="padding:2px 8px; border-radius:999px; border:1px solid #ff4d6d55; background:#ff4d6d22; color:#ff4d6d; font-size:10px; font-weight:700;">ER FULL</span>
</div>
<div style="display:flex; gap:12px; margin-top:8px; font-size:12px; color:#94a3b8; flex-wrap:wrap; font-family:JetBrains Mono,sans-serif;">{el}</div>
<div style="display:flex; gap:12px; margin-top:6px; font-size:12px; color:#cbd5e1; flex-wrap:wrap;">
<span>ICU <b>{r["icu"]}</b></span><span> · </span><span>Casualty <b>{r["casualty"]}</b></span><span> · </span><span>ER <b>{html.escape(r["er"])}</b></span>
</div>
</div>"""
                    st.markdown(card, unsafe_allow_html=True)
                    _hc = HOSPITALS.get(r["hospital"])
                    if _hc and len(_hc) >= 2:
                        st.link_button(
                            "📍 Navigate",
                            f"https://www.google.com/maps/dir/?api=1&destination={_hc[0]},{_hc[1]}&travelmode=driving",
                            use_container_width=True,
                        )
            else:
                st.caption("No hospitals marked ER full.")
    except Exception as e:
        st.error(f"Could not load hospital resources: {e}")


# ==========================================
# TAB: HOSPITAL RESOURCES
# ==========================================
with tab_hresources:
    st.markdown("### 🏥 Hospital Resources")
    # Flush-left HTML — indented lines are rendered as Markdown code blocks.
    st.markdown(
        """<div class="mission-shell" style="margin-top:4px;">
<div class="title" style="font-size:18px;">Where to go from <span style="color:#00f5ff;">your position</span></div>
<div class="sub">Driver-only ranking: drive ETA + distance + bed/ER status. HQ maintains the numbers — you don’t edit a spreadsheet here.</div>
</div>""",
        unsafe_allow_html=True,
    )
    _render_driver_hospital_resources_feed()
    st.divider()
    if st.button("🔄 Refresh list", key="hospital_resources_refresh"):
        st.rerun()

with tab_settings:
    st.markdown("### Settings")
    
    st.markdown("#### Profile")
    _prof = get_driver_profile(st.session_state.driver_id)
    if _prof:
        st.markdown(f"""
        <div style="background:rgba(8,8,16,0.8); backdrop-filter:blur(12px); border:1px solid rgba(0,245,255,0.25); border-left:4px solid #00f5ff; border-radius:16px; padding:26px; box-shadow:0 8px 32px rgba(0,0,0,0.4), 0 0 30px rgba(0,245,255,0.06);">
            <div style="color:#00f5ff; font-weight:700; font-size:22px; font-family:Orbitron,sans-serif; letter-spacing:4px;">{_prof.get('driver_id', st.session_state.driver_id)}</div>
            <div style="color:rgba(0,245,255,0.7); font-size:14px; margin-top:6px; font-family:Exo 2,sans-serif;">{_prof.get('full_name') or '—'}</div>
            <div style="display:grid; grid-template-columns:1fr 1fr; gap:14px 28px; margin-top:20px; font-size:14px; font-family:Exo 2,sans-serif;">
                <div><span style="color:rgba(0,245,255,0.5); font-size:10px; font-family:JetBrains Mono,sans-serif;">VEHICLE</span><br><span style="color:#e8e8f0;">{_prof.get('vehicle_id') or '—'}</span></div>
                <div><span style="color:rgba(0,245,255,0.5); font-size:10px; font-family:JetBrains Mono,sans-serif;">BASE</span><br><span style="color:#e8e8f0;">{_prof.get('base_hospital') or '—'}</span></div>
                <div><span style="color:rgba(0,245,255,0.5); font-size:10px; font-family:JetBrains Mono,sans-serif;">PHONE</span><br><span style="color:#e8e8f0;">{_prof.get('phone') or '—'}</span></div>
            </div>
            <div style="color:#00ff88; font-size:11px; margin-top:18px; font-weight:700; font-family:JetBrains Mono,sans-serif; letter-spacing:2px;">● CONNECTED</div>
        </div>
        """, unsafe_allow_html=True)
    else:
        st.markdown(f"""
        <div style="background:rgba(8,8,16,0.8); backdrop-filter:blur(12px); border:1px solid rgba(0,245,255,0.25); border-left:4px solid #00f5ff; border-radius:16px; padding:26px; box-shadow:0 8px 32px rgba(0,0,0,0.4), 0 0 30px rgba(0,245,255,0.06);">
            <div style="color:#00f5ff; font-weight:700; font-size:22px; font-family:Orbitron,sans-serif; letter-spacing:4px;">{st.session_state.driver_id}</div>
            <div style="color:#00ff88; font-size:11px; margin-top:10px; font-weight:700; font-family:JetBrains Mono,sans-serif; letter-spacing:2px;">● CONNECTED</div>
        </div>
        """, unsafe_allow_html=True)
    
    st.markdown("---")
    st.markdown("#### Favourite hospitals")
    st.caption("Add hospitals to show at top in Manual Navigation")
    fav_default = [h for h in (st.session_state.favourite_hospitals or []) if h in HOSPITALS]
    fav_hospitals = st.multiselect("Select favourites", sorted(HOSPITALS.keys()), default=fav_default, key="fav_hospitals")
    st.session_state.favourite_hospitals = [h for h in fav_hospitals if h in HOSPITALS]
    
    st.markdown("---")
    st.markdown("#### Navigation")
    st.caption("Voice turn-by-turn and live traffic updates — coming in future release")
    
    st.markdown("---")
    st.markdown("#### App info")
    st.markdown("""
    <div style="color:rgba(0,245,255,0.6); font-size:13px; margin-top:24px; font-family:Exo 2,sans-serif;">
        <span style="color:#00f5ff; font-weight:700; font-family:Orbitron,sans-serif;">TITAN DRIVER OS v52</span> - Real-time sync with HQ<br>
        <span style="color:rgba(0,245,255,0.4); font-size:12px;">Missions, comms, location - all shared via HQ</span>
    </div>
    """, unsafe_allow_html=True)