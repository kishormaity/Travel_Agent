"""Additional measurements with no prior Phase H comparator."""
import json
import platform
from statistics import median
from time import perf_counter_ns
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app import main
from app.core.operations import AttemptWindows
from app.services.requirements import qualify_chat


def test_final_profile(isolated_database, monkeypatch, offline_attempts):
    samples = {}

    def bench(name, fn):
        for _ in range(2):
            fn()
        times = []
        for _ in range(20):
            start = perf_counter_ns()
            fn()
            times.append((perf_counter_ns()-start)/1_000_000)
        samples[name] = dict(median=median(times),p95=sorted(times)[18],raw=times)

    windows = AttemptWindows()
    windows.limits["travel"] = 90
    bench("charge",lambda:windows.charge("travel"))

    def check():
        task = SimpleNamespace(tool_name="search_hotels",arguments={"city":"Kochi"})
        assert qualify_chat("Hotels in Kochi Japan",[task]) == ["Kochi, Japan"]
    bench("qualify",check)
    monkeypatch.setattr(main,"_ensure_fli_running",lambda:False)
    with TestClient(main.app) as client:
        def ready():
            assert client.get("/ready").status_code==200
        bench("ready",ready)
    print("SUPPLEMENT",json.dumps(dict(milliseconds=samples,os=platform.platform(),
                                       python=platform.python_version(),cpu=platform.processor())))
