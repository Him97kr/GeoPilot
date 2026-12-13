"""DDBJ Search API tools (BioProject, BioSample, SRA, ...). DDBJ shares data with NCBI/ENA under INSDC,
so sequence records overlap; DDBJ is most useful here for project/sample metadata and raw-read (SRA/DRA) studies."""
from ..http import request_json
from ._util import clean_term, err, ok, strip_html, tool, trim

SEARCH_BASE = "https://ddbj.nig.ac.jp/search/api/entries"
ENTRY_BASE = "https://ddbj.nig.ac.jp/search/entry"
ENTRY_TYPES = {
    "bioproject",
    "biosample",
    "sra-study",
    "sra-experiment",
    "sra-run",
    "sra-sample",
    "jga-study",
    "gea",
    "metabobank",
}


def _organism_name(item: dict) -> str:
    org = item.get("organism")
    if isinstance(org, dict):
        return org.get("name", "")
    return org or ""


@tool(ttl=3600)
async def search_ddbj(keywords: str, entry_type: str = "bioproject", limit: int = 5) -> dict:
    """Search the DDBJ Search API for research projects, samples or sequencing studies.

    Args:
        keywords: Free-text keywords, e.g. "Marburg virus Ethiopia" or "cholera outbreak 2025".
        entry_type: One of bioproject, biosample, sra-study, sra-experiment, sra-run, sra-sample,
            jga-study, gea, metabobank. Use "bioproject" for research projects, "sra-study" for sequencing studies.
        limit: Number of results to return (1-10).

    Returns:
        A dict with total_matches and items (identifier, title, description, organism, date_published, url).
    """
    entry_type = (entry_type or "bioproject").lower().strip()
    if entry_type not in ENTRY_TYPES:
        return err(f"entry_type must be one of: {', '.join(sorted(ENTRY_TYPES))}")
    limit = max(1, min(int(limit), 10))
    kw = clean_term(keywords, 200)
    if not kw:
        return err("keywords must not be empty")
    data = await request_json("GET", f"{SEARCH_BASE}/{entry_type}", params={"keywords": kw, "perPage": limit})
    items = []
    for it in (data.get("items") or [])[:limit]:
        ident = it.get("identifier", "")
        items.append(
            {
                "identifier": ident,
                "title": it.get("title", ""),
                "description": strip_html(it.get("description", ""), 300),
                "organism": _organism_name(it),
                "date_published": (it.get("datePublished") or "")[:10],
                "url": f"{ENTRY_BASE}/{entry_type}/{ident}.json" if ident else "",
            }
        )
    return ok(
        source="DDBJ Search",
        entry_type=entry_type,
        keywords=kw,
        total_matches=(data.get("pagination") or {}).get("total", len(items)),
        items=trim(items, max_list=limit, max_str=300),
    )


@tool(ttl=6 * 3600)
async def get_ddbj_entry(entry_type: str, accession: str) -> dict:
    """Fetch a compact summary of one DDBJ entry by accession (e.g. a BioProject PRJDB... / PRJNA... ID).

    Args:
        entry_type: bioproject, biosample, sra-study, sra-experiment, sra-run or sra-sample.
        accession: The accession/identifier, e.g. "PRJNA1234567".

    Returns:
        A dict with title, description, organism, dates, status and a few cross-references.
    """
    entry_type = (entry_type or "").lower().strip()
    if entry_type not in ENTRY_TYPES:
        return err(f"entry_type must be one of: {', '.join(sorted(ENTRY_TYPES))}")
    acc = clean_term(accession, 40).replace(" ", "")
    if not acc:
        return err("accession must not be empty")
    data = await request_json("GET", f"{ENTRY_BASE}/{entry_type}/{acc}.json")
    refs = [
        {"id": x.get("identifier"), "type": x.get("type")}
        for x in (data.get("dbXrefs") or [])[:5]
        if isinstance(x, dict)
    ]
    return ok(
        source="DDBJ Search",
        identifier=data.get("identifier", acc),
        type=data.get("type", entry_type),
        title=data.get("title", ""),
        description=strip_html(data.get("description", ""), 500),
        organism=_organism_name(data),
        entry_status=data.get("status", ""),  # not `status`: that key is reserved for ok/error
        date_published=(data.get("datePublished") or "")[:10],
        date_modified=(data.get("dateModified") or "")[:10],
        related=refs,
    )
