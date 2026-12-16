# Deploying Patronbook

Patronbook is a Django application backed by PostgreSQL. A small co-op can run it on the
smallest virtual server any provider offers.

## Docker Compose (recommended)

```bash
git clone https://github.com/lobojoel2003/Patronbook.git
cd Patronbook
cp .env.example .env
```

Edit `.env`: set `PATRONBOOK_SECRET_KEY` (generate one with
`python -c "import secrets; print(secrets.token_urlsafe(50))"`), `POSTGRES_PASSWORD`,
`PATRONBOOK_ALLOWED_HOSTS` and, behind HTTPS, `PATRONBOOK_CSRF_TRUSTED_ORIGINS`.

```bash
docker compose up -d
docker compose exec web python -m patronbook createsuperuser
```

Open <http://localhost:8000> and sign in. Staff accounts (`is_staff`) run the yearly
cycle; superusers can also use `/admin/`.

Pin a version in production by setting `PATRONBOOK_VERSION=1.0.0` in `.env`; images are
published as `ghcr.io/lobojoel2003/patronbook:<version>`, `:<major>.<minor>`, `:<major>`,
`:latest` and `:build-<number>`.

## Behind a reverse proxy

Terminate TLS at Caddy, nginx or your platform's load balancer and forward to port 8000
with `X-Forwarded-Proto` set. With `PATRONBOOK_HTTPS=1` (the default when debug is off)
Patronbook sets secure cookies, redirects HTTP to HTTPS and sends HSTS. `/healthz` is
exempt from the redirect so health checks work on plain HTTP.

A minimal Caddyfile:

```
patronbook.example.coop {
    reverse_proxy 127.0.0.1:8000
}
```

## Without Docker

```bash
python -m venv .venv && . .venv/bin/activate
pip install patronbook-1.0.0-py3-none-any.whl     # from the GitHub release
export PATRONBOOK_SECRET_KEY=... DATABASE_URL=postgres://user:pass@localhost/patronbook
export PATRONBOOK_ALLOWED_HOSTS=patronbook.example.coop PATRONBOOK_STATIC_ROOT=/srv/patronbook/static
python -m patronbook migrate
python -m patronbook collectstatic --noinput
python -m patronbook createsuperuser
gunicorn patronbook.wsgi --bind 127.0.0.1:8000 --workers 3
```

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `PATRONBOOK_SECRET_KEY` | — (required) | Django secret key |
| `DATABASE_URL` | SQLite file | Any URL `dj-database-url` understands |
| `PATRONBOOK_ALLOWED_HOSTS` | `localhost,127.0.0.1` | Comma-separated host names |
| `PATRONBOOK_CSRF_TRUSTED_ORIGINS` | — | e.g. `https://patronbook.example.coop` |
| `PATRONBOOK_HTTPS` | on unless debug | Secure cookies, HTTPS redirect, HSTS |
| `PATRONBOOK_SSL_REDIRECT` | `1` | Turn off if your proxy already redirects |
| `PATRONBOOK_HSTS_SECONDS` | `31536000` | HSTS max-age |
| `PATRONBOOK_HSTS_SUBDOMAINS` | `0` | Add `includeSubDomains` |
| `PATRONBOOK_TIME_ZONE` | `America/New_York` | Dates on statements and entries |
| `PATRONBOOK_EMAIL_*` | console | SMTP settings for invitations |
| `PATRONBOOK_DEFAULT_FROM_EMAIL` | `patronbook@localhost` | Sender address |
| `PATRONBOOK_MIGRATE` | `1` | Container runs migrations on start |
| `PATRONBOOK_LOG_LEVEL` | `INFO` | Logging level |
| `PATRONBOOK_DEBUG` | `0` | Development only |

## Backups

Everything lives in PostgreSQL. Back it up daily and test a restore:

```bash
docker compose exec db pg_dump -U patronbook patronbook | gzip > patronbook-$(date +%F).sql.gz
```

Member records include taxpayer IDs. Encrypt backups and restrict who can read them.

## Upgrading

```bash
docker compose pull && docker compose up -d
```

Migrations run automatically on start. Read the [changelog](../CHANGELOG.md) first.
