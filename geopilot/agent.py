"""Entry point for ADK tooling: `adk web` / `adk run geopilot` look for `root_agent` here."""
from .agents import make_root

root_agent = make_root()
