import {useState} from "react"
import {Props, Panel, Card, price, External} from "./shared"
export function FlightsTab({trip}:Props){
 const [direction,setDirection]=useState("all")
 const flights=trip.flights.filter(f=>direction==="all" || f.direction===direction || f.journey_scope==="round_trip")
 return <Panel title="Flight Details">
  {trip.flights.some(f=>f.direction==="return") && <div className="flex flex-wrap gap-2">
    {["all","outbound","return"].map(d=><button key={d} aria-pressed={direction===d} onClick={()=>setDirection(d)}
      className="capitalize rounded-xl border border-stone-200 px-4 py-2 aria-pressed:bg-[#1B4332] aria-pressed:text-white">{d}</button>)}
  </div>}
  {!flights.length && <p>No flight options to display.</p>}
  {flights.map((f,i)=><Card key={i} title={[f.airline,f.flight_number].filter(Boolean).join(" ")||"Flight option"}>
    <div className="flex flex-wrap justify-between gap-3">
      <div><b>{f.origin??"—"} → {f.destination??"—"}</b> · {f.journey_scope==="round_trip"?"Round trip":f.journey_scope==="one_way"?"One way · "+(f.direction??""):"Journey coverage unknown"}
      <p>{f.departure_date} {f.departure_time} {f.arrival_time && "→ "} {f.arrival_date} {f.arrival_time} {f.duration_formatted}</p>
      {f.return_departure_date && <p>Return · {f.return_origin} {f.return_departure_date} {f.return_departure_time} → {f.return_destination} {f.return_arrival_date} {f.return_arrival_time}</p>}
      {f.stops!=null && <p>{f.stops} stops</p>}</div>
      <div className="rounded-xl p-3 bg-emerald-50 text-emerald-950">
        <b>{price(f.journey_scope==="round_trip"?f.total_round_trip_price??f.price:f.price,f.currency)}</b>
        <p>{f.fare_scope==="group"?"Group fare":f.fare_scope==="per_passenger"?"Per passenger":"Passenger coverage unknown"}</p>
        {f.price_source??"Source unknown"} {f.provider}
      </div>
    </div>
    <p>{f.baggage}</p><External url={f.booking_url}/>
  </Card>)}
 </Panel>
}
