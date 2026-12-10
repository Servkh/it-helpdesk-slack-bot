# Always-on container for the helpdesk bot. Socket Mode = outbound only, so no ports are exposed.
FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY helpdesk/ helpdesk/
COPY kb/ kb/
COPY app.py .

# Run as a non-root user; analytics DB lives in /app/data (mount a volume there to keep it across deploys).
RUN useradd --create-home bot && mkdir -p /app/data && chown bot /app/data
USER bot

CMD ["python", "app.py"]
