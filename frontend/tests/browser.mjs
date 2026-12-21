// Run from frontend after building with NEXT_PUBLIC_API_URL=http://127.0.0.1:18083
import {randomBytes} from "node:crypto"
import {once} from "node:events"
import {spawn} from "node:child_process"
import fs from "node:fs"
import os from "node:os"
import path from "node:path"
import assert from "node:assert/strict"
const sleep=ms=>new Promise(r=>setTimeout(r,ms))
const children=[]
const origin="http://127.0.0.1:13003", api="http://127.0.0.1:18083/api/v1"
const {WAYFARER_TEST_DATABASE_URL,...env}=process.env
delete env.PGPASSWORD
const secret=randomBytes(32).toString("hex")
function launch(file,args,cwd=".",backend=false){
  const child=spawn(file,args,{cwd,env:backend?{...env,WAYFARER_TEST_DATABASE_URL,WF_BROWSER_SECRET:secret}:env,
    windowsHide:true,stdio:[backend?"pipe":"ignore","inherit","inherit"]})
  children.push(child)
  child.on("error",e=>console.error(e.code))
  return child
}
async function until(check,label){
  for(let i=0;i<220;i++){
    if(children.some(c=>c.exitCode!=null))throw Error("Server exited")
    const ok=await check()
    if(ok)return ok
    await sleep(100)
  }
  throw Error("Timeout waiting for "+label)
}
let ws,run,cmd
async function test(){
  const profile=fs.mkdtempSync(path.join(os.tmpdir(),"wayfarer-chrome-"))
  const start=mode=>launch(path.resolve("../.venv/Scripts/python.exe"),["-c","import runpy; runpy.run_path('frontend/tests/server.py')",mode],"..",true)
  let server=start("synthetic")
  async function restart(){
    children.splice(children.indexOf(server),1)
    const stopped=once(server,"exit")
    server.stdin.end("stop\n")
    await stopped
    server=start("graph")
    await until(()=>fetch(api+"/trips").then(r=>r.status===401).catch(()=>false),"restarted FastAPI")
    console.log("Fresh FastAPI process ready",server.pid)
  }
  launch(process.execPath,["node_modules/next/dist/bin/next","start","-H","127.0.0.1","-p","13003"])
  launch(process.env.CHROME_PATH||"C:/Program Files/Google/Chrome/Application/chrome.exe",
    ["--headless=new","--disable-background-networking","--disable-component-update","--disable-sync","--no-first-run",
     "--no-default-browser-check","--remote-debugging-port=0","--user-data-dir="+profile,
     "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1","about:blank"])
  const portFile=path.join(profile,"DevToolsActivePort")
  const port=await until(()=>{
    try{
      return fs.readFileSync(portFile,"utf8").match(/^(\d+)\r?\n/)?.[1]
    }catch(error){
      if(!["ENOENT","EBUSY"].includes(error.code))throw error
    }
  },"Chrome")
  const tab=(await (await fetch("http://127.0.0.1:"+port+"/json/list")).json()).find(t=>t.type==="page")
  ws=new WebSocket(tab.webSocketDebuggerUrl)
  await new Promise(resolve=>ws.onopen=resolve)
  const calls=new Map()
  let id=0
  ws.onmessage=({data})=>{
    const r=JSON.parse(data)
    calls.get(r.id)?.(r)
    calls.delete(r.id)
  }
  cmd=(method,params={})=>new Promise((resolve,reject)=>{
    calls.set(++id,r=>r.error?reject(Error(method)):resolve(r.result))
    ws.send(JSON.stringify({id,method,params}))
  })
  run=async expression=>{
    const r=await cmd("Runtime.evaluate",{expression,returnByValue:true,awaitPromise:true})
    if(r.exceptionDetails)throw Error("DOM action failed "+expression.slice(0,100))
    return r.result.value
  }
  const size=(width,height)=>cmd("Emulation.setDeviceMetricsOverride",{width,height,deviceScaleFactor:1,mobile:width<500})
  const shot=async name=>{
    await sleep(400)
    assert.ok(await run("document.documentElement.scrollWidth<=innerWidth"))
    const {data}=await cmd("Page.captureScreenshot",{format:"png"})
    fs.writeFileSync(path.join(os.tmpdir(),"wayfarer_L2_"+name+".png"),Buffer.from(data,"base64"))
    console.log("Captured",name)
  }
  const waitFor=s=>until(()=>run("document.body.innerText.includes("+JSON.stringify(s)+")"),s)
  const click=async (label,selector="button")=>{
    const expression="Array.from(document.querySelectorAll("+JSON.stringify(selector)+")).find(b=>b.innerText.trim()==="+JSON.stringify(label)+")"
    await until(()=>run("!!"+expression),label)
    await run(expression+".click()")
    await sleep(70)
  }
  const fill=async (selector,value)=>{
    await run("((el)=>{Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(el,"+JSON.stringify(value)+"); el.dispatchEvent(new Event('input',{bubbles:true}))})(document.querySelector("+JSON.stringify(selector)+"))")
    await sleep(80)
  }
  async function completeFields(){
    const disabled=()=>run("document.querySelector('form button[type=submit]').disabled")
    assert.ok(await disabled())
    const press=async selector=>{
      await run("document.querySelector("+JSON.stringify(selector)+").click()")
      await sleep(100)
    }
    await press('[aria-label="Origin City / Airport *"]')
    await fill('[aria-label="Search origins"]',"Delhi")
    await click("Use Delhi")
    await fill('[aria-label="Departure date"]',"2027-03-01")
    await press('[aria-label="Travellers *"]')
    await press('[aria-label="Increase adults"]')
    await click("Done")
    await press('[aria-label="Cabin Class *"]')
    await press('[data-choice="ECONOMY"]')
    await press('[aria-label="Flight Stops *"]')
    await press('[data-choice="ANY"]')
    await fill('[aria-label="Total budget"]',"90000")
    assert.ok(await disabled())
    await fill('[aria-label="Return date"]',"2027-03-04")
    assert.equal(await disabled(),false)
    await waitFor("4 Days Trip")
  }
  const plan=async note=>{
    await fill('[placeholder="Optional preferences"]',note)
    await click("Plan Trip","form button[type=submit]")
  }
  const chat=async msg=>{
    await fill("input[name=message]",msg)
    await click("Send")
  }
  await until(()=>fetch(origin).then(r=>r.ok).catch(()=>false),"Next")
  await until(()=>fetch(api+"/trips").then(r=>r.status===401).catch(()=>false),"FastAPI")
  const auth=async()=>({Authorization:"Bearer "+(await (await fetch(api+"/session",{method:"POST"})).json()).token,"Content-Type":"application/json"})
  const a=await auth(),b=await auth()
  assert.equal((await fetch(api+"/trips",{method:"POST",headers:a,body:JSON.stringify({destination:"Jaipur"})})).status,422)
  const first=await (await fetch(api+"/trips",{method:"POST",headers:a,body:JSON.stringify({
    destination:"Jaipur",origin:"Delhi",days:5,travelers:1,adults:1,children:0,infants:0,
    trip_type:"oneway",start_date:"2027-03-01",cabin_class:"ECONOMY",max_stops:"ANY",budget:90000})})).json()
  assert.ok(first.trip_id)
  assert.equal((await fetch(api+"/trips/"+first.trip_id,{headers:b})).status,404)
  assert.equal((await fetch(api+"/chat",{method:"POST",headers:b,body:JSON.stringify({message:"Hello",conversation_id:first.conversation_id})})).status,404)
  assert.equal((await fetch(api+"/session",{method:"DELETE",headers:a})).status,200)
  assert.equal((await fetch(api+"/trips",{headers:a})).status,401)
  console.log("Authenticated ownership and revocation passed")
  await size(1440,1050)
  await cmd("Network.enable")
  await cmd("Network.setBlockedURLs",{urls:["https://*","http://localhost:*"]})
  await cmd("Page.navigate",{url:origin})
  await waitFor("Select Destination")
  await sleep(650)
  await until(async()=>{
    if(await run("!!document.querySelector('[aria-label=\"Search destinations\"]')")) return true
    await run("Array.from(document.querySelectorAll('button')).find(b=>b.innerText.includes('Select Destination'))?.click()")
    await sleep(250)
    return false
  },"destination picker")
  await fill('[aria-label="Search destinations"]',"Jaipur")
  await click("Use Jaipur")
  await completeFields()
  await shot("planner")
  await size(390,844)
  await shot("mobile-planner")
  await size(1440,1050)
  await plan("initial")
  await waitFor("Planning your trip")
  assert.ok(await run("document.activeElement.closest('dialog')!==null"))
  await waitFor("Initial Jaipur suggestions")
  await shot("overview")
  for(const [label,expected] of Object.entries({Flights:"Passenger coverage unknown",Hotels:"Garden Inn",Itinerary:"Day 1",Attractions:"Rating unavailable",Weather:"2026-03-01",Map:"Google Maps",Budget:"Partial budget"})){
    await click(label,"#trip-workspace nav button")
    await waitFor(expected)
    if(label==="Itinerary"){
      await waitFor("Schedule")
      await shot("schedule")
      await click("Day 2")
      assert.equal(await run("document.querySelectorAll('details[open]').length"),1)
      await click("Read generated report")
      await waitFor("Initial Jaipur suggestions")
    }
    if(label==="Attractions"){
      await fill("input[type=search]","not-present")
      await waitFor("No attractions")
      await fill("input[type=search]","Amber")
      await waitFor("Amber Fort")
    }
    console.log(label,expected)
  }
  await shot("budget")
  await size(390,844)
  await click("Weather","#trip-workspace nav button")
  await run("document.querySelector('#trip-workspace nav').scrollIntoView({block:'center'})")
  await shot("mobile")
  await size(1440,1050)
  await chat("Update trip to Jaipur")
  await waitFor("Task 1")
  await shot("progress")
  await waitFor("Updated Jaipur suggestions")
  console.log("Same conversation and SSE passed")
  await chat("slow")
  await waitFor("Task 1")
  await click("Cancel")
  await waitFor("Stopped waiting")
  await run("((el)=>{el.value='oneway';el.dispatchEvent(new Event('change',{bubbles:true}))})(document.querySelector('select:has(option[value=oneway])'))")
  await sleep(120)
  await fill('input[max="31"]',"4")
  await plan("second")
  await waitFor("4-Day Jaipur Journey")
  await waitFor("Independent plan")
  await sleep(2100)
  assert.ok(await run("document.body.innerText.includes('Independent plan') && !document.body.innerText.includes('Stale response')"))
  console.log("Cancelled stream and independent trip passed")
  await plan("empty")
  await waitFor("No matching results")
  await plan("complete")
  await waitFor("Searches completed")
  await click("Budget","#trip-workspace nav button")
  await waitFor("Partial budget")
  await fill('input[type="date"]',"2027-03-01")
  await plan("complete dated")
  await waitFor("Searches completed")
  await click("Budget","#trip-workspace nav button")
  await waitFor("Within budget")
  await shot("complete")
  await click("Itinerary","#trip-workspace nav button")
  await waitFor("50 min activity circuit")
  await shot("optimized")
  await click("My Trips")
  await click("End session")
  await waitFor("Session ended")
  console.log("Empty results, complete budget and UI revocation passed")
  await until(async()=>{
    if(await run("!!document.querySelector('[aria-label=\"Search destinations\"]')")) return true
    await run("Array.from(document.querySelectorAll('button')).find(b=>b.innerText.includes('Select Destination'))?.click()")
    await sleep(250)
    return false
  },"destination picker")
  await fill('[aria-label="Search destinations"]',"Jaipur")
  await click("Use Jaipur")
  await completeFields()
  await plan("failure")
  await waitFor("Travel providers unavailable")
  await plan("broken")
  await waitFor("could not complete")
  assert.ok(await run("!document.body.innerText.includes('private fixture detail') && !document.querySelector('input[name=message]')"))
  await plan("expire")
  await waitFor("Initial Jaipur suggestions")
  await sleep(1300)
  await chat("Check session")
  await waitFor("Session ended")
  assert.ok(await run("!document.querySelector('input[name=message]')"))
  console.log("Provider failure, sanitized error and server expiry passed")
  await restart()
  await until(async()=>{
    if(await run("!!document.querySelector('[aria-label=\"Search destinations\"]')")) return true
    await run("Array.from(document.querySelectorAll('button')).find(b=>b.innerText.includes('Select Destination'))?.click()")
    await sleep(250)
    return false
  },"destination picker")
  await fill('[aria-label="Search destinations"]',"Jaipur")
  await click("Use Jaipur")
  await completeFields()
  await plan("original-note")
  await waitFor("Keep your itinerary flexible")
  await plan("second")
  await waitFor("Keep your itinerary flexible")
  await restart()
  async function reopen(){
    await click("My Trips")
    await until(()=>run("document.querySelectorAll('header button strong').length===2"),"two saved plans")
    await shot(await run("document.body.innerText.includes('v2')")?"revisions":"history")
    await run("document.querySelectorAll('header button strong')[1].click()")
    await until(()=>run("!document.querySelector('header button strong')"),"open saved trip")
  }
  await reopen()
  await click("Budget","#trip-workspace nav button")
  await waitFor("Partial budget")
  await shot("restored")
  await run("document.querySelector('input[name=save]').click()")
  await chat("restore-context Plan a 3-day Jaipur trip")
  // The dated form schedules flight and place tasks concurrently. Either may update the live region first.
  await until(()=>run("/^Task [1-3] /.test(document.querySelector('#loading')?.innerText || '')"),"trip task progress")
  await waitFor("Allow extra time between stops")
  await waitFor("Saved a new trip revision")
  await restart()
  await reopen()
  await waitFor("Keep your itinerary flexible")
  await click("My Trips")
  await until(()=>run("document.querySelectorAll('header button strong').length===2"),"revision list")
  await waitFor("v2")
  await run("document.querySelector('header button strong').click()")
  await until(()=>run("!document.querySelector('header button strong')"),"latest revision")
  await waitFor("Allow extra time between stops")
  await shot("revision")
  await click("Itinerary","#trip-workspace nav button")
  await click("Open booking sandbox")
  await waitFor("Review synthetic offer")
  await click("Review synthetic offer")
  await waitFor("Approve one simulated reservation")
  await run(`document.querySelector('[aria-label="Booking sandbox"]').scrollIntoView({block:'center'})`)
  await shot("sandbox")
  await click("Approve one simulated reservation")
  await waitFor("Run simulation")
  await restart()
  await click("Refresh sandbox status")
  await waitFor("Run simulation")
  await click("Run simulation")
  await waitFor("SIM-")
  await shot("simulated")
  await click("Flight demo")
  await waitFor("No flight simulation yet")
  await click("Review synthetic offer")
  await waitFor("DEMO-01")
  await click("Reject simulation")
  await waitFor("Sandbox status · REJECTED")
  await click("Sandbox history")
  await waitFor("DEMO-INN-1 · v2 · CONFIRMED")
  await shot("history-sandbox")
  await run("Array.from(document.querySelectorAll('button')).find(b=>b.innerText.includes('DEMO-INN-1')).click()")
  await waitFor("Back to history")
  await waitFor("Not valid for travel")
  await shot("detail-sandbox")
  await click("Draft transport replanning request")
  assert.ok(await run("document.querySelector('input[name=message]').value.includes('transport only')"))
  await click("Return to itinerary")
  console.log("Sandbox history, separate components, reference labeling and unsent draft passed")
  console.log("Sandbox approval survived backend restart and synthetic receipt verified")
  await click("My Trips")
  await click("End session")
  await waitFor("Session ended")
  console.log("PostgreSQL: real graph, two restarts, owned history, earlier plan, partial budget, SSE and revision passed")
}
const guard=setTimeout(()=>{for(const child of children)child.kill();process.exit(2)},220000)
test().catch(async e=>{
  console.error(e)
  if(run && ws.readyState===1)console.log(await run("document.body.innerText.slice(-550)"))
  process.exitCode=1
}).finally(async()=>{
  if(ws?.readyState===1){void cmd("Browser.close");await sleep(250);ws.close()}
  for(const child of children)if(child.exitCode===null)child.kill()
  clearTimeout(guard)
})
