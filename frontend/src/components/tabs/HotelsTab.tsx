import {Props, Panel, Card, price, External} from "./shared"
export function HotelsTab({trip}:Props){
 return <Panel title="Hotels & Stays">
   <p>Room suggestions assume two adults per room. Confirm occupancy and child policies with the hotel.</p>
   {!trip.hotels.length && <p>No accommodation options to display.</p>}
   <div className="grid gap-4 md:grid-cols-2">{trip.hotels.map((h,i)=><Card key={i} title={h.name??h.property_name??"Accommodation"}>
    <p>{h.city} {h.address}</p><p>{h.check_in_date} {h.check_in_time} {h.check_out_date && "→ "+h.check_out_date} {h.check_out_time}</p>
    {h.hotel_class!=null && <p>Hotel class {h.hotel_class}</p>}
    {h.rating!=null && <p>Guest rating {h.rating}</p>}
    <div className="p-3 bg-emerald-50 rounded-xl text-emerald-950">
      <p>Nightly · {price(h.price_per_night,h.currency)}</p>
      <p>Stay · {price(h.total_price,h.currency)}</p>
      {h.room_scope==="per_room"?"Per room":h.room_scope==="all_rooms"?"All rooms":"Room coverage unknown"} · {h.price_source??"Source unknown"}
    </div>
    <p>Requested rooms · {h.requested_rooms??trip.occupancy?.requested_rooms??"Unspecified"}<br/>
    Recommended rooms · {h.recommended_rooms??trip.occupancy?.recommended_rooms??"Unavailable"}</p>
    {h.amenities?.length ? <p>{h.amenities.slice(0,6).join(" · ")}</p> : null}
    <p>{h.data_source}</p><External url={h.booking_url}/>
   </Card>)}</div>
 </Panel>
}
