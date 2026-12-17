import {safeLink,type TripData} from "../../types/trip"
export type Props={trip:TripData}
export function price(value?:number|null,unit?:string|null){
  return value==null?"Unavailable":(unit??"Currency unknown")+" "+value.toLocaleString("en-IN",{maximumFractionDigits:2})
}
export function External({url,label="Provider link"}:{url?:string|null,label?:string}){
  const href=safeLink(url)
  return href?<a className="underline text-emerald-800" target="_blank" rel="noopener noreferrer" href={href}>{label} ↗</a>:null
}
export function Panel({title,children}:{title:string,children:React.ReactNode}){
  return <section className="space-y-4 text-sm text-stone-700"><h2 className="font-semibold tracking-tight text-xl text-stone-900">{title}</h2>{children}</section>
}
export function Card({title,children}:{title:string,children:React.ReactNode}){
  return <article className="min-w-0 p-5 rounded-2xl border border-stone-200 shadow-xs bg-white space-y-2 leading-relaxed">
    <h3 className="font-semibold text-base text-[#1B4332]">{title}</h3>{children}</article>
}
