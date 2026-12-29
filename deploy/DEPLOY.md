# Deploying SameShot on a server

The app and PostgreSQL run in Docker Compose. A reverse proxy on the host (nginx below, but
Caddy or Traefik work the same way) terminates TLS and forwards to the app on
`127.0.0.1:31850`.

You need: a Linux box with Docker and the Compose plugin, nginx, a domain or subdomain pointing
at the box, and a TLS certificate for it (Let's Encrypt via `certbot`, or an origin certificate
if you sit behind Cloudflare).

## Steps

1. Get the code onto the box (e.g. `/srv/sameshot`), then:
   ```bash
   cp deploy/.env.production.example .env
   openssl rand -hex 32     # -> SAMESHOT_SECRET
   openssl rand -hex 24     # -> POSTGRES_PASSWORD
   nano .env                # APP_URL, the two secrets, SAMESHOT_ALLOWED_EMAILS
   ```
2. Nginx:
   ```bash
   sed "s/REPLACE_WITH_DOMAIN/sameshot.example.com/g" deploy/nginx/sameshot.conf \
     | sudo tee /etc/nginx/sites-available/sameshot.conf
   sudo ln -s /etc/nginx/sites-available/sameshot.conf /etc/nginx/sites-enabled/
   sudo nginx -t && sudo systemctl reload nginx
   ```
   The config expects the certificate under `/etc/letsencrypt/live/<domain>/`. Adjust the two
   `ssl_certificate` lines if yours lives elsewhere.
3. Start:
   ```bash
   ./deploy/deploy.sh
   ```
4. Log in: open the domain and type an email from the allow-list. Without Resend configured, the
   link appears in `docker compose logs -f app`; copy it into the browser. With Resend, it
   arrives by email.

The Compose file sets `SAMESHOT_AUTH=login`, so nobody is let in without a login link, not
even a caller that looks local.

## What people need

Nothing to install. They log in, open **Settings**, paste their own OpenRouter or Google AI
Studio key (it stays in their browser) and upload a clip. Their clips, prompts and renders live
under `/app/data/users/<their id>/` in the `app-data` volume and are never visible to others.
See [SECURITY.md](../SECURITY.md) for where keys go.

## Operations

- Logs: `docker compose logs -f app`
- Restart after a config change: `./deploy/deploy.sh --restart-only`
- Update: `git pull && ./deploy/deploy.sh`
- Backup: `docker compose exec postgres pg_dump -U sameshot sameshot > backup.sql` plus the
  `app-data` volume (`docker run --rm -v sameshot_app-data:/d -v $PWD:/out alpine tar czf /out/data.tgz /d`).
- Disk: clips are up to `SAMESHOT_MAX_UPLOAD_MB` each and nothing is auto-deleted yet. Watch
  `docker system df` and the volume.
