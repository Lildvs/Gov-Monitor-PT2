from __future__ import annotations

import re
from urllib.parse import urlparse


_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def strip_html(text: str, max_len: int = 500) -> str:
    """Remove HTML tags, collapse whitespace, and truncate."""
    clean = _TAG_RE.sub(" ", text)
    clean = _WS_RE.sub(" ", clean).strip()
    if len(clean) > max_len:
        return clean[:max_len]
    return clean


_VIEW_EO_RE = re.compile(r"^View Executive Order\s+(.+)$", re.IGNORECASE)
_DATE_ONLY_RE = re.compile(r"^\d{2}[/-]\d{1,2}[/-]\d{2,4}$")
_PDF_NUM_RE = re.compile(r"([^/]+)\.pdf$", re.IGNORECASE)


def normalize_eo_title(
    title: str,
    url: str,
) -> tuple[str, str | None]:
    """Clean up scraped EO titles and extract order numbers.

    Returns (cleaned_title, order_number).
    """
    m = _VIEW_EO_RE.match(title)
    if m:
        num = m.group(1).strip()
        return f"Executive Order {num}", num

    if _DATE_ONLY_RE.match(title):
        pm = _PDF_NUM_RE.search(url)
        if pm:
            num = pm.group(1)
            return f"Executive Order {num}", num

    return title, None


# ---------------------------------------------------------------------------
# Guidance document classifier
# ---------------------------------------------------------------------------

# Order matters: first match wins.  Patterns are matched against the lowercased
# concatenation of (URL path) + " " + (title).  The categories themselves are
# stable lowercase tokens; the frontend can render them however it likes.
_GUIDANCE_CATEGORY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("advisory",     re.compile(r"\b(advisor(y|ies)|alert|warning)\b|/advisor")),
    ("bulletin",     re.compile(r"\b(bulletin|circular|notice)\b|/bulletin")),
    ("guidance",     re.compile(r"\b(guidance|guide|guideline|faq|interpret(ation|ive)?)\b|/guidance|/guide")),
    ("memorandum",   re.compile(r"\b(memo(randum)?|directive)\b|/memo")),
    ("proclamation", re.compile(r"\bproclamation\b|/proclamation")),
    ("pardon",       re.compile(r"\bpardon\b|/pardon")),
    ("appointment",  re.compile(r"\b(appoint(s|ed|ment|ments)?|nominate(s|d)?|nomination)\b")),
    ("press",        re.compile(r"\b(press[- ]?release|statement)\b|/press|/news/")),
    ("policy",       re.compile(r"\b(polic(y|ies)|standard|framework)\b|/polic")),
    ("report",       re.compile(r"\breport\b|/report")),
)


def classify_guidance_category(title: str | None, url: str | None) -> str:
    """Heuristically classify a guidance document into a normalized category.

    Returns one of: advisory, bulletin, guidance, memorandum, proclamation,
    pardon, appointment, press, policy, report, other.

    Both inputs may be empty/None; in that case "other" is returned.
    """
    if not title and not url:
        return "other"

    haystack_parts: list[str] = []
    if url:
        try:
            path = urlparse(url).path
        except Exception:
            path = url
        haystack_parts.append(path)
    if title:
        haystack_parts.append(title)
    haystack = " ".join(haystack_parts).lower()

    for label, pattern in _GUIDANCE_CATEGORY_PATTERNS:
        if pattern.search(haystack):
            return label
    return "other"
