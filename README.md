# urbanfix-website-bot

**Urban Assist** — a terminal-based AI assistant for the UrbanFix website
(https://www.theurbanfix.com).

It answers questions about UrbanFix products, services and the website, helps
visitors navigate, routes pricing and careers questions to the right contact,
captures business leads, and escalates complex queries to the team.

## Features

- FAQ + website navigation with product/component summaries
- Strict pricing guardrail (never quotes numbers; shares contact email/phone)
- Careers referral to the UrbanFix LinkedIn page
- Lead capture (name, phone, email, subject)
- Escalation of complex/unsolved queries by email
- Live metrics: resolution, fallback, escalation and containment rates

## Quick start

```powershell
pip install -r requirements.txt
copy .env.example .env   # then add your GROQ_API_KEY
python main.py
```

Inside the chat: `/help`, `/metrics`, `/exit`.

See [HOW_WE_BUILT.md](HOW_WE_BUILT.md) for the full architecture, file guide and
handover checklist.

## HTTP API

```powershell
python -m uvicorn api.app:app --reload --port 8000
```

Open http://127.0.0.1:8000/docs to try it. Endpoints: `GET /health`,
`POST /chat`, `GET /session/{id}/metrics`, `POST /session/{id}/reset`. Each
session gets its own bot with TTL-based expiry. Session storage is in memory by
default; set `SESSION_BACKEND=redis` + `REDIS_URL` to share sessions across
instances. See [HOW_WE_BUILT.md](HOW_WE_BUILT.md) for details.

## Widget demo

With the API running, open `widget/demo.html` in a browser and click the chat
bubble. To embed on a real page:

```html
<script src="urban-assist-widget.js" data-api-url="https://your-api-domain"></script>
```

The widget is a single file (`widget/urban-assist-widget.js`) and runs in a
Shadow DOM so it won't clash with the site's styles.

## Deployment

The API ships as a Docker image. See [DEPLOYMENT.md](DEPLOYMENT.md) for local
Docker and AWS (App Runner / ECS / EC2). CI runs the offline tests on every push.

## Security

`.env` (API keys, SMTP credentials) and runtime logs are git-ignored and must
never be committed.
