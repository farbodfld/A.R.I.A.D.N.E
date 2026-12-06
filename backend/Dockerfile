# Two targets: `app` (API and Telegram bot) and `worker` (adds Chrome and a virtual display, because
# FindAPhD is read through a real browser window; copied from phd-assistant's Dockerfile).
FROM python:3.12-slim-bookworm AS app
WORKDIR /srv
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY pyproject.toml alembic.ini ./
COPY ariadne ./ariadne
RUN pip install --no-cache-dir . \
    && useradd --create-home --uid 1000 ariadne \
    && mkdir -p /data && chown ariadne:ariadne /data
USER ariadne
ENV ARIADNE_DATA_DIR=/data
CMD ["ariadne", "api"]

FROM app AS worker
USER root
RUN apt-get update && apt-get install -y --no-install-recommends xvfb xauth \
    && if [ "$(dpkg --print-architecture)" = amd64 ]; then patchright install --with-deps chrome; \
       else apt-get install -y --no-install-recommends chromium; fi \
    && rm -rf /var/lib/apt/lists/*
USER ariadne
ENTRYPOINT ["xvfb-run", "-a"]
CMD ["ariadne", "worker"]
