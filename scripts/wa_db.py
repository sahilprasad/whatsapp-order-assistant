"""Read-only access to the WhatsApp Desktop database on macOS.

WhatsApp Desktop (the Mac App Store app) keeps its chat history in a Core Data
SQLite file. We only ever open it read-only. Never write to it.
"""

import atexit
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.json"
STATE_PATH = ROOT / "state" / "state.json"

DEFAULT_CONFIG = {
    "db_path": "~/Library/Group Containers/group.net.whatsapp.WhatsApp.shared/ChatStorage.sqlite",
    # "all": every one-to-one chat except those in "exclude".
    # "list": only chats in "include".
    "client_mode": "all",
    "include": [],
    "exclude": [],
    # Only draft replies to messages newer than this (stops it from answering old chats on first run).
    "lookback_hours": 48,
    # How many recent messages of the client's own chat to show.
    "history_messages": 40,
    # How many similar past conversations (from other clients) to show.
    "similar_results": 5,
    # Map a chat id to a phone number when WhatsApp hides the number (ids ending in @lid).
    "phone_overrides": {},
    # Seconds to wait for WhatsApp to open the chat before pressing Return.
    "send_delay_seconds": 2.5,
    # Seconds to wait for the sent message to appear in the database.
    "verify_timeout_seconds": 20,
}

APPLE_EPOCH = 978307200  # Core Data dates count seconds from 2001-01-01 UTC.

# Best-effort labels for non-text messages. Unknown types show as [attachment].
MEDIA_LABELS = {
    1: "[photo]",
    2: "[video]",
    3: "[voice note]",
    4: "[contact card]",
    5: "[location]",
    8: "[document]",
    15: "[sticker]",
}
SYSTEM_TYPES = {6, 10}  # group events, system notices


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        with open(CONFIG_PATH) as f:
            cfg.update(json.load(f))
    if os.environ.get("WA_DB_PATH"):
        cfg["db_path"] = os.environ["WA_DB_PATH"]
    return cfg


def save_config(cfg):
    with open(CONFIG_PATH, "w") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)
        f.write("\n")


def load_state():
    if STATE_PATH.exists():
        with open(STATE_PATH) as f:
            return json.load(f)
    return {"drafted": {}}


def save_state(state):
    STATE_PATH.parent.mkdir(exist_ok=True)
    with open(STATE_PATH, "w") as f:
        json.dump(state, f, indent=2)


def connect(cfg):
    """Open the database read-only. Falls back to reading a temporary copy."""
    path = Path(os.path.expanduser(cfg["db_path"]))
    if not path.exists():
        sys.exit(
            f"WhatsApp database not found at:\n  {path}\n"
            "Make sure WhatsApp Desktop (the Mac App Store version) is installed, "
            "signed in, and has finished syncing."
        )
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
        con.execute("SELECT 1 FROM ZWAMESSAGE LIMIT 1").fetchone()
    except sqlite3.Error:
        # Copy the database (and its write-ahead log) and read the copy instead.
        tmp = Path(tempfile.mkdtemp(prefix="wa-snapshot-"))
        atexit.register(shutil.rmtree, tmp, ignore_errors=True)
        for suffix in ("", "-wal", "-shm"):
            src = Path(str(path) + suffix)
            if src.exists():
                shutil.copy2(src, tmp / (path.name + suffix))
        con = sqlite3.connect(str(tmp / path.name), timeout=5)
    con.row_factory = sqlite3.Row
    return con


def fmt_time(core_data_ts):
    if core_data_ts is None:
        return "?"
    return datetime.fromtimestamp(core_data_ts + APPLE_EPOCH).strftime("%Y-%m-%d %H:%M")


def to_core_data(unix_ts):
    return unix_ts - APPLE_EPOCH


def message_text(row):
    text = row["ZTEXT"]
    mtype = row["ZMESSAGETYPE"] or 0
    if mtype == 0:
        return text
    label = MEDIA_LABELS.get(mtype, "[attachment]")
    return f"{label} {text}" if text else label


def is_real_message(row):
    mtype = row["ZMESSAGETYPE"] or 0
    if mtype in SYSTEM_TYPES:
        return False
    if mtype == 0 and not row["ZTEXT"]:
        return False
    return True


def digits(s):
    return re.sub(r"\D", "", s or "")


def chat_phone(cfg, jid):
    overrides = cfg.get("phone_overrides", {})
    if jid in overrides:
        return digits(overrides[jid])
    if jid and jid.endswith("@s.whatsapp.net"):
        return jid.split("@")[0]
    return None


def all_individual_chats(con):
    rows = con.execute(
        """
        SELECT Z_PK, ZCONTACTJID, ZPARTNERNAME, ZLASTMESSAGEDATE
        FROM ZWACHATSESSION
        WHERE ZSESSIONTYPE = 0
          AND ZCONTACTJID IS NOT NULL
          AND ZCONTACTJID NOT LIKE '%@status'
          AND ZCONTACTJID NOT LIKE '%@broadcast'
        ORDER BY ZLASTMESSAGEDATE DESC
        """
    ).fetchall()
    return [dict(r) for r in rows]


def _matches(cfg, chat, entry):
    entry = str(entry).strip()
    if not entry:
        return False
    if entry == chat["ZCONTACTJID"]:
        return True
    phone = chat_phone(cfg, chat["ZCONTACTJID"])
    d = digits(entry)
    if phone and d and len(d) >= 6 and (phone.endswith(d) or d.endswith(phone)):
        return True
    name = chat["ZPARTNERNAME"] or ""
    return bool(name) and entry.lower() == name.lower()


def is_client(cfg, chat):
    if any(_matches(cfg, chat, e) for e in cfg.get("exclude", [])):
        return False
    if cfg.get("client_mode") == "list":
        return any(_matches(cfg, chat, e) for e in cfg.get("include", []))
    return True


def client_chats(con, cfg):
    return [c for c in all_individual_chats(con) if is_client(cfg, c)]


def find_chat(con, cfg, ident):
    """Find one chat by id, phone number or exact/partial name."""
    chats = all_individual_chats(con)
    exact = [c for c in chats if _matches(cfg, c, ident)]
    if len(exact) == 1:
        return exact[0]
    if not exact:
        low = ident.lower()
        exact = [c for c in chats if low in (c["ZPARTNERNAME"] or "").lower()]
        if len(exact) == 1:
            return exact[0]
    if not exact:
        sys.exit(f"No chat found for '{ident}'.")
    names = ", ".join(f"{c['ZPARTNERNAME']} ({c['ZCONTACTJID']})" for c in exact[:10])
    sys.exit(f"'{ident}' matches several chats: {names}. Use the chat id instead.")


def chat_messages(con, chat_pk, limit=None):
    sql = """
        SELECT Z_PK, ZISFROMME, ZTEXT, ZMESSAGETYPE, ZMESSAGEDATE
        FROM ZWAMESSAGE
        WHERE ZCHATSESSION = ?
        ORDER BY ZMESSAGEDATE DESC, Z_PK DESC
    """
    params = [chat_pk]
    if limit:
        sql += " LIMIT ?"
        params.append(limit * 2 + 20)  # extra room for skipped system rows
    rows = [r for r in con.execute(sql, params).fetchall() if is_real_message(r)]
    if limit:
        rows = rows[:limit]
    return list(reversed(rows))


def format_messages(rows, client_name="Client"):
    lines = []
    for r in rows:
        who = "Me" if r["ZISFROMME"] else client_name
        text = (message_text(r) or "").replace("\n", "\n    ")
        lines.append(f"[{fmt_time(r['ZMESSAGEDATE'])}] {who}: {text}")
    return "\n".join(lines)


def display_name(cfg, chat):
    return chat["ZPARTNERNAME"] or chat_phone(cfg, chat["ZCONTACTJID"]) or chat["ZCONTACTJID"]
