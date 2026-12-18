"""Join the successful graph results without another model turn."""
from datetime import date, timedelta
from decimal import Decimal
import re
from math import ceil as math_ceil

from app.services.optimizer import bound, distance, matrix, minute, money, number, order, rank, schedule
from app.services.scope import windows


def daily_bounds(day, outbound, inbound, hotel, stay):
    start,end = 540,1200
    issues = []
    if outbound:
        arrival = outbound.get("arrival_date")
        at = minute(outbound.get("arrival_time"))
        if not arrival or at is None:
            issues.append("Arrival time unverified")
        elif day<arrival:
            start = 1440
        elif day==arrival:
            start = max(start,at+90)
    if inbound:
        dep = inbound.get("return_departure_date") or inbound.get("departure_date")
        at = minute(inbound.get("return_departure_time") or inbound.get("departure_time"))
        if not dep or at is None:
            issues.append("Departure time unverified")
        elif day>dep:
            end = 0
        elif day==dep:
            end = min(end,at-180)
    if stay and day in stay:
        arriving = day==stay[0]
        clock = minute(hotel.get("check_in_time" if arriving else "check_out_time"))
        if clock is None:
            issues.append("Check-in or checkout timing unknown")
        elif arriving:
            start = max(start,clock+30)
        else:
            end = min(end,clock-30)
    return start,end,issues


def build(goal, cities, start, count, group, currency, ceiling, hotels, sights, routes, flights):
    problems,stays,days,selected,alternatives = [],[],[],[],[]
    try:
        first = date.fromisoformat(start)
    except (ValueError,TypeError):
        first = None
        problems.append("Confirm travel dates")
    full = windows(cities,start,count) if first else {}
    if len(cities)>bound("MAX_CITIES",3):
        problems.append("Unplanned cities: "+", ".join(cities[bound("MAX_CITIES",3):]))
    if not full and count>1:
        problems.append("Missing accommodation windows")
    outbound = next((f for f in flights if f.get("direction")!="return"),None)
    inbound = next((f for f in flights if f.get("direction")=="return" or f.get("return_departure_date")),None)
    accessible = bool(re.search(r"wheelchair|accessible",goal,re.I))
    required = [s for s in ("wifi","parking","pool","breakfast") if re.search(r"\b"+s+r"\b",goal,re.I)]
    edges = {(str(r.get("origin")),str(r.get("destination"))):math_ceil(r["duration_minutes"])
             for r in routes if number(r.get("duration_minutes")) is not None}
    if len(cities)>1:
        problems.append("Confirm intercity costs and local time zones")
    if not first or count<1:
        problems.append("Provisional travel window")
    if any(not a.get("city") or a["city"] not in cities for a in sights):
        problems.append("Unplanned activities with unmatched location")
    for i,city in enumerate(cities[:bound("MAX_CITIES",3)]):
        stay = full.get(city)
        local = [s for s in sights if s.get("city")==city and isinstance(s.get("name"),str)
                 and s.get("data_source")!="static"]
        local.sort(key=lambda r:(not r.get("slot"),r.get("priority")!=1,r["name"]))
        if len(local)>bound("MAX_SIGHTS",6):
            problems.append(f"{city}: {len(local)-bound('MAX_SIGHTS',6)} activities outside shortlist")
        local = local[:bound("MAX_SIGHTS",6)]
        options = [h for h in hotels if h.get("city")==city and isinstance(h.get("name"),str)]
        options.sort(key=lambda h:(min((distance(h,a) for a in local),default=0),h["name"]))
        if len(options)>bound("MAX_STAYS",3):
            problems.append(city+": additional properties outside comparison")
        options = options[:bound("MAX_STAYS",3)]
        local_edges = {**edges,**matrix(options+local)} if local else {}
        ranked = rank(options,city,stay,group,local,local_edges,currency,money(ceiling),required,
                      "refundable" in goal.lower())
        hotel = {}
        if ranked:
            _,hotel,best = ranked[0]
            selected.append(hotel)
            stays.append(best)
            if best["missing"]:
                problems.append(city+": "+", ".join(best["missing"]))
            alternatives.extend(r[2] for r in ranked[1:])
        elif count>1:
            problems.append(city+": no compatible stay verified")
        if not local:
            problems.append(city+": no matched activities")
        if "ticket" in goal.lower() and (not local or any(a.get("ticket_available") is not True for a in local)):
            problems.append(city+": ticket availability unknown")
        if stay:
            offset = (date.fromisoformat(stay[0])-first).days
            length = (date.fromisoformat(stay[1])-date.fromisoformat(stay[0])).days
            length += int(i==len(cities)-1)
        else:
            offset,length = i*count//len(cities),(i+1)*count//len(cities)-i*count//len(cities)
        pending = list(local)
        for j in range(length):
            daynum = offset+j+1
            day = (first+timedelta(days=daynum-1)).isoformat() if first else f"Day {daynum}"
            lo,hi,issues = daily_bounds(day,outbound,inbound,hotel,stay) if first else (540,1200,[])
            transfer = None
            if i and j==0:
                prev = cities[i-1]
                leg = edges.get((prev,city))
                transfer = {"from":prev,"to":city,"mode":f"{leg} min by road" if leg is not None else "Duration pending"}
                if leg is None:
                    issues.append("Intercity travel time unknown")
                else:
                    lo = max(lo,540+leg+60)
            if lo>=hi:
                issues.append("No activity window on "+day)
            fixed = [a for a in pending if a.get("visit_date")==day] if lo<hi else []
            flexible = [a for a in pending if not a.get("visit_date")]
            cluster = fixed.copy()
            if lo<hi:
                size = (len(flexible)+length-j-1)//(length-j)
                for _ in range(size):
                    anchor = cluster[-1] if cluster else hotel
                    chosen = min(flexible,key=lambda a:(a.get("priority")!=1,distance(anchor,a),a["name"]))
                    cluster.append(chosen)
                    flexible.remove(chosen)
            seq = order(cluster,local_edges,hotel)
            acts,minutes,conflicts = schedule(seq,local_edges,hotel,lo,hi,accessible)
            if conflicts and len(seq)>1:
                # One bounded repair, preserving the same candidate set.
                repair = sorted(seq,key=lambda a:(str(a.get("slot") or a.get("closes") or "99:99"),a["name"]))
                alt = schedule(repair,local_edges,hotel,lo,hi,accessible)
                if len(alt[0])>len(acts):
                    acts,minutes,conflicts = alt
            for a in cluster:
                pending.remove(a)
            problems.extend(issues+conflicts)
            days.append(dict(day=daynum,date=day,destination=city,title=city,
                             summary=f"{minutes} min directed travel" if minutes is not None else "Travel timing pending",
                             activities=acts,transit=transfer,weather=None,provenance="estimated"))
        problems.extend("Unplanned: "+a["name"] for a in pending)
    return dict(version="travel.v1",issues=list(dict.fromkeys(problems)),stays=stays,
                alternatives=alternatives,days=days),selected


def reconcile(plan, budget, flights, routes, goal, hotels=(), sights=()):
    """Price each component once. Schedule uncertainty and price certainty are independent."""
    from decimal import ROUND_HALF_UP
    problems = plan["issues"]
    categories = budget["categories"]
    currency = budget["currency"]
    pending = []
    def add(label,cost,unit,basis):
        ok = cost is not None and unit==currency
        if not ok:
            pending.append(label+" amount or currency missing")
        categories.append(dict(name=label,amount=float(cost) if ok else None,currency=currency if ok else None,
                               provenance="retrieved" if ok else "unavailable",percentage=None,basis=basis))
    if any(f.get("fees_included") is not True or f.get("freshness")!="current" for f in flights):
        pending.append("Flight charges or validity unverified")
    if any(h.get("fees_included") is not True or h.get("freshness")!="current" or
           h.get("occupancy_confirmed") is not True or h.get("available") is not True for h in hotels):
        pending.append("Confirm hotel charges, occupancy and availability")
    if hotels and all(money(h.get("transport_cost")) is not None and h.get("currency")==currency for h in hotels):
        # Direct circuit costs replace the local estimate only when declared comprehensive.
        if all(h.get("transport_complete") is True for h in hotels):
            total = sum(money(h["transport_cost"]) for h in hotels)
            categories[2].update(amount=float(total),currency=currency,provenance="retrieved",
                                 basis="Complete local transport per stay")
    if sights and any("ticket_price" in a for a in sights):
        unique = {(a.get("city"),a.get("name"),a.get("visit_date")):a for a in sights}
        prices = [money(a.get("ticket_price")) for a in unique.values() if a.get("currency")==currency
                  and a.get("ticket_scope")=="group" and a.get("ticket_available") is True
                  and a.get("fees_included") is True]
        if len(prices)==len(unique) and None not in prices:
            categories[4].update(amount=float(sum(prices)),currency=currency,provenance="retrieved",
                                 basis="Distinct dated group tickets")
        else:
            pending.append("Incomplete group ticket costs")
    elif re.search(r"\btickets?\b",goal,re.I):
        pending.append("Ticket prices unverified")
    seen = set()
    separate = []
    for route in routes:
        identity = tuple(str(route.get(k)) for k in ("origin","destination","date","offer_id","optional","refundable_deposit"))
        if identity in seen:
            continue
        seen.add(identity)
        cost = money(route.get("transfer_price"))
        if route.get("optional") or route.get("refundable_deposit"):
            separate.append(dict(name="Deposit" if route.get("refundable_deposit") else "Optional expense",
                                 amount=float(cost) if cost is not None else None,currency=route.get("currency")))
        elif route.get("intercity"):
            add("Intercity transfer",cost,route.get("currency"),"Distinct intercity leg")
    if any("intercity" in p.lower() for p in problems) and not any(
            r.get("intercity") and not r.get("optional") and not r.get("refundable_deposit") for r in routes):
        pending.append("Intercity fare missing")
    for unit,amount in re.findall(r"(?i)\bextra expense\s+([a-z]{3})\s+(\d{1,9}(?:\.\d{1,2})?)\b",goal):
        add("Explicit expense",Decimal(amount),unit.upper(),"Customer-specified extra expense")
        if categories[-1]["amount"] is not None:
            categories[-1]["provenance"]="estimated"
    plan["separate"] = separate
    subtotal = sum((Decimal(str(c["amount"])) for c in categories if c["currency"]==currency
                    and c["amount"] is not None),Decimal(0)).quantize(Decimal(".01"),rounding=ROUND_HALF_UP)
    budget["known_subtotal"] = float(subtotal)
    cap = money(budget["user_budget"])
    if cap is not None and subtotal>cap:
        problems.append("Known costs exceed budget")
        for option in plan["alternatives"]:
            chosen = next((h for h in plan["stays"] if h["city"]==option["city"]),None)
            if chosen and None not in (option["amount"],chosen["amount"]) and option["amount"]<chosen["amount"]:
                option["savings"] = float(money(chosen["amount"])-money(option["amount"]))
    problems.extend(pending)
    complete = not pending and all(c["amount"] is not None and c["currency"]==currency and
                                   c["provenance"] in ("retrieved","estimated") for c in categories)
    if not complete:
        budget.update(estimated_total=None,is_within_budget=None,difference=None,provenance="partial",
                      status_label="Unknown",status_color="gray")
    else:
        budget.update(estimated_total=float(subtotal),is_within_budget=cap>=subtotal if cap else None,
                      difference=float(cap-subtotal) if cap else None,provenance="estimated",
                      status_label="Unknown" if not cap else "Within estimate" if cap>=subtotal else "Over estimate",
                      status_color="gray" if not cap else "emerald" if cap>=subtotal else "rose")
    for c in categories:
        c["percentage"] = round(100*c["amount"]/float(subtotal),1) if complete and subtotal else None
    plan["feasibility"] = "provisional" if problems else "feasible"
