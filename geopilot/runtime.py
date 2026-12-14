"""Runs agents for the API layer: session handling, tool-status events and text streaming."""
import json
import logging
import uuid
from typing import Any, AsyncIterator

from google.adk.agents.run_config import RunConfig, StreamingMode
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from .agents import MODES, make_agent

log = logging.getLogger("geopilot.runtime")

TOOL_LABELS = {
    "get_country_profile": "Looking up country data",
    "compare_countries": "Comparing countries",
    "get_country_health_snapshot": "Fetching COVID and outbreak data",
    "list_countries": "Listing countries",
    "search_countries": "Searching countries",
    "rank_countries": "Ranking countries",
    "get_global_stats": "Fetching global statistics",
    "get_who_outbreak_news": "Checking WHO outbreak news",
    "search_pubmed": "Searching PubMed",
    "search_pathogen_sequences": "Searching GenBank sequences",
    "sequence_submission_trend": "Checking sequence submission trend",
    "search_ddbj": "Searching DDBJ",
    "get_ddbj_entry": "Reading a DDBJ entry",
    "web_search": "Searching the web",
}
SPECIALISTS = {"trip_planner", "health_researcher", "data_analyst"}


def build_user_text(message: str, context: dict[str, Any] | None) -> str:
    """Prefix the page/extension context (selected country, current URL, ...) so the agent can use it."""
    if not context:
        return message
    ctx = json.dumps(context, ensure_ascii=False)[:2000]
    return f"[Client context: {ctx}]\n{message}"


class GeoPilot:
    def __init__(self) -> None:
        self.sessions = InMemorySessionService()
        self._runners: dict[str, Runner] = {}

    def _runner(self, mode: str) -> Runner:
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        if mode not in self._runners:
            self._runners[mode] = Runner(
                app_name=f"geopilot-{mode}", agent=make_agent(mode), session_service=self.sessions
            )
        return self._runners[mode]

    async def _ensure_session(self, app_name: str, user_id: str, session_id: str) -> None:
        existing = await self.sessions.get_session(app_name=app_name, user_id=user_id, session_id=session_id)
        if existing is None:
            await self.sessions.create_session(app_name=app_name, user_id=user_id, session_id=session_id)

    async def stream(
        self,
        message: str,
        *,
        user_id: str = "anonymous",
        session_id: str | None = None,
        mode: str = "auto",
        context: dict[str, Any] | None = None,
    ) -> AsyncIterator[dict]:
        """Yield events: {type: session|status|delta|final|error, ...}."""
        runner = self._runner(mode)
        session_id = session_id or uuid.uuid4().hex
        await self._ensure_session(runner.app_name, user_id, session_id)
        yield {"type": "session", "session_id": session_id, "mode": mode}

        content = types.Content(role="user", parts=[types.Part(text=build_user_text(message, context))])
        run_config = RunConfig(streaming_mode=StreamingMode.SSE)
        streamed = ""
        final_text = ""
        seen_calls: set[str] = set()  # SSE streaming can report the same function call in several events
        try:
            async for event in runner.run_async(
                user_id=user_id, session_id=session_id, new_message=content, run_config=run_config
            ):
                for call in event.get_function_calls() or []:
                    call_key = call.id or f"{call.name}:{json.dumps(call.args or {}, sort_keys=True, default=str)}"
                    if call_key in seen_calls:
                        continue
                    seen_calls.add(call_key)
                    if call.name in TOOL_LABELS:
                        yield {"type": "status", "tool": call.name, "label": TOOL_LABELS[call.name]}
                    elif call.name == "transfer_to_agent":
                        target = (call.args or {}).get("agent_name", "")
                        if target in SPECIALISTS:
                            yield {"type": "status", "tool": "route", "label": f"Routing to {target.replace('_', ' ')}"}
                text = "".join(p.text or "" for p in (event.content.parts if event.content else []) if not p.thought)
                if not text or event.get_function_calls():
                    continue
                if event.partial:
                    streamed += text
                    yield {"type": "delta", "text": text}
                elif event.is_final_response():
                    final_text = text
        except Exception:  # noqa: BLE001
            log.exception("agent run failed")
            yield {"type": "error", "message": "Something went wrong while answering. Please try again."}
            return
        # With SSE streaming the final event repeats the full text; only send it if nothing was streamed.
        if final_text and not streamed:
            yield {"type": "delta", "text": final_text}
        yield {"type": "final", "text": streamed or final_text, "session_id": session_id}

    async def ask(self, message: str, **kwargs) -> dict:
        """Non-streaming convenience: returns {session_id, answer, mode, tools}."""
        answer, tools, session_id, error = "", [], kwargs.get("session_id"), None
        async for ev in self.stream(message, **kwargs):
            if ev["type"] == "session":
                session_id = ev["session_id"]
            elif ev["type"] == "status":
                tools.append(ev["tool"])
            elif ev["type"] == "final":
                answer = ev["text"]
            elif ev["type"] == "error":
                error = ev["message"]
        return {
            "session_id": session_id,
            "mode": kwargs.get("mode", "auto"),
            "answer": answer or error or "",
            "tools_used": tools,
            "error": error is not None,
        }
