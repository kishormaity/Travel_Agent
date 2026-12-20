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
  cabinClass: "ECONOMY" | "PREMIUM_ECONOMY" | "BUSINESS" | "FIRST";
  maxStops: "ANY" | "NON_STOP" | "ONE_STOP" | "TWO_PLUS_STOPS";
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
  destination:"",origin:"Delhi (DEL)",days:7,dates:"",startDate:"",endDate:"",
  travelers:1,adults:1,children:0,infants:0,cabinClass:"ECONOMY",maxStops:"ANY",
  budget:90000,currency:"INR",tripType:"roundtrip",rooms:null,notes:""
}
export function payload(f:TripFormState){
  const destination=f.destination.trim(),origin=f.origin.trim()
  if(!destination || destination.length>200) throw new PublicError("Enter a destination of 1–200 characters.")
  if(!origin || origin.length>160) throw new PublicError("Enter an origin of 1–160 characters.")
  const travelers=f.adults+f.children+f.infants
  if(![f.adults,f.children,f.infants].every(n=>Number.isInteger(n)&&n>=0) || f.adults<1 || travelers>9)
    throw new PublicError("Choose at least one adult and up to nine travelers in total.")
  if(f.budget!==null && (!Number.isFinite(f.budget)||f.budget<=0||f.budget>1e9))
    throw new PublicError("Enter a positive budget up to 1,000,000,000 or leave it blank.")
  if(f.rooms!==null && (!Number.isSafeInteger(f.rooms)||f.rooms<=0)) throw new PublicError("Rooms must be a positive whole number.")
  if(!Intl.supportedValuesOf("currency").includes(f.currency)) throw new PublicError("Choose a supported currency.")
  if(!["roundtrip","oneway"].includes(f.tripType)||!["ECONOMY","PREMIUM_ECONOMY","BUSINESS","FIRST"].includes(f.cabinClass)
      ||!["ANY","NON_STOP","ONE_STOP","TWO_PLUS_STOPS"].includes(f.maxStops)) throw new PublicError("Check your flight preferences.")
  const end=f.tripType==="roundtrip"?f.endDate:""
  for(const date of [f.startDate,end].filter(Boolean)){
    const d=new Date(date)
    if(!Number.isFinite(+d)||d.toISOString().slice(0,10)!==date || date.startsWith("0000")) throw new PublicError("Choose valid dates.")
  }
  if(end && (!f.startDate || end<f.startDate)) throw new PublicError("Choose a departure date on or before your return.")
  const days=end?1+(Date.parse(end)-Date.parse(f.startDate))/86400000:f.days
  if(!Number.isInteger(days)||days<1||days>31) throw new PublicError("Choose 1–31 travel days including both dates.")
  if(f.notes.length>2000) throw new PublicError("Keep trip notes under 2,001 characters.")
  return {destination,origin,days,travelers,adults:f.adults,children:f.children,infants:f.infants,rooms:f.rooms,
    budget:f.budget,currency:f.currency,trip_type:f.tripType,start_date:f.startDate||null,end_date:end||undefined,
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
