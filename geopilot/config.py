"""Central configuration, read from environment variables (.env supported)."""
import os
from dataclasses import dataclass
from functools import lru_cache

from dotenv import load_dotenv

load_dotenv()


def _env(name: str, default: str = "") -> str:
    """Read GEOPILOT_<name>; fall back to the legacy GEOCOPILOT_<name> so older deployments keep working."""
    return os.getenv(f"GEOPILOT_{name}", os.getenv(f"GEOCOPILOT_{name}", default))


def _csv(name: str, default: str = "") -> list[str]:
    return [x.strip() for x in os.getenv(name, default).split(",") if x.strip()]


@dataclass(frozen=True)
class Settings:
    # --- LLM (free tier) ---
    model: str
    fallback_model: str  # LiteLLM model string, e.g. "groq/llama-3.3-70b-versatile". Empty = no fallback.
    max_output_tokens: int
    temperature: float

    # --- GeoQuery GraphQL API ---
    geoquery_url: str

    # --- NCBI ---
    ncbi_api_key: str
    ncbi_email: str
    # Entrez field used to match a country in Nucleotide searches. "All Fields" is the safe default;
    # switch to the dedicated qualifier field once verified with scripts/check_apis.py.
    ncbi_geo_field: str

    # --- Server ---
    cors_origins: list[str]
    api_token: str  # optional shared secret (X-Api-Key). Weak for extensions; rate limit is the real guard.
    rate_limit_per_min: int

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            model=_env("MODEL", "gemini-3.5-flash-lite"),
            fallback_model=_env("FALLBACK_MODEL", ""),
            max_output_tokens=int(_env("MAX_OUTPUT_TOKENS", "1200")),
            temperature=float(_env("TEMPERATURE", "0.3")),
            geoquery_url=os.getenv("GEOQUERY_URL", "https://geoquery.onrender.com/graphql").rstrip("/"),
            ncbi_api_key=os.getenv("NCBI_API_KEY", ""),
            ncbi_email=os.getenv("NCBI_EMAIL", ""),
            ncbi_geo_field=os.getenv("NCBI_GEO_FIELD", "All Fields"),
            cors_origins=_csv("CORS_ORIGINS", "http://localhost:3000,http://localhost:5173"),
            api_token=_env("API_TOKEN", ""),
            rate_limit_per_min=int(os.getenv("RATE_LIMIT_PER_MIN", "20")),
        )


@lru_cache
def get_settings() -> Settings:
    return Settings.from_env()
