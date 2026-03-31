"""Verify every URL from state_executive_urls.xlsx against live HTTP."""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import feedparser
import httpx

URLS: list[tuple[str, str, str, str, str]] = [
    # (State, Abbr, Category, URL, Claimed_Format)

    # --- Sheet claims these are working RSS ---
    ("Alabama", "AL", "press", "https://governor.alabama.gov/newsroom/", "RSS"),
    ("Alaska", "AK", "press", "https://gov.alaska.gov/newsroom/", "RSS"),
    ("California", "CA", "press", "https://www.gov.ca.gov/newsroom/", "RSS"),
    ("Delaware", "DE", "press", "https://governor.delaware.gov/news/", "RSS"),
    ("Hawaii", "HI", "press", "https://governor.hawaii.gov/news/", "RSS"),
    ("New Mexico", "NM", "press", "https://www.governor.state.nm.us/press-releases/", "RSS"),
    ("Texas", "TX", "press", "https://gov.texas.gov/news/", "RSS"),
    ("Utah", "UT", "press", "https://governor.utah.gov/news/", "RSS"),
    ("Kentucky", "KY", "press-rss", "https://newsroom.ky.gov/GovernorBeshear/_layouts/15/Fwk.Webparts.Agency.Ui/newslistfeed.aspx", "RSS"),

    # --- Virginia courts + regulatory RSS ---
    ("Virginia", "VA", "judicial", "https://www.vacourts.gov/static/rss/rss_scv_opinions.xml", "RSS"),
    ("Virginia", "VA", "judicial", "https://www.vacourts.gov/static/rss/rss_cav_p_opinions.xml", "RSS"),
    ("Virginia", "VA", "judicial", "https://www.vacourts.gov/static/rss/rss_cav_u_opinions.xml", "RSS"),
    ("New Jersey", "NJ", "judicial", "https://archive.njcourts.gov/rss_feed.html", "RSS"),
    ("Virginia", "VA", "regulatory", "https://register.dls.virginia.gov/", "RSS"),

    # --- HTML press pages ---
    ("Arizona", "AZ", "press", "https://azgovernor.gov/news-releases", "HTML"),
    ("Arkansas", "AR", "press", "https://governor.arkansas.gov/latest-news/press-releases/", "HTML"),
    ("Colorado", "CO", "press", "https://governorsoffice.colorado.gov/governor/news", "HTML"),
    ("Connecticut", "CT", "press", "https://portal.ct.gov/governor/news/press-releases", "HTML"),
    ("Florida", "FL", "press", "https://www.flgov.com/eog/news/press", "HTML"),
    ("Florida", "FL", "eo", "https://www.flgov.com/eog/news", "HTML"),
    ("Georgia", "GA", "press", "https://gov.georgia.gov/press-releases", "HTML"),
    ("Idaho", "ID", "press", "https://gov.idaho.gov/pressrelease/", "HTML"),
    ("Illinois", "IL", "press", "https://gov-pritzker-newsroom.prezly.com/category/press-releases", "HTML"),
    ("Indiana", "IN", "press", "https://www.in.gov/gov/newsroom/news-releases/", "HTML"),
    ("Iowa", "IA", "press", "https://governor.iowa.gov/newsroom", "HTML"),
    ("Kansas", "KS", "press", "https://www.governor.ks.gov/newsroom/press-releases", "HTML"),
    ("Kentucky", "KY", "press", "https://governor.ky.gov/news/", "HTML"),
    ("Louisiana", "LA", "press", "https://gov.louisiana.gov/index.cfm/newsroom/category/9", "HTML"),
    ("Maine", "ME", "press", "https://www.maine.gov/governor/mills/newsroom", "HTML"),
    ("Maryland", "MD", "press", "https://governor.maryland.gov/news/press/Pages/default.aspx", "HTML"),
    ("Massachusetts", "MA", "press", "https://www.mass.gov/orgs/governor-maura-healey-and-lt-governor-kim-driscoll/news", "HTML"),
    ("Michigan", "MI", "press", "https://www.michigan.gov/whitmer/news/press-releases", "HTML"),
    ("Minnesota", "MN", "press", "https://mn.gov/governor/newsroom/press-releases/", "HTML"),
    ("Mississippi", "MS", "press", "https://governorreeves.ms.gov/newsroom/", "HTML"),
    ("Missouri", "MO", "press", "https://governor.mo.gov/media/press-releases", "HTML"),
    ("Montana", "MT", "press", "https://news.mt.gov/Governors-Office/", "HTML"),
    ("Montana", "MT", "press2", "https://governor.mt.gov/Newsroom/NewsReleases", "HTML"),
    ("Nebraska", "NE", "press", "https://governor.nebraska.gov/press-releases", "HTML"),
    ("Nevada", "NV", "press", "https://gov.nv.gov/Newsroom/PRs/news-releases/", "HTML"),
    ("New Hampshire", "NH", "press", "https://www.governor.nh.gov/news/press-releases", "HTML"),
    ("New Jersey", "NJ", "press", "https://www.nj.gov/governor/news/news/562023/approved/news_archive.shtml", "HTML"),
    ("New York", "NY", "press", "https://www.governor.ny.gov/news", "HTML"),
    ("North Carolina", "NC", "press", "https://governor.nc.gov/news/press-releases", "HTML"),
    ("North Dakota", "ND", "press", "https://www.governor.nd.gov/news", "HTML"),
    ("Ohio", "OH", "press", "https://governor.ohio.gov/MediaRoom/PressReleases/", "HTML"),
    ("Oklahoma", "OK", "press", "https://oklahoma.gov/governor/newsroom/newsroom.html", "HTML"),
    ("Oregon", "OR", "press", "https://www.oregon.gov/gov/news/pages/default.aspx", "HTML"),
    ("Oregon", "OR", "press2", "https://apps.oregon.gov/oregon-newsroom/OR/GOV/Posts/", "HTML"),
    ("Pennsylvania", "PA", "press", "https://www.pa.gov/en/governor/newsroom/2024-press-releases.html", "HTML"),
    ("Rhode Island", "RI", "press", "https://governor.ri.gov/press-releases", "HTML"),
    ("South Carolina", "SC", "press", "https://governor.sc.gov/news", "HTML"),
    ("South Dakota", "SD", "press", "https://governor.sd.gov/news/press-releases.aspx", "HTML"),
    ("Tennessee", "TN", "press", "https://www.tn.gov/governor/news.html", "HTML"),
    ("Vermont", "VT", "press", "https://governor.vermont.gov/press_releases", "HTML"),
    ("Virginia", "VA", "press", "https://www.governor.virginia.gov/newsroom/news-releases/", "HTML"),
    ("Washington", "WA", "press", "https://governor.wa.gov/news/news-releases", "HTML"),
    ("West Virginia", "WV", "press", "https://governor.wv.gov/news", "HTML"),
    ("Wisconsin", "WI", "press", "https://evers.wi.gov/Pages/Newsroom/Press-Releases.aspx", "HTML"),
    ("Wyoming", "WY", "press", "https://governor.wyo.gov/news-releases", "HTML"),
    ("District of Columbia", "DC", "press", "https://mayor.dc.gov/newsroom", "HTML"),
    ("District of Columbia", "DC", "press2", "https://dc.gov/newsroom", "HTML"),

    # --- Other ---
    ("Florida", "FL", "regulatory", "https://flrules.org", "HTML"),
    ("Colorado", "CO", "regulatory", "https://rulemaking.colorado.gov/", "HTML"),
]


async def check(client: httpx.AsyncClient, state: str, abbr: str, cat: str, url: str, claimed: str) -> dict:
    result = {
        "state": state, "abbr": abbr, "cat": cat, "url": url,
        "claimed": claimed, "status": None, "final_url": None,
        "content_type": "", "is_rss": False, "rss_entries": 0,
        "first_title": "", "verdict": "UNKNOWN",
    }
    try:
        resp = await client.get(url)
        result["status"] = resp.status_code
        result["final_url"] = str(resp.url)
        result["content_type"] = resp.headers.get("content-type", "")[:80]

        if resp.status_code >= 400:
            result["verdict"] = f"HTTP_{resp.status_code}"
            return result

        if resp.status_code >= 300:
            result["verdict"] = f"REDIRECT_{resp.status_code}"
            return result

        ct = result["content_type"].lower()
        body_start = resp.text[:1000].lower()

        is_xml_like = any(x in ct for x in ["xml", "rss", "atom"]) or any(
            x in body_start for x in ["<rss", "<feed", "<atom", "<?xml"]
        )

        if is_xml_like:
            feed = feedparser.parse(resp.text)
            entries = feed.get("entries", [])
            result["rss_entries"] = len(entries)
            result["is_rss"] = True
            if entries:
                result["first_title"] = entries[0].get("title", "?")[:80]
                result["verdict"] = "VALID_RSS"
            else:
                result["verdict"] = "EMPTY_RSS"
            return result

        if "text/html" in ct:
            content_len = len(resp.text)
            has_articles = any(kw in body_start for kw in [
                "press", "news", "release", "article", "newsroom",
                "announcement", "statement",
            ])
            result["verdict"] = f"VALID_HTML({content_len}b)" if has_articles else f"HTML_NO_NEWS_KW({content_len}b)"
            return result

        result["verdict"] = f"OTHER_CT:{ct[:30]}"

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
        headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"},
    ) as client:
        results = []
        for state, abbr, cat, url, claimed in URLS:
            r = await check(client, state, abbr, cat, url, claimed)
            results.append(r)
            await asyncio.sleep(0.6)

    rss_valid = [r for r in results if r["verdict"] == "VALID_RSS"]
    html_valid = [r for r in results if r["verdict"].startswith("VALID_HTML")]
    failed = [r for r in results if r["verdict"] not in ("VALID_RSS",) and not r["verdict"].startswith("VALID_HTML")]

    print("=" * 110)
    print(f"VALID RSS FEEDS: {len(rss_valid)}")
    print("=" * 110)
    for r in rss_valid:
        redir = f"  -> {r['final_url']}" if r["final_url"] != r["url"] else ""
        print(f"  {r['abbr']:2s} {r['cat']:12s} entries={r['rss_entries']:3d}  {r['url']}{redir}")
        if r["first_title"]:
            print(f"     ^ {r['first_title']}")

    print()
    print("=" * 110)
    print(f"VALID HTML PAGES: {len(html_valid)}")
    print("=" * 110)
    for r in html_valid:
        redir = f"  -> {r['final_url']}" if r["final_url"] != r["url"] else ""
        print(f"  {r['abbr']:2s} {r['cat']:12s} {r['verdict']:30s}  {r['url']}{redir}")

    print()
    print("=" * 110)
    print(f"FAILED / PROBLEMATIC: {len(failed)}")
    print("=" * 110)
    for r in failed:
        redir = f"  -> {r['final_url']}" if r["final_url"] and r["final_url"] != r["url"] else ""
        print(f"  {r['abbr']:2s} {r['cat']:12s} {r['verdict']:30s} HTTP={r['status']}  claimed={r['claimed']}  {r['url']}{redir}")


if __name__ == "__main__":
    asyncio.run(main())
