import math
import os
import sys
import subprocess
import time
import threading
from typing import Any, Dict, List, Optional
import requests
from loguru import logger
from app.mcp.remote import remote_mcp_manager
from app.schemas.agents import FlightAgentOutput
from app.schemas.flight import NormalizedFlightOffer
from app.agents.flight.normalizer import (
    extract_raw_json,
    normalize_octotrip_flight,
    normalize_fli_flight,
    rank_flight_offers,
)
from app.core.observability import (
    log_specialist_task_start,
    log_specialist_task_end,
)
from app.services.request_normalizer import resolve_airport_code


_FLI_PROBED = False
_FLI_RUNNING = False

def _ensure_fli_running() -> bool:
    """Fast probe to check if Fli Google Flights MCP server is reachable on port 8001 without blocking delays."""
    global _FLI_PROBED, _FLI_RUNNING
    if _FLI_PROBED:
        return _FLI_RUNNING

    health_url = os.getenv("FLI_HEALTH_URL", "http://127.0.0.1:8001/health")
    try:
        # Fast 150ms probe
        resp = requests.get(health_url, timeout=0.15)
        if resp.status_code == 200:
            _FLI_PROBED = True
            _FLI_RUNNING = True
            return True
    except Exception:
        pass

    # Quick spawn with fast check
    try:
        base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
        env = dict(os.environ)
        env["PYTHONPATH"] = f"{base_dir}{os.pathsep}{env.get('PYTHONPATH', '')}"
        subprocess.Popen(
            [sys.executable, "-m", "app.mcp.servers.fli_server"],
            cwd=base_dir,
            env=env,
        )
        for _ in range(5):
            time.sleep(0.15)
            try:
                if requests.get(health_url, timeout=0.15).status_code == 200:
                    logger.info("Auto-started Fli Google Flights MCP server on port 8001.")
                    _FLI_PROBED = True
                    _FLI_RUNNING = True
                    return True
            except Exception:
                pass
    except Exception as e:
        logger.debug(f"Could not auto-start Fli server: {e}")

    _FLI_PROBED = True
    _FLI_RUNNING = False
    return False


def _failure_reason(error: Any) -> str:
    text = str(error).lower().replace("_", " ")
    if any(word in text for word in ("429", "quota", "rate limit", "ratelimit", "credit", "billing", "payment", "402")):
        return "quota"
    if any(word in text for word in ("401", "403", "auth", "forbidden", "denied", "permission")):
        return "access"
    if any(word in text for word in ("504", "timeout", "timed out")):
        return "timeout"
    return "provider"


def _flight_rows(response: dict, primary: bool):
    if not response.get("success"):
        return [], _failure_reason(response)
    payload = extract_raw_json(response.get("data"))
    if isinstance(payload, dict):
        if payload.get("success") is False or payload.get("error") or payload.get("isError") or payload.get("error_type"):
            return [], _failure_reason(payload)
        if primary and payload.get("flights") == [] and "passenger mix" in str(payload.get("note")).lower():
            return [], "passengers"
        payload = payload.get("flights") if primary else payload.get("results", payload.get("flights"))
    if not isinstance(payload, list):
        reason = _failure_reason(payload)
        return [], "invalid_response" if reason == "provider" else reason
    for row in payload:
        if isinstance(row, dict) and row.get("type") == "text":
            return [], _failure_reason(row.get("text"))
        if isinstance(row, dict) and (row.get("success") is False or row.get("error") or row.get("isError")):
            return [], _failure_reason(row)
    return payload, None


def _rejection(item, offer, cabin, stops, party, origin, destination):
    if not offer.price or not math.isfinite(offer.price) or offer.price <= 0:
        return "price"
    if not offer.segments:
        return "normalization"
    if not offer.route_match or offer.origin != origin or offer.destination != destination:
        return "route"
    counts = dict(zip(("adults", "children", "infants"), party))
    counts.update(infants_in_seat=party[2], passenger_count=sum(party))
    if offer.provider == "fli":
        counts["passengers"] = party[0]
    if offer.passenger_count != sum(party) or any(
        key in item and int(item[key]) != value for key, value in counts.items()
    ):
        return "passengers"
    limit = {"NON_STOP": 0, "ONE_STOP": 1, "TWO_PLUS_STOPS": 2}.get(stops)
    if limit is not None and (
        max(offer.stops, len(offer.segments) - 1, int(item.get("stops") or 0)) > limit
        or (limit == 0 and (not offer.is_direct or item.get("is_direct") is False))
    ):
        return "stops"
    if item.get("mixed_cabin"):
        return "cabin"
    labels = [offer.fare_type, item.get("cabin_class"), item.get("trip_class"), item.get("cabin")]
    for leg in item.get("legs") or (item.get("outbound") or {}).get("legs") or []:
        labels.append(leg.get("cabin") or leg.get("cabin_class"))
    matched = False
    for label in labels:
        value = str(label or "").upper().replace("_", " ")
        actual = {"C": "BUSINESS", "J": "BUSINESS", "F": "FIRST", "W": "PREMIUM",
                  "Y": "ECONOMY", "M": "ECONOMY"}.get(value)
        actual = actual or next((key for key in ("PREMIUM", "BUSINESS", "FIRST", "ECONOMY") if key in value), None)
        if actual:
            if not cabin.startswith(actual):
                return "cabin"
            matched = True
    if cabin != "ECONOMY" and not matched:
        return "cabin"
    return None


def _leg_outcome(result: FlightAgentOutput) -> dict:
    data = result.data or {}
    return {
        "status": data.get("status", "FOUND" if result.flights else "ERROR"),
        "attempts": data.get("attempts", []),
        "reasons": data.get("reasons", []),
    }


class FlightAgent:
    """
    Specialized agent responsible for searching, normalizing, and ranking flight options.
    Implements multi-provider strategy: prefers Fli (Google Flights MCP) when healthy;
    falls back to OctoTrip when Fli is offline or unavailable.
    Keeps per-provider outcomes and validates offers before ranking.
    """

    @classmethod
    def clear_cache(cls) -> None:
        """No-op: All caching has been removed to enforce 100% real-time data fetching."""
        pass

    def __init__(self):
        self.agent_name = "flight_agent"
        self.mcp_provider = "flight_octotrip"

    def _map_cabin_class(self, trip_class: Optional[str]) -> str:
        """Map generic cabin class string to Fli's expected cabin enum."""
        if not trip_class:
            return "ECONOMY"
        tc = str(trip_class).strip().upper()
        if tc in ("Y", "ECONOMY", "M"):
            return "ECONOMY"
        if tc in ("W", "PREMIUM", "PREMIUM_ECONOMY", "PREMIUM-ECONOMY"):
            return "PREMIUM_ECONOMY"
        if tc in ("C", "J", "BUSINESS"):
            return "BUSINESS"
        if tc in ("F", "FIRST"):
            return "FIRST"
        return "ECONOMY"

    def _map_max_stops(self, max_stops: Any) -> str:
        """Map max stops preference to Fli's expected max stops enum."""
        if max_stops is None:
            return "ANY"
        ms = str(max_stops).strip().upper()
        if ms in ("0", "DIRECT", "NONSTOP", "NON_STOP"):
            return "NON_STOP"
        if ms in ("1", "ONE_STOP"):
            return "ONE_STOP"
        if ms in ("2", "2+", "TWO_PLUS_STOPS"):
            return "TWO_PLUS_STOPS"
        return "ANY"

    def execute(
        self,
        departure_iata: Optional[str] = None,
        arrival_iata: Optional[str] = None,
        flight_date: Optional[str] = None,
        return_date: Optional[str] = None,
        adults: int = 1,
        children: int = 0,
        infants: int = 0,
        trip_class: str = "Y",
        currency: Optional[str] = None,
        **kwargs,
    ) -> FlightAgentOutput:
        start_time = time.time()
        task_id = kwargs.get("_task_id", "flight_search")

        # Support alias names from planners/schemas
        raw_origin = departure_iata or kwargs.get("origin")
        raw_destination = arrival_iata or kwargs.get("destination")
        dep_date = flight_date or kwargs.get("departure_date") or kwargs.get("start_date")
        ret_date = return_date or kwargs.get("return_date") or kwargs.get("end_date")
        preferred_currency = currency or kwargs.get("preferred_currency") or "INR"

        # ---------------------------------------------------------------------
        # Airport Code Normalization and Strict Validation
        # Udaipur must ALWAYS resolve to UDR; reject/correct invalid codes like UDI
        # ---------------------------------------------------------------------
        origin = resolve_airport_code(str(raw_origin), context_hint=str(raw_origin)) if raw_origin else None
        destination = resolve_airport_code(str(raw_destination), context_hint=str(raw_destination)) if raw_destination else None

        if not origin and raw_origin:
            origin = str(raw_origin).strip().upper()
        if not destination and raw_destination:
            destination = str(raw_destination).strip().upper()

        if destination == "UDI":
            logger.warning(f"[{self.agent_name}] Intercepted invalid airport code 'UDI'. Corrected to canonical 'UDR' (Udaipur).")
            destination = "UDR"
        if origin == "UDI":
            logger.warning(f"[{self.agent_name}] Intercepted invalid airport code 'UDI'. Corrected to canonical 'UDR' (Udaipur).")
            origin = "UDR"

        if not origin or not destination:
            return FlightAgentOutput(
                success=False,
                error="Both origin/departure and destination/arrival airport codes or city names are required. At least one search filter must specify valid route endpoints.",
                summary=f"Missing origin or destination for flight search (origin={origin}, destination={destination}).",
                flights=[],
                data={"count": 0, "flights": [], "ranked": {}, "provider": "none"},
                execution_time_ms=(time.time() - start_time) * 1000.0,
            )

        if not dep_date:
            return FlightAgentOutput(
                success=False,
                error="Departure flight date is required for flight search.",
                summary="Missing departure flight date for flight search.",
                flights=[],
                data={"count": 0, "flights": [], "ranked": {}, "provider": "none"},
                execution_time_ms=(time.time() - start_time) * 1000.0,
            )

        mapped_cabin: str = self._map_cabin_class(kwargs.get("cabin_class") or trip_class)
        mapped_stops: str = self._map_max_stops(kwargs.get("max_stops", "ANY"))

        if adults < 1 or children < 0 or infants < 0:
            return FlightAgentOutput(
                success=False, error="Invalid passenger counts.", summary="Invalid passenger counts.",
                data={"status": "ERROR", "attempts": []},
            )

        # Real-time search: No caching, always query live providers
        _ensure_fli_running()
        remote_mcp_manager.ensure_initialized()

        # ---------------------------------------------------------------------
        # 1. Primary Flight Provider: Fli (Google Flights MCP)
        # ---------------------------------------------------------------------
        fli_tool = next(
            (name for name in remote_mcp_manager._tools_cache if name.startswith("fli_search_flights") or name == "fli_search_flights" or name == "search_flights"),
            None,
        )

        if not fli_tool:
            try:
                if _ensure_fli_running():
                    remote_mcp_manager._initialized = False
                    remote_mcp_manager.ensure_initialized()
                    fli_tool = next(
                        (name for name in remote_mcp_manager._tools_cache if name.startswith("fli_search_flights") or name == "fli_search_flights" or name == "search_flights"),
                        None,
                    )
            except Exception as e:
                logger.warning(f"[{self.agent_name}] Could not auto-ensure Fli server: {e}")

        attempts = []
        all_normalized_offers: List[NormalizedFlightOffer] = []
        octotrip_tool = next((name for name in ("flight_octotrip_search", "octotrip_search")
                               if name in remote_mcp_manager._tools_cache), None)
        for primary, tool in ((True, fli_tool), (False, octotrip_tool)):
            provider = "fli" if primary else self.mcp_provider
            if not tool:
                attempts.append({"provider": provider, "status": "ERROR", "reasons": ["unavailable"]})
                continue
            if primary:
                args = {
                    "origin": origin, "destination": destination, "departure_date": dep_date,
                    "cabin_class": mapped_cabin, "max_stops": mapped_stops,
                    "passengers": adults, "children": children, "infants_in_seat": infants,
                    "currency": preferred_currency,
                }
            else:
                if any(count > 9 for count in (adults, children, infants)):
                    attempts.append({"provider": provider, "status": "FILTERED", "reasons": ["passengers"]})
                    break
                args = {
                    "origin": origin, "destination": destination, "departure_date": dep_date,
                    "adults": adults, "children": children, "infants": infants,
                    "trip_class": trip_class, "currency": preferred_currency,
                }
            if ret_date:
                args["return_date"] = ret_date

            started = log_specialist_task_start(
                task_id=task_id, specialist_name=self.agent_name, selected_mcp_server=provider,
                selected_tool=tool, arguments=args,
            )
            try:
                response = remote_mcp_manager.execute_tool(
                    agent_name=self.agent_name, tool_name=tool, arguments=args,
                )
                rows, failure = _flight_rows(response, primary)
            except Exception as exc:
                rows, failure = [], _failure_reason(exc)

            reasons = {failure} if failure else set()
            for item in rows:
                try:
                    common = dict(item=item, origin_hint=origin, dest_hint=destination,
                                  adults=adults, children=children, infants=infants)
                    if primary:
                        offer = normalize_fli_flight(**common, preferred_currency=preferred_currency,
                                                     is_round_trip_requested=bool(ret_date))
                    else:
                        offer = normalize_octotrip_flight(**common, currency=preferred_currency)
                    rejection = _rejection(item, offer, mapped_cabin, mapped_stops,
                                           (adults, children, infants), origin, destination)
                    if rejection:
                        reasons.add(rejection)
                    else:
                        all_normalized_offers.append(offer)
                except Exception:
                    reasons.add("normalization")

            if all_normalized_offers:
                status = "FOUND"
            elif failure or "normalization" in reasons:
                status = "ERROR"
            elif reasons:
                status = "FILTERED"
            else:
                status = "NOT_FOUND"
            attempt = {"provider": provider, "status": status, "reasons": sorted(reasons)}
            attempts.append(attempt)
            log_specialist_task_end(
                task_id=task_id, specialist_name=self.agent_name, selected_mcp_server=provider,
                selected_tool=tool, start_time=started, status="FAILED" if status == "ERROR" else "COMPLETED",
                raw_response={**attempt, "received": len(rows), "count": len(all_normalized_offers)},
            )
            if status == "FOUND":
                chosen_provider = provider
                provider_display_name = "Fli (Google Flights)" if primary else "OctoTrip"
                raw_response = extract_raw_json(response.get("data"))
                break
            # Never retry a denial or expand a valid zero-result search.
            if status == "NOT_FOUND" or failure in ("quota", "access"):
                break

        if not all_normalized_offers:
            # Preserve the primary cause when the fallback cannot supply a usable fare.
            outcome = next((a for a in attempts if a["reasons"] != ["unavailable"]), attempts[0])
            status = outcome["status"]
            reason = ", ".join(outcome["reasons"])
            if status == "ERROR":
                summary = "Flight search failed (" + ("Gateway Timeout" if reason == "timeout" else reason) + ")."
            elif status == "FILTERED":
                summary = f"Flight offers rejected ({reason})."
            else:
                summary = f"No commercial flights available in the search results for {origin} to {destination} on {dep_date}."
            return FlightAgentOutput(
                success=status != "ERROR", error=summary if status == "ERROR" else None,
                summary=summary, flights=[],
                data={"count": 0, "flights": [], "status": status, "attempts": attempts,
                      "notice": summary, "origin": origin, "destination": destination,
                      "departure_date": dep_date, "cabin_class": mapped_cabin, "max_stops": mapped_stops,
                      "provider": outcome["provider"]},
                execution_time_ms=(time.time() - start_time) * 1000.0,
            )

        # ---------------------------------------------------------------------
        # 4. Ranking and Output Synthesis
        # ---------------------------------------------------------------------
        ranked = rank_flight_offers(all_normalized_offers)
        ranked_matching = [o for o in ranked["best_value"] if o.route_match]
        ranked_non_matching = [o for o in ranked["best_value"] if not o.route_match]
        ordered_offers = ranked_matching + ranked_non_matching if ranked_matching else ranked["best_value"]
        flight_dicts = [offer.model_dump() for offer in ordered_offers]

        elapsed_ms = (time.time() - start_time) * 1000.0
        best_opt = ordered_offers[0]
        cheapest_opt = ranked["cheapest"][0] if ranked["cheapest"] else best_opt
        fastest_opt = ranked["fastest"][0] if ranked["fastest"] else best_opt

        is_rt = any(o.is_round_trip for o in all_normalized_offers)
        trip_type_str = "round-trip" if is_rt else "one-way"
        price_suffix = "total round-trip" if is_rt else "one-way"

        duration_details = (
            f"{best_opt.duration_formatted} total (outbound: {best_opt.outbound_duration_formatted or 'N/A'}, "
            f"return: {best_opt.inbound_duration_formatted or 'N/A'})"
            if is_rt and best_opt.outbound_duration_formatted
            else best_opt.duration_formatted
        )

        route_validation_note = ""
        if any(not o.route_match for o in all_normalized_offers):
            route_validation_note = " Note: Some results had airport/route mismatches and have been flagged."

        best_airline_str = best_opt.outbound_airline or best_opt.airline
        if is_rt and best_opt.inbound_airline and best_opt.inbound_airline != best_opt.outbound_airline:
            best_airline_str = f"Outbound: {best_opt.outbound_airline}, Return: {best_opt.inbound_airline}"

        category_notes: List[str] = []
        if best_opt.provider_flight_id == cheapest_opt.provider_flight_id == fastest_opt.provider_flight_id:
            category_notes.append(
                f"Option {best_opt.flight_number or 'opt'} ({best_airline_str}) is simultaneously ranked as Best Value, Cheapest, and Fastest "
                f"because it combines the lowest verified fare of {best_opt.price:.2f} {best_opt.currency} "
                f"with the shortest overall journey duration ({duration_details}) and 0 layover stops."
            )
        elif best_opt.provider_flight_id == cheapest_opt.provider_flight_id:
            category_notes.append(
                f"Option {best_opt.flight_number or 'opt'} ({best_airline_str}) is both Best Value and Cheapest due to offering the lowest verified fare ({best_opt.price:.2f} {best_opt.currency}) with optimal travel time."
            )
        elif best_opt.provider_flight_id == fastest_opt.provider_flight_id:
            category_notes.append(
                f"Option {best_opt.flight_number or 'opt'} ({best_airline_str}) is both Best Value and Fastest due to offering the shortest journey duration."
            )
        category_note_str = f" {' '.join(category_notes)}" if category_notes else ""

        summary = (
            f"Found {len(all_normalized_offers)} {trip_type_str} flight option(s) between "
            f"{origin} and {destination} via {provider_display_name}. "
            f"Best Value: {best_airline_str} ({best_opt.flight_number or 'N/A'}) at {best_opt.price:.2f} {best_opt.currency} {price_suffix} ({duration_details}); "
            f"Cheapest: {cheapest_opt.outbound_airline or cheapest_opt.airline} at {cheapest_opt.price:.2f} {cheapest_opt.currency} {price_suffix}; "
            f"Fastest: {fastest_opt.outbound_airline or fastest_opt.airline} ({fastest_opt.duration_formatted} total).{category_note_str}{route_validation_note}"
        )

        ranked_highlights = {
            "best_value": best_opt.model_dump(),
            "cheapest": cheapest_opt.model_dump(),
            "fastest": fastest_opt.model_dump(),
        }

        output_obj = FlightAgentOutput(
            success=True,
            error=None,
            summary=summary,
            flights=flight_dicts,
            data={
                "attempts": attempts,
                "status": "FOUND",
                "count": len(all_normalized_offers),
                "flights": flight_dicts,
                "ranked_highlights": ranked_highlights,
                "category_overlap_explanation": " ".join(category_notes) if category_notes else None,
                "ranked": {
                    "best_value": [f.model_dump() for f in ranked["best_value"]],
                    "cheapest": [f.model_dump() for f in ranked["cheapest"]],
                    "fastest": [f.model_dump() for f in ranked["fastest"]],
                    "fewest_stops": [f.model_dump() for f in ranked["fewest_stops"]],
                },
                "provider": chosen_provider,
                "provider_display_name": provider_display_name,
                "raw_response": raw_response,
            },
            execution_time_ms=elapsed_ms,
        )

        return output_obj

    def execute_separate_roundtrip_legs(
        self,
        departure_iata: str,
        arrival_iata: str,
        flight_date: str,
        return_date: Optional[str] = None,
        adults: int = 1,
        children: int = 0,
        infants: int = 0,
        trip_class: str = "Y",
        currency: str = "INR",
        bypass_cache: bool = False,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Executes individual one-way flight searches for Outbound (Going) and Return (Inbound) legs.
        Identifies the best cheapest for Going and Returning, and returns full lists of both.
        """
        denied = None

        def search_leg(**params):
            if denied:
                return FlightAgentOutput(
                    success=False, summary="Search stopped after provider denial.",
                    data={"status": "ERROR", "attempts": [], "reasons": [denied]},
                )
            try:
                return self.execute(**params)
            except Exception as exc:
                return FlightAgentOutput(
                    success=False, summary="Flight search failed.", flights=[],
                    data={"status": "ERROR", "attempts": [
                        {"provider": "none", "status": "ERROR", "reasons": [_failure_reason(exc)]}
                    ]},
                )

        outbound_res = search_leg(
            departure_iata=departure_iata,
            arrival_iata=arrival_iata,
            flight_date=flight_date,
            return_date=None,
            adults=adults,
            children=children,
            infants=infants,
            trip_class=trip_class,
            currency=currency,
            bypass_cache=bypass_cache,
            **kwargs,
        )

        outbound_offers = []
        if outbound_res.success and outbound_res.flights:
            for f in outbound_res.flights:
                f_dict = f if isinstance(f, dict) else f.model_dump()
                f_dict["direction"] = "outbound"
                f_dict["journey_label"] = f"Going ({departure_iata} ➔ {arrival_iata})"
                f_dict["is_round_trip"] = bool(return_date)
                outbound_offers.append(f_dict)
            outbound_offers.sort(key=lambda x: float(x.get("price") or 0))
            if outbound_offers:
                min_p = float(outbound_offers[0].get("price") or 0)
                for f in outbound_offers:
                    f["is_lowest_price"] = (float(f.get("price") or 0) == min_p)

        # 2. Returning leg
        return_offers = []
        if return_date:
            denied = next((reason for attempt in (outbound_res.data or {}).get("attempts", [])
                           for reason in attempt["reasons"] if reason in ("access", "quota")), None)
            return_res = search_leg(
                departure_iata=arrival_iata,
                arrival_iata=departure_iata,
                flight_date=return_date,
                return_date=None,
                adults=adults,
                children=children,
                infants=infants,
                trip_class=trip_class,
                currency=currency,
                bypass_cache=bypass_cache,
                **kwargs,
            )
            if return_res.success and return_res.flights:
                for f in return_res.flights:
                    f_dict = f if isinstance(f, dict) else f.model_dump()
                    f_dict["direction"] = "return"
                    f_dict["journey_label"] = f"Returning ({arrival_iata} ➔ {departure_iata})"
                    f_dict["is_round_trip"] = True
                    return_offers.append(f_dict)
                return_offers.sort(key=lambda x: float(x.get("price") or 0))
                if return_offers:
                    min_p = float(return_offers[0].get("price") or 0)
                    for f in return_offers:
                        f["is_lowest_price"] = (float(f.get("price") or 0) == min_p)

        all_flights = outbound_offers + return_offers
        legs = {"outbound": _leg_outcome(outbound_res)}
        if return_date:
            legs["return"] = _leg_outcome(return_res)
        statuses = {leg["status"] for leg in legs.values()}
        status = next(s for s in ("FOUND", "ERROR", "FILTERED", "NOT_FOUND") if s in statuses)
        if all_flights and len(statuses) > 1:
            status = "PARTIAL"
        provider = ((outbound_res if outbound_offers or not return_date else return_res).data or {}).get("provider", "none")
        
        notices = []
        if not outbound_offers and outbound_res.summary:
            notices.append(f"Outbound: {outbound_res.summary}")
        if return_date and not return_offers and return_res and return_res.summary:
            notices.append(f"Return: {return_res.summary}")
        combined_notice = " ".join(notices) if notices else None

        return {
            "success": status != "ERROR",
            "legs": legs,
            "outbound_flights": outbound_offers,
            "return_flights": return_offers,
            "all_flights": all_flights,
            "cheapest_outbound": outbound_offers[0] if outbound_offers else None,
            "cheapest_return": return_offers[0] if return_offers else None,
            "provider": provider,
            "notice": combined_notice,
            "status": status,
        }

    def search_dates(
        self,
        origin: str,
        destination: str,
        start_date: str,
        end_date: str,
        trip_duration: int = 3,
        is_round_trip: bool = False,
        currency: str = "INR",
        **kwargs,
    ) -> Dict[str, Any]:
        """Query flight date fare calendar via Fli MCP server."""
        remote_mcp_manager.ensure_initialized()
        fli_tool = next(
            (name for name in remote_mcp_manager._tools_cache if name.startswith("fli_search_dates") or name == "fli_search_dates" or name == "search_dates"),
            "fli_search_dates",
        )

        orig_code = resolve_airport_code(str(origin)) or str(origin).upper()
        dest_code = resolve_airport_code(str(destination)) or str(destination).upper()

        args: Dict[str, Any] = {
            "origin": orig_code,
            "destination": dest_code,
            "start_date": start_date,
            "end_date": end_date,
            "trip_duration": trip_duration,
            "is_round_trip": is_round_trip,
            "currency": currency,
        }

        try:
            res = remote_mcp_manager.execute_tool(
                agent_name=self.agent_name,
                tool_name=fli_tool,
                arguments=args,
            )

            if not res.get("success"):
                return {
                    "success": False,
                    "error": res.get("error") or "Failed to search flight dates",
                    "provider": "fli",
                    "dates": [],
                }

            raw_data = res.get("data")
            parsed = extract_raw_json(raw_data)
            dates_list = []
            if isinstance(parsed, dict) and "dates" in parsed:
                dates_list = parsed["dates"]
            elif isinstance(parsed, list):
                dates_list = parsed

            return {
                "success": True,
                "provider": "fli",
                "provider_display_name": "Fli (Google Flights)",
                "origin": orig_code,
                "destination": dest_code,
                "dates": dates_list,
                "count": len(dates_list),
                "date_range": f"{start_date} to {end_date}",
            }
        except Exception as e:
            logger.error(f"[{self.agent_name}] search_dates exception: {e}")
            return {
                "success": False,
                "error": str(e),
                "provider": "fli",
                "dates": [],
            }
