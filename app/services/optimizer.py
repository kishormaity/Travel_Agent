"""Bounded, deterministic post-search planning. Durations are local minutes."""
import math
import os
from datetime import date, datetime
from decimal import Decimal

import httpx

from app.core import operations as ops
from app.core.config import settings
from app.core.provider_limits import check_response, limits, usage
from app.services.maps_service import haversine_distance_km
from app.services.scope import windows


def bound(name, maximum):
    return min(maximum, max(1, int(os.getenv("WAYFARER_"+name,maximum))))


def number(value):
    if type(value) in (float,int) and math.isfinite(value) and value>=0:
        return value
    return None


def money(value):
    return Decimal(str(value)) if number(value) is not None else None


def minute(value):
    try:
        t = datetime.strptime(str(value),"%H:%M")
        return t.hour*60+t.minute
    except ValueError:
        return None


def point(row):
    lat,lon = row.get("latitude"),row.get("longitude")
    if all(type(n) in (int,float) and abs(n)<=limit for n,limit in [(lat,90),(lon,180)]):
        return lat,lon


def distance(a,b):
    if point(a) and point(b):
        return haversine_distance_km(*point(a),*point(b))
    return math.inf


def matrix(rows):
    """Opt-in Geoapify REST enrichment only inside a budgeted application request."""
    if (usage.get() is None or not settings.geoapify_api_key or
            os.getenv("WAYFARER_ROUTE_MATRIX")!="1" or "geoapify" not in limits.config or
            not settings.provider_enabled("geoapify")):
        return {}
    valid = [r for r in rows if point(r) and r.get("name")]
    if not 2<=len(valid)<=9 or len({r["name"] for r in valid})!=len(valid):
        return {}
    points = [dict(location=list(reversed(point(r)))) for r in valid]
    try:
        ops.travel_attempt("geoapify",len(valid)**2)
        response = httpx.post("https://api.geoapify.com/v1/routematrix",
                              params={"apiKey":settings.geoapify_api_key},
                              json=dict(mode="drive",sources=points,targets=points),
                              timeout=ops.remaining(8))
        check_response(response, "geoapify")
        response.raise_for_status()
        edges = {}
        for line in response.json()["sources_to_targets"]:
            for cell in line:
                a,b = cell["source_index"],cell["target_index"]
                if type(a)==type(b)==int and 0<=a<len(valid) and 0<=b<len(valid) and a!=b:
                    if number(cell.get("time")) is not None:
                        edges[valid[a]["name"],valid[b]["name"]] = math.ceil(cell["time"]/60)
        return edges
    except ops.QuotaExceeded:
        if "geoapify" not in (usage.get() or {}).get("blocked", {}):
            raise
        return {}
    except (httpx.HTTPError,TypeError,KeyError,ValueError):
        return {}


def order(rows, edges, base):
    remaining = sorted(rows,key=lambda r:(str(r.get("slot") or "99:99"), -int(r.get("priority")==1),r["name"]))
    chosen = []
    while remaining:
        previous = chosen[-1] if chosen else base
        item = min(remaining,key=lambda r:(str(r.get("slot") or "99:99"),r.get("priority")!=1,
                   edges.get((previous.get("name"),r["name"]),math.inf),distance(previous,r),r["name"]))
        chosen.append(item)
        remaining.remove(item)
    def duration(seq):
        names = [base.get("name"),*[r["name"] for r in seq],base.get("name")]
        return sum(edges.get(pair,math.inf) for pair in zip(names,names[1:]))
    if any(r.get("slot") or r.get("priority")==1 for r in chosen):
        return chosen
    # One 2-opt pass. Recompute every directed segment after each reversal.
    for i in range(len(chosen)):
        for j in range(i+2,len(chosen)+1):
            alt = chosen[:i]+chosen[i:j][::-1]+chosen[j:]
            if duration(alt)<duration(chosen):
                chosen = alt
    return chosen


def schedule(rows, edges, hotel, start=540, end=1200, accessible=False):
    issues, activities = [],[]
    clock = start
    previous = hotel.get("name")
    travel = 0
    for item in rows:
        name = item["name"]
        leg = edges.get((previous,name))
        opening,closing = minute(item.get("opens")),minute(item.get("closes"))
        visit = number(item.get("duration_minutes"))
        slot = minute(item.get("slot"))
        if (item.get("closed") or item.get("ticket_available") is False or
                accessible and item.get("accessible") is False):
            issues.append(name+" unavailable")
            continue
        if accessible and item.get("accessible") is not True:
            issues.append(name+" accessibility unknown")
        if opening is None or closing is None or not visit:
            issues.append(name+" hours or duration unknown")
        if leg is None:
            issues.append(name+" travel time unknown")
        at = None
        if clock is not None and leg is not None and opening is not None and visit:
            at = max(clock+leg,opening)
            if at<840 and at+visit>780:
                at = 840  # protected meal break
            if slot is not None:
                if at>slot or (slot<840 and slot+visit>780):
                    issues.append(name+" slot conflict")
                    continue
                at = slot
            if at+visit>min(end,closing if closing is not None else end):
                issues.append(name+" outside available hours")
                continue
        if opening is not None and closing is not None and closing<=opening:
            issues.append(name+" closed or overnight hours ambiguous")
            continue
        if item.get("slot") and (slot is None or at is None):
            issues.append(name+" slot unverified")
        activities.append(dict(title=name,time=f"{int(at//60):02d}:{int(at%60):02d}" if at is not None else "Time pending",
                               description=f"{leg} min from {previous}" if leg is not None else "Travel time pending",
                               minutes=leg))
        clock = at+visit+15 if at is not None else None
        previous = name
        travel = travel+leg if travel is not None and leg is not None else None
    if activities:
        back = edges.get((previous,hotel.get("name")))
        if back is None:
            issues.append("Return route unknown")
        elif clock is not None and clock+back>end:
            issues.append("Return transfer conflicts with departure")
        travel = travel+back if travel is not None and back is not None else None
    else:
        travel = None
    return activities,travel,issues


def stay_cost(hotel, nights, rooms, currency):
    if hotel.get("freshness")=="expired" or hotel.get("currency")!=currency or hotel.get("price_source") not in ("estimated","retrieved"):
        return None
    if hotel.get("room_scope") not in ("per_room","all_rooms"):
        return None
    total = money(hotel.get("total_price"))
    if total is None:
        nightly = money(hotel.get("price_per_night"))
        if nightly is None or nights is None:
            return None
        total = nightly*nights
    return total*(rooms if hotel["room_scope"]=="per_room" else 1)


def rank(hotels, city, window, group, activities, edges, currency, ceiling, required=(), flexible=False):
    results = []
    weights = [float(os.getenv("WAYFARER_WEIGHT_"+k,v)) for k,v in
               (("COST",.45),("TIME",.30),("PREFERENCE",.15),("CANCELLATION",.10))]
    if not all(0<=w<=1 for w in weights) or not sum(weights):
        raise ValueError("Invalid ranking weights")
    for h in hotels:
        if h.get("city")!=city or h.get("available") is False or h.get("freshness")=="expired":
            continue
        country = h.get("country")
        if country and "," in city and str(country).casefold()!=city.split(",")[-1].strip().casefold():
            continue
        capacity = number(h.get("capacity"))
        party = group.adults+group.children+group.infants
        if (capacity is not None and capacity<party or h.get("effective_rooms",group.effective_rooms)!=group.effective_rooms
                or h.get("rooms_available") is not None and number(h["rooms_available"]) is not None
                and h["rooms_available"]<group.effective_rooms):
            continue
        if required and isinstance(h.get("amenities"),list) and not set(required)<={str(a).casefold() for a in h["amenities"]}:
            continue
        dates = h.get("check_in_date"),h.get("check_out_date")
        if window and any(actual and expected!=actual for actual,expected in zip(dates,window)):
            continue
        nights = (date.fromisoformat(window[1])-date.fromisoformat(window[0])).days if window else None
        amount = stay_cost(h,nights,group.effective_rooms,currency)
        transit = money(h.get("transport_cost"))
        combined = amount+transit if transit is not None and amount is not None else amount
        if ceiling is not None and combined is not None and combined>ceiling:
            continue
        missing = []
        for ok,label in [(window and dates==window,"stay dates"),(h.get("available") is True,"availability"),
                         (h.get("occupancy_confirmed") is True and capacity is not None,"occupancy"),
                         (h.get("fees_included") is True,"taxes and fees"),(not required or h.get("amenities"),"amenities"),
                         (h.get("freshness")=="current","validity"),(amount is not None,"stay price"),
                         (transit is not None or not activities,"transfer cost")]:
            if not ok:
                missing.append(label)
        sequence = order(activities,edges,h)
        _,minutes,issues = schedule(sequence,edges,h)
        missing.extend(issues)
        rating,scale = number(h.get("rating")),number(h.get("rating_scale"))
        quality = 1-rating/scale if scale and rating is not None and rating<=scale else None
        cancellation = int(not h["free_cancellation"]) if type(h.get("free_cancellation")) is bool else None
        if flexible and cancellation is None:
            missing.append("cancellation policy")
        metrics = [float(combined/ceiling) if combined is not None and ceiling else None,
                   minutes/660 if minutes is not None else None,quality,cancellation if flexible else None]
        active = [(v,w) for v,w in zip(metrics,weights) if v is not None and w]
        score = sum(v*w for v,w in active)/sum(w for _,w in active) if active else math.inf
        key = (bool(missing),amount is None,minutes is None,score,
               minutes if minutes is not None else math.inf,combined if combined is not None else math.inf,
               h.get("name",""),str(h.get("offer_id","")))
        results.append((key,h,dict(name=h.get("name") or "Unnamed stay",city=city,
                      dates=" to ".join(window) if window else "Dates pending",
                      minutes=minutes,amount=float(amount) if amount is not None else None,
                      missing=missing,source=h.get("data_source") or h.get("provider") or "unknown",
                      freshness=h.get("freshness","unknown"))))
    return sorted(results,key=lambda x:x[0])
