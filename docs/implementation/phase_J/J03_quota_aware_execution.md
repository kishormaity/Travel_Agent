# J03 quota aware execution

## Process-local reservations

app/core/provider_limits.py shares one monotonic window and credit counter per provider across threads, protected by a lock. Existing model/travel attempt limits and graph capacity remain. WAYFARER_PLAN_CALLS caps request-scoped reservations (default 30, range 1 through 100). Per-plan counters and exhaustion event are shared through worker contexts. Charge before model attempts, discovery, MCP invocation, REST, dataset fetches, polling and matrix calls. Includes application retries. Does not observe provider-internal calls or billing.

WAYFARER_PROVIDER_LIMITS is a JSON dictionary. Example shape only, no entitlement implied.

~~~json
{"geoapify":{"rpm":30,"credits":60,"cost":1}}
~~~

Each rule requires three positive integers. Credits persist for this process lifetime. The operator must establish a conservative remaining allowance and worst-case unit cost before startup. Missing production rules fail closed. This means a production process without an approved configuration cannot run provider-backed planning. In development, application requests require rules for HasData and Apify. Other development defaults support offline fixtures. Explicit production limits must be set for groq, fli, octotrip, geoapify, weatherapi, openmeteo, currency and each authorized MCP name as applicable. Model attempts use a shared Groq ceiling of ten per minute in managed requests. This does not meter actual Groq tokens or daily organization usage.

Geoapify limits five starts per rolling second and charges per requested place page or matrix cell. HasData uses a floor of ten units. Costs remain configurable upper-bound reservations. Account for distance and surcharges in the operator policy. No automatic top-ups. A provider 429 observed by the application sets a shared stop event. Later reservations are denied with sanitized 429. Standalone legacy retry classification is retained. Already running calls may finish. Production transport wrappers that hide HTTP status can only be treated as opaque failures.

Restart, multiple workers and other clients can invalidate local balances. No durable billing guarantee. Reconfirm safe headroom before restart, use provider-side caps and keep unknown-cost services out of live use.
