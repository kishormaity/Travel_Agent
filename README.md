# Wayfarer AI

**Agentic AI Travel Planner with LangGraph, MCP, and Dependency-Aware Task Execution**

[![Python](https://img.shields.io/badge/Python-3.11%2B-blue.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688.svg)](https://fastapi.tiangolo.com/)
[![LangGraph](https://img.shields.io/badge/LangGraph-1.2%2B-orange.svg)](https://github.com/langchain-ai/langgraph)
[![Pydantic](https://img.shields.io/badge/Pydantic-v2-E92063.svg)](https://docs.pydantic.dev/)
[![Next.js](https://img.shields.io/badge/Next.js-16-black.svg)](https://nextjs.org/)
[![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

Wayfarer AI is an end-to-end travel-planning application that combines LLM-based reasoning with deterministic software engineering to generate structured, multi-day travel itineraries using external travel data. Rather than relying on a single-prompt chatbot, it decomposes user requests into a Directed Acyclic Graph (DAG) of tasks, validates dependencies before execution, dispatches independent tasks concurrently via LangGraph, integrates external providers through the Model Context Protocol (MCP) and REST APIs, and computes budgets and rankings deterministically.

---

## Table of Contents

- [Problem Statement](#problem-statement)
- [Key Engineering Features](#key-engineering-features)
- [System Architecture](#system-architecture)
- [LangGraph Orchestration Workflow](#langgraph-orchestration-workflow)
- [Model Context Protocol (MCP) Architecture](#model-context-protocol-mcp-architecture)
- [External Data Providers](#external-data-providers)
- [Core Algorithms and Engineering Decisions](#core-algorithms-and-engineering-decisions)
- [Backend Architecture](#backend-architecture)
- [Frontend Architecture](#frontend-architecture)
- [Memory and State Management](#memory-and-state-management)
- [Reliability and Error Handling](#reliability-and-error-handling)
- [Technology Stack](#technology-stack)
- [Repository Structure](#repository-structure)
- [Installation and Local Execution](#installation-and-local-execution)
- [Testing](#testing)
- [Limitations and Future Improvements](#limitations-and-future-improvements)

---

## Problem Statement

Traditional travel planning requires users to manually coordinate across disconnected platforms for flights, accommodations, attractions, weather forecasts, local routing, and expense estimation.

A basic single-prompt LLM chatbot is insufficient for this workflow because:
- **LLM Hallucinations:** Language models fabricate flight numbers, hotel prices, and arithmetic totals when not grounded in external data.
- **Volatile External Data:** Flight fares, schedules, and weather conditions change continuously and cannot be answered from static training weights.
- **Multi-Step Dependencies:** Planning requires respecting prerequisites (e.g., resolving destination coordinates before fetching weather or routing).
- **Sequential Bottlenecks:** Independent lookups (flights, hotels, attractions, weather) waste latency if executed serially.
- **Provider Failures:** External APIs and scrapers experience timeouts, rate limits (HTTP 429), and transient server errors (HTTP 5xx).
- **Deterministic Math:** Ranking trade-offs and multi-category budget breakdowns require exact arithmetic rather than probabilistic text generation.

Wayfarer AI addresses these challenges by pairing LangGraph-based task orchestration with deterministic validation, normalization, ranking, and budgeting modules.

---

## Key Engineering Features

### Agentic Orchestration
- **Hierarchical StateGraph:** A root `CoordinatorAgent` graph orchestrates a dedicated `planner_subgraph` and `execution_subgraph`.
- **Plan-and-Execute Pattern:** Separates upfront task decomposition from parallel tool execution and final response synthesis.
- **Dynamic `Send()` Dispatch:** Ready tasks with satisfied prerequisites are dispatched concurrently into isolated execution subgraphs.
- **State Reducers & Replanning:** Uses custom state reducers (`merge_tasks`) to reconcile parallel task outputs and supports conditional replanning when tasks fail.

### DAG Execution Engine
- **Pre-Execution Validation:** Runs Depth-First Search (DFS) cycle detection, self-dependency checks, and dependency existence checks before any external API call is made.
- **Dependency-Aware Scheduling:** Evaluates pending tasks against completed prerequisites and propagates failures to downstream dependents.
- **Acyclic Task Graph vs. Cyclic Orchestration:** The generated `ExecutionPlan` is strictly validated as a DAG, while the outer LangGraph orchestration graph intentionally contains execution and replanning cycles.

### LLM Engineering
- **Provider-Agnostic LLM Factory:** Centralized `get_llm()` factory built on LangChain's `init_chat_model` (supporting Groq, OpenAI, and Gemini via environment configuration).
- **Schema-Guided JSON Planning:** Prompts guide the LLM to emit structured JSON execution plans, which are parsed and validated against Pydantic v2 schemas (`ExecutionPlan`, `Task`).
- **Same-Provider Model Fallback:** Configured with LangChain `.with_fallbacks()` across Groq-hosted models (`GROQ_FALLBACK_MODELS`) when rate limits or transient errors occur.
- **Context Summarization:** `ConversationMemory` maintains message history and generates incremental summaries to bound context size.

---

## System Architecture

```mermaid
flowchart TD
    User([User]) --> Frontend["Next.js Frontend (React / TypeScript / Zustand)"]
    Frontend -->|HTTP POST / GET| API["FastAPI REST API (Uvicorn ASGI)"]
    API -->|Threadpool Offload| Coord["CoordinatorAgent (LangGraph StateGraph)"]

    Coord <--> Mem["ConversationMemory & MemorySaver Checkpointer"]
    Coord --> Planner["Planner Subgraph (LLM + Schema-Guided JSON)"]
    Planner -->|ExecutionPlan| Validator["DAG Validator (DFS Cycle Detection)"]

    Validator -->|Invalid DAG| Planner
    Validator -->|Valid DAG| Scheduler["Dependency Scheduler"]

    Scheduler -->|Dynamic Send| Exec["Execution Subgraph"]
    Exec --> Router["ExecutorRouter"]

    Router -->|Registered Tool| ToolExec["ToolExecutor (app/tools/*)"]
    Router -->|Unmapped Task| LLMExec["LLMExecutor (Fallback Reasoning)"]

    ToolExec --> Workers["Specialist Workers (FlightAgent, Services)"]
    Workers --> MCP["MCP Integrations (Fli, HasData, OctoTrip, Apify)"]
    Workers --> REST["REST Services (Geoapify, Open-Meteo, Frankfurter)"]

    Exec -->|State Delta| Scheduler
    Scheduler -->|Retry / Replan| Planner
    Scheduler -->|All Tasks Done| Responder["ResponseAgent (Itinerary Synthesis)"]

    Responder --> Extractor["Structured Trip Extractor (trip_extractor.py)"]
    Extractor --> Budget["Deterministic 6-Category Budget Engine"]
    Budget --> API
    API -->|TripResponse / ChatApiResponse| Frontend
```

---

## LangGraph Orchestration Workflow

The root `CoordinatorAgent` (`app/agents/coordinator_agent.py`) compiles a `StateGraph` over `TravelAgentState` with the following node transitions:

```mermaid
flowchart TD
    START((START)) --> user_request
    user_request --> load_memory
    load_memory --> planner["planner (Planner Subgraph)"]
    planner --> plan_validator

    plan_validator -->|Valid DAG| scheduler
    plan_validator -->|Invalid / Cycle Detected| planner

    scheduler -->|Ready Tasks via Send| execute_task["execute_task (Execution Subgraph)"]
    execute_task -->|Task Result / State Delta| scheduler

    scheduler -->|Task Failed & Replan Allowed| planner
    scheduler -->|All Tasks Complete / Replan Limit| responder

    responder --> update_memory
    update_memory --> END((END))
```

- **Execution Subgraph (`app/agents/execution_subgraph.py`):** Wraps each dispatched task with argument validation, `ExecutorRouter` invocation, and `RetryPolicy` exponential backoff with jitter for retryable exceptions.

---

## Model Context Protocol (MCP) Architecture

Wayfarer AI acts as an **MCP Host**, connecting to both a local MCP server and hosted remote MCP servers via `langchain-mcp-adapters` (`MultiServerMCPClient`) over **Streamable HTTP** transport.

- **Centralized Management:** `RemoteMCPClientManager` (`app/mcp/remote/manager.py`) handles startup tool discovery, tool caching, and execution.
- **Domain-Level Tool Catalog:** Rather than exposing every raw remote MCP tool directly to the LLM planner, Wayfarer exposes a concise catalog of domain tools (`search_flights`, `search_hotels`, `search_places`, `get_weather_forecast`, `get_current_weather`, `get_travel_route`, `convert_currency`). Specialist workers map domain arguments to provider-specific MCP schemas and normalize responses.
- **Security & Guardrails:** `app/mcp/remote/permissions.py` defines agent-level tool allowlists (`is_remote_tool_permitted`) and human-confirmation checks (`requires_human_confirmation`) for sensitive operations.

### Configured MCP Servers

| Provider | Transport / Hosting | Role in Wayfarer AI | Status |
| :--- | :--- | :--- | :--- |
| **Fli MCP** (`fli_server.py`) | Local Subprocess (FastMCP, Port 8001) | Google Flights retrieval & date fare calendar | **Actively Invoked (Primary)** |
| **OctoTrip MCP** | Remote Streamable HTTP | Flight search fallback when Fli is unavailable | **Configured Fallback** |
| **HasData MCP** | Remote Streamable HTTP | Google Hotels property & rate retrieval | **Actively Invoked (Primary)** |
| **Apify MCP** | Remote Streamable HTTP | City tourism attractions discovery | **Configured / Optional** |
| **OneBookingOnline (OBO)** | Remote Streamable HTTP | Additional travel booking capabilities | **Configured / Unused by Planner** |
| **MAQAMI** | Remote Streamable HTTP | Additional travel capabilities | **Configured / Unused by Planner** |
| **TicketLens** | Remote Streamable HTTP | Event & experience capabilities | **Configured / Unused by Planner** |

---

## External Data Providers

| Travel Capability | Primary Provider | Fallback Provider | Integration Mechanism | Important Limitations |
| :--- | :--- | :--- | :--- | :--- |
| **Flights** | Fli MCP (Google Flights) | OctoTrip MCP | Local FastMCP / Remote MCP | Round-trip legs are searched sequentially; no live booking execution. |
| **Hotels** | HasData MCP (Google Hotels) | Geoapify Places | Remote MCP / REST API | Geoapify fallback returns property metadata only (`live_rates_available: False`), not live room prices. |
| **Attractions** | Geoapify Places | Apify MCP / Bengaluru Fallback | REST API / Remote MCP | Uses rule-based fame scoring; Bengaluru has a 16-item hardcoded fallback if empty. |
| **Weather** | Open-Meteo (16-Day) / WeatherAPI | Open-Meteo Climate Archive | REST API | Dates >16 days out use prior-year historical climate data tagged as seasonal forecast, not live predictions. |
| **Geocoding** | Local Canonical Registry | Geoapify Geocoding | In-memory Dict / REST API | Canonical registry covers key Indian hubs; other locations require Geoapify. |
| **Routing** | Geoapify Routing | None (3,000-km Sanity Gate) | REST API | Rejects transoceanic driving routes (>3,000 km straight-line) before API dispatch. |
| **Currency** | Frankfurter API | None | REST API | Uses ECB daily reference rates, not live tick forex; same-currency conversion is not short-circuited. |

---

## Core Algorithms and Engineering Decisions

### 1. DFS Cycle Detection (`app/agents/graph_nodes.py`)
- **What it does:** Validates the planner's `ExecutionPlan` before execution by checking for self-dependencies, missing target task IDs, and circular prerequisites using Depth-First Search with 3-state visitation tracking.
- **Complexity:** $O(V + E)$ time and $O(V)$ auxiliary space, where $V$ is the number of tasks and $E$ is the number of dependency edges.

### 2. Multi-Criteria Flight Ranking (`app/agents/flight/normalizer.py`)
- **What it does:** Ranks normalized flight offers across four dimensions: `cheapest`, `fastest`, `fewest_stops`, and `best_value`.
- **Scoring Formula:**
  $$\text{Best Value Score} = 0.55 \cdot p_{\text{norm}} + 0.30 \cdot d_{\text{norm}} + 0.15 \cdot \text{total\_stops}$$
  where $p_{\text{norm}}$ and $d_{\text{norm}}$ are min-max normalized price and duration values. Lower scores indicate better overall value.
- **Complexity & Limitations:** $O(n \log n)$ sorting complexity. Uses fixed heuristic weights rather than a trained ML model, making it sensitive to extreme price/duration outliers.

### 3. Attraction Fame Scoring and Deduplication (`app/services/places_service.py`)
- **What it does:** Filters out non-tourist noise (e.g., roundabouts, offices) via a keyword blacklist, computes an additive fame score (`+60` Wikipedia/Wikidata, `+50` fort/palace/mahal, `+35` museum/lake, `+25` temple/monument, `+20` heritage/historic), and deduplicates variants (e.g., *Amer Fort* vs. *Amber Fort*, *Hawa Mahal* vs. *Palace of the Winds*) using a normalized root-key hash map retaining the highest-scoring entry.
- **Limitation:** Qualified landmarks are assigned a uniform synthetic `5.0 / 5` display rating rather than external user-review scores.

### 4. Haversine Distance & Sanity Gate (`app/services/maps_service.py`)
- **What it does:** Computes great-circle distance ($R = 6371.0\text{ km}$) in $O(1)$ time to reject geographically impossible driving routes (e.g., `straight_line_km > 3000.0`) before calling Geoapify. Road-network routing itself is delegated to Geoapify rather than computed locally with Dijkstra or $A^*$.

### 5. Airport and Location Normalization (`app/services/request_normalizer.py`)
- **What it does:** Resolves city names, historical spellings (e.g., *Bombay* $\to$ `BOM`, *Calcutta* $\to$ `CCU`), co-terminal airports (`BKK`/`DMK`, `JFK`/`EWR`/`LGA`), and known LLM hallucinations (e.g., `UDI` $\to$ `UDR` for Udaipur) in $O(1)$ time using in-memory dictionaries.

### 6. Deterministic Six-Category Budget Engine (`app/services/trip_extractor.py`)
- **What it does:** Computes a transparent, verifiable budget across six categories: **Flights**, **Hotels**, **Cab & Local Transit**, **Food & Dining**, **Sightseeing & Entry Tickets**, and **Buffer / Miscellaneous & Taxes**. Uses verified provider fares/rates when available and deterministic baseline estimates when providers return no pricing.
- **Round-Trip Flight Retrieval:** Outbound and return legs are queried and sorted independently ($O(m \log m + n \log n)$) rather than generating an $O(m \times n)$ Cartesian product.

---

## Backend Architecture

The backend is built with **FastAPI** (`app/main.py`) running on **Uvicorn** (ASGI):
- **Lifespan Management:** `@asynccontextmanager def lifespan` auto-starts the local Fli MCP subprocess on port `8001`, initializes `RemoteMCPClientManager`, and cleans up connections/subprocesses on shutdown.
- **Threadpool Offloading:** Synchronous `CoordinatorAgent.run_full()` calls are offloaded via `loop.run_in_executor(None, ...)` inside `async def` endpoints (`POST /api/v1/trips`, `GET /api/v1/chat/stream`) or handled by FastAPI's worker threadpool (`POST /api/v1/chat`) to avoid blocking the ASGI event loop.
- **Observability:** `LatencyProfiler` records per-phase and per-tool execution times; `loguru` provides structured console logging; a global exception handler catches unhandled errors.

### Registered API Endpoints

| Method | Path | Request Schema | Response Schema | Description |
| :--- | :--- | :--- | :--- | :--- |
| `GET`, `HEAD` | `/` | — | JSON Dict | Root service status |
| `GET`, `HEAD` | `/health`, `/api/v1/health` | — | JSON Dict | Liveness probe |
| `GET`, `HEAD` | `/ready`, `/api/v1/ready` | — | JSON Dict | Readiness probe checking Remote MCP health |
| `POST` | `/api/v1/trips` | `CreateTripRequest` | `TripResponse` | Generates full itinerary, structured data, and budget |
| `GET` | `/api/v1/trips` | — | `List[Dict]` | Lists cached trips from `TRIP_STORE` |
| `GET` | `/api/v1/trips/{trip_id}` | — | `TripResponse` | Retrieves a generated trip by ID (404 if missing) |
| `POST` | `/api/v1/chat` | `ChatApiRequest` | `ChatApiResponse` | Conversational travel planning endpoint |
| `GET` | `/api/v1/chat/stream` | Query (`message`, `conversation_id`) | `text/event-stream` | SSE stream emitting `ProgressEvent` updates and final response |

<details>
<summary>Illustrative Request & Response Example (<code>POST /api/v1/trips</code>)</summary>

**Request:**
```json
{
  "destination": "Jaipur",
  "origin": "Delhi (DEL)",
  "budget": 35000,
  "currency": "INR",
  "start_date": "2027-01-10",
  "end_date": "2027-01-12",
  "days": 3,
  "travelers": 2,
  "adults": 2
}
```

**Illustrative Response (`200 OK`):**
```json
{
  "trip_id": "trip-a1b2c3d4",
  "destination": "Jaipur",
  "origin": "Delhi (DEL)",
  "budget": 35000.0,
  "currency": "INR",
  "days": 3,
  "travelers": 2,
  "status": "Verified Plan",
  "itinerary_markdown": "# 3-Day Jaipur Itinerary...",
  "structured_data": {
    "destinations": ["Jaipur"],
    "budget_breakdown": {
      "estimated_total": 34200,
      "is_within_budget": true
    }
  }
}
```
</details>

---

## Frontend Architecture

The frontend (`frontend/`) is a **Next.js 16** application using **React 19**, **TypeScript**, **Tailwind CSS v4**, **Zustand** for client state management, **Recharts** for budget visualizations, and **Lucide React** for icons.

- **Core Views:** Structured trip-planning form (`HeroPlanner.tsx`), conversational chat interface, flight and hotel comparison cards, day-by-day itinerary timeline, and interactive 6-category budget breakdown.
- **Note on Streaming:** While the backend exposes an SSE endpoint (`GET /api/v1/chat/stream`), the current frontend primarily interacts with the REST `POST` endpoints.

---

## Memory and State Management

- **Conversation History:** `ConversationMemory` (`app/memory/conversation_memory.py`) wraps LangChain's `InMemoryChatMessageHistory` and maintains incremental conversation summaries.
- **Execution State & Checkpointing:** LangGraph's `MemorySaver` (`app/agents/checkpoint_provider.py`) provides process-local, in-memory state checkpointing.
- **Trip Storage:** Generated trips are stored in a process-local dictionary (`TRIP_STORE` in `app/api/v1/endpoints/trips.py`).
- **Grounding Model:** Wayfarer AI grounds LLM responses via **real-time tool-based retrieval** rather than vector-database RAG. (Legacy Qdrant/embedding settings exist in `app/core/config.py` and `app/core/embeddings.py` but are inactive.)

---

## Reliability and Error Handling

- **Retry Policy (`app/agents/retry_policy.py`):** Classifies transient failures (HTTP 429, 5xx, network timeouts) and retries with exponential backoff and jitter.
- **Provider Fallback:** Automatic fallback from Fli MCP to OctoTrip for flights, and from HasData MCP to Geoapify Places for hotels.
- **Replanning:** Failed tasks propagate to the scheduler, which can trigger the planner subgraph to revise the execution plan up to `max_replan_attempts` (default: 3).
- **Graceful Degradation:** When external providers return partial or empty results, the deterministic extractor and budget engine synthesize a complete response using clearly labeled fallback estimates.

---

## Technology Stack

| Layer | Technology | Purpose |
| :--- | :--- | :--- |
| **Language** | Python 3.11+ | Core backend runtime |
| **API Framework** | FastAPI, Uvicorn | REST API, ASGI server, SSE streaming |
| **Orchestration** | LangGraph, LangChain | Hierarchical StateGraph, subgraphs, dynamic `Send()` |
| **LLM Providers** | Groq (configurable via `MODEL_NAME`) | Task planning, preference extraction, response synthesis |
| **Tool Protocol** | MCP SDK (`<2.0`), FastMCP (`<4.0`), `langchain-mcp-adapters` | Local & remote MCP tool discovery and invocation |
| **Validation** | Pydantic v2 | Request/response schemas and config management |
| **HTTP & Scraping** | HTTPX, `requests`, `curl-cffi` | External REST clients and Fli Google Flights transport |
| **Frontend** | Next.js 16, React 19, TypeScript, Tailwind CSS v4 | Interactive web UI |
| **State & Charts** | Zustand, Recharts, Lucide React | Client state management and budget visualization |
| **Logging & Testing** | Loguru, pytest, `pytest-asyncio`, `uv` | Structured logging, testing, and package management |

---

## Repository Structure

```text
travel-ai/
├── app/
│   ├── main.py                     # FastAPI app bootstrap, lifespan, CORS, exception handler
│   ├── config.py                   # Configuration re-exports
│   ├── agents/                     # LangGraph Coordinator, subgraphs, nodes, specialist workers
│   │   ├── coordinator_agent.py
│   │   ├── planner_subgraph.py
│   │   ├── execution_subgraph.py
│   │   ├── graph_nodes.py
│   │   ├── flight/                 # FlightAgent & 4-D normalizer/ranker
│   │   └── accommodation/          # HasData hotel normalizer
│   ├── api/v1/endpoints/           # REST endpoints (trips.py, chat.py, health.py)
│   ├── core/                       # Config, LLM factory, LatencyProfiler, observability
│   ├── mcp/                        # RemoteMCPClientManager, permissions, local fli_server.py
│   ├── memory/                     # ConversationMemory
│   ├── prompts/                    # Planner, execution, and response prompt templates
│   ├── registry/                   # ToolRegistry, ToolExecutor, LLMExecutor
│   ├── schemas/                    # Pydantic v2 models (API, planner, flight, ToolResult)
│   ├── services/                   # Geoapify, Open-Meteo, Frankfurter, trip_extractor, normalizer
│   └── tools/                      # LangChain @tool wrappers
├── frontend/                       # Next.js 16 + TypeScript + Tailwind CSS application
├── tests/                          # pytest unit and integration test suite
├── main.py                         # Interactive CLI entry point
├── pyproject.toml                  # Python dependencies & pytest config
├── uv.lock                         # Locked dependency graph
└── .env.example                    # Environment variable template
```

---

## Installation and Local Execution

### Prerequisites
- **Python 3.11+**
- **[uv](https://github.com/astral-sh/uv)** (recommended) or `pip`
- **Node.js 20+** and **pnpm** (for the frontend)

### 1. Clone the Repository
```bash
git clone https://github.com/kishormaity/Travel_Agent.git
cd Travel_Agent
```

### 2. Backend Setup
```bash
# Install Python dependencies
uv sync

# Configure environment variables
cp .env.example .env
```

Edit `.env` with your API keys:
```ini
GROQ_API_KEY=your_groq_api_key
GEOAPIFY_API_KEY=your_geoapify_api_key
WEATHER_API_KEY=your_weatherapi_key
# Optional remote MCP keys (fallbacks activate if omitted)
HASDATA_API_KEY=your_hasdata_api_key
```

Start the FastAPI backend (auto-starts the local Fli MCP server on port `8001`):
```bash
uv run uvicorn app.main:app --reload --port 8000
```
The API will be available at `http://127.0.0.1:8000` (interactive Swagger docs at `/docs`).

*(Optional)* Run the interactive CLI mode:
```bash
uv run python main.py
```

### 3. Frontend Setup
```bash
cd frontend
pnpm install
pnpm dev
```
The frontend will be available at `http://localhost:3000`.

---

## Testing

The `tests/` directory includes unit and integration tests covering DAG validation, task scheduling, state reconciliation, retry policies, flight normalization, geographic sanity checks, budget calculation, and API endpoints.

Run the test suite with:
```bash
uv run pytest
```

*Note:* Some tests (such as `test_get_trip_default` in `tests/test_api_endpoints.py`) expect pre-populated state in `TRIP_STORE` and may fail against a fresh in-memory store, while integration tests that hit external services require network access.

---

## Limitations and Future Improvements

- **Session-Isolated Memory:** `ConversationMemory` is currently shared on the `CoordinatorAgent` instance; isolating memory per `thread_id` / user session is a priority improvement.
- **Persistent Storage:** `TRIP_STORE` and `MemorySaver` are process-local and in-memory; migrating to PostgreSQL/Redis will enable durable trip persistence.
- **Authentication & CORS Hardening:** Adding user authentication, resource ownership checks, and restricting wildcard CORS origins for production deployments.
- **Frontend SSE Integration:** Connecting the Next.js UI to `GET /api/v1/chat/stream` to display real-time `ProgressEvent` updates.
- **Geographic Itinerary Optimization:** Replacing index-based attraction chunking with distance-aware clustering or TSP-style route ordering.
