"""phase B.13: seed Organization + OrganizationFeed rows for Phase B workers

Idempotent data-migration that:

  1. Ensures the 7 Phase-B agencies exist in ``organizations``
     (CISA, OSHA, OCC, DOJ, IRS, CMS, FDA) — each as a federal
     ``executive_branch`` org with the canonical name we already use
     in worker code (single source of truth).

  2. Inserts one ``organization_feeds`` row per worker source:
       * CISA advisories            → 1 feed
       * OSHA letters of interp     → 1 feed
       * OCC RSS family             → 6 feeds
       * DOJ press releases         → 1 feed
       * DOJ Justice Manual titles  → 1 feed (multi-URL set encoded in
                                              parser_config.titles)
       * IRS Internal Revenue Bull. → 1 feed (two-stage; root index URL)
       * CMS QSO + transmittals     → 1 feed (two URLs in parser_config)
       * FDA guidance (rendered)    → 1 feed

     Each row carries the worker's canonical:
       - ``feed_url``               (primary endpoint)
       - ``feed_type``              ('rss', 'html', 'sitemap', etc.)
       - ``content_type``           ('guidance' or 'press' destination table)
       - ``poll_interval_minutes``  (matches ``schedule_minutes`` on worker)
       - ``parser_config``          (JSONB) — selectors, crawl_delay_s,
                                     auxiliary URLs, render flags, etc.

The data-migration is intentionally idempotent (``ON CONFLICT DO NOTHING``
on a synthetic uniqueness condition checked via ``SELECT WHERE NOT EXISTS``)
so re-running the migration on a partially-seeded DB is safe.

The down-migration removes feeds whose ``parser_config->>'phase'`` matches
this revision tag, leaving any later edits / additions intact.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "f6a7b8c9d0e1"
down_revision: str | None = "e5f6a7b8c9d0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# ---------------------------------------------------------------------------
# Source-of-truth tables (mirror constants in app/workers/*.py).
# Keeping a parallel copy here is intentional: data-migrations must be
# self-contained and stable across future code changes.
# ---------------------------------------------------------------------------

PHASE_TAG = "phase_b"

# (canonical_name, abbreviation, website_url, branch, org_type)
PHASE_B_ORGS: tuple[tuple[str, str, str, str, str], ...] = (
    (
        "Cybersecurity and Infrastructure Security Agency",
        "CISA",
        "https://www.cisa.gov",
        "executive",
        "executive_branch",
    ),
    (
        "Occupational Safety and Health Administration",
        "OSHA",
        "https://www.osha.gov",
        "executive",
        "executive_branch",
    ),
    (
        "Office of the Comptroller of the Currency",
        "OCC",
        "https://occ.gov",
        "executive",
        "executive_branch",
    ),
    (
        "Department of Justice",
        "DOJ",
        "https://www.justice.gov",
        "executive",
        "executive_branch",
    ),
    (
        "Internal Revenue Service",
        "IRS",
        "https://www.irs.gov",
        "executive",
        "executive_branch",
    ),
    (
        "Centers for Medicare and Medicaid Services",
        "CMS",
        "https://www.cms.gov",
        "executive",
        "executive_branch",
    ),
    (
        "Food and Drug Administration",
        "FDA",
        "https://www.fda.gov",
        "executive",
        "executive_branch",
    ),
)


# Feed records: one dict per worker source.
# Each dict carries the org name (resolved to organization_id at upgrade
# time), feed_url, feed_type, content_type, poll_interval_minutes, and
# parser_config JSON (which preserves anything the worker needs at runtime
# beyond feed_url).
PHASE_B_FEEDS: tuple[dict[str, Any], ...] = (
    {
        "source": "cisa_advisories",
        "org": "Cybersecurity and Infrastructure Security Agency",
        "feed_url": "https://www.cisa.gov/cybersecurity-advisories/all.xml",
        "feed_type": "rss",
        "content_type": "guidance",
        "poll_interval_minutes": 30,
        "parser_config": {
            "phase": PHASE_TAG,
            "worker": "app.workers.cisa_advisories.CisaAdvisoriesWorker",
            "crawl_delay_s": 5.0,
            "summary_fallback_html": True,
        },
    },
    {
        "source": "osha_loi",
        "org": "Occupational Safety and Health Administration",
        "feed_url": "https://www.osha.gov/laws-regs/standardinterpretations.xml",
        "feed_type": "rss",
        "content_type": "guidance",
        "poll_interval_minutes": 60,
        "parser_config": {
            "phase": PHASE_TAG,
            "worker": "app.workers.osha_loi.OshaLoiWorker",
            "crawl_delay_s": 5.0,
            "rolling_window_size": 5,
        },
    },
    {
        "source": "occ_bulletins",
        "org": "Office of the Comptroller of the Currency",
        "feed_url": "https://occ.gov/rss/occ_bulletins.xml",
        "feed_type": "rss",
        "content_type": "guidance",
        "poll_interval_minutes": 30,
        "parser_config": {
            "phase": PHASE_TAG,
            "worker": "app.workers.occ_feeds.OccFeedsWorker",
            "crawl_delay_s": 5.0,
            "document_type": "bulletin",
            "category": "bulletin",
        },
    },
    {
        "source": "occ_news",
        "org": "Office of the Comptroller of the Currency",
        "feed_url": "https://occ.gov/rss/occ_news.xml",
        "feed_type": "rss",
        "content_type": "guidance",
        "poll_interval_minutes": 30,
        "parser_config": {
            "phase": PHASE_TAG,
            "worker": "app.workers.occ_feeds.OccFeedsWorker",
            "crawl_delay_s": 5.0,
            "document_type": "news_release",
            "category": "news",
        },
    },
    {
        "source": "occ_community_affairs",
        "org": "Office of the Comptroller of the Currency",
        "feed_url": "https://occ.gov/rss/occ-community-affairs.xml",
        "feed_type": "rss",
        "content_type": "guidance",
        "poll_interval_minutes": 60,
        "parser_config": {
            "phase": PHASE_TAG,
            "worker": "app.workers.occ_feeds.OccFeedsWorker",
            "crawl_delay_s": 5.0,
            "document_type": "community_affairs",
            "category": "community_affairs",
        },
    },
    {
        "source": "occ_publications",
        "org": "Office of the Comptroller of the Currency",
        "feed_url": "https://occ.gov/rss/occ-publications.xml",
        "feed_type": "rss",
        "content_type": "guidance",
        "poll_interval_minutes": 60,
        "parser_config": {
            "phase": PHASE_TAG,
            "worker": "app.workers.occ_feeds.OccFeedsWorker",
            "crawl_delay_s": 5.0,
            "document_type": "publication",
            "category": "publication",
        },
    },
    {
        "source": "occ_speeches",
        "org": "Office of the Comptroller of the Currency",
        "feed_url": "https://occ.gov/rss/occ-speeches.xml",
        "feed_type": "rss",
        "content_type": "press",
        "poll_interval_minutes": 60,
        "parser_config": {
            "phase": PHASE_TAG,
            "worker": "app.workers.occ_feeds.OccFeedsWorker",
            "crawl_delay_s": 5.0,
            "document_type": "speech",
        },
    },
    {
        "source": "occ_congressional_testimony",
        "org": "Office of the Comptroller of the Currency",
        "feed_url": "https://occ.gov/rss/occ-congressional-testimony.xml",
        "feed_type": "rss",
        "content_type": "press",
        "poll_interval_minutes": 60,
        "parser_config": {
            "phase": PHASE_TAG,
            "worker": "app.workers.occ_feeds.OccFeedsWorker",
            "crawl_delay_s": 5.0,
            "document_type": "testimony",
        },
    },
    {
        "source": "doj_press",
        "org": "Department of Justice",
        "feed_url": "https://www.justice.gov/news/rss",
        "feed_type": "rss",
        "content_type": "press",
        "poll_interval_minutes": 30,
        "parser_config": {
            "phase": PHASE_TAG,
            "worker": "app.workers.doj_press.DojPressWorker",
            "crawl_delay_s": 10.0,
            "drop_url_substrings": ["/event/", "/blog/"],
        },
    },
    {
        "source": "doj_jm",
        "org": "Department of Justice",
        # The "feed_url" for the JM is a logical anchor — actual fetch is per-
        # title. Concrete URLs live in parser_config.titles so the worker can
        # be reconfigured without code changes.
        "feed_url": "https://www.justice.gov/jm/justice-manual",
        "feed_type": "html",
        "content_type": "guidance",
        "poll_interval_minutes": 1440,  # daily; JM revisions are rare
        "parser_config": {
            "phase": PHASE_TAG,
            "worker": "app.workers.doj_jm_titles.DojJmTitlesWorker",
            "crawl_delay_s": 10.0,
            "dedup_strategy": "content_hash",
            "titles": [
                ["jm-title-1-organization-and-functions",
                 "JM Title 1 — Organization and Functions"],
                ["title-2-appeals", "JM Title 2 — Appeals"],
                ["title-3-eousa", "JM Title 3 — EOUSA"],
                ["title-4-civil", "JM Title 4 — Civil"],
                ["title-5-enrd",
                 "JM Title 5 — Environment and Natural Resources"],
                ["title-6-tax", "JM Title 6 — Tax"],
                ["title-7-antitrust", "JM Title 7 — Antitrust"],
                ["title-8-civil-rights", "JM Title 8 — Civil Rights"],
                ["title-9-criminal", "JM Title 9 — Criminal"],
                ["justice-manual", "Justice Manual (root index)"],
            ],
        },
    },
    {
        "source": "irs_irb",
        "org": "Internal Revenue Service",
        "feed_url": "https://www.irs.gov/irb",
        "feed_type": "html",
        "content_type": "guidance",
        "poll_interval_minutes": 360,  # every 6h; IRB issues are weekly
        "parser_config": {
            "phase": PHASE_TAG,
            "worker": "app.workers.irs_irb.IrsIrbWorker",
            "crawl_delay_s": 5.0,
            "min_year": 2024,
            "stages": ["index", "drilldown"],
        },
    },
    {
        "source": "cms_guidance",
        "org": "Centers for Medicare and Medicaid Services",
        # Same logical-anchor pattern as DOJ JM: the worker actually hits
        # two URLs which are encoded in parser_config.urls.
        "feed_url": (
            "https://www.cms.gov/medicare/health-safety-standards/"
            "quality-safety-oversight-general-information/policy-memos/"
            "policy-memos-states-cms-locations"
        ),
        "feed_type": "html",
        "content_type": "guidance",
        "poll_interval_minutes": 60,
        "parser_config": {
            "phase": PHASE_TAG,
            "worker": "app.workers.cms_guidance.CmsGuidanceWorker",
            "crawl_delay_s": 2.0,
            "qso_url": (
                "https://www.cms.gov/medicare/health-safety-standards/"
                "quality-safety-oversight-general-information/policy-memos/"
                "policy-memos-states-cms-locations"
            ),
            "transmittal_url_template": (
                "https://www.cms.gov/medicare/regulations-guidance/"
                "transmittals/{year}-transmittals"
            ),
            "transmittal_year_rollover": True,
        },
    },
    {
        "source": "fda_guidance",
        "org": "Food and Drug Administration",
        "feed_url": (
            "https://www.fda.gov/regulatory-information/"
            "search-fda-guidance-documents"
        ),
        # Drupal Views AJAX → requires headless rendering.
        "feed_type": "html_rendered",
        "content_type": "guidance",
        "poll_interval_minutes": 360,  # every 6h, well within crawl-delay
        "parser_config": {
            "phase": PHASE_TAG,
            "worker": "app.workers.fda_guidance.FdaGuidanceWorker",
            "crawl_delay_s": 30.0,        # FDA robots.txt
            "render": True,
            "render_wait_until": "domcontentloaded",
            "render_timeout_ms": 45000,
            "wait_for_selector": "table tbody tr",
            "max_pages": 3,               # ~30 most recent docs / poll
            "pdf_fetch_limit": 5,
        },
    },
)


# ---------------------------------------------------------------------------
# Migration body
# ---------------------------------------------------------------------------


def upgrade() -> None:
    bind = op.get_bind()

    # 1) Upsert organizations (idempotent on canonical name).
    # If the org already exists but is missing abbreviation/website (carried
    # over from the initial seed which only knew names), backfill those
    # NULL fields without overwriting any non-NULL values that may have
    # been edited downstream.
    for name, abbrev, website, branch, org_type in PHASE_B_ORGS:
        existing_id = bind.execute(
            sa.text("SELECT id FROM organizations WHERE name = :n LIMIT 1"),
            {"n": name},
        ).scalar()
        if existing_id is not None:
            bind.execute(
                sa.text(
                    """
                    UPDATE organizations
                       SET abbreviation = COALESCE(abbreviation, :a),
                           website_url  = COALESCE(website_url,  :w),
                           branch       = COALESCE(branch,       :b)
                     WHERE id = :id
                    """
                ),
                {"id": existing_id, "a": abbrev, "w": website, "b": branch},
            )
            continue
        bind.execute(
            sa.text(
                """
                INSERT INTO organizations
                  (name, abbreviation, website_url, branch, org_type, is_active)
                VALUES
                  (:n, :a, :w, :b, :t, true)
                """
            ),
            {"n": name, "a": abbrev, "w": website, "b": branch, "t": org_type},
        )

    # 2) Insert organization_feeds (idempotent on (organization_id, feed_url)).
    for feed in PHASE_B_FEEDS:
        org_id = bind.execute(
            sa.text("SELECT id FROM organizations WHERE name = :n LIMIT 1"),
            {"n": feed["org"]},
        ).scalar()
        if org_id is None:
            # Should be impossible because step 1 just inserted it, but guard
            # against partial failure recovery.
            raise RuntimeError(
                f"Phase B seed: org '{feed['org']}' missing after upsert"
            )
        already = bind.execute(
            sa.text(
                """
                SELECT 1 FROM organization_feeds
                WHERE organization_id = :oid AND feed_url = :url LIMIT 1
                """
            ),
            {"oid": org_id, "url": feed["feed_url"]},
        ).scalar()
        if already is not None:
            continue
        bind.execute(
            sa.text(
                """
                INSERT INTO organization_feeds
                  (organization_id, feed_url, feed_type, content_type,
                   poll_interval_minutes, parser_config, is_active)
                VALUES
                  (:oid, :url, :ft, :ct, :pi, CAST(:pc AS JSONB), true)
                """
            ),
            {
                "oid": org_id,
                "url": feed["feed_url"],
                "ft": feed["feed_type"],
                "ct": feed["content_type"],
                "pi": feed["poll_interval_minutes"],
                "pc": json.dumps(feed["parser_config"]),
            },
        )


def downgrade() -> None:
    """Remove only feeds tagged with this phase. Organizations are left alone
    because they may be referenced by other workers added in later phases."""
    bind = op.get_bind()
    bind.execute(
        sa.text(
            """
            DELETE FROM organization_feeds
            WHERE parser_config IS NOT NULL
              AND parser_config->>'phase' = :tag
            """
        ),
        {"tag": PHASE_TAG},
    )
