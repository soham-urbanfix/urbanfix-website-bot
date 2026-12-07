# Deploying the Urban Assist API

The bot's HTTP API (`api/app.py`) is a standard FastAPI app and runs from a
`Dockerfile`. This guide covers running it locally and deploying it to AWS when
access is available.

---

## 1. Run locally with Docker

```powershell
docker build -t urban-assist-api .
docker run --rm -p 8000:8000 --env-file .env urban-assist-api
```

Then open http://127.0.0.1:8000/docs and http://127.0.0.1:8000/health.

---

## 2. Required environment variables

Set these on the host / service (never bake them into the image):

| Variable | Required | Notes |
|----------|----------|-------|
| `GROQ_API_KEY` | Yes | Model API key. Store as a secret. |
| `GROQ_MODEL` | No | Default `openai/gpt-oss-120b`. |
| `URBANFIX_EMAIL` | No | Public contact email. |
| `LEAD_NOTIFICATION_EMAIL` | No | Internal lead inbox. |
| `SMTP_*` | No | Enables real email when set. Verify with `python scripts/test_email.py`. |
| `SESSION_IDLE_TTL_SECONDS` / `SESSION_MAX_TTL_SECONDS` | No | Session expiry. |
| `MAX_MESSAGE_CHARS` / `RATE_LIMIT_PER_MINUTE` | No | Abuse limits. |
| `CORS_ORIGINS` | No | **Set to your real site origin(s)** in production, e.g. `https://www.theurbanfix.com`. |

---

## 3. Deploy to AWS

### Option A - App Runner (simplest)

1. Build and push the image to Amazon ECR:
   ```bash
   aws ecr create-repository --repository-name urban-assist-api
   aws ecr get-login-password --region <REGION> \
     | docker login --username AWS --password-stdin <ACCOUNT_ID>.dkr.ecr.<REGION>.amazonaws.com
   docker tag urban-assist-api:latest <ACCOUNT_ID>.dkr.ecr.<REGION>.amazonaws.com/urban-assist-api:latest
   docker push <ACCOUNT_ID>.dkr.ecr.<REGION>.amazonaws.com/urban-assist-api:latest
   ```
2. Create an **App Runner** service from that image.
   - Port: **8000**
   - Health check path: **`/health`**
   - Add environment variables above; put `GROQ_API_KEY` (and SMTP password) in
     **Secrets** backed by AWS Secrets Manager.
3. App Runner gives you an HTTPS URL; use it as the widget's `data-api-url`.

### Option B - ECS Fargate

- Push the image to ECR (as above).
- Create a task definition (container port 8000, env + secrets from Secrets
  Manager / SSM), an ALB target group with health check `/health`, and a service.

### Option C - EC2

- Install Docker, copy the repo, `docker build`, then
  `docker run -d -p 8000:8000 --env-file .env --restart unless-stopped urban-assist-api`.
- Put Nginx/Caddy in front for HTTPS.

---

## 4. Sessions and scaling (important)

Session storage is selected with `SESSION_BACKEND`:

- **One instance (MVP):** `SESSION_BACKEND=memory` (default) is fine. Each
  visitor's session lives in the process and expires by TTL.
- **Multiple replicas:** set `SESSION_BACKEND=redis` and `REDIS_URL` (e.g. an
  ElastiCache Redis). All instances then share conversation state, so **no
  sticky sessions are needed**. Each turn loads the JSON state, rebuilds the
  bot, handles the message and saves it back with an idle TTL (the absolute max
  is enforced in code). A per-session Redis lock prevents concurrent turns.
- Only **serializable state** is stored (recent history, in-progress lead
  collector, metrics) — never live objects or secrets.

```env
SESSION_BACKEND=redis
REDIS_URL=redis://<host>:6379/0
```

The per-session and per-IP **rate limiters follow the same backend** by default
(`RATE_LIMIT_BACKEND` blank = `SESSION_BACKEND`). With Redis, those limits are
shared across all instances too. Set `RATE_LIMIT_BACKEND` explicitly if you want
to decouple them.

---

## 5. Embed the widget

On the website, load the widget with the deployed API URL:

```html
<script src="/path/urban-assist-widget.js"
        data-api-url="https://your-api-domain"
        data-title="Urban Assist"
        data-accent="#1c4d5c"
        data-position="right"></script>
```

Make sure `CORS_ORIGINS` includes the site's origin so the browser can call the
API.

---

## 6. Health, logs and security

- **Health check:** `GET /health` returns `{"status":"ok", ...}`. Use it for the
  load balancer / App Runner health check.
- **Logs:** the app logs to stdout; on ECS/App Runner these flow to CloudWatch.
- **Secrets:** never commit `.env` or bake keys into the image. Use Secrets
  Manager / SSM / the platform's secret store.
- **TLS:** terminate HTTPS at the ALB / App Runner / reverse proxy.
- **Rate limiting / CORS:** tune `RATE_LIMIT_PER_MINUTE` and `CORS_ORIGINS` for
  production.
