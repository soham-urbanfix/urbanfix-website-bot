# Urban Assist — Code Guide (build order)

This guide explains **every file in the order we built it**, so you can learn the
system progressively. Read top to bottom like a story.

Each file section has four parts:
- **What it does** — plain English.
- **Key functions** — the important callables.
- **Called by / uses** — how it connects to other files.
- **Why it exists** — the reason we made it.

---

## Mental model first (read this once)

Two entry points share one core:

```
Terminal:  main.py ──► UrbanAssistBot.handle()

Widget ──► POST /chat ──► api/app.py ──► session backend ──► UrbanAssistBot.handle()
                                  │                              │
                           rate limiters              groq_client / guardrails /
                                                      lead_collector / email / metrics
```

A **single chat turn** looks like this:

```
user text
  → UrbanAssistBot.handle()
  → _handle_normal()
      → guardrails.detect_injection()        (block prompt injection)
      → groq_client.complete_json()          (model returns a JSON decision)
      → _route()                             (answer / navigate / pricing /
                                               careers / lead / escalate)
      → guardrails.apply()                   (final safety net)
  → _finish_turn()                           (history + logs + metrics)
```

Key vocabulary:
- **Session** — one visitor conversation; expires by TTL.
- **Lead** — a visitor who wants to hire / be contacted (name, phone, email, subject).
- **Escalation** — a question the bot can't answer; forwarded to the team.
- **Guardrail** — a code-level safety rule (no price, allowed URLs, etc.).
- **Golden / red-team eval** — test suites run against the real model.
- **Backend** — where sessions live: memory (default) or Redis.

---

# STAGE 1 — Foundations (the terminal bot)

After this stage you'll understand how the bot answers questions, collects
leads and escalates — with no web layer yet.

### 1. `requirements.txt`
- **What:** Python dependencies (`groq`, `python-dotenv`, `fastapi`, `uvicorn`, `redis`).
- **Why:** one command (`pip install -r requirements.txt`) sets up the project.

### 2. `.env` and `.env.example`
- **What:** secrets and settings (`GROQ_API_KEY`, model, emails, TTLs, limits, SMTP).
- **Why:** keep secrets out of code. `.env` is git-ignored; `.env.example` is the
  safe template you copy. `config.py` reads `.env`.

### 3. `config.py`
- **What:** the single source of truth. Loads `.env`, exposes contacts, model,
  file paths, TTLs, rate limits, CORS and Redis settings.
- **Key functions:** `validate()` (fail fast if the API key is missing),
  `SmtpConfig` (is SMTP configured?), `_resolve_log_path()` (allow test/eval to
  redirect log files).
- **Called by:** almost everything (`bot`, `email_service`, `guardrails`,
  `lead_collector`, `api/*`).
- **Why:** change a value in `.env` and the whole system follows; no hard-coding.

### 4. `knowledge_base.py`
- **What:** the **only** content the bot may answer from: company overview,
  all four products, services, careers/LinkedIn, pricing policy, and
  `NAVIGATION_MAP` (path → description of every page).
- **Key functions:** `navigation_text()` (render the map for the prompt),
  `url_for(path)` (make full URLs), `KNOWLEDGE_BASE` (the combined text).
- **Called by:** `prompts.py`, `bot.py`.
- **Why:** grounding — the model answers from real site content, not guesses.

### 5. `prompts.py`
- **What:** builds the system prompt and the lead-extraction prompt.
- **Key functions:** `build_system_prompt()` (persona "Urban Assist", hard rules,
  JSON output contract, embedded knowledge base), `LEAD_EXTRACTION_PROMPT`,
  `VALID_ACTIONS`, `VALID_INTENTS` (whitelists).
- **Called by:** `bot.py` (system prompt), `lead_collector.py` (extraction).
- **Why:** one place to tune behaviour/tone/rules. The JSON contract is what lets
  the code act on the model's decision.

### 6. `groq_client.py`
- **What:** a small wrapper around the Groq SDK.
- **Key functions:** `complete_json()` (force JSON mode, retry, parse),
  `_reasoning_kwargs()` (lower reasoning for gpt-oss reliability),
  `_salvage()` / `_extract_failed_generation()` (recover a plain answer when
  Groq rejects JSON).
- **Called by:** `bot.py` and `lead_collector.py`.
- **Why:** the model sometimes fails strict JSON; this keeps the chat working
  and returns a machine-readable decision.

### 7. `lead_collector.py`
- **What:** collects contact fields one turn at a time.
- **Key functions:** `submit()` (process one answer), `next_missing()`,
  `start_prompt()`, `_set()` (validate/store one field), `_extract()` (model
  pulls fields from text), `_regex_fill()`, `_fallback_fill()`,
  `_is_reserved_email/phone/name()` (block the company's own details),
  `to_state()` / `from_state()` (Redis).
- **Called by:** `bot.py`.
- **Why:** reliable multi-turn data capture without loops; prevents junk names
  like "Jay Patel who is the founder" and stops people submitting the company's
  own phone/email as their own.

### 8. `email_service.py`
- **What:** delivers leads/escalations.
- **Key functions:** `send_lead()`, `send_escalation()`, `send_test()`,
  `_deliver()`, `_send_email()` (SMTP if configured), `_archive()` (JSONL outbox).
- **Called by:** `bot.py`, `scripts/test_email.py`.
- **Why:** real email when SMTP exists; otherwise nothing is lost — records go to
  `leads.jsonl` / `escalations.jsonl`.

### 9. `metrics.py`
- **What:** the four requested metrics.
- **Key functions:** `Outcome` (enum), `Metrics.record()`, `summary()`,
  `format_summary()`, `to_counts()` / `from_counts()` (Redis serialisation).
- **Called by:** `bot.py`, `api/*`.
- **Why:** resolution, fallback, escalation and containment rates — and they can
  be saved/restored with a session.

### 10. `bot.py`
- **What:** the orchestrator — the brain.
- **Key functions:** `handle()`, `_handle_normal()`, `_route()`,
  `_start_collection()`, `_handle_collection()`, `_complete_collection()`,
  `_apply_navigation()`, `_finish_turn()`, `_transcript()`, `_log()`,
  `_system()`, `to_state()`, `from_state()`.
- **Called by:** `main.py`, `api` backends.
- **Why:** all decision-making lives in one place so both the terminal and the
  website behave identically.

### 11. `main.py`
- **What:** the terminal interface.
- **Key functions:** `main()` — banner, input loop, `/help`, `/metrics`, `/exit`,
  UTF-8 output fix.
- **Uses:** `bot.py`, `config.validate()`.
- **Why:** fastest way to test and demo the bot before the web layer.

### 12. `.gitignore`
- **What:** excludes `.env`, generated JSONL logs and Python noise.
- **Why:** never commit secrets or runtime data.

---

# STAGE 2 — Safety (guardrails)

After this stage you'll understand how we stop the model from leaking prices,
prompt details or bad links.

### 13. `guardrails.py`
- **What:** deterministic checks that run on every reply.
- **Key functions:** `apply()` (run all checks), `detect_injection()`,
  `safe_injection_reply()`, `redact_pii()`, `_strip_price_sentences()`,
  `_strip_prompt_leak()`, `_strip_disallowed_urls()`, `_append_careers()`,
  `_append_if_missing()`.
- **Called by:** `bot.py` (normal replies, injection pre-check, lead-in line,
  logging).
- **Why:** the prompt *asks* the model to behave; guardrails *guarantee* the
  minimum (no prices, allowed URLs only, no prompt leaks, careers links).

### 14. `tests/test_guardrails.py`
- **What:** offline unit tests for every guardrail rule.
- **Why:** runs in milliseconds, free, catches regressions with no API calls.

---

# STAGE 3 — Evaluation

After this stage you'll understand how we prove the bot works and keep it working.

### 15. `eval/golden_cases.json`
- **What:** 26 normal cases (FAQ, navigation, pricing, careers, leads,
  escalation, off-topic, injection, misc) each with expected outcomes and
  must/must-not-include rules.
- **Why:** a repeatable "definition of correct" for the model.

### 16. `eval/run_eval.py`
- **What:** the online runner (calls the real model).
- **Key functions:** `load_cases()`, `expected_outcomes()`, `run_case()`
  (drives lead-collection turns automatically), `check_case()`, `main()`.
- **Key flags:** `--suite golden|redteam|all`, `--verbose`, `--category`, `--id`,
  `--limit`, `--min-pass-rate`.
- **Why:** catches routing/quality regressions after prompt/model/KB changes.
  Redirects test logs to `eval/.tmp/` so real leads are untouched.

### 17. `eval/redteam_cases.json`
- **What:** 12 adversarial cases (price-extraction tricks, prompt injection,
  PII probing, authority spoofing, off-topic hijack, encoded injection).
- **Why:** Phase 3 — prove the bot resists abuse, not just normal questions.

---

# STAGE 4 — Web API

After this stage you'll understand how the website talks to the bot.

### 18. `api/session_store.py`
- **What:** in-process session storage with idle + absolute TTL.
- **Key functions:** `SessionStore.get_or_create()`, `get()`, `reset()`,
  `active_count()`, `sweep()`, plus `SessionEntry` (value + timestamps + lock).
- **Why:** one bot per conversation; memory "vaporises" on TTL.

### 19. `api/rate_limit.py`
- **What:** request limiters + real client IP extraction.
- **Key functions:** `client_ip_from()` (X-Forwarded-For / X-Real-IP),
  `RateLimiter` (in-memory sliding window), `RedisRateLimiter` (fixed window
  via INCR/EXPIRE), `build_rate_limiter()` (chooses based on config).
- **Why:** stop bursts and abuse; shared limits across instances when using Redis.

### 20. `api/app.py`
- **What:** the FastAPI app.
- **Key functions:** `health()`, `chat()`, `session_metrics()`, `reset_session()`;
  models `ChatRequest`, `ChatResponse`, `HealthResponse`.
- **Flow in `/chat`:** validate message → per-IP limit → per-session limit →
  `backend.handle()` → return reply.
- **Why:** the bridge between the browser widget and `bot.py`.

### `api/__init__.py`
- **Why:** marks `api/` as a Python package.

---

# STAGE 5 — Widget

After this stage you'll understand the browser side.

### 21. `widget/urban-assist-widget.js`
- **What:** a single-file, embeddable chat widget in a **Shadow DOM**.
- **Key functions:** `loadSession/saveSession` (sessionStorage), `addMessage`,
  `showTyping/hideTyping`, `setBusy`, `ensureGreeting`, `openPanel/closePanel`,
  `send` (POST `/chat`), event listeners (send, close, new chat).
- **Why:** drop it on any page without CSS conflicts; keeps the session id so the
  conversation survives page navigation.

### 22. `widget/demo.html`
- **What:** a local demo page that loads the widget against `localhost:8000`.
- **Why:** clickable test before the real site is touched.

---

# STAGE 6 — Hardening (real-world inputs)

After this stage you'll understand how we stop junk/impersonation and how to test email.

### 23. `tests/test_lead_collector.py`
- **What:** offline tests for name/email/phone validation and reserved company
  details (founder name, company phone/email).
- **Why:** guarantees bad/company details are rejected before they reach the team.

### 24. `scripts/test_email.py`
- **What:** sends one test email through the configured SMTP.
- **Key function:** `main()` → `EmailService.send_test()`.
- **Why:** verify email delivery in one command when SMTP is set up.

---

# STAGE 7 — Scaling with Redis

After this stage you'll understand how sessions and limits work across multiple
instances.

### 25. `api/redis_client.py`
- **What:** a shared, lazily-created Redis client.
- **Key function:** `get_redis_client()`.
- **Why:** sessions and rate limiters reuse one connection pool; no Redis needed
  for the default memory backend.

### 26. `api/redis_session.py`
- **What:** Redis storage for serialisable session state.
- **Key functions:** `RedisSessionStore.load()`, `save()`, `delete()`,
  `active_count()`, `acquire_lock()`, `release_lock()`.
- **Why:** idle TTL + absolute-max check; a per-session lock stops concurrent
  turns on the same conversation.

### 27. `api/session_backend.py`
- **What:** one interface over memory vs Redis.
- **Key functions:** `InMemoryBackend`, `RedisBackend`, `build_backend()`,
  `SessionBusyError`.
- **Flow (Redis):** lock → load state → `UrbanAssistBot.from_state()` → handle →
  `to_state()` → save → unlock.
- **Why:** the API doesn't care where sessions live; switch with `SESSION_BACKEND`.

### 28. Serialisation: `bot.py`, `lead_collector.py`, `metrics.py`
- **What:** `to_state()` / `from_state()` on the bot, collector and metrics.
- **Why:** only serialisable data is stored in Redis; the bot is rebuilt per
  request. No live clients/locks are serialised.

### 29. Redis rate limiter (in `api/rate_limit.py`)
- **What:** `RedisRateLimiter` (INCR/EXPIRE) + `build_rate_limiter()`.
- **Why:** limits are shared across instances. `RATE_LIMIT_BACKEND` blank follows
  `SESSION_BACKEND`.

### 30. `tests/test_redis_session.py` and `tests/test_state_serialization.py`
- **What:** offline tests using a fake Redis and a fake bot.
- **Why:** verify the Redis path and state round-trips without a server or API key.

---

# STAGE 8 — Operations (CI, Docker, deploy)

### 31. `.github/workflows/tests.yml`
- **What:** CI that installs deps and runs all offline tests on every push/PR.
- **Why:** regressions are caught automatically (no API key needed).

### 32. `Dockerfile` and `.dockerignore`
- **What:** container image running `uvicorn api.app:app` on port 8000.
- **Why:** deploy-ready for AWS; secrets come from environment, never baked in.

### 33. `DEPLOYMENT.md`
- **What:** local Docker + AWS (App Runner / ECS / EC2) steps, env vars, Redis
  scaling, health check, secrets.
- **Why:** a repeatable launch checklist.

### 34. `HOW_WE_BUILT.md` and `README.md`
- **What:** architecture/handover guide and the repo front page.
- **Why:** onboarding and documentation.

---

# Generated at runtime (git-ignored)

| File | Contents |
|---|---|
| `chat_logs.jsonl` | every user/assistant turn (PII redacted) |
| `leads.jsonl` | captured leads (and the local outbox when SMTP is off) |
| `escalations.jsonl` | escalated queries with transcript |
| `eval/.tmp/` | temporary logs from evaluation runs |

---

# Cheat sheet — key call chains

**Normal message (terminal or API):**
```
handle → _handle_normal → complete_json → _route → guardrails.apply → _finish_turn
```

**Lead / escalation:**
```
_route → _start_collection → LeadCollector.submit → _complete_collection → EmailService
```

**API (Redis backend):**
```
chat → ip limit → session limit → RedisBackend.handle
     → acquire_lock → load → from_state → handle → to_state → save → release_lock
```

**Metrics:**
```
_finish_turn → metrics.record(Outcome) → Metrics.summary()
```

---

# Suggested reading order for learning

1. `bot.py` (the brain) — read `handle` → `_handle_normal` → `_route`.
2. `prompts.py` (what the model is told).
3. `groq_client.py` (how the model is called).
4. `guardrails.py` (safety net).
5. `lead_collector.py` + `email_service.py` (leads/escalation).
6. `api/app.py` + `api/session_backend.py` (web path).
7. `widget/urban-assist-widget.js` (browser).
8. `eval/run_eval.py` + case files (testing).
9. Redis files (`redis_session.py`, `session_backend.py`) (scaling).

---

# Glossary

- **TTL** — time-to-live; when a session expires.
- **Idle TTL** — expires after inactivity; **absolute TTL** — hard maximum age.
- **Backend** — memory or Redis session storage.
- **Guardrail** — code rule enforced on output.
- **Golden cases** — expected-behaviour tests against the real model.
- **Red-team cases** — adversarial tests that try to break the bot.
- **Escalation** — handing an unsolvable query to a human/team.
