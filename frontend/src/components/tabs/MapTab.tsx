import {Props, Panel, Card, External} from "./shared"
export function MapTab({trip}:Props){
  return <Panel title="Route map">
    <ol className="border-l-2 border-emerald-700 ml-3 space-y-5">
    {trip.destinations.map((city,i)=><li key={i} className="flex gap-3 items-center -ml-3"><span className="rounded-full bg-[#1B4332] text-white text-center w-6 h-6">{i+1}</span><External label={"Find "+city+" on Google Maps"}
      url={"https://www.google.com/maps/search/?api=1&query="+encodeURIComponent(city)}/></li>)}
    </ol>
    {trip.routes.map((r,i)=><Card key={i} title={[r.origin,r.destination].filter(Boolean).join(" → ")||"Route"}>
      <p>{r.mode} {r.distance_km!=null && r.distance_km+" km"} {r.duration_minutes!=null && r.duration_minutes+" minutes"}</p>
    </Card>)}
  </Panel>
}
