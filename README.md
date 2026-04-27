# Gov-Monitor

A local-first, self-hosted dashboard for tracking near real-time U.S.
government activity across federal agencies and (optionally) all 50 state
governments. Federal coverage is fully open-source under AGPL-3.0; 50-state
coverage ships as a separate commercial add-on (see
[COMMERCIAL.md](./COMMERCIAL.md)).

The stack is FastAPI + PostgreSQL + Redis + APScheduler workers + a
Vite/TypeScript frontend, all wired together in `docker-compose.yml`.

---

## Federal-only quickstart

This is the default, fully open-source build. No commercial license, no extra
dependencies, no GitHub PAT required.

### 1. Prerequisites

- Docker Engine 25+ and Docker Compose v2
- Free host ports `8000` (backend), `5432` (postgres), `6379` (redis)
- A populated `.env` at the repo root - copy `.env.example` if present and
  fill in the required keys (see comments in that file)

### 2. Bring up the stack

```bash
docker compose up -d --build
```

The first build pulls Playwright and its Chromium binary, so expect ~5-8
minutes the first time. Subsequent rebuilds are seconds.

### 3. Verify

```bash
curl http://localhost:8000/health/                  # 200 OK
curl http://localhost:8000/admin/state-pack/status  # {"available": false, "state_count": 0, ...}
curl 'http://localhost:8000/bills/?limit=5'         # federal bills
curl 'http://localhost:8000/executive-orders/?limit=5'
curl 'http://localhost:8000/regulatory/?limit=5'
```

The map view will show a "State coverage not enabled" banner. That is
expected - it is the public framework's empty state for the optional add-on.
Federal data continues to flow through every other view.

### 4. Iterate

- Source-rebuild changes in `backend/app/`:
  `docker compose up -d --build backend workers`
- Frontend hot-reload: see `docker-compose.dev.yml` for the Vite dev server.

---

## Adding state coverage (commercial)

The `govmonitor-state-pack` package adds curated configuration for all 50
state governors and the bundled `state-agencies.md` reference document. Once
installed, the framework auto-detects it at startup, schedules the state
workers, and unlocks the per-state map drill-downs.

### 1. License

State coverage is dual-licensed AGPL-3.0 + commercial. Hobbyist /
non-commercial use is permitted under AGPL-3.0; commercial deployments
require a commercial license. See [COMMERCIAL.md](./COMMERCIAL.md) for terms,
pricing, and the contact e-mail.

### 2. Install (production)

The recommended approach uses a fine-grained GitHub Personal Access Token
(PAT) with `Contents: Read` scoped strictly to the private repository:

```bash
pip install "git+https://${PAT}@github.com/Lildvs/govmonitor-state-pack.git"
```

Do **not** embed the PAT directly in image layers or shell history; pass it
via environment variable, `~/.netrc`, or `GIT_ASKPASS`.

### 3. Install (dev loop, no rebuild)

For active development against both repositories simultaneously, clone the
private package as a sibling directory and bind-mount it via the supplied
override template:

```bash
git clone https://github.com/Lildvs/govmonitor-state-pack.git \
  ../govmonitor-state-pack

cp docker-compose.override.yml.example docker-compose.override.yml
docker compose up -d --force-recreate backend workers
```

### 4. Verify

```bash
docker compose logs backend | grep state-pack    # "State-pack loaded (vX.Y.Z): 50 state configs available"
curl http://localhost:8000/admin/state-pack/status
# {"available": true, "version": "0.1.0", "state_count": 50, "install_url": "..."}
```

The map empty-state banner disappears, the scheduler enrolls the
`governor_scraper`, `governor_recon`, and `governor_transition` jobs, and
admin endpoints under `/admin/governor-confirm` start returning 200 instead
of 503.

### 5. Uninstall / regression

Removing the bind mount (or `pip uninstall govmonitor-state-pack`) and
restarting the stack degrades cleanly back to federal-only mode. The
backend logs a single `WARNING` at startup; nothing crashes, no migrations
are required.

---

## Architecture overview

| Layer | Public (this repo) | Private add-on |
|---|---|---|
| Framework | FastAPI app, scheduler, all federal workers, state scraper engine, frontend, infra (`stealth_browser`, `akamai_navigate_headers`) | - |
| State data | `app/state_pack.py` (optional-import shim) | `STATE_CONFIGS`, `GovernorTerm`, `load_governor_overrides`, `state-agencies.md` |
| License | AGPL-3.0 | Proprietary; commercial license available |

The shim ([`backend/app/state_pack.py`](./backend/app/state_pack.py)) is the
**only** module in the public tree that imports the private package. Every
other public caller (workers, admin router, scheduler) imports through it,
which is what makes graceful degradation possible.

## Reporting issues / commercial inquiries

- Bug reports for the public framework: GitHub Issues on this repo
- State-pack support, licensing, custom deployment: see
  [COMMERCIAL.md](./COMMERCIAL.md)
