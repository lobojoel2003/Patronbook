#!/bin/sh
# Apply database migrations, then hand over to the container command (gunicorn by default).
set -e

if [ "${PATRONBOOK_MIGRATE:-1}" = "1" ]; then
  python -m patronbook migrate --noinput
fi

exec "$@"
