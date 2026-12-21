"use client";

import React from "react";
import { AlertTriangle } from "lucide-react";
import { useTripStore } from "../store/useTripStore";
import { TripHeader } from "./TripHeader";
import { WorkspaceTabs } from "./WorkspaceTabs";
import { OverviewTab } from "./tabs/OverviewTab"
import { MapTab } from "./tabs/MapTab"
import { AttractionsTab } from "./tabs/AttractionsTab"
import { WeatherTab } from "./tabs/WeatherTab"
import { FlightsTab } from "./tabs/FlightsTab";
import { HotelsTab } from "./tabs/HotelsTab";
import { ItineraryTab } from "./tabs/ItineraryTab";
import { BudgetTab } from "./tabs/BudgetTab";

const views={overview:OverviewTab,flights:FlightsTab,hotels:HotelsTab,budget:BudgetTab,itinerary:ItineraryTab,
  weather:WeatherTab,attractions:AttractionsTab,map:MapTab}

export function TripWorkspace(){
  const {trip,activeTab,errorMessage,isLoading,chat,updateNotice}=useTripStore()
  const View=views[activeTab]
  const ref=React.useRef<HTMLElement>(null)
  React.useEffect(()=>{
    if(trip || errorMessage) ref.current?.scrollIntoView({block:"start"})
  },[trip,errorMessage])
  if(!trip&&!errorMessage)return null
  return <section ref={ref} id="trip-workspace" className="py-8 bg-[#FAF9F6]">
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 space-y-6">
      {errorMessage && <div role="alert" className="bg-amber-50 p-4 rounded-xl text-amber-950"><AlertTriangle className="inline mr-2"/>
        {errorMessage} {trip && "Showing the previous result."}</div>}
      {trip && <>
        <TripHeader/>
        <form key={trip.trip_id} className="flex flex-wrap gap-3 items-end" onSubmit={e=>{
          e.preventDefault()
          const fields=new FormData(e.currentTarget)
          void chat(String(fields.get("message")??""),fields.has("save"))
        }}>
          <label className="grow text-sm font-semibold">Ask about this trip
            <input name="message" className="field" placeholder="What would you like to change?" maxLength={4000} required/>
          </label>
          <label className="text-sm py-3"><input type="checkbox" name="save"/> Save as a new revision if results are available</label>
          <button disabled={isLoading} className="rounded-xl px-5 py-3 text-white bg-[#1B4332]">Send</button>
        </form>
        {updateNotice && <p role="status" className="text-emerald-900 text-sm">{updateNotice}</p>}
        <div className="bg-white rounded-2xl border border-stone-200/80 shadow-xs overflow-hidden">
          <WorkspaceTabs/>
          <div className="p-4 sm:p-6 lg:p-8 bg-[#FAF9F6]/50 min-h-[400px]"><View key={trip.trip_id} trip={trip}/></div>
          <p className="px-4 py-3 text-xs text-stone-600">
            Location services powered by <a className="underline" href="https://www.geoapify.com/">Geoapify</a> ·
            {" "}© <a className="underline" href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a> ·
            {" "}Weather sources include <a className="underline" href="https://open-meteo.com/">Open-Meteo</a> (summarized,
            {" "}<a className="underline" href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>).
          </p>
        </div>
      </>}
    </div>
  </section>
}
