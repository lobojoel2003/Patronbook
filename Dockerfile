# syntax=docker/dockerfile:1.7
#
# Patronbook production image.
#   docker build -t patronbook .
#   docker run -p 8000:8000 -e PATRONBOOK_SECRET_KEY=... -e DATABASE_URL=postgres://... patronbook

# Override to pull the base image from a mirror, e.g.
#   --build-arg PYTHON_IMAGE=public.ecr.aws/docker/library/python:3.13-slim
ARG PYTHON_IMAGE=python:3.13-slim

FROM ${PYTHON_IMAGE} AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY patronbook ./patronbook
RUN pip wheel --wheel-dir /wheels .

FROM ${PYTHON_IMAGE}

ARG VERSION=dev
ARG BUILD_NUMBER=""
ARG GIT_COMMIT=""
ARG BUILD_DATE=""

LABEL org.opencontainers.image.title="Patronbook" \
      org.opencontainers.image.description="Patronage allocations and internal capital accounts for worker cooperatives" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${GIT_COMMIT}" \
      org.opencontainers.image.created="${BUILD_DATE}" \
      org.opencontainers.image.source="https://github.com/lobojoel2003/Patronbook" \
      org.opencontainers.image.licenses="AGPL-3.0-or-later"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DJANGO_SETTINGS_MODULE=patronbook.settings \
    PATRONBOOK_STATIC_ROOT=/app/static \
    PATRONBOOK_BUILD=${BUILD_NUMBER} \
    PATRONBOOK_COMMIT=${GIT_COMMIT}

RUN groupadd --system --gid 10001 patronbook \
 && useradd --system --uid 10001 --gid patronbook --home-dir /app --create-home patronbook

COPY --from=build /wheels /wheels
RUN pip install /wheels/*.whl && rm -rf /wheels

WORKDIR /app
RUN PATRONBOOK_SECRET_KEY=collectstatic-only python -m patronbook collectstatic --noinput \
 && chown -R patronbook:patronbook /app

COPY docker/entrypoint.sh /usr/local/bin/patronbook-entrypoint
USER patronbook
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4)"

ENTRYPOINT ["patronbook-entrypoint"]
CMD ["gunicorn", "patronbook.wsgi", "--bind", "0.0.0.0:8000", "--workers", "3", "--access-logfile", "-", "--forwarded-allow-ips", "*"]
