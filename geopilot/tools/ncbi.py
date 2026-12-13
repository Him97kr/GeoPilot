"""NCBI E-utilities tools (PubMed + Nucleotide). Free; 3 req/s without a key, 10 req/s with NCBI_API_KEY."""
import datetime as dt
import xml.etree.ElementTree as ET

from ..cache import RateLimiter
from ..config import get_settings
from ..http import request_json, request_text
from ._util import clean_term, ok, tool, trim

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
_limiter: RateLimiter | None = None


def _get_limiter() -> RateLimiter:
    global _limiter
    if _limiter is None:
        _limiter = RateLimiter(9.0 if get_settings().ncbi_api_key else 2.8)
    return _limiter


async def _eutils(endpoint: str, **params) -> dict:
    s = get_settings()
    params.update(retmode="json", tool="geopilot")
    if s.ncbi_email:
        params["email"] = s.ncbi_email
    if s.ncbi_api_key:
        params["api_key"] = s.ncbi_api_key
    await _get_limiter().wait()
    return await request_json("GET", f"{EUTILS}/{endpoint}.fcgi", params=params)


async def _efetch_abstracts(pmids: list[str], max_len: int = 450) -> dict[str, str]:
    """PubMed abstracts (XML) as {pmid: short abstract}. Best effort: returns {} on any failure."""
    s = get_settings()
    params = {"db": "pubmed", "id": ",".join(pmids), "rettype": "abstract", "retmode": "xml", "tool": "geopilot"}
    if s.ncbi_email:
        params["email"] = s.ncbi_email
    if s.ncbi_api_key:
        params["api_key"] = s.ncbi_api_key
    try:
        await _get_limiter().wait()
        root = ET.fromstring(await request_text("GET", f"{EUTILS}/efetch.fcgi", params=params))
    except Exception:  # noqa: BLE001 - abstracts are a bonus; never fail the whole search
        return {}
    out: dict[str, str] = {}
    for art in root.iter("PubmedArticle"):
        pmid = (art.findtext("MedlineCitation/PMID") or "").strip()
        parts = []
        for node in art.findall("MedlineCitation/Article/Abstract/AbstractText"):
            text = "".join(node.itertext()).strip()
            label = node.get("Label")
            if text:
                parts.append(f"{label}: {text}" if label else text)
        abstract = " ".join(parts)
        if pmid and abstract:
            out[pmid] = abstract if len(abstract) <= max_len else abstract[: max_len - 1] + "…"
    return out


def _seq_term(organism: str, country: str) -> str:
    term = f'"{clean_term(organism)}"[Organism]'
    if country:
        field = get_settings().ncbi_geo_field
        term += f' AND "{clean_term(country)}"[{field}]'
    return term


def _parse_source_fields(rec: dict) -> dict:
    """GenBank esummary packs qualifiers as parallel 'a|b|c' strings in subtype / subname."""
    keys = (rec.get("subtype") or "").split("|")
    vals = (rec.get("subname") or "").split("|")
    return {k: v for k, v in zip(keys, vals) if k}


@tool(ttl=3600)
async def search_pubmed(disease: str, country: str = "", years: int = 3, max_results: int = 5) -> dict:
    """Search PubMed (NCBI) for recent research papers on a disease, optionally tied to a country.

    Args:
        disease: Disease, pathogen or topic, e.g. "Marburg virus" or "antimicrobial resistance".
        country: Optional country name to focus on, e.g. "Ethiopia". Leave empty for global.
        years: How many past years to search (1-20).
        max_results: Number of papers to return (1-10), newest first.

    Returns:
        A dict with total_matches and a list of papers (pmid, title, journal, pubdate, abstract snippet, url).
        An empty abstract means only the title is known: do not describe that paper's findings.
    """
    years = max(1, min(int(years), 20))
    max_results = max(1, min(int(max_results), 10))
    term = f"({clean_term(disease)})" + (f" AND ({clean_term(country)})" if country else "")
    data = await _eutils(
        "esearch", db="pubmed", term=term, retmax=max_results, sort="pub_date", datetype="pdat", reldate=years * 365
    )
    res = data.get("esearchresult", {})
    ids = res.get("idlist", [])
    papers = []
    if ids:
        summ = (await _eutils("esummary", db="pubmed", id=",".join(ids))).get("result", {})
        abstracts = await _efetch_abstracts(ids)
        for uid in summ.get("uids", ids):
            rec = summ.get(uid, {})
            papers.append(
                {
                    "pmid": uid,
                    "title": rec.get("title", ""),
                    "journal": rec.get("source", ""),
                    "pubdate": rec.get("pubdate", ""),
                    "first_author": (rec.get("authors") or [{}])[0].get("name", ""),
                    "abstract": abstracts.get(uid, ""),  # empty = not available; only the title is known
                    "url": f"https://pubmed.ncbi.nlm.nih.gov/{uid}/",
                }
            )
    return ok(
        source="NCBI PubMed",
        query=term,
        total_matches=int(res.get("count", 0)),
        papers=trim(papers, max_list=max_results, max_str=460),
    )


@tool(ttl=3600)
async def search_pathogen_sequences(organism: str, country: str = "", days: int = 365, max_results: int = 5) -> dict:
    """Find recent GenBank (NCBI Nucleotide) sequence records for a pathogen, optionally for one country.

    Counts and accessions only; sequences themselves are never returned. Note that a sequence record
    shows what has been sequenced and submitted, not what is causing an outbreak.

    Args:
        organism: Organism name, e.g. "Marburg marburgvirus", "Vibrio cholerae", "SARS-CoV-2".
        country: Optional country name, e.g. "Ethiopia".
        days: Look back this many days by submission date (1-1825).
        max_results: Number of example records to return (1-10), newest first.

    Returns:
        A dict with total_matches and example records (accession, title, country, collection_date, created, length).
    """
    days = max(1, min(int(days), 1825))
    max_results = max(1, min(int(max_results), 10))
    term = _seq_term(organism, country)
    data = await _eutils("esearch", db="nuccore", term=term, retmax=max_results, sort="pub_date", datetype="pdat", reldate=days)
    res = data.get("esearchresult", {})
    ids = res.get("idlist", [])
    records = []
    if ids:
        summ = (await _eutils("esummary", db="nuccore", id=",".join(ids))).get("result", {})
        for uid in summ.get("uids", ids):
            rec = summ.get(uid, {})
            src = _parse_source_fields(rec)
            records.append(
                {
                    "accession": rec.get("accessionversion", uid),
                    "title": rec.get("title", ""),
                    "country": src.get("country") or src.get("geo_loc_name", ""),
                    "collection_date": src.get("collection_date", ""),
                    "created": rec.get("createdate", ""),
                    "length": rec.get("slen"),
                }
            )
    return ok(
        source="NCBI Nucleotide (GenBank/INSDC)",
        query=term,
        lookback_days=days,
        total_matches=int(res.get("count", 0)),
        records=trim(records, max_list=max_results, max_str=200),
    )


@tool(ttl=3600)
async def sequence_submission_trend(organism: str, country: str = "", months: int = 6) -> dict:
    """Monthly count of new GenBank sequence submissions for a pathogen (optionally one country).

    A sudden rise can hint at increased surveillance or sequencing of an ongoing outbreak, but it is
    a weak signal on its own (submission lag, sequencing capacity and funding all affect it).

    Args:
        organism: Organism name, e.g. "Vibrio cholerae".
        country: Optional country name.
        months: Number of most recent months to report (2-12).

    Returns:
        A dict with a month-by-month list of {month, new_records}, oldest first.
    """
    months = max(2, min(int(months), 12))
    term = _seq_term(organism, country)
    today = dt.date.today()
    first_of_this = today.replace(day=1)
    buckets = []
    for i in range(months - 1, -1, -1):
        y, m = first_of_this.year, first_of_this.month - i
        while m <= 0:
            m += 12
            y -= 1
        start = dt.date(y, m, 1)
        nxt = dt.date(y + (m == 12), (m % 12) + 1, 1)
        end = nxt - dt.timedelta(days=1)
        buckets.append((start, end))
    series = []
    for start, end in buckets:
        data = await _eutils(
            "esearch",
            db="nuccore",
            term=term,
            retmax=0,
            datetype="pdat",
            mindate=start.strftime("%Y/%m/%d"),
            maxdate=end.strftime("%Y/%m/%d"),
        )
        series.append({"month": start.strftime("%Y-%m"), "new_records": int(data.get("esearchresult", {}).get("count", 0))})
    return ok(source="NCBI Nucleotide (GenBank/INSDC)", query=term, monthly=series)
