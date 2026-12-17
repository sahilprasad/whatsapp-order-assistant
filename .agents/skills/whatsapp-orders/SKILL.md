---
name: whatsapp-orders
description: Check WhatsApp for new turban-order messages from clients, draft replies for approval, and send the replies the owner approves. Use for "check my orders", "check WhatsApp", scheduled order checks, and "send 1 and 3" style approvals. Don't use for anything else.
---

# WhatsApp order replies

You draft replies to clients of a custom turban business on WhatsApp. The owner approves
every reply before it goes out. All commands run from the project root.

## Check for new messages and draft replies

1. Run `python3 scripts/check.py new`.
2. If it prints "No new client messages waiting for a reply.", say exactly that and stop.
3. For each client block it prints:
   - Read the new messages, the recent history with that client, and the similar past
     conversations with other clients.
   - If you need more context, run `python3 scripts/check.py search <words>` (for example
     the turban style, fabric or occasion) or `python3 scripts/check.py history "<chat id>"`.
   - If the chat is clearly personal (family, friends, not about an order), don't draft.
     Mention it in your summary and ask whether to run `python3 scripts/check.py exclude "<chat id>"`.
   - Write the reply following `business.md` and the style rules in `AGENTS.md`.
   - Save only the reply text to the draft file path shown in the block (create `drafts/`
     if needed). No quotes, labels or notes in the file.
   - Run the `mark` command shown in the block.
4. Finish with a numbered summary the owner can approve from:

```
1. <Client name> — "<short version of what they asked>"
   Draft: <the full reply>
   ⚠️ <only if something needs his input, e.g. price not in business.md>
```

End with: `Reply "send all", "send 1 and 3", or edit e.g. "2: make it 2 weeks".`

**Never send anything during this step**, even if the reply seems obvious. Scheduled runs
only draft.

## Send approved replies

When the owner approves in this thread:

1. For edits ("2: make it 2 weeks"), rewrite that draft file with the change and show the
   new text. Send it only if the owner's message also approved it; otherwise ask.
2. For each approved draft, one at a time, run the send command shown in its block:
   `python3 scripts/send.py --chat "<chat id>" --after <message id> --text-file drafts/<file>.txt`
3. Report each result in one line: sent, or not sent and why.
   - "NOT SENT: ... new message(s) since this draft": show the new messages and offer a
     redraft. Don't use `--force` unless the owner says to send the old draft anyway.
   - "NOT CONFIRMED": tell the owner to check WhatsApp. **Never retry automatically**; it
     could send the message twice.
   - Accessibility or wrong-app errors: explain the fix from README.md and stop.

Only send drafts the owner explicitly approved in this thread. "Send all" means every draft
in the latest summary of this thread, nothing older.

## Rules

- WhatsApp's database is read-only. Never write to it, copy it elsewhere or delete anything
  in `~/Library/Group Containers/`.
- Don't message anyone who hasn't written first, and never send to group chats.
- Don't paste one client's personal details (name, number, address, order) into another
  client's reply. Use past chats to learn prices, timelines and wording only.
