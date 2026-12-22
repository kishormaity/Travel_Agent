import { create } from "zustand";
import { TripData, ActiveTabType, ProgressEventPayload } from "../types/trip";
import { mockKeralaTrip } from "../data/mockKeralaTrip";
import { planTripWithApi } from "../lib/api";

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
  currency: string;
  tripType: "roundtrip" | "oneway";
}

export function localToday() {
  const now = new Date();
  return [now.getFullYear(), String(now.getMonth() + 1).padStart(2, "0"), String(now.getDate()).padStart(2, "0")].join("-");
}

export function formComplete(form: TripFormState, today: string) {
  return Boolean(form.origin.trim() && form.destination.trim() && today &&
    form.startDate >= today && form.endDate >= form.startDate &&
    form.adults >= 1 && form.cabinClass && form.maxStops &&
    form.budget !== null && form.budget > 0);
}

interface TripStoreState {
  trip: TripData | null;
  activeTab: ActiveTabType;
  isLoading: boolean;
  progressEvents: ProgressEventPayload[];
  currentProgressMessage: string;
  formState: TripFormState;
  hasGeneratedTrip: boolean;
  errorMessage: string | null;

  // Actions
  setActiveTab: (tab: ActiveTabType) => void;
  updateFormState: (updates: Partial<TripFormState>) => void;
  planTrip: () => Promise<void>;
  resetToMock: () => void;
  clearError: () => void;
}

export const useTripStore = create<TripStoreState>((set, get) => ({
  trip: null,
  activeTab: "overview",
  isLoading: false,
  progressEvents: [],
  currentProgressMessage: "",
  hasGeneratedTrip: false,
  errorMessage: null,
  formState: {
    destination: "",
    origin: "",
    dates: "",
    startDate: "",
    endDate: "",
    days: 0,
    travelers: 0,
    adults: 0,
    children: 0,
    infants: 0,
    cabinClass: "",
    maxStops: "",
    budget: null,
    currency: "INR",
    tripType: "roundtrip",
  },

  setActiveTab: (tab: ActiveTabType) => {
    set({ activeTab: tab });
  },

  updateFormState: (updates: Partial<TripFormState>) => {
    set((state) => ({
      formState: { ...state.formState, ...updates },
    }));
  },

  clearError: () => {
    set({ errorMessage: null });
  },

  resetToMock: () => {
    set({
      trip: null,
      hasGeneratedTrip: false,
      activeTab: "overview",
      isLoading: false,
      progressEvents: [],
      errorMessage: null,
    });
  },

  planTrip: async () => {
    const { formState } = get();
    if (!formComplete(formState, localToday()) || formState.budget === null) return;
    set({
      isLoading: true,
      progressEvents: [],
      currentProgressMessage: `Planning trip to ${formState.destination}...`,
      errorMessage: null,
    });

    try {
      const totalTravelers = formState.adults + formState.children + formState.infants;
      const result = await planTripWithApi(
        {
          destination: formState.destination,
          origin: formState.origin,
          startDate: formState.startDate,
          endDate: formState.tripType === "roundtrip" ? formState.endDate : undefined,
          days: formState.days,
          travelers: totalTravelers,
          adults: formState.adults,
          children: formState.children,
          infants: formState.infants,
          cabinClass: formState.cabinClass,
          maxStops: formState.maxStops,
          budget: formState.budget,
          currency: formState.currency,
          tripType: formState.tripType,
        },
        (evt) => {
          set((prev) => ({
            currentProgressMessage: evt.description,
            progressEvents: [...prev.progressEvents, evt],
          }));
        }
      );

      // Set fresh state reference guaranteed to trigger React re-render
      set({
        trip: { ...result },
        hasGeneratedTrip: true,
        isLoading: false,
        activeTab: "overview",
        errorMessage: null,
      });

      // Smooth scroll down to workspace
      setTimeout(() => {
        const workspaceEl = document.getElementById("trip-workspace");
        if (workspaceEl) {
          workspaceEl.scrollIntoView({ behavior: "smooth" });
        }
      }, 50);
    } catch (error: any) {
      console.error("Error planning trip:", error);
      const userMessage = error?.message || "No data returned from backend. Please verify your query or try again.";
      set({
        trip: null,
        hasGeneratedTrip: false,
        isLoading: false,
        currentProgressMessage: "",
        errorMessage: userMessage,
      });

      // Smooth scroll down to notification area
      setTimeout(() => {
        const workspaceEl = document.getElementById("trip-workspace");
        if (workspaceEl) {
          workspaceEl.scrollIntoView({ behavior: "smooth" });
        }
      }, 50);
    }
  },
}));
