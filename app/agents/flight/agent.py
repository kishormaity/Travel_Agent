from app.core import operations as ops
from app.core import flight_verification as verification
from app.core.provider_limits import stop, usage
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


_leg_slots = threading.BoundedSemaphore(4)
_parallel_pairs = threading.BoundedSemaphore(2)


from app.core.config import settings


def _ensure_fli_running():
    from app.main import _ensure_fli_running as start
    return start()


class FlightAgent:
    """
    Specialized agent responsible for searching, normalizing, and ranking flight options.
    Implements multi-provider strategy: prefers Fli (Google Flights MCP) when healthy;
    falls back to OctoTrip when Fli is offline or unavailable.
    Includes in-memory search deduplication caching, bounded retries, and airport code normalization.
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
        bypass_cache = kwargs.get("bypass_cache", False)

        # Support alias names from planners/schemas
        raw_origin = departure_iata or kwargs.get("origin")
        raw_destination = arrival_iata or kwargs.get("destination")
        dep_date = flight_date or kwargs.get("departure_date") or kwargs.get("start_date")
        ret_date = return_date or kwargs.get("return_date") or kwargs.get("end_date")
        preferred_currency = currency or kwargs.get("preferred_currency") or "INR"

        # ---------------------------------------------------------------------
        # Airport Code Normalization and Strict Validation
        # ---------------------------------------------------------------------
        origin = resolve_airport_code(str(raw_origin), context_hint=str(raw_origin)) if raw_origin else None
        destination = resolve_airport_code(str(raw_destination), context_hint=str(raw_destination)) if raw_destination else None

        if not origin or not destination or origin == destination:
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

        def matches_request(offer):
            # Both provider paths must enforce the same constraints before ranking.
            if not offer.route_match:
                return False
            if kwargs.get("cabin_class"):
                if (offer.origin, offer.destination) != (origin, destination):
                    return False
                if offer.departure_date and offer.departure_date != dep_date:
                    return False
                if offer.passenger_count and offer.passenger_count != adults + children + infants:
                    return False
            maximum = {"NON_STOP": 0, "ONE_STOP": 1, "TWO_PLUS_STOPS": 2}.get(mapped_stops)
            if maximum is not None and max(offer.stops, offer.inbound_stops,
                                           len(offer.segments)-1, len(offer.inbound_segments)-1) > maximum:
                return False
            if maximum == 0 and not offer.is_direct:
                return False
            fare = (offer.fare_type or "").upper().replace("_", " ")
            if mapped_cabin == "ECONOMY":
                return not any(word in fare for word in ("PREMIUM ECONOMY", "BUSINESS", "FIRST")) and fare not in {"W","J","C","F"}
            allowed = {"PREMIUM_ECONOMY": ("PREMIUM ECONOMY", "W"), "BUSINESS": ("BUSINESS", "J", "C"),
                       "FIRST": ("FIRST", "F")}[mapped_cabin]
            return allowed[0] in fare or fare in allowed[1:]

        # Real-time search: No caching, always query live providers
        # The HTTP lifespan owns discovery. Only standalone callers bootstrap here.
        if not remote_mcp_manager._initialized:
            if settings.provider_enabled("fli"):
                _ensure_fli_running()
        remote_mcp_manager.ensure_initialized()

        all_normalized_offers: List[NormalizedFlightOffer] = []
        raw_response: Any = None
        chosen_provider: str = "none"
        provider_display_name: str = "None"
        fli_error: Optional[str] = None
        ot_error: Optional[str] = None
        not_found_advice: Optional[str] = None
        failure_kind = "provider_failure"

        def failed(kind, provider="fli"):
            return FlightAgentOutput(
                success=False, error=kind, summary="Flight search unavailable.",
                flights=[], data={"provider": provider, "status": kind, "count": 0, "flights": []},
                execution_time_ms=(time.time() - start_time) * 1000.0,
            )

        if verification.MODE and verification.throttled.is_set():
            stop()
        if verification.MODE and verification.denied.is_set():
            return failed("access_denied", "none")

        # ---------------------------------------------------------------------
        # 1. Primary Flight Provider: Fli (Google Flights MCP)
        # ---------------------------------------------------------------------
        fli_tool = next(
            (name for name in remote_mcp_manager._tools_cache if name == "fli_search_flights" or name == "search_flights"),
            None,
        )

        if not settings.provider_enabled("fli"):
            fli_tool = None
        if fli_tool:
            logger.info(
                f"[{self.agent_name}] Initiating Fli flight search: origin={origin}, dest={destination}, "
                f"dep_date={dep_date}, return_date={ret_date}, adults={adults}, currency={preferred_currency}"
            )
            fli_args: Dict[str, Any] = {
                "origin": origin,
                "destination": destination,
                "departure_date": dep_date,
                "cabin_class": self._map_cabin_class(kwargs.get("cabin_class") or trip_class),
                "max_stops": self._map_max_stops(kwargs.get("max_stops", "ANY")),
                "passengers": max(1, adults),
                "children": max(0, children),
                "infants_in_seat": max(0, infants),
                "currency": preferred_currency,
            }
            if ret_date:
                fli_args["return_date"] = ret_date

            t0 = log_specialist_task_start(
                task_id=task_id,
                specialist_name=self.agent_name,
                selected_mcp_server="fli",
                selected_tool=fli_tool,
                arguments=fli_args,
            )

            try:
                fli_res = remote_mcp_manager.execute_tool(
                    agent_name=self.agent_name,
                    tool_name=fli_tool,
                    arguments=fli_args,
                )
                logger.info(f"[{self.agent_name}] FLI success={bool(fli_res.get('success'))}")

                if fli_res.get("code") == "rate_limit":
                    if "fli" not in (usage.get() or {}).get("blocked", {}):
                        stop()
                    raise ops.QuotaExceeded()
                if fli_res.get("code") == "timeout":
                    failure_kind = "timeout"
                if fli_res.get("success"):
                    raw_data = fli_res.get("data")
                    parsed = extract_raw_json(raw_data)
                    if isinstance(parsed, dict):
                        status = parsed.get("http_status")
                        if status == 429:
                            stop("upstream_429", "fli")
                        if status in (401, 403):
                            return failed("access_denied")
                        if parsed.get("error_type") == "timeout":
                            failure_kind = "timeout"
                        if isinstance(status, int) and 300 <= status < 400:
                            return failed("redirect_blocked")
                    if isinstance(parsed, dict) and (parsed.get("success") is False or parsed.get("error")):
                        raise ValueError("Provider reported a failed flight search")
                    flights_list = []
                    if isinstance(parsed, dict) and "flights" in parsed:
                        flights_list = parsed["flights"]
                    elif isinstance(parsed, list):
                        flights_list = parsed
                    else:
                        raise ValueError("Malformed Fli response")

                    logger.info(f"[{self.agent_name}] Fli returned {len(flights_list)} raw flight offers.")

                    mapped_cabin = fli_args.get("cabin_class", "ECONOMY")
                    mapped_stops = fli_args.get("max_stops", "ANY")

                    def _filter_and_normalize(items: list) -> List[NormalizedFlightOffer]:
                        res_list = []
                        for item in items:
                            try:
                                offer = normalize_fli_flight(
                                    item=item,
                                    origin_hint=origin,
                                    dest_hint=destination,
                                    preferred_currency=preferred_currency,
                                    adults=adults,
                                    children=children,
                                    infants=infants,
                                    is_round_trip_requested=bool(ret_date),
                                )

                                if not offer.segments or not matches_request(offer):
                                    continue
                                res_list.append(offer)
                            except Exception as ne:
                                logger.warning(f"[{self.agent_name}] Error normalizing Fli flight item: {ne}")
                        return res_list

                    all_normalized_offers = _filter_and_normalize(flights_list)

                    if not all_normalized_offers:
                        not_found_advice = f"No matching flights returned for {origin} to {destination} on {dep_date}."
                    if all_normalized_offers:
                        chosen_provider = "fli"
                        provider_display_name = "Fli (Google Flights)"
                        raw_response = parsed
                        log_specialist_task_end(
                            task_id=task_id,
                            specialist_name=self.agent_name,
                            selected_mcp_server="fli",
                            selected_tool=fli_tool,
                            start_time=t0,
                            status="COMPLETED",
                            raw_response={"count": len(all_normalized_offers)},
                        )
                    else:
                        log_specialist_task_end(
                            task_id=task_id,
                            specialist_name=self.agent_name,
                            selected_mcp_server="fli",
                            selected_tool=fli_tool,
                            start_time=t0,
                            status="COMPLETED",
                            raw_response={"status": "NOT_FOUND", "notice": not_found_advice},
                        )
                else:
                    fli_error = fli_res.get("error") or "Fli tool returned failure"
                    log_specialist_task_end(
                        task_id=task_id,
                        specialist_name=self.agent_name,
                        selected_mcp_server="fli",
                        selected_tool=fli_tool,
                        start_time=t0,
                        status="FAILED",
                        raw_response=fli_res,
                    )
            except ops.QuotaExceeded:
                raise
            except Exception as e:
                fli_error = failure_kind if verification.MODE else str(e)
                logger.warning(f"[{self.agent_name}] Fli invocation exception: {e}")
                log_specialist_task_end(
                    task_id=task_id,
                    specialist_name=self.agent_name,
                    selected_mcp_server="fli",
                    selected_tool=fli_tool,
                    start_time=t0,
                    status="FAILED",
                    exception=e,
                )

        # ---------------------------------------------------------------------
        # 2. Fallback Flight Provider: OctoTrip (only if Fli had an error/outage or is not configured)
        # ---------------------------------------------------------------------
        if ops.quota_event.get() and ops.quota_event.get().is_set():
            raise ops.QuotaExceeded()
        if verification.MODE and verification.denied.is_set():
            return failed("access_denied", "none")
        if verification.MODE == "fli" and (fli_error or not fli_tool):
            return failed(failure_kind)
        if not settings.provider_enabled("octotrip"):
            ot_error = "Provider disabled"
        elif not all_normalized_offers and (fli_error or not fli_tool):
            if fli_error:
                logger.warning(f"[{self.agent_name}] Fli MCP unavailable. Falling back to OctoTrip...")

            octotrip_tool = next(
                (name for name in remote_mcp_manager._tools_cache if name in {"flight_octotrip_search", "octotrip_search"}),
                "flight_octotrip_search",
            )

            ot_args: Dict[str, Any] = {
                "origin": origin,
                "destination": destination,
                "departure_date": dep_date,
                "adults": max(1, min(adults, 9)),
                "children": max(0, min(children, 9)),
                "infants": max(0, min(infants, 9)),
                "trip_class": trip_class,
                "currency": preferred_currency,
            }
            if ret_date:
                ot_args["return_date"] = ret_date

            t0_ot = log_specialist_task_start(
                task_id=task_id,
                specialist_name=self.agent_name,
                selected_mcp_server=self.mcp_provider,
                selected_tool=octotrip_tool,
                arguments=ot_args,
            )

            max_retries = 0 if verification.MODE else 2
            ot_res: Optional[Dict[str, Any]] = None

            for attempt in range(max_retries + 1):
                ops.remaining()
                try:
                    ot_res = remote_mcp_manager.execute_tool(
                        agent_name=self.agent_name,
                        tool_name=octotrip_tool,
                        arguments=ot_args,
                    )
                    if ot_res.get("code")=="rate_limit":
                        if "octotrip" not in (usage.get() or {}).get("blocked", {}):
                            stop()
                        raise ops.QuotaExceeded()
                    if verification.MODE and verification.denied.is_set():
                        return failed("access_denied", "flight_octotrip")
                    if verification.MODE and ot_res.get("code") == "timeout":
                        return failed("timeout", "flight_octotrip")
                    if ot_res.get("success") and ot_res.get("data") is not None:
                        break
                except ops.QuotaExceeded:
                    raise
                except Exception as e:
                    logger.warning(f"[{self.agent_name}] OctoTrip attempt {attempt + 1} failed: {e}")
                if attempt < max_retries:
                    ops.pause(1.0 * (attempt + 1))

            try:
                if ot_res and ot_res.get("success") and ot_res.get("data") is not None:
                    raw_data = ot_res.get("data")
                    parsed = extract_raw_json(raw_data)
                    if isinstance(parsed, dict) and parsed.get("http_status") == 429:
                        stop("upstream_429", "octotrip")
                    if isinstance(parsed, dict) and parsed.get("http_status") in (401, 403):
                        return failed("access_denied", "flight_octotrip")
                    if isinstance(parsed, dict) and (parsed.get("success") is False or parsed.get("error")):
                        raise ValueError("Provider reported a failed flight search")
                    ot_results = []
                    if isinstance(parsed, dict) and ("results" in parsed or "flights" in parsed):
                        ot_results = parsed.get("results") or parsed.get("flights") or []
                    elif isinstance(parsed, list):
                        ot_results = parsed
                    else:
                        raise ValueError("Malformed OctoTrip response")

                    if not isinstance(ot_results, list):
                        raise ValueError("Malformed OctoTrip results")
                    for item in ot_results:
                        offer = normalize_octotrip_flight(
                            item=item,
                            origin_hint=origin,
                            dest_hint=destination,
                            adults=adults,
                            children=children,
                            infants=infants,
                            currency=preferred_currency,
                        )
                        if matches_request(offer):
                            all_normalized_offers.append(offer)

                    if all_normalized_offers:
                        chosen_provider = "flight_octotrip"
                        provider_display_name = "OctoTrip"
                        raw_response = parsed
                        log_specialist_task_end(
                            task_id=task_id,
                            specialist_name=self.agent_name,
                            selected_mcp_server=self.mcp_provider,
                            selected_tool=octotrip_tool,
                            start_time=t0_ot,
                            status="COMPLETED",
                            raw_response={"count": len(all_normalized_offers)},
                        )
                    else:
                        chosen_provider = "flight_octotrip"
                        provider_display_name = "OctoTrip"
                        not_found_advice = f"No commercial flights available in this search between {origin} and {destination} on {dep_date}."
                else:
                    ot_error = (ot_res.get("error") if ot_res else None) or "No data returned from OctoTrip MCP"
                    log_specialist_task_end(
                        task_id=task_id,
                        specialist_name=self.agent_name,
                        selected_mcp_server=self.mcp_provider,
                        selected_tool=octotrip_tool,
                        start_time=t0_ot,
                        status="FAILED",
                        raw_response=ot_res,
                    )
            except ops.QuotaExceeded:
                raise
            except Exception as e:
                ot_error = str(e)
                logger.error(f"[{self.agent_name}] OctoTrip processing exception: {e}")
                log_specialist_task_end(
                    task_id=task_id,
                    specialist_name=self.agent_name,
                    selected_mcp_server=self.mcp_provider,
                    selected_tool=octotrip_tool,
                    start_time=t0_ot,
                    status="FAILED",
                    exception=e,
                )

        # ---------------------------------------------------------------------
        # 3. Provider Outage / Clean Not-Found Handling
        # ---------------------------------------------------------------------
        if not all_normalized_offers:
            if (fli_error or not fli_tool) and ot_error:
                if verification.MODE:
                    return failed(failure_kind, "none")
                combined_err = f"All flight providers failed. Fli: {fli_error}; OctoTrip: {ot_error}"
                logger.error("Flight sources unavailable")
                return FlightAgentOutput(
                    success=False,
                    error=combined_err,
                    summary=f"Unable to retrieve flights between {origin} and {destination}. All providers failed ({combined_err}).",
                    flights=[],
                    data={"count": 0, "flights": [], "ranked": {}, "provider": "none", "provider_display_name": "None"},
                    execution_time_ms=(time.time() - start_time) * 1000.0,
                )

            clean_summary = not_found_advice or f"No flights found matching the requested filters for {origin} ➔ {destination} on {dep_date}."
            logger.info(f"[{self.agent_name}] Clean search completed: 0 matching flights found. Notice: {clean_summary}")
            return FlightAgentOutput(
                success=True,
                error=None,
                summary=clean_summary,
                flights=[],
                data={
                    "count": 0,
                    "flights": [],
                    "status": "NOT_FOUND",
                    "notice": clean_summary,
                    "origin": origin,
                    "destination": destination,
                    "departure_date": dep_date,
                    "cabin_class": mapped_cabin,
                    "max_stops": mapped_stops,
                    "provider": chosen_provider if chosen_provider != "none" else "fli",
                    "provider_display_name": provider_display_name if chosen_provider != "none" else "Fli (Google Flights)",
                },
                execution_time_ms=(time.time() - start_time) * 1000.0,
            )

        # ---------------------------------------------------------------------
        # 4. Ranking and Output Synthesis
        # ---------------------------------------------------------------------
        unique = {}
        for row in all_normalized_offers:
            unique.setdefault(row.model_dump_json(exclude={"raw_metadata"}), row)
        all_normalized_offers = list(unique.values())
        ranked = rank_flight_offers(all_normalized_offers)
        ordered_offers = list(ranked["best_value"])
        for offer in all_normalized_offers:
            if offer not in ordered_offers:
                ordered_offers.append(offer)
        ordered_offers.sort(key=lambda o: not o.route_match)
        flight_dicts = [offer.model_dump() for offer in ordered_offers]
        elapsed_ms = (time.time() - start_time) * 1000.0
        summary = f"Retrieved {len(flight_dicts)} options via {provider_display_name}. Check fare scope and route."
        ranked_highlights = {key: values[0].model_dump() for key, values in ranked.items() if values}

        output_obj = FlightAgentOutput(
            success=True,
            error=None,
            summary=summary,
            flights=flight_dicts,
            data={
                "count": len(flight_dicts),
                "flights": flight_dicts,
                "ranked_highlights": ranked_highlights,
                "category_overlap_explanation": None,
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
        from concurrent.futures import ThreadPoolExecutor
        from contextvars import copy_context

        def search(origin,destination,day):
            try:
                if not _leg_slots.acquire(timeout=ops.remaining()):
                    raise TimeoutError()
                try:
                    ops.remaining()
                    return self.execute(departure_iata=origin,arrival_iata=destination,
                                        flight_date=day,return_date=None,adults=adults,
                                        children=children,infants=infants,trip_class=trip_class,
                                        currency=currency,bypass_cache=bypass_cache,**kwargs)
                finally:
                    _leg_slots.release()
            except Exception:
                return FlightAgentOutput(success=False,error="Leg unavailable",summary="Leg unavailable",
                                         flights=[],data={},execution_time_ms=0)

        if return_date and _parallel_pairs.acquire(blocking=False):
            # Join before releasing the parent reservation, including on deadline expiry.
            try:
                with ThreadPoolExecutor(max_workers=1,thread_name_prefix="flight-leg") as pool:
                    outbound = pool.submit(copy_context().run,search,departure_iata,arrival_iata,flight_date)
                    return_res = search(arrival_iata,departure_iata,return_date)
                    outbound_res = outbound.result()
            finally:
                _parallel_pairs.release()
        else:
            outbound_res = search(departure_iata,arrival_iata,flight_date)
            if return_date:
                return_res = search(arrival_iata,departure_iata,return_date)

        def order_leg(rows):
            from app.schemas.pricing import positive
            priced = [r for r in rows if r.get("currency") and positive(r.get("price"))]
            if len({(r["currency"], r.get("fare_scope")) for r in priced}) == 1:
                rows.sort(key=lambda r: positive(r["price"]) if r in priced else float("inf"))
                for r in rows:
                    r["is_lowest_price"] = r in priced and r["price"] == rows[0]["price"]

        outbound_offers = []
        if outbound_res.success and outbound_res.flights:
            for f in outbound_res.flights:
                f_dict = f.copy() if isinstance(f, dict) else f.model_dump()
                f_dict["direction"] = "outbound"
                f_dict["journey_label"] = f"Going ({departure_iata} ➔ {arrival_iata})"
                f_dict.update(is_round_trip=False, journey_scope="one_way", round_trip_requested=bool(return_date))
                outbound_offers.append(f_dict)
            order_leg(outbound_offers)

        # 2. Returning leg
        return_offers = []
        if return_date:
            if return_res.success and return_res.flights:
                for f in return_res.flights:
                    f_dict = f.copy() if isinstance(f, dict) else f.model_dump()
                    f_dict["direction"] = "return"
                    f_dict["journey_label"] = f"Returning ({arrival_iata} ➔ {departure_iata})"
                    f_dict.update(is_round_trip=False, journey_scope="one_way", round_trip_requested=bool(return_date))
                    return_offers.append(f_dict)
                order_leg(return_offers)

        legs = [outbound_res]
        if return_date:
            legs.append(return_res)
        errors = [leg.error or leg.summary or "Flight search failed" for leg in legs if not leg.success]
        if errors and not (outbound_offers or return_offers):
            return {"success": False, "error": "; ".join(errors), "all_flights": []}

        all_flights = outbound_offers + return_offers
        provider = (outbound_res.data.get("provider") if outbound_res.data else None) or "fli"
        
        notices = []
        if not outbound_offers and outbound_res.summary:
            notices.append(f"Outbound: {outbound_res.summary}")
        if return_date and not return_offers and return_res and return_res.summary:
            notices.append(f"Return: {return_res.summary}")
        combined_notice = " ".join(notices) if notices else None

        return {
            "success": True,
            "outbound_flights": outbound_offers,
            "return_flights": return_offers,
            "all_flights": all_flights,
            "cheapest_outbound": next((r for r in outbound_offers if r.get("is_lowest_price")), None),
            "cheapest_return": next((r for r in return_offers if r.get("is_lowest_price")), None),
            "provider": provider,
            "notice": combined_notice,
            "status": "NOT_FOUND" if not all_flights else (
                "PARTIAL" if return_date and not (outbound_offers and return_offers) else "FOUND"),
            "leg_errors": errors,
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
        if not settings.provider_enabled("fli"):
            return {"success":False,"error":"Provider disabled","provider":"fli"}
        remote_mcp_manager.ensure_initialized()
        fli_tool = next(
            (name for name in remote_mcp_manager._tools_cache if name == "fli_search_dates" or name == "search_dates"),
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
            from app.schemas.pricing import positive
            if isinstance(parsed, dict) and (parsed.get("success") is False or parsed.get("error")):
                raise ValueError("Provider reported a failed calendar search")
            dates_list = []
            if isinstance(parsed, dict) and "dates" in parsed:
                dates_list = parsed["dates"]
            elif isinstance(parsed, list):
                dates_list = parsed
            else:
                raise ValueError("Malformed date search response")
            for row in dates_list:
                price = positive(row.get("price"))
                row.update(price=price, currency=row.get("currency"), fare_scope="unknown",
                           journey_scope="round_trip" if is_round_trip else "one_way",
                           price_source="retrieved" if price else "unavailable", provider="fli")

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
