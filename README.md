# GeoPilot

GeoPilot is an AI assistant for geography, travel and world-health questions. It is built with [Google ADK](https://google.github.io/adk-docs/) (Python), runs on a **free-tier Gemini model**, and answers from live data instead of memory. It is designed to power two other projects:

- [GeoQuery Dashboard](https://github.com/Him97kr/geoquery-dashboard), a React dashboard for country data
- [GeoVitals](https://github.com/Him97kr/chrome-extension-geovitals), a Chrome extension that shows country insights on hover

Both use the [GeoQuery API](https://github.com/Him97kr/geoquery), whose data GeoPilot queries.

**Live API:** https://geopilot-6gim.onrender.com (interactive docs at [`/docs`](https://geopilot-6gim.onrender.com/docs)). It runs on a free instance that sleeps when idle, so the first request after a pause can take a minute.

> **Health information disclaimer.** GeoPilot is a research aid. It is not medical advice and does not diagnose, treat or predict anything. It reports what public sources (WHO, PubMed, GenBank, DDBJ) say and labels its own hypotheses as hypotheses. For personal health concerns, consult a clinician or your local health authority.

## What it does

| Specialist | Handles | Data sources |
|---|---|---|
| `trip_planner` | Itineraries, destination comparison, health notices at the destination | GeoQuery, WHO Disease Outbreak News, web search |
| `health_researcher` | Outbreaks, possible contributing factors, biotechnology and genomics research data | WHO Disease Outbreak News, PubMed, GenBank (NCBI), DDBJ, GeoQuery, web search |
| `data_analyst` | Facts, comparisons and rankings from GeoQuery data | GeoQuery |

A router agent (`mode: "auto"`) picks the specialist. A client that already knows what it needs can send `mode: "trip" | "health" | "data"`, which skips the router and saves one model call per message.

### How health answers are built

For outbreak questions, the health specialist follows a fixed order:

1. **Official status** from WHO Disease Outbreak News, with dates and links.
2. **Sequence signals** from GenBank: record counts, a monthly submission trend and example accessions.
3. **Literature** from PubMed, using titles and abstract snippets.
4. **Research projects** from DDBJ when datasets are relevant.
5. **Hypotheses**, labelled as such. A hypothesis may cite a source only if that source's title or abstract states it. Anything from general knowledge is marked "general knowledge, not from retrieved sources".

Rules built into the prompt: never state a definitive cause, cite an identifier and date for every tool-derived claim, and say plainly when a tool returns nothing. Sequence counts measure what has been submitted to public databases, not how many people are ill, and a single GenBank record can be one contig of a larger genome.

These are instructions to a language model. Small free-tier models can still ignore them, so treat answers as leads to verify, not conclusions.

## Quick start

You need Python 3.10 or newer (3.12 recommended) and a free Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey). Create the key in a project **without billing**, so it stays on the free tier.

**macOS / Linux**

```bash
git clone https://github.com/Him97kr/GeoPilot.git
cd GeoPilot
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
# edit .env and set GOOGLE_API_KEY
python -m uvicorn geopilot.server:app --port 8080
```

**Windows (Command Prompt)**

```bat
git clone https://github.com/Him97kr/GeoPilot.git
cd GeoPilot
py -3.12 -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
copy .env.example .env
notepad .env
python -m uvicorn geopilot.server:app --port 8080
```

Then open <http://localhost:8080/docs> and try `POST /chat`:

```json
{ "message": "Tell me about India", "mode": "data" }
```

Leave `session_id` out (or `null`) to start a new conversation. The response returns one, and you can send it back to continue the same conversation.

### Check your setup

```bash
python scripts/check_model.py   # which Gemini models work with your key right now
python scripts/check_apis.py    # does each data source respond from your network?
```

Free-tier model availability and quotas change, and some older models are closed to new users. If chat replies with "can't reach my language model", run `check_model.py`, then set `GEOPILOT_MODEL` to a model it reports as `OK`. The real error is always in the server log (look for `primary model failed`).

### Run the tests

```bash
python -m pip install -r requirements-dev.txt
python -m pytest
```

The tests use mocked HTTP and a scripted model, so they need no network access or API key. One of them validates every GraphQL query the agent sends against the GeoQuery schema in `tests/geoquery_schema.graphql`. If you change the GeoQuery API schema, update that file and the tests will show which tool needs to change.

## Configuration

Set these in `.env` locally, or in your host's environment settings. See `.env.example`.

| Variable | Default | Purpose |
|---|---|---|
| `GOOGLE_API_KEY` | – | Gemini key (required) |
| `GOOGLE_GENAI_USE_VERTEXAI` | `FALSE` | Keep `FALSE` for AI Studio keys |
| `GEOPILOT_MODEL` | `gemini-3.5-flash-lite` | Model for all agents. Pick one your key can use |
| `GEOPILOT_MAX_OUTPUT_TOKENS` | `1200` | Cap on answer length |
| `GEOPILOT_TEMPERATURE` | `0.3` | Sampling temperature |
| `GEOPILOT_FALLBACK_MODEL` | empty | Optional [LiteLLM](https://docs.litellm.ai/) model used if the primary fails (needs `requirements-fallback.txt`) |
| `GEOQUERY_URL` | `https://geoquery.onrender.com/graphql` | GeoQuery GraphQL endpoint |
| `NCBI_EMAIL`, `NCBI_API_KEY` | empty | Recommended for NCBI. A key raises the limit from 3 to 10 requests per second |
| `NCBI_GEO_FIELD` | `All Fields` | Entrez field used to match countries in GenBank searches |
| `CORS_ORIGINS` | localhost dev origins | Comma-separated allowed browser origins |
| `GEOPILOT_API_TOKEN` | empty | Optional shared secret, sent as the `X-Api-Key` header |
| `RATE_LIMIT_PER_MIN` | `20` | Requests per minute per client IP |

## API

`POST /chat` returns the whole answer. `POST /chat/stream` streams it as Server-Sent Events. `GET /health` is a liveness check.

Request body:

```json
{
  "message": "What could be driving the cholera outbreak in Malawi?",
  "mode": "health",
  "session_id": null,
  "context": { "country": "Malawi", "page": "dashboard" }
}
```

| Field | Notes |
|---|---|
| `message` | 1 to 2000 characters |
| `mode` | `auto` (default), `trip`, `health` or `data` |
| `session_id` | Optional. Reuse the value returned by the first call to continue a conversation |
| `context` | Optional free-form object (selected country, current page, filters), passed to the agent |

`/chat` returns `{ session_id, mode, answer, tools_used, error }`. `/chat/stream` emits these events: `session`, `status` (which tool is running), `delta` (a text chunk), `final` and `error`.

```js
// Browser or extension: stream an answer
const res = await fetch(`${API}/chat/stream`, {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ message, mode: "health", session_id, context }),
});
const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
// Parse "event: x\ndata: {...}\n\n" blocks and append each delta's text to the UI.
// Render the text as plain text or sanitised Markdown, never as raw HTML.
```

Browser clients need their origin in `CORS_ORIGINS` (for example `https://him97kr.github.io` for GitHub Pages, origin only, without a path). A Chrome extension needs `chrome-extension://<extension-id>` there and the server URL in `host_permissions`. Never put the Gemini key in client code.

## Design for a free tier

- **Fewer model calls:** direct `mode` routing, narrow tools that return counts and short summaries instead of raw records, and a cap on answer length.
- **Caching:** each tool caches successful results (WHO 30 minutes, NCBI and DDBJ 1 hour, GeoQuery 6 hours).
- **Rate limiting:** a per-IP limit protects the model quota, and NCBI requests are spaced to stay under its limits.
- **Graceful failure:** tools never raise into the model loop. They return an error object, and the agent is told to report errors plainly. If the model call itself fails, the user gets a neutral message and the server log has the real error. An optional fallback model can take over.
- **Cold starts:** the GeoQuery API also runs on a free instance, so calls to it use a 45-second timeout.

## Project layout

```
geopilot/
  agents.py      router and three specialists
  prompts.py     agent instructions
  models.py      generation settings and model-failure handling
  runtime.py     sessions, tool-status events, streaming
  server.py      FastAPI app: /chat, /chat/stream, CORS, rate limit, optional API key
  tools/         geoquery.py  ncbi.py  ddbj.py  who.py
  cache.py  config.py  http.py
scripts/         check_model.py  check_apis.py  dump_schema.py
tests/           tool tests (mocked HTTP), GraphQL schema contract test, agent and API tests
Dockerfile  render.yaml  requirements*.txt  .env.example
```

## Limitations

- **Sessions are in memory.** They are lost on restart and shared by nothing. For persistence use ADK's `DatabaseSessionService`. For several instances, move the rate limiter to a shared store.
- **Rate limiting is a soft guard.** It keys on the client IP header, which a determined caller can vary. The free-tier key's own quota is the hard limit. A shared token in a browser extension is visible to anyone who unpacks it.
- **GeoQuery data limits.** COVID-19 figures are cumulative totals from disease.sh, not current activity. Outbreak lists come from matching country names in WHO report titles, so they can be incomplete or include loose matches.
- **Free-tier privacy.** Google may use content sent through unpaid Gemini API usage to improve its products. Don't send personal or sensitive information to a deployment that uses a free-tier key.
- **Model quality.** Small, fast models can misread sources or skip steps. Check cited identifiers (PMIDs, accessions, WHO links) before relying on a claim.

## Data sources

GeoPilot reads from these public services and is not affiliated with them. Please follow their terms of use.

- [GeoQuery API](https://github.com/Him97kr/geoquery) (country data, COVID-19 totals, outbreak mentions)
- [WHO Disease Outbreak News](https://www.who.int/emergencies/disease-outbreak-news)
- [NCBI E-utilities](https://www.ncbi.nlm.nih.gov/books/NBK25497/): PubMed and GenBank
- [DDBJ Search](https://ddbj.nig.ac.jp/search)
- Google Search grounding through Gemini, for current travel facts

## License

MIT. See [LICENSE](LICENSE).
