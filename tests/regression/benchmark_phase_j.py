"""Separate no-network optimizer cost. Two warmups and twenty measured samples."""
from statistics import median
import json
import time
from pathlib import Path

def test_post_search_cost(offline_attempts):
    from app.services.trip_planning import build
    from app.schemas.pricing import Occupancy
    hotels = [dict(name="H"+str(i),city="Goa",total_price=4000+50*i,room_scope="all_rooms",
                   currency="INR",price_source="retrieved") for i in range(3)]
    sights = [dict(name="S"+str(i),city="Goa",duration_minutes=40,opens="09:00",closes="18:00") for i in range(6)]
    edges = [dict(origin=a["name"],destination=b["name"],duration_minutes=5+i)
             for i,a in enumerate(hotels+sights) for b in hotels+sights if a!=b]
    raw=[]
    for _ in range(22):
        t=time.perf_counter()
        plan,chosen=build("Trip",["Goa"],"2027-03-01",3,Occupancy(adults=2),"INR",50000,hotels,sights,edges,[])
        raw.append(round(1000*(time.perf_counter()-t),4))
        assert len(chosen)==1 and sum(len(d["activities"]) for d in plan["days"])==6
    raw=raw[2:]
    report=dict(median=median(raw),p95=sorted(raw)[18],raw=raw)
    print(json.dumps(report))
    Path("docs/implementation/phase_J/optimization.json").write_text(json.dumps(report,indent=2)+"\n")
