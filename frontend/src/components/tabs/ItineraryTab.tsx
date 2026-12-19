import {BookingDemo} from "../BookingDemo"
import {useState} from "react"
import {RenderFormattedBlocks} from "../FormattedOutputViewer"
import {Props, Panel, Card, price} from "./shared"
export function ItineraryTab({trip}:Props){
  const [day,setDay]=useState(0)
  const [report,setReport]=useState(false)
  return <Panel title="Day-by-day itinerary">
    <p>Suggested schedule · confirm timings before travel.</p>
    <p>Booking unavailable. No reservations have been made through Wayfarer.</p>
    <BookingDemo key={trip.trip_id} tripId={trip.trip_id}/>
    {trip.planning && <Card title={"Schedule · "+trip.planning.feasibility}>
      {trip.planning.issues.map((issue,i)=><p key={i}>{issue}</p>)}
      {[...trip.planning.stays,...trip.planning.alternatives].map((h,i)=><div key={i} className="mt-3">
        <b>{i<trip.planning!.stays.length?"Stay suggestion":"Alternative"} · {h.name}</b>
        <p>{h.city} · {h.dates} · {price(h.amount,trip.budget.currency)}</p>
        <p>{h.minutes==null?"Travel time pending":h.minutes+" min activity circuit"} · {h.source} · {h.freshness}</p>
        {h.savings!=null && <p>Potential lodging savings {price(h.savings,trip.budget.currency)} before transport changes</p>}
        {h.missing.length>0 && <p>Confirm {h.missing.join(", ")}</p>}
      </div>)}
      <details><summary>Source details</summary>
        {trip.observations?.map((o,i)=><p key={i}>{o.source} · {o.tool} · {o.retrieved_at??"Time unknown"} · {o.freshness} {o.expires_at}</p>)}
      </details>
    </Card>}
    <button className="font-semibold text-emerald-800" onClick={()=>setReport(!report)}>{report?"Show day cards":"Read generated report"}</button>
    {report?<RenderFormattedBlocks content={trip.final_response}/>:<>
    <nav aria-label="Choose day" className="flex gap-2 flex-wrap">
      {[0,...trip.itinerary.map(d=>d.day)].map(n=><button key={n} aria-pressed={day===n} onClick={()=>setDay(n)}
        className="rounded-xl px-3 py-2 border border-stone-200 aria-pressed:bg-[#1B4332] aria-pressed:text-white">{n?"Day "+n:"All days"}</button>)}
    </nav>
    {trip.itinerary.filter(d=>!day || d.day===day).map(d=><details key={day+"-"+d.day} open={day===d.day||d.day===1} className="rounded-2xl border border-stone-200 bg-white p-5">
      <summary className="cursor-pointer font-semibold text-[#1B4332]">Day {d.day} · {d.title} {d.date}</summary>
      <p>{d.destination} {d.summary}</p>
      {d.transit && <p className="bg-emerald-50 rounded-lg p-3">Suggested transfer · {d.transit.from} → {d.transit.to} · {d.transit.mode}</p>}
      {d.activities.map((a,i)=><div key={i} className="mt-4 border-l-2 border-emerald-200 pl-4">
        <b>{a.time} {a.title}</b><p>{a.description}</p>
      </div>)}
    </details>)}
    {!trip.itinerary.length && <p>Schedule unavailable.</p>}
    </>}
  </Panel>
}
