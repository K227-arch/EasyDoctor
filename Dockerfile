# ---- EasyDoctor Django backend ----
# Root-level Dockerfile for Render (builds from BACKEND/)
FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq-dev gcc curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY BACKEND/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY BACKEND/ .

RUN python manage.py collectstatic --noinput || true

EXPOSE 10000

CMD gunicorn config.wsgi:application --bind 0.0.0.0:$PORT --workers 2 --timeout 120
