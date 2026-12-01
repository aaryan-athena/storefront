# Portable image for Google Cloud Run, Fly.io, Railway or any container host.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py ./
COPY engine ./engine
COPY services ./services
COPY templates ./templates
COPY static ./static

RUN useradd --create-home appuser
USER appuser

EXPOSE 8080
CMD exec gunicorn app:app --workers 2 --threads 4 --bind 0.0.0.0:${PORT} --access-logfile -
