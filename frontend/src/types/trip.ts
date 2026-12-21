// Runtime decoders define the view models. Discard fields the UI does not consume.
export class PublicError extends Error {}
export function invalid(): never { throw new PublicError("The service returned invalid travel data. Please try again.") }
export function record(v: unknown): Record<string, unknown> {
  if (!v || typeof v !== "object" || Array.isArray(v)) invalid()
  return Object.fromEntries(Object.entries(v))
}
export function text(v: unknown) { return typeof v === "string" ? v : invalid() }
export function required(v: unknown) { return text(v).trim() || invalid() }
function num(v: unknown) { return typeof v === "number" && Number.isFinite(v) ? v : invalid() }
function integer(v:unknown) { const n=num(v); return Number.isSafeInteger(n) && n>0 ? n : invalid() }
function amount(v:unknown) { const n=num(v); return n>=0 ? n : invalid() }
function bool(v:unknown) { return typeof v==="boolean" ? v : invalid() }
function unit(v:unknown) { const s=text(v); return /^[A-Z]{3}$/.test(s) ? s : invalid() }
function choice<const T extends string[]>(...values:T) {
  return (v:unknown): T[number] => values.find(x=>x===v) ?? invalid()
}
type Decode<T> = (v:unknown)=>T
function maybe<T>(decode:Decode<T>) {
  return (v:unknown):T|null|undefined => v===undefined || v===null ? v : decode(v)
}
function list<T>(decode:Decode<T>) {
  return (v:unknown):T[] => Array.isArray(v) ? v.map(decode) : invalid()
}
function shape<T extends Record<string,Decode<unknown>>>(fields:T) {
  return (v:unknown) => {
    const obj=record(v)
    const result = {} as { [K in keyof T]: ReturnType<T[K]> }
    for(const key in fields) Object.assign(result,{[key]: fields[key](obj[key])})
    return result
  }
}
export const statusLabel = {
  complete:"Searches completed", partial:"Some results are missing", no_matches:"No matching results",
  provider_failure:"Travel providers unavailable", estimated:"Planning suggestions only"
}
export const status=choice("complete","partial","no_matches","provider_failure","estimated")
const str=maybe(text), number=maybe(num), money=maybe(amount)
const coverage=choice("retrieved","estimated","unavailable","partial")
const occupancy={recommended_rooms:maybe(integer),requested_rooms:maybe(integer),effective_rooms:maybe(integer),
  occupancy_confirmed:maybe(bool),room_guidance:str}
const rate={currency:maybe(unit),price_source:maybe(coverage)}
const location={city:str,address:str,name:str,data_source:str}
const flight=shape({...rate,airline:str,flight_number:str,origin:str,destination:str,departure_date:str,
  departure_time:str,arrival_time:str,arrival_date:str,return_departure_date:str,return_departure_time:str,
  return_origin:str,return_destination:str,return_arrival_time:str,return_arrival_date:str,duration_formatted:str,baggage:str,stops:number,
  direction:str,price:money,total_round_trip_price:money,booking_url:str,provider:str,
  journey_scope:maybe(choice("one_way","round_trip","unknown")),fare_scope:maybe(choice("per_passenger","group","unknown"))})
const hotel=shape({...location,...occupancy,...rate,property_name:str,price_per_night:money,total_price:money,
  room_scope:maybe(choice("all_rooms","per_room","unknown")),booking_url:str,check_in_date:str,check_out_date:str,
  check_in_time:str,check_out_time:str,amenities:maybe(v=>Array.isArray(v)?v.filter((a):a is string=>typeof a==="string"):invalid()),
  hotel_class:maybe(v=>typeof v==="number"?num(v):text(v)),rating:number})
const attraction=shape({...location,rating:money,rating_scale:money,fame_score:number,description:str,website:str})
const daily=shape({date:str,source_date:str,data_type:str,temp_min_c:number,temp_max_c:number,
  precipitation_probability:number,condition:str,recommendation:str})
const weather=shape({city:str,provider:str,data_type:str,temperature_c:number,condition:str,
  observation_time:str,daily_forecast:maybe(list(daily))})
const day=shape({day:integer,date:str,title:str,destination:str,summary:str,
  transit:maybe(shape({from:str,to:str,mode:str})),activities:list(shape({time:str,title:str,description:str})),weather:maybe(daily)})
const stay=shape({city:str,amount:money,currency:maybe(unit),check_in_date:str,check_out_date:str,
  room_scope:str,provenance:coverage,basis:str})
const category=shape({name:required,amount:money,currency:maybe(unit),provenance:coverage,basis:str,percentage:maybe(v=>amount(v)<=100?num(v):invalid()),stays:maybe(list(stay))})
const budget=shape({currency:unit,estimated_total:money,known_subtotal:money,user_budget:money,
  difference:number,is_within_budget:maybe(bool),provenance:coverage,categories:list(category)})
const recommendation=shape({name:required,city:required,savings:money,dates:text,minutes:money,amount:money,
  missing:list(text),source:text,freshness:text})
const planning=shape({version:choice("travel.v1"),feasibility:choice("provisional","feasible"),
  issues:list(text),stays:list(recommendation),alternatives:list(recommendation),
  separate:list(shape({name:text,amount:money,currency:str}))})
export function quotaMessage(reason:unknown){
  switch(reason){
    case "provider_configuration": return "The service is missing a provider key or quota rule. The operator needs to check configuration."
    case "provider_credits": return "The configured provider credits are exhausted. The operator needs to verify the remaining allowance."
    case "provider_rate_limit": return "The provider is rate limiting requests. Please wait before trying again."
    case "local_limit": return "The planner reached its own request limit."
  }
}
const issue=shape({
  provider:choice("fli","octotrip","geoapify","apify","openmeteo","weatherapi","currency","hasdata","maqami","ticketlens","obo"),
  reason:choice("provider_configuration","provider_credits","provider_rate_limit","local_limit")
})
const trip=shape({provider_issues:maybe(list(issue)),planning:maybe(planning),observations:maybe(list(shape({tool:text,source:text,
  retrieved_at:str,expires_at:str,freshness:text}))),trip_id:required,title:required,status,destinations:list(text),overview:text,final_response:text,
  travel_dates:shape({formatted:text}),travelers:shape({label:text}),occupancy:maybe(shape(occupancy)),
  latency:maybe(shape({formatted:str,total_latency_ms:number})),flights:list(flight),hotels:list(hotel),
  attractions:list(attraction),weather:list(weather),itinerary:list(day),budget,
  routes:list(shape({origin:str,destination:str,mode:str,distance_km:number,duration_minutes:number}))})
export function structured(v:unknown, expected:unknown) {
  const t=trip(v)
  if(t.status!==status(expected) || !/^trip-[a-f0-9]{32}$/.test(t.trip_id)) invalid()
  for(const a of t.attractions) if(a.rating!=null && (a.rating<=0 || a.rating>(a.rating_scale??5))) invalid()
  const b=t.budget
  if(b.estimated_total!=null && (!["estimated","retrieved"].includes(b.provenance) || !b.categories.length ||
    b.categories.some(c=>c.currency!==b.currency || c.amount==null || !["estimated","retrieved"].includes(c.provenance)))) invalid()
  return t
}
export type TripData=ReturnType<typeof structured>
export type ActiveTabType="overview"|"itinerary"|"flights"|"hotels"|"budget"|"attractions"|"weather"|"map"
export type ProgressEventPayload={description:string,status:string,task_id:number}
const summaryFields={trip_id:required,conversation_id:required,destination:required,
  budget:money,days:integer,travelers:integer,status}
export const tripList=list(shape({...summaryFields,revision:maybe(integer),saved_at:maybe(v=>Number.isFinite(Date.parse(text(v)))?text(v):invalid())}))
export type TripSummary=ReturnType<typeof tripList>[number]
export const tripEnvelope=shape({...summaryFields,origin:required,currency:unit,itinerary_markdown:required,latency:record})
export function safeLink(raw?:string|null){
  if(!raw || !/^https?:\/\//i.test(raw)) return null
  try { const url=new URL(raw); return url.username || url.password ? null : url.href } catch {return null}
}
