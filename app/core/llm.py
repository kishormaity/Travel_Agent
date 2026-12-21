from app.core import operations as ops
"""Bounded model calls. Never retain prompt or completion bodies in telemetry."""
from contextvars import ContextVar
from time import perf_counter
from uuid import uuid4

from langchain.chat_models import init_chat_model
from app.core.config import settings

FALLBACK_MODELS = settings.groq_fallback_models
TRACE = ContextVar("model_trace", default=None)
LIMITS = {"planner":4096, "replanner":4096, "preferences":768, "memory":1500,
          "reasoning":1024, "recommendation":512}
JSON_MODE = {"openai/gpt-oss-120b", "openai/gpt-oss-20b"}


def transient(error):
    code = getattr(error, "status_code", None)
    if isinstance(code, int):
        return code in (408,429) or 500 <= code < 600
    return isinstance(error, (TimeoutError, ConnectionError)) or type(error).__name__ in {
        "APITimeoutError", "APIConnectionError", "RateLimitError"}


def estimate(prompt):
    items = [prompt] if isinstance(prompt,str) else prompt
    return 64 + sum(32 + len((p if isinstance(p,str) else p.content).encode()) for p in items)


class Models:
    def __init__(self, provider, clients):
        self.provider, self.clients = provider, clients

    def bind_tools(self, tools):
        return Models(self.provider, [(name, client.bind_tools(tools)) for name,client in self.clients])

    def invoke(self, prompt):
        return call(self, "reasoning", prompt)


def call(client, purpose, prompt):
    size, limit = estimate(prompt), LIMITS[purpose]
    if size + limit > 48000:
        raise ValueError("Model input exceeds context budget")
    trace = TRACE.get()
    logical = uuid4().hex
    managed = isinstance(client, Models)
    provider = client.provider if managed else None
    choices = client.clients if managed else [(None,client)]
    for index, (name, model) in enumerate(choices):
        timeout = ops.remaining(45)
        planner = purpose in ("planner","replanner")
        native = (planner or purpose == "preferences") and provider == "groq" and name in JSON_MODE
        strategy = ("json_object" if native else "prompt_json") if planner or purpose == "preferences" else "prompt"
        event = dict(logical_id=logical, purpose=purpose, provider=provider, model=name, attempt=index+1,
                     fallback=index>0, strategy=strategy, estimated_input=size, output_limit=limit,
                     input_tokens=None, output_tokens=None, total_tokens=None, outcome="error")
        from app.core.provider_limits import limits, stop, usage as plan_usage
        if (flag := ops.quota_event.get()) is not None and flag.is_set():
            stop("shared_stop", provider)
        try:
            limits.reserve(provider or "model")
            ops.attempts.charge("model")
        except ops.QuotaExceeded as exc:
            stage = "missing_model_allowance" if limits.production and provider not in limits.config else "model_quota"
            ops.diagnose(stage, exc)
            raise
        start = perf_counter()
        try:
            kwargs = {"max_tokens":limit} if managed else {}
            if managed and provider in ("groq","openai"):
                kwargs["timeout"] = timeout
            ops.record("model_attempt")
            if native:
                kwargs["response_format"] = {"type":"json_object"}
            response = model.invoke(prompt, **kwargs)
            meta = getattr(response,"response_metadata",None)
            meta = meta if isinstance(meta,dict) else {}
            actual = meta.get("model_name") or meta.get("model")
            if isinstance(actual,str):
                event["model"] = actual[:100]
            usage = getattr(response,"usage_metadata",None) or meta.get("token_usage")
            if isinstance(usage,dict):
                for key, alias in (("input_tokens","prompt_tokens"),("output_tokens","completion_tokens"),
                                   ("total_tokens","total_tokens")):
                    value = usage.get(key,usage.get(alias))
                    if type(value) is int and value >= 0:
                        event[key] = value
            event["outcome"] = "success"
            return response
        except Exception as error:
            code = getattr(error, "status_code", None)
            in_plan = plan_usage.get() is not None
            if in_plan and code == 429:
                ops.diagnose(purpose, error)
                stop("upstream_429", provider)
            if index+1 == len(choices) or not transient(error):
                if managed and in_plan:
                    status = None
                    if code in (401, 403):
                        status = 503
                    elif code in (408, 504) or isinstance(error, TimeoutError) or type(error).__name__ == "APITimeoutError":
                        status = 504
                    elif (isinstance(code, int) and 400 <= code < 600) or transient(error):
                        status = 502
                    if status:
                        ops.diagnose(purpose, error)
                        raise ops.ModelFailure(status) from None
                raise
            event["outcome"] = "transient_fallback"
        finally:
            ops.record("model_tokens",event["total_tokens"])
            event["latency_ms"] = round((perf_counter()-start)*1000,3)
            if trace is not None:
                if len(trace["attempts"]) < 256:
                    trace["attempts"].append(dict(event,request_id=trace["request_id"]))
                else:
                    trace["truncated"] = True


def get_llm(temperature=0.0, model_name=None, model_provider=None, max_tokens=None):
    provider = model_provider or settings.model_provider
    names = [model_name or settings.model_name]
    if provider == "groq":
        names.extend(FALLBACK_MODELS)
    kwargs = {"max_retries":0}
    if max_tokens:
        kwargs["max_tokens"] = max_tokens
    if provider in ("groq","openai"):
        key = getattr(settings, provider+"_api_key", None)
        if key:
            kwargs[provider+"_api_key"] = key
    return Models(provider, [(name,init_chat_model(name,model_provider=provider,temperature=temperature,**kwargs))
                             for name in list(dict.fromkeys(filter(None,names)))[:3]])


def get_llm_with_tools(temperature=0.0, model_name=None, model_provider=None):
    from app.registry.tool_registry import LANGCHAIN_TOOLS
    return get_llm(temperature,model_name,model_provider).bind_tools(LANGCHAIN_TOOLS)
