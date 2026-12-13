"""Smoke-test the live data sources from YOUR machine (the sandbox this project was generated in could not
reach them). Prints what each tool returns so you can confirm query syntax before going live.

Usage:  python scripts/check_apis.py
"""
import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from geopilot.tools import (  # noqa: E402
    get_country_health_snapshot,
    get_country_profile,
    get_global_stats,
    rank_countries,
    get_who_outbreak_news,
    search_ddbj,
    search_pathogen_sequences,
    search_pubmed,
    sequence_submission_trend,
)


async def show(label: str, coro) -> None:
    res = await coro
    print(f"\n=== {label} ===")
    print(json.dumps(res, indent=2, ensure_ascii=False)[:1500])


async def main() -> None:
    # GeoQuery on Render's free tier can take 30-50 s on the first request (cold start)
    await show("GeoQuery: country India", get_country_profile("India"))
    await show("GeoQuery: health snapshot Ethiopia", get_country_health_snapshot("Ethiopia"))
    await show("GeoQuery: top 3 by COVID", rank_countries("covid", 3))
    await show("GeoQuery: global stats", get_global_stats())
    await show("WHO DON (latest 3)", get_who_outbreak_news(limit=3))
    await show("PubMed: cholera", search_pubmed("cholera", years=2, max_results=3))
    await show("GenBank: Vibrio cholerae, no country", search_pathogen_sequences("Vibrio cholerae", days=90, max_results=2))
    # Compare these two totals. If the country-filtered one is 0 or errors, set NCBI_GEO_FIELD (see README).
    await show("GenBank: Vibrio cholerae + India", search_pathogen_sequences("Vibrio cholerae", "India", days=365, max_results=2))
    await show("Trend: Vibrio cholerae", sequence_submission_trend("Vibrio cholerae", months=3))
    await show("DDBJ bioproject: cholera", search_ddbj("cholera", "bioproject", 3))


asyncio.run(main())
