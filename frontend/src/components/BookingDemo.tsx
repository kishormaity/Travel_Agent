import {useEffect,useState} from "react"
import {sandboxAction,sandboxDetail,sandboxHistory,type Component,type Simulation} from "../lib/api"

const control="rounded-xl border border-stone-300 bg-white px-3 py-2 disabled:opacity-50 hover:bg-stone-50"
const when=(date?:string)=>date?new Date(date).toLocaleString():"—"

function replan(part:Component|"transport"){
  const input=document.querySelector<HTMLInputElement>('#trip-workspace input[name="message"]')
  if(!input)return
  input.value="Please suggest alternatives for the "+part+" only. Keep the rest of the itinerary unchanged."
  input.focus()
  input.scrollIntoView({block:"center"})
}

export function SandboxDetails({item}:{item:Simulation}){
  const t=item.terms
  if(!t)return null
  const amount=(n:number)=>t.price.currency+" "+(n/100).toFixed(2)
  return <div className="space-y-2 wrap-anywhere">
    <p className="font-semibold">Sandbox status · {item.state}</p>
    <p>Trip revision {item.revision} · {item.native_id} · {t.adults} simulated {t.adults===1?"adult":"adults"}</p>
    {"legs" in t.product?t.product.legs.map(leg=><p key={leg.number}>{leg.number} · {leg.origin} → {leg.destination}
      <br/>{when(leg.departure)} – {when(leg.arrival)} · {leg.cabin} · {leg.baggage}</p>):
      <p>{t.product.city} · {t.product.check_in} to {t.product.check_out} · {t.product.category} · 1 room</p>}
    <p>Base {amount(t.price.base)} · Taxes {amount(t.price.taxes)} · Mandatory fees {amount(t.price.mandatory_fees)}</p>
    <p><strong>Simulated total {amount(t.price.total)}</strong> · {t.cancellation}</p>
    <p>{t.conditions}</p>
    <p>Offer expires {when(item.offer_expires_at)} · Approval {item.approval}
      {item.approval_expires_at && " · Approval expiry "+when(item.approval_expires_at)}</p>
    <p>Simulated payment · Not applicable. No money changes hands.</p>
    {item.reference && <p>Simulation reference · {item.reference} · Not valid for travel</p>}
    {item.attempt_id && <p>Sandbox attempt · {item.attempt_id}</p>}
    {item.state==="STATUS_UNKNOWN" && <p>Outcome unknown. No automatic retry or replacement. Check the existing attempt.</p>}
    {item.state==="PREPARING" && <p>Pending simulation. No outcome has been verified.</p>}
    {item.state==="FAILED" && <p>{item.preparation_expired?"The offer expired during preparation.":"The simulated supplier declined this component."}</p>}
    {item.state==="EXPIRED" && <p>Offer or approval expired, superseded or changed. Review a current offer.</p>}
    {item.events && <ol className="border-l-2 border-amber-300 pl-3">{item.events.map((e,i)=>
      <li key={i}>{when(e.created_at)} · {e.state}</li>)}</ol>}
    {item.component && item.current!==false && ["FAILED","EXPIRED","STATUS_UNKNOWN","REJECTED"].includes(item.state) &&
      <button type="button" className={control} onClick={()=>replan(item.component!)}>Draft {item.component} replanning request</button>}
  </div>
}

export function BookingDemo({tripId}:{tripId:string}){
  const [item,setItem]=useState<Simulation>()
  const [part,setPart]=useState<Component>("hotel")
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState(false)
  const [elapsed,setElapsed]=useState(false)
  const [page,setPage]=useState<{items:Simulation[],before?:number}>()
  const [detail,setDetail]=useState<Simulation>()
  const expiry=(detail??item)?.expires_at
  useEffect(()=>{
    if(!expiry)return
    const timer=setTimeout(()=>setElapsed(true),Math.max(0,Date.parse(expiry)-Date.now()))
    return ()=>clearTimeout(timer)
  },[expiry,item,detail])
  async function run(work:()=>Promise<void>){
    setBusy(true)
    setError(false)
    try{await work();setElapsed(false)}catch{setError(true)}finally{setBusy(false)}
  }
  function act(operation:Parameters<typeof sandboxAction>[1],component=part){
    return run(async()=>{
      const result=await sandboxAction(tripId,operation,operation==="status"?undefined:item,component)
      setPart(component)
      setItem(result)
      setDetail(undefined)
      setPage(undefined)
    })
  }
  function history(before?:number){
    return run(async()=>{
      setPage(await sandboxHistory(tripId,before))
      setDetail(undefined)
    })
  }
  const selected=detail??item
  const expired=elapsed && (selected?.state==="AWAITING_APPROVAL"||selected?.state==="APPROVED")
  const state=expired?"EXPIRED":selected?.state
  function button(label:string,action:Parameters<typeof sandboxAction>[1]){
    return <button type="button" disabled={busy} className={control} onClick={()=>act(action)}>{label}</button>
  }
  return <section aria-label="Booking sandbox" className="rounded-2xl border border-amber-300 bg-amber-50 p-4 space-y-3">
    <h3 className="font-semibold text-amber-950">Sandbox demonstration · fictional reservations</h3>
    <p>No real inventory, reservation or payment. Only the party size comes from your saved trip.</p>
    {error && <p role="alert">Unable to complete this step. Refresh sandbox status before continuing.</p>}
    <div className="flex flex-wrap gap-2">
      {button(item||page?"Refresh sandbox status":"Open booking sandbox","status")}
      <button type="button" disabled={busy} className={control} onClick={()=>history()}>Sandbox history</button>
      {(item||page) && (["hotel","flight"] as const).map(k=>
        <button type="button" key={k} className={control} disabled={busy} aria-pressed={!page && k===part}
          onClick={()=>act("status",k)}>{k==="flight"?"Flight demo":"Hotel demo"}</button>)}
    </div>
    <div aria-live="polite" className="space-y-3">
      {page&&!detail?<div className="space-y-2">
        <p className="font-semibold">Sandbox history for this saved itinerary</p>
        {!page.items.length && <p>No simulations on this trip yet.</p>}
        {page.items.map(row=><button key={row.offer_id} type="button" className={control+" w-full text-left"}
          disabled={busy} onClick={()=>run(async()=>setDetail(await sandboxDetail(tripId,row.offer_id!)))}>
          {row.native_id} · v{row.revision} · {row.state} · {when(row.created_at)}
          <span className="block text-xs">Approval {row.approval} · View simulation details</span></button>)}
        {page.before && <button type="button" className={control} disabled={busy} onClick={()=>history(page.before)}>Older offers</button>}
      </div>:selected && <SandboxDetails item={expired?{...selected,state:"EXPIRED",approval:"EXPIRED"}:selected}/>}
      {detail && <button type="button" className={control} disabled={busy} onClick={()=>setDetail(undefined)}>Back to history</button>}
      {detail?.current && <button type="button" className={control} disabled={busy} onClick={()=>act("status",detail.component)}>Open current simulation</button>}
      {!page && !error && <div className="flex flex-wrap gap-2">
        {state==="DRAFT" && <p className="w-full">No {part} simulation yet.</p>}
        {(state==="DRAFT"||state==="REJECTED"||state==="EXPIRED") && button("Review synthetic offer","offer")}
        {state==="AWAITING_APPROVAL" && <>
          {button("Approve one simulated reservation","approve")}
          {button("Reject simulation","reject")}
        </>}
        {state==="APPROVED" && button("Run simulation","simulate")}
        {(state==="PREPARING"||state==="STATUS_UNKNOWN") && button("Check simulated outcome","reconcile")}
      </div>}
    </div>
    {(item||page) && <div className="flex flex-wrap items-center gap-3 border-t border-amber-200 pt-3">
      <span>Transport simulation unavailable</span>
      <button type="button" className={control} onClick={()=>replan("transport")}>Draft transport replanning request</button>
      <button type="button" className={control} onClick={()=>{
        setPage(undefined);setItem(undefined);setDetail(undefined);setError(false)
        document.querySelector('#trip-workspace nav[aria-label="Choose day"]')?.scrollIntoView({block:"center"})
      }}>Return to itinerary</button>
    </div>}
  </section>
}
