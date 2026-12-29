# Security

## Where your API key goes

SameShot runs on **your** OpenRouter or Google AI Studio key. What happens to it depends on how
you run the app.

**In the browser (Settings, top right)**
- The key is kept in that browser only: `localStorage`, or `sessionStorage` if you untick
  "remember on this device".
- It is sent with each API request as a header (`x-openrouter-key` / `x-google-key`).
- The server uses it for that one call and forwards it only to the provider
  (`openrouter.ai` or `generativelanguage.googleapis.com`). It is never written to disk, to the
  database or to the logs.

**In `.env` on your own machine**
- `OPENROUTER_API_KEY` / `GOOGLE_API_KEY` in `.env` are offered **only to callers on the same
  machine**: the request comes from a loopback address and carries no proxy headers.
- A visitor reaching a hosted copy through nginx, a tunnel or the network never gets the
  operator's key. They bring their own through Settings.
- `SAMESHOT_SERVER_KEY=never` turns the fallback off even locally. `=always` shares it with
  every caller, which is only sane behind your own authentication.

**The key-store endpoints** (`/api/settings/keys`) write to the macOS keychain or
`~/.sameshot/keys.json`. They answer local callers only; everyone else gets `403`.

## Other websites

A page you visit can make your browser send requests to `localhost`. Two checks stop it: a
request only counts as local when the address says `localhost` (or `127.0.0.1`, `[::1]`), which
closes DNS rebinding, and a change asked for by another origin is refused.

## Who can log in

- **Local** (`SAMESHOT_AUTH=auto`, the default): a caller on the same machine is let straight
  in as the single owner of the install. No login link.
- **Deployed**: set `SAMESHOT_AUTH=login`. The Docker Compose file already does. Login is a
  one-time email link: tokens are stored hashed, expire in 15 minutes and burn on first use.
  Sessions last 30 days and can be revoked server-side.
- **Allow-list**: `SAMESHOT_ALLOWED_EMAILS` restricts who may log in. Setting it also turns
  local auto-login off.
- **Isolation**: every user's clips, prompts and renders live under `data/users/<id>/` and are
  served only to that user.

## What can be uploaded

Photos (JPEG, PNG, WebP) and ordinary clip formats. ffmpeg is told which containers it may open,
so a playlist that points at other files on the server is refused.

## What the hosted operator can see

Whoever runs a hosted copy has the uploaded clips and renders on their disk, and the emails
used to log in in their database. They do not get your API key (see above), but a malicious
operator could change the code to log it. If that matters to you, run SameShot locally.

## Reporting a vulnerability

Please **do not open a public issue**. Use GitHub's private vulnerability reporting
(Security → "Report a vulnerability") on this repository. You will get an answer within a few
days. Fixes are credited unless you ask otherwise.
