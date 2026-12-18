# H04 | Proposed Phase I acceptance checklist

No approval to provision, migrate, deploy or exercise live services is implied. Follow H02 and H03 first. Record the release SHA, image digest, migration revision, operator and rollback target. Each unchecked item requires verification.

## Configuration for one instance

- [ ] Configure the Vercel frontend project with root frontend, frozen pnpm lock and only NEXT_PUBLIC_API_URL=https://wayfarer-api.example.com at build time. Rebuild for endpoint changes. Substitute the real domains in both projects. Restrict previews to a separate backend.
- [ ] Put backend-only values in Render runtime secrets. Use a random session signing secret of at least 32 bytes. Do not reuse it across environments. Owner reported prior password rotation. Confirm current secret versions privately. Disable tracing and inspect logs for redaction.
- [ ] Confirm the intended H model order. Omission of the two model overrides selects the source defaults in H03.

~~~dotenv
WAYFARER_ENV=production
WAYFARER_ORIGINS=https://wayfarer.example.com
WAYFARER_SESSION_SECRET=<random-secret>
WAYFARER_DATABASE_URL=postgresql+psycopg://<role>:<url-encoded-password>@<direct-host>:5432/<database>?sslmode=verify-full&sslrootcert=system
WAYFARER_MAX_EXECUTIONS=2
WAYFARER_EXECUTION_SECONDS=90
WAYFARER_SESSIONS_PER_MINUTE=30
WAYFARER_REQUESTS_PER_MINUTE=30
WAYFARER_SESSION_TTL=3600
WAYFARER_MAX_SESSIONS=256
WAYFARER_MAX_CONVERSATIONS=8
WAYFARER_MODEL_ATTEMPTS_PER_MINUTE=30
WAYFARER_TRAVEL_ATTEMPTS_PER_MINUTE=90
LLM_PROVIDER=groq
MODEL_NAME=openai/gpt-oss-120b
GROQ_FALLBACK_MODELS=openai/gpt-oss-20b,qwen/qwen3.8-27b
GROQ_API_KEY=<backend-secret>
LANGSMITH_TRACING=false
REMOTE_MCP_ENABLED=true
REMOTE_MCP_TIMEOUT=10
WAYFARER_DISABLED_PROVIDERS=fli,octotrip,hasdata,geoapify,apify,obo,maqami,ticketlens,weatherapi,openmeteo,currency
FLI_MCP_URL=http://127.0.0.1:8001/mcp/
FLI_HEALTH_URL=http://127.0.0.1:8001/health
~~~

- [ ] The disabled list is an explicit staging hold. Remove individual names only after approval and restart. Empty means current defaults. Reject unknown names. Keep public ingress closed during staging. The hold excludes travel traffic, and Groq still requires independent isolation. REMOTE_MCP_ENABLED alone controls MCP connections, leaving direct HTTP paths and local child startup separate.
- [ ] Configure GEOAPIFY_API_KEY, WEATHER_API_KEY, HAS_DATA_API_KEY, APIFY_TOKEN for authorized integrations only. OBO_API_KEY, MAQAMI_MCP_API_KEY and TICKETLENS_MCP_API_KEY are optional per contract. Keep default URLs. Confirm discovery and alias allowlists without exposing credentials. Preserve Fli then OctoTrip, HasData then Geoapify, Apify then Geoapify. All other MCPs stay outside automatic execution.
- [ ] Verify [Render sizing](https://render.com/hosting/docker) against actual RSS including child, CPU and warm/cold latency. Start sizing tests with one CPU and 2 GB on a single instance. [Free sleep](https://render.com/docs/free) can delay connections. Confirm [Vercel plan eligibility](https://vercel.com/pricing), [Neon compute/storage](https://neon.com/pricing), Render bandwidth and provider budgets before spending. Set provider-side alerts and hard limits where available. Confirm the process window resets on restart. No shared billing ceiling.

## Storage and startup

- [ ] Obtain separate read-only approval for the direct Neon host, target database, role and region. Confirm version, empty target or compatible f001, ownership, search path, connection headroom and TLS metadata only. No user data inspection. Test [certificate and hostname validation](https://neon.com/docs/connect/connect-securely) with the image CA trust store and negative hostname test on an isolated fixture. If system roots are unsupported mount a trusted CA bundle. Keep verify-full.
- [ ] Confirm an approved backup and tested restore path first. Under separate write approval use a single migration job with a scoped migration role, direct connection and no concurrent deployment. Run alembic current, review the f001 revision source and rehearse on disposable storage, apply alembic upgrade head only on the approved compatible target and verify alembic current returns f001. Stop on unknown revision or schema drift. Switch back to limited runtime privileges. No startup migration.
- [ ] Measure cold wake before promotion. Four pooled connections, no overflow, pre-ping and four-second checkout/connect settings. Allow headroom for migration and redeploy overlap. Startup verification may fail while storage wakes. Use bounded rollout retry and keep last healthy release until confirmed. Monitor compute activation from probes.
- [ ] One Docker Uvicorn worker on Render PORT. Verify UID 10001, loopback-only child, no embedded secrets and runtime controls. Test [health checks](https://render.com/docs/health-checks) against /ready within five seconds. Expect healthy /health independently, /ready 503 on critical storage failure and 200 with degraded true for optional outages. Verify shutdown grace against actual platform termination limits.

## Smoke tests and rollback

- [ ] Start with disposable fixtures and no external access. Validate exact HTTPS origin preflight for Authorization and Content-Type, GET/POST/DELETE and exposed X-Request-ID. Reject arbitrary origins. No credentials flag or wildcard. Browser calls POST /api/v1/session then POST /api/v1/chat/stream directly using fetch, Authorization Bearer in memory and JSON body. Verify event-stream headers, progressive delivery, a single terminal event and [DONE], disconnect behavior, 409 busy, 429 limits and 504 deadlines. Do not retry writes automatically.
- [ ] Test two synthetic identities, saved revisions, restart, ownership denial and expiry. Require specific approval for cloud writes. Verify real proxy flushing, redaction and cancellation. Keep tokens out of query strings, analytics, screenshots and browser persistence.
- [ ] With separate approvals run H03 planner and provider requests individually. Stop on wrong destination, unsupported price, throttling, unexpected charge or missing authorization. Enable only cleared providers. Verify fallback with synthetic failures and no real transactions. Open limited traffic only after hosted CI, resource and cost sign-off.
- [ ] On failure close ingress, disable implicated providers and drain active jobs. Restore previous compatible Render digest, backend configuration and Vercel deployment together. Verify f001 compatibility, TLS, readiness, session ownership and SSE before reopening. Avoid blind schema downgrade. If data repair is required keep writes paused and seek explicit restore approval. Revoke exposed secrets and account for session invalidation.
