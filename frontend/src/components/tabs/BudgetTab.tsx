import {Props, Panel, Card, price} from "./shared"
export function BudgetTab({trip}:Props){
  const b=trip.budget
  return <Panel title="Budget breakdown">
    <div className="rounded-2xl p-6 bg-[#1B4332] text-white space-y-2">
      {b.estimated_total==null?<><h3 className="text-xl">Partial budget</h3>
        <p>Some costs are missing or cannot be combined. A total and budget comparison are unavailable.</p>
      </>:<>
        <h3 className="text-xl">Estimated total · {price(b.estimated_total,b.currency)}</h3>
        {b.is_within_budget!=null && <p>{b.is_within_budget?"Within budget":"Over budget"}</p>}
        {b.difference!=null && <p>Difference · {price(b.difference,b.currency)}</p>}
      </>}
      <p>Known subtotal · {price(b.known_subtotal,b.currency)}</p>
      {b.user_budget!=null && <p>Your budget · {price(b.user_budget,b.currency)}</p>}
    </div>
    {trip.planning?.separate.map((c,i)=><p key={i}>{c.name} excluded · {price(c.amount,c.currency)}</p>)}
    {b.categories.map((c,i)=><Card key={i} title={c.name+" · "+price(c.amount,c.currency)}>
      {b.estimated_total!=null && c.percentage!=null && <div className="flex gap-3 items-center">
        <div className="grow rounded-full bg-stone-100 h-2"><div className="h-2 bg-emerald-700 rounded-full" style={{width:c.percentage+"%"}}/></div>
        {c.percentage}%
      </div>}
      <p>{c.provenance} · {c.basis}</p>
      {c.stays?.map((s,j)=><p key={j}>{s.city} {s.check_in_date} – {s.check_out_date} · {price(s.amount,s.currency)} · {s.provenance} {s.basis} {s.room_scope?.replaceAll("_"," ")}</p>)}
    </Card>)}
  </Panel>
}
