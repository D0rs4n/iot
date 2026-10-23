# syntax=docker/dockerfile:1
#
# One image for both the web app (gunicorn) and the MQTT listener; they only
# run different commands (see docker-compose.yml). Every base image is pinned
# by tag plus multi-platform index digest, so the build is reproducible and
# works on both amd64 and arm64 machines.

# python:3.12-slim (this tag points to the same digest as 3.12-slim).
FROM python:3.12.15-slim-trixie@sha256:a0f57064cbdcd6285fa45f51237ab0b35ea8ebaed06a1f5973e89e19dfb86704

# uv is a single static binary, copied from Astral's official image.
COPY --from=ghcr.io/astral-sh/uv:0.13.4@sha256:9f130421e930bfbdc563c00740466603f8723158e90297d07957c2294640262b /uv /usr/local/bin/uv

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

# 1. Dependencies only. This layer is rebuilt only when pyproject.toml or
#    uv.lock change; --locked fails if they disagree, and uv checks every
#    package against the SHA-256 hashes in uv.lock.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev

# 2. The application code.
COPY . .

# 3. Static files, collected at build time and served by WhiteNoise. The key
#    is a placeholder: collectstatic needs settings but no secrets.
RUN DJANGO_SECRET_KEY=collectstatic-only python manage.py collectstatic --noinput

# Run as an unprivileged user.
RUN useradd --system --uid 10001 --no-create-home app
USER app

EXPOSE 8000
# --no-control-socket: gunicorn 26's runtime admin socket (for gunicornc) is not used.
CMD ["gunicorn", "iotplatform.wsgi", "--bind", "0.0.0.0:8000", "--workers", "3", "--access-logfile", "-", "--no-control-socket"]
