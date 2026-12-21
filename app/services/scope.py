"""Intent boundaries and deterministic stay windows shared with post-search planning."""
import re
from datetime import date, timedelta

FLIGHT_ONLY = re.compile(r"\b(?:flights?[\s-]+only|(?:only|just)\s+flights?)\b", re.I)


def flight_scope_note(message):
    """Only skip inference for a form whose entire note is a scope directive."""
    _, marker, note = message.partition("\n- Special Notes: ")
    return bool(marker and FLIGHT_ONLY.fullmatch(note.strip().rstrip(".!")))


def scope(message):
    text = message.lower()
    # The form's non-stop filter describes the flight leg, not the entire trip.
    if text.startswith("trip planning request from form input:"):
        text = text.replace("\n- flight stops: non-stop direct flights only\n", "\n", 1)
    if FLIGHT_ONLY.search(text):
        return "search_flights"
    if re.search(r"\b(?:hotels? only|only hotels?|just hotels?)\b",text):
        return "search_hotels"
    if "trip planning request from form" in text or re.search(r"\b(?:itinerary|full trip|complete trip|plan (?:a |my )?.*trip)\b",text):
        return "complete"
    types = {
        "search_hotels": r"\b(hotels?|accommodation|rooms?|lodging)\b",
        "search_flights": r"\b(flights?|airfare|fly|one-way|departures)\b",
        "convert_currency": r"\b(convert|currency|exchange rate)\b",
        "search_places": r"\b(attractions?|sights|places|tours?|tickets?|museums?)\b",
        "get_current_weather": r"\b(weather|forecast)\b",
        "get_route": r"\b(route|drive|walk|directions)\b",
    }
    found = [name for name,pattern in types.items() if re.search(pattern,text)]
    if len(found)==1:
        return found[0]
    if found and "search_places" not in found:
        return "components"
    return "mixed"


def windows(cities, start, days):
    if not cities or not start or days-1<len(cities):
        return {}
    first = date.fromisoformat(start)
    boundaries = [(first+timedelta(days=i*(days-1)//len(cities))).isoformat()
                  for i in range(len(cities)+1)]
    return {city:(boundaries[i],boundaries[i+1]) for i,city in enumerate(cities)}


def complete_tasks(tasks, facts):
    """Enrich initial form requests only. No guesses for unsupported airport mappings."""
    from app.schemas.planner.task import Task
    from app.services.requirements import cities_for, constrain
    cities = cities_for(facts["destination"])
    stays = windows(cities,facts.get("start_date"),facts["days"])
    def add(tool, args):
        if len(tasks)>=32:
            return
        i = max(tasks,default=0)+1
        tasks[i] = Task(id=i,tool_name=tool,arguments=args,description="Research "+tool,depends_on=[])
    if facts.get("start_date") and not any(t.tool_name=="search_flights" for t in tasks.values()) and len(cities)==1:
        args = {}
        try:
            constrain("search_flights",args,facts)
        except ValueError:
            pass
        else:
            add("search_flights",args)
    from app.services.optimizer import bound
    for index,city in enumerate(cities[:bound("MAX_CITIES",3)]):
        if city in stays and not any(t.tool_name=="search_hotels" and t.arguments["city"]==city for t in tasks.values()):
            a,b = stays[city]
            add("search_hotels",dict(city=city,check_in_date=a,check_out_date=b,
                                     adults=facts["adults"],rooms=facts.get("rooms")))
        if index and not any(t.tool_name=="get_route" and t.arguments.get("destination")==city for t in tasks.values()):
            add("get_route",dict(origin=cities[index-1],destination=city,mode="drive"))
    for t in tasks.values():
        if t.tool_name=="search_hotels":
            # Avoid introducing a reverse edge into an explicit dependency chain.
            def independent(other, forbidden):
                stack, seen = [other.id], set()
                while stack:
                    key = stack.pop()
                    if key in forbidden or key not in tasks:
                        return False
                    if key not in seen:
                        seen.add(key)
                        stack.extend(tasks[key].depends_on)
                return True
            for item in tasks.values():
                if (item.tool_name in ("search_places","search_flights") and
                        item.arguments.get("city",t.arguments["city"])==t.arguments["city"]
                        and item.id not in t.depends_on and independent(item,{t.id})):
                    t.depends_on.append(item.id)
