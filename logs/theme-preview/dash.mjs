import { spawn } from "child_process"; import fs from "fs"; import http from "http";
const CHROME="C:/Program Files/Google/Chrome/Application/chrome.exe";
function get(u){return new Promise((res,rej)=>{http.get(u,(r)=>{let d="";r.on("data",c=>d+=c);r.on("end",()=>res(d));}).on("error",rej);});}
async function waitFor(fn,t=50){for(let i=0;i<t;i++){try{return await fn();}catch{await new Promise(r=>setTimeout(r,250));}}throw new Error("timeout");}
const OUT="C:/Users/AKASH/Desktop/keyauth by akash/logs/theme-preview";
const API="https://wbapp-8kvqt7yeqgcvpsxx7ihuzr.apps.workbuddy.host";
const USER="akash123456789", PASS="AkashVault7842TigerRiver936";

for (const theme of ["light","dark"]) {
  const port=9500+Math.floor(Math.random()*300);
  const profile=`C:/Users/AKASH/AppData/Local/Temp/dash-${theme}`;
  fs.rmSync(profile,{recursive:true,force:true});
  const p=spawn(CHROME,["--headless=new","--disable-gpu","--hide-scrollbars","--window-size=1600,1200",`--remote-debugging-port=${port}`,`--user-data-dir=${profile}`,"--no-first-run","about:blank"],{stdio:"ignore"});
  const l=await waitFor(async()=>{const x=JSON.parse(await get(`http://127.0.0.1:${port}/json/list`));const t=x.find(y=>y.type==="page");if(!t)throw 0;return t;});
  const ws=new WebSocket(l.webSocketDebuggerUrl);let id=0;const pend=new Map();
  ws.onmessage=(e)=>{const m=JSON.parse(e.data);if(m.id&&pend.has(m.id)){pend.get(m.id)(m);pend.delete(m.id);}};
  await new Promise(r=>ws.onopen=r);
  const send=(m,pr={})=>new Promise(res=>{const i=++id;pend.set(i,res);ws.send(JSON.stringify({id:i,method:m,params:pr}));});
  await send("Page.enable");await send("Runtime.enable");
  await send("Emulation.setEmulatedMedia",{features:[{name:"prefers-reduced-motion",value:"reduce"}]});
  await send("Page.navigate",{url:"http://127.0.0.1:4173/"});
  await new Promise(r=>setTimeout(r,2000));
  await send("Runtime.evaluate",{expression:`localStorage.setItem("akash_theme","${theme}")`});
  await send("Page.navigate",{url:"http://127.0.0.1:4173/"});
  await new Promise(r=>setTimeout(r,3500));
  await send("Runtime.evaluate",{expression:`(()=>{const set=(el,v)=>{const s=Object.getOwnPropertyDescriptor(el.constructor.prototype,'value').set;s.call(el,v);el.dispatchEvent(new Event('input',{bubbles:true}));};const u=document.querySelector('input[type=text],input:not([type])');const pw=document.querySelector('input[type=password]');if(u)set(u,${JSON.stringify(USER)});if(pw)set(pw,${JSON.stringify(PASS)});return !!u&&!!pw;})()`});
  await new Promise(r=>setTimeout(r,800));
  await send("Runtime.evaluate",{expression:`(()=>{const b=[...document.querySelectorAll('button')].find(x=>/Sign in to Dashboard/i.test(x.textContent));if(b){b.click();return 'clicked';}return 'nobtn';})()`});
  await new Promise(r=>setTimeout(r,6000));
  const st=await send("Runtime.evaluate",{expression:`document.body.innerText.slice(0,120)`,returnByValue:true});
  console.log(theme,"->",st.result.result.value.replace(/\n/g," | ").slice(0,100));
  const shot=await send("Page.captureScreenshot",{format:"png",captureBeyondViewport:true});
  fs.writeFileSync(`${OUT}/dash-${theme}.png`,Buffer.from(shot.result.data,"base64"));
  ws.close();p.kill();await new Promise(r=>setTimeout(r,400));
}
