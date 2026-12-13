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
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env        # add GOOGLE_API_KEY (free: aistudio.google.com/apikey) and GEOQUERY_URL
pytest                      # 58 tests, no network or API key needed
uvicorn geopilot.server:app --port 8080
adk web                     # optional: ADK dev UI (run from the folder that CONTAINS geopilot/)
```

## GeoQuery tools (written against your resolver code)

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

## Before going live

**Verify the live APIs from your machine:** `python scripts/check_apis.py`. The environment this was generated in could not reach GeoQuery, NCBI, DDBJ or WHO, so every tool is tested against mocked responses only. Check in particular:
   - **Country filter on GenBank.** NCBI renamed the `/country` qualifier to `/geo_loc_name` in 2024. The default `NCBI_GEO_FIELD=All Fields` matches the country anywhere in the record (noisier but safe). Compare the two totals printed by the script; if a dedicated field such as `Country` works, set it in `.env`.
   - **WHO DON:** the request copies the one your Go fetcher already uses (`sf_culture=en`, `$top=100`, `$orderby=PublicationDateAndTime desc`). Country/disease filters match whole words, so "Niger" does not match "Nigeria".
   - **DDBJ** `keywords` / `perPage` parameters.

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

Chrome extension: add `chrome-extension://<your-extension-id>` to `CORS_ORIGINS` and the server URL to `host_permissions` in `manifest.json`.
GeoQuery Dashboard (GitHub Pages): add `https://him97kr.github.io` (origin only, no path) to `CORS_ORIGINS`, and put the agent URL in a new `VITE_GEOPILOT_URL` variable. Never put the Gemini key in a `VITE_*` variable; it would be visible in the bundle.

## Free-tier design

- **Model:** `GEOPILOT_MODEL` (default `gemini-2.5-flash`). Check AI Studio for which models currently have a free tier and their limits.
- **Fallback:** set `GEOPILOT_FALLBACK_MODEL` to a LiteLLM string (Groq or OpenRouter free models). When the primary fails (e.g. a 429), the same request is retried on the fallback. If both fail the user gets a friendly "try again" message, never a 500. The web-search agent is Gemini-only and has no fallback.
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
