"use client";

import {statusLabel} from "../types/trip"
import React, { useState } from "react";
import { Compass, Calendar, Bookmark, User } from "lucide-react";
import { useTripStore } from "../store/useTripStore";

export function Navbar() {
  const { setActiveTab, history, reading, historyError, loadHistory, openTrip, closeHistory, endSession } = useTripStore();
  const [showMyTrips, setShowMyTrips] = useState(false);

  function close(){setShowMyTrips(false);closeHistory()}
  return (
    <header className="sticky top-0 z-40 w-full bg-[#FAF9F6]/90 backdrop-blur-md border-b border-stone-200/80">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 h-16 flex items-center justify-between">
        {/* Brand Logo */}
        <div className="flex items-center gap-3">
          <div className="h-9 w-9 rounded-xl bg-[#1B4332] text-white flex items-center justify-center shadow-sm">
            <Compass className="h-5 w-5" />
          </div>
          <div>
            <span className="text-base font-semibold tracking-tight text-stone-900">
              Wayfarer
            </span>
            <span className="hidden sm:inline-block ml-2 px-2 py-0.5 text-[11px] font-medium tracking-wide uppercase bg-emerald-50 text-emerald-800 border border-emerald-200/60 rounded-full">
              AI Travel Planner
            </span>
          </div>
        </div>

        {/* Navigation Items */}
        <nav className="flex items-center gap-1 sm:gap-2">
          <button
            onClick={() => {
              setActiveTab("overview");
              window.scrollTo({ top: 0, behavior: "smooth" });
            }}
            className="flex items-center gap-1.5 px-3 py-1.5 text-sm font-medium text-stone-900 bg-white border border-stone-200 rounded-lg shadow-2xs hover:bg-stone-50 transition-colors"
          >
            <Calendar className="h-4 w-4 text-[#1B4332]" />
            <span>Plan Trip</span>
          </button>

          <div className="relative" onKeyDown={e=>{if(e.key==="Escape")close()}}>
            <button
              aria-expanded={showMyTrips} onClick={() => {if(showMyTrips)close();else{setShowMyTrips(true);void loadHistory()}}}
              className="flex items-center gap-1.5 px-3 py-1.5 text-sm font-medium text-stone-600 hover:text-stone-900 hover:bg-stone-100/70 rounded-lg transition-colors"
            >
              <Bookmark className="h-4 w-4" />
              <span>My Trips</span>
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-600"></span>
            </button>

            {/* My Trips Quick Dropdown */}
            {showMyTrips && (
              <div className="absolute right-0 mt-2 w-64 bg-white rounded-xl shadow-lg border border-stone-200 p-3 z-50">
                <div className="flex items-center justify-between pb-2 border-b border-stone-100">
                  <span className="text-xs font-semibold text-stone-500 uppercase tracking-wider">
                    Saved requests
                  </span>
                  <span className="text-xs text-emerald-700">This session</span>
                </div>
                <div className="max-h-[55vh] overflow-y-auto">
                  {reading?<p role="status" className="p-3">Loading trips…</p>:historyError?
                    <p role="alert" className="p-3">{historyError}</p>:history.length===0?
                    <p className="p-3 text-sm">No saved trips in this session.</p>:
                    history.map(item=><div key={item.trip_id}><button className="block w-full text-left p-3 text-sm hover:bg-stone-50 wrap-anywhere"
                      onClick={async()=>{
                        await openTrip(item.trip_id)
                        const state=useTripStore.getState()
                        if(!state.historyError && state.savedTripId===item.trip_id && !state.reading){
                          close()
                          document.getElementById("trip-workspace")?.scrollIntoView()
                        }
                      }}>
                      <strong>{item.destination} · {item.days} days</strong>
                      <span className="block text-xs text-stone-600">{statusLabel[item.status]}</span>
                      {item.saved_at && <span className="block text-xs text-stone-600">
                        {new Date(item.saved_at).toLocaleString()} · v{item.revision}
                      </span>}
                    </button>
                    <button className="text-xs text-amber-900 px-3 pb-3 underline" onClick={async()=>{
                      await openTrip(item.trip_id)
                      const state=useTripStore.getState()
                      if(!state.historyError && !state.reading && state.savedTripId===item.trip_id){
                        close()
                        setActiveTab("itinerary")
                        document.getElementById("trip-workspace")?.scrollIntoView()
                      }
                    }}>View sandbox reservations</button></div>)}
                </div>
                <button className="block p-3 text-sm text-rose-800" onClick={()=>{close();void endSession()}}>End session</button>
              </div>
            )}
          </div>

          <button
            onClick={() => {
              const el = document.getElementById("trip-workspace");
              if (el) el.scrollIntoView({ behavior: "smooth" });
              setActiveTab("itinerary");
            }}
            className="hidden md:flex items-center gap-1.5 px-3 py-1.5 text-sm font-medium text-stone-600 hover:text-stone-900 hover:bg-stone-100/70 rounded-lg transition-colors cursor-pointer"
          >
            <Compass className="h-4 w-4" />
            <span>Itinerary</span>
          </button>

          {/* User Profile Avatar */}
          <div className="hidden sm:block ml-2 pl-2 border-l border-stone-200 flex items-center">
            <div className="h-8 w-8 rounded-full bg-stone-200 flex items-center justify-center text-stone-700 text-xs font-semibold ring-2 ring-white">
              <User className="h-4 w-4 text-stone-600" />
            </div>
          </div>
        </nav>
      </div>
    </header>
  );
}
