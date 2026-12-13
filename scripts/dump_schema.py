"""Print the GeoQuery GraphQL schema (queries and types) so you can adapt geopilot/tools/geoquery.py.

Usage:  python scripts/dump_schema.py            # uses GEOQUERY_URL from .env
        python scripts/dump_schema.py <url>
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from geopilot.config import get_settings  # noqa: E402
from geopilot.http import request_json  # noqa: E402

INTROSPECTION = """
query {
  __schema {
    queryType { fields { name args { name type { name kind ofType { name kind } } } type { name kind ofType { name kind } } } }
    types { name kind fields { name type { name kind ofType { name kind } } } }
  }
}
"""


def tname(t: dict | None) -> str:
    if not t:
        return "?"
    return t.get("name") or f"{t.get('kind')}<{tname(t.get('ofType'))}>"


async def main() -> None:
    url = sys.argv[1] if len(sys.argv) > 1 else get_settings().geoquery_url
    if not url:
        sys.exit("Set GEOQUERY_URL or pass the URL as an argument.")
    body = await request_json("POST", url, json={"query": INTROSPECTION})
    schema = body["data"]["__schema"]
    print("== Query fields ==")
    for f in schema["queryType"]["fields"]:
        args = ", ".join(f"{a['name']}: {tname(a['type'])}" for a in f["args"])
        print(f"  {f['name']}({args}) -> {tname(f['type'])}")
    print("\n== Object types ==")
    for t in schema["types"]:
        if t["kind"] == "OBJECT" and not t["name"].startswith("__") and t["name"] != "Query":
            print(f"  {t['name']}: " + ", ".join(f"{f['name']}:{tname(f['type'])}" for f in t["fields"] or []))


asyncio.run(main())
