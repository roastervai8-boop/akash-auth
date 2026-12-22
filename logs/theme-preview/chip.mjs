import { spawn } from "child_process";
import fs from "fs";
import http from "http";

const CHROME = "C:/Program Files/Google/Chrome/Application/chrome.exe";
const OUT = "C:/Users/AKASH/Desktop/keyauth by akash/logs/theme-preview";
function get(url){return new Promise((res,rej)=>{http.get(url,r=>{let d="";r.on("data",c=>d+=c);r.on("end",()=>res(d));}).on("error",rej);});}
async function waitFor(fn,tries=40){for(let i=0;i<tries;i++){try{return await fn();}catch{await new Promise(r=>setTimeout(r,250));}}throw new Error("timeout");}

const port = 9333;
const profile = "C:/Users/AKASH/AppData/Local/Temp/chip-profile";
fs.rmSync(profile,{recursive:true,force:true});
const proc = spawn(CHROME,["--headless=new","--disable-gpu","--hide-scrollbars","--window-size=1440,1000",`--remote-debugging-port=${port}`,`--user-data-dir=${profile}`,"--no-first-run","about:blank"],{stdio:"ignore"});
const targets = await waitFor(async()=>{const l=JSON.parse(await get(`http://127.0.0.1:${port}/json/list`));const t=l.find(x=>x.type==="page");if(!t)throw new Error("no page");return t;});
const ws = new WebSocket(targets.webSocketDebuggerUrl);
let id=0; const pending=new Map();
ws.onmessage=(e)=>{const m=JSON.parse(e.data); if(m.id&&pending.has(m.id)){pending.get(m.id)(m);pending.delete(m.id);}};
await new Promise(r=>ws.onopen=r);
const send=(method,params={})=>new Promise(res=>{const i=++id;pending.set(i,res);ws.send(JSON.stringify({id:i,method,params}));});

await send("Page.enable"); await send("Runtime.enable");
await send("Emulation.setDeviceMetricsOverride",{width:1440,height:1000,deviceScaleFactor:1,mobile:false});
await send("Page.navigate",{url:"http://127.0.0.1:4173/"});
await new Promise(r=>setTimeout(r,3000));
await send("Runtime.evaluate",{expression:`localStorage.setItem("akash_theme","dark");location.reload();`});
await new Promise(r=>setTimeout(r,4000));
const res = await send("Runtime.evaluate",{expression:`(() => {
  const chips=[]; document.querySelectorAll(".chip-float,.chip-float-slow").forEach(c=>{const r=c.getBoundingClientRect();chips.push({t:c.textContent.trim().slice(0,20),x:Math.round(r.x),y:Math.round(r.y),w:Math.round(r.width),h:Math.round(r.height)});});
  const card=document.querySelector(".glass.ring-glow");
  const cr=card?card.getBoundingClientRect():null;
  const overlap=(a,b)=>!(a.x+a.w<=b.x||b.x+b.w<=a.x||a.y+a.h<=b.y||b.y+b.h<=a.y);
  return JSON.stringify({chips,card:cr?{x:Math.round(cr.x),y:Math.round(cr.y),w:Math.round(cr.width),h:Math.round(cr.height)}:null,overlaps:cr?chips.map(c=>({t:c.t,hit:overlap(c,cr)})):[]},null,1);
})()`,returnByValue:true});
console.log(res.result?.result?.value);
const shot=await send("Page.captureScreenshot",{format:"png"});
fs.writeFileSync(`${OUT}/hero-dark.png`,Buffer.from(shot.result.data,"base64"));
ws.close(); proc.kill();
