"""Every GraphQL document the GeoQuery tools send must validate against the real GeoQuery schema.

tests/geoquery_schema.graphql is copied from geoquery/server/main.go (`schemaString`). If you change the
API schema, refresh that file and this test tells you which tool needs updating.
"""
import json
import pathlib

import httpx
import pytest
from graphql import build_schema, parse, validate

from geopilot.tools import (
    compare_countries,
    get_country_health_snapshot,
    get_country_profile,
    get_global_stats,
    list_countries,
    rank_countries,
    search_countries,
)

SCHEMA = build_schema((pathlib.Path(__file__).parent / "geoquery_schema.graphql").read_text())

CALLS = [
    lambda: get_country_profile("India"),
    lambda: compare_countries(["India", "Japan", "Kenya", "Peru"]),
    lambda: get_country_health_snapshot("Ethiopia"),
    lambda: list_countries(region="Asia", min_population=1000, max_population=10**8, limit=5),
    lambda: list_countries(),
    lambda: search_countries("guinea"),
    lambda: rank_countries("population", 5),
    lambda: rank_countries("covid", 5),
    lambda: rank_countries("outbreaks"),
    lambda: get_global_stats(),
]


@pytest.mark.parametrize("make_call", CALLS)
async def test_query_validates_against_real_schema(make_call, mock_http):
    sent = []

    def handler(req):
        sent.append(json.loads(req.content))
        return httpx.Response(200, json={"data": {}})

    mock_http(handler)
    await make_call()
    assert len(sent) == 1
    errors = validate(SCHEMA, parse(sent[0]["query"]))
    assert not errors, [e.message for e in errors]
    # every declared variable must be supplied (nullable ones may be None)
    declared = {v.variable.name.value for op in parse(sent[0]["query"]).definitions for v in (op.variable_definitions or [])}
    assert declared == set(sent[0]["variables"]), (declared, sent[0]["variables"])
