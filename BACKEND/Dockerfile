# ---- EasyDoctor Django backend ----
FROM python:3.11-slim

# System deps (psycopg binary needs libpq)
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq-dev gcc curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python dependencies first (layer cache)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy source
COPY . .

# Collect static files at build time
RUN python manage.py collectstatic --noinput || true

EXPOSE 8080

CMD ["python", "manage.py", "runserver", "0.0.0.0:8080"]
