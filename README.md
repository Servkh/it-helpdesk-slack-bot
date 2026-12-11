# IT Helpdesk Slack Bot for Healthcare Teams

A Slack bot that answers clinicians' IT questions from the IT team's Confluence knowledge base, using Claude, and opens a Jira ticket when it can't solve the problem.

Built for the reality of a hospital or clinic: users are doctors and nurses between patients, often on a phone, who need a fix in seconds. They must never paste patient data into chat, and some IT problems stop patient care and need a human right away.

> Sample project. "Northside Health" and every phone number, URL and article in `kb/` are fictional.

## What it does

| A user types… | The bot… |
|---|---|
| *"I forgot my password"* / *"account locked"* | Replies instantly with a **Reset password** button that links to the self-service portal. No AI call. It never asks for or accepts a password. |
| *"New phone, Authenticator not working"* | Shows MFA re-registration steps and a **Security info** button. |
| *"Epic says my session is already in use"* | Finds the matching Confluence sections and has Claude write 3–5 short steps, with a link to the source page. |
| *"Labels print blank and the patient is waiting"* | Detects urgency and puts **🚨 Blocking patient care** first. That button opens an urgent Jira ticket and alerts the on-call channel. |
| *"Patient John Smith DOB 03/04/1961 can't log in"* | **Blocks it** when it matches a PHI pattern. Nothing is sent to the AI or stored. In a channel with an admin token set (`SLACK_USER_TOKEN`), the bot **deletes the message** and privately sends the sender a redacted copy to repost; otherwise it privately asks them to delete it. |
| *"What's the max dose of…"* | Declines: it's an IT bot, not a clinical tool. |
| *"Outlook keeps crashing when I open attachments"* (not in the docs) | Doesn't guess. Opens a Jira ticket itself and replies: *"I couldn't find a guide for this, so I've created a ticket for you: ITS-123. The IT team will follow up directly in the ticket."* |

Every answer ends with **✅ That fixed it / 🎫 Still stuck, open a ticket / 🚨 Blocking patient care**. The ticket includes the question, what the bot already suggested, and a link back to the Slack thread, so the user never has to repeat themselves.

**Reactions show how each question ended**, so anyone scanning `#it-help` can see status without opening threads:

| Outcome | Reaction on the question | Triggered by |
|---|---|---|
| Resolved | ✅ | **That fixed it**, or the asker replying in the bot's thread with "that worked", "all good now", "perfect", "thanks"… |
| Ticket opened | 🎫 | **Still stuck**, or an automatic ticket when the docs don't cover the problem |
| Urgent | 🚨 | **Blocking patient care**, or an automatic ticket for an urgent message |

Only the person who asked can resolve by reply, and replies like "thanks but it's still not working" don't count. A resolving reply also switches the answer's buttons to "Marked as resolved" and updates the metrics.

**No @mention needed in IT channels.** Invite the bot to a channel like `#it-help` and people can just type their problem. The bot replies in a thread when the message matches the knowledge base or describes an IT problem (which gets a ticket if the docs don't cover it). It stays silent on small talk ("thanks!", "lunch is here"), clinical chatter, and conversations inside threads, so it doesn't clutter the channel. Set `AUTO_ANSWER=off` to answer only @mentions.

## The knowledge base

`kb/` holds 61 sample articles in 12 categories, published to Confluence as one page per category with its articles underneath, each labelled with its category:

| Category | Covers |
|---|---|
| Hiring and new positions | IT setup requests for new hires, standard equipment by role, contractors and students, new physicians (Epic provider setup, EPCS), interviews |
| Onboarding new staff | First-day sign-in, first-week checklist, Epic training, badge enrollment, phone apps, Slack and Teams, remote staff |
| Offboarding, leave and role changes | Manager checklist for departures, returning equipment, keeping a leaver's email and files, leave of absence, transfers, name changes |
| Accounts, passwords and access | Password reset and rules, MFA, badge tap-in, shared drive access, disabled accounts |
| Clinical applications | Epic sign-in, downtime and printing, PACS images, EPCS, dictation, telehealth |
| Computers, printers and devices | Slow computers, workstations on wheels, barcode scanners, docks and monitors, printers, scanning |
| Network, Wi-Fi and remote access | Staff and guest Wi-Fi, no network, VPN and Citrix |
| Email, calendar and Teams | Outlook problems, shared mailboxes and calendars, distribution lists, Teams meetings |
| Phones, Vocera and Secure Chat | Vocera badges, desk phones and voicemail, Epic Secure Chat |
| Security and privacy | Patient information in chat, phishing, lost devices, secure email, USB drives |
| How-to guides | Installing software, mapping drives, out-of-office, clearing the browser cache, screenshots |
| Getting IT help | Contacts and hours, opening a ticket, the IT status page |

The bot reads every article page in the space; it skips the space home page and the category pages, which only list their articles. Each article's `category:` line decides where it's filed.

The **App Home** tab gives everyone quick-action buttons. IT admins also see a dashboard: number of questions, % solved without a ticket, confirmed fixes, top topics, urgent escalations, and PHI blocks.

**About "solved without a ticket":** it's an estimate of ticket deflection, not proof that problems were fixed. It counts every answered question that didn't become a ticket, which includes people who gave up, called the Service Desk, or never replied. The "Confirmed fixed" count (✅ button or a "that worked" reply) is the lower bound; the real resolution rate is somewhere between the two.

## How it works

```mermaid
flowchart LR
    U[Clinician in Slack<br/>DM · channel message · @mention · /ithelp] --> P{PHI check}
    P -- matches a PHI pattern --> W[Private warning; message deleted if admin token set<br/>nothing sent to AI or stored]
    P -- clean --> R{Router}
    R -- password / MFA --> Q[Instant self-service buttons]
    R -- clinical --> D[Polite decline]
    R -- IT question --> S[BM25 search over<br/>Confluence sections]
    S --> C[Claude: answer only from<br/>retrieved passages, cite them]
    Q & C --> F{User feedback}
    C -- not in the docs --> J
    F -- ✅ button or 'that worked' reply --> OK[✅ Resolved, counted as deflected]
    F -- 🎫 --> J[🎫 Jira / JSM ticket]
    F -- 🚨 --> JU[🚨 Urgent ticket + on-call alert]
```

| Piece | File | Notes |
|---|---|---|
| Slack app | `app.py`, `helpdesk/handlers.py`, `helpdesk/slack_ui.py` | Bolt for Python over **Socket Mode**: no public URL or inbound firewall rule needed. Posts replies, adds status reactions, deletes PHI messages with the optional admin token |
| Decision flow | `helpdesk/service.py` | Slack-independent, so it's fully unit-tested |
| PHI guard | `helpdesk/phi.py` | **Pattern-based** (regular expressions, no AI): MRN, DOB, SSN, patient names, patient-linked dates and phones. Catches the common formats, not every way PHI can be written |
| Router | `helpdesk/router.py` | Password, MFA, clinical, urgent, "describes an IT problem" and "that worked" detection with rules (fast, free, predictable) |
| Knowledge base | `helpdesk/knowledge.py`, `helpdesk/confluence.py` | Loads a Confluence space (REST v2) or local Markdown, splits pages by heading, ranks sections with BM25, refreshes hourly |
| AI answers | `helpdesk/llm.py` | Claude with **structured output** (answer, confidence, cited passages, needs-human flag). Falls back to the best article if the API is down |
| Tickets | `helpdesk/jira.py` | Jira Cloud REST v3. Works with Jira Software or Jira Service Management projects |
| Metrics | `helpdesk/analytics.py` | SQLite. Stores outcome and topic only, **never question text**, and hashes user IDs |
| Hosting | `Dockerfile`, `wrangler.jsonc`, `cloudflare/worker.ts` | One always-on container on Cloudflare Containers, supervised by a Durable Object |

### Design decisions

- **Retrieval first, AI second.** Claude only sees the passages the search found and is told to say "not in the docs" rather than guess. Wrong IT advice in a hospital costs time at the bedside.
- **The top requests skip the AI.** Password and MFA questions are most of a helpdesk's volume. They get an instant, fixed answer with the right link, which is faster, cheaper and can't hallucinate.
- **PHI is stopped at the door.** The check runs before routing, search, logging or any API call, including on replies inside threads. It is pattern-based, so it can miss PHI written in an unusual way (a name without the word "patient", a date spelled out) and can occasionally flag harmless text; it reduces risk but isn't a guarantee, which is why the production plan below keeps it as a second layer behind a BAA. Deletion is conditional: the bot deletes the message only in channels, only when `SLACK_USER_TOKEN` is set, and only if Slack accepts the delete. Otherwise (DMs, no token, or a failed delete) the message stays and the sender is privately asked to delete it. Either way the warning is ephemeral, so only the sender sees it.
- **Humans stay one tap away.** Every reply has the ticket and urgent buttons, and anything that sounds urgent puts escalation first.
- **Fails safe.** If Claude or Confluence is unreachable, the bot still answers from the closest article or local docs. If Jira fails, it gives the Service Desk phone number.

## Run it

### 1. Install
```bash
python3.13 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

### 2. Try it in the terminal (no Slack needed)
```bash
python scripts/ask.py --no-ai "label printer prints blank"     # search only
python scripts/ask.py "Epic says my session is already in use" # with Claude (needs ANTHROPIC_API_KEY)
```

### 3. Create the Slack app
1. Go to [api.slack.com/apps](https://api.slack.com/apps) → **Create New App → From a manifest**, pick your workspace, choose the **JSON** tab, and paste `manifest.json`.
2. **Basic Information → App-Level Tokens**: create a token with `connections:write`, and put it in `SLACK_APP_TOKEN`.
3. **Install App** to the workspace, then copy the Bot User OAuth Token into `SLACK_BOT_TOKEN`.
4. Optional: create `#it-oncall`, invite the bot, and put the channel ID in `ONCALL_CHANNEL`.
5. Optional, so the bot can delete messages that contain patient data: a **workspace admin** installs the app (the manifest requests the user scope `chat:write`) and puts the **User OAuth Token** (`xoxp-…`) in `SLACK_USER_TOKEN`. Bots can't delete other people's messages; this token is used only for `chat.delete` on flagged messages. Without it, the bot asks the sender to delete the message.

### 4. Claude
Add `ANTHROPIC_API_KEY` from [console.anthropic.com](https://console.anthropic.com). The default model is `claude-opus-5-5` at low effort, which is fast enough for chat.

### 5. Confluence and Jira (optional)
Without these, the bot reads `kb/*.md` and shows the phone number instead of opening tickets.
1. Create an API token at [id.atlassian.com](https://id.atlassian.com/manage-profile/security/api-tokens), then fill in the `ATLASSIAN_*`, `CONFLUENCE_*` and `JIRA_*` settings.
2. `python scripts/seed_confluence.py` publishes the sample articles to your Confluence space, creates the category pages, files and labels each article, and turns the space home page into a category index.
3. Create a Jira project (Jira Software or Service Management) and set its key in `JIRA_PROJECT_KEY` (the sample uses `ITS`).

### 6. Start
```bash
python app.py
```
Invite the bot to a channel (`/invite @IT Helpdesk`) and just type the problem there, DM the bot, or type `/ithelp I forgot my password`.

### 7. Keep it running (Cloudflare Containers)

Socket Mode makes only outbound connections, so the bot needs no public URL or open port. It runs on Cloudflare Containers from the same `Dockerfile`:

- `wrangler.jsonc` builds the image and binds it to a Durable Object.
- `cloudflare/worker.ts` keeps exactly one container running: a Durable Object alarm every 30 seconds starts it if it isn't running (first deploy, crash, host restart), restarts it when the code or any setting changes (deploy or `wrangler secret put`; Cloudflare takes about 5 minutes to roll new code into the running Durable Object), and refreshes its inactivity timeout. A 2-minute Cron Trigger re-arms the alarm. `GET /status` reports whether it is running and on which version, never settings.
- Settings are Worker secrets, passed to the container as environment variables.

```bash
npx wrangler deploy                 # needs Docker running locally to build the image
npx wrangler secret bulk secrets.json   # {"SLACK_BOT_TOKEN": "...", ...} from your .env; never commit it
python scripts/seed_confluence.py --update   # push edited kb/ articles to Confluence (bot reloads hourly)
```

Stop any local copy afterwards so only one instance answers. Container disks are ephemeral, so the SQLite analytics reset when the container restarts; production would move them to D1 or Postgres.

## Tests
```bash
pytest -q
```
95 tests cover PHI detection and redaction, routing, search quality on real questions across every category, Confluence parsing, Claude response handling (structured output, refusals, outages), ticket payloads, automatic tickets for questions the docs don't cover, and staying quiet on channel chatter. `tests/test_handlers.py` drives the real Slack handlers with a fake Slack client: where the PHI warning appears, message deletion with a redacted copy, status reactions, and which thread replies count as "resolved". Everything uses fakes, so the suite runs offline in about a second.

## Production next steps
- Use AI under a HIPAA BAA (Claude through AWS Bedrock or the Anthropic API with a signed BAA) and keep the PHI guard as a second layer.
- Swap BM25 for vector search once the wiki grows past a few hundred pages.
- Use Jira Service Management request types and SLAs, and look up the reporter by email.
- Add status checks ("Is Epic down?") from the monitoring tool.
- Move analytics from the container's SQLite to D1 or Postgres so they survive restarts, and restrict the admin metrics with SSO.
- Keep the thread-to-question map (used for "that worked" replies) in a shared store if the bot ever runs more than one instance.
