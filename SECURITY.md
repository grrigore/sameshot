# Security

## Where your API key goes

SameShot runs on **your** OpenRouter or Google AI Studio key.

**In the browser (Settings, top right)**
- The key is kept in that browser only: `localStorage`, or `sessionStorage` if you untick
  "remember on this device".
- It is sent with each API request as a header (`x-openrouter-key` / `x-google-key`).
- The server uses it for that one call and forwards it only to the provider
  (`openrouter.ai` or `generativelanguage.googleapis.com`). It is never written to disk or
  to the logs.

**In `.env`, or in the macOS keychain**
- `OPENROUTER_API_KEY` / `GOOGLE_API_KEY` are used when no key is typed in Settings.
- `SAMESHOT_SERVER_KEY=never` ignores them, so only the key from Settings counts.

**The key-store endpoints** (`/api/settings/keys`) write to the macOS keychain or
`~/.sameshot/keys.json`. They never return a key.

## Who gets in

SameShot is for one person on one computer. There is no login and no account, so there is one
rule instead: **it only answers the computer it runs on**. Everyone else gets `403`, on every
page and every endpoint.

- The request has to come from a loopback address and carry no proxy headers.
- The address has to say `localhost`, `127.0.0.1` or `[::1]`. That closes DNS rebinding, where a
  website points its own domain at your machine.
- A change asked for by another website is refused, by its `Origin`.

Do not put it on a server or behind a tunnel. A proxy that hides its forwarding headers and
rewrites the host would make strangers look local, and they would get your projects and spend
your key.

## What can be uploaded

Photos (JPEG, PNG, WebP) and ordinary clip formats. ffmpeg is told which containers it may open,
so a playlist that points at other files on your disk is refused.

## Reporting a vulnerability

Please **do not open a public issue**. Use GitHub's private vulnerability reporting
(Security → "Report a vulnerability") on this repository. You will get an answer within a few
days. Fixes are credited unless you ask otherwise.
