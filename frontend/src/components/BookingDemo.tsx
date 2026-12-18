import {useEffect,useState} from "react"
import {sandboxAction,type Simulation} from "../lib/api"

export function BookingDemo({tripId}:{tripId:string}){
  const [item,setItem]=useState<Simulation>()
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState(false)
  const [elapsed,setElapsed]=useState(false)
  const expiry=item?.expires_at
  useEffect(()=>{
    if(!expiry)return
    const timer=setTimeout(()=>setElapsed(true),Math.max(0,Date.parse(expiry)-Date.now()))
    return ()=>clearTimeout(timer)
  },[expiry])
  async function act(operation:Parameters<typeof sandboxAction>[1]){
    setBusy(true)
    setError(false)
    try{
      const result=await sandboxAction(tripId,operation,item)
      setItem(result)
      setElapsed(false)
    }catch{
      setError(true)
    }finally{setBusy(false)}
  }
  const state=elapsed && (item?.state==="AWAITING_APPROVAL"||item?.state==="APPROVED")?"EXPIRED":item?.state
  const t=item?.terms
  const amount=(n:number)=>t?.price.currency+" "+(n/100).toFixed(2)
  function button(label:string,action:Parameters<typeof sandboxAction>[1]){
    return <button type="button" disabled={busy} className="rounded-xl border border-stone-300 bg-white px-3 py-2 disabled:opacity-50"
      onClick={()=>act(action)}>{label}</button>
  }
  return <section aria-label="Booking sandbox" className="rounded-2xl border border-amber-300 bg-amber-50 p-4 space-y-3">
    <h3 className="font-semibold text-amber-950">Sandbox demonstration · fictional stay</h3>
    <p>No real inventory, reservation or payment. This example uses your saved trip’s party size.</p>
    <div aria-live="polite">
      {error && <p>Unable to complete this step. Check sandbox status before continuing.</p>}
      {item && <p className="font-semibold">Sandbox status · {state}</p>}
      {t && <>
        <p>Trip revision {item.revision} · {item.native_id} · {t.product.city}</p>
        <p>{t.product.check_in} to {t.product.check_out} · {t.product.category} · {t.adults} simulated adults · 1 room</p>
        <p>Base {amount(t.price.base)} · Taxes {amount(t.price.taxes)} · Mandatory fees {amount(t.price.mandatory_fees)}</p>
        <p><strong>Simulated total {amount(t.price.total)}</strong> · {t.cancellation}</p>
        <p>{t.conditions}</p>
        {(state==="AWAITING_APPROVAL"||state==="APPROVED") && expiry &&
          <p>{state==="APPROVED"?"Approval":"Offer"} expires {new Date(expiry).toLocaleString()}</p>}
        {item.reference && <p>Simulation reference · {item.reference}</p>}
      </>}
    </div>
    <div className="flex flex-wrap gap-2">
      {button(item?"Refresh sandbox status":"Open booking sandbox","status")}
      {!error && <>
        {(state==="DRAFT"||state==="REJECTED"||state==="EXPIRED") && button("Review synthetic offer","offer")}
        {state==="AWAITING_APPROVAL" && <>
          {button("Approve one simulated reservation","approve")}
          {button("Reject simulation","reject")}
        </>}
        {state==="APPROVED" && button("Run simulation","simulate")}
        {(state==="PREPARING"||state==="STATUS_UNKNOWN") && button("Check simulated outcome","reconcile")}
      </>}
    </div>
  </section>
}
