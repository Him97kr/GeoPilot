"""Model selection for free-tier use, with a runtime fallback.

Primary: a Gemini model through Google AI Studio's free tier (GOOGLE_API_KEY).
Fallback: any LiteLLM model string (e.g. "groq/llama-3.3-70b-versatile", "openrouter/<model>:free"),
used when the primary raises (typically a 429 quota error). If both fail the user gets a friendly message
instead of a 500.
"""
import logging

from google.adk.agents.callback_context import CallbackContext
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types

from .config import get_settings

log = logging.getLogger("geopilot.models")

BUSY_MESSAGE = (
    "I'm temporarily at my free-tier usage limit. Please try again in a minute or two."
)


def generation_config() -> types.GenerateContentConfig:
    s = get_settings()
    return types.GenerateContentConfig(temperature=s.temperature, max_output_tokens=s.max_output_tokens)


def busy_response() -> LlmResponse:
    return LlmResponse(content=types.Content(role="model", parts=[types.Part(text=BUSY_MESSAGE)]))


async def fallback_on_model_error(
    callback_context: CallbackContext, llm_request: LlmRequest, error: Exception
) -> LlmResponse | None:
    """ADK `on_model_error_callback`: retry the same request on the fallback model."""
    log.warning("primary model failed (%s: %s)", type(error).__name__, str(error)[:200])
    fallback = get_settings().fallback_model
    if not fallback:
        return busy_response()
    try:
        from google.adk.models.lite_llm import LiteLlm  # needs google-adk[extensions]

        llm = LiteLlm(model=fallback)
        last: LlmResponse | None = None
        async for resp in llm.generate_content_async(llm_request, stream=False):
            last = resp
        return last or busy_response()
    except Exception as e:  # noqa: BLE001
        log.warning("fallback model failed (%s: %s)", type(e).__name__, str(e)[:200])
        return busy_response()


async def search_unavailable(
    callback_context: CallbackContext, llm_request: LlmRequest, error: Exception
) -> LlmResponse | None:
    """The google_search agent is Gemini-only, so it cannot use the LiteLLM fallback."""
    log.warning("web search model failed (%s)", type(error).__name__)
    return LlmResponse(
        content=types.Content(role="model", parts=[types.Part(text="Web search is temporarily unavailable.")])
    )
