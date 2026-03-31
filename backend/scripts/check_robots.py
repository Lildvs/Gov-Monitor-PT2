"""Check robots.txt for all governor sites to find rate limiting directives."""

import asyncio
import httpx

GOVERNOR_SITES: list[tuple[str, str]] = [
    ("AL", "https://governor.alabama.gov/robots.txt"),
    ("AK", "https://gov.alaska.gov/robots.txt"),
    ("AZ", "https://azgovernor.gov/robots.txt"),
    ("AR", "https://governor.arkansas.gov/robots.txt"),
    ("CA", "https://www.gov.ca.gov/robots.txt"),
    ("CO", "https://www.colorado.gov/robots.txt"),
    ("CT", "https://portal.ct.gov/robots.txt"),
    ("DE", "https://governor.delaware.gov/robots.txt"),
    ("FL", "https://www.flgov.com/robots.txt"),
    ("GA", "https://gov.georgia.gov/robots.txt"),
    ("HI", "https://governor.hawaii.gov/robots.txt"),
    ("ID", "https://gov.idaho.gov/robots.txt"),
    ("IL", "https://illinois.gov/robots.txt"),
    ("IN", "https://www.in.gov/robots.txt"),
    ("IA", "https://governor.iowa.gov/robots.txt"),
    ("KS", "https://www.governor.ks.gov/robots.txt"),
    ("KY", "https://governor.ky.gov/robots.txt"),
    ("LA", "https://gov.louisiana.gov/robots.txt"),
    ("ME", "https://www.maine.gov/robots.txt"),
    ("MD", "https://governor.maryland.gov/robots.txt"),
    ("MA", "https://www.mass.gov/robots.txt"),
    ("MI", "https://www.michigan.gov/robots.txt"),
    ("MN", "https://mn.gov/robots.txt"),
    ("MS", "https://governorreeves.ms.gov/robots.txt"),
    ("MO", "https://governor.mo.gov/robots.txt"),
    ("MT", "https://governor.mt.gov/robots.txt"),
    ("NE", "https://governor.nebraska.gov/robots.txt"),
    ("NV", "https://gov.nv.gov/robots.txt"),
    ("NH", "https://www.governor.nh.gov/robots.txt"),
    ("NJ", "https://www.nj.gov/robots.txt"),
    ("NM", "https://www.governor.state.nm.us/robots.txt"),
    ("NY", "https://www.governor.ny.gov/robots.txt"),
    ("NC", "https://governor.nc.gov/robots.txt"),
    ("ND", "https://www.governor.nd.gov/robots.txt"),
    ("OH", "https://governor.ohio.gov/robots.txt"),
    ("OK", "https://oklahoma.gov/robots.txt"),
    ("OR", "https://www.oregon.gov/robots.txt"),
    ("PA", "https://www.pa.gov/robots.txt"),
    ("RI", "https://governor.ri.gov/robots.txt"),
    ("SC", "https://governor.sc.gov/robots.txt"),
    ("SD", "https://governor.sd.gov/robots.txt"),
    ("TN", "https://www.tn.gov/robots.txt"),
    ("TX", "https://gov.texas.gov/robots.txt"),
    ("UT", "https://governor.utah.gov/robots.txt"),
    ("VT", "https://governor.vermont.gov/robots.txt"),
    ("VA", "https://www.governor.virginia.gov/robots.txt"),
    ("WA", "https://governor.wa.gov/robots.txt"),
    ("WV", "https://governor.wv.gov/robots.txt"),
    ("WI", "https://evers.wi.gov/robots.txt"),
    ("WY", "https://governor.wyo.gov/robots.txt"),
    ("DC", "https://mayor.dc.gov/robots.txt"),
]


async def check(client: httpx.AsyncClient, state: str, url: str) -> dict:
    result = {"state": state, "url": url, "status": None, "crawl_delay": None,
              "disallows": [], "has_sitemap": False, "notes": ""}
    try:
        resp = await client.get(url)
        result["status"] = resp.status_code
        if resp.status_code != 200:
            result["notes"] = f"HTTP {resp.status_code}"
            return result

        text = resp.text
        lines = text.strip().split("\n")

        for line in lines:
            low = line.strip().lower()
            if low.startswith("crawl-delay"):
                result["crawl_delay"] = line.strip()
            if low.startswith("sitemap"):
                result["has_sitemap"] = True
            if low.startswith("disallow") and "/news" in low:
                result["disallows"].append(line.strip())
            if low.startswith("disallow") and "/press" in low:
                result["disallows"].append(line.strip())
            if low.startswith("disallow") and "/governor" in low:
                result["disallows"].append(line.strip())

        if not result["crawl_delay"] and not result["disallows"]:
            result["notes"] = "permissive"
        elif result["crawl_delay"]:
            result["notes"] = f"HAS CRAWL-DELAY: {result['crawl_delay']}"

    except httpx.ConnectError:
        result["notes"] = "CONNECT_ERROR"
    except httpx.ReadTimeout:
        result["notes"] = "TIMEOUT"
    except Exception as e:
        result["notes"] = f"ERROR: {type(e).__name__}"

    return result


async def main():
    async with httpx.AsyncClient(
        timeout=15.0, follow_redirects=True,
        headers={"User-Agent": "GovDashboard/1.0"},
    ) as client:
        results = []
        for state, url in GOVERNOR_SITES:
            r = await check(client, state, url)
            results.append(r)
            await asyncio.sleep(0.5)

    with_delay = [r for r in results if r["crawl_delay"]]
    with_blocks = [r for r in results if r["disallows"]]
    errors = [r for r in results if r["status"] != 200]
    permissive = [r for r in results if r["notes"] == "permissive"]

    print("=" * 90)
    print(f"STATES WITH CRAWL-DELAY: {len(with_delay)}")
    print("=" * 90)
    for r in with_delay:
        print(f"  {r['state']:2s}  {r['crawl_delay']}  {r['url']}")

    print()
    print("=" * 90)
    print(f"STATES BLOCKING NEWS/PRESS/GOVERNOR PATHS: {len(with_blocks)}")
    print("=" * 90)
    for r in with_blocks:
        print(f"  {r['state']:2s}  {r['disallows']}  {r['url']}")

    print()
    print("=" * 90)
    print(f"PERMISSIVE (no restrictions on our paths): {len(permissive)}")
    print("=" * 90)
    for r in permissive:
        print(f"  {r['state']:2s}  sitemap={r['has_sitemap']}  {r['url']}")

    print()
    print("=" * 90)
    print(f"ERRORS (could not fetch robots.txt): {len(errors)}")
    print("=" * 90)
    for r in errors:
        print(f"  {r['state']:2s}  {r['notes']}  {r['url']}")


if __name__ == "__main__":
    asyncio.run(main())
