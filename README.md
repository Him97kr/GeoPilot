# GeoPilot

AI agent for the **GeoQuery Dashboard** and the **GeoVitals** Chrome extension, built on Google ADK (Python) and designed for a **free-tier LLM**.

| Specialist | Handles | Data sources |
|---|---|---|
| `trip_planner` | Itineraries, destination comparison, travel health flags | GeoQuery, WHO outbreak news, web search |
| `health_researcher` | Outbreaks, possible contributing factors, biotech research data | WHO DON, PubMed, GenBank (NCBI), DDBJ, GeoQuery, web search |
| `data_analyst` | Any other question about GeoQuery data | GeoQuery |

A router agent (`mode=auto`) picks the specialist. Clients that already know the context can send `mode=trip|health|data` to skip the router and save one LLM request per turn.

## Quick start

```bash
python -m venv .venv 
.venv\Scripts\activate
python -m pip install -r requirements-dev.txt
cp .env.example .env        # add GOOGLE_API_KEY (free: aistudio.google.com/apikey) and GEOQUERY_URL
pytest                      # 58 tests, no network or API key needed
uvicorn geopilot.server:app --port 8080
adk web                     # optional: ADK dev UI (run from the folder that CONTAINS geopilot/)
```

## GeoQuery tools

| Tool | GraphQL used |
|---|---|
| `get_country_profile` | `country(name)` |
| `compare_countries` | aliased `country(name)` x2-4 in one request, with `covid` rates |
| `get_country_health_snapshot` | `country { covid{...} outbreaks{...} }` |
| `list_countries` | `countries(region, minPop, maxPop, limit)` (unranked) |
| `search_countries` | `searchCountries(query)` |
| `rank_countries` | `topByPopulation`, `topByCovid`, `countriesWithOutbreaks` |
| `get_global_stats` | `globalStats` |

Things the agent is told about GeoQuery's data: COVID-19 figures are cumulative totals (disease.sh), not current activity; `outbreaks` are WHO reports matched by country name in the title/summary (so can include loose matches); GeoQuery has no other health indicators. Population ints are 32-bit in the schema, and `totalPopulation` is a string.

Render's free tier cold-starts in 30-50 s, so GeoQuery calls use a 45 s timeout.


## API

`POST /chat` and `POST /chat/stream` (Server-Sent Events). Body:

```json
{ "message": "What could be driving the cholera outbreak in Malawi?",
  "mode": "health",
  "session_id": "optional, returned by the first call",
  "context": { "country": "Malawi", "page": "dashboard" } }
```

`/chat` returns `{session_id, mode, answer, tools_used, error}`. `/chat/stream` emits `session`, `status` (tool progress, e.g. "Searching PubMed"), `delta` (text chunks), `final` and `error` events. `GET /health` is for uptime pings.

```js
// Dashboard or extension (fetch + stream)
const res = await fetch(`${API}/chat/stream`, {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ message, mode: "health", session_id, context }),
});
const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
// parse "event: x\ndata: {...}\n\n" blocks; append delta.text to the UI
```

## Free-tier design

- **Model:** `GEOPILOT_MODEL` (default `gemini-3.5-flash-lite`). Check AI Studio for which models currently have a free tier and their limits.
- **Fallback:** run `python -m pip install -r requirements-fallback.txt`, then set `GEOPILOT_FALLBACK_MODEL` to a LiteLLM string (Groq or OpenRouter free models). When the primary fails (e.g. a 429), the same request is retried on the fallback. If both fail the user gets a neutral "can't reach my language model" message, never a 500; the real error is in the server log. The web-search agent is Gemini-only and has no fallback.
- **Quota savings:** direct `mode` routing, TTL caching of every tool (WHO 30 min, NCBI/DDBJ 1 h, GeoQuery 6 h), compact tool outputs (counts, top-N, truncated text), `max_output_tokens` cap, per-IP rate limit (`RATE_LIMIT_PER_MIN`).
- **NCBI:** requests are spaced to stay under 3/s (9/s with `NCBI_API_KEY`).
- **Render free tier** sleeps when idle. Ping `/health` when the dashboard loads, and show a loading state.

## Health answers: guardrails

The `health_researcher` prompt enforces this order: official status (WHO) → sequence signals (GenBank counts and monthly trend) → literature (PubMed) → datasets (DDBJ) → labelled hypotheses. It must cite PMIDs, accessions or WHO links with dates, never state a definitive cause, and say plainly when a tool returns nothing. Sequence submissions measure sequencing activity, not disease burden, and this is not medical advice. Free models can still ignore instructions, so keep the disclaimer visible in your UI.

## Layout

```
geopilot/
  agents.py      router + 3 specialists (factories, fresh instances)
  prompts.py     instructions
  models.py      generation config + fallback callback
  runtime.py     sessions, tool-status events, streaming
  server.py      FastAPI: /chat, /chat/stream, CORS, rate limit, optional X-Api-Key
  tools/         geoquery.py  ncbi.py  ddbj.py  who.py  _util.py
  cache.py http.py config.py
scripts/         dump_schema.py  check_apis.py
tests/           mocked-HTTP tool tests, ADK end-to-end test with a scripted model, API tests
```

## Limits to know about

- Sessions are in memory (lost on restart, one instance only). For persistence use ADK's `DatabaseSessionService`; for several instances move the rate limiter to Redis or your host's edge.
- `GEOPILOT_API_TOKEN` in a Chrome extension is visible to anyone who unpacks it. Treat it as a speed bump; the rate limit and the free-tier key's own quota are the real protection.
- The trip planner's web search runs through Gemini's `google_search`; free-tier grounding quotas are separate and small, so the prompt allows one search per answer.
