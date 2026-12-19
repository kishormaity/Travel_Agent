import json
from evals.run import evaluate, score, DATA, ROOT


def test_evaluation():
    report=evaluate()
    (ROOT/"results/wayfarer_v1_phase_J.json").write_text(json.dumps(report,indent=2))
    print(report["metrics"])
    for case,row in zip(DATA["cases"],report["cases"]):
        if case.get("abstain"):
            assert not row["calls"] and row["metrics"]["uncertainty"]==[1,1]
            assert row["status"]==case["status"] and row["metrics"]["end_to_end"]==[0,1]
            assert row["metrics"].get("failure_handling",[1,1])==[1,1]
        else:
            assert row["metrics"]["end_to_end"]==[1,1],case["id"]
    row=report["cases"][0]
    row["response"]+="\\nInvented booking"
    row["tasks"][0]["args"]["city"]="Wrong"
    metrics=score(DATA["cases"][0],row)
    assert metrics["arguments"]==[0,1] and metrics["supported_claims"][0]<metrics["supported_claims"][1]
    assert metrics["end_to_end"]==[0,1]
