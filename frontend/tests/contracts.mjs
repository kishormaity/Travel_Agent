import test from "node:test"
import assert from "node:assert/strict"
import fs from "node:fs"
import ts from "typescript"
import {createRequire} from "node:module"
import {renderToStaticMarkup} from "react-dom/server"
import {createElement} from "react"
const loadTS=createRequire(import.meta.url)
for (const ext of [".ts", ".tsx"]) loadTS.extensions[ext] = (m,file) =>
  m._compile(ts.transpileModule(fs.readFileSync(file,"utf8"), { fileName:file, compilerOptions:{
    module:ts.ModuleKind.CommonJS, target:ts.ScriptTarget.ES2022, jsx:ts.JsxEmit.ReactJSX, esModuleInterop:true
  }}).outputText,file)
const api = loadTS("../src/lib/api")
const ready=()=>Response.json({status:"ready",degraded:true})
test("session creation tolerates cold start without retrying the POST",async t=>{
  const timeout=t.mock.method(AbortSignal,"timeout",()=>new AbortController().signal)
  const fetch=t.mock.method(global,"fetch",async url=>url.endsWith("/ready")?ready():new Response(null,{status:503}))
  await assert.rejects(api.initialize(),/unavailable/)
  assert.equal(timeout.mock.calls[0].arguments[0],180_000)
  assert.deepEqual(fetch.mock.calls.map(c=>c.arguments[1].method),["GET","POST"])
})
const cid = "10000000-aaaa-4000-8000-123456789abc"
const id = "trip-"+"a".repeat(32)
const rid = "20000000-aaaa-4000-8000-123456789abc"
const data = {trip_id:id,title:"Plan",travel_dates:{formatted:"March"},travelers:{label:"2 travelers"},
  destinations:["Jaipur"],status:"partial",budget:{currency:"INR",estimated_total:null,known_subtotal:0,
  categories:[],provenance:"partial",difference:null,is_within_budget:null},flights:[],hotels:[],itinerary:[],
  routes:[],weather:[],attractions:[],overview:"Hello",final_response:"Hello"}
const envelope = {trip_id:id,conversation_id:cid,destination:"Jaipur",origin:"Delhi",days:5,travelers:2,
  budget:null,currency:"INR",status:data.status,itinerary_markdown:"Hello",structured_data:data,latency:{}}
const events = [{type:"start"},{type:"progress",task_id:1,status:"running",description:"Task 1"},
  {type:"final_response",content:"更新 ₹",status:"partial",structured_data:data}]
function stream(list,split=false,done=true) {
  const s = list.map(e=>": hello\r\ndata: "+JSON.stringify({conversation_id:cid,request_id:rid,...e}).replace(",",",\r\ndata: ")+"\r\n\r\n").join("")+(done?"data: [DONE]\n\n":"")
  const bytes = new TextEncoder().encode(s)
  return new Response(new ReadableStream({start(c){
    if(split) for (const b of bytes)c.enqueue(Uint8Array.of(b))
    else c.enqueue(bytes)
    c.close()
  }}),{headers:{"Content-Type":"text/event-stream","X-Request-ID":rid}})
}
test("incremental multiline SSE and genuine progress", async()=>{
  for(const split of [true,false]){
    const progress=[]
    const result=await api.readStream(stream(events,split),cid,e=>progress.push(e))
    assert.equal(result.content,"更新 ₹")
    assert.equal(progress.length,1)
  }
})
test("no progress required",async()=>assert.equal((await api.readStream(stream([events[0],events[2]]),cid)).content,"更新 ₹"))
test("invalid JSON, identity mismatch, duplicate terminal and premature EOF", async()=>{
  for(const r of [stream([...events,events[2]]),stream(events.slice(0,2),false,false),
    stream([{type:"start",request_id:cid}]),stream([events[0],{...events[2],conversation_id:rid}]),
    stream([events[0],{type:"error"}]),new Response("data: {\n\n",{headers:{"content-type":"text/event-stream"}})])
    await assert.rejects(api.readStream(r,cid))
})
test("reject malformed nested records",()=>{
  for(const bad of [{flights:[{price:"NaN"}]},{hotels:[{recommended_rooms:"2"}]},{weather:[{daily_forecast:[false]}]},
    {budget:{...data.budget,estimated_total:"0"}},{status:"Verified Plan"}])
    assert.throws(()=>api.parseTrip({...envelope,structured_data:{...data,...bad}}))
})

const {payload,useTripStore:store}=loadTS("../src/store/useTripStore")
const {safeLink}=loadTS("../src/types/trip")
const blank=store.getState().formState
const form={...blank,origin:"Delhi (DEL)",destination:"Jaipur",adults:1,travelers:1,
  budget:90000,startDate:"2090-03-01",endDate:"2090-03-03",days:3,cabinClass:"ECONOMY",maxStops:"ANY"}
function render(name,fields){
  const Component=loadTS("../src/components/tabs/"+name+"Tab")[name+"Tab"]
  const trip=api.parseTrip({...envelope,structured_data:{...data,...fields}}).structured_data
  return renderToStaticMarkup(createElement(Component,{trip}))
}
function issue(){
  const now=Math.floor(Date.now()/1000)
  return {token:["v1","a".repeat(48),now,now+120,"b".repeat(64)].join("."),expires_at:now+120}
}
const original=global.fetch
test("quota failures use fixed messages in HTTP, SSE and saved partial results",async()=>{
  for(const [reason,pattern] of [["provider_configuration",/missing a provider key/],
    ["provider_credits",/credits are exhausted/],["provider_rate_limit",/rate limiting/],["local_limit",/own request limit/]]){
    global.fetch=async url=>url.endsWith("/ready")?ready():url.endsWith("/session")?Response.json(issue()):
      Response.json({reason,message:"PRIVATE"},{status:429})
    await assert.rejects(api.planTripWithApi(payload(form),new AbortController().signal),pattern)
    await assert.rejects(api.readStream(stream([events[0],{type:"error",reason}]),cid),pattern)
    const html=render("Overview",{provider_issues:[{provider:"geoapify",reason}]})
    assert.match(html,/Geoapify/)
    assert.match(html,pattern)
  }
  assert.throws(()=>render("Overview",{provider_issues:[{provider:"geoapify",reason:"PRIVATE"}]}))
})
test.afterEach(async()=>{
  global.fetch=async()=>Response.json({})
  await api.revoke()
  global.fetch=original
})
test("deduplicate session, epoch seconds and attach only in headers to trip, both chats and revocation",async()=>{
  const session=issue(), calls=[]
  global.fetch=async(url,opts)=>{
    if(url.endsWith("/ready"))return ready()
    calls.push(opts.method+" "+new URL(url).pathname)
    assert.ok(!url.includes(session.token))
    if(url.endsWith("/session")&&opts.method==="POST")return Response.json(session)
    assert.ok(opts.headers.get("Authorization")==="Bearer "+session.token)
    if(url.endsWith("/trips"))return Response.json(envelope)
    if(opts.method==="DELETE")return Response.json({})
    assert.deepEqual(JSON.parse(opts.body),{conversation_id:cid,message:"change"})
    if(url.endsWith("/stream"))return stream(events)
    return Response.json({conversation_id:cid,status:"partial",response:"answer",structured_data:data})
  }
  const signal=new AbortController().signal
  const [one,two]=await Promise.all([api.initialize(),api.initialize()])
  assert.equal(one.expires,session.expires_at*1000)
  assert.ok(one===two)
  const trip=await api.planTripWithApi(payload(form),signal)
  assert.equal((await api.chatJson("change",trip.conversation_id,signal)).response,"answer")
  assert.equal((await api.followUp("change",trip.conversation_id,signal,()=>{})).content,"更新 ₹")
  await api.revoke()
  await assert.rejects(api.followUp("change",cid,signal,()=>{}),/expired/)
  assert.deepEqual(calls,["POST /api/v1/session","POST /api/v1/trips","POST /api/v1/chat","POST /api/v1/chat/stream","DELETE /api/v1/session"])
})
test("expired, malformed or inconsistent token rejected before submission",async()=>{
  for(const session of [{token:"x",expires_at:1},{...issue(),expires_at:Date.now()},issue()]){
    global.fetch=async url=>url.endsWith("/ready")?ready():Response.json(session)
    const now=Date.now
    try{
      Date.now=()=>now()+130000
      await assert.rejects(api.initialize())
    }finally{Date.now=now}
  }
})
test("HTTP errors sanitized with no replay",async()=>{
  for(const [status,pattern] of [[404,/unavailable/],[409,/processing/],[422,/details/],[429,/Too many/],[503,/busy/],[401,/expired/]]){
    let count=0
    global.fetch=async url=>url.endsWith("/ready")?ready():url.endsWith("/session")?Response.json(issue()):
      (++count,new Response("internal private detail",{status}))
    await assert.rejects(api.planTripWithApi({},new AbortController().signal),pattern)
    assert.equal(count,1)
  }
})
test("duplicate submission ignored and delayed response cannot replace newer trip after cancel",async()=>{
  let calls=0, release, signal
  global.fetch=async(url,opts)=>{
    if(url.endsWith("/ready"))return ready()
    if(url.endsWith("/session"))return Response.json(issue())
    if(++calls===1){
      signal=opts.signal
      return new Promise(resolve=>{release=()=>resolve(Response.json(envelope))})
    }
    return Response.json({...envelope,conversation_id:rid,structured_data:{...data,title:"New result"}})
  }
  const state=store.getState
  state().updateFormState(form)
  const first=state().planTrip()
  await state().planTrip()
  await new Promise(resolve=>setImmediate(resolve))
  assert.equal(calls,1)
  state().cancel()
  assert.equal(signal.aborted,true)
  await state().planTrip()
  release()
  await first
  assert.equal(state().trip.title,"New result")
  assert.equal(state().conversationId,rid)
  await state().endSession()
  assert.equal(state().trip,null)
  assert.equal(state().conversationId,null)
})
test("network rejection clears loading without exposing error details",async()=>{
  global.fetch=async()=>{throw Error("private")}
  store.getState().updateFormState(form)
  await store.getState().planTrip()
  assert.equal(store.getState().isLoading,false)
  assert.match(store.getState().errorMessage,/interrupted/)
  assert.equal(store.getState().trip,null)
})
test("explicit fields and exact airport identity before submission",()=>{
  assert.throws(()=>payload(blank))
  for(const key of ["origin","destination","startDate","endDate","adults","travelers","cabinClass","maxStops","budget"])
    assert.throws(()=>payload({...form,[key]:blank[key]}))
  for(const patch of [{origin:"XXX"},{destination:"Paris (DEL)"},{destination:"DEL"},{destination:"New Delhi"},
    {destination:"London (XXX)"},{currency:"USD"},{infants:2,travelers:3},{travelers:2},
    {startDate:"2000-01-01"},{endDate:form.startDate},{tripType:"oneway"},{endDate:"2090-04-01"}])
    assert.throws(()=>payload({...form,...patch}))
  assert.equal(payload({...form,destination:"Goa (GOX)"}).destination,"Goa (GOX)")
  assert.equal(payload({...form,tripType:"oneway",endDate:"",days:4}).days,4)
})
test("form constraints and inclusive dates",()=>{
  for(const patch of [{budget:0},{budget:Infinity},{days:32,tripType:"oneway",endDate:""},{rooms:0},{adults:0},{children:-1},{infants:9},
    {currency:"XYZ"},{notes:"a".repeat(2001)},{maxStops:"bad"},{cabinClass:""},{origin:" "},{destination:""},
    {startDate:"2027-03-03",endDate:"2027-03-02"},{startDate:"2027-02-29"}])assert.throws(()=>payload({...form,...patch}))
  const f={...form,children:2,travelers:3,startDate:"2090-03-03",endDate:"2090-03-05"}
  assert.equal(payload(f).days,3)
  assert.equal(payload(f).travelers,3)
  assert.throws(()=>payload({...f,budget:null}))
  assert.ok(!JSON.stringify(payload({...f,tripType:"oneway",endDate:""})).includes("end_date"))
})
test("missing, null, empty and zero prices, ratings and fame",()=>{
  const html=render("Flights",{flights:[{price:null},{},{price:0,currency:"USD",fare_scope:"per_passenger"}]})
  assert.match(html,/USD 0/)
  assert.match(html,/Per passenger/)
  assert.equal(html.match(/Unavailable/g).length,2)
  assert.match(render("Hotels",{hotels:[{recommended_rooms:2}]}),/Recommended rooms · 2/)
  const places=render("Attractions",{attractions:[{rating:null,fame_score:8}]})
  assert.match(places,/Fame score · 8/)
  assert.doesNotMatch(places,/5.0|Customer rating/)
  assert.match(render("Attractions",{attractions:[]}),/No attractions/)
})
test("partial budget with known zero and multiple stays suppresses verdict",()=>{
  const html=render("Budget",{budget:{...data.budget,categories:[{name:"Hotels",provenance:"partial",
    stays:["Jaipur","Delhi"].map(city=>({city,amount:45,currency:"EUR",provenance:"retrieved"}))}]}})
  assert.match(html,/Partial budget/)
  assert.match(html,/INR 0/)
  assert.match(html,/Jaipur.*Delhi/)
  assert.doesNotMatch(html,/Within budget|Over budget|Estimated total/)
})
test("complete, comparable budget preserves backend verdict and difference",()=>{
  const budget={...data.budget,estimated_total:800,known_subtotal:800,provenance:"estimated",is_within_budget:false,
    difference:-50,categories:[{name:"Food",amount:800,currency:"INR",provenance:"estimated"}]}
  assert.match(render("Budget",{budget}),/INR 800.*Over budget.*INR -50/)
  assert.throws(()=>render("Budget",{budget:{...budget,currency:"USD"}}))
})
test("weather preserves source dates, only forecasts show probabilities",()=>{
  const html=render("Weather",{weather:[{data_type:"realtime_observation",temperature_c:0},
    {daily_forecast:["seasonal_estimate","historical","forecast","unavailable"].map(data_type=>
      ({data_type,source_date:"2024-05-02",precipitation_probability:0}))}]})
  assert.match(html,/Current observation.*0°C.*Seasonal estimate.*2024-05-02.*Historical observation.*Forecast.*Unavailable/)
  assert.equal(html.match(/Rain probability/g).length,1)
})
test("safe text and external links",()=>{
  for(const url of ["javascript:alert(1)","data:text/html,hi","file:///a","https://user@host","//unsafe"])assert.equal(safeLink(url),null)
  assert.doesNotMatch(render("Overview",{final_response:"<script>alert(1)</script> [click](javascript:alert())"}),/<script|href=/)
  assert.match(render("Hotels",{hotels:[{booking_url:"https://example.org"}]}),/noopener noreferrer/)
})
test("unknown SSE events ignored, missing DONE and corrupt UTF8 rejected",async()=>{
  assert.ok(await api.readStream(stream([events[0],{type:"future"},events[2]]),cid))
  await assert.rejects(api.readStream(stream(events,false,false),cid))
  await assert.rejects(api.readStream(new Response(Uint8Array.of(255),{headers:{"Content-Type":"text/event-stream"}}),cid))
})

test("history uses bearer, restores authorized conversation and rejects stale loads", async()=>{
  const session=issue()
  const state=store.getState
  let release
  global.fetch=async(url,opts)=>{
    if(url.endsWith("/ready"))return ready()
    if(url.endsWith("/session"))return Response.json(session)
    assert.ok(opts.headers.get("Authorization")==="Bearer "+session.token)
    if(opts.method==="POST")return Response.json(envelope)
    if(url.endsWith("/"+id))return Response.json(envelope)
    return new Promise(resolve=>{release=()=>resolve(Response.json([envelope]))})
  }
  await api.initialize()
  const pending=state().loadHistory()
  await new Promise(resolve=>setImmediate(resolve))
  state().updateFormState(form)
  await state().planTrip()
  release()
  await pending
  assert.deepEqual(state().history,[])
  await state().openTrip(id)
  assert.equal(state().conversationId,cid)
  assert.equal(state().savedTripId,id)
  await state().endSession()
  assert.deepEqual(state().history,[])
})
test("history fails closed on unauthorized or mismatched owned resource",async()=>{
  const state=store.getState
  global.fetch=async url=>url.endsWith("/ready")?ready():url.endsWith("/session")?Response.json(issue()):Response.json(envelope)
  await api.initialize()
  await state().openTrip("trip-"+"c".repeat(32))
  assert.equal(state().trip,null)
  assert.ok(state().historyError)
  global.fetch=async()=>new Response("internal",{status:401})
  await state().loadHistory()
  assert.equal(state().conversationId,null)
  assert.deepEqual(state().history,[])
})

test("itinerary shows booking unavailable without a transaction control",()=>{
  const {ItineraryTab}=loadTS("../src/components/tabs/ItineraryTab")
  const html=renderToStaticMarkup(createElement(ItineraryTab,{trip:data}))
  assert.match(html,/Booking unavailable/)
  assert.doesNotMatch(html,/<form|href=|>Book now|>Pay now/i)
})

test("reservation history distinguishes simulated evidence and no payment",()=>{
  const {SandboxDetails}=loadTS("../src/components/BookingDemo")
  const item={state:"STATUS_UNKNOWN",component:"hotel",approval:"CONSUMED",terms:{adults:2,
    cancellation:"No refund",conditions:"No actual reservation",product:{city:"Fixture"},
    price:{currency:"INR",base:100000,taxes:12000,mandatory_fees:3000,total:115000}}}
  const html=renderToStaticMarkup(createElement(SandboxDetails,{item}))
  for(const text of ["Sandbox status","Outcome unknown","Not applicable","INR 1150.00",
    "CONSUMED","Draft hotel replanning request"])assert.ok(html.includes(text),text)
  assert.doesNotMatch(html,/href=|<form|Payment confirmed|Ticket issued/i)
})
test("synthetic reference cannot appear as a travel document",()=>{
  const {SandboxDetails}=loadTS("../src/components/BookingDemo")
  const html=renderToStaticMarkup(createElement(SandboxDetails,{item:{state:"CONFIRMED",
    reference:"SIM-test",terms:{product:{city:"Example"},price:{currency:"INR",total:0}}}}))
  assert.match(html,/Simulation reference/)
  assert.match(html,/Not valid for travel/)
})

function skipWarmupDelays(t){
  const real=global.setTimeout
  t.mock.method(global,"setTimeout",(fn,ms,...args)=>{
    if(ms>55_000)return real(fn,ms,...args)
    queueMicrotask(fn)
    return 1
  })
}
const loading=()=>new Response("<html>private loading page</html>",{headers:{"Content-Type":"text/html"}})
test("cold startup retries only simple readiness GETs before a single session",async t=>{
  skipWarmupDelays(t)
  const calls=[]
  global.fetch=async(url,opts)=>{
    calls.push(opts.method)
    if(url.endsWith("/ready")){
      assert.equal(opts.headers,undefined)
      if(calls.length===1)throw new TypeError("Failed to fetch")
      if(calls.length===2)return loading()
      if(calls.length===3)return new Response(null,{status:503})
      return ready()
    }
    assert.equal(opts.headers.has("Content-Type"),false)
    return Response.json(issue())
  }
  await Promise.all([api.initialize(),api.initialize()])
  assert.deepEqual(calls,["GET","GET","GET","GET","POST"])
})
test("a persistent loading page stops before session creation",async t=>{
  skipWarmupDelays(t)
  let count=0
  global.fetch=async(url,opts)=>{
    assert.equal(opts.method,"GET")
    count++
    return loading()
  }
  await assert.rejects(api.initialize(),/still starting/)
  assert.equal(count,7)
})
test("a rejected trip preflight never replays the POST or leaks browser details",async()=>{
  let trips=0
  global.fetch=async url=>{
    if(url.endsWith("/ready"))return ready()
    if(url.endsWith("/session"))return Response.json(issue())
    trips++
    throw new TypeError("private CORS detail")
  }
  await assert.rejects(api.planTripWithApi({},new AbortController().signal),e=>
    e.message.includes("allowed frontend origin")&&!e.message.includes("private"))
  assert.equal(trips,1)
})
test("HTML returned by the session endpoint never creates a second session",async()=>{
  let posts=0
  global.fetch=async url=>url.endsWith("/ready")?ready():(posts++,loading())
  await assert.rejects(api.initialize(),/still starting/)
  assert.equal(posts,1)
})
