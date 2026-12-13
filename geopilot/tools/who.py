"""WHO Disease Outbreak News (DON) tool. This is the official outbreak-status source: always consult it
before describing a 'current outbreak'.

The request mirrors the one GeoQuery's Go fetcher already uses in production
(sf_culture=en, $top=100, $orderby=PublicationDateAndTime desc)."""
import re

from ..http import request_json
from ._util import ok, strip_html, tool

DON_API = "https://www.who.int/api/news/diseaseoutbreaknews"
DON_SITE = "https://www.who.int/emergencies/disease-outbreak-news/item"


def _matches(item: dict, needle: str) -> bool:
    """Whole-word, case-insensitive match, so 'Niger' does not match 'Nigeria' or 'India' 'Indiana'."""
    needle = (needle or "").strip()
    if not needle:
        return True
    hay = f"{item.get('Title', '')} {item.get('OverrideTitle', '')} {item.get('Summary', '')}"
    return re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", hay, flags=re.IGNORECASE) is not None


@tool(ttl=1800)
async def get_who_outbreak_news(country: str = "", disease: str = "", limit: int = 5) -> dict:
    """Get recent WHO Disease Outbreak News items (official outbreak reports), newest first.

    Args:
        country: Optional country name to filter by, e.g. "Ethiopia". Matched as a whole word in title or summary.
        disease: Optional disease or pathogen to filter by, e.g. "cholera".
        limit: Number of items to return (1-10).

    Returns:
        A dict with items (title, published, summary, url). An empty list means WHO has no matching
        report among its latest 100; it does not prove that no outbreak exists.
    """
    limit = max(1, min(int(limit), 10))
    data = await request_json(
        "GET", DON_API, params={"sf_culture": "en", "$top": 100, "$orderby": "PublicationDateAndTime desc"}
    )
    rows = data.get("value", []) if isinstance(data, dict) else []
    items = []
    for r in rows:
        if _matches(r, country) and _matches(r, disease):
            url_name = r.get("UrlName") or ""
            items.append(
                {
                    "title": r.get("OverrideTitle") or r.get("Title", ""),
                    "published": (r.get("PublicationDateAndTime") or r.get("PublicationDate") or "")[:10],
                    "summary": strip_html(r.get("Summary", ""), 350),
                    "url": f"{DON_SITE}/{url_name}" if url_name else "https://www.who.int/emergencies/disease-outbreak-news",
                }
            )
        if len(items) >= limit:
            break
    return ok(
        source="WHO Disease Outbreak News",
        filters={"country": country, "disease": disease},
        scanned_latest=len(rows),
        items=items,
    )
