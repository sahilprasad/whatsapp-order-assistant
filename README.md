# WhatsApp order assistant (for Codex)

Codex reads a turban business's WhatsApp client chats on a Mac, drafts a reply to each new
message, and sends only the replies the owner approves.

- **Reading:** WhatsApp Desktop keeps chat history in a local database on the Mac.
  `scripts/check.py` reads it read-only, so nothing extra connects to WhatsApp.
- **Drafting:** Codex uses the client's own chat, similar past chats with other clients,
  and `business.md` (prices, timelines, policies).
- **Sending:** `scripts/send.py` opens the chat in WhatsApp with the reply typed in, presses
  Return, then checks the message actually went out.
- **Approving:** everything happens in Codex. A scheduled automation drafts; the owner
  replies "send all" or "send 1 and 3" in that thread.

It works with a personal WhatsApp account, uses no unofficial WhatsApp connection, and
never sends without approval.

## Requirements

- A Mac with **WhatsApp Desktop from the Mac App Store**, signed in to his number.
- The **Codex app** (for computer permissions and automations).
- Python 3 (run `python3 --version` in Terminal; if macOS offers to install developer
  tools, accept).

## Setup (about 30 minutes)

### 1. Get the folder onto his Mac

On GitHub, click **Code → Download ZIP**, unzip it, and move the folder somewhere permanent,
e.g. `~/turban-orders`. (The folder includes a hidden `.agents` folder; that's the Codex
skill, so keep it.)

### 2. Open it in Codex

In the Codex app, add the folder as a project and start a thread in it. Ask:

> Run `python3 scripts/check.py chats --all` and show me the result.

You should see his one-to-one chats. Approve the command if Codex asks. If it says the
database isn't found, open WhatsApp Desktop, let it finish syncing, and try again.

### 3. Choose which chats are clients

By default every one-to-one chat counts as a client, except ones you exclude. Either:

- **Exclude personal chats:** ask Codex to "exclude Mum, Dad and my friends from
  `check.py chats --all`", or run `python3 scripts/check.py exclude "<name or number>"`.
- **Or list clients only:** set `"client_mode": "list"` in `config.json` and add clients
  with `python3 scripts/check.py include "<name or number>"`.

Group chats are never included.

### 4. Add his documents and fill in `business.md`

Copy his PDFs, price lists and process notes into `docs/`. Then ask Codex:

> Read everything in docs/ and my past client chats, and fill in business.md. Mark anything
> you're unsure of with [?].

Go through the result with him and fix the `[?]` items. This matters more than anything
else for draft quality. Paste a few real replies he likes at the bottom.

`docs/` is ignored by git, so his documents never end up in the public repo.

### 5. Allow sending

`send.py` presses Return in WhatsApp, which macOS has to allow:

1. **System Settings → Privacy & Security → Accessibility:** turn on **Codex**.
2. The first real send may show "Codex wants to control System Events": click **OK**.
3. In Codex, when asked to approve `python3 scripts/send.py`, choose the option to always
   allow it, so approvals aren't needed twice.

### 6. Test with your own number

1. Add your number as a client (`check.py include "<your number>"` if using list mode).
2. Message him from your phone, e.g. "Hi, how much for a wedding turban in maroon?"
3. In Codex, ask: **"check my orders"**. You should get a numbered draft.
4. First, try a dry run, which opens the chat with the reply typed in but doesn't send:
   ask Codex to run the send command with `--dry-run`.
5. Then say **"send 1"**. The reply should arrive on your phone and Codex should report SENT.

### 7. Turn on the automation

In the Codex app, create an automation in this project:

- **Schedule:** every 10–15 minutes during his working hours.
- **Prompt:** `Use the whatsapp-orders skill to check for new client messages and draft replies. Do not send anything.`

Each run's drafts land in the Codex review queue. He opens one, replies "send all" (or edits
it), and Codex sends.

## Day-to-day

- **"check my orders":** draft replies now, without waiting for the automation.
- **"send all" / "send 1 and 3" / "2: say 3 weeks instead":** approve or edit.
- **"add to business.md: silk is now $95":** update facts as they change.
- Replying to someone directly in WhatsApp is fine: once he has replied, that chat
  drops out of the queue automatically.

The Mac must be awake with WhatsApp Desktop open for sending to work. Avoid typing in
WhatsApp at the moment he approves a send.

## Troubleshooting

| Problem | Fix |
|---|---|
| "WhatsApp database not found" | Install WhatsApp from the Mac App Store (not the old web-wrapper app), sign in, let it sync. |
| "No phone number known" | WhatsApp hides some numbers. Add `"<chat id>": "+<number>"` under `phone_overrides` in `config.json`. |
| "expected WhatsApp to be in front" | Something took focus. Check WhatsApp; the reply may be typed in and waiting. Press Return yourself or retry. |
| "couldn't press Return" | Turn on Codex under Accessibility (step 5), then restart Codex. |
| "NOT CONFIRMED" | Look in WhatsApp before retrying, so the client doesn't get it twice. |
| Old chats getting drafted | Lower `lookback_hours` in `config.json`. |
| A chat keeps reappearing after drafting | Codex didn't run the `mark` command; ask it to. |

## Privacy

Message text from the client chats is sent to OpenAI when Codex reads it, under his
ChatGPT/Codex account's data settings. Excluded chats are never drafted or searched,
though Codex can still open one with `check.py history` if asked to.
`check.py` only reads the database; it never changes it.

## Files

```
AGENTS.md                              rules and tone for Codex
business.md                            prices, timelines, policies (fill in)
config.json                            client list and settings
.agents/skills/whatsapp-orders/SKILL.md  the check → draft → approve → send routine
scripts/check.py                       read new messages, history, search (read-only)
scripts/send.py                        send one approved reply and confirm it
scripts/wa_db.py                       shared database helpers
```
