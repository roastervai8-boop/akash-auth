FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends libpq5 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
COPY bootstrap_admin.py prepare_db.py init_db.py start.sh ./
RUN chmod +x start.sh

# SQLite lives here; mount a volume on /data and set
# DATABASE_URL=sqlite+aiosqlite:////data/akash.db to keep it across deploys.
RUN mkdir -p /data
ENV DATABASE_URL=sqlite+aiosqlite:///./akash.db

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:%s/api/health' % os.getenv('PORT','8000'), timeout=4)" || exit 1

CMD ["./start.sh"]
