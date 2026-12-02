# Baramej AI Sales Outreach (Odoo 19)

An AI sales development rep (SDR) that runs inside Odoo CRM, powered by xAI Grok. It writes and sends
personalised cold email sequences, reads replies, answers them from your knowledge base and follows
up. When a person is needed, it hands the lead to your sales team.

Version: 19.0.1.5.0. Depends on `crm` and `mail`. Works on Community and Enterprise.

---

## 1. Installation

1. Copy the `baramej_ai_outreach` folder into your custom addons path (Odoo.sh: commit it to your repo).
2. Restart Odoo, go to *Apps*, choose *Update Apps List*, then install **Baramej AI Sales Outreach**.
3. Give users access in *Settings > Users > AI Sales Outreach*:
   * **User**: can manage prospects, approve emails and see the dashboard.
   * **Administrator**: everything, plus configuration, content and settings.

## 2. Required setup (do this before launching)

### 2.1 xAI API key
*AI Outreach > Configuration > Settings*:
* Paste your **xAI API key**, created at console.x.ai. It is billed per token and is separate from Grok chat subscriptions.
* Click **Save & Test Connection**. The notification lists the models your key can use. Copy one into *Writing Model*.
  The default is `grok-4.20-0309-non-reasoning`, which is fast and cheap. You can optionally set a stronger *Reply Model* for answering replies.
* Update the token prices so the cost dashboard is accurate.

### 2.2 Outgoing email (sending domain)
* **Strongly recommended:** buy a separate outreach domain (e.g. `baramej-mail.com`) and set SPF, DKIM and DMARC on it.
  This protects the reputation of `baramej.com`.
* Add it under *Settings > Technical > Outgoing Mail Servers* (Amazon SES, Brevo, Postmark, Google Workspace, Microsoft 365...).
* On each campaign, set *From Address* to a mailbox on that domain and select the server.

### 2.3 Incoming email (needed for auto-replies)
The AI can only answer replies that reach Odoo. Each email is sent with a `Message-Id` and `Reply-To`, so a reply is
routed back to the CRM lead automatically. To make that work:
* **Option A (recommended):** configure the Odoo catch-all / alias domain (*Settings > General Settings > Alias Domain*)
  and leave the campaign *Reply-To* empty.
* **Option B:** add the sending mailbox as an *Incoming Mail Server* (IMAP) in *Settings > Technical*.

Test it: send yourself an outreach email, reply to it, and check that the reply shows up in *AI Outreach > Engagement > Replies Inbox*.

### 2.4 Public URL
`web.base.url` must be your public Odoo URL. The unsubscribe and tracking links use it.

## 3. Teach the AI (AI Content menu)
| Menu | What to do |
|---|---|
| **Solutions & Products** | Six Baramej solutions are pre-loaded. Review them, add brochure links and **real, approved** proof points. |
| **Knowledge Base** | Company profile, pricing policy, FAQ and objection playbook are pre-loaded. The AI answers replies **only** from this content. |
| **Email Frameworks** | 12 frameworks: PAS, AIDA, value-first, question-led, trigger/compliance, bump, social proof, value-add, pivot, referral, break-up, and a static template that doesn't use AI. |
| **Industries** | 13 industries with pain points and messaging guidance. |
| **Preview AI Email** | See what the AI would write for any lead and step. Nothing is sent or saved. |

## 4. Run a campaign
1. *Campaigns*: start from one of the two samples, or create a new campaign:
   * **Email - Property Management (Sample)**: 5 emails (PAS intro, bump, credentials, right person?, break-up).
   * **WhatsApp - Property Management (Sample)**: 4 short WhatsApp messages (friendly question, bump,
     value + company profile, close the loop). Pick the WhatsApp number on *Sender & Delivery*, and attach your
     company profile PDF on step 1 or 3 if you use Evolution API (or WAHA Plus).
   Use *Duplicate* to keep the samples as references.
2. Set solutions, industries, sender, booking link (*AI Brief*), sending window (Oman default: Sun–Thu, 08:00–16:00, Asia/Muscat),
   daily limit and warm-up.
3. Add prospects in any of these ways:
   * *CRM > Leads*: select leads, then *Actions > Enroll in AI Outreach*.
   * The campaign's **Add Leads** button.
   * *Automation* tab: set a lead filter and enable **Auto-enroll** (new matching leads join every hour).
   * Import leads (from Lusha, your business-card scanner app, Excel) with the standard CRM import, then enroll them.
4. Click **Launch Campaign**.

### What happens automatically
```
Lead enrolled -> AI researches the website (fit score, pain points, hooks, industry)
  -> Step 1 written by Grok with the step's framework -> spam check -> sent (or queued for approval)
  -> Follow-ups on schedule (same thread "Re:" or new email), stop the moment the prospect replies
Reply received -> AI classifies intent and sentiment, then:
  question / objection     -> answers from knowledge base, follows up if they go silent
  interested / meeting /
  pricing / referral       -> HANDOVER: activity for the salesperson, suggested reply drafted,
                              lead tagged "AI Hot Lead", stage moved, priority raised
  not now                  -> polite acknowledgement, resumes after N days
  out of office            -> reschedules
  not interested           -> 2-3 persuasion attempts with new angles, then a polite close
                              (Do Not Contact only when they explicitly ask)
  unsubscribe / bounce     -> suppressed immediately
```

### Scheduled actions (Settings > Technical > Scheduled Actions)
| Job | Frequency |
|---|---|
| AI Outreach: Send Sequence Emails | every 10 min |
| AI Outreach: Process Replies with AI | every 5 min |
| AI Outreach: Auto-enroll Matching Leads | hourly |
| AI Outreach: Daily Digest | daily, emailed to AI Outreach administrators |

## 5. Safety & control
* **Approval modes**: fully automatic, approve every email, or approve only the first email per prospect. Replies can be *auto* or *draft*.
* **Spam guard**: emails at or above the spam-score threshold always go to the Approval Queue.
* **Handover rules**: choose which intents go to a human, plus a minimum AI confidence, the maximum AI replies per prospect, and negative-sentiment handover.
* **Guardrails in every prompt**: never quote prices, never invent clients or facts, no spam words, at most one link, and polite acceptance of a no.
* **Deliverability**: send windows, per-campaign and global daily limits, warm-up ramp, random spacing between sends,
  one-click unsubscribe (RFC 8058 `List-Unsubscribe-Post`), domain-level suppression, automatic bounce suppression.
* **Tracking**: opens and clicks are optional and off by default. Signed click URLs prevent open redirects.
* **Full audit trail**: every AI call is logged with tokens, cost, request and response (*Configuration > AI Usage & Logs*).

## 6. Dashboards & analytics
* **Dashboard**: KPIs, activity chart, conversion funnel, AI intent breakdown, campaign table, latest replies,
  best-responding industries, and action alerts (approvals, hot leads, errors).
* Reply rates per **campaign, step and framework**, plus A/B subject-line results.
* Pivot and graph views on messages and prospects. Engagement score is synced to CRM lead priority.

## 7. WhatsApp channel (WAHA or Evolution API)

WhatsApp works through a self-hosted gateway that runs a WhatsApp Web session for a phone number you link by
QR code. No Meta Business API is needed. **Each gateway chooses its engine** (field *Gateway Engine*):

| | WAHA Core | Evolution API v2 |
|---|---|---|
| Cost | free | free (open source) |
| Send files / company profile PDF / images | WAHA Plus only | yes |
| Receive voice notes, images, documents | yes | yes (media arrives inside the webhook) |
| Numbers per server | 1 (Plus: many) | many (one instance each) |
| Extra containers | none | Postgres + Redis |
| Docker files | `deploy/waha/` | `deploy/evolution/` |

```
Odoo  --REST (X-Api-Key / apikey)-->  WAHA or Evolution  <-- WhatsApp Web -->  your outreach phone number
Odoo  <--webhook--  gateway   (incoming messages + media, read receipts, connection status)
```

Everything else (campaigns, AI replies, typing indicator, blue ticks, handover, STOP, inbound leads, dashboard)
works the same with both engines. You can switch a gateway from WAHA to Evolution at any time: change the engine,
URL and API key, click **Connect**, and scan the QR code once more.

### 7.1 Run WAHA
Files are in `deploy/waha/` inside this module.
1. On a Linux server with Docker (the Odoo server itself, or a small VPS with 2 vCPU / 2-4 GB RAM).
   **Odoo.sh cannot run Docker**, so use a separate VPS in that case.
2. `cp .env.example .env`, set a long random `WAHA_API_KEY_PLAIN` and dashboard password.
3. `docker compose up -d`
4. If Odoo is on another server, publish WAHA over HTTPS (the optional Caddy service in the compose file does this
   automatically for a domain like `wa.baramej.com`). WAHA must also be able to reach Odoo's public URL for webhooks.

### 7.1b Run Evolution API (alternative to WAHA)
Files are in `deploy/evolution/` inside this module (Evolution `v2.3.7` + Postgres + Redis, optional Whisper and Caddy).
1. `cp .env.example .env`, set `EVOLUTION_API_KEY` and `EVOLUTION_DB_PASSWORD` (`openssl rand -hex 24`).
2. `docker compose up -d` (or `docker compose --profile whisper up -d` to also run voice-note transcription).
3. Publish it over HTTPS if Odoo is on another server (Caddy block in the compose file, e.g. `evo.baramej.com`).
4. The image is pinned to 2.3.x on purpose: newer builds may need licence activation. Test before upgrading.

### 7.2 Connect the number in Odoo
*AI Outreach > Configuration > WhatsApp Gateways > New*:
* **Gateway Engine**: *WAHA* or *Evolution API v2*.
* **Server URL**: e.g. `https://wa.baramej.com` (or `http://localhost:3000` for WAHA / `http://localhost:8080` for
  Evolution on the same host; if Odoo itself runs in Docker use the container name, e.g. `http://evolution:8080`).
* **API Key**: WAHA `WAHA_API_KEY_PLAIN`, or Evolution `EVOLUTION_API_KEY`.
* **Session / Instance**: WAHA `default` (Core supports one number). Evolution: any name, e.g. `baramej`;
  the instance is created automatically.
* **Odoo URL for the WhatsApp server**: only if the gateway must call Odoo on a different address than `web.base.url`.
* Click **Connect / Start Session**. A QR code appears. On the outreach phone, open WhatsApp >
  *Settings > Linked Devices > Link a device* and scan it. Click **Refresh Status**: it should show *Connected*.
* Click **Send Test to Me** (uses the phone on your Odoo user profile).

The webhook is configured automatically: on WAHA (events `message`, `message.ack`, `session.status`, HMAC-signed),
on Evolution (`MESSAGES_UPSERT`, `MESSAGES_UPDATE`, `CONNECTION_UPDATE`, `QRCODE_UPDATED`, media as base64, secret
header). The secret URL token on the webhook authenticates every call.

### 7.3 Use it in campaigns
* In a campaign's **Sequence**, set a step's **Channel** to *WhatsApp*, e.g.:
  `Day 0 email (PAS)  ->  Day 3 WhatsApp (bump)  ->  Day 7 email (credentials)  ->  Day 12 WhatsApp (break-up)`.
* *Sender & Delivery > WhatsApp*: choose the number and what to do if a prospect is not on WhatsApp
  (send that step by email or skip it).
* Numbers come from the lead's **Phone**. Local numbers get the default country code (968), and every number is
  checked against WhatsApp before the first message.
* WhatsApp attachments (e.g. the company profile PDF) can be set per step. They work out of the box with
  **Evolution API**; with WAHA they need **WAHA Plus** (tick *Send Files* on the gateway).
* The AI writes in WhatsApp style: short, conversational, greets by time of day, introduces itself, no subject or
  signature block, no opt-out line (STOP is honoured anyway; an optional line can be set in Settings).

### 7.4 What is automated
* Prospect replies on WhatsApp go to the same AI engine as email: intent, sentiment, answer from the knowledge base,
  follow-ups and handover. Replies are answered on WhatsApp.
* **STOP / unsubscribe / إلغاء / توقف** opts the prospect out immediately (number added to Do Not Contact).
* Voice notes, images and documents are saved on the lead and handed to a human.
* **Read receipts** (blue ticks) count as opens in analytics.
* **Unknown senders**: a CRM lead and a to-do are created (setting).
* **Hot lead alerts**: on each handover, the salesperson gets a WhatsApp message with a link to the lead
  (phone taken from their user profile, plus extra numbers in Settings).
* **Health check** every 15 minutes restarts a stopped session and alerts admins if the number is disconnected.
  The dashboard shows a red banner when it needs a new QR scan.

### 7.5 Reply speed
* Replies are processed **the moment they arrive**: the webhook (WhatsApp) or incoming mail fetch (email) wakes the
  "Process Replies with AI" job immediately instead of waiting for its 5-minute schedule.
* The prospect sees **blue ticks immediately**, then **"typing..." while the AI is working**, then the answer.
* **Wait for prospect to finish typing** (Settings, default 3 s): if someone sends 2-3 messages in a row, the AI
  answers all of them in one message. Set 0 for the fastest possible answer.
* Typical WhatsApp reply time: pause (3 s) + Grok time + ~0.5 s sending. With a non-reasoning model this is
  about 5-8 seconds. Reasoning models can add 10-40 s: check *AI Usage & Logs* (Duration column, purpose
  "Classify & answer reply") and use `grok-4.20-0309-non-reasoning` as the Reply Model if needed.
* "typing..." is renewed every 6 seconds while the AI works, so it never disappears on long answers.
* **Test AI Speed** (Settings, next to Test Connection) times a realistic reply with your configured model(s) and the
  fastest available model, so you can pick the right Reply Model.
* The dashboard shows the average AI response time. Each AI reply records its own response time.
* Requires Odoo's scheduled-job workers to be running (default on Odoo.sh and standard installs; not when
  `--max-cron-threads=0`).

### 7.6 How the AI talks
* **First WhatsApp message**: greeting that matches the prospect's local time and first name ("Good afternoon Suaz,"),
  who you are, why you're reaching out, and one easy question. No meeting ask, no sign-off, no opt-out line
  (STOP replies are still honoured; an optional opt-out line can be set in Settings).
* **Replies** answer what was asked. A call/demo is only suggested when the prospect shows interest, asks something
  easier to show live, or none was suggested in the last 2 messages.
* **Meeting / pricing / unknown questions**: the AI replies right away ("Thanks - Tuesday 10:30 noted, I'll confirm
  with the team and get back to you shortly"), then hands the lead to the salesperson with what was sent. It never
  confirms a slot itself. Toggle: *Acknowledge before handing over*.

### 7.7 Selling behaviour
* **Push-back is not a "no"**: "we already use Focus", "all works fine", "not interested" get up to
  **3 persuasion attempts** (Settings), each with a new angle - a specific gap + one Baramej differentiator
  (open source, you own the source code, fully customisable, local team, one platform), then a no-obligation
  15-minute comparison, then a last easy door. After that the AI closes warmly.
* Competitors are never criticised or described; the AI contrasts on general points and asks what they'd improve
  (knowledge article *Why Baramej - selling points vs. other systems* - edit it freely).
* **Only an explicit request** ("don't message me", "remove me", STOP) blocks a contact. A soft "no" is not added
  to Do Not Contact (setting *Add final "not interested" to Do Not Contact*, off by default).
* **Interest -> booking**: "I might have a look" makes the AI ask for a day/time (or share the booking link). The
  salesperson gets the handover once a meeting time or pricing is requested.
* **People can always come back**: a new message after a closed conversation re-opens it and the AI answers.
* **New numbers**: anyone who messages your WhatsApp number gets a CRM lead and an AI answer, using the
  *Inbound campaign* from Settings (or the latest running campaign of that number).

### 7.8 Conversations that keep flowing
* Messages that arrive **while the AI is still answering** are queued and answered right after - nothing is lost or
  duplicated (incoming messages are recorded first; the reply job picks up everything new).
* **After a handover the AI keeps answering** questions and acknowledging requests (no second alert), so the
  prospect is never left on seen - until a salesperson replies **from the WhatsApp phone** (detected automatically)
  or clicks **Take Over (pause AI)** on the prospect. **Let AI Continue** switches it back on.
  Setting: *AI keeps answering after handover*.
* After upgrading to 1.5, open the WhatsApp gateway and click **Re-apply Webhook** once so WAHA also sends the
  "message.any" event used to detect replies from the phone.
* Dashboard labels: *Processing...* (AI working), *With salesperson* (human owns it), or the AI intent.

### 7.9 Safety (important)
WhatsApp Web automation is **not** an official Meta API and WhatsApp may ban numbers that send unsolicited messages.
* Use a **dedicated** number, never Baramej's main line.
* Keep the daily limit low (default 30 new conversations / day, 90-240 s random gaps, typing simulation).
* Prefer WhatsApp as a **follow-up** for people who already received an email, gave you their card, or know Baramej.
* Never remove the opt-out line, and keep "STOP" handling on.
* To move to the official Meta Cloud API later, only the gateway connector changes. Campaigns, AI and analytics stay the same.

### 7.10 Voice notes (Whisper)
Without transcription a voice note is saved on the lead and handed over to a salesperson. With Whisper the AI
answers it like a text message:
1. Run a Whisper server: `deploy/whisper/` (stand-alone) or the `whisper` profile in `deploy/evolution/`.
   Model `small` is recommended for Arabic + English (~1.5 GB RAM); `base` is lighter, `medium` more accurate.
   Any OpenAI-compatible endpoint also works (e.g. `https://api.openai.com/v1` with your OpenAI key).
2. *Settings > AI Outreach > WhatsApp > Voice notes*: enable, set the URL (`http://localhost:9000/v1`), the API key
   (`WHISPER_API_KEY`, or `docker exec whisper whisper_manage --getkey`), keep model `whisper-1`, leave language empty
   for auto-detect, click **Test Whisper**.
3. Incoming voice notes (WAHA or Evolution) are downloaded, transcribed and stored as
   `[Voice note] <transcript>`; the audio file stays on the lead. If transcription fails, the old behaviour applies
   (handover).

## 8. Notes
* Cold email law: Oman's PDPL and the anti-spam rules of your recipients' countries apply. Only target relevant business contacts,
  keep the unsubscribe footer, and honour every opt-out (the module does this automatically).
