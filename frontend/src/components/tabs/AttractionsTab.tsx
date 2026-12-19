import {useState} from "react"
import {Props, Panel, Card, External} from "./shared"
export function AttractionsTab({trip}:Props){
  const [search,setSearch]=useState("")
  const places=trip.attractions.filter(a=>[a.name,a.address,a.city].join(" ").toLowerCase().includes(search.trim().toLowerCase()))
  return <Panel title="Attractions">
    <label>Search attractions<input className="field" type="search" value={search} onChange={e=>setSearch(e.target.value)}/></label>
    {!places.length && <p>No attractions to display.</p>}
    <div className="grid gap-4 md:grid-cols-2">{places.map((a,i)=>
      <Card key={i} title={a.name??"Attraction"}>
        <p>{a.city} {a.address}</p><p>{a.description}</p>
        <p>{a.rating==null?"Rating unavailable":"Customer rating · "+a.rating+(a.rating_scale?"/"+a.rating_scale:"")}</p>
        {a.fame_score!=null && <p>Fame score · {a.fame_score}</p>}
        <External url={a.website} label="Website"/>
      </Card>)}</div>
  </Panel>
}
