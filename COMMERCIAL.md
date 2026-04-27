# Gov-Monitor commercial licensing & state-pack add-on

The public Gov-Monitor framework in this repository is licensed under the GNU
Affero General Public License, version 3 (AGPL-3.0). The 50-state coverage
add-on (`govmonitor-state-pack`) is **separately licensed**: source-available
under AGPL-3.0 for non-commercial / hobbyist use, and under a commercial
license for production deployments.

This document is **not** a license. It is an overview of the licensing model
and how to obtain the commercial state-pack. The binding terms are in
[LICENSE](./LICENSE) (public framework) and the commercial agreement that is
executed at the time of purchase.

> Authorship note: this repository was authored with significant assistance
> from Anthropic Claude Opus 4.6 (thinking - High) and Opus 4.7 (thinking -
> high) running inside Cursor.

---

## 1. The two-tier model

| Tier | What you get | What it costs |
|---|---|---|
| **Federal-only** | This public repository in full: FastAPI framework, scheduler, federal workers, frontend, infra (`stealth_browser`, `akamai_navigate_headers`), state scraper engine | Free, AGPL-3.0 |
| **Federal + 50 states** | Above, plus the private `govmonitor-state-pack` package (curated `STATE_CONFIGS`, governor terms, `state-agencies.md`) | Commercial license required - contact below |

The public framework runs cleanly without the state-pack: state workers
skip themselves at startup, admin endpoints that need state data return
HTTP 503 with an install pointer, and the map view shows an explanatory
empty-state banner. See [`backend/app/state_pack.py`](./backend/app/state_pack.py)
for the optional-dependency shim.

## 2. AGPL-3.0 in plain language (not legal advice)

- You can run, copy, modify, and self-host the framework for any purpose.
- If you offer the framework as a network service to third parties, AGPL-3.0
  obliges you to make the **complete corresponding source** of your version
  available to those users.
- Internal use within an organization is fine; redistribution requires
  preserving the AGPL terms.

If those obligations are incompatible with your deployment (closed-source
SaaS, embedded use, customer-on-prem distribution, etc.), a commercial
license that grants alternative terms is available. Contact details below.

## 3. Obtaining the state-pack

The state-pack lives in a private GitHub repository:

> `Lildvs/govmonitor-state-pack`

Access is granted upon purchase of a commercial license. After provisioning,
you will be issued a **fine-grained GitHub Personal Access Token (PAT)**
with `Contents: Read` scoped strictly to that repository.

### Recommended install (production)

```bash
# Pass the PAT via environment variable, ~/.netrc, or GIT_ASKPASS.
# Do NOT bake it into Dockerfile layers or shell history.
pip install "git+https://${GOVMONITOR_STATE_PACK_PAT}@github.com/Lildvs/govmonitor-state-pack.git"
```

### Recommended install (dev loop)

Clone the package as a sibling directory and bind-mount it into the running
backend / workers containers via the supplied template:

```bash
git clone https://github.com/Lildvs/govmonitor-state-pack.git \
  ../govmonitor-state-pack
cp docker-compose.override.yml.example docker-compose.override.yml
docker compose up -d --force-recreate backend workers
```

### Verify

```bash
curl http://localhost:8000/admin/state-pack/status
# {"available": true, "version": "0.1.0", "state_count": 50, "install_url": "..."}
```

## 4. PAT handling and supply-chain hygiene

- Generate the PAT at <https://github.com/settings/tokens?type=beta> with the
  **fine-grained** option, scoped to `Lildvs/govmonitor-state-pack` only and
  the **Contents: Read** permission only.
- Set an expiration date no longer than the term of your commercial license.
- Never commit the PAT to source control, never embed it in `Dockerfile`
  `RUN` commands, never paste it into chat or shared logs.
- Recommended at-rest storage: secrets manager (AWS / GCP / Vault), CI/CD
  protected variables, or per-developer `~/.netrc` with `chmod 600`.

## 5. Commercial inquiries

For licensing terms, evaluation copies, custom deployment, or bug reports
specific to the state-pack:

> **Contact:** Maurice M. Moore - <Maurice.M.Moore@outlook.com>

When reaching out, please include:

- Intended deployment shape (single-tenant on-prem, multi-tenant SaaS,
  embedded, internal-only, etc.)
- Approximate number of seats / end-users
- Any compliance constraints (FedRAMP, SOC 2, HIPAA, etc.)
- Whether you need source escrow or modification rights

## 6. Contributions

The public framework accepts community contributions under AGPL-3.0. Until
a Contributor License Agreement (CLA) is in place, please open an issue
before sending a non-trivial PR so we can discuss licensing implications.

## 7. Trademarks

"Gov-Monitor" and the project name are not registered trademarks. Use of the
name to identify the framework is fine; please do not use it in a way that
suggests an official endorsement.
