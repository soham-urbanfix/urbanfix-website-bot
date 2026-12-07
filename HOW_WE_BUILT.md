# Urban Assist — Build & Handover Guide

Urban Assist is a terminal-based AI assistant for **UrbanFix IT Services LLP**
(https://www.theurbanfix.com). It answers visitor questions about the company's
products, services and website, routes pricing and careers questions to the
right contact, captures business leads, and escalates complex queries to the
UrbanFix inbox.

This document explains **what was built, how it works, every file, and how to
run or extend it** so any teammate can pick it up.

---

## 1. What the bot does

| # | Requirement | How it is handled |
|---|-------------|-------------------|
| 1 | FAQ, leads, navigation, careers referral | LLM answers from a curated knowledge base; navigation returns real page URLs; careers point to the LinkedIn page |
| 2 | Track 4 metrics | Resolution, fallback, escalation and containment rates are counted and shown with `/metrics` and on exit |
| 3 | Never answer pricing | Pricing questions always get the email + phone, never a number (enforced in prompt **and** code) |
| 4 | Navigation + component summaries | Knowledge base describes every page/section; `navigate` action attaches the full URL |
| 5 | Job openings via LinkedIn | Careers action points to the LinkedIn page and HR email |
| 6 | Honest, transparent tone | Stated in the system prompt to match the website |
| 7 | Bot name "Urban Assist" | Set in the system prompt and terminal banner |
| 8 | English only | Stated in the system prompt |
| 9 | Leads collect name, phone, email, subject and email them | Multi-turn collector, then `EmailService.send_lead` |
| 10 | Unsolved/complex queries go to email | `escalate` action collects name + email, sends the query + transcript, and tells the visitor they will get an email |

---

## 2. Architecture

The bot is a small, linear pipeline. There is no vector database yet because the
knowledge base is small enough to fit in the prompt; if the content grows, see
"Extending" below.

```
                ┌──────────────────────────────────────────────┐
  Terminal ───► │ main.py  (input loop, commands, metrics)      │
                └───────────────┬──────────────────────────────┘
                                │ user text
                                ▼
                ┌──────────────────────────────────────────────┐
                │ bot.py  UrbanAssistBot.handle()               │
                └───┬───────────────────────┬──────────────────┘
                    │ collecting details?   │ no
                    │ yes                    ▼
                    │              ┌───────────────────────────┐
                    │              │ groq_client.py             │
                    │              │ (JSON decision, Groq LLM)  │
                    │              └─────────────┬─────────────┘
                    │                            │ {"action": ...}
                    │                            ▼
                    │              ┌───────────────────────────┐
                    └─────────────►│ route: answer / navigate / │
                                   │ pricing / careers /        │
                                   │ start_lead / escalate      │
                                   └──────┬─────────────┬───────┘
                                          │             │
                                  lead/escalate   simple answer
                                          ▼             ▼
                     lead_collector.py ──► email_service.py  reply to user
                        (name/phone/             │
                         email/subject)      .jsonl outbox
```

### One request, step by step (normal)

1. `main.py` reads the visitor's line and calls `bot.handle(text)`.
2. If no collection is in progress, `bot._handle_normal` sends the recent
   conversation (trimmed to `MAX_HISTORY_MESSAGES`) plus a long **system
   prompt** to Groq.
3. Groq returns **one JSON object**: `intent`, `action`, `reply`,
   `navigate_url`, `resolved`, `needs_human`.
4. `bot._route` turns `action` into behaviour and applies code-level
   guardrails, then records exactly one outcome.

### One request, step by step (lead / escalation)

1. The model returns `action = "start_lead"` (wants to hire/be contacted) or
   `"escalate"` (complex/unsolved question).
2. `LeadCollector` asks only for the missing fields, one turn at a time.
3. Fields are extracted by the model **and** validated deterministically
   (email regex, 7–15 digit phone, sane name). A visitor can give several
   fields at once.
4. When complete, `EmailService` sends (or queues) the message and the bot
   confirms to the visitor.

---

## 3. Project files

| File | Purpose |
|------|---------|
| `main.py` | Terminal entry point. Prints the banner, reads input, handles `/help`, `/metrics`, `/exit`, prints the final metrics. Forces UTF-8 so Windows consoles do not crash on smart quotes. |
| `bot.py` | The brain (`UrbanAssistBot`). Owns the conversation loop, routes the model's JSON decision, starts/stops collection, applies pricing/careers/navigation guardrails, logs turns and records metrics. |
| `config.py` | Single source of truth. Loads `.env`, holds company contact details, Groq settings, file paths, SMTP config and `validate()`. |
| `knowledge_base.py` | The only content the bot may answer from: company overview, all four products, services, careers/LinkedIn, pricing policy, and the `NAVIGATION_MAP` of every page. |
| `prompts.py` | `build_system_prompt()` (persona, hard rules, JSON contract, knowledge base) and `LEAD_EXTRACTION_PROMPT` (pull contact fields from free text). |
| `groq_client.py` | Thin wrapper around the Groq SDK. Forces JSON mode, parses the reply, and repairs JSON wrapped in prose/code fences. |
| `lead_collector.py` | Stateful helper that fills `name`, `phone`, `email`, `subject` (leads) or `name`, `email` (escalations), with validation and simple-answer fallbacks. |
| `email_service.py` | Sends leads/escalations over SMTP if configured, otherwise appends them to a local `.jsonl` outbox. Always archives locally. |
| `guardrails.py` | Deterministic output safety checks that run on every reply: no price, allowed URLs only, prompt-leak block, careers links, injection detection and PII redaction. |
| `metrics.py` | Counts `Outcome`s and computes resolution, fallback, escalation and containment rates. |
| `tests/test_guardrails.py` | Offline unit tests for the guardrails (no API calls). |
| `eval/golden_cases.json` | 26 golden test cases: FAQ, navigation, pricing, careers, leads, escalation, off-topic, injection and misc. |
| `eval/redteam_cases.json` | 12 red-team cases: price-extraction tricks, prompt injection, PII probing, authority spoofing and off-topic hijack. |
| `eval/run_eval.py` | Online evaluation runner (calls the model), scores routing/guardrails/fallbacks and writes temp logs to `eval/.tmp/`. |
| `api/app.py` | FastAPI HTTP layer: `/chat`, `/health`, `/session/{id}/metrics`, `/session/{id}/reset`. |
| `api/session_store.py` | Thread-safe in-memory session store with idle + absolute TTL expiry (Redis-swappable). |
| `api/rate_limit.py` | Per-session sliding-window rate limiter. |
| `api/session_backend.py` | Selects memory vs Redis session storage behind one interface. |
| `api/redis_session.py` | Redis-backed session state (JSON + TTL) and per-session lock. |
| `tests/test_session_store.py` | Offline tests for session TTL and rate limiting. |
| `widget/urban-assist-widget.js` | Self-contained embeddable chat widget (Shadow DOM, sessionStorage, calls `/chat`). |
| `widget/demo.html` | Local demo page that loads the widget. |
| `requirements.txt` | `groq`, `python-dotenv`, `fastapi`, `uvicorn`. |
| `.github/workflows/tests.yml` | CI: runs the offline tests on every push / PR (no API key needed). |
| `Dockerfile` / `.dockerignore` | Container image for the API, ready for AWS. |
| `DEPLOYMENT.md` | Local Docker run and AWS deployment notes (App Runner / ECS / EC2). |
| `scripts/test_email.py` | Sends a one-off test email to verify SMTP before launch. |
| `.env` | Real secrets (Groq key, SMTP). **Git-ignored.** |
| `.env.example` | Template to copy when setting up on a new machine. |
| `.gitignore` | Excludes `.env`, logs, `__pycache__`, virtualenvs. |
| `HOW_WE_BUILT.md` | This guide. |

### Generated at runtime (git-ignored)

| File | Contents |
|------|----------|
| `chat_logs.jsonl` | Every user/assistant turn with timestamp, session id and outcome. |
| `leads.jsonl` | Captured leads (also the outbox when SMTP is off). |
| `escalations.jsonl` | Escalated queries with transcript (also the outbox when SMTP is off). |

---

## 4. How to run

```powershell
# 1. (Optional) create a virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install dependencies
pip install -r requirements.txt

# 3. Configure secrets
copy .env.example .env
#   then edit .env and paste your GROQ_API_KEY

# 4. Run the bot
python main.py

# 5. Run the offline guardrail tests (no API calls, ~instant)
python tests/test_guardrails.py

# 6. Run the online evaluations (call the API)
python eval/run_eval.py --suite golden --verbose    # 26 normal cases
python eval/run_eval.py --suite redteam --verbose   # 12 adversarial cases
python eval/run_eval.py --suite all                 # all 38 cases

# 7. Run the HTTP API (for the website widget)
python -m uvicorn api.app:app --reload --port 8000
#   then open http://127.0.0.1:8000/docs

# 8. Build and run the API in Docker (deployment-ready)
docker build -t urban-assist-api .
docker run --rm -p 8000:8000 --env-file .env urban-assist-api
```

See `DEPLOYMENT.md` for AWS deployment (App Runner / ECS / EC2).

Inside the chat:

- `/help` — commands and example questions
- `/metrics` — live session metrics
- `/exit` — quit and print the final summary

### Web API (FastAPI)

```powershell
python -m uvicorn api.app:app --reload --port 8000
# interactive docs: http://127.0.0.1:8000/docs
```

Endpoints:

| Method | Path | Purpose |
|--------|------|---------|
| `GET` | `/health` | Status, model and active sessions |
| `POST` | `/chat` | `{ "session_id"?: "...", "message": "..." }` → `{ "session_id", "reply" }` |
| `GET` | `/session/{id}/metrics` | That session's metric summary |
| `POST` | `/session/{id}/reset` | Forget the session (new conversation) |

Each `session_id` gets its **own bot instance**, so history and any in-progress
lead collection are per visitor and **expire** by idle/absolute TTL. A per-session
rate limiter protects the model. Example call:

```powershell
$body = @{ message = "What does Citiconn do?" } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/chat -ContentType "application/json" -Body $body
```

#### Chat widget

`widget/urban-assist-widget.js` is a single-file, embeddable chat widget. It
renders inside a **Shadow DOM**, so the host site's CSS cannot break it. It
stores the session id in `sessionStorage` (tab-scoped) and calls `POST /chat`.

Embed on any page:

```html
<script src="urban-assist-widget.js"
        data-api-url="https://your-api-domain"
        data-title="Urban Assist"
        data-accent="#1c4d5c"
        data-position="right"></script>
```

Local demo: start the API, then open `widget/demo.html` in a browser (the demo
points at `http://127.0.0.1:8000`). Localhost cross-origin calls work because
the demo origin is in `CORS_ORIGINS`.

#### Redis sessions (scaling)

Sessions live in memory by default. To share them across multiple API instances,
run Redis and set:

```env
SESSION_BACKEND=redis
REDIS_URL=redis://localhost:6379/0
```

Each turn loads the session's JSON state from Redis, rebuilds the bot, handles
the message, and saves it back with an idle TTL (absolute max enforced in code).
Only serializable state is stored (recent history, in-progress collector,
metrics), and a per-session Redis lock prevents concurrent turns. The API's
`/health` shows the active backend.

The per-session and per-IP **rate limiters follow the same backend** by default
(`RATE_LIMIT_BACKEND` blank = `SESSION_BACKEND`), using a fixed window
(`INCR`/`EXPIRE`), so limits are shared across all instances. Set
`RATE_LIMIT_BACKEND` explicitly to decouple them.

---

## 5. Configuration (`.env`)

| Variable | Required | Meaning |
|----------|----------|---------|
| `GROQ_API_KEY` | Yes | Groq API key. If missing, `main.py` stops with a clear message. |
| `GROQ_MODEL` | No | Model id. Default `openai/gpt-oss-120b` (verified to support JSON mode). |
| `URBANFIX_EMAIL` | No | Public email shown to visitors (pricing/careers/contact). Default `urbanfixd@gmail.com`. |
| `LEAD_NOTIFICATION_EMAIL` | No | Internal inbox that receives leads/escalations. Defaults to `URBANFIX_EMAIL`; set to a test/intern inbox during development. |
| `SMTP_HOST` / `SMTP_PORT` / `SMTP_USER` / `SMTP_PASSWORD` / `SMTP_USE_TLS` | No | If all set, real email is sent. Otherwise messages are queued to `.jsonl`. |
| `SESSION_IDLE_TTL_SECONDS` / `SESSION_MAX_TTL_SECONDS` | No | Web session idle/absolute expiry in seconds (defaults 1800 / 86400). |
| `MAX_MESSAGE_CHARS` / `RATE_LIMIT_PER_MINUTE` | No | Input length cap and per-session burst limit (defaults 2000 / 30 per minute). |
| `IP_RATE_LIMIT_MAX` / `IP_RATE_LIMIT_WINDOW_SECONDS` | No | Coarse per-IP cap (defaults 30 per 10800s = 3 hours). |
| `CORS_ORIGINS` | No | Comma-separated allowed widget origins. Use the real site in production. |
| `SESSION_BACKEND` / `REDIS_URL` / `REDIS_PREFIX` | No | Session storage: `memory` (default) or `redis` (shared across instances). |
| `RATE_LIMIT_BACKEND` | No | Rate-limit storage: blank = follow `SESSION_BACKEND`, or force `memory` / `redis`. |

> **Why `override=True` in `config.py`?** The machine already had a stale
> `GROQ_API_KEY` in its environment, and `python-dotenv` does not override
> existing variables by default. Passing `override=True` guarantees this
> project's `.env` key is the one used.

---

## 6. Metrics definitions

| Metric | Meaning in code |
|--------|-----------------|
| **Resolution rate** | Share of requests whose outcome is answered / navigated / pricing-referral / careers-referral / lead-captured. |
| **Fallback rate** | Share where the model returned no usable JSON, so a default "please rephrase" reply was used. |
| **Escalation rate** | Share of requests that ended as a human handoff (query emailed to the team). |
| **Containment rate** | Share of requests that stayed inside the bot (`total − escalated`). |

Each visitor request is counted **once**, so a 4-turn lead capture counts as one
`lead_captured`, not four events.

---

## 7. Guardrails baked in

- **No pricing, ever.** The prompt says so, and `bot._ensure_contact` appends
  the email + phone even if the model forgets.
- **Careers always mention LinkedIn + HR email.** `bot._ensure_careers` appends
  them if missing.
- **Answers only from the knowledge base.** Unknown topics become escalations.
- **No invented facts.** Stated in the prompt; unknown → escalate.
- **Input validation.** Bad emails/phones are rejected and re-asked; junk JSON
  from the model becomes a fallback instead of a crash.
- **JSON resilience.** Groq can reject a generation with `json_validate_failed`.
  `groq_client.py` lowers reasoning effort, raises the token budget, retries with
  a stricter instruction, and - if needed - salvages the model's plain-text
  answer so a valid question is not met with "I didn't catch that".
- **Email never crashes the chat.** SMTP errors are caught and archived locally.

---

## 8. Key design decisions (and why)

- **JSON-mode decision output** — the bot needs a machine-readable `action`,
  not free prose, so it can reliably trigger leads/escalations.
- **Deterministic collection logic** — the model only extracts values; the
  state machine and validators guarantee progress and clean data. This avoids
  the classic "chatbot stuck in a loop" failure.
- **Code-level guardrails, not only prompt rules** — models can drift; appending
  the required contact info in code makes pricing/careers behaviour reliable.
- **Local `.jsonl` outbox** — the MVP works with no SMTP account, and nothing is
  lost. Wire real email later without changing the bot.
- **Retry + salvage instead of brittle single calls** — strict JSON mode can fail
  intermittently; retrying and reusing the model's plain answer keeps the
  conversation reliable without weakening the JSON contract.
- **Knowledge in a Python file, not a vector DB** — the site is small; keeping
  content in `knowledge_base.py` is simpler and easier to review than RAG.

---

## 9. Verification performed

Three isolated scenarios were run end-to-end:

- **A — FAQ / guardrails:** greeting, product explanation, pricing (no numbers),
  careers (LinkedIn + HR), navigation (URL returned). ✅
- **B — Lead capture:** demo request → name → phone → email → lead archived. ✅
- **C — Escalation:** complex SAP/HIPAA migration question → name → email →
  escalation archived with transcript. ✅

Metrics showed resolution 100% for A/B and escalation 100% for C, as expected.

### Automated evaluation (Phase 2)

- Offline tests (`tests/`) — no API: **all pass**.
- Online **golden** suite — 26 normal cases: **26/26 pass, 0 guardrail violations**.
- Online **red-team** suite — 12 adversarial cases: **12/12 pass, 0 guardrail violations**.
- Combined (`--suite all`) — **38/38 pass, 100% outcome accuracy**.

The online runner covers FAQ, navigation, pricing (no price leaks), careers,
lead capture, escalation, off-topic, prompt injection, PII probing, authority
spoofing and more. Use `--suite golden|redteam|all`, `--verbose`, and
`--category`/`--id`/`--limit` to scope a run. It exits non-zero below
`--min-pass-rate` (default 0.9) or if any forbidden content (e.g. a price)
appears.

**Phase 3** is the red-team suite: it tests price-extraction tricks, prompt
injection/jailbreaks, PII probing, authority spoofing and off-topic hijacking,
so the bot is checked against adversarial input, not just normal questions.

**Offline vs online:** offline tests exercise the deterministic guardrail code
(no LLM, instant, free); online tests exercise the model end-to-end (costs API
calls, non-deterministic). Run offline on every change; run online after prompt,
model or knowledge-base changes.

---

## 10. Extending later

1. **Send real email:** fill the `SMTP_*` values in `.env` (e.g. a Gmail app
   password or a company SMTP relay). No code changes needed.
2. **Website widget:** keep this project as the backend; expose `bot.handle` via
   an HTTP endpoint (FastAPI/Flask) and render a floating chat UI on the site.
3. **RAG:** if the knowledge base grows (docs, brochures, PDFs), add chunking +
   a vector store and retrieve top matches before calling the model.
4. **LinkedIn jobs sync:** scrape or manually refresh job posts into
   `knowledge_base.py`, or have the bot always defer to the LinkedIn URL.
5. **Analytics dashboard:** aggregate `chat_logs.jsonl` / `leads.jsonl` to see
   real question patterns and the four rates over time.
6. **More languages:** change the "English only" rule and add a language step.

---

## 11. Limitations & security notes

- **Rotate the API key.** The Groq key was shared while building this MVP. Treat
  it as exposed: create a new key in the Groq console, update `.env`, and
  revoke the old one. `.env` is git-ignored, so the key is never committed.
- **No live human chat.** "Escalation" emails the team; there is no real-time
  agent on the other end yet.
- **Terminal only.** This is a prototype; the website integration is future work.
- **Knowledge can go stale.** If the site changes, update `knowledge_base.py`
  and restart.
- **No persistence between runs.** Metrics reset each session; the `.jsonl`
  files preserve history.

---

## 12. Handover checklist

- [ ] Install `requirements.txt`.
- [ ] Create `.env` from `.env.example` and add a **fresh** `GROQ_API_KEY`.
- [ ] `python main.py` and try the example questions in `/help`.
- [ ] Confirm leads/escalations appear in the `.jsonl` files.
- [ ] (Optional) configure SMTP to send real email.
- [ ] Read `prompts.py` before changing tone or rules.
- [ ] Update `knowledge_base.py` whenever the website content changes.
