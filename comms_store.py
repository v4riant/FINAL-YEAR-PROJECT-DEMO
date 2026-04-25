"""
Communications store for HQ and Driver apps.
Works on Streamlit Cloud: uses JSON file when writable, otherwise in-memory fallback so the app never crashes.
"""
import os
import json
import uuid
from datetime import datetime

_APP_DIR = os.path.dirname(os.path.abspath(__file__))
_COMMS_FILE = os.path.join(_APP_DIR, "comms_data.json")
_MAX_MESSAGES = 200  # cap size for memory/session
_IN_MEMORY: list = []  # fallback when file not available (e.g. Streamlit Cloud read-only)


def _load():
    """Load messages: try file first, then in-memory."""
    global _IN_MEMORY
    if os.path.exists(_COMMS_FILE):
        try:
            with open(_COMMS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            out = data if isinstance(data, list) else []
            if len(out) > _MAX_MESSAGES:
                out = out[-_MAX_MESSAGES:]
            return out
        except Exception:
            pass
    return list(_IN_MEMORY)


def _save(messages):
    """Save to file; on failure keep in memory only (Streamlit Cloud safe)."""
    global _IN_MEMORY
    if len(messages) > _MAX_MESSAGES:
        messages = messages[-_MAX_MESSAGES:]
    _IN_MEMORY = list(messages)
    try:
        with open(_COMMS_FILE, "w", encoding="utf-8") as f:
            json.dump(messages, f, indent=0, ensure_ascii=False)
    except Exception:
        pass  # in-memory already updated


def add_message(sender, recipient, message, msg_type="STATUS"):
    """Append one message. sender/recipient: 'HQ' or driver_id; recipient can be 'ALL'."""
    messages = _load()
    messages.append({
        "id": str(uuid.uuid4())[:8],
        "ts": datetime.now().isoformat(),
        "sender": str(sender),
        "recipient": str(recipient),
        "message": str(message)[:500],
        "type": str(msg_type)[:50],
    })
    _save(messages)


def get_messages_for_driver(driver_id, limit=50):
    """Messages for driver: from HQ to this driver or to ALL, or sent by this driver."""
    driver_id = str(driver_id)
    messages = _load()
    out = []
    for m in reversed(messages):
        sender = str(m.get("sender", ""))
        recipient = str(m.get("recipient", ""))
        if sender == "HQ" and recipient in (driver_id, "ALL"):
            out.append({**m, "direction": "in"})
        elif sender == driver_id:
            out.append({**m, "direction": "out"})
        if len(out) >= limit:
            break
    return list(reversed(out))


def get_all_messages(limit=80):
    """All messages for HQ feed (newest last for display)."""
    messages = _load()
    return messages[-limit:] if len(messages) > limit else messages


def get_recent_for_driver(driver_id, limit=10):
    """Recent messages to driver (from HQ or ALL). For 'Recent from HQ' widget."""
    driver_id = str(driver_id)
    messages = _load()
    out = []
    for m in reversed(messages):
        if str(m.get("sender", "")) == "HQ" and str(m.get("recipient", "")) in (driver_id, "ALL"):
            out.append(m)
            if len(out) >= limit:
                break
    return list(reversed(out))


def send_from_driver(driver_id, message, msg_type="STATUS"):
    """Driver sends to HQ."""
    add_message(str(driver_id), "HQ", message, msg_type)


def send_from_hq(recipient, message, msg_type="HQ_BROADCAST"):
    """HQ sends to one driver or ALL."""
    add_message("HQ", recipient, message, msg_type)


def get_sender_driver_ids():
    """Unique driver IDs who have sent messages (for HQ filter dropdown)."""
    messages = _load()
    return sorted(set(m.get("sender", "") for m in messages if m.get("sender") and m.get("sender") != "HQ"))
