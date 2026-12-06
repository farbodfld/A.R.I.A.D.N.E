FROM python:3.12-slim-bookworm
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
