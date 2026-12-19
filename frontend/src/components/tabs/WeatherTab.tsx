import {Props, Panel, Card} from "./shared"
const labels=new Map([["forecast","Forecast"],["historical","Historical observation"],["seasonal_estimate","Seasonal estimate"],
  ["realtime_observation","Current observation"],["mixed","Mixed sources"]])
export function WeatherTab({trip}:Props){
  return <Panel title="Weather">
    {!trip.weather.length && <p>Weather unavailable.</p>}
    {trip.weather.map((w,i)=><Card key={i} title={w.city??"Conditions"}>
      <p>{labels.get(w.data_type??"")??"Unavailable"} {w.provider} {w.observation_time}</p>
      {w.data_type==="realtime_observation" && <p>{w.condition} {w.temperature_c!=null && w.temperature_c+"°C"}</p>}
      <div className="grid gap-3 md:grid-cols-3">{w.daily_forecast?.map((d,j)=>{
        const label=labels.get(d.data_type??"")
        return <div key={j} className="rounded-xl p-4 bg-stone-50">
          <b>{d.date} · {label??"Unavailable"}</b>
          {d.source_date && <p>Source date · {d.source_date}</p>}
          {label && <><p>{d.condition}</p>
            {d.temp_min_c!=null && <p>Low {d.temp_min_c}°C</p>}
            {d.temp_max_c!=null && <p>High {d.temp_max_c}°C</p>}
            {d.data_type==="forecast" && d.precipitation_probability!=null && <p>Rain probability {d.precipitation_probability}%</p>}
            <p>{d.recommendation}</p></>}
        </div>
      })}</div>
    </Card>)}
  </Panel>
}
