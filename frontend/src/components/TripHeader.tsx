"use client";

import {statusLabel} from "../types/trip"
import React, { useState } from "react";
import {
  Calendar,
  Users,
  MapPin,
  Info,
  Share2,
  Download,
  Check,
  Zap,
} from "lucide-react";
import { useTripStore } from "../store/useTripStore";

export function TripHeader() {
  const { trip } = useTripStore();
  const [copied, setCopied] = useState(false);

  if (!trip) return null;

  const handleShare = async () => {
    if (navigator.clipboard) {
      try { await navigator.clipboard.writeText(trip.final_response) } catch { return }
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    }
  };

  const handleDownload = () => {
    const textContent = trip.title+"\n"+statusLabel[trip.status]+"\nGenerated suggestions\n"+trip.final_response;

    const blob = new Blob([textContent], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${trip.title.toLowerCase().replace(/[^a-z0-9]/g, "-")}-plan.txt`;
    link.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="bg-white rounded-2xl border border-stone-200/80 p-5 sm:p-7 shadow-xs">
      <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-5">
        {/* Left: Title & Badges */}
        <div className="space-y-3 min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-emerald-50 text-emerald-800 border border-emerald-200">
              <Info className="h-3.5 w-3.5 text-emerald-600" />
              {statusLabel[trip.status]}
            </span>

            {trip.latency?.formatted && (
              <span
                title={`Pipeline Latency: ${trip.latency.formatted} (${trip.latency.total_latency_ms} ms)`}
                className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-amber-50 text-amber-900 border border-amber-200/80 shadow-2xs"
              >
                <Zap className="h-3 w-3 text-amber-600 fill-amber-500" />
                <span>{trip.latency.formatted}</span>
              </span>
            )}

            {/* Destination tags */}
            {trip.destinations.map((dest, idx) => (
              <span
                key={`header-dest-${dest}-${idx}`}
                className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-medium bg-stone-100 text-stone-700"
              >
                <MapPin className="h-3 w-3 text-stone-500" />
                {dest}
              </span>
            ))}
          </div>

          <h2 className="text-2xl sm:text-3xl font-semibold text-stone-900 tracking-tight">
            {trip.title}
          </h2>

          <div className="flex flex-wrap items-center gap-4 text-xs sm:text-sm text-stone-500 font-medium">
            <div className="flex items-center gap-1.5">
              <Calendar className="h-4 w-4 text-[#1B4332]" />
              <span>{trip.travel_dates.formatted}</span>
            </div>
            <span>•</span>
            <div className="flex items-center gap-1.5">
              <Users className="h-4 w-4 text-[#1B4332]" />
              <span>{trip.travelers.label==="1 travelers"?"1 traveler":trip.travelers.label}</span>
            </div>
            <span>•</span>
            <div className="flex items-center gap-1.5">
              <span className="font-semibold text-stone-900">
                {trip.budget.estimated_total==null?"Partial budget":trip.budget.currency+" "+trip.budget.estimated_total.toLocaleString()+" estimated"}
              </span>
            </div>
          </div>
        </div>

        {/* Right: Actions */}
        <div className="flex items-center gap-2 self-start lg:self-center">
          <button
            onClick={handleShare}
            className="flex items-center gap-1.5 px-3.5 py-2 text-xs font-medium text-stone-700 bg-white border border-stone-200 rounded-xl hover:bg-stone-50 transition-colors shadow-2xs cursor-pointer"
          >
            {copied ? (
              <>
                <Check className="h-3.5 w-3.5 text-emerald-600" />
                <span>Plan copied</span>
              </>
            ) : (
              <>
                <Share2 className="h-3.5 w-3.5 text-stone-500" />
                <span>Copy Plan</span>
              </>
            )}
          </button>

          <button
            onClick={handleDownload}
            className="flex items-center gap-1.5 px-3.5 py-2 text-xs font-medium text-white bg-[#1B4332] hover:bg-[#2D6A4F] rounded-xl transition-colors shadow-2xs cursor-pointer"
          >
            <Download className="h-3.5 w-3.5 text-emerald-100" />
            <span>Download Plan</span>
          </button>
        </div>
      </div>
    </div>
  );
}
