"use client"
import {useEffect,useRef} from "react"
import {Loader2} from "lucide-react"
import {useTripStore} from "../store/useTripStore"

export function ProgressModal(){
  const {isLoading,progress,cancel,trip}=useTripStore()
  const ref=useRef<HTMLDialogElement>(null)
  useEffect(()=>{
    const dialog=ref.current
    if(isLoading)dialog?.showModal()
    return ()=>dialog?.close()
  },[isLoading])
  return <dialog ref={ref} aria-labelledby="loading" onCancel={e=>{e.preventDefault();cancel()}}
    className="m-auto p-8 rounded-2xl text-center max-w-sm w-[90%] shadow-xl">
    <Loader2 className="mx-auto motion-safe:animate-spin text-emerald-800 mb-3"/>
    <h2 id="loading" role="status" className="font-semibold">{progress?progress.description+" · "+progress.status:trip?"Updating your trip…":"Planning your trip…"}</h2>
    <p className="text-sm text-stone-600 my-4">If you cancel, work may continue on the server.</p>
    <button className="rounded-lg border px-4 py-2" onClick={()=>cancel()}>Cancel</button>
  </dialog>
}
