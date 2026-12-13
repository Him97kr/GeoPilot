import json

from fastapi.testclient import TestClient

from geopilot import config, server


def make_client(monkeypatch):
    server.limiter.hits.clear()
    client = TestClient(server.app)
    return client


async def fake_stream(self, message, **kw):
    yield {"type": "session", "session_id": kw.get("session_id") or "s1", "mode": kw["mode"]}
    yield {"type": "status", "tool": "search_pubmed", "label": "Searching PubMed"}
    yield {"type": "delta", "text": "Hello "}
    yield {"type": "delta", "text": "world"}
    yield {"type": "final", "text": "Hello world", "session_id": kw.get("session_id") or "s1"}


def test_health_and_chat(monkeypatch):
    monkeypatch.setattr(server.GeoPilot, "stream", fake_stream)
    with make_client(monkeypatch) as c:
        assert c.get("/health").json() == {"status": "ok"}
        r = c.post("/chat", json={"message": "hi", "mode": "health", "context": {"country": "Kenya"}})
        assert r.status_code == 200
        body = r.json()
        assert body["answer"] == "Hello world" and body["mode"] == "health" and body["tools_used"] == ["search_pubmed"]


def test_stream_endpoint_emits_sse(monkeypatch):
    monkeypatch.setattr(server.GeoPilot, "stream", fake_stream)
    with make_client(monkeypatch) as c:
        r = c.post("/chat/stream", json={"message": "hi"})
        assert r.headers["content-type"].startswith("text/event-stream")
        blocks = [b for b in r.text.split("\n\n") if b.strip()]
        events = [(b.splitlines()[0], json.loads(b.splitlines()[1][len("data: "):])) for b in blocks]
        assert [e[0] for e in events] == ["event: session", "event: status", "event: delta", "event: delta", "event: final"]
        assert events[-1][1]["text"] == "Hello world"


def test_validation(monkeypatch):
    with make_client(monkeypatch) as c:
        assert c.post("/chat", json={"message": ""}).status_code == 422
        assert c.post("/chat", json={"message": "x" * 2001}).status_code == 422
        assert c.post("/chat", json={"message": "hi", "mode": "hack"}).status_code == 422


def test_api_token_enforced(monkeypatch):
    monkeypatch.setenv("GEOPILOT_API_TOKEN", "secret")
    config.get_settings.cache_clear()
    monkeypatch.setattr(server.GeoPilot, "stream", fake_stream)
    with make_client(monkeypatch) as c:
        assert c.post("/chat", json={"message": "hi"}).status_code == 401
        assert c.post("/chat", json={"message": "hi"}, headers={"X-Api-Key": "secret"}).status_code == 200


def test_rate_limit(monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_PER_MIN", "2")
    config.get_settings.cache_clear()
    monkeypatch.setattr(server.GeoPilot, "stream", fake_stream)
    with make_client(monkeypatch) as c:
        codes = [c.post("/chat", json={"message": "hi"}).status_code for _ in range(3)]
        assert codes == [200, 200, 429]


def test_cors_preflight_allows_configured_origin(monkeypatch):
    with make_client(monkeypatch) as c:
        r = c.options(
            "/chat",
            headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type"},
        )
        assert r.headers.get("access-control-allow-origin") == "http://localhost:3000"


def test_legacy_geocopilot_env_vars_still_work(monkeypatch):
    monkeypatch.delenv("GEOPILOT_API_TOKEN", raising=False)
    monkeypatch.setenv("GEOCOPILOT_API_TOKEN", "old-secret")
    config.get_settings.cache_clear()
    monkeypatch.setattr(server.GeoPilot, "stream", fake_stream)
    with make_client(monkeypatch) as c:
        assert c.post("/chat", json={"message": "hi"}).status_code == 401
        assert c.post("/chat", json={"message": "hi"}, headers={"X-Api-Key": "old-secret"}).status_code == 200
