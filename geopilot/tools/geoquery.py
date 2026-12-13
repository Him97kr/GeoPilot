"""GeoQuery GraphQL tools, written against the real schema (graph-gophers/graphql-go resolvers):

  country(name, code) · countries(region, minPop, maxPop, limit) · searchCountries(query)
  globalStats · topByPopulation(limit) · topByCovid(limit) · countriesWithOutbreaks
  Country { name code capital region population density area flag languages currencies covid{...} outbreaks{...} }

Data behind it: REST Countries mirror (population/area/region), disease.sh (cumulative COVID-19 totals) and
WHO Disease Outbreak News (title/date/summary only). Resolver args are optional in the schema, so variables
are declared as nullable `String` / `Int`. If you ever make an arg non-null (`String!`), change it here too.
"""
from ..config import get_settings
from ..http import request_json
from ._util import err, ok, tool, trim

PROFILE_FIELDS = "name code capital region population density area languages currencies"
COVID_FIELDS = "cases todayCases deaths todayDeaths recovered active critical casesPerMillion deathsPerMillion tests updatedAt"
OUTBREAK_FIELDS = "title date urlName summary"
INT32_MAX = 2_147_483_647
GEOQUERY_TIMEOUT = 45.0  # Render free tier cold start


async def graphql(query: str, variables: dict | None = None) -> dict:
    url = get_settings().geoquery_url
    if not url:
        raise ValueError("GEOQUERY_URL is not configured")
    body = await request_json(
        "POST", url, json={"query": query, "variables": variables or {}}, retries=1, timeout=GEOQUERY_TIMEOUT
    )
    if body.get("errors"):
        raise ValueError(f"GeoQuery error: {body['errors'][0].get('message', 'unknown GraphQL error')}")
    return body.get("data") or {}


def _limit(value: int, default: int = 10, cap: int = 25) -> int:
    try:
        return max(1, min(int(value), cap))
    except (TypeError, ValueError):
        return default


def _clean_name(name: str) -> str:
    return (name or "").strip()[:80]


@tool(ttl=6 * 3600)
async def get_country_profile(country: str) -> dict:
    """Get core facts about one country from GeoQuery: capital, region, population, density, area, languages, currencies.

    Args:
        country: Country name in English, e.g. "Kenya" (partial names are matched, e.g. "korea").

    Returns:
        A dict with the country profile, or an error if no country matches.
    """
    name = _clean_name(country)
    if not name:
        return err("country must not be empty")
    try:
        data = await graphql(f"query($n: String) {{ country(name: $n) {{ {PROFILE_FIELDS} }} }}", {"n": name})
    except ValueError as e:
        return err(str(e))
    profile = data.get("country")
    if not profile:
        return err(f"No GeoQuery data found for '{name}'.")
    return ok(source="GeoQuery (REST Countries data)", profile=trim(profile, max_list=6))


@tool(ttl=6 * 3600)
async def compare_countries(countries: list[str]) -> dict:
    """Compare 2-4 countries side by side: profile facts plus COVID-19 cases and deaths per million.

    Args:
        countries: List of 2 to 4 country names, e.g. ["Japan", "Thailand"].

    Returns:
        A dict with one entry per found country, and a list of names that were not found.
    """
    names = [_clean_name(c) for c in (countries or []) if _clean_name(c)][:4]
    if len(names) < 2:
        return err("Provide at least two country names.")
    decl = ", ".join(f"$n{i}: String" for i in range(len(names)))
    body = " ".join(
        f"c{i}: country(name: $n{i}) {{ {PROFILE_FIELDS} covid {{ casesPerMillion deathsPerMillion updatedAt }} }}"
        for i in range(len(names))
    )
    try:
        data = await graphql(f"query({decl}) {{ {body} }}", {f"n{i}": n for i, n in enumerate(names)})
    except ValueError as e:
        return err(str(e))
    found, missing = [], []
    for i, n in enumerate(names):
        entry = data.get(f"c{i}")
        if entry:
            found.append(trim(entry, max_list=4))
        else:
            missing.append(n)
    return ok(source="GeoQuery", countries=found, not_found=missing)


@tool(ttl=3600)
async def get_country_health_snapshot(country: str) -> dict:
    """Get a country's COVID-19 totals and its recent WHO outbreak reports from GeoQuery.

    COVID figures are cumulative totals from disease.sh (not current activity); check `updatedAt`.
    Outbreak items are matched by country name in WHO report titles/summaries and may include loose matches,
    so confirm against the full WHO tool before calling something an outbreak in that country.

    Args:
        country: Country name in English, e.g. "Ethiopia".

    Returns:
        A dict with `covid` (cases, deaths, per-million rates, updatedAt) and up to 5 `outbreaks` (title, date, urlName, summary).
    """
    name = _clean_name(country)
    if not name:
        return err("country must not be empty")
    q = f"query($n: String) {{ country(name: $n) {{ name code covid {{ {COVID_FIELDS} }} outbreaks {{ {OUTBREAK_FIELDS} }} }} }}"
    try:
        data = await graphql(q, {"n": name})
    except ValueError as e:
        return err(str(e))
    c = data.get("country")
    if not c:
        return err(f"No GeoQuery data found for '{name}'.")
    return ok(
        source="GeoQuery (disease.sh COVID-19 totals; WHO Disease Outbreak News)",
        country=c.get("name", name),
        covid=c.get("covid"),
        outbreaks=trim(c.get("outbreaks") or [], max_list=5, max_str=250),
    )


@tool(ttl=6 * 3600)
async def list_countries(region: str = "", min_population: int = 0, max_population: int = 0, limit: int = 10) -> dict:
    """List countries filtered by region and/or population range. The list is NOT ranked; use rank_countries for top-N.

    Args:
        region: Optional region name as GeoQuery stores it, e.g. "Asia", "Europe", "Africa", "Americas", "Oceania".
        min_population: Optional minimum population (0 = no minimum).
        max_population: Optional maximum population (0 = no maximum).
        limit: Max countries to return (1-25).

    Returns:
        A dict with countries (name, code, capital, region, population, density).
    """
    variables = {
        "r": region.strip() or None,
        "lo": min(int(min_population), INT32_MAX) if min_population and int(min_population) > 0 else None,
        "hi": min(int(max_population), INT32_MAX) if max_population and int(max_population) > 0 else None,
        "n": _limit(limit),
    }
    q = "query($r: String, $lo: Int, $hi: Int, $n: Int) { countries(region: $r, minPop: $lo, maxPop: $hi, limit: $n) { name code capital region population density } }"
    try:
        data = await graphql(q, variables)
    except ValueError as e:
        return err(str(e))
    return ok(source="GeoQuery", filters={k: v for k, v in variables.items() if v is not None and k != "n"}, countries=trim(data.get("countries") or [], max_list=25))


@tool(ttl=6 * 3600)
async def search_countries(query: str) -> dict:
    """Find countries whose name contains the text (useful to resolve a partial or ambiguous name).

    Args:
        query: Text to look for in country names, e.g. "guinea".

    Returns:
        A dict with up to 10 matches (name, code, region, population).
    """
    text = _clean_name(query)
    if not text:
        return err("query must not be empty")
    try:
        data = await graphql("query($q: String!) { searchCountries(query: $q) { name code region population } }", {"q": text})
    except ValueError as e:
        return err(str(e))
    rows = data.get("searchCountries") or []
    return ok(source="GeoQuery", total_matches=len(rows), countries=trim(rows, max_list=10))


@tool(ttl=3600)
async def rank_countries(by: str = "population", limit: int = 10) -> dict:
    """Rank countries: by population, by cumulative COVID-19 cases, or list countries with recent WHO outbreak reports.

    For "outbreaks" the list is APPROXIMATE: GeoQuery credits each WHO report to a single country taken from its
    title, so countries named in multi-country reports are often missing, and some matches may be wrong. Say this
    when you use it, never present it as a complete list, and for one country's official status use the WHO outbreak tool.

    Args:
        by: One of "population", "covid", "outbreaks".
        limit: Number of countries (1-25). Ignored for "outbreaks".

    Returns:
        A dict with a ranked list of countries and the relevant figures.
    """
    by = (by or "").lower().strip()
    n = _limit(limit)
    if by == "population":
        q, key = "query($n: Int) { topByPopulation(limit: $n) { name code region population density } }", "topByPopulation"
    elif by == "covid":
        q, key = (
            "query($n: Int) { topByCovid(limit: $n) { name code covid { cases deaths casesPerMillion deathsPerMillion updatedAt } } }",
            "topByCovid",
        )
    elif by == "outbreaks":
        q, key = "query { countriesWithOutbreaks { name code region } }", "countriesWithOutbreaks"
    else:
        return err('by must be one of: "population", "covid", "outbreaks"')
    try:
        data = await graphql(q, {"n": n} if "$n" in q else {})
    except ValueError as e:
        return err(str(e))
    return ok(source="GeoQuery", ranked_by=by, countries=trim(data.get(key) or [], max_list=n if by != "outbreaks" else 15))


@tool(ttl=3600)
async def get_global_stats() -> dict:
    """Get world totals from GeoQuery: number of countries, total population, cumulative COVID-19 cases/deaths/active,
    and the most/least populated, densest and most COVID-affected countries.

    Returns:
        A dict with the global statistics. totalPopulation is a string of digits.
    """
    q = (
        "query { globalStats { totalCountries totalPopulation totalCovidCases totalCovidDeaths totalActive "
        "mostPopulated { name population } leastPopulated { name population } "
        "highestDensity { name density } mostCovidCases { name } } }"
    )
    try:
        data = await graphql(q)
    except ValueError as e:
        return err(str(e))
    return ok(source="GeoQuery", stats=data.get("globalStats") or {})
