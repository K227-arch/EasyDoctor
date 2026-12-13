# ---- EasyDoctor Django backend ----
FROM python:3.14-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq-dev gcc curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY BACKEND/requirements-prod.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY BACKEND/ .

# Use a dummy secret key just for collectstatic — real key comes from env at runtime
ENV DJANGO_SECRET_KEY=build-time-placeholder \
    DJANGO_DEBUG=False \
    DB_HOST=localhost \
    DB_PORT=5432 \
    DB_NAME=placeholder \
    DB_USER=placeholder \
    DB_PASSWORD=placeholder

RUN python manage.py collectstatic --noinput || true

EXPOSE 10000

CMD gunicorn config.wsgi:application --bind 0.0.0.0:$PORT --workers 2 --timeout 120
