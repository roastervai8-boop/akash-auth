import { spawn } from "child_process"; import fs from "fs"; import http from "http";
const CHROME="C:/Program Files/Google/Chrome/Application/chrome.exe";
function get(u){return new Promise((res,rej)=>{http.get(u,(r)=>{let d="";r.on("data",c=>d+=c);r.on("end",()=>res(d));}).on("error",rej);});}
async function waitFor(fn,t=40){for(let i=0;i<t;i++){try{return await fn();}catch{await new Promise(r=>setTimeout(r,250));}}throw new Error("timeout");}
const port=9413, profile="C:/Users/AKASH/AppData/Local/Temp/probe2-ct";
fs.rmSync(profile,{recursive:true,force:true});
const p=spawn(CHROME,["--headless=new","--disable-gpu",`--remote-debugging-port=${port}`,`--user-data-dir=${profile}`,"--no-first-run","about:blank"],{stdio:"ignore"});
const l=await waitFor(async()=>{const x=JSON.parse(await get(`http://127.0.0.1:${port}/json/list`));const t=x.find(y=>y.type==="page");if(!t)throw 0;return t;});
const ws=new WebSocket(l.webSocketDebuggerUrl);let id=0;const pend=new Map();
ws.onmessage=(e)=>{const m=JSON.parse(e.data);if(m.id&&pend.has(m.id)){pend.get(m.id)(m);pend.delete(m.id);}};
await new Promise(r=>ws.onopen=r);
const send=(m,p={})=>new Promise(res=>{const i=++id;pend.set(i,res);ws.send(JSON.stringify({id:i,method:m,params:p}));});
await send("Page.enable");await send("Runtime.enable");
await send("Page.navigate",{url:"http://127.0.0.1:4173/"});await new Promise(r=>setTimeout(r,2500));
await send("Runtime.evaluate",{expression:`localStorage.setItem("akash_theme","light");location.reload();`});
await new Promise(r=>setTimeout(r,4000));
const q=async(e)=>{const r=await send("Runtime.evaluate",{expression:e,returnByValue:true});return r.result.result.value;};
console.log("hero block:", await q(`(()=>{const h=document.querySelector('h1');const sp=h.querySelector('span');const r=h.getBoundingClientRect();const sr=sp?sp.getBoundingClientRect():null;const ss=sp?getComputedStyle(sp):null;return JSON.stringify({h1rect:[r.x|0,r.y|0,r.width|0,r.height|0],spanText:sp?sp.innerText:null,spanRect:sr?[sr.x|0,sr.y|0,sr.width|0,sr.height|0]:null,spanColor:ss?ss.color:null,spanFill:ss?ss.webkitTextFillColor:null,spanBgClip:ss?(ss.webkitBackgroundClip||ss.backgroundClip):null,spanBgImage:ss?ss.backgroundImage.slice(0,80):null,opacity:getComputedStyle(h).opacity,vis:getComputedStyle(h).visibility});})()`));
console.log("body children opacity:", await q(`(()=>{const c=[...document.querySelectorAll('body *')].filter(e=>e.getBoundingClientRect().width>200&&e.getBoundingClientRect().height>40).slice(0,6);return JSON.stringify(c.map(e=>({tag:e.tagName,cls:(e.className||'').toString().slice(0,50),op:getComputedStyle(e).opacity,color:getComputedStyle(e).color})));})()`));
console.log("React root attr:", await q(`document.documentElement.outerHTML.slice(0,300)`));
ws.close();p.kill();
