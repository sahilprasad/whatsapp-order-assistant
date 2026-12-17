#!/usr/bin/env python3
"""Send one approved reply through WhatsApp Desktop, then confirm it went out.

  python3 scripts/send.py --chat CHAT --text-file drafts/x.txt [--after MSG_ID] [--dry-run]

How it works:
  1. Opens whatsapp://send?phone=...&text=... so WhatsApp shows the chat with the reply typed in.
  2. Checks WhatsApp is the frontmost app, then presses Return.
  3. Watches the WhatsApp database until the sent message appears.

--after MSG_ID   Refuse to send if the client has written again since MSG_ID
                 (the draft may be out of date). Use --force to send anyway.
--dry-run        Open the chat with the reply typed in, but don't press Return.

Exit codes: 0 sent (or dry run), 1 refused/error, 2 Return pressed but not confirmed.
"""

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import wa_db

LOG_PATH = wa_db.ROOT / "logs" / "sent.log"


def normalize(text):
    return " ".join((text or "").split())


def osascript(script):
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip())
    return r.stdout.strip()


def frontmost_app():
    return osascript(
        'tell application "System Events" to get name of first application process whose frontmost is true'
    )


def max_message_pk(cfg):
    con = wa_db.connect(cfg)
    try:
        return con.execute("SELECT COALESCE(MAX(Z_PK), 0) FROM ZWAMESSAGE").fetchone()[0]
    finally:
        con.close()


def find_sent(cfg, after_pk, text):
    """Return (row, chat jid) of an outgoing message newer than after_pk with matching text."""
    con = wa_db.connect(cfg)
    try:
        rows = con.execute(
            """SELECT m.Z_PK, m.ZTEXT, s.ZCONTACTJID FROM ZWAMESSAGE m
               LEFT JOIN ZWACHATSESSION s ON s.Z_PK = m.ZCHATSESSION
               WHERE m.Z_PK > ? AND m.ZISFROMME = 1 AND m.ZTEXT IS NOT NULL""",
            (after_pk,),
        ).fetchall()
    finally:
        con.close()
    want = normalize(text)
    for r in rows:
        if normalize(r["ZTEXT"]) == want:
            return r
    return None


def log(entry):
    LOG_PATH.parent.mkdir(exist_ok=True)
    entry["time"] = datetime.now().isoformat(timespec="seconds")
    with open(LOG_PATH, "a") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--chat", required=True, help="chat id, phone number or contact name")
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--text-file")
    src.add_argument("--text")
    p.add_argument("--after", type=int, help="latest client message id the draft answered")
    p.add_argument("--force", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()

    if sys.platform != "darwin":
        sys.exit("send.py only runs on macOS with WhatsApp Desktop.")

    text = Path(args.text_file).read_text() if args.text_file else args.text
    text = text.strip()
    if not text:
        sys.exit("Refusing to send an empty message.")

    cfg = wa_db.load_config()
    con = wa_db.connect(cfg)
    chat = wa_db.find_chat(con, cfg, args.chat)
    jid = chat["ZCONTACTJID"]
    name = wa_db.display_name(cfg, chat)
    phone = wa_db.chat_phone(cfg, jid)
    if not phone:
        sys.exit(
            f"No phone number known for {name} ({jid}). Add it to phone_overrides in "
            f'config.json, e.g. "{jid}": "+15551234567".'
        )

    if args.after is not None and not args.force:
        rows = wa_db.chat_messages(con, chat["Z_PK"], limit=20)
        newer = [r for r in rows if not r["ZISFROMME"] and r["Z_PK"] > args.after]
        if newer:
            print(f"NOT SENT: {name} has sent {len(newer)} new message(s) since this draft was written:")
            print(wa_db.format_messages(newer, name))
            print("Redraft, or re-run with --force to send anyway.")
            return 1
    con.close()

    before = max_message_pk(cfg)
    url = f"whatsapp://send?phone={phone}&text={quote(text, safe='')}"
    subprocess.run(["open", url], check=True)
    time.sleep(float(cfg["send_delay_seconds"]))

    if args.dry_run:
        print(f"DRY RUN: opened the chat with {name} with the reply typed in. Nothing was sent.")
        return 0

    try:
        front = frontmost_app()
    except RuntimeError as e:
        print(f"NOT SENT: couldn't check the frontmost app ({e}). "
              "Grant Accessibility permission to the app running Codex.")
        return 1
    if front != "WhatsApp":
        print(f"NOT SENT: expected WhatsApp to be in front, but it's '{front}'. "
              "The reply may be typed into WhatsApp; check it and press Return yourself, or retry.")
        log({"status": "not_sent_wrong_app", "chat": jid, "name": name, "text": text})
        return 1

    try:
        osascript('tell application "System Events" to key code 36')  # Return
    except RuntimeError as e:
        print(f"NOT SENT: couldn't press Return ({e}). "
              "Grant Accessibility permission to the app running Codex.")
        return 1

    deadline = time.time() + float(cfg["verify_timeout_seconds"])
    while time.time() < deadline:
        time.sleep(1)
        row = find_sent(cfg, before, text)
        if row:
            if row["ZCONTACTJID"] not in (jid, None) and wa_db.chat_phone(cfg, row["ZCONTACTJID"]) != phone:
                print(f"WARNING: the message was sent, but to chat {row['ZCONTACTJID']}, "
                      f"not {jid}. Check WhatsApp.")
                log({"status": "sent_other_chat", "chat": jid, "landed_in": row["ZCONTACTJID"],
                     "name": name, "text": text})
                return 2
            print(f"SENT to {name} ({phone}).")
            log({"status": "sent", "chat": jid, "name": name, "text": text})
            if args.text_file:
                sent_dir = Path(args.text_file).parent / "sent"
                sent_dir.mkdir(exist_ok=True)
                stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
                Path(args.text_file).rename(sent_dir / f"{stamp}-{Path(args.text_file).name}")
            return 0

    print(f"NOT CONFIRMED: pressed Return but the reply to {name} didn't show up within "
          f"{cfg['verify_timeout_seconds']}s. Check WhatsApp before retrying, so it isn't sent twice.")
    log({"status": "unconfirmed", "chat": jid, "name": name, "text": text})
    return 2


if __name__ == "__main__":
    sys.exit(main())
