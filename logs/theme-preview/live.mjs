import { spawn } from "child_process"; import fs from "fs"; import http from "http";
const CHROME="C:/Program Files/Google/Chrome/Application/chrome.exe";
function get(u){return new Promise((res,rej)=>{http.get(u,(r)=>{let d="";r.on("data",c=>d+=c);r.on("end",()=>res(d));}).on("error",rej);});}
async function waitFor(fn,t=50){for(let i=0;i<t;i++){try{return await fn();}catch{await new Promise(r=>setTimeout(r,250));}}throw new Error("timeout");}
const OUT="C:/Users/AKASH/Desktop/keyauth by akash/logs/theme-preview";
for (const theme of ["light","dark"]) {
  const port=9800+Math.floor(Math.random()*150);
  const profile=`C:/Users/AKASH/AppData/Local/Temp/live-${theme}`;
  fs.rmSync(profile,{recursive:true,force:true});
  const p=spawn(CHROME,["--headless=new","--disable-gpu","--hide-scrollbars","--window-size=1440,1000",`--remote-debugging-port=${port}`,`--user-data-dir=${profile}`,"--no-first-run","about:blank"],{stdio:"ignore"});
  const l=await waitFor(async()=>{const x=JSON.parse(await get(`http://127.0.0.1:${port}/json/list`));const t=x.find(y=>y.type==="page");if(!t)throw 0;return t;});
  const ws=new WebSocket(l.webSocketDebuggerUrl);let id=0;const pend=new Map();
  ws.onmessage=(e)=>{const m=JSON.parse(e.data);if(m.id&&pend.has(m.id)){pend.get(m.id)(m);pend.delete(m.id);}};
  await new Promise(r=>ws.onopen=r);
  const send=(m,pr={})=>new Promise(res=>{const i=++id;pend.set(i,res);ws.send(JSON.stringify({id:i,method:m,params:pr}));});
  await send("Page.enable");await send("Runtime.enable");
  await send("Emulation.setEmulatedMedia",{features:[{name:"prefers-reduced-motion",value:"reduce"}]});
  await send("Page.navigate",{url:"https://akash-auth.netlify.app/"});
  await new Promise(r=>setTimeout(r,2500));
  await send("Runtime.evaluate",{expression:`localStorage.setItem("akash_theme","${theme}")`});
  await send("Page.navigate",{url:"https://akash-auth.netlify.app/"});
  await new Promise(r=>setTimeout(r,5000));
  const th=await send("Runtime.evaluate",{expression:"document.documentElement.getAttribute('data-theme')",returnByValue:true});
  const ver=await send("Runtime.evaluate",{expression:"document.body.innerText.includes('v2.15.0')",returnByValue:true});
  const shot=await send("Page.captureScreenshot",{format:"png",captureBeyondViewport:true});
  fs.writeFileSync(`${OUT}/live-${theme}.png`,Buffer.from(shot.result.data,"base64"));
  console.log("live",theme,"theme=",th.result.result.value,"hasV2150=",ver.result.result.value);
  ws.close();p.kill();await new Promise(r=>setTimeout(r,400));
}
