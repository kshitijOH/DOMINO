"use strict";
const main = document.querySelector("main"), nav = document.querySelector("nav");
const menu = document.querySelector("#menu"), rail = document.querySelector("#rail");
const names = {delivery:"Free delivery", inventory:"Retail inventory", workshop:"Workshop staffing"};
const pages = {
  command:["Command Centre",home,"M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z"],
  decision:["Decision Explorer",decision,"M5 3h14v18H5zM9 8h6M9 12h6M9 16h3"],
  lab:["Adversarial Lab",lab,"M3 12h5l3-8 3 16 3-8h4"],
  compound:["Compound Vulnerability",compound,"M3 5h4l10 14h4M3 19h4L17 5h4M18 2l3 3-3 3M18 16l3 3-3 3"],
  breaks:["Breaking Points",breaks,"M3 18h5V6h5m4 0h4M15 3l-2 9m2 3-1 6"],
  mutation:["Mutation Simulator",mutation,"M3 7h6m4 0h8M3 17h12m4 0h2M9 4h4v6H9zM15 14h4v6h-4z"],
  evaluation:["Evaluation Centre",evaluation,"M4 20V11h3v9zM11 20V4h3v16zM18 20v-6h3v6z"],
  architecture:["Architecture & Limits",architecture,"M12 2 2 7l10 5 10-5zM2 12l10 5 10-5M2 17l10 5 10-5"]
};
const icons = ["M2 17V5h12v12H8m6-9h4l4 5v4h-2M8 18a2 2 0 1 1-4 0 2 2 0 0 1 4 0m12 0a2 2 0 1 1-4 0 2 2 0 0 1 4 0",
 "M3 7l9-5 9 5v10l-9 5-9-5zM3 7l9 5 9-5m-9 5v10M8 4.5l9 5",
 "M2 21V9l6-4v6l6-4v4h3V3h4v18zM6 16h1m4 0h1m4 0h1"];
const labels = {
 aov:"Average order value",orders:"Monthly orders",current_orders:"Prior orders",margin:"Contribution margin",
 delivery_cost:"Carrier cost per order",existing_fee:"Prior fee",subsidy_fraction:"Business subsidy",
 contribution_limit:"Contribution",delivery_expenditure_limit:"Business delivery spend",orders_limit:"Capacity",
 policy_code:"Cartons",pack:"Units per carton",price:"Price per carton",demand:"Demand",stock:"Surplus",budget:"Spend",
 crew_hours:"Crew hours",relief_hours:"Relief hours",crew_rate:"Crew rate",relief_rate:"Relief rate",
 workload:"Workload",payroll_limit:"Payroll",coverage_limit:"Coverage"
};
const fmt = n => Number(n).toLocaleString("en-US",{maximumFractionDigits:2});
const input = (key,n) => {
 if(["margin","subsidy_fraction"].includes(key)) return fmt(n*100)+"%";
 if(["crew_rate","relief_rate"].includes(key)) return "INR "+fmt(n)+"/h";
 if(["price","delivery_cost","aov","existing_fee"].includes(key)) return "INR "+fmt(n);
 return fmt(n)+({workload:" h",crew_hours:" h",relief_hours:" h",demand:" units",orders:" orders"}[key]||"");
};
function el(tag,text,cls) {
 const e=document.createElement(tag);
 if(text!==undefined) e.textContent=text;
 if(cls) e.className=cls;
 return e;
}
function box(cls,...children){const d=el("div",undefined,cls);d.append(...children);return d}
function svg(tag,attrs){
 const e=document.createElementNS("http://www.w3.org/2000/svg",tag);
 for(const [k,v] of Object.entries(attrs)) e.setAttribute(k,v);
 return e;
}
function icon(path){
 const s=svg("svg",{viewBox:"0 0 24 24","aria-hidden":true});
 s.append(svg("path",{d:path,fill:"none",stroke:"currentColor","stroke-width":1.65,"stroke-linejoin":"round","stroke-linecap":"round"}));
 return s;
}
function link(page,text,cls){const a=el("a",text,cls);a.href="#"+page;return a}
function button(text,action){const b=el("button",text);b.onclick=action;return b}
function picker(title,options,value,fn){
 const l=el("label",title),s=el("select");
 for(const [k,v] of Object.entries(options))s.add(new Option(v,k));
 s.setAttribute("aria-label",title);s.value=value;s.onchange=()=>fn(s.value);l.append(s);return l;
}
const panel=(heading,...items)=>box("panel",el("h3",heading),...items);
const line=(label,val,cls)=>box("line",el("span",label),el("b",val,cls));
const note=t=>el("p",t,"note");
const strip=items=>box("strip",...items.map(([n,t])=>box("",el("strong",n),el("small",t))));
const failed=r=>r[2].some(v=>v<0);
function bar(pass,total){
 const s=svg("svg",{viewBox:"0 0 100 4",preserveAspectRatio:"none",class:"bar","aria-hidden":true});
 s.append(svg("rect",{width:100,height:4,fill:"#f08174"}),svg("rect",{width:100*pass/total,height:4,fill:"#68c7a3"}));
 return box("",s,box("legend",el("span",fmt(pass)+" pass","good"),el("span",fmt(total-pass)+" fail","bad")));
}
let domain="delivery";
function home(){
 const hero=box("hero",el("span","Decision intelligence · 01","eyebrow"));
 const title=el("h2","Every decision has");title.append(el("br"),el("em","a breaking point."));
 const art=el("img");art.src="chain.svg";art.alt="A copper domino tips toward five titanium tiles.";
 hero.append(title,el("p","Explore how small changes break a business plan. Inspect recorded failures, trace linked inputs and compare alternative decisions."),
 link("decision","Explore decisions     →","cta"),art);
 const grid=box("grid");
 Object.entries(SNAPSHOT).forEach(([key,d],i)=>{
  const a=link("decision",undefined,"card"),n=d.rows.length;
  a.onclick=()=>{domain=key};
  const count=el("strong",fmt(n)+" ");count.append(el("small","assignments"));
  a.append(box("cardtop",icon(icons[i]),el("b","↗")),el("h3",names[key]),count,bar(n-d.rows.filter(failed).length,n));
  grid.append(a);
 });
 main.append(hero,box("row",el("h2","Decision domains"),el("span","03  /  Hypothetical studies","tag")),grid,
 strip([["636","Release tests passed"],["8","Historical Gemini requests"],["18","Verified interactions"],["7","Local transitions"]]),
 note("Recorded synthetic observations only. Counts describe the sampled assignments. They do not estimate real-world probabilities."));
}
function metric(d,key,n){
 const unit=d.rules[key][3];
 return unit==="INR"?"INR "+fmt(n):fmt(n)+" "+unit;
}
function decision(d){
 const facts=panel("Original inputs"),rules=panel("Baseline requirements");
 for(const [k,n] of Object.entries(d.facts))facts.append(line(labels[k],input(k,n)));
 Object.entries(d.rules).forEach(([k,[,op,limit]],i)=>{
  rules.append(line(labels[k]+" "+op+" "+metric(d,k,limit),"PASS · "+metric(d,k,d.rows[0][1][i]),"good"));
 });
 rules.append(note(d.limitations),link("lab","Inspect failures →","cta"));
 main.append(el("h2",d.objective),box("grid two",facts,rules));
}
function details(d,r){
 const card=panel("Observed assignment");
 d.axes.forEach((k,i)=>card.append(line(labels[k],input(k,r[0][i]))));
 Object.keys(d.rules).forEach((k,i)=>{
  const margin=r[2][i];
  card.append(line(labels[k]+" · "+metric(d,k,r[1][i]),(margin<0?"FAIL ":"PASS ")+(margin>0?"+":"")+metric(d,k,margin),margin<0?"bad":"good"));
 });
 card.append(note("Signed margins follow each threshold. Negative values indicate a violation."));
 return card;
}
function cloud(d,rows,focus,choose){
 const axes=d.axes.slice(0,3), tilt=axes.length===3;
 const graph=svg("svg",{class:"plot",viewBox:"0 0 400 300",role:"img","aria-label":"Observed failures. Select any point using the assignment list."});
 const range=el("input");range.type="range";range.min=-180;range.max=180;range.value=32;range.setAttribute("aria-label","Rotate view");
 const scales=axes.map((k,i)=>{
  const vs=d.rows.map(r=>r[0][i]),lo=Math.min(...vs),hi=Math.max(...vs);
  return [lo,hi-lo];
 });
 function paint(){
  graph.replaceChildren();
  const theta=range.value*Math.PI/180, c=Math.cos(theta),s=Math.sin(theta);
  function project(x,y=0,z=0){
   return tilt?[200+104*(x*c-y*s),150+38*(x*s+y*c)-75*z]:[200+143*x,150-97*y];
  }
  function edge(a,b){
   const [x1,y1]=project(...a),[x2,y2]=project(...b);
   graph.append(svg("line",{x1,y1,x2,y2,stroke:"#465057","stroke-width":.8}));
  }
  const floor=tilt?-1:0;
  for(let i=-1;i<=1;i+=.5){
   edge([-1,i,floor],[1,i,floor]);edge([i,-1,floor],[i,1,floor]);
   if(tilt)edge([-1,-1,i],[-1,1,i]);
  }
  if(tilt)for(const a of [-1,1])edge([-1,a,-1],[-1,a,1]);
  axes.forEach((key,i)=>{
   const p=[-1,axes.length>1?-1:0,floor];p[i]=1;
   const [x,y]=project(...p);
   const t=svg("text",{x,y:Math.min(295,y+15),fill:"#ffb477","font-size":13,"text-anchor":"middle"});
   t.textContent="XYZ"[i];graph.append(t);
  });
  [...rows.filter(r=>r!==focus),focus].forEach(r=>{
   const [cx,cy]=project(...scales.map(([lo,w],i)=>2*(r[0][i]-lo)/w-1));
   const pt=svg("circle",{cx,cy,r:r===focus?6:3.3,fill:r===focus?"#ffb477":"#ff9386",opacity:r===focus?1:.78,stroke:r===focus?"white":"none"});
   const tip=svg("title",{});tip.textContent=axes.map((k,i)=>labels[k]+" "+input(k,r[0][i])).join(" · ");
   pt.append(tip);pt.onclick=()=>choose(rows.indexOf(r));graph.append(pt);
  });
 }
 range.oninput=paint;
 let start;
 graph.onpointerdown=e=>{if(tilt&&e.target.tagName!=="circle"){start=[e.clientX,+range.value];graph.setPointerCapture(e.pointerId)}};
 graph.onpointermove=e=>{if(start){range.value=start[1]+e.clientX-start[0];paint()}};
 graph.onlostpointercapture=()=>{start=null};
 paint();
 const view=panel(tilt?"3D failure observations":"Failure observations",graph);
 if(tilt)view.append(note("Drag the plot or use the slider to rotate."),range);
 view.append(note(axes.map((k,i)=>"XYZ"[i]+" · "+labels[k]+" "+input(k,scales[i][0])+" – "+input(k,scales[i][0]+scales[i][1])).join(" / ")),
 note("Red points failed. Amber marks the selection. Grid lines are guides only."));
 return view;
}
function lab(d){
 const controls=box("actions"),display=box("grid two"),count=el("h2");
 const keys=Object.keys(d.rules);
 const filter=picker("Failed requirement",{all:"All failures",...Object.fromEntries(keys.map(k=>[k,labels[k]]))},"all",update);
 function update(key){
  const rows=d.rows.filter(r=>key==="all"?failed(r):r[2][keys.indexOf(key)]<0);
  count.textContent=rows.length+" of "+d.rows.length+" assignments";
  controls.replaceChildren(filter);display.replaceChildren();
  if(!rows.length){display.append(note("No observed failures for this requirement within the evaluated sample."));return}
  const select=picker("Counterexample",rows.map(r=>"Observation "+(d.rows.indexOf(r)+1)),0,choose);
  function choose(i){
   select.lastChild.value=i;
   display.replaceChildren(cloud(d,rows,rows[i],choose),details(d,rows[i]));
  }
  controls.append(select);choose(0);
 }
 main.append(count,controls,display,note("A single observation can fail several requirements. Filters overlap."));update("all");
}
function compound(){
 const d=SNAPSHOT.delivery, controls=box("actions"),output=box("");
 const choices=["Baseline","Lower order value","Fewer orders","Both changes"];
 const observations=choices.map((_,i)=>d.rows.find(r=>r[0][0]===(i%2?989.96:1000)&&r[0][1]===60&&r[0][2]===(i>=2?13334:14000)));
 function show(i){
  [...controls.children].forEach((b,j)=>b.setAttribute("aria-pressed",i===j));
  const comparison=panel("Contribution · INR");
  observations.forEach((r,j)=>comparison.append(line(choices[j],fmt(r[1][0]),failed(r)?"bad":"good")));
  comparison.append(note("Minimum INR 2,500,000. The two isolated changes each pass all three requirements. Together they miss contribution by INR 8.34."),el("strong","18 verified interactions","value"));
  output.replaceChildren(box("grid two",comparison,details(d,observations[i])));
 }
 choices.forEach((t,i)=>controls.append(button(t,()=>show(i))));
 main.append(el("h2","Two small changes, one failure"),el("p","Free delivery · Carrier cost stays at INR 60 and contribution margin at 25%. Inspect the four recorded assignments."),controls,output,note("A joint numerical failure does not establish a causal relationship."));show(3);
}
function breaks(d){
 const output=box("");
 function show(i){
  const t=d.breaks[i],axis=d.axes.indexOf(t.variable),k=Object.keys(d.rules).indexOf(t.requirement);
  const cards=["passing","failing"].map((side,j)=>{
   const obs=d.rows.find(r=>r[0].every((n,a)=>n===(a===axis?+t[side]:d.rows[0][0][a])));
   return panel(j?"FAIL":"PASS",el("strong",input(t.variable,t[side]),"value "+(j?"bad":"good")),
     line(labels[t.requirement],metric(d,t.requirement,obs[1][k])),
     line("Signed margin",metric(d,t.requirement,obs[2][k])));
  });
  output.replaceChildren(el("p",labels[t.variable]+" → "+labels[t.requirement]),box("grid two",...cards),panel("Held at baseline",...d.axes.flatMap((key,a)=>a===axis?[]:[line(labels[key],input(key,d.rows[0][0][a]))]),note("All other inputs and policy settings are unchanged.")));
 }
 main.append(el("h2","Adjacent observations"),el("p","Seven verified transitions across three studies. Each pair is one allowed step apart on a baseline slice. Other conditions may move the boundary."),
 picker("Local interval",d.breaks.map(t=>labels[t.variable]+" → "+labels[t.requirement]),0,show),output);show(0);
}
function mutation(d){
 const output=box(""), total=d.rows.length,original=d.rows.filter(failed).length;
 const descriptions=d.policies.map(a=>Object.entries(a.changes).map(([k,n])=>labels[k]+" "+input(k,n)).join(" + "));
 function show(i){
  const a=d.policies[i],after=a.remaining+a.introduced;
  const changes=Object.entries(a.changes).map(([k,n])=>line(labels[k],input(k,d.facts[k])+" → "+input(k,n)));
  output.replaceChildren(box("grid two",panel("Original decision",...changes,bar(total-original,total)),
   panel("Selected alternative",el("strong",after+" failures","value"),bar(total-after,total))),
   strip([[a.repaired,"Repaired"],[a.remaining,"Still failing"],[a.introduced,"New failures"],[total,"Shared assignments"]]),
   note(d.limitations),note("Costs are unknown. No policy has been adopted."));
 }
 main.append(el("h2","Compare recorded policies"),el("p","Select one of "+d.policies.length+" precomputed alternatives. Each used the same assignments. Selection only changes the view."),
 picker("Alternative · changes from original",descriptions,0,show),output);show(0);
}
function evaluation(){
 main.append(el("h2","Where each strategy found failures"),el("p","Matched counts use the first available feasible observations from each method. OAT varies one input at a time. Both methods use the same baseline, constraints and mathematical rules."));
 for(const [k,d] of Object.entries(SNAPSHOT)){
  const m=d.matched;
  main.append(panel(names[k]+" · "+m.oat.evaluated+" observations each",
   line("One variable at a time",m.oat.counts.FAIL+" failures"),bar(m.oat.counts.PASS,m.oat.evaluated),
   line("DOMINO bounded search",m.search.counts.FAIL+" failures"),bar(m.search.counts.PASS,m.search.evaluated)));
 }
 main.append(el("p","The inventory sweep found six more failures at equal counts. Demand dominated that study. Mixed search found 61 more delivery failures. The workshop had only one environmental variable."),
 panel("Local benchmark · median milliseconds",note("Phase 8.1 replication · search / paired comparison. Three warm measurements on arm64, Python 3.12.16. Paired time includes its own search."),
 line("Free delivery","403.40 / 601.20"),line("Retail inventory","57.35 / 77.64"),line("Workshop staffing","6.81 / 33.81"),
 note("Two independent runs produced identical deterministic results. SHA-256 of the full numerical report"),
 el("code","90e4acd602fd38ba0e1bacb23bd362df3c74c118b3faf973469dcc2947f056de")),
 note("Sample failure counts are not probabilities. These baselines represent individual experiments. No general performance advantage is implied."));
}
function architecture(){
 main.append(el("h2","Inside the local laboratory"),el("p","This public viewer filters synthetic snapshots. The complete laboratory runs separately on a local machine."),
 ...[
 ["01   Define and review","The local studio binds input roles, units and requirements to a version. Optional generative discovery proposes models and causal graphs. Human reviews apply to exact content, separately for each model, scenario and link."],
 ["02   Compile and challenge","A restricted decimal interpreter checks approved requirements. Seeded, bounded search tests feasible changes, verifies interactions against isolated inputs and refines local boundaries."],
 ["03   Compare and record","Paired mutation tests policy changes against shared environments. Local SQLite stores history and review events. Adoption needs a separate decision."],
 ["04   Evidence limits","Historical Gemini discovery omitted demand from one inventory model. A later live scenario submission used deterministic inventory models and produced two hypotheses of limited adversarial depth. Structural validation cannot establish economic or causal correctness."],
 ["05   Public boundary","This static package has no workspace access, uploads, provider calls, approvals, tracking or execution engine. Local reviewers are unauthenticated and local storage is unencrypted. The full laboratory is unsuitable for public multi-user access."]
 ].map(([heading,text])=>panel(heading,el("p",text))));
}
function toggle(open){
 rail.classList.toggle("open",open);menu.setAttribute("aria-expanded",open);
}
menu.onclick=()=>toggle(!rail.classList.contains("open"));
document.addEventListener("keydown",e=>{if(e.key==="Escape"){toggle(false);menu.focus()}});
for(const [id,[name,,path]] of Object.entries(pages)){
 if(["command","lab","evaluation"].includes(id))nav.append(el("small",({command:"Overview",lab:"Experiments",evaluation:"Reference"})[id]));
 const a=link(id);a.append(icon(path),name);a.onclick=()=>toggle(false);nav.append(a);
}
function render(restore=false){
 const key=location.hash.slice(1);
 const id=Object.hasOwn(pages,key)?key:"command";
 const [title,view]=pages[id];
 for(const a of nav.querySelectorAll("a")){
  if(a.hash==="#"+id)a.setAttribute("aria-current","page");else a.removeAttribute("aria-current");
 }
 const top=box("row",el("h1",title));
 if(["lab","decision","mutation","breaks"].includes(id)){
  top.append(picker("Decision domain",names,domain,v=>{domain=v;render(true)}));
 }else top.append(el("span","DOMINO   /   V1.0","tag"));
 main.replaceChildren(top);
 view(SNAPSHOT[domain]);
 document.title=title+" · DOMINO";
 if(restore)top.querySelector("select").focus();else main.focus({preventScroll:true});
 window.scrollTo(0,0);
}
window.addEventListener("hashchange",()=>render());
render();
