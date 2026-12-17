#!/usr/bin/env python3
"""Read client conversations from WhatsApp Desktop (read-only).

Commands:
  new                 Client chats waiting for a reply, with history and similar past chats.
  chats [--all]       List client chats (--all lists every one-to-one chat).
  history CHAT        Show a chat's messages. CHAT = name, phone number or chat id.
  search WORDS...     Search all client chats for similar conversations.
  mark CHAT MSG_ID    Record that a draft was made up to MSG_ID, so it isn't drafted again.
  exclude CHAT        Never draft for this chat (e.g. family, friends).
  include CHAT        Undo exclude / add to the client list.
"""

import argparse
import math
import re
import sys
import time
from collections import Counter, defaultdict

import wa_db

STOPWORDS = set(
    """
    the and for you your are but not with this that have has had was were will can
    just what when where how who why its it's i'm im ive i've you're thats there their
    them they then than from into about would could should please thanks thank okay
    yes yeah hello hey bro sir ji hai hain kya aap main mein nahi bhi
    """.split()
)


def tokens(text):
    return [
        t
        for t in re.findall(r"[a-z0-9\u0900-\u0a7f]+", (text or "").lower())
        if len(t) >= 3 and t not in STOPWORDS
    ]


def unanswered(rows):
    """Incoming messages after the last message I sent."""
    out = []
    for r in reversed(rows):
        if r["ZISFROMME"]:
            break
        out.append(r)
    return list(reversed(out))


class SimilarIndex:
    """Simple keyword search over all client messages, ranked by rarity of shared words."""

    def __init__(self, con, cfg, chats):
        self.con = con
        self.cfg = cfg
        self.chats = {c["Z_PK"]: c for c in chats}
        self.docs = []  # (chat_pk, msg_pk, token set)
        df = Counter()
        if not chats:
            self.idf = {}
            return
        marks = ",".join("?" * len(chats))
        rows = con.execute(
            f"""SELECT Z_PK, ZCHATSESSION, ZTEXT FROM ZWAMESSAGE
                WHERE ZCHATSESSION IN ({marks}) AND ZTEXT IS NOT NULL""",
            list(self.chats),
        ).fetchall()
        for r in rows:
            toks = set(tokens(r["ZTEXT"]))
            if toks:
                self.docs.append((r["ZCHATSESSION"], r["Z_PK"], toks))
                df.update(toks)
        n = max(len(self.docs), 1)
        self.idf = {t: math.log(n / c) for t, c in df.items()}

    def search(self, query, exclude_chat=None, top=5, window=4):
        q = set(tokens(query))
        if not q:
            return []
        best = {}
        for chat_pk, msg_pk, toks in self.docs:
            if chat_pk == exclude_chat:
                continue
            shared = q & toks
            if not shared:
                continue
            score = sum(self.idf.get(t, 0) for t in shared)
            if score > best.get(chat_pk, (0, None))[0]:
                best[chat_pk] = (score, msg_pk)
        ranked = sorted(best.items(), key=lambda kv: -kv[1][0])[:top]
        results = []
        for chat_pk, (score, msg_pk) in ranked:
            rows = wa_db.chat_messages(self.con, chat_pk)
            idx = next((i for i, r in enumerate(rows) if r["Z_PK"] == msg_pk), None)
            if idx is None:
                continue
            snippet = rows[max(0, idx - window): idx + window + 1]
            results.append((self.chats[chat_pk], snippet))
        return results


def cmd_new(con, cfg, args):
    state = wa_db.load_state()
    drafted = state.get("drafted", {})
    chats = wa_db.client_chats(con, cfg)
    cutoff = wa_db.to_core_data(time.time() - cfg["lookback_hours"] * 3600)
    index = None
    waiting = 0
    for chat in chats:
        if (chat["ZLASTMESSAGEDATE"] or 0) < cutoff:
            continue
        rows = wa_db.chat_messages(con, chat["Z_PK"], limit=cfg["history_messages"])
        pending = [
            r for r in unanswered(rows)
            if r["ZMESSAGEDATE"] >= cutoff and r["Z_PK"] > drafted.get(chat["ZCONTACTJID"], 0)
        ]
        if not pending:
            continue
        waiting += 1
        if index is None:
            index = SimilarIndex(con, cfg, chats)
        jid = chat["ZCONTACTJID"]
        name = wa_db.display_name(cfg, chat)
        phone = wa_db.chat_phone(cfg, jid)
        last_pk = pending[-1]["Z_PK"]
        print("=" * 70)
        print(f"CLIENT: {name}")
        print(f"Chat id: {jid}")
        print(f"Phone: {phone or 'UNKNOWN - add to phone_overrides in config.json before sending'}")
        print(f"Latest message id: {last_pk}")
        print("\n--- NEW MESSAGES WAITING FOR A REPLY ---")
        print(wa_db.format_messages(pending, name))
        print(f"\n--- RECENT HISTORY WITH {name} (last {cfg['history_messages']}) ---")
        print(wa_db.format_messages(rows, name))
        query = " ".join(wa_db.message_text(r) or "" for r in pending)
        similar = index.search(query, exclude_chat=chat["Z_PK"], top=cfg["similar_results"])
        print("\n--- SIMILAR PAST CONVERSATIONS WITH OTHER CLIENTS ---")
        if not similar:
            print("(none found - try: python3 scripts/check.py search <words>)")
        for other, snippet in similar:
            oname = wa_db.display_name(cfg, other)
            print(f"\n> {oname}:")
            print(wa_db.format_messages(snippet, oname))
        print("\n--- AFTER DRAFTING ---")
        print(f"Save the draft to: drafts/{draft_slug(jid)}.txt")
        print(f"Then run: python3 scripts/check.py mark '{jid}' {last_pk}")
        print(f"To send once approved: python3 scripts/send.py --chat '{jid}' --after {last_pk} "
              f"--text-file drafts/{draft_slug(jid)}.txt")
        print()
    if not waiting:
        print("No new client messages waiting for a reply.")


def draft_slug(jid):
    return re.sub(r"[^A-Za-z0-9]+", "_", jid.split("@")[0])


def cmd_chats(con, cfg, args):
    chats = wa_db.all_individual_chats(con)
    for c in chats:
        client = wa_db.is_client(cfg, c)
        if not args.all and not client:
            continue
        mark = "client " if client else "skipped"
        print(f"{mark}  {wa_db.fmt_time(c['ZLASTMESSAGEDATE'])}  {wa_db.display_name(cfg, c):30}  {c['ZCONTACTJID']}")


def cmd_history(con, cfg, args):
    chat = wa_db.find_chat(con, cfg, args.chat)
    rows = wa_db.chat_messages(con, chat["Z_PK"], limit=args.limit)
    name = wa_db.display_name(cfg, chat)
    print(f"Chat with {name} ({chat['ZCONTACTJID']})\n")
    print(wa_db.format_messages(rows, name))


def cmd_search(con, cfg, args):
    chats = wa_db.client_chats(con, cfg)
    index = SimilarIndex(con, cfg, chats)
    results = index.search(" ".join(args.words), top=args.top)
    if not results:
        print("No matches.")
    for chat, snippet in results:
        name = wa_db.display_name(cfg, chat)
        print(f"\n> {name} ({chat['ZCONTACTJID']}):")
        print(wa_db.format_messages(snippet, name))


def cmd_mark(con, cfg, args):
    chat = wa_db.find_chat(con, cfg, args.chat)
    state = wa_db.load_state()
    state.setdefault("drafted", {})[chat["ZCONTACTJID"]] = args.msg_id
    wa_db.save_state(state)
    print(f"Marked {wa_db.display_name(cfg, chat)} as drafted up to message {args.msg_id}.")


def cmd_list_edit(con, cfg, args, key, other):
    chat = wa_db.find_chat(con, cfg, args.chat)
    jid = chat["ZCONTACTJID"]
    cfg[other] = [e for e in cfg.get(other, []) if e != jid]
    if jid not in cfg.setdefault(key, []):
        cfg[key].append(jid)
    wa_db.save_config(cfg)
    print(f"{wa_db.display_name(cfg, chat)} ({jid}) added to '{key}' in config.json.")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("new")
    c = sub.add_parser("chats")
    c.add_argument("--all", action="store_true")
    h = sub.add_parser("history")
    h.add_argument("chat")
    h.add_argument("--limit", type=int, default=100)
    s = sub.add_parser("search")
    s.add_argument("words", nargs="+")
    s.add_argument("--top", type=int, default=8)
    m = sub.add_parser("mark")
    m.add_argument("chat")
    m.add_argument("msg_id", type=int)
    e = sub.add_parser("exclude")
    e.add_argument("chat")
    i = sub.add_parser("include")
    i.add_argument("chat")
    args = p.parse_args()

    cfg = wa_db.load_config()
    con = wa_db.connect(cfg)
    cmd = args.cmd or "new"
    if cmd == "new":
        cmd_new(con, cfg, args)
    elif cmd == "chats":
        cmd_chats(con, cfg, args)
    elif cmd == "history":
        cmd_history(con, cfg, args)
    elif cmd == "search":
        cmd_search(con, cfg, args)
    elif cmd == "mark":
        cmd_mark(con, cfg, args)
    elif cmd == "exclude":
        cmd_list_edit(con, cfg, args, "exclude", "include")
    elif cmd == "include":
        cmd_list_edit(con, cfg, args, "include", "exclude")


if __name__ == "__main__":
    sys.exit(main())
