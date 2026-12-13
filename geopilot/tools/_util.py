"""Shared helpers for tools.

Rules every tool follows (important for weak free-tier models):
  * never raise: return {"status": "error", "message": ...} so the LLM can explain the failure
  * return small, pre-aggregated payloads (counts, top-N, truncated text), never raw records
  * no `from __future__ import annotations` in tool modules: ADK builds schemas from real annotations
"""
import functools
import html
import logging
import re
from typing import Any, Callable

import httpx

from ..cache import cached

log = logging.getLogger("geopilot.tools")


def ok(**data: Any) -> dict:
    if "status" in data:  # would silently overwrite the ok/error marker (and defeat caching)
        raise KeyError("'status' is reserved; rename the field")
    return {"status": "ok", **data}


def err(message: str, **data: Any) -> dict:
    return {"status": "error", "message": message, **data}


def strip_html(text: str, max_len: int = 500) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    text = re.sub(r"\s+", " ", html.unescape(text)).strip()
    return text if len(text) <= max_len else text[: max_len - 1] + "…"


def clean_term(value: str, max_len: int = 120) -> str:
    """Make a user/LLM supplied term safe for an Entrez/keyword query."""
    return re.sub(r'["\[\]()\n\r\t]', " ", value or "").strip()[:max_len]


def trim(obj: Any, max_list: int = 8, max_str: int = 400) -> Any:
    """Recursively shorten lists and strings so tool output stays small."""
    if isinstance(obj, dict):
        return {k: trim(v, max_list, max_str) for k, v in obj.items()}
    if isinstance(obj, list):
        return [trim(v, max_list, max_str) for v in obj[:max_list]]
    if isinstance(obj, str) and len(obj) > max_str:
        return obj[: max_str - 1] + "…"
    return obj


def tool(ttl: float = 0) -> Callable:
    """Decorator: optional TTL cache + converts every failure into an error dict."""

    def deco(fn: Callable):
        inner = cached(ttl)(fn) if ttl else fn

        @functools.wraps(fn)
        async def wrapper(*args, **kwargs):
            try:
                return await inner(*args, **kwargs)
            except httpx.HTTPStatusError as e:
                return err(f"Upstream service returned HTTP {e.response.status_code}.")
            except httpx.TransportError:
                return err("Upstream service is unreachable right now.")
            except Exception as e:  # noqa: BLE001 - tools must never raise into the LLM loop
                log.exception("tool %s failed", fn.__name__)
                return err(f"Tool failed: {type(e).__name__}")

        return wrapper

    return deco
