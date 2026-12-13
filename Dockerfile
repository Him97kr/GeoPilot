FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY geopilot ./geopilot

# Run as a non-root user
RUN useradd -m app
USER app

EXPOSE 8080
# One worker on purpose: sessions and rate limits are in memory. Render sets $PORT.
CMD ["sh", "-c", "uvicorn geopilot.server:app --host 0.0.0.0 --port ${PORT:-8080} --workers 1 --proxy-headers"]
