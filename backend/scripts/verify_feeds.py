"""Verify every candidate state gov RSS feed URL.
Reports HTTP status, content-type, and whether feedparser finds entries."""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import feedparser
import httpx

FEEDS: list[tuple[str, str, str]] = [
    # PART 1 — "Confirmed Valid" by other LLM (many failed in our bulk run)
    ("AL", "eo/press", "https://governor.alabama.gov/feed/"),
    ("AK", "eo/press", "https://gov.alaska.gov/feed/"),
    ("AZ", "eo/press", "https://azgovernor.gov/feed"),
    ("AR", "eo/press", "https://governor.arkansas.gov/feed/"),
    ("CA", "eo/press", "https://www.gov.ca.gov/feed/"),
    ("DE", "press",    "https://news.delaware.gov/feed/"),
    ("FL", "eo/press", "https://www.flgov.com/feed/"),
    ("GA", "eo/press", "https://gov.georgia.gov/feed"),
    ("HI", "eo/press", "https://governor.hawaii.gov/feed/"),
    ("ID", "eo/press", "https://gov.idaho.gov/feed/"),
    ("IA", "eo/press", "https://governor.iowa.gov/feed/"),
    ("KS", "eo/press", "https://governor.kansas.gov/feed/"),
    ("KY", "eo/press", "https://governor.ky.gov/feed"),
    ("LA", "eo/press", "https://gov.louisiana.gov/feed/"),
    ("MD", "eo/press", "https://governor.maryland.gov/feed/"),
    ("MO", "eo/press", "https://governor.mo.gov/feed/"),
    ("MT", "eo/press", "https://governor.mt.gov/feed/"),
    ("NE", "eo/press", "https://governor.nebraska.gov/feed/"),
    ("NV", "eo/press", "https://gov.nv.gov/feed/"),
    ("NH", "eo/press", "https://www.governor.nh.gov/feed/"),
    ("NC", "eo/press", "https://governor.nc.gov/feed/"),
    ("ND", "eo/press", "https://www.governor.nd.gov/feed/"),
    ("OH", "eo/press", "https://governor.ohio.gov/feed/"),
    ("OK", "eo/press", "https://www.governor.ok.gov/feed/"),
    ("PA", "eo/press", "https://www.governor.pa.gov/feed/"),
    ("RI", "eo/press", "https://governor.ri.gov/feed/"),
    ("SC", "eo/press", "https://governor.sc.gov/feed/"),
    ("SD", "eo/press", "https://governor.sd.gov/feed/"),
    ("UT", "eo/press", "https://governor.utah.gov/feed/"),
    ("VT", "eo/press", "https://governor.vermont.gov/feed/"),
    ("WA", "eo/press", "https://governor.wa.gov/feed/"),
    ("WV", "eo/press", "https://governor.wv.gov/feed/"),
    ("WY", "eo/press", "https://governor.wyo.gov/feed/"),

    # PART 2 — Corrected URLs
    ("MS", "eo/press", "https://governorreeves.ms.gov/feed/"),
    ("NY", "judicial", "https://www.nycourts.gov/ctapps/decisions/motions/RSS.xml"),

    # PART 3A — Maine
    ("ME", "eo/press", "https://www.maine.gov/tools/feeds/Governor+Press+Releases.rss"),

    # PART 3D — Needs live verification
    ("AL", "judicial",   "https://www.alabamaadministrativecode.state.al.us/rss.aspx"),
    ("AZ", "regulatory", "https://apps.azsos.gov/public_services/register/rss.cfm"),
    ("CA", "judicial",   "https://www.courts.ca.gov/cms/rss/feed1.xml"),
    ("CA", "regulatory", "https://www.oal.ca.gov/rss/"),
    ("CO", "eo/press",   "https://www.colorado.gov/governor/rss.xml"),
    ("FL", "judicial",   "https://www.floridasupremecourt.org/Opinions/RSS"),
    ("TX", "eo/press",   "https://gov.texas.gov/news/rss"),
    ("DC", "eo/press",   "https://mayor.dc.gov/newsroom/rss.xml"),

    # PART 3C — Illinois JSON
    ("IL", "eo/press",   "https://illinois.prezly.com/api/v1/stories?page=1&per_page=5"),

    # NM original (worked before)
    ("NM", "eo/press",   "https://www.governor.state.nm.us/feed/"),

    # WI
    ("WI", "eo/press",   "https://evers.wi.gov/feed/"),

    # WA judicial
    ("WA", "judicial",   "https://www.courts.wa.gov/rss/?fa=rss.rss&type=opinions"),
]


async def check(client: httpx.AsyncClient, state: str, cat: str, url: str) -> dict:
    result = {
        "state": state,
        "category": cat,
        "url": url,
        "status": None,
        "final_url": None,
        "content_type": None,
        "entries": 0,
        "first_title": None,
        "verdict": "UNKNOWN",
    }
    try:
        resp = await client.get(url)
        result["status"] = resp.status_code
        result["final_url"] = str(resp.url)
        result["content_type"] = resp.headers.get("content-type", "")[:80]

        if resp.status_code != 200:
            result["verdict"] = f"HTTP_{resp.status_code}"
            return result

        ct = result["content_type"].lower()
        body = resp.text[:500].lower()

        is_json = "application/json" in ct
        if is_json:
            import json
            try:
                data = json.loads(resp.text)
                if isinstance(data, dict) and "stories" in data:
                    stories = data["stories"]
                    result["entries"] = len(stories)
                    if stories:
                        result["first_title"] = stories[0].get("headline", "?")[:80]
                    result["verdict"] = "VALID_JSON_API" if stories else "EMPTY_JSON"
                else:
                    result["verdict"] = "JSON_UNKNOWN_SHAPE"
            except Exception:
                result["verdict"] = "JSON_PARSE_ERROR"
            return result

        is_feed = any(x in ct for x in ["xml", "rss", "atom"]) or any(
            x in body for x in ["<rss", "<feed", "<atom", "<?xml"]
        )
        if not is_feed and "text/html" in ct:
            result["verdict"] = "HTML_NOT_RSS"
            return result

        feed = feedparser.parse(resp.text)
        entries = feed.get("entries", [])
        result["entries"] = len(entries)
        if entries:
            result["first_title"] = entries[0].get("title", "?")[:80]
            result["verdict"] = "VALID_RSS"
        else:
            bozo = feed.get("bozo", False)
            result["verdict"] = "EMPTY_FEED" if not bozo else "PARSE_ERROR"

    except httpx.ConnectError:
        result["verdict"] = "CONNECT_ERROR"
    except httpx.ReadTimeout:
        result["verdict"] = "TIMEOUT"
    except Exception as e:
        result["verdict"] = f"ERROR:{type(e).__name__}"

    return result


async def main():
    async with httpx.AsyncClient(
        timeout=20.0,
        follow_redirects=True,
        headers={"User-Agent": "GovDashboard/1.0 FeedVerifier"},
    ) as client:
        results = []
        for state, cat, url in FEEDS:
            r = await check(client, state, cat, url)
            results.append(r)
            await asyncio.sleep(0.8)

    valid = [r for r in results if "VALID" in r["verdict"]]
    invalid = [r for r in results if "VALID" not in r["verdict"]]

    print("=" * 100)
    print(f"VALID FEEDS: {len(valid)} / {len(results)}")
    print("=" * 100)
    for r in valid:
        redir = f" -> {r['final_url']}" if r["final_url"] != r["url"] else ""
        print(f"  {r['state']:2s} {r['category']:12s} {r['verdict']:16s} entries={r['entries']:3d}  {r['url']}{redir}")
        if r["first_title"]:
            print(f"     ^ first entry: {r['first_title']}")

    print()
    print("=" * 100)
    print(f"INVALID/FAILED FEEDS: {len(invalid)} / {len(results)}")
    print("=" * 100)
    for r in invalid:
        redir = f" -> {r['final_url']}" if r["final_url"] and r["final_url"] != r["url"] else ""
        print(f"  {r['state']:2s} {r['category']:12s} {r['verdict']:20s} HTTP={r['status']}  {r['url']}{redir}")


if __name__ == "__main__":
    asyncio.run(main())
