import json

import httpx

from geopilot.tools import (
    compare_countries,
    get_country_profile,
    get_country_health_snapshot,
    get_ddbj_entry,
    get_global_stats,
    get_who_outbreak_news,
    list_countries,
    rank_countries,
    search_countries,
    search_ddbj,
    search_pathogen_sequences,
    search_pubmed,
    sequence_submission_trend,
)


def J(data, status=200):
    return httpx.Response(status, json=data)


PUBMED_XML = """<?xml version="1.0"?>
<PubmedArticleSet>
  <PubmedArticle><MedlineCitation><PMID>111</PMID><Article><Abstract>
    <AbstractText Label="BACKGROUND">Marburg <i>virus</i> spread.</AbstractText>
    <AbstractText Label="RESULTS">Cases clustered in two districts.</AbstractText>
  </Abstract></Article></MedlineCitation></PubmedArticle>
  <PubmedArticle><MedlineCitation><PMID>222</PMID><Article></Article></MedlineCitation></PubmedArticle>
</PubmedArticleSet>"""


# ---------------- NCBI ----------------
async def test_search_pubmed(mock_http):
    def handler(req):
        if req.url.path.endswith("esearch.fcgi"):
            assert req.url.params["db"] == "pubmed"
            assert "Ethiopia" in req.url.params["term"]
            return J({"esearchresult": {"count": "42", "idlist": ["111", "222"]}})
        if req.url.path.endswith("efetch.fcgi"):
            return httpx.Response(200, text=PUBMED_XML)
        return J(
            {
                "result": {
                    "uids": ["111", "222"],
                    "111": {"title": "Marburg in Ethiopia", "source": "Lancet", "pubdate": "2025 Nov", "authors": [{"name": "Doe J"}]},
                    "222": {"title": "Second", "source": "BMJ", "pubdate": "2025 Oct", "authors": []},
                }
            }
        )

    mock_http(handler)
    res = await search_pubmed("Marburg virus", "Ethiopia", years=2, max_results=2)
    assert res["status"] == "ok" and res["total_matches"] == 42
    assert res["papers"][0]["pmid"] == "111"
    assert res["papers"][0]["url"].endswith("/111/")
    assert res["papers"][1]["first_author"] == ""
    # abstracts: joined sections with labels and inline tags flattened; missing abstract stays empty
    assert res["papers"][0]["abstract"] == "BACKGROUND: Marburg virus spread. RESULTS: Cases clustered in two districts."
    assert res["papers"][1]["abstract"] == ""


async def test_pubmed_survives_abstract_fetch_failure(mock_http):
    def handler(req):
        if req.url.path.endswith("esearch.fcgi"):
            return J({"esearchresult": {"count": "1", "idlist": ["111"]}})
        if req.url.path.endswith("efetch.fcgi"):
            return httpx.Response(200, text="<not-xml")  # malformed
        return J({"result": {"uids": ["111"], "111": {"title": "T", "source": "J", "pubdate": "2026", "authors": []}}})

    mock_http(handler)
    res = await search_pubmed("cholera")
    assert res["status"] == "ok" and res["papers"][0]["title"] == "T" and res["papers"][0]["abstract"] == ""


async def test_search_pathogen_sequences_parses_source_fields(mock_http):
    def handler(req):
        if req.url.path.endswith("esearch.fcgi"):
            assert req.url.params["db"] == "nuccore"
            assert '"Marburg marburgvirus"[Organism]' in req.url.params["term"]
            assert '"Ethiopia"[All Fields]' in req.url.params["term"]
            return J({"esearchresult": {"count": "7", "idlist": ["9"]}})
        return J(
            {
                "result": {
                    "uids": ["9"],
                    "9": {
                        "accessionversion": "PQ123456.1",
                        "title": "Marburg virus isolate X",
                        "createdate": "2025/11/02",
                        "slen": 19111,
                        "subtype": "country|collection_date",
                        "subname": "Ethiopia|2025-10-20",
                    },
                }
            }
        )

    mock_http(handler)
    res = await search_pathogen_sequences("Marburg marburgvirus", "Ethiopia", days=90)
    assert res["total_matches"] == 7
    rec = res["records"][0]
    assert rec["accession"] == "PQ123456.1" and rec["country"] == "Ethiopia" and rec["collection_date"] == "2025-10-20"


async def test_sequence_trend_one_call_per_month(mock_http):
    counts = iter(["1", "2", "3", "10"])
    seen = mock_http(lambda req: J({"esearchresult": {"count": next(counts), "idlist": []}}))
    res = await sequence_submission_trend("Vibrio cholerae", months=4)
    assert [m["new_records"] for m in res["monthly"]] == [1, 2, 3, 10]
    assert len(seen) == 4
    months = [m["month"] for m in res["monthly"]]
    assert months == sorted(months)


async def test_ncbi_key_and_email_are_sent(mock_http, monkeypatch):
    monkeypatch.setenv("NCBI_API_KEY", "KEY123")
    monkeypatch.setenv("NCBI_EMAIL", "me@example.com")
    from geopilot import config

    config.get_settings.cache_clear()
    seen = mock_http(lambda req: J({"esearchresult": {"count": "0", "idlist": []}}))
    await search_pubmed("cholera")
    assert seen[0].url.params["api_key"] == "KEY123" and seen[0].url.params["email"] == "me@example.com"


async def test_injection_chars_removed_from_terms(mock_http):
    seen = mock_http(lambda req: J({"esearchresult": {"count": "0", "idlist": []}}))
    await search_pubmed('cholera" OR "x[Author]', "")
    assert '"' not in seen[0].url.params["term"] and "[" not in seen[0].url.params["term"]


# ---------------- DDBJ ----------------
async def test_search_ddbj(mock_http):
    def handler(req):
        assert req.url.path.endswith("/entries/bioproject")
        assert req.url.params["keywords"] == "marburg ethiopia"
        return J(
            {
                "items": [
                    {
                        "identifier": "PRJDB1",
                        "title": "Marburg genomes",
                        "description": "<p>Genomic <b>surveillance</b></p>",
                        "organism": {"name": "Marburg marburgvirus"},
                        "datePublished": "2025-09-01T00:00:00Z",
                    }
                ],
                "pagination": {"total": 3},
            }
        )

    mock_http(handler)
    res = await search_ddbj("marburg ethiopia", "bioproject", 5)
    assert res["total_matches"] == 3
    item = res["items"][0]
    assert item["description"] == "Genomic surveillance" and item["organism"] == "Marburg marburgvirus"
    assert item["date_published"] == "2025-09-01"


async def test_ddbj_rejects_bad_entry_type_without_http(mock_http):
    seen = mock_http(lambda req: J({}))
    res = await search_ddbj("x", "../../etc/passwd")
    assert res["status"] == "error" and not seen


async def test_get_ddbj_entry(mock_http):
    mock_http(
        lambda req: J(
            {
                "identifier": "PRJDB1",
                "type": "bioproject",
                "title": "T",
                "description": "D",
                "organism": {"name": "O"},
                "status": "public",
                "datePublished": "2025-01-01T00:00:00Z",
                "dbXrefs": [{"identifier": "SAMD1", "type": "biosample"}] * 9,
            }
        )
    )
    res = await get_ddbj_entry("bioproject", "PRJDB1")
    assert res["status"] == "ok" and len(res["related"]) == 5 and res["organism"] == "O"


# ---------------- WHO ----------------
async def test_who_filters_by_country_and_disease(mock_http):
    rows = [
        {"Title": "Marburg virus disease - Ethiopia", "PublicationDateAndTime": "2025-11-14T00:00:00Z", "UrlName": "2025-DON999", "Summary": "<p>Cases rising</p>"},
        {"Title": "Cholera - Global situation", "PublicationDateAndTime": "2025-10-01T00:00:00Z", "UrlName": "2025-DON900", "Summary": ""},
        {"Title": "Avian influenza - Cambodia", "PublicationDateAndTime": "2025-09-01T00:00:00Z", "UrlName": "2025-DON800", "Summary": ""},
        {"Title": "Cholera - Nigeria", "PublicationDateAndTime": "2025-08-01T00:00:00Z", "UrlName": "2025-DON700", "Summary": ""},
    ]
    seen = mock_http(lambda req: J({"value": rows}))
    res = await get_who_outbreak_news(country="ethiopia")
    # same request shape the Go fetcher uses in production
    assert seen[0].url.params["sf_culture"] == "en" and seen[0].url.params["$orderby"] == "PublicationDateAndTime desc"
    # whole-word matching: "Niger" must not match "Nigeria"
    assert (await get_who_outbreak_news(country="Niger"))["items"] == []
    assert len((await get_who_outbreak_news(country="Nigeria"))["items"]) == 1
    assert [i["title"] for i in res["items"]] == ["Marburg virus disease - Ethiopia"]
    assert res["items"][0]["url"].endswith("/item/2025-DON999") and res["items"][0]["summary"] == "Cases rising"
    assert (await get_who_outbreak_news(disease="cholera"))["items"][0]["published"] == "2025-10-01"
    assert (await get_who_outbreak_news(country="Atlantis"))["items"] == []


# ---------------- GeoQuery ----------------
def gql(req):
    body = json.loads(req.content)
    return body["query"], body["variables"]


async def test_country_profile(mock_http):
    def handler(req):
        q, v = gql(req)
        assert "country(name: $n)" in q and "$n: String" in q  # nullable arg, matches resolver
        if v["n"] == "Atlantis":
            return J({"data": {"country": None}})
        return J({"data": {"country": {"name": v["n"], "population": 1000, "languages": list("abcdefghijkl")}}})

    mock_http(handler)
    prof = await get_country_profile("Kenya")
    assert prof["status"] == "ok" and prof["profile"]["name"] == "Kenya"
    assert len(prof["profile"]["languages"]) == 6  # trimmed
    assert (await get_country_profile("Atlantis"))["status"] == "error"
    assert (await get_country_profile("  "))["status"] == "error"


async def test_compare_countries_uses_one_aliased_query(mock_http):
    def handler(req):
        q, v = gql(req)
        assert "c0: country(name: $n0)" in q and "c2: country(name: $n2)" in q
        assert "covid { casesPerMillion" in q
        return J({"data": {"c0": {"name": "Kenya"}, "c1": {"name": "Japan"}, "c2": None}})

    seen = mock_http(handler)
    cmp = await compare_countries(["Kenya", "Japan", "Atlantis"])
    assert [c["name"] for c in cmp["countries"]] == ["Kenya", "Japan"] and cmp["not_found"] == ["Atlantis"]
    assert len(seen) == 1
    assert (await compare_countries(["Kenya"]))["status"] == "error"


async def test_health_snapshot(mock_http):
    def handler(req):
        q, v = gql(req)
        assert "covid {" in q and "outbreaks {" in q and "updatedAt" in q
        return J(
            {
                "data": {
                    "country": {
                        "name": "Ethiopia",
                        "covid": {"cases": 500000, "updatedAt": "2026-12-01T00:00:00Z"},
                        "outbreaks": [{"title": f"DON {i}", "date": "2026-11-01", "urlName": "x", "summary": "s"} for i in range(9)],
                    }
                }
            }
        )

    mock_http(handler)
    res = await get_country_health_snapshot("Ethiopia")
    assert res["covid"]["cases"] == 500000 and len(res["outbreaks"]) == 5


async def test_list_countries_sends_only_set_filters_as_ints(mock_http):
    def handler(req):
        q, v = gql(req)
        assert "countries(region: $r, minPop: $lo, maxPop: $hi, limit: $n)" in q
        assert v == {"r": "Asia", "lo": 1000, "hi": None, "n": 25}  # limit capped at 25, no max filter
        return J({"data": {"countries": [{"name": "A"}]}})

    mock_http(handler)
    res = await list_countries(region="Asia", min_population=1000, limit=999)
    assert res["countries"] == [{"name": "A"}] and res["filters"] == {"r": "Asia", "lo": 1000}


async def test_list_countries_caps_population_to_int32(mock_http):
    seen = []

    def handler(req):
        seen.append(gql(req)[1])
        return J({"data": {"countries": []}})

    mock_http(handler)
    await list_countries(min_population=10**12)
    assert seen[0]["lo"] == 2_147_483_647  # the schema's Int is 32-bit


async def test_search_countries(mock_http):
    def handler(req):
        q, v = gql(req)
        assert "searchCountries(query: $q)" in q and v == {"q": "guinea"}
        return J({"data": {"searchCountries": [{"name": f"G{i}"} for i in range(14)]}})

    mock_http(handler)
    res = await search_countries("guinea")
    assert res["total_matches"] == 14 and len(res["countries"]) == 10


async def test_rank_countries(mock_http):
    def handler(req):
        q, v = gql(req)
        if "topByCovid" in q:
            assert v == {"n": 3}
            return J({"data": {"topByCovid": [{"name": "USA", "covid": {"cases": 1}}]}})
        if "countriesWithOutbreaks" in q:
            assert v == {}
            return J({"data": {"countriesWithOutbreaks": [{"name": "Chad"}]}})
        return J({"data": {"topByPopulation": [{"name": "India"}]}})

    mock_http(handler)
    assert (await rank_countries("covid", 3))["countries"][0]["name"] == "USA"
    assert (await rank_countries("outbreaks"))["countries"] == [{"name": "Chad"}]
    assert (await rank_countries("population"))["countries"][0]["name"] == "India"
    assert (await rank_countries("gdp"))["status"] == "error"


async def test_global_stats(mock_http):
    mock_http(lambda req: J({"data": {"globalStats": {"totalCountries": 250, "totalPopulation": "8000000000"}}}))
    res = await get_global_stats()
    assert res["stats"]["totalCountries"] == 250


async def test_graphql_error_becomes_error_dict(mock_http):
    mock_http(lambda req: J({"errors": [{"message": "Cannot query field 'country'"}]}))
    res = await get_country_health_snapshot("Kenya")
    assert res["status"] == "error" and "Cannot query field" in res["message"]


async def test_missing_geoquery_url(monkeypatch):
    monkeypatch.setenv("GEOQUERY_URL", "")
    from geopilot import config

    config.get_settings.cache_clear()
    res = await get_country_profile("Kenya")
    assert res["status"] == "error" and "GEOQUERY_URL" in res["message"]


# ---------------- Cross-cutting ----------------
async def test_http_errors_never_raise(mock_http):
    mock_http(lambda req: httpx.Response(500, text="boom"))
    res = await search_pubmed("cholera")
    assert res["status"] == "error" and "500" in res["message"]


async def test_results_are_cached_and_errors_are_not(mock_http):
    calls = {"n": 0}

    def handler(req):
        calls["n"] += 1
        return J({"value": []})

    mock_http(handler)
    await get_who_outbreak_news(country="X")
    await get_who_outbreak_news(country="X")
    assert calls["n"] == 1

    # an error result must not be cached: both calls hit the network
    calls["n"] = 0

    def failing(req):
        calls["n"] += 1
        return httpx.Response(404, text="nope")  # 404 is not retried by the HTTP layer

    mock_http(failing)
    assert (await get_who_outbreak_news(country="Y"))["status"] == "error"
    assert (await get_who_outbreak_news(country="Y"))["status"] == "error"
    assert calls["n"] == 2
