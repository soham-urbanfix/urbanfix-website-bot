# Minimal container image for the Urban Assist API.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install dependencies first so Docker can cache this layer across code changes.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy the application code.
COPY . .

# Config and secrets are provided at runtime via environment variables; never
# baked into the image. See DEPLOYMENT.md.
EXPOSE 8000

# One worker is fine for the MVP. For heavier traffic, scale with multiple
# container replicas behind a load balancer (and move sessions to Redis).
CMD ["python", "-m", "uvicorn", "api.app:app", "--host", "0.0.0.0", "--port", "8000"]
