"""Validated form facts are independent of generated preferences and search arguments."""
import re
from datetime import date, timedelta
from math import isfinite
from functools import lru_cache

from babel.numbers import list_currencies
from app.services.request_normalizer import resolve_airport_code

CABINS = {"ECONOMY":"Y", "PREMIUM_ECONOMY":"W", "BUSINESS":"J", "FIRST":"F"}
STOPS = {"ANY","NON_STOP","ONE_STOP","TWO_PLUS_STOPS"}


def form_airport(value):
    """Accept an exact city, IATA code or matching city (IATA) pair."""
    from app.services.request_normalizer import KNOWN_AIRPORTS, CITY_TO_AIRPORT
    text = value.strip()
    if text.upper() in KNOWN_AIRPORTS:
        return text.upper()
    match = re.fullmatch(r"([^()]+?)\s*\(([a-zA-Z]{3})\)", text)
    if match:
        label, code = match[1].strip().lower(), match[2].upper()
        if code in KNOWN_AIRPORTS and (KNOWN_AIRPORTS[code][0].lower() == label
                                        or CITY_TO_AIRPORT.get(label) == code):
            return code
        return None
    return CITY_TO_AIRPORT.get(text.lower()) if text != "GOA" else None


def revise(previous, message):
    """Recognize explicit, unambiguous corrections only. Reject inconsistent changes together."""
    from app.api.v1.endpoints.trips import CreateTripRequest
    if re.search(r"\b(new|separate|independent|unrelated) (trip|request|question)\b",message,re.I):
        return {}, "independent"
    if not previous:
        return {}, "missing"
    values = dict(previous)
    changes = {}
    patterns = {
        "destination": r"(?:destination\s*(?:to|:)|(?:change|switch|go|trip) to)\s*([^\n,;.]+?)(?=\s+(?:for|with|from|on|and)\b|[,;.\n]|$)",
        "currency": r"currency\s*(?:to|:)?\s*([A-Z]{3})\b",
        "cabin_class": r"\b(premium economy|first|business|economy)\s+class\b",
        "trip_type": r"\b(one[ -]?way|round[ -]?trip)\b",
    }
    for key, pattern in patterns.items():
        matches = re.findall(pattern,message,re.I)
        if len(set(matches)) > 1:
            return previous, "conflict"
        if matches:
            val = matches[-1].strip()
            if key == "trip_type":
                val = re.sub(r"[ -]", "", val.lower())
            elif key != "destination":
                val = val.upper().replace(" ","_")
            if key == "destination" and (re.search(r"\d|\b(?:class|budget|rooms?|adults?|currency)\b",val,re.I)
                                         or val.lower() in ("one-way","round-trip")):
                continue
            changes[key] = val
    for key, noun in [("days","days?"),("adults","adults?"),("children","children|child"),
                      ("infants","infants?"),("rooms","rooms?")]:
        numbers = re.findall(r"\b(\d{1,3})[ -]*(?:"+noun+r")\b",message,re.I)
        if len(set(numbers))>1:
            return previous,"conflict"
        if numbers:
            changes[key] = int(numbers[0])
    budgets = re.findall(r"\bbudget\s*(?:of|to|:)?\s*(?:([a-z]{3})\s*)?(\d[\d,]*(?:\.\d+)?)",message,re.I)
    if len(budgets)>1:
        return previous,"conflict"
    if budgets:
        unit, value = budgets[0]
        if unit and changes.get("currency",unit.upper()) != unit.upper():
            return previous,"conflict"
        if unit:
            changes["currency"] = unit.upper()
        changes["budget"] = float(value.replace(",",""))
    if changes.get("currency",values["currency"]) != values["currency"] and "budget" not in changes:
        changes["budget"] = None
    dates = re.findall(r"\b\d{4}-\d{2}-\d{2}\b",message)
    if len(dates)>2:
        return previous,"conflict"
    if dates:
        changes.update(start_date=dates[0], end_date=dates[1] if len(dates)==2 else None)
        if "days" not in changes and len(dates)==2:
            values.pop("days",None)
    elif "days" in changes or changes.get("trip_type")=="oneway":
        changes["end_date"] = None
    if "destination" in changes:
        qualified = qualify_chat(message,[])
        matches = [m for m in qualified if m.split(",")[0].casefold()==changes["destination"].casefold() or m.replace(",","").casefold()==changes["destination"].casefold()]
        if len(matches)>1:
            return previous,"conflict"
        if matches:
            changes["destination"] = matches[0]
    values.update(changes)
    values.pop("travelers",None)
    try:
        return CreateTripRequest(**values).model_dump(mode="json",exclude={"custom_notes"}), (
            "explicit" if changes else "previous")
    except ValueError:
        return previous, "conflict"


def cities_for(destination):
    from babel import Locale
    territories = Locale.parse("en").territories
    countries = {v.casefold() for k,v in territories.items() if len(k)==2} | {"usa","uk"}
    cities = []
    for group in re.split(r";|\s+and\s+", destination,flags=re.I):
        if _location_pattern().fullmatch(group.strip()):
            cities.append(next(locations(group.strip()))[1])
            continue
        pending = []
        for token in group.split(","):
            part = token.strip()
            if not part:
                continue
            pending.append(part)
            if len(pending)>1 and (part.casefold() in countries or (len(part)==2 and part.upper() in territories)):
                cities.append(", ".join(pending))
                pending = []
        cities.extend(pending)
    return cities


class FormConstraintError(ValueError):
    """A missing authoritative field cannot be repaired by guessing."""
    def __init__(self, reason, message):
        self.reason = reason
        super().__init__(message)


def constrain(name, args, facts):
    if not facts:
        return
    start = facts.get("start_date")
    end = facts.get("end_date")
    if start and not end:
        end = (date.fromisoformat(start)+timedelta(days=facts["days"]-1)).isoformat()
    cities = cities_for(facts["destination"])
    if not cities:
        raise ValueError("Missing destination")
    if name == "search_flights":
        for key in ("adults","children","infants","cabin_class","max_stops","currency"):
            args[key] = facts[key]
        args["trip_class"] = CABINS[facts["cabin_class"]]
        if not start:
            raise FormConstraintError("missing_flight_date", "Flight date requires confirmation")
        args["flight_date"] = start
        if facts["trip_type"]=="oneway":
            args.pop("return_date",None)
        elif end:
            args["return_date"] = end
        for key,city in (("departure_iata",facts["origin"]),("arrival_iata",cities[0])):
            # Location labels exclude airport annotations for non-flight specialists.
            original = facts["origin"] if key=="departure_iata" else facts["destination"]
            if _location_pattern().fullmatch(original.strip()):
                _, city, explicit = next(locations(original.strip()))
                if explicit:
                    city += f" ({explicit})"
            code = form_airport(original) or resolve_airport_code(city)
            from app.services.request_normalizer import KNOWN_AIRPORTS
            if code not in KNOWN_AIRPORTS:
                raise FormConstraintError("unknown_airport", "Airport requires confirmation")
            args[key] = code
    if name in {"search_hotels","get_current_weather","search_places"}:
        if len(cities)==1:
            args["city"] = cities[0]
        elif str(args.get("city","")).casefold() not in {c.casefold() for c in cities}:
            raise ValueError("Unrequested city")
    if not start:
        for key in ("start_date","end_date","check_in_date","check_out_date"):
            if name in {"get_current_weather","search_hotels"}:
                args.pop(key,None)
    if name == "get_current_weather" and start:
        args.update(start_date=start,end_date=end,days=facts["days"])
    if name == "search_hotels":
        args.update(adults=facts["adults"],rooms=facts.get("rooms"))
        if start and len(cities)==1:
            args.update(check_in_date=start,check_out_date=end)
        elif start and not (start <= (args.get("check_in_date") or "") < (args.get("check_out_date") or "") <= end):
            raise ValueError("Unverified multi-city dates")


def validate_arguments(name, args):
    from app.registry.tool_registry import AVAILABLE_TOOLS
    if name == "llm_reasoning":
        if set(args)-{"description"} or not isinstance(args.get("description",""),str):
            raise ValueError()
        return
    schema = AVAILABLE_TOOLS[name].args_schema
    if set(args)-set(schema.model_fields) or "kwargs" in args:
        raise ValueError()
    schema.model_validate(args, strict=True)
    for key, value in args.items():
        if isinstance(value,str) and (not value.strip() or len(value)>240):
            raise ValueError()
        if key.endswith("_date") and value is not None and date.fromisoformat(value).isoformat()!=value:
            raise ValueError()
        if key in {"currency","from_currency","to_currency"} and (
                value not in list_currencies() or value in {"XXX","XTS"}):
            raise ValueError()
        if key in {"days","rooms","adults","limit"} and value is not None and not 1<=value<=(
                {"days":31,"adults":9,"limit":100}.get(key,1000)):
            raise ValueError()
    if name=="search_hotels" and bool(args.get("check_in_date")) != bool(args.get("check_out_date")):
        raise ValueError()
    if name=="search_flights":
        if not all(re.fullmatch("[A-Z]{3}",args.get(k) or "") for k in ("departure_iata","arrival_iata")):
            raise ValueError()
        if not args.get("flight_date") or args.get("cabin_class","ECONOMY") not in CABINS or (
                args.get("trip_class","Y") not in CABINS.values() or args.get("max_stops","ANY") not in STOPS):
            raise ValueError()
        counts = [args.get("adults",1),args.get("children",0),args.get("infants",0)]
        if min(counts)<0 or sum(counts)>9:
            raise ValueError()
    for start,end in (("flight_date","return_date"),("check_in_date","check_out_date"),("start_date","end_date")):
        if args.get(end) and (not args.get(start) or args[end]<args[start] or
                              (name=="search_hotels" and args[end]==args[start])):
            raise ValueError()
    if name=="get_route" and args.get("mode","drive") not in {"drive","walk","bicycle"}:
        raise ValueError()
    if name=="convert_currency" and (not isfinite(args["amount"]) or args["amount"]<=0):
        raise ValueError()



@lru_cache(maxsize=1)
def _location_pattern():
    from babel import Locale
    countries = {v for k,v in Locale.parse("en").territories.items() if len(k)==2}
    from app.services.geocoding_service import CANONICAL_LOCATIONS
    regions = {r["state"] for r in CANONICAL_LOCATIONS.values() if r.get("state")}
    regions.update({"Massachusetts","California","Ontario","Bavaria","Kochi Prefecture"})
    states = "|".join(map(re.escape, sorted(regions,key=len,reverse=True)))
    nations = "|".join(map(re.escape, sorted(countries | {"USA","UK"}, key=len, reverse=True)))
    # Only parse short named clauses. Never consume the next destination or a date.
    word = r"(?!(?:and|from|to|in|for|on|visit|with|or)\b)[^\W\d_][\w'-]*"
    label = rf"{word}(?:[ \t]+{word}){{0,3}}?"
    return re.compile(
        rf"(?:^|\b(?P<role>in|to|from|visit|and|destination:|origin:)|[;&,])\s*"
        rf"(?P<city>{label})(?:\s*\((?P<before>[A-Z]{{3}})\))?(?:\s*,\s*(?P<region>{label}))?"
        rf"(?:(?:\s*,\s*|\s+)(?P<country>{nations})|\s*,\s*(?P<state>{states}))\b(?:\s*\((?P<code>[a-z]{{3}})\))?", re.I)


def locations(message):
    for m in _location_pattern().finditer(message):
        name = ", ".join(filter(None, m.group("city","region","country","state")))
        yield (m["role"] or "").lower(), name, m["code"] or m["before"]


def previous_places(message, history):
    follow = r"\b(there|same|instead|also|change|now|that|those|update|add|these|again)\b"
    for text in [message, *(m.content for m in reversed(history) if m.type=="human")]:
        places = qualify_chat(text, [])
        if places or not re.search(follow,text,re.I) or re.search(r"\b(new|independent|separate) trip\b",text,re.I):
            return places
    return []


def qualify_chat(message, tasks, inherited=()):
    pairs = list(locations(message))
    destinations = list(dict.fromkeys(name for role,name,_ in pairs if role not in ("from","origin:")))
    if not pairs:
        destinations = list(inherited)
    for task in tasks:
        if destinations and task.tool_name in ("search_hotels","get_current_weather","search_places"):
            city = str(task.arguments.get("city","")).strip()
            key = " ".join(city.casefold().replace(","," ").split())
            matches = [d for d in destinations if key in {
                " ".join(", ".join(d.split(", ")[:i]).casefold().replace(","," ").split())
                for i in range(1, d.count(",")+2)}]
            if len(matches)!=1:
                raise ValueError("Destination requires clarification")
            task.arguments["city"] = matches[0]
        elif task.tool_name=="get_route":
            for field, places in (("destination",destinations),("origin",[n for r,n,_ in pairs if r in ("from","origin:")])):
                if places:
                    proposed = str(task.arguments.get(field,"")).casefold()
                    valid = [d for d in places if proposed in (d.casefold(),d.split(",")[0].casefold())]
                    if len(valid)!=1:
                        raise ValueError("Route requires clarification")
                    task.arguments[field] = valid[0]
        elif task.tool_name=="search_flights":
            for origin, field in [(True,"departure_iata"),(False,"arrival_iata")]:
                choices = [(name,code) for role,name,code in pairs if (role in ("from","origin:"))==origin]
                if not pairs and not origin:
                    choices = [(d,None) for d in destinations]
                if not choices:
                    prefix = "from" if origin else "to"
                    airport = re.search(rf"\b(?i:{prefix})\s+([A-Za-z'-]+(?: [A-Za-z'-]+){{0,2}}?)\s+\(?([A-Z]{{3}})\b",message)
                    if airport:
                        from app.services.request_normalizer import KNOWN_AIRPORTS
                        code = resolve_airport_code(f"{airport[1]} ({airport[2]})")
                        if code not in KNOWN_AIRPORTS:
                            raise ValueError("Airport requires clarification")
                        task.arguments[field] = code
                if choices:
                    codes = {resolve_airport_code(name + (f" ({code})" if code else "")) for name,code in choices}
                    if None in codes or len(codes)!=1:
                        raise ValueError("Airport requires clarification")
                    task.arguments[field] = codes.pop()
    return destinations
