import {Plane, Building2, MapPin, Landmark} from "lucide-react"
import {Props, Panel, Card, price} from "./shared"
import {RenderFormattedBlocks} from "../FormattedOutputViewer"
import {useTripStore} from "../../store/useTripStore"
import {quotaMessage} from "../../types/trip"

const providers={fli:"Fli",octotrip:"OctoTrip",geoapify:"Geoapify",apify:"Apify",openmeteo:"Open-Meteo",
  weatherapi:"WeatherAPI",currency:"Frankfurter",hasdata:"HasData",maqami:"MAQAMI",ticketlens:"TicketLens",obo:"OBO"}

export function OverviewTab({trip}:Props){
  const select=useTripStore(s=>s.setActiveTab)
  const summaries=[
    ["flights","Flights",Plane],["hotels","Hotels",Building2],
    ["routes","Routes",MapPin],["attractions","Attractions",Landmark]
  ] as const
  const b=trip.budget
  return <Panel title="Trip Overview">
    {!!trip.provider_issues?.length && <section role="status" className="mb-4 rounded-xl bg-amber-50 p-3 text-sm text-amber-950">
      <strong>Some trip information is unavailable</strong>
      {trip.provider_issues.map(({provider,reason})=><p key={provider}>{providers[provider]} · {quotaMessage(reason)}</p>)}
    </section>}
    <div className="grid gap-5 lg:grid-cols-3">
      <div className="min-w-0 space-y-5 lg:col-span-2">
        <p className="rounded-xl bg-emerald-50 text-emerald-950 p-3">Generated suggestions. Confirm availability and quote coverage with providers.</p>
        <RenderFormattedBlocks content={trip.final_response || trip.overview}/>
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
          {summaries.map(([key,label,Icon])=><button key={key} onClick={()=>select(key==="routes"?"map":key)}
            className="rounded-xl border border-stone-200 bg-white p-3 text-left hover:border-emerald-700">
            <Icon className="text-emerald-800 mb-2" size={18}/>{label} · {trip[key].length}
          </button>)}
        </div>
        {trip.itinerary.length>0 && <Card title="Itinerary preview">
          {trip.itinerary.slice(0,3).map(d=><p key={d.day}><b>Day {d.day}</b> · {d.title}</p>)}
          <button className="font-semibold text-emerald-800" onClick={()=>select("itinerary")}>View all days →</button>
        </Card>}
      </div>
      <aside className="space-y-4">
        <Card title={b.estimated_total==null?"Partial budget":"Estimated total"}>
          {b.estimated_total==null?<p>Known subtotal · {price(b.known_subtotal,b.currency)}. Some costs are missing or cannot be combined.</p>:
            <p className="text-xl font-semibold">{price(b.estimated_total,b.currency)}</p>}
          <button className="font-semibold text-emerald-800" onClick={()=>select("budget")}>View breakdown →</button>
        </Card>
        {trip.weather.length>0 && <Card title="Weather">
          <p>{trip.weather.map(w=>w.city).filter(Boolean).join(" · ")}</p>
          <button className="font-semibold text-emerald-800" onClick={()=>select("weather")}>View conditions and sources →</button>
        </Card>}
      </aside>
    </div>
  </Panel>
}
