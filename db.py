"""
Shared database module: SQLite locally, PostgreSQL when DATABASE_URL is set.
Used by App.py (HQ) and driverapp.py (driver app). Same file path = shared DB when local.
"""
import os
import sqlite3
import datetime

_DATABASE_URL = os.environ.get("DATABASE_URL")
_APP_DIR = os.path.dirname(os.path.abspath(__file__))
_SQLITE_PATH = os.path.join(_APP_DIR, "titan.db")

DEFAULT_HOSPITAL_RESOURCES = [
    # name, icu_beds, casualty_beds, status, latitude, longitude, priority_score
    ("Aster Medcity (Cheranallur)", 24, 42, "Normal", 10.0441, 76.2778, 0.0),
    ("Amrita AIMS (Edappally)", 30, 48, "Normal", 10.0336, 76.2921, 0.0),
    ("Medical Trust Hospital (MG Road)", 14, 26, "Normal", 9.9658, 76.2858, 0.0),
    ("Renai Medicity (Palarivattom)", 12, 22, "Normal", 10.0078, 76.3055, 0.0),
    ("VPS Lakeshore (Nettoor)", 18, 32, "Normal", 9.9324, 76.3077, 0.0),
    ("Lisie Hospital (Kaloor)", 10, 20, "Normal", 9.9934, 76.2878, 0.0),
    ("Sunrise Hospital (Kakkanad)", 11, 21, "Normal", 10.0068, 76.3311, 0.0),
    ("Rajagiri Hospital (Aluva)", 16, 30, "Normal", 10.1206, 76.3532, 0.0),
    ("Kinder Hospital (Pathadipalam)", 8, 16, "Normal", 10.0315, 76.3085, 0.0),
    ("General Hospital (Ernakulam)", 13, 28, "Normal", 9.9735, 76.2819, 0.0),
]


def is_postgres():
    return bool(_DATABASE_URL)


def get_conn():
    """Return a connection. For SQLite it's a real connection; for PostgreSQL a thin wrapper so conn.execute() works."""
    if _DATABASE_URL:
        return _pg_connection()
    return sqlite3.connect(_SQLITE_PATH)


class _PgConn:
    """Wrapper so conn.execute(...).fetchone()/fetchall() work like SQLite."""
    def __init__(self):
        import psycopg2
        self._conn = psycopg2.connect(_DATABASE_URL)
        self._conn.autocommit = False

    def execute(self, query, params=None):
        params = params if params is not None else ()
        cur = self._conn.cursor()
        cur.execute(query, params)
        return cur

    def cursor(self):
        return self._conn.cursor()

    def commit(self):
        self._conn.commit()

    def close(self):
        self._conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def _pg_connection():
    return _PgConn()


def init_db(hash_password):
    """Create all tables. Uses SQLite or PostgreSQL based on DATABASE_URL. Optionally seeds default operator."""
    if _DATABASE_URL:
        _init_pg(hash_password)
    else:
        _init_sqlite(hash_password)


def _init_sqlite(hash_password):
    conn = sqlite3.connect(_SQLITE_PATH)
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS mission_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT,
            mission_id TEXT,
            origin TEXT,
            destination TEXT,
            priority TEXT,
            time_saved REAL,
            co2_saved REAL,
            avg_speed REAL
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS driver_state (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            driver_id TEXT,
            origin TEXT,
            destination TEXT,
            current_lat REAL,
            current_lon REAL,
            speed REAL,
            status TEXT,
            timestamp TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS hazards (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lat REAL,
            lon REAL,
            type TEXT,
            timestamp TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS signal_status (
            stop_id TEXT PRIMARY KEY,
            status TEXT,
            last_updated TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS driver_accounts (
            driver_id TEXT PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            full_name TEXT,
            phone TEXT,
            vehicle_id TEXT,
            base_hospital TEXT,
            created_at TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS drivers (
            driver_id TEXT PRIMARY KEY,
            status TEXT,
            current_lat REAL,
            current_lon REAL,
            last_seen TEXT,
            speed REAL,
            origin TEXT,
            destination TEXT,
            active_mission_id TEXT,
            clearance_status TEXT,
            selected_route_id TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS missions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT,
            mission_id TEXT UNIQUE,
            origin TEXT,
            destination TEXT,
            priority TEXT,
            assigned_driver_id TEXT,
            status TEXT,
            notes TEXT,
            eta_minutes REAL,
            eta_updated_at TEXT,
            accepted_at TEXT,
            completed_at TEXT,
            cancel_reason TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS mission_declines (
            mission_id TEXT,
            driver_id TEXT,
            declined_at TEXT,
            reason TEXT,
            PRIMARY KEY (mission_id, driver_id)
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS mission_templates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            origin TEXT,
            destination TEXT,
            priority TEXT,
            created_at TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS driver_comms (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT,
            driver_id TEXT,
            status TEXT,
            message TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS activity_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT,
            action TEXT,
            actor TEXT,
            details TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS operators (
            username TEXT PRIMARY KEY,
            password TEXT NOT NULL,
            display_name TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS hospitals (
            hospital_name TEXT PRIMARY KEY,
            icu_beds_available INTEGER NOT NULL DEFAULT 0,
            casualty_beds_available INTEGER NOT NULL DEFAULT 0,
            er_status TEXT NOT NULL DEFAULT 'Normal',
            latitude REAL,
            longitude REAL,
            priority_score REAL NOT NULL DEFAULT 0,
            last_updated TEXT
        )
    """)
    # Backward-compatible migration for existing databases.
    for alter_sql in (
        "ALTER TABLE hospitals ADD COLUMN latitude REAL",
        "ALTER TABLE hospitals ADD COLUMN longitude REAL",
        "ALTER TABLE hospitals ADD COLUMN priority_score REAL NOT NULL DEFAULT 0",
        "ALTER TABLE hospitals ADD COLUMN casualty_beds_available INTEGER NOT NULL DEFAULT 0",
    ):
        try:
            cur.execute(alter_sql)
        except Exception:
            pass

    for alter_sql in (
        "ALTER TABLE missions ADD COLUMN reroute_proposed_destination TEXT",
        "ALTER TABLE missions ADD COLUMN reroute_proposed_at TEXT",
        "ALTER TABLE missions ADD COLUMN picked_up_at TEXT",
        "ALTER TABLE missions ADD COLUMN arrived_hospital_at TEXT",
    ):
        try:
            cur.execute(alter_sql)
        except Exception:
            pass

    # Seed default operator if none
    try:
        cur.execute("SELECT 1 FROM operators LIMIT 1")
        if cur.fetchone() is None and hash_password:
            cur.execute(
                "INSERT INTO operators (username, password, display_name) VALUES (?, ?, ?)",
                ("admin", hash_password("admin"), "Admin")
            )
    except Exception:
        pass

    now = datetime.datetime.utcnow().isoformat()
    for hospital_name, icu_beds_available, casualty_beds_available, er_status, latitude, longitude, priority_score in DEFAULT_HOSPITAL_RESOURCES:
        try:
            cur.execute(
                """
                INSERT OR IGNORE INTO hospitals (hospital_name, icu_beds_available, casualty_beds_available, er_status, latitude, longitude, priority_score, last_updated)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (hospital_name, int(icu_beds_available), int(casualty_beds_available), str(er_status), float(latitude), float(longitude), float(priority_score), now),
            )
            cur.execute(
                """
                UPDATE hospitals
                SET latitude=?, longitude=?
                WHERE hospital_name=? AND (latitude IS NULL OR longitude IS NULL)
                """,
                (float(latitude), float(longitude), hospital_name),
            )
            cur.execute(
                """
                UPDATE hospitals
                SET casualty_beds_available=COALESCE(casualty_beds_available, ?)
                WHERE hospital_name=?
                """,
                (int(casualty_beds_available), hospital_name),
            )
        except Exception:
            pass

    conn.commit()
    conn.close()


def _init_pg(hash_password):
    import psycopg2
    conn = psycopg2.connect(_DATABASE_URL)
    conn.autocommit = False
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS mission_logs (
            id SERIAL PRIMARY KEY,
            timestamp TIMESTAMP,
            mission_id TEXT,
            origin TEXT,
            destination TEXT,
            priority TEXT,
            time_saved REAL,
            co2_saved REAL,
            avg_speed REAL
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS driver_state (
            id SERIAL PRIMARY KEY,
            driver_id TEXT,
            origin TEXT,
            destination TEXT,
            current_lat DOUBLE PRECISION,
            current_lon DOUBLE PRECISION,
            speed REAL,
            status TEXT,
            timestamp TIMESTAMP
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS hazards (
            id SERIAL PRIMARY KEY,
            lat DOUBLE PRECISION,
            lon DOUBLE PRECISION,
            type TEXT,
            timestamp TIMESTAMP
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS signal_status (
            stop_id TEXT PRIMARY KEY,
            status TEXT,
            last_updated TIMESTAMP
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS driver_accounts (
            driver_id TEXT PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            full_name TEXT,
            phone TEXT,
            vehicle_id TEXT,
            base_hospital TEXT,
            created_at TIMESTAMP
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS drivers (
            driver_id TEXT PRIMARY KEY,
            status TEXT,
            current_lat DOUBLE PRECISION,
            current_lon DOUBLE PRECISION,
            last_seen TIMESTAMP,
            speed REAL,
            origin TEXT,
            destination TEXT,
            active_mission_id TEXT,
            clearance_status TEXT,
            selected_route_id TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS missions (
            id SERIAL PRIMARY KEY,
            created_at TIMESTAMP,
            mission_id TEXT UNIQUE,
            origin TEXT,
            destination TEXT,
            priority TEXT,
            assigned_driver_id TEXT,
            status TEXT,
            notes TEXT,
            eta_minutes REAL,
            eta_updated_at TIMESTAMP,
            accepted_at TIMESTAMP,
            completed_at TIMESTAMP,
            cancel_reason TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS mission_declines (
            mission_id TEXT,
            driver_id TEXT,
            declined_at TIMESTAMP,
            reason TEXT,
            PRIMARY KEY (mission_id, driver_id)
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS mission_templates (
            id SERIAL PRIMARY KEY,
            name TEXT,
            origin TEXT,
            destination TEXT,
            priority TEXT,
            created_at TIMESTAMP
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS driver_comms (
            id SERIAL PRIMARY KEY,
            timestamp TIMESTAMP,
            driver_id TEXT,
            status TEXT,
            message TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS activity_log (
            id SERIAL PRIMARY KEY,
            timestamp TIMESTAMP,
            action TEXT,
            actor TEXT,
            details TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS operators (
            username TEXT PRIMARY KEY,
            password TEXT NOT NULL,
            display_name TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS hospitals (
            hospital_name TEXT PRIMARY KEY,
            icu_beds_available INTEGER NOT NULL DEFAULT 0,
            casualty_beds_available INTEGER NOT NULL DEFAULT 0,
            er_status TEXT NOT NULL DEFAULT 'Normal',
            latitude DOUBLE PRECISION,
            longitude DOUBLE PRECISION,
            priority_score REAL NOT NULL DEFAULT 0,
            last_updated TIMESTAMP
        )
    """)
    for alter_sql in (
        "ALTER TABLE hospitals ADD COLUMN IF NOT EXISTS latitude DOUBLE PRECISION",
        "ALTER TABLE hospitals ADD COLUMN IF NOT EXISTS longitude DOUBLE PRECISION",
        "ALTER TABLE hospitals ADD COLUMN IF NOT EXISTS priority_score REAL NOT NULL DEFAULT 0",
        "ALTER TABLE hospitals ADD COLUMN IF NOT EXISTS casualty_beds_available INTEGER NOT NULL DEFAULT 0",
    ):
        try:
            cur.execute(alter_sql)
        except Exception:
            pass

    for alter_sql in (
        "ALTER TABLE missions ADD COLUMN IF NOT EXISTS reroute_proposed_destination TEXT",
        "ALTER TABLE missions ADD COLUMN IF NOT EXISTS reroute_proposed_at TIMESTAMP",
        "ALTER TABLE missions ADD COLUMN IF NOT EXISTS picked_up_at TIMESTAMP",
        "ALTER TABLE missions ADD COLUMN IF NOT EXISTS arrived_hospital_at TIMESTAMP",
    ):
        try:
            cur.execute(alter_sql)
        except Exception:
            pass

    try:
        cur.execute("SELECT 1 FROM operators LIMIT 1")
        if cur.fetchone() is None and hash_password:
            cur.execute(
                "INSERT INTO operators (username, password, display_name) VALUES (%s, %s, %s)",
                ("admin", hash_password("admin"), "Admin")
            )
    except Exception:
        pass

    now = datetime.datetime.utcnow()
    for hospital_name, icu_beds_available, casualty_beds_available, er_status, latitude, longitude, priority_score in DEFAULT_HOSPITAL_RESOURCES:
        try:
            cur.execute(
                """
                INSERT INTO hospitals (hospital_name, icu_beds_available, casualty_beds_available, er_status, latitude, longitude, priority_score, last_updated)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (hospital_name) DO NOTHING
                """,
                (hospital_name, int(icu_beds_available), int(casualty_beds_available), str(er_status), float(latitude), float(longitude), float(priority_score), now),
            )
            cur.execute(
                """
                UPDATE hospitals
                SET latitude = COALESCE(latitude, %s),
                    longitude = COALESCE(longitude, %s),
                    casualty_beds_available = COALESCE(casualty_beds_available, %s)
                WHERE hospital_name = %s
                """,
                (float(latitude), float(longitude), int(casualty_beds_available), hospital_name),
            )
        except Exception:
            pass

    conn.commit()
    conn.close()


# --- Mission reroute & timeline (shared HQ + driver app) ---

def mission_propose_reroute(mission_id, new_destination):
    """HQ sets a structured reroute proposal; driver accepts in app."""
    if not mission_id or not new_destination:
        return False
    try:
        conn = get_conn()
        c = conn.cursor()
        now = datetime.datetime.now()
        if is_postgres():
            c.execute(
                "UPDATE missions SET reroute_proposed_destination=%s, reroute_proposed_at=%s WHERE mission_id=%s",
                (str(new_destination), now, str(mission_id)),
            )
        else:
            c.execute(
                "UPDATE missions SET reroute_proposed_destination=?, reroute_proposed_at=? WHERE mission_id=?",
                (str(new_destination), now, str(mission_id)),
            )
        conn.commit()
        conn.close()
        return True
    except Exception:
        try:
            conn.close()
        except Exception:
            pass
        return False


def mission_get_reroute_proposal(mission_id):
    """Return proposed destination string or None."""
    if not mission_id:
        return None
    try:
        conn = get_conn()
        if is_postgres():
            row = conn.execute(
                "SELECT reroute_proposed_destination FROM missions WHERE mission_id=%s",
                (str(mission_id),),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT reroute_proposed_destination FROM missions WHERE mission_id=?",
                (str(mission_id),),
            ).fetchone()
        conn.close()
        if row and row[0]:
            return str(row[0]).strip() or None
    except Exception:
        pass
    return None


def mission_accept_reroute(mission_id, driver_id):
    """Apply proposed destination; clear proposal. Verifies assigned driver."""
    if not mission_id or not driver_id:
        return False
    try:
        conn = get_conn()
        c = conn.cursor()
        if is_postgres():
            row = conn.execute(
                "SELECT reroute_proposed_destination, assigned_driver_id FROM missions WHERE mission_id=%s",
                (str(mission_id),),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT reroute_proposed_destination, assigned_driver_id FROM missions WHERE mission_id=?",
                (str(mission_id),),
            ).fetchone()
        if not row or not row[0] or str(row[1] or "").strip() != str(driver_id).strip():
            conn.close()
            return False
        new_dest = str(row[0])
        if is_postgres():
            c.execute(
                """UPDATE missions SET destination=%s, reroute_proposed_destination=NULL, reroute_proposed_at=NULL
                   WHERE mission_id=%s AND assigned_driver_id=%s""",
                (new_dest, str(mission_id), str(driver_id)),
            )
        else:
            c.execute(
                """UPDATE missions SET destination=?, reroute_proposed_destination=NULL, reroute_proposed_at=NULL
                   WHERE mission_id=? AND assigned_driver_id=?""",
                (new_dest, str(mission_id), str(driver_id)),
            )
        conn.commit()
        conn.close()
        return True
    except Exception:
        try:
            conn.close()
        except Exception:
            pass
        return False


def mission_decline_reroute(mission_id, driver_id):
    """Clear proposal without changing destination."""
    if not mission_id or not driver_id:
        return False
    try:
        conn = get_conn()
        c = conn.cursor()
        if is_postgres():
            c.execute(
                """UPDATE missions SET reroute_proposed_destination=NULL, reroute_proposed_at=NULL
                   WHERE mission_id=%s AND assigned_driver_id=%s""",
                (str(mission_id), str(driver_id)),
            )
        else:
            c.execute(
                """UPDATE missions SET reroute_proposed_destination=NULL, reroute_proposed_at=NULL
                   WHERE mission_id=? AND assigned_driver_id=?""",
                (str(mission_id), str(driver_id)),
            )
        conn.commit()
        conn.close()
        return True
    except Exception:
        try:
            conn.close()
        except Exception:
            pass
        return False


def mission_mark_picked_up(mission_id, driver_id):
    if not mission_id or not driver_id:
        return False
    try:
        conn = get_conn()
        c = conn.cursor()
        now = datetime.datetime.now()
        if is_postgres():
            c.execute(
                "UPDATE missions SET picked_up_at=%s WHERE mission_id=%s AND assigned_driver_id=%s",
                (now, str(mission_id), str(driver_id)),
            )
        else:
            c.execute(
                "UPDATE missions SET picked_up_at=? WHERE mission_id=? AND assigned_driver_id=?",
                (now, str(mission_id), str(driver_id)),
            )
        conn.commit()
        conn.close()
        return True
    except Exception:
        try:
            conn.close()
        except Exception:
            pass
        return False


def mission_mark_arrived_hospital(mission_id, driver_id):
    if not mission_id or not driver_id:
        return False
    try:
        conn = get_conn()
        c = conn.cursor()
        now = datetime.datetime.now()
        if is_postgres():
            c.execute(
                "UPDATE missions SET arrived_hospital_at=%s WHERE mission_id=%s AND assigned_driver_id=%s",
                (now, str(mission_id), str(driver_id)),
            )
        else:
            c.execute(
                "UPDATE missions SET arrived_hospital_at=? WHERE mission_id=? AND assigned_driver_id=?",
                (now, str(mission_id), str(driver_id)),
            )
        conn.commit()
        conn.close()
        return True
    except Exception:
        try:
            conn.close()
        except Exception:
            pass
        return False


def mission_get_timeline(mission_id):
    """Return dict of timeline timestamps (raw DB values) or None."""
    if not mission_id:
        return None
    try:
        conn = get_conn()
        if is_postgres():
            row = conn.execute(
                """SELECT created_at, accepted_at, picked_up_at, arrived_hospital_at, completed_at
                   FROM missions WHERE mission_id=%s""",
                (str(mission_id),),
            ).fetchone()
        else:
            row = conn.execute(
                """SELECT created_at, accepted_at, picked_up_at, arrived_hospital_at, completed_at
                   FROM missions WHERE mission_id=?""",
                (str(mission_id),),
            ).fetchone()
        conn.close()
        if not row:
            return None
        return {
            "created_at": row[0],
            "accepted_at": row[1],
            "picked_up_at": row[2],
            "arrived_hospital_at": row[3],
            "completed_at": row[4],
        }
    except Exception:
        return None
