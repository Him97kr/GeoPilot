"""Agent graph.

root (router, no tools)
 ├─ trip_planner      -> GeoQuery, WHO DON, web_search
 ├─ health_researcher -> WHO DON, PubMed, GenBank, DDBJ, GeoQuery, web_search
 └─ data_analyst      -> GeoQuery

`web_search` is its own agent wrapped as a tool because ADK's built-in google_search cannot be mixed
with function tools in one agent. Each factory returns FRESH instances (an ADK agent can have one parent),
so the same specialist can run standalone (mode=trip|health|data) or under the router (mode=auto).
Standalone modes skip the router call, saving one LLM request per turn on the free-tier quota.
"""
from google.adk.agents import Agent
from google.adk.tools import google_search
from google.adk.tools.agent_tool import AgentTool

from . import prompts
from .config import get_settings
from .models import fallback_on_model_error, generation_config, search_unavailable
from .tools import (
    compare_countries,
    get_country_health_snapshot,
    get_country_profile,
    get_ddbj_entry,
    get_global_stats,
    get_who_outbreak_news,
    list_countries,
    rank_countries,
    search_countries,
    search_ddbj,
    search_pathogen_sequences,
    search_pubmed,
    sequence_submission_trend,
)

MODES = ("auto", "trip", "health", "data")


def _common() -> dict:
    return dict(
        model=get_settings().model,
        generate_content_config=generation_config(),
        on_model_error_callback=fallback_on_model_error,
    )


def make_web_search_tool() -> AgentTool:
    agent = Agent(
        name="web_search",
        model=get_settings().model,
        description="Searches the web for current, time-sensitive facts and returns a short answer with source URLs.",
        instruction="Search the web and answer in under 120 words. Always list the source URLs you used.",
        tools=[google_search],
        generate_content_config=generation_config(),
        on_model_error_callback=search_unavailable,
    )
    return AgentTool(agent=agent)


def make_trip_planner() -> Agent:
    return Agent(
        name="trip_planner",
        description="Plans trips and itineraries, compares destinations, and flags recent health outbreaks at the destination.",
        instruction=prompts.trip_instruction,
        tools=[
            get_country_profile,
            compare_countries,
            list_countries,
            get_country_health_snapshot,
            get_who_outbreak_news,
            make_web_search_tool(),
        ],
        **_common(),
    )


def make_health_researcher() -> Agent:
    return Agent(
        name="health_researcher",
        description=(
            "World-health research: outbreaks, possible contributing factors, pathogens, and biotechnology/"
            "bioinformatics research data from WHO, PubMed, GenBank and DDBJ."
        ),
        instruction=prompts.health_instruction,
        tools=[
            get_who_outbreak_news,
            search_pubmed,
            search_pathogen_sequences,
            sequence_submission_trend,
            search_ddbj,
            get_ddbj_entry,
            get_country_health_snapshot,
            get_country_profile,
            make_web_search_tool(),
        ],
        **_common(),
    )


def make_data_analyst() -> Agent:
    return Agent(
        name="data_analyst",
        description="Answers questions about GeoQuery country data: facts, comparisons, rankings, global totals, COVID-19 totals, WHO outbreak flags.",
        instruction=prompts.data_instruction,
        tools=[
            get_country_profile,
            compare_countries,
            search_countries,
            list_countries,
            rank_countries,
            get_global_stats,
            get_country_health_snapshot,
        ],
        **_common(),
    )


def make_root() -> Agent:
    return Agent(
        name="geopilot",
        description="GeoPilot router for the GeoQuery Dashboard and GeoVitals extension.",
        instruction=prompts.root_instruction,
        sub_agents=[make_trip_planner(), make_health_researcher(), make_data_analyst()],
        **_common(),
    )


def make_agent(mode: str) -> Agent:
    if mode == "auto":
        return make_root()
    return {"trip": make_trip_planner, "health": make_health_researcher, "data": make_data_analyst}[mode]()
