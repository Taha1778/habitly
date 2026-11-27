# syntax=docker/dockerfile:1
FROM python:3.12-slim-bookworm AS dependencies
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    HOME=/home/habitly MEAL_DATA_DIR=/data/meals HABITLY_STATE_DIR=/data/state \
    PYTHONPATH=/app:/app/backend:/app/automation
RUN groupadd --gid 1000 habitly && useradd --uid 1000 --gid habitly --create-home habitly \
    && mkdir -p /data/meals /data/state \
    && chown -R habitly:habitly /data /home/habitly
WORKDIR /app
COPY docker/runtime-requirements.txt /app/docker/runtime-requirements.txt
RUN pip install --no-cache-dir -r docker/runtime-requirements.txt
FROM dependencies AS runtime
COPY --chown=habitly:habitly . /app
USER habitly
EXPOSE 18965
CMD ["python", "server.py"]

FROM dependencies AS voice
USER root
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*
COPY docker/voice-requirements.txt /app/docker/voice-requirements.txt
RUN pip install --no-cache-dir -r docker/voice-requirements.txt \
    && mkdir -p /data/models && chown habitly:habitly /data/models
COPY --chown=habitly:habitly . /app
USER habitly
CMD ["python", "docker/start_voice.py"]
