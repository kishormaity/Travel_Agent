"use client";

import React from "react";
import {
  LayoutDashboard,
  CalendarDays,
  Plane,
  Building2,
  PieChart,
  Map, CloudSun, Landmark,
} from "lucide-react";
import { useTripStore } from "../store/useTripStore";
import { ActiveTabType } from "../types/trip";

interface TabItem {
  id: ActiveTabType;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
}

export function WorkspaceTabs() {
  const { activeTab, setActiveTab } = useTripStore();

  const tabs: TabItem[] = [
    { id: "overview", label: "Overview", icon: LayoutDashboard },
    {
      id: "itinerary",
      label: "Itinerary",
      icon: CalendarDays,
    },
    {
      id: "flights",
      label: "Flights",
      icon: Plane,
    },
    {
      id: "hotels",
      label: "Hotels",
      icon: Building2,
    },
    {
      id: "budget",
      label: "Budget",
      icon: PieChart,
    },
    {id:"attractions",label:"Attractions",icon:Landmark},
    {id:"weather",label:"Weather",icon:CloudSun},
    {id:"map",label:"Map",icon:Map},
  ];

  return (
    <div className="w-full border-b border-stone-200 bg-white rounded-t-2xl px-2 sm:px-4">
      <nav className="flex flex-wrap space-x-1 sm:space-x-2 overflow-x-auto scrollbar-none py-2">
        {tabs.map((tab) => {
          const Icon = tab.icon;
          const isActive = activeTab === tab.id;

          return (
            <button
              key={tab.id} aria-pressed={isActive}
              onClick={() => setActiveTab(tab.id)}
              className={`flex items-center gap-2 px-3.5 py-2.5 rounded-xl text-xs sm:text-sm font-medium transition-all whitespace-nowrap cursor-pointer ${
                isActive
                  ? "bg-[#1B4332] text-white shadow-2xs"
                  : "text-stone-600 hover:text-stone-900 hover:bg-stone-100/70"
              }`}
            >
              <Icon className={`h-4 w-4 ${isActive ? "text-emerald-200" : "text-stone-500"}`} />
              <span>{tab.label}</span>
            </button>
          );
        })}
      </nav>
    </div>
  );
}
