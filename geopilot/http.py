"""Shared async HTTP client with small retry/backoff for 429/5xx."""
import asyncio
from typing import Any

import httpx

_client: httpx.AsyncClient | None = None


def get_client() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(
            timeout=httpx.Timeout(20.0, connect=8.0),
            headers={"User-Agent": "GeoPilot/0.1 (+https://github.com/Him97kr)"},
            follow_redirects=True,
        )
    return _client


def set_client(client: httpx.AsyncClient | None) -> None:
    """Inject a client (used by tests)."""
    global _client
    _client = client


async def _send(
    method: str,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    json: Any = None,
    headers: dict[str, str] | None = None,
    retries: int = 2,
    timeout: float | None = None,
) -> httpx.Response:
    """`timeout` overrides the client default per call (e.g. Render free-tier cold starts take 30-50 s)."""
    client = get_client()
    extra = {"timeout": timeout} if timeout is not None else {}
    for attempt in range(retries + 1):
        try:
            resp = await client.request(method, url, params=params, json=json, headers=headers, **extra)
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < retries:
                await asyncio.sleep(0.6 * 2**attempt)
                continue
            resp.raise_for_status()
            return resp
        except httpx.TransportError:
            if attempt >= retries:
                raise
            await asyncio.sleep(0.6 * 2**attempt)
    raise RuntimeError("unreachable")


async def request_json(method: str, url: str, **kwargs: Any) -> Any:
    return (await _send(method, url, **kwargs)).json()


async def request_text(method: str, url: str, **kwargs: Any) -> str:
    return (await _send(method, url, **kwargs)).text
