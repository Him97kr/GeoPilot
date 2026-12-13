"""FastAPI server used by the GeoQuery Dashboard and the GeoVitals Chrome extension.

Run:  uvicorn geopilot.server:app --host 0.0.0.0 --port 8080
The LLM key lives only on this server; clients never see it.
"""
import json
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from typing import Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .config import get_settings
from .runtime import GeoPilot


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    session_id: str | None = Field(default=None, max_length=64)
    mode: Literal["auto", "trip", "health", "data"] = "auto"
    # Anything the client knows: selected country, current page URL, dashboard filters, ...
    context: dict[str, Any] | None = None


class ChatResponse(BaseModel):
    session_id: str
    mode: str
    answer: str
    tools_used: list[str] = []
    error: bool = False


class SlidingWindowLimiter:
    """Per-client requests/minute, in memory (single instance). Put a real limiter in front for multi-instance deploys."""

    def __init__(self) -> None:
        self.hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str, limit: int) -> bool:
        now = time.monotonic()
        q = self.hits[key]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= limit:
            return False
        q.append(now)
        if len(self.hits) > 5000:  # crude memory bound
            for k in [k for k, v in self.hits.items() if not v][:1000]:
                self.hits.pop(k, None)
        return True


limiter = SlidingWindowLimiter()


def client_key(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    return fwd.split(",")[0].strip() or (request.client.host if request.client else "unknown")


async def guard(request: Request, x_api_key: str | None = Header(default=None)) -> str:
    s = get_settings()
    if s.api_token and x_api_key != s.api_token:
        raise HTTPException(status_code=401, detail="Invalid API key")
    key = client_key(request)
    if not limiter.check(key, s.rate_limit_per_min):
        raise HTTPException(status_code=429, detail="Too many requests. Please slow down.")
    return key


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.copilot = GeoPilot()
    yield


app = FastAPI(title="GeoPilot", version="0.1.0", lifespan=lifespan)
_s = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=_s.cors_origins,
    # Chrome extensions call from chrome-extension://<id>; list the exact origin in CORS_ORIGINS.
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "X-Api-Key"],
)


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}


@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest, request: Request, client: str = Depends(guard)) -> ChatResponse:
    result = await request.app.state.copilot.ask(
        req.message, user_id=client, session_id=req.session_id, mode=req.mode, context=req.context
    )
    return ChatResponse(**result)


@app.post("/chat/stream")
async def chat_stream(req: ChatRequest, request: Request, client: str = Depends(guard)) -> StreamingResponse:
    copilot: GeoPilot = request.app.state.copilot

    async def sse():
        async for ev in copilot.stream(
            req.message, user_id=client, session_id=req.session_id, mode=req.mode, context=req.context
        ):
            yield f"event: {ev['type']}\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        sse(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    )
