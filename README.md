# Wayfarer AI

**[Open the live demo](https://travel-agent-six-tau.vercel.app/)** · [Architecture](#multi-agent-architecture) · [Local setup](#local-setup) · [API](#api) · [Limitations](#known-limitations)

![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB)
![FastAPI](https://img.shields.io/badge/API-FastAPI-009688)
![LangGraph](https://img.shields.io/badge/Orchestration-LangGraph-1C3C3C)
![Next.js 16](https://img.shields.io/badge/Next.js-16-000000)
![TypeScript](https://img.shields.io/badge/Frontend-TypeScript-3178C6)

Wayfarer AI turns a travel brief into a day-by-day itinerary with flight options, accommodation suggestions and an estimated budget. A Next.js interface collects the trip constraints. A FastAPI backend uses LangGraph to plan the work, run independent searches concurrently and combine the results.

The application focuses on India and INR budgets. It helps travelers compare options. Booking and payment happen outside Wayfarer.

## Live demo

[travel-agent-six-tau.vercel.app](https://travel-agent-six-tau.vercel.app/)

For a sample trip, choose **Delhi (DEL) → Jaipur (JAI)**, future dates, one adult, Economy, Any Stops and an INR budget. Use synthetic details only. The demo shares process memory across requests and external providers may be unavailable.

## Application screenshots

The repository has no tracked UI screenshots yet. Preview the [trip form in the live demo](https://travel-agent-six-tau.vercel.app/) or inspect the [planner](frontend/src/components/HeroPlanner.tsx) and [results workspace](frontend/src/components/TripWorkspace.tsx).

## Key features

- **Trip form** — Choose the route, dates, passenger mix, cabin, stop preference and budget. The browser checks local travel dates and calculates trip duration.
- **Itinerary** — Review a daily plan alongside destination information, attractions and weather when available.
- **Flights** — Compare outbound and return options independently. The flight specialist ranks offers by price, duration, stops and overall value.
- **Hotels** — Search dated hotel offers or discover nearby properties when priced results are unavailable.
- **Budget** — Compare the estimated cost breakdown with the requested budget. Some categories use assumptions when quotes are missing.

## Multi-agent architecture

The coordinator runs a **cyclic state graph**. Each proposed plan contains a **directed acyclic graph of tasks**. This separation lets the coordinator revise a plan while keeping dependencies within each plan explicit.

```mermaid
flowchart TD
    UI["Next.js trip form"] -->|POST /api/v1/trips| API["FastAPI"]
    API --> C["Coordinator · request and memory"]
    C --> P["Planner subgraph"]
    P --> V{"Validate task graph"}
    V -->|Valid| S["Dependency scheduler"]
    V -->|Recoverable| P
    V -->|Cannot continue| R["Response agent"]
    S -->|Ready tasks| E["Execution subgraph"]
    E --> T["Registered travel tools"]
    E --> L["LLM reasoning"]
    T --> M["MCP servers and HTTP APIs"]
    M -->|Tool results| S
    L -->|Reasoning result| S
    S -->|Replan| P
    S -->|Complete or blocked| R
    R --> U["Update conversation memory"]
    U --> X["Trip extractor and in-memory trip store"]
    X --> W["Next.js results workspace"]
```

<details>
<summary>View the repository’s LangGraph node diagram</summary>

![LangGraph coordinator with planner and task execution subgraphs](graph.png)

</details>

### LangGraph orchestration and responsibilities

| Component | Responsibility |
| --- | --- |
| [Coordinator](app/agents/coordinator_agent.py) | Compiles the graph, supplies conversation context and routes work between planning, execution and response generation. |
| [Planner subgraph](app/agents/planner_subgraph.py) | Builds the prompt, queries the model and maps the result to tasks with arguments and dependencies. |
| [Validator and scheduler](app/agents/graph_nodes.py) | Check dependencies for missing references, self-links and cycles. Identify ready tasks and propagate failures to dependent work. |
| [Execution subgraph](app/agents/execution_subgraph.py) | Validates a task, dispatches it through the [executor router](app/agents/executor_router.py) and applies retry policy to eligible exceptions. |
| [Flight specialist](app/agents/flight/agent.py) | Selects a flight provider, normalizes offers, applies constraints and records outcomes for each direction. |
| [Response agent](app/agents/response_agent.py) | Uses the request and execution plan to compose the narrative itinerary. The [trip extractor](app/services/trip_extractor.py) separately builds the structured response. |

### End-to-end workflow

1. The [browser client](frontend/src/lib/api.ts) submits the form as JSON. FastAPI parses it with Pydantic and turns the fields into a travel brief.
2. The coordinator loads conversation context. The planner chooses from [six registered travel tools](app/registry/tool_registry.py) and an LLM reasoning path.
3. The scheduler uses LangGraph `Send` to dispatch independent tasks in parallel. Completed tasks return to the scheduler so dependent tasks can run.
4. The response agent writes the itinerary. The API extracts structured records, attaches timing data and caches the response under a trip ID.
5. Zustand holds the returned trip for the **Overview**, **Itinerary**, **Flights**, **Hotels** and **Budget** tabs.

## MCP integrations and provider priority

The [MCP manager](app/mcp/remote/manager.py) discovers tools over Streamable HTTP. The application also calls several APIs directly. A successful MCP connection confirms discovery only.

| Capability | First choice | Fallback and behavior |
| --- | --- | --- |
| Flights | Local Fli MCP server for Google Flights searches | A discovered OctoTrip flight search can handle unavailable, failed or unusable Fli results. A genuine empty search or recognized access or quota denial stops fallback. |
| Hotels | HasData Google Hotels MCP with a key and check-in and check-out dates | Geoapify Places provides property discovery. A listing alone does not establish availability or a nightly rate. |
| Attractions | Apify MCP with a configured token | Geoapify Places handles missing credentials, failed calls and empty parsed results. |
| Weather | WeatherAPI for location lookup, then Open-Meteo for forecasts | Open-Meteo also supports geocoding. Dates beyond the forecast window may use archived observations or regional estimates. |
| Routes | Geoapify geocoding and routing | Direct HTTP requests through the maps service. |
| Currency | Frankfurter | Direct exchange-rate lookup. |

**MAQAMI, TicketLens and OBO** are also configured for MCP discovery. The six registered travel tools do not define a default execution path through these servers.

## Technology stack

| Layer | Technologies |
| --- | --- |
| Web | Next.js 16, React 19, TypeScript, Tailwind CSS 4, Zustand, Recharts |
| API | Python 3.11+, FastAPI, Pydantic 2, Uvicorn |
| Orchestration | LangGraph, LangChain, Groq, in-memory checkpoints |
| Integration | FastMCP, LangChain MCP adapters, HTTPX, Requests |
| Development | uv, pnpm, pytest, ESLint |

See the [Python manifest](pyproject.toml) and [frontend manifest](frontend/package.json) for dependency constraints.

## Repository structure

Selected paths from the repository root.

```text
Travel_Agent/
├── app/
│   ├── main.py              FastAPI application and startup lifecycle
│   ├── agents/              Coordinator, subgraphs and specialist logic
│   ├── api/v1/              Trip, chat and health routes
│   ├── core/                Settings, model factory and observability
│   ├── mcp/                 Remote client, permissions and local server
│   ├── memory/              Conversation context
│   ├── prompts/             Model instructions
│   ├── registry/            Tool registry and executors
│   ├── schemas/             Typed plans, tasks and response models
│   ├── services/            Data services and trip extraction
│   └── tools/               Six planner-facing travel tools
├── fli/                     Bundled flight search library and MCP implementation
├── frontend/
│   ├── public/              Static assets
│   └── src/                 App Router, components, API client, store and types
├── tests/                   Python test suites
├── main.py                  Interactive CLI
├── run_query.py             Query runner
├── pyproject.toml           Python dependencies
└── uv.lock                  Locked Python environment
```

## Local setup

Use Python 3.11 or newer, [uv](https://docs.astral.sh/uv/), Node.js 22 and pnpm 10.15.1. The repository pins Python 3.11 for local development.

```bash
git clone https://github.com/kishormaity/Travel_Agent.git
cd Travel_Agent
uv sync --frozen
```

### Environment variables

Create `.env` in the repository root. Replace the placeholders with your own credentials. Leave unused optional variables unset.

```dotenv
GROQ_API_KEY=<groq-api-key>
GEOAPIFY_API_KEY=<geoapify-api-key>
WEATHER_API_KEY=<weatherapi-key>

# Optional MCP integrations
# HAS_DATA_API_KEY=<hasdata-api-key>
# APIFY_TOKEN=<apify-token>
```

| Variable | Purpose |
| --- | --- |
| `GROQ_API_KEY` | Authenticates the default model provider. Configure it before starting FastAPI because the chat module initializes a coordinator at import time. |
| `GEOAPIFY_API_KEY` | Enables geocoding, routing, hotel discovery and attraction fallback. |
| `WEATHER_API_KEY` | Enables WeatherAPI location lookup. |
| `HAS_DATA_API_KEY`, `APIFY_TOKEN` | Enable the respective primary hotel and attraction integrations. Check account limits before enabling them. |
| `REMOTE_MCP_ENABLED`, `REMOTE_MCP_TIMEOUT` | The MCP client defaults to enabled with a timeout setting of 10 seconds. |
| `FLI_MCP_URL`, `OCTOTRIP_MCP_URL`, `HASDATA_MCP_URL`, `APIFY_MCP_URL` | Optional endpoint overrides. The repository supplies defaults. |
| `MAQAMI_MCP_URL`, `TICKETLENS_MCP_URL`, `OBO_MCP_URL` | Additional discovery endpoints. Optional credentials are `MAQAMI_MCP_API_KEY`, `TICKETLENS_MCP_API_KEY` and `OBO_API_KEY`. |

**Model defaults.** [Settings](app/core/config.py) select Groq and `qwen/qwen3.8-27b`. The [model factory](app/core/llm.py) configures `openai/gpt-oss-120b` followed by `openai/gpt-oss-20b` as Groq fallbacks. Leave `LLM_PROVIDER`, `MODEL_PROVIDER`, `MODEL_NAME` and `GROQ_FALLBACK_MODELS` unset to use these defaults. The root `.env.example` contains a different `MODEL_NAME` override. Model access depends on the provider account.

Create `frontend/.env.local` with the public API origin, without the `/api/v1` suffix.

```dotenv
NEXT_PUBLIC_API_URL=http://127.0.0.1:8000
```

Keep provider credentials on the backend. Values prefixed with `NEXT_PUBLIC_` are visible to the browser.

### Start the application

In the first terminal, run the API from the repository root.

```bash
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Startup checks for the local Fli server on port 8001, attempts to launch it if needed and discovers configured MCP tools. This can contact external services. Check [liveness](http://127.0.0.1:8000/health) and inspect [provider status](http://127.0.0.1:8000/ready).

In a second terminal, start the frontend from the cloned repository.

```bash
cd frontend
pnpm install --frozen-lockfile
pnpm dev
```

Open [localhost:3000](http://localhost:3000). For a production frontend build, run `pnpm run build` in `frontend/`.

## API

[Interactive OpenAPI documentation](http://127.0.0.1:8000/docs) is available while the local API is running.

| Method | Path | Behavior |
| --- | --- | --- |
| GET, HEAD | `/` | Service metadata |
| GET, HEAD | `/health`, `/api/v1/health` | Process liveness |
| GET, HEAD | `/ready`, `/api/v1/ready` | MCP status snapshot under `checks.remote_mcp_servers` |
| POST | `/api/v1/trips` | Generate an itinerary from form fields |
| GET | `/api/v1/trips` | List summaries cached in this process |
| GET | `/api/v1/trips/{trip_id}` | Retrieve a cached trip or return HTTP 404 |
| POST | `/api/v1/chat` | Send a JSON `message` and optional `conversation_id` |
| GET | `/api/v1/chat/stream` | Stream server-sent events with `message` and optional `conversation_id` query parameters |

### Example trip request

The example uses synthetic details. Choose future dates before running it. **Submitting a trip can consume model and provider credits.**

```bash
curl -X POST http://127.0.0.1:8000/api/v1/trips \
  -H 'Content-Type: application/json' \
  -d '{
    "origin": "Delhi (DEL)",
    "destination": "Jaipur (JAI)",
    "trip_type": "roundtrip",
    "start_date": "2030-03-04",
    "end_date": "2030-03-07",
    "days": 4,
    "travelers": 1,
    "adults": 1,
    "children": 0,
    "infants": 0,
    "cabin_class": "ECONOMY",
    "max_stops": "ANY",
    "currency": "INR",
    "budget": 30000
  }'
```

The response includes `trip_id`, `itinerary_markdown`, `structured_data` and `latency`. Use `structured_data.flight_outcomes` to inspect each direction alongside `outbound_flights` and `return_flights`. A successful trip response can contain an unsuccessful flight search.

The trip form waits for a JSON response. The separate chat stream emits progress events, a final response or an error, and a `[DONE]` marker.

## Deployment architecture

| Component | Deployment | Configuration |
| --- | --- | --- |
| Web | Vercel, project root `frontend/` | Set `NEXT_PUBLIC_API_URL` to the Render origin before building. |
| API | Render, repository root | Start with `uvicorn app.main:app --host 0.0.0.0 --port "$PORT"` in the installed Python environment. |
| Fli MCP | Child process alongside the API | The default endpoint is `http://127.0.0.1:8001/mcp/`. Keep this port internal. |

The browser calls the API directly at [travel-ai-backend-ew6e.onrender.com](https://travel-ai-backend-ew6e.onrender.com/). The backend manages model calls, MCP connections and HTTP integrations. No database migration is needed for this version.

## Error handling and reliability

- **Planning** — Recoverable validation errors can return to the planner. The coordinator configures a replan limit and routes terminal outcomes to the responder.
- **Execution** — The [retry policy](app/agents/retry_policy.py) classifies exceptions and uses capped backoff with jitter. Independent tasks can still finish when another branch fails.
- **Flight results** — Each direction can report `FOUND`, `NOT_FOUND`, `FILTERED` or `ERROR`. Rejection reasons distinguish invalid prices, mismatched constraints and normalization failures. The Flights tab can show a single successful leg without presenting its fare as a round-trip total.
- **Health checks** — Inspect individual server entries in `/ready`. Its top-level status can remain `ready` when a provider is unavailable.

## Known limitations

- **Storage and privacy** — Trip records and LangGraph checkpoints live in process memory. Restarts clear them and separate workers do not share them. Trip endpoints lack per-user access controls. Avoid sensitive or identifying information.
- **Data quality** — Provider coverage varies. Budget calculations can estimate a missing return fare, weather can use historical averages, and Bengaluru attractions can come from a built-in list. Verify details before traveling.
- **Geography** — Some searches assume India, and parts of the interface display INR. International results may be incomplete.
- **External services** — Model access, discovery, usage limits and charges depend on third parties. Fli relies on an unofficial Google Flights interface. A displayed fare does not reserve a seat or guarantee the final price.

## Author

[**@kishormaity**](https://github.com/kishormaity) · [Travel_Agent on GitHub](https://github.com/kishormaity/Travel_Agent)
