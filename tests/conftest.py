import httpx
import pytest

from geopilot import cache, config, http
from geopilot.tools import ncbi


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("GEOQUERY_URL", "https://geoquery.test/graphql")
    monkeypatch.setenv("NCBI_GEO_FIELD", "All Fields")
    monkeypatch.setenv("GEOPILOT_API_TOKEN", "")
    monkeypatch.setenv("RATE_LIMIT_PER_MIN", "50")
    config.get_settings.cache_clear()
    cache.CACHE.clear()
    monkeypatch.setattr(ncbi, "_limiter", cache.RateLimiter(1000))
    yield
    http.set_client(None)
    config.get_settings.cache_clear()


@pytest.fixture
def mock_http():
    """Install a handler(request)->httpx.Response as the shared HTTP client; returns the list of seen requests."""
    seen: list[httpx.Request] = []

    def install(handler):
        def wrapped(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return handler(request)

        http.set_client(httpx.AsyncClient(transport=httpx.MockTransport(wrapped)))
        return seen

    return install
