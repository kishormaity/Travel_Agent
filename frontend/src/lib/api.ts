import {tripList,status, invalid, PublicError, quotaMessage, record, required, structured, tripEnvelope, type ProgressEventPayload} from "../types/trip"

const base=(process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000").replace(/\/+$/,"")+"/api/v1"
const uuid=/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/
const messages:Record<number,string>={
  401:"Session expired. Start a new plan.",404:"This trip or conversation is unavailable.",
  409:"Your last request is still processing. Please wait before trying again.",
  422:"Check the trip details and dates.",429:"Too many requests. Please wait before trying again.",
  502:"The travel provider could not complete the request. Please try again later.",
  503:"The planner is busy or unavailable. Please try again later.",
  504:"The planner timed out. Please try again later."
}
type Session={token:string,expires:number}
let current:Session|undefined
let pending:Promise<Session>|undefined
let generation=0
let expiry:ReturnType<typeof setTimeout>|undefined
let onClear=()=>{}
export function onSessionEnd(callback:()=>void){onClear=callback}
function clear(){
  generation++
  current=undefined
  pending=undefined
  clearTimeout(expiry)
  onClear()
}
const connectionError = "Connection interrupted. Check the network or the allowed frontend origin and try again."
async function send(path:string,options:RequestInit,owner?:Session){
  const headers=new Headers()
  if(options.body!==undefined) headers.set("Content-Type","application/json")
  if(owner) headers.set("Authorization","Bearer "+owner.token)
  let res:Response
  try{
    res=await fetch(base+path,{...options,headers,cache:"no-store",redirect:"error",credentials:"omit"})
  }catch(error){
    // A browser reports a denied preflight and a network failure alike.
    // Never replay a POST when its delivery is uncertain.
    if(error instanceof TypeError && !options.signal?.aborted) throw new PublicError(connectionError)
    throw error
  }
  if(res.headers.get("content-type")?.includes("text/html"))
    throw new PublicError("The server is still starting. Please try again shortly.")
  if(!res.ok){
    if(res.status===401 && owner && owner===current) clear()
    if(res.status===429){
      const error=await res.json().catch(()=>null)
      const message=quotaMessage(error?.reason)
      if(message) throw new PublicError(message)
    }
    throw new PublicError(messages[res.status] ?? "The planner could not complete your request.")
  }
  return res
}
// A sleeping Render instance may need the full Docker startup grace period.
export const sessionTimeoutMs = 180_000
// Only a user-initiated session can start this finite, read-only warm-up.
async function waitForReady(signal:AbortSignal,epoch:number){
  const delays=[0,3000,6000,12000,24000,45000,55000]
  for(const delay of delays){
    if(delay) await new Promise<void>((resolve,reject)=>{
      signal.throwIfAborted()
      const abort=()=>{clearTimeout(timer);reject(signal.reason)}
      const timer=setTimeout(()=>{signal.removeEventListener("abort",abort);resolve()},delay)
      signal.addEventListener("abort",abort,{once:true})
    })
    signal.throwIfAborted()
    if(epoch!==generation) invalid()
    let res:Response
    try{
      res=await fetch(base+"/ready",{method:"GET",signal,credentials:"omit",redirect:"error",cache:"no-store"})
    }catch(error){
      if(signal.aborted || !(error instanceof TypeError)) throw error
      if(delay===delays.at(-1)) throw new PublicError(connectionError)
      continue
    }
    if([502,503,504].includes(res.status) || (res.ok && res.headers.get("content-type")?.includes("text/html"))){
      await res.body?.cancel()
      continue
    }
    if(!res.ok) throw new PublicError(messages[res.status] ?? connectionError)
    if(!res.headers.get("content-type")?.includes("application/json")) invalid()
    const state=record(await res.json())
    if(state.status!=="ready" || typeof state.degraded!=="boolean") invalid()
    return
  }
  throw new PublicError("The server is still starting. Please try again shortly.")
}
async function openSession(epoch:number){
  const signal=AbortSignal.timeout(sessionTimeoutMs)
  await waitForReady(signal,epoch)
  if(epoch!==generation) invalid()
  const res=await send("/session",{method:"POST",signal})
  const data=record(await res.json())
  const token=required(data.token)
  const match=/^v1\.[a-f0-9]{48}\.(\d{1,11})\.(\d{1,11})\.[a-f0-9]{64}$/.exec(token)
  if(!match || Number(match[2])!==data.expires_at || Number(match[1])>=Number(match[2])) invalid()
  const expires=Number(match[2])*1000
  if(expires<=Date.now() || expires-Date.now()>86401000 || epoch!==generation) invalid()
  current={token,expires}
  expiry=setTimeout(()=>{if(epoch===generation)clear()},expires-Date.now())
  return current
}
export async function initialize(){
  if(current && Date.now()>=current.expires) clear()
  if(current) return current
  const epoch=generation
  return pending ??= openSession(epoch).finally(()=>{if(epoch===generation)pending=undefined})
}
export async function revoke(){
  const owner=current
  clear()
  if(owner) await send("/session",{method:"DELETE",signal:AbortSignal.timeout(10000)},owner)
}
export function parseTrip(raw:unknown){
  const data=record(raw), t=tripEnvelope(data)
  const trip=structured(data.structured_data,t.status)
  if(t.trip_id!==trip.trip_id || !uuid.test(t.conversation_id) || t.days>31 || t.travelers>9) invalid()
  return {...t,structured_data:trip}
}
export async function planTripWithApi(payload:object,signal:AbortSignal){
  const owner=await initialize()
  signal.throwIfAborted()
  const res=await send("/trips",{method:"POST",body:JSON.stringify(payload),signal},owner)
  const trip=parseTrip(await res.json())
  if(current!==owner) invalid()
  return trip
}

function finalResult(event:Record<string,unknown>){
  return {saved:event.revision_saved===true,content:required(event.content),trip:structured(event.structured_data,event.status)}
}
export async function readStream(res:Response,cid:string,progress?:(p:ProgressEventPayload)=>void){
  if(!res.body || !res.headers.get("content-type")?.startsWith("text/event-stream")) invalid()
  const reader=res.body.getReader(), decoder=new TextDecoder("utf-8",{fatal:true})
  let buffer="", request=res.headers.get("X-Request-ID"), started=false
  let final:ReturnType<typeof finalResult>|undefined
  try{
    while(true){
      const {value,done}=await reader.read()
      buffer+=decoder.decode(value,{stream:!done})
      if(buffer.length>8_000_000) invalid()
      let boundary
      while((boundary=/\r?\n\r?\n/.exec(buffer))){
        const frame=buffer.slice(0,boundary.index)
        buffer=buffer.slice(boundary.index+boundary[0].length)
        const lines=frame.split(/\r?\n/).filter(l=>l.startsWith("data:"))
        if(!lines.length) continue
        const body=lines.map(l=>l.replace(/^data: ?/,"")).join("\n")
        if(body==="[DONE]"){
          if(!final) invalid()
          return final
        }
        if(final) invalid()
        const e=record(JSON.parse(body))
        const id=required(e.request_id)
        if(!uuid.test(id) || e.conversation_id!==cid || (request && request!==id)) invalid()
        request=id
        if(e.type==="start"){
          if(started) invalid()
          started=true
        }else if(!started) invalid()
        else if(e.type==="progress"){
          if(typeof e.task_id!=="number" || !Number.isInteger(e.task_id)) invalid()
          const status=required(e.status)
          if(!["running","pending","ready","completed","failed","skipped","cancelled"].includes(status)) invalid()
          progress?.({task_id:e.task_id,status,description:"Task "+e.task_id})
        }else if(e.type==="error") throw new PublicError(quotaMessage(e.reason) ?? "The update failed. Please try again.")
        else if(e.type==="final_response") final=finalResult(e)
        // Ignore future nonterminal event types only after identity checks.
      }
      if(done) throw new PublicError("The update stream ended early. Please try again.")
    }
  }finally{
    await reader.cancel().catch(()=>{})
    reader.releaseLock()
  }
}
function chatOwner(){
  if(!current || current.expires<=Date.now()){clear();throw new PublicError(messages[401])}
  return current
}
export async function chatJson(message:string,cid:string,signal:AbortSignal){
  const owner=chatOwner()
  const res=await send("/chat",{method:"POST",signal,body:JSON.stringify({message,conversation_id:cid})},owner)
  const data=record(await res.json())
  if(current!==owner || data.conversation_id!==cid) invalid()
  return {conversation_id:cid,response:required(data.response),status:status(data.status),
    structured_data:data.structured_data===null?null:structured(data.structured_data,data.status)}
}
export async function followUp(message:string,cid:string,signal:AbortSignal,progress:(p:ProgressEventPayload)=>void,save=false){
  const owner=chatOwner()
  const res=await send("/chat/stream",{method:"POST",signal,
    body:JSON.stringify({message,conversation_id:cid,save_revision:save||undefined})},owner)
  const result=await readStream(res,cid,progress)
  if(current!==owner) invalid()
  return result
}

export async function listTrips(signal:AbortSignal){
  if(!current)return []
  const owner=chatOwner()
  const items=tripList(await (await send("/trips?limit=32",{method:"GET",signal},owner)).json())
  if(current!==owner || items.some(t=>!/^trip-[a-f0-9]{32}$/.test(t.trip_id) || !uuid.test(t.conversation_id)))invalid()
  return items
}

export async function getTrip(id:string,signal:AbortSignal){
  if(!/^trip-[a-f0-9]{32}$/.test(id))invalid()
  const owner=chatOwner()
  const trip=parseTrip(await (await send("/trips/"+id,{method:"GET",signal},owner)).json())
  if(current!==owner || trip.trip_id!==id)invalid()
  return trip
}

export type Component="hotel"|"flight"
type Leg={origin:string,destination:string,departure:string,arrival:string,number:string,cabin:string,baggage:string}
export type Simulation={
  sandbox:true,state:string,offer_id?:string,approval_id?:string,revision?:number,native_id?:string,
  expires_at?:string,reference?:string,component?:Component,attempt_id?:string,approval?:string,
  offer_expires_at?:string,approval_expires_at?:string,created_at?:string,preparation_expired?:boolean,
  events?:{state:string,created_at:string}[],current?:boolean,trip_id?:string,
  terms?:{adults:number,cancellation:string,conditions:string,
    product:{city:string,check_in:string,check_out:string,category:string}|{legs:Leg[]},
    price:{currency:string,base:number,taxes:number,mandatory_fees:number,total:number}}
}
function checkedSimulation(result:Simulation,tripId:string){
  if(result?.sandbox!==true || typeof result.state!=="string" ||
    (result.state!=="DRAFT" && (result.trip_id!==tripId || !uuid.test(result.offer_id??"") ||
    !["hotel","flight"].includes(result.component??"") || result.terms?.price?.currency!=="INR")))invalid()
  return result
}
export async function sandboxAction(tripId:string,
  operation:"status"|"offer"|"approve"|"reject"|"simulate"|"reconcile",item?:Simulation,component:Component="hotel"):Promise<Simulation>{
  const owner=current
  if(!owner || !/^trip-[a-f0-9]{32}$/.test(tripId))throw new PublicError(messages[401])
  const res=await send("/trips/"+tripId+"/sandbox",{method:"POST",signal:AbortSignal.timeout(15000),
    body:JSON.stringify({operation,component,offer_id:item?.offer_id,approval_id:operation==="simulate"?item?.approval_id:undefined})},owner)
  const result=checkedSimulation(await res.json(),tripId)
  if(current!==owner || (result.component && result.component!==component))invalid()
  return result
}
async function readSandbox(tripId:string,suffix:string){
  if(!/^trip-[a-f0-9]{32}$/.test(tripId))invalid()
  const owner=chatOwner()
  const res=await send("/trips/"+tripId+"/sandbox/history"+suffix,{method:"GET",signal:AbortSignal.timeout(15000)},owner)
  const result=await res.json()
  if(current!==owner || result?.sandbox!==true)invalid()
  return result
}
export async function sandboxHistory(tripId:string,before?:number){
  const page=await readSandbox(tripId,before?"?before="+before:"")
  if(!Array.isArray(page.items)||page.items.length>20||(page.before!=null&&!Number.isSafeInteger(page.before)))invalid()
  return {items:page.items.map((row:Simulation)=>checkedSimulation(row,tripId)) as Simulation[],before:page.before as number|undefined}
}
export async function sandboxDetail(tripId:string,id:string){
  if(!uuid.test(id))invalid()
  const detail=checkedSimulation(await readSandbox(tripId,"/"+id),tripId)
  if(detail.offer_id!==id)invalid()
  return detail
}
