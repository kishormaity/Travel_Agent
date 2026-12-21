import airports from "../lib/airports.json"
import { create } from "zustand";
import { TripSummary, TripData, ActiveTabType, ProgressEventPayload } from "../types/trip";
import { PublicError } from "../types/trip";
import { listTrips, getTrip, planTripWithApi, followUp, onSessionEnd, revoke } from "../lib/api";

export interface TripFormState {
  destination: string;
  origin: string;
  dates: string;
  startDate: string;
  endDate: string;
  days: number;
  travelers: number;
  adults: number;
  children: number;
  infants: number;
  cabinClass: "" | "ECONOMY" | "PREMIUM_ECONOMY" | "BUSINESS" | "FIRST";
  maxStops: "" | "ANY" | "NON_STOP" | "ONE_STOP" | "TWO_PLUS_STOPS";
  budget: number | null;
  rooms: number | null;
  notes: string;
  currency: string;
  tripType: "roundtrip" | "oneway";
}

interface TripStoreState {
  trip: TripData | null;
  activeTab: ActiveTabType;
  isLoading: boolean;
  progress: ProgressEventPayload | null
  formState: TripFormState
  errorMessage: string | null
  conversationId: string | null
  savedTripId: string | null
  history: TripSummary[]
  historyError: string | null
  reading: boolean
  loadHistory: () => Promise<void>
  openTrip: (id:string) => Promise<void>
  closeHistory: () => void
  setActiveTab: (tab: ActiveTabType) => void
  updateFormState: (updates: Partial<TripFormState>) => void
  planTrip: () => Promise<void>
  updateNotice: string | null
  chat: (message:string,save?:boolean) => Promise<void>
  cancel: () => void
  endSession: () => Promise<void>
}

const defaults:TripFormState={
  destination:"",origin:"",days:1,dates:"",startDate:"",endDate:"",
  travelers:0,adults:0,children:0,infants:0,cabinClass:"",maxStops:"",
  budget:null,currency:"INR",tripType:"roundtrip",rooms:null,notes:""
}

const cities = new Map(Object.entries(airports.cities))
const codes = new Map(Object.entries(airports.airports))
function airport(value:string){
  const text=value.trim()
  if(codes.has(text.toUpperCase()))return text.toUpperCase()
  const pair=text.match(/^([^()]+?)\s*\(([a-zA-Z]{3})\)$/)
  if(!pair)return text==="GOA"?undefined:cities.get(text.toLowerCase())
  const label=pair[1].trim().toLowerCase(), code=pair[2].toUpperCase()
  return codes.has(code)&&(codes.get(code)?.[0].toLowerCase()===label||cities.get(label)===code)?code:undefined
}

export function todayIN(){
  return new Date(Date.now()+330*60_000).toISOString().slice(0,10)
}

function validDate(value:string){
  return /^\d{4}-\d\d-\d\d$/.test(value)&&Number.isFinite(Date.parse(value))&&new Date(value).toISOString().slice(0,10)===value
}

export function duration(f:TripFormState){
  if(f.tripType==="oneway")return f.days
  if(!validDate(f.startDate)||!validDate(f.endDate))return 0
  return 1+(Date.parse(f.endDate)-Date.parse(f.startDate))/86400000
}

export function formErrors(f:TripFormState){
  const errors:Partial<Record<keyof TripFormState,string>>={}
  const origin=airport(f.origin), destination=airport(f.destination)
  if(!origin||f.origin.trim().length>160)errors.origin="Choose a supported origin city or airport."
  if(!destination||f.destination.trim().length>200)errors.destination="Choose a supported destination city or airport."
  else if(origin && codes.get(origin)?.join(",")===codes.get(destination)?.join(","))errors.destination="Choose a different destination."
  if(!validDate(f.startDate)||f.startDate<todayIN())errors.startDate="Choose today or a future departure."
  if(f.tripType==="roundtrip"){
    if(!validDate(f.endDate)||f.endDate<=f.startDate)errors.endDate="Choose a return after departure."
    else if(duration(f)>31)errors.endDate="Choose up to 31 days including both dates."
  }else if(f.tripType!=="oneway"||f.endDate||!Number.isInteger(f.days)||f.days<1||f.days>31){
    errors.days="Choose 1 to 31 days and no return for one way."
  }
  if(![f.adults,f.children,f.infants].every(n=>Number.isInteger(n)&&n>=0)||f.adults<1||
      f.travelers!==f.adults+f.children+f.infants||f.travelers>9)
    errors.travelers="Select at least one adult and up to nine travellers."
  else if(f.infants>f.adults)errors.travelers="Choose no more than one infant per adult."
  if(!["ECONOMY","PREMIUM_ECONOMY","BUSINESS","FIRST"].includes(f.cabinClass))errors.cabinClass="Select a cabin class."
  if(!["ANY","NON_STOP","ONE_STOP","TWO_PLUS_STOPS"].includes(f.maxStops))errors.maxStops="Select a stops preference."
  if(f.currency!=="INR"||f.budget===null||!Number.isFinite(f.budget)||f.budget<=0||f.budget>1e9)
    errors.budget="Enter a positive INR budget up to 1,000,000,000."
  if(f.rooms!==null&&(!Number.isSafeInteger(f.rooms)||f.rooms<=0||f.rooms>1000))errors.rooms="Enter 1 to 1,000 rooms."
  if([...f.notes].length>2000)errors.notes="Keep notes under 2,001 characters."
  return errors
}

export function payload(f:TripFormState){
  const error=Object.values(formErrors(f))[0]
  if(error)throw new PublicError(error)
  const destination=f.destination.trim(),origin=f.origin.trim(),days=duration(f),travelers=f.travelers,end=f.endDate
  return {destination,origin,days,travelers,adults:f.adults,children:f.children,infants:f.infants,rooms:f.rooms,
    budget:f.budget,currency:f.currency,trip_type:f.tripType,start_date:f.startDate,end_date:end||undefined,
    cabin_class:f.cabinClass,max_stops:f.maxStops,custom_notes:f.notes.trim()||null}
}
const empty={updateNotice:null,trip:null,savedTripId:null,conversationId:null,progress:null,isLoading:false,activeTab:"overview" as const}
let active:AbortController|undefined
export const useTripStore=create<TripStoreState>((set,get)=>{
  let read:AbortController|undefined
  function closeHistory(){
    read?.abort()
    read=undefined
    set({reading:false,history:[],historyError:null})
  }
  async function retrieve(id?:string){
    if(active)return
    read?.abort()
    const request=new AbortController()
    read=request
    const timer=setTimeout(()=>request.abort(),15000)
    set({reading:true,historyError:null})
    try{
      if(id){
        const result=await getTrip(id,request.signal)
        if(read!==request)return
        request.signal.throwIfAborted()
        set({updateNotice:null,trip:result.structured_data,conversationId:result.conversation_id,savedTripId:result.trip_id,
          activeTab:"overview",errorMessage:null})
      }else{
        const history=await listTrips(request.signal)
        if(read!==request)return
        request.signal.throwIfAborted()
        set({history})
      }
    }catch(error){
      if(read===request)set({historyError:error instanceof PublicError?error.message:"Could not load saved trips. Try again."})
    }finally{
      clearTimeout(timer)
      if(read===request){read=undefined;set({reading:false})}
    }
  }
  function cancel(message="Stopped waiting. The server may still be processing this request."){
    if(!active)return
    active.abort()
    active=undefined
    set({isLoading:false,progress:null,errorMessage:message})
  }
  onSessionEnd(()=>{
    closeHistory()
    cancel()
    set({...empty,formState:defaults,errorMessage:"Session ended. Start a new plan."})
  })
  async function run(message?:string,save=false){
    if(active)return
    closeHistory()
    const owner=new AbortController()
    active=owner
    const timer=setTimeout(()=>{if(active===owner)cancel("Timed out. The server may still be processing this request.")},message===undefined ? 300_000 : 120_000)
    const {formState,conversationId}=get()
    try{
      set({updateNotice:null,isLoading:true,errorMessage:null,progress:null})
      if(message===undefined){
        const body=payload(formState)
        set({trip:null,savedTripId:null,conversationId:null})
        const res=await planTripWithApi(body,owner.signal)
        if(active!==owner)return
        set({trip:res.structured_data,conversationId:res.conversation_id,savedTripId:res.trip_id})
      }else{
        if(!conversationId || !message.trim() || message.length>4000)throw new PublicError("Enter a follow-up of 1–4,000 characters.")
        const res=await followUp(message.trim(),conversationId,owner.signal,p=>{
          if(active===owner)set({progress:p})
        },save)
        if(active!==owner)return
        set({updateNotice:res.saved?"Saved a new trip revision.":"Suggestion only. Your saved trip is unchanged.",trip:{...res.trip,final_response:res.content}})
      }
      set({activeTab:"overview"})
    }catch(error){
      if(active===owner)set({errorMessage:error instanceof PublicError?error.message:"Connection interrupted or invalid response. Please try again."})
    }finally{
      clearTimeout(timer)
      if(active===owner){
        active=undefined
        set({isLoading:false,progress:null})
      }
    }
  }
  return {...empty,reading:false,history:[],historyError:null,loadHistory:()=>retrieve(),openTrip:retrieve,closeHistory,
    formState:defaults,errorMessage:null,setActiveTab:activeTab=>set({activeTab}),
    updateFormState:changes=>set(s=>({formState:{...s.formState,...changes}})),
    planTrip:()=>run(),chat:(message,save)=>run(message,save),cancel:()=>cancel(),
    endSession:async()=>{try{await revoke()}catch{if(!get().trip)set({errorMessage:"Local session cleared. Server revocation could not be confirmed."})}}
  }
})
