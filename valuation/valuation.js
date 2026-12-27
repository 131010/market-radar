(function(){
"use strict";
const API="https://india-market-radar.hanshulrao789.workers.dev",E=window.MRValuationEngine;
const $=id=>document.getElementById(id),fmt=(v,d=2)=>v===null||v===undefined||!Number.isFinite(Number(v))?"—":Number(v).toLocaleString("en-IN",{minimumFractionDigits:d,maximumFractionDigits:d});
const money=v=>v===null||v===undefined?"—":"₹"+fmt(v),pct=v=>v===null||v===undefined?"—":(v*100).toFixed(1)+"%",esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const state={companies:[],filtered:[],selected:null,detail:null,financials:null,peerData:null,selectedPeerSymbols:[],analystConsensus:null,calc:null,assumptions:{growth:.08,terminalGrowth:.04,costOfEquity:.12,wacc:.11,projectionYears:5,peMultiple:20,pbMultiple:2,psMultiple:2,evEbitdaMultiple:10,taxRate:.25,roe:null,dividendGrowth:.06},filter:"all",tab:"overview",loading:false};
async function getJSON(url){const r=await fetch(url,{headers:{Accept:"application/json"}});if(!r.ok)throw new Error("Data service returned HTTP "+r.status);const j=await r.json();if(j.ok===false)throw new Error(j.error||"Data service error");return j;}
async function loadUniverse(force){if(state.companies.length&&!force){filterUniverse();return;}$("val-list").innerHTML='<div class="val-loading">Loading the complete active NSE universe…</div>';$("val-count").textContent="Loading";let all=[],offset=0,total=null;for(let i=0;i<20;i++){const r=await getJSON(API+"/companies?limit=1000&offset="+offset+"&all=true");all=all.concat(r.companies||[]);total=r.total??total;if(!r.companies||r.companies.length<1000||total!==null&&all.length>=total)break;offset+=r.companies.length;}state.companies=all.filter(c=>!/^ETF|^BEES/i.test(c.series||"")&&!/ETF|MUTUAL FUND/i.test(c.company_name||""));filterUniverse();}
function filterUniverse(){const q=($("val-search").value||"").trim().toLowerCase();state.filtered=state.companies.filter(c=>{const sme=/SME|SM/i.test(c.series||"")||/SME/i.test(c.industry||"");return (!q||[c.symbol,c.company_name,c.isin,c.industry].some(x=>String(x||"").toLowerCase().includes(q)))&&(state.filter==="all"||state.filter==="sme"&&sme||state.filter==="main"&&!sme);});$("val-count").textContent=state.filtered.length.toLocaleString("en-IN")+" / "+state.companies.length.toLocaleString("en-IN");renderList();}
function renderList(){const list=$("val-list");if(!state.filtered.length){list.innerHTML='<div class="val-loading">No matching NSE equities.</div>';return;}const visible=state.filtered.slice(0,250);list.innerHTML=visible.map(c=>'<button class="val-company '+(state.selected&&state.selected.symbol===c.symbol?"active":"")+'" data-symbol="'+esc(c.symbol)+'"><span><strong>'+esc(c.company_name||c.symbol)+'</strong><small>'+esc(c.symbol)+' · '+esc(c.series||"NSE")+'</small></span><em>'+esc(c.industry||"")+'</em></button>').join("")+(state.filtered.length>250?'<div class="val-loading">Showing first 250 matches. Refine your search to narrow the list.</div>':"");list.querySelectorAll("[data-symbol]").forEach(b=>b.addEventListener("click",()=>selectCompany(b.dataset.symbol)));}
async function selectCompany(symbol){const c=state.companies.find(x=>x.symbol===symbol);if(!c)return;state.selected=c;state.detail=null;state.financials=null;state.peerData=null;state.selectedPeerSymbols=[];renderList();$("val-workspace").innerHTML='<div class="val-panel val-empty"><div class="val-loading">Loading reported statements, NSE price history and same-industry peer data for '+esc(symbol)+'…</div></div>';try{const [p,peer,analyst]=await Promise.all([getJSON(API+"/valuation-company?symbol="+encodeURIComponent(symbol)),getJSON(API+"/valuation-peers?symbol="+encodeURIComponent(symbol)).catch(e=>({ok:false,reason:e.message,peers:[],statements:[],prices:[]})),getJSON(API+"/analyst-consensus?symbol="+encodeURIComponent(symbol)+"&v=4").catch(e=>({ok:false,error:e.message,status:"unavailable"}))]);if(!state.selected||state.selected.symbol!==symbol)return;state.detail=p;state.financials=E.buildFinancials(p);state.peerData=peer;state.analystConsensus=analyst&&analyst.ok?analyst:null;state.selectedPeerSymbols=(peer.peers||[]).map(x=>x.symbol);state.tab="overview";renderWorkspace();}catch(e){$("val-workspace").innerHTML='<div class="val-panel val-empty">Could not load '+esc(symbol)+': '+esc(e.message)+'<p><button class="btn ghost sm" id="val-retry">Retry</button></p></div>';const b=$("val-retry");if(b)b.onclick=()=>selectCompany(symbol);}}
function currentPrice(){const p=state.detail&&state.detail.price;return p&&Number(p.close)>0?Number(p.close):null;}
function priceAgeDays(){const p=state.detail&&state.detail.price;if(!p||!p.trading_date)return null;const t=Date.parse(p.trading_date+"T00:00:00Z"),now=Date.now();return Number.isFinite(t)&&t<=now+86400000?Math.max(0,Math.floor((now-t)/86400000)):null;}
function priceFresh(){const age=priceAgeDays();return age!==null&&age<=7;}
function valuationPrice(){return priceFresh()?currentPrice():null;}
function peerContext(){
 const rows=state.peerData?peerResults().filter(r=>state.selectedPeerSymbols.includes(r.company.symbol)&&r.fresh&&r.fin.unitsVerified):[];
 const med=state.peerData?peerMedians(peerResults()):{};
 return {count:rows.length,peers:rows.map(r=>r.company),statements:(state.peerData&&state.peerData.statements)||[],multiples:{pe:{value:med.pe,count:med.peCount||0},pb:{value:med.pb,count:med.pbCount||0},ps:{value:med.ps,count:med.psCount||0},evEbitda:{value:med.evEbitda,count:med.evEbitdaCount||0}}};
}
function calc(){const p=peerContext();state.calc=E.calculate(state.financials,valuationPrice(),Object.assign({},state.assumptions,{peerMultiples:p.multiples}));}
function renderWorkspace(){calc();const c=state.selected,d=state.detail,f=state.financials,p=d.price,price=currentPrice(),date=p&&p.trading_date||"No EOD price";$("val-stamp").textContent="Latest NSE EOD close: "+date+" · "+(f.basis||"basis unavailable");const cap=price&&f.unitsVerified&&f.shares?price*f.shares:null,pe=priceFresh()&&price&&f.epsValue>0?price/f.epsValue:null,pb=priceFresh()&&price&&f.bookValuePerShare>0?price/f.bookValuePerShare:null,ps=priceFresh()&&price&&f.revenuePerShare>0?price/f.revenuePerShare:null;const kpis=[["Last NSE close",money(price),date],["Market cap (last close)",cap?"₹"+fmt(cap/1e7)+" Cr":"—","Only with verified shares"],["P/E at last close",pe?fmt(pe)+"×":"—",priceFresh()?"Price ÷ reported EPS":"Price data is stale"],["P/B at last close",pb?fmt(pb)+"×":"—",priceFresh()?"Price ÷ book value/share":"Price data is stale"],["P/S at last close",ps?fmt(ps)+"×":"—",priceFresh()?"Price ÷ revenue/share":"Price data is stale"],["TTM EPS",f.epsValue===null?"—":money(f.epsValue),"Reported / derived periods"],["Book value / share",money(f.bookValuePerShare),"Reported equity ÷ shares"],["Net debt",f.netDebt===null?"—":"₹"+fmt(f.netDebt/1e7)+" Cr","Net debt reported or debt less cash"],["Latest volume",p&&p.volume?fmt(p.volume,0):"—","NSE EOD traded quantity"],["Valuation models",state.calc.eligibleCount+" / "+state.calc.models.length,"With sufficient inputs"]];$("val-workspace").innerHTML='<div class="val-panel"><div class="val-company-head"><div><div class="eyebrow">NSE EQUITY · VALUATION RESEARCH</div><h2>'+esc(c.company_name||c.symbol)+'</h2><div class="val-meta"><span>'+esc(c.symbol)+'</span><span>· '+esc(c.series||"NSE")+'</span><span>· '+esc(c.industry||"Industry not classified")+'</span><span>· '+esc(f.basis||"Financial basis unavailable")+'</span></div></div><div class="val-price"><b>'+money(price)+'</b><small>NSE closing price · '+esc(date)+'</small><button class="btn ghost sm" id="val-refresh-company" type="button">↻ Refresh company data</button></div></div><div class="val-kpis">'+kpis.map(x=>'<div class="val-kpi"><span>'+x[0]+'</span><b>'+x[1]+'</b><small>'+x[2]+'</small></div>').join("")+'</div></div><div class="val-panel"><div class="val-tabs">'+[["overview","Overview"],["valuation","Valuation models"],["peers","Peer comparison"],["financials","Financial analysis"],["quality","Data & methodology"]].map(x=>'<button class="val-tab '+(state.tab===x[0]?"on":"")+'" data-tab="'+x[0]+'">'+x[1]+'</button>').join("")+'</div><div id="val-tab-content" style="padding-top:16px"></div></div>';document.querySelectorAll("#page-valuation [data-tab]").forEach(b=>b.addEventListener("click",()=>{state.tab=b.dataset.tab;renderWorkspace();}));const refresh=$("val-refresh-company");if(refresh)refresh.addEventListener("click",()=>selectCompany(c.symbol));renderTab();}
function renderTab(){const el=$("val-tab-content");if(!el)return;if(state.tab==="overview")renderOverview(el);if(state.tab==="valuation")renderValuation(el);if(state.tab==="peers")renderPeers(el);if(state.tab==="financials")renderFinancials(el);if(state.tab==="quality")renderQuality(el);}
function modelCard(m){return '<div class="val-model"><div class="val-model-top"><h4>'+esc(m.name)+'</h4><span class="val-status '+(m.value!==null?"ok":"warn")+'">'+(m.value!==null?"Calculated":"Unavailable")+'</span></div><div class="val-model-value">'+money(m.value)+'</div><div class="val-up">'+(m.upside===null?"—":pct(m.upside)+" vs current price")+'</div><p>'+esc(m.detail)+'</p><details><summary>Formula and raw inputs</summary><code>'+esc(m.formula)+'<br>'+esc(JSON.stringify(m.inputs))+'</code></details></div>';}
function historicalTrendMarkup(){
 const rows=(state.detail.statements||[]).filter(r=>r.statement==="income"&&r.period_type==="annual"&&(r.basis||"provider_default")===state.financials.basis).sort((a,b)=>String(a.period_end).localeCompare(String(b.period_end))).slice(-6);
 const defs=[["Revenue",["revenue","total_revenue","operating_revenue"]],["EBITDA",["ebitda"]],["Net profit",["net_income","profit_after_tax","net_income_continuing_operations"]]];
 if(!rows.length)return '<div class="val-notice">No annual income history is available on the selected financial basis.</div>';
 const inr=rows[0].currency==="INR"&&(rows[0].unit==="INR"||/absolute INR from NSE XBRL/i.test(String(rows[0].unit||"")));return '<div class="val-trend-grid">'+defs.map(d=>{
  const points=rows.map(r=>{const m=E.metrics(r);let v=null;for(const k of d[1]){v=E.number(m[k]);if(v!==null)break;}return {period:r.period_end?String(r.period_end).slice(0,4):"—",value:v};});
  const max=Math.max(1,...points.map(p=>Math.abs(p.value||0)));
  return '<div class="val-trend"><div class="val-trend-head"><b>'+d[0]+'</b><small>'+esc(rows[0].unit||"reported unit")+'</small></div><div class="val-trend-bars">'+points.map(p=>'<div class="val-trend-col"><div class="val-trend-track"><div class="val-trend-bar '+(p.value!==null&&p.value<0?"negative":"")+'" style="height:'+Math.max(0,p.value===null?0:Math.abs(p.value)/max*100)+'%"></div></div><strong>'+esc(p.value===null?"—":(inr?"₹"+fmt(p.value/1e7,1)+" Cr":fmt(p.value,0)))+'</strong><small>'+esc(p.period)+'</small></div>').join("")+'</div></div>';
 }).join("")+'</div>';
}
async function loadBacktestSummary(){
 const target=$("val-backtest-summary");if(!target)return;
 try{
  const data=await getJSON(API+"/valuation-backtest");
  if(!target.isConnected)return;
  const horizons=[21,63,126],verdicts=data.performance||[];
  const rows=verdicts.map(v=>'<tr><td>'+esc(v.verdict)+'</td>'+horizons.map(days=>{const x=v[days+"d"]||{};return '<td>'+((x.averageReturn===null||x.averageReturn===undefined)?"—":pct(x.averageReturn))+'</td><td>'+((x.positiveRate===null||x.positiveRate===undefined)?"—":pct(x.positiveRate))+'</td><td>'+Number(x.observations||0)+'</td>';}).join("")+'</tr>').join("");
  target.innerHTML='<div class="val-section-head"><div><h3>Historical signal backtest</h3><p>'+Number(data.totalSignals??data.signalsSampled??0).toLocaleString("en-IN")+' logged signals · latest '+Number(data.signalsSampled??0).toLocaleString("en-IN")+' sampled · '+Number(data.maturedObservations||0).toLocaleString("en-IN")+' matured horizon observations</p></div></div><div class="val-table-wrap"><table><thead><tr><th rowspan="2">Signal verdict</th>'+horizons.map(d=>'<th colspan="3">'+d+' trading days</th>').join("")+'</tr><tr>'+horizons.map(()=>'<th>Average</th><th>Win rate</th><th>n</th>').join("")+'</tr></thead><tbody>'+rows+'</tbody></table></div><p class="val-footnote">'+esc(data.returnBasis||"Adjusted close returns")+'. This is a historical observation, not a predictive guarantee. The sample will grow as forward horizons mature; no return is shown when adjusted prices are unavailable.</p>';
 }catch(error){if(target.isConnected)target.innerHTML='<div class="val-section-head"><div><h3>Historical signal backtest</h3><p>Backtest summary unavailable: '+esc(error.message)+'</p></div></div>';}
}
function parseAnalystDetails(details){
 if(!Array.isArray(details)||!details.length)return [];
 const groups={};
 const labelMap={1:"Strong buy",2:"Buy",3:"Hold",4:"Sell",5:"Strong sell"};
 for(const item of details){
  const m=String(item&&item.label||"").match(/^Analyst view\s+(\d+)\s*·\s*(.+)$/i);
  if(!m)continue;
  const idx=m[1],k=m[2].trim().toLowerCase(),v=String(item.value??"").trim();
  if(!groups[idx])groups[idx]={};
  groups[idx][k]=v;
 }
 const out=[];
 for(const g of Object.values(groups)){
  const rating=Number(g.ratingvalue),analysts=Number(g.numberofanalystslatest);
  if(!Number.isFinite(rating)||!Number.isFinite(analysts))continue;
  const ago3=g.numberofanalysts3monthago!==undefined&&Number.isFinite(Number(g.numberofanalysts3monthago))?Number(g.numberofanalysts3monthago):null;
  const rawName=g.ratingname||labelMap[rating]||"Other";
  out.push({rating,label:labelMap[rating]||rawName,analysts,three_months_ago:ago3});
 }
 return out.sort((a,b)=>a.rating-b.rating);
}
function renderAnalystPanel(distribution){
 const a=state.analystConsensus,rec=a&&a.recommendation||{},target=a&&a.target,price=currentPrice();
 const rawRows=Array.isArray(rec.distribution)&&rec.distribution.length?rec.distribution:parseAnalystDetails(rec.details);
 const rows=rawRows.filter(x=>x&&Number.isFinite(Number(x.analysts)));
 const isPartialFallback=!(Array.isArray(rec.distribution)&&rec.distribution.length)&&rows.length>0;
 const status=a&&a.status==="target_and_recommendations"?"Targets + ratings":a&&a.status==="recommendations_only"?"Ratings only":"Unavailable";
 const statusCls=target?"ok":(a&&rows.length?"info":"warn");
 let targetMarkup='<div class="val-consensus-empty"><b>Target-price consensus unavailable</b><p>No target price is inferred from Market Radar models. Recommendation data, if available, is shown separately.</p></div>';
 if(target){
  const upside=target.mean!==null&&price?target.mean/price-1:null;
  const cur=target.currency==="INR"?"₹":"";
  const metrics=[
   ["Mean target",target.mean,"mean",upside===null?"":(upside>=0?"+":"")+pct(upside)+" vs close"],
   ["Median target",target.median,"median","Broker midpoint"],
   ["High target",target.high,"high","Street high"],
   ["Low target",target.low,"low","Street low"]
  ];
  targetMarkup='<div class="val-consensus-targets">'+metrics.map(x=>'<div class="val-consensus-metric is-'+x[2]+'"><small>'+x[0]+'</small><b>'+(x[1]===null?'—':cur+fmt(x[1]))+'</b>'+(x[3]?'<em>'+esc(x[3])+'</em>':'')+'</div>').join("")+'</div>'+(target.estimate_count===null&&upside===null?'':'<div class="val-consensus-meta">'+(target.estimate_count===null?"Estimate count unavailable":fmt(target.estimate_count,0)+" price-target estimates")+(target.source?" · "+esc(target.source)+", as of "+esc(target.as_of):"")+(upside===null?"":" · <span class=\""+(upside>=0?"val-positive":"val-negative")+"\">"+(upside>=0?"+":"")+pct(upside)+" vs latest NSE close</span>")+'</div>');
 }
 const total=rows.reduce((n,x)=>n+(Number(x.analysts)||0),0);
 const analystCount=rec.analyst_count!==null&&rec.analyst_count!==undefined?Number(rec.analyst_count):(total||null);
 const buys=rows.filter(x=>x.rating<=2).reduce((n,x)=>n+(Number(x.analysts)||0),0);
 const holds=rows.filter(x=>x.rating===3).reduce((n,x)=>n+(Number(x.analysts)||0),0);
 const sells=rows.filter(x=>x.rating>=4).reduce((n,x)=>n+(Number(x.analysts)||0),0);
 const maxRow=Math.max(1,...rows.map(x=>Number(x.analysts)||0));
 const tierCls=r=>r===1?"sbuy":r===2?"buy":r===3?"hold":r===4?"sell":"ssell";
 const donutSvg=(()=>{
  if(!total)return "";
  const R=38,C=2*Math.PI*R;
  const segs=[{k:"buy",label:"Buy + Strong buy",v:buys},{k:"hold",label:"Hold",v:holds},{k:"sell",label:"Sell + Strong sell",v:sells}].filter(s=>s.v>0);
  let offset=0;
  const circles=segs.map(s=>{const len=C*(s.v/total),el='<circle class="val-donut-seg is-'+s.k+'" cx="50" cy="50" r="'+R+'" stroke-dasharray="'+len.toFixed(2)+' '+(C-len).toFixed(2)+'" stroke-dashoffset="'+(-offset).toFixed(2)+'"></circle>';offset+=len;return el;}).join("");
  const legend=[{k:"buy",label:"Buy + Strong buy",v:buys},{k:"hold",label:"Hold",v:holds},{k:"sell",label:"Sell + Strong sell",v:sells}].map(s=>'<div class="val-donut-leg"><i class="is-'+s.k+'"></i><span class="lbl">'+s.label+'</span><b>'+Math.round(s.v/total*100)+'%</b><em>('+fmt(s.v,0)+')</em></div>').join("");
  return '<div class="val-consensus-donut-box"><div class="val-donut-title">Rating distribution</div><div class="val-donut-row"><div class="val-donut-wrap"><svg viewBox="0 0 100 100" class="val-donut" aria-label="Analyst rating distribution">'+circles+'</svg><div class="val-donut-center"><b>'+fmt(total,0)+'</b><small>analysts</small></div></div><div class="val-donut-legend">'+legend+'</div></div></div>';
 })();
 const headline=total?'<div class="val-consensus-headline"><span class="val-cons-pct">'+Math.round(buys/total*100)+'%</span><span class="val-cons-text">rate it <b>Buy</b> or <b>Strong buy</b> <em>('+fmt(buys,0)+' of '+fmt(total,0)+(isPartialFallback?' shown':'')+')</em></span></div>':'';
 // Meter: analyst-weighted average rating, 1 = Strong buy (right) to 5 = Strong sell (left).
 const score=total?rows.reduce((n,x)=>n+x.rating*x.analysts,0)/total:null;
 const meter=score===null?'':'<div class="val-consensus-meter"><div class="val-meter-track"><i style="left:'+((5-score)/4*100).toFixed(1)+'%"></i></div><div class="val-meter-scale"><span>Strong sell</span><span>Sell</span><span>Hold</span><span>Buy</span><span>Strong buy</span></div></div>';
 const deltaTag=x=>{
  if(x.three_months_ago===null||x.three_months_ago===undefined)return '<em class="val-delta flat">—</em>';
  const diff=(Number(x.analysts)||0)-(Number(x.three_months_ago)||0);
  if(diff===0)return '<em class="val-delta flat">= 3m</em>';
  const dir=(x.rating<=2&&diff>0)||(x.rating>=4&&diff<0)?"up":(x.rating===3?"flat":"down");
  return '<em class="val-delta '+dir+'">'+(diff>0?"+":"−")+fmt(Math.abs(diff),0)+' vs 3m</em>';
 };
 const bars=rows.length?'<div class="val-consensus-bars-box"><div class="val-donut-title">Breakdown · vs 3 months ago</div><div class="val-consensus-distribution">'+rows.map(x=>{
  const count=Number(x.analysts)||0,w=Math.max(count>0?4:0,Math.round(count/maxRow*100)),t=tierCls(x.rating);
  return '<div class="val-consensus-rating is-'+t+'"><span class="val-rate-lbl"><i></i>'+esc(x.label)+'</span><span class="val-rate-track"><u style="width:'+w+'%"></u></span><b>'+fmt(count,0)+'</b>'+deltaTag(x)+'</div>';
 }).join("")+'</div></div>':'';
 const cleanDetails=(rec.details||[]).filter(x=>!/colorcode/i.test(String(x&&x.label||"")));
 const fallbackNote=isPartialFallback?'<div class="val-consensus-foot" style="margin-top:8px">Showing '+rows.length+' cached rating tiers; full Sell / Strong sell breakdown updates on the next cache refresh.</div>':'';
 const ratings=rows.length?headline+meter+'<div class="val-consensus-split">'+donutSvg+bars+'</div>'+fallbackNote:cleanDetails.length?'<div class="val-consensus-details">'+cleanDetails.map(x=>'<div><small>'+esc(x.label)+'</small><b>'+esc(x.value)+'</b></div>').join("")+'</div>':'<div class="val-consensus-empty">No recommendation breakdown was returned.</div>';
 const retrieved=a&&a.retrieved_at?(() =>{const d=new Date(a.retrieved_at);return Number.isNaN(d.getTime())?esc(a.retrieved_at):esc(d.toLocaleString("en-IN",{day:"2-digit",month:"short",year:"numeric",hour:"2-digit",minute:"2-digit"}));})():"Not available";
 return '<section class="val-panel val-dash-consensus"><div class="val-section-head"><div><h3>Analyst consensus</h3><p>External broker estimates · cached for six hours</p></div><span class="val-status '+statusCls+'">'+status+'</span></div>'+
 (a?targetMarkup:'<div class="val-consensus-empty"><b>External analyst data unavailable</b><p>Provider data could not be retrieved for this company. Missing data is not treated as zero analyst coverage.</p></div>')+
 '<div class="val-consensus-recos"><div class="val-consensus-subhead"><b>Analyst recommendations</b>'+(analystCount?'<span>'+fmt(analystCount,0)+(isPartialFallback?' shown':' analysts')+'</span>':'')+'</div>'+ratings+'</div>'+
 '<div class="val-model-distribution"><h4>Internal model value range</h4>'+distribution+'</div>'+
 '<div class="val-consensus-foot">Source: IndianAPI'+(target&&target.source?' and '+esc(target.source):'')+' · Retrieved '+retrieved+(a&&a.note?' · '+esc(a.note):'')+'</div></section>';
}
function renderOverview(el){
 const calc=state.calc,fin=state.financials,price=valuationPrice(),all=calc.models.filter(m=>m.value!==null&&Number.isFinite(m.value)),sorted=all.slice().sort((a,b)=>a.value-b.value),median=medianNumber(sorted.map(m=>m.value));
 const upside=median!==null&&price?median/price-1:null,spread=sorted.length>1?(sorted[sorted.length-1].value-sorted[0].value):null;
 const agree=sorted.length>=2&&sorted[0].value>0&&sorted[sorted.length-1].value/sorted[0].value<=2;
 const cls=upside===null?"Unavailable":!agree?"Inconclusive":upside>.15?"Potentially undervalued":upside<-.15?"Potentially overvalued":"Near model value";
 const coverage=[fin.revenue.value,fin.netIncome.value,fin.epsValue,fin.equity,fin.fcfValue,fin.shares].filter(x=>x!==null&&Number.isFinite(x)).length;
 const confidenceData=E.confidence(state.detail,fin,calc,state.detail.priceHistory,peerContext());
 const confidence=confidenceData.score,confidenceLabel=confidenceData.label;
 const models=calc.models.filter(m=>!m.excluded);
 const calcBreakdownHtml=m=>{
  const b=m.breakdown;
  if(!b)return '<div class="val-calc-panel">'+m.steps.map(x=>'<small>'+esc(x)+'</small>').join("")+'</div>';
  const inputsHtml=b.inputs.length?'<div class="val-calc-block"><div class="val-calc-lbl">Inputs used</div><div class="val-calc-inputs">'+b.inputs.map(x=>'<div><span>'+esc(x.label)+'</span><b>'+esc(x.value)+'</b></div>').join("")+'</div></div>':'';
  const eqHtml=b.equations.length?'<div class="val-calc-block"><div class="val-calc-lbl">Step-by-step calculation</div><ol class="val-calc-eqs">'+b.equations.map((x,i)=>'<li><span class="num">'+(i+1)+'</span><div class="body"><em>'+esc(x.label)+'</em><code>'+esc(x.expr)+'</code></div><b class="res">'+esc(x.result)+'</b></li>').join("")+'</ol></div>':'';
  const schedHtml=b.schedule&&b.schedule.length?'<div class="val-calc-block"><div class="val-calc-lbl">Year-by-year discounted cash flows</div><div class="val-calc-sched"><table><thead><tr><th>Period</th><th>Cash flow</th><th>Growth</th><th>Discount factor</th><th>Present value</th></tr></thead><tbody>'+b.schedule.map(r=>'<tr class="'+(r.terminal?"is-term":"")+'"><td>'+esc(r.label)+'</td><td>'+esc(r.cash)+'</td><td>'+esc(r.growth)+'</td><td>'+esc(r.factor)+'</td><td>'+esc(r.pv)+'</td></tr>').join("")+'</tbody></table></div></div>':'';
  const vsHtml=b.vsPrice?'<span class="val-calc-vs '+(b.vsPrice.positive?"val-positive":"val-negative")+'">'+esc(b.vsPrice.pct)+' · '+esc(b.vsPrice.diff)+' '+esc(b.vsPrice.verdict)+'</span>':'';
  return '<div class="val-calc-panel"><div class="val-calc-formula"><span>Formula</span><code>'+esc(b.formula)+'</code></div>'+inputsHtml+eqHtml+schedHtml+'<div class="val-calc-result"><div><span>Calculated value</span><b>'+esc(b.result)+'</b></div>'+vsHtml+'</div></div>';
 };
 const methodRows=models.map((m,i)=>{
  const canShow=m.value!==null;
  const mainRow='<tr class="val-method-row"><td><b>'+esc(m.name)+'</b><small>'+esc(m.detail)+'</small>'+(canShow?'<details class="val-calc-drop" data-calc-idx="'+i+'"><summary><span class="lbl-open">Show calculation</span><span class="lbl-close">Hide calculation</span></summary></details>':'')+'</td><td>'+(canShow?money(m.value):'—')+'</td><td>'+(canShow?money(m.value):'—')+'</td><td class="'+(m.upside===null?'':m.upside>=0?'val-positive':'val-negative')+'">'+(m.upside===null?'—':pct(m.upside))+'</td></tr>';
  const detailRow=canShow?'<tr class="val-calc-row" data-calc-row="'+i+'" hidden><td colspan="4">'+calcBreakdownHtml(m)+'</td></tr>':'';
  return mainRow+detailRow;
 }).join('');
 const scenarioData=[
  {name:"Bear case",growth:Math.max(-.5,state.assumptions.growth-.03),costOfEquity:Math.min(.4,state.assumptions.costOfEquity+.02),wacc:Math.min(.4,state.assumptions.wacc+.02),peMultiple:state.assumptions.peMultiple*.8,pbMultiple:state.assumptions.pbMultiple*.8,evEbitdaMultiple:state.assumptions.evEbitdaMultiple*.8,psMultiple:state.assumptions.psMultiple*.8,multipleScale:.8,desc:"Lower growth · higher discount rates · multiple compression"},
  {name:"Base case",growth:state.assumptions.growth,costOfEquity:state.assumptions.costOfEquity,wacc:state.assumptions.wacc,peMultiple:state.assumptions.peMultiple,pbMultiple:state.assumptions.pbMultiple,evEbitdaMultiple:state.assumptions.evEbitdaMultiple,desc:"Current editable assumptions"},
  {name:"Bull case",growth:Math.min(.3,state.assumptions.growth+.03),costOfEquity:Math.max(.04,state.assumptions.costOfEquity-.01),wacc:Math.max(.04,state.assumptions.wacc-.01),peMultiple:state.assumptions.peMultiple*1.2,pbMultiple:state.assumptions.pbMultiple*1.2,evEbitdaMultiple:state.assumptions.evEbitdaMultiple*1.2,psMultiple:state.assumptions.psMultiple*1.2,multipleScale:1.2,desc:"Higher growth · lower discount rates · multiple expansion"}
 ].map(s=>{const x=E.calculate(fin,price,Object.assign({},state.assumptions,s,{peerMultiples:scenarioPeers(s.multipleScale)}));const v=x.models.filter(m=>m.value!==null).map(m=>m.value).sort((a,b)=>a-b);return {name:s.name,desc:s.desc,value:medianNumber(v),count:x.eligibleCount,total:x.models.filter(m=>!m.excluded).length};});
 const annual=(state.detail.statements||[]).filter(r=>r.statement==="income"&&r.period_type==="annual"&&(r.basis||"provider_default")===fin.basis).sort((a,b)=>String(a.period_end).localeCompare(String(b.period_end)));
 function growthFor(keys){if(annual.length<2)return null;const a=metricValue(annual[annual.length-2],keys),b=metricValue(annual[annual.length-1],keys);return a!==null&&b!==null&&a!==0?b/a-1:null;}
 const revGrowth=growthFor(["revenue","total_revenue","operating_revenue","revenue_from_operations"]),epsGrowth=growthFor(["eps","basic_eps","diluted_eps"]);
 const investedCapital=fin.equity!==null&&fin.debt!==null&&fin.cash!==null?fin.equity+fin.debt-fin.cash:null;const roic=fin.unitsVerified&&fin.ebit.value!==null&&investedCapital!==null&&investedCapital>0?fin.ebit.value*(1-state.assumptions.taxRate)/investedCapital:null;
 const debtEquity=fin.debt!==null&&fin.equity>0?fin.debt/fin.equity:null;
 const fcfMargin=fin.fcfValue!==null&&fin.revenue.value>0?fin.fcfValue/fin.revenue.value:null;
 const related=[["Revenue growth (YoY)",pct(revGrowth)],["EPS growth (YoY)",pct(epsGrowth)],["ROIC (proxy)",pct(roic)],["Debt / equity",debtEquity===null?"—":fmt(debtEquity,2)],["FCF margin",pct(fcfMargin)]];
 const min=sorted.length?sorted[0].value:null,max=sorted.length?sorted[sorted.length-1].value:null;
 const distribution=(()=>{
  if(!sorted.length)return '<div class="val-notice">No model outputs are currently supported by verified inputs.</div>';
  const span=(max-min)||1;
  const xFor=v=>Math.max(18,Math.min(382,28+(v-min)/span*344));
  const medX=xFor(median);
  const curX=priceFresh()&&price?Math.max(10,Math.min(390,28+(price-min)/span*344)):null;
  const dots=sorted.map(m=>{const x=xFor(m.value);return '<circle cx="'+x.toFixed(1)+'" cy="76" r="4" class="val-dist-dot"><title>'+esc(m.name)+': '+money(m.value)+'</title></circle>';}).join("");
  const priceMark=curX!==null?'<line x1="'+curX.toFixed(1)+'" y1="20" x2="'+curX.toFixed(1)+'" y2="78" class="val-dist-price"></line><circle cx="'+curX.toFixed(1)+'" cy="76" r="3.6" class="val-dist-price-dot"><title>Last NSE close: '+money(price)+'</title></circle>':'';
  const curveD='M 28 76 C '+(28+(medX-28)*0.55).toFixed(1)+' 76, '+(medX-(medX-28)*0.32).toFixed(1)+' 16, '+medX.toFixed(1)+' 16 C '+(medX+(372-medX)*0.32).toFixed(1)+' 16, '+(372-(372-medX)*0.55).toFixed(1)+' 76, 372 76';
  return '<div class="val-range"><div class="val-range-top"><span>Median: <b>'+money(median)+'</b></span>'+(priceFresh()&&price?'<span class="val-range-cmp">Close: <b>'+money(price)+'</b></span>':'')+'</div>'+
   '<svg viewBox="0 0 400 90" class="val-dist-svg" aria-label="Internal model value range">'+
   '<defs><linearGradient id="valDistFill" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" class="val-dist-stop-a"/><stop offset="100%" class="val-dist-stop-b"/></linearGradient></defs>'+
   '<line x1="16" y1="76" x2="384" y2="76" class="val-dist-base"></line>'+
   '<path d="'+curveD+' Z" fill="url(#valDistFill)"></path>'+
   '<path d="'+curveD+'" class="val-dist-curve"></path>'+
   '<line x1="'+medX.toFixed(1)+'" y1="12" x2="'+medX.toFixed(1)+'" y2="76" class="val-dist-med"></line>'+
   priceMark+dots+
   '</svg>'+
   '<div class="val-range-axis"><span><small>Low</small><b>'+money(min)+'</b></span><span class="mid"><small>Median</small><b>'+money(median)+'</b></span><span class="end"><small>High</small><b>'+money(max)+'</b></span></div>'+
   '<small class="val-range-note">Range across '+sorted.length+' available model outputs'+(priceFresh()&&price?' · dashed line marks latest NSE close':'')+'. This is not an analyst target-price distribution.</small></div>';
 })();
 const insights=[
  [upside===null?"INSUFFICIENT DATA":!agree?"INCONCLUSIVE: TOO FEW MODELS OR WIDE SPREAD":upside>.15?"BELOW MODEL VALUE":upside<-.15?"ABOVE MODEL VALUE":"NEAR MODEL VALUE",upside===null?"A fair-value comparison cannot be made until a recent market price and at least one valid model output are available.":"The median of available independent models is "+pct(upside)+" versus the latest eligible NSE close."],
  ["MODEL DISPERSION",spread===null?"Only one valuation model is currently available.":"The spread between the lowest and highest available model values is "+money(spread)+". Review model suitability before relying on the median."],
  ["DATA QUALITY",coverage+"/6 core financial inputs are populated; "+(fin.unitsVerified?"INR statement units verified.":"INR statement units are not verified.")+" "+(priceFresh()?"Price is within the seven-day freshness window.":"Price is missing or outside the seven-day freshness window.")]
 ];
 el.innerHTML=
 E.scorecardHtml(E.scorecard(state.detail,state.financials,state.calc,state.detail.priceHistory,peerContext()))+
 '<div class="val-dashboard-top"><div class="val-dashboard-kpi"><small>Current NSE price</small><b>'+money(currentPrice())+'</b><span>'+(state.detail.price&&state.detail.price.trading_date?esc(state.detail.price.trading_date):"No EOD price")+'</span></div><div class="val-dashboard-kpi accent"><small>Model median fair value</small><b>'+money(median)+'</b><span>'+all.length+' of '+models.length+' models available · unweighted</span></div><div class="val-dashboard-kpi"><small>Upside / downside</small><b class="'+(upside===null?'':upside>=0?'val-positive':'val-negative')+'">'+pct(upside)+'</b><span>'+(upside===null?'Not calculable':money(median-price)+' per share vs last close')+'</span></div><div class="val-dashboard-summary"><small>VALUATION SUMMARY</small><b>'+esc(cls)+'</b><div class="val-summary-track">'+(upside===null||!agree?'':'<i style="left:'+(upside>.15?17:upside<-.15?83:50)+'%"></i>')+'</div><span>Based on model median, not a recommendation</span></div><div class="val-dashboard-confidence"><small>DATA RELIABILITY</small><b>'+confidence+'/100</b><span>'+confidenceLabel+'</span></div></div>'+
 '<div class="val-dashboard-grid"><section class="val-panel val-dash-methods"><div class="val-section-head"><div><h3>Valuation methods</h3><p>Independent model outputs using reported financials and editable assumptions.</p></div><button class="btn ghost sm" id="val-open-models">Edit assumptions</button></div><div class="val-table-wrap"><table><thead><tr><th>Metric / method</th><th>Fair value</th><th>Implied price</th><th>Upside / downside</th></tr></thead><tbody>'+methodRows+'</tbody></table></div><p class="val-footnote"><b>Reverse DCF:</b> '+(state.calc&&state.calc.impliedGrowth!==null?'today’s price assumes free cash flow grows '+(state.calc.impliedGrowth*100).toFixed(1)+'% a year for '+state.calc.years+' years.':'not available for this company.')+'</p><p class="val-footnote">The same per-share model value is shown as fair value and implied price. Unavailable models remain blank; target multiples are assumptions unless peer comparison is explicitly selected.</p></section>'+
 renderAnalystPanel(distribution)+
 '<section class="val-panel val-dash-scenarios"><div class="val-section-head"><div><h3>Scenario analysis</h3><p>Illustrative bear / base / bull assumption shocks. Edit the inputs in Valuation models.</p></div></div><div class="val-scenario-cards">'+scenarioData.map((s,i)=>'<div class="val-scenario-card '+(i===0?'bear':i===2?'bull':'base')+'"><small>'+esc(s.name)+'</small><b>'+money(s.value)+'</b><span>'+(s.value!==null&&price?pct(s.value/price-1)+' vs current price':'Unavailable')+'</span><p>'+esc(s.desc)+'</p><em>'+s.count+'/'+s.total+' models available</em></div>').join('')+'</div></section>'+
 '<section class="val-panel val-dash-insights"><div class="val-section-head"><div><h3>Key insights</h3><p>Generated from the available company data and valuation outputs.</p></div></div><div class="val-insight-list">'+insights.map(x=>'<div class="val-insight"><b>'+esc(x[0])+'</b><p>'+esc(x[1])+'</p></div>').join('')+'</div></section></div>'+
 '<section class="val-panel val-dash-related"><div class="val-section-head"><div><h3>Related metrics</h3><p>Calculated only where the underlying periods and units are available.</p></div></div><div class="val-related-grid">'+related.map(x=>'<div class="val-related"><small>'+esc(x[0])+'</small><b>'+esc(x[1])+'</b></div>').join('')+'</div></section>'+
 '<div class="val-deep-links"><span>DEEP-DIVE WORKSPACES</span><button data-deep-tab="valuation">Valuation assumptions & DCF</button><button data-deep-tab="peers">Peer comparison</button><button data-deep-tab="financials">Financial statements & trends</button><button data-deep-tab="quality">Data quality & sources</button></div><section class="val-panel" id="val-backtest-summary" style="margin-top:14px"><div class="val-loading">Loading historical signal performance…</div></section>';
 el.querySelectorAll("details.val-calc-drop").forEach(det=>{
  det.addEventListener("toggle",()=>{
   const row=el.querySelector('[data-calc-row="'+det.getAttribute("data-calc-idx")+'"]');
   if(row)row.hidden=!det.open;
   const tr=det.closest("tr");
   if(tr)tr.classList.toggle("is-calc-open",det.open);
  });
 });
 const open=$( "val-open-models");if(open)open.onclick=()=>{state.tab="valuation";renderWorkspace();};
 el.querySelectorAll("[data-deep-tab]").forEach(b=>b.addEventListener("click",()=>{state.tab=b.dataset.deepTab;renderWorkspace();}));
 loadBacktestSummary();
}
function scenarioMarkup(fin,price){
 const a=state.assumptions,baseCoE=a.costOfEquity,baseWacc=a.wacc;
 const scenarios=[
  {name:"Bear",growth:Math.max(-.5,a.growth-.03),costOfEquity:Math.min(.4,baseCoE+.02),wacc:Math.min(.4,baseWacc+.02),peMultiple:a.peMultiple*.8,pbMultiple:a.pbMultiple*.8,evEbitdaMultiple:a.evEbitdaMultiple*.8,psMultiple:a.psMultiple*.8,multipleScale:.8},
  {name:"Base",growth:a.growth,costOfEquity:baseCoE,wacc:baseWacc,peMultiple:a.peMultiple,pbMultiple:a.pbMultiple,evEbitdaMultiple:a.evEbitdaMultiple},
  {name:"Bull",growth:Math.min(.3,a.growth+.03),costOfEquity:Math.max(.04,baseCoE-.01),wacc:Math.max(.04,baseWacc-.01),peMultiple:a.peMultiple*1.2,pbMultiple:a.pbMultiple*1.2,evEbitdaMultiple:a.evEbitdaMultiple*1.2,psMultiple:a.psMultiple*1.2,multipleScale:1.2}
 ];
 const applicable=new Set(E.calculate(fin,price,Object.assign({},a,{peerMultiples:scenarioPeers()})).models.filter(m=>!m.excluded).map(m=>m.id));
 const cols=[["fcfe","FCFE DCF"],["pe","P/E"],["pb","P/B"],["residual-income","Residual income"]].filter(c=>applicable.has(c[0]));
 return '<div class="val-table-wrap"><table><thead><tr><th>Scenario</th><th>Model median*</th>'+cols.map(c=>'<th>'+c[1]+'</th>').join("")+'<th>Models available</th></tr></thead><tbody>'+scenarios.map(sc=>{
  const discount=Math.min(sc.costOfEquity-.01,sc.wacc-.01);
  const terminal=Math.max(-.05,Math.min(a.terminalGrowth+(sc.name==="Bear"?-.01:sc.name==="Bull"?.01:0),discount));
  const result=E.calculate(fin,price,Object.assign({},a,sc,{terminalGrowth:terminal,peerMultiples:scenarioPeers(sc.multipleScale)}));
  const get=id=>{const m=result.models.find(x=>x.id===id);return m?m.value:null;};
  const vals=result.models.filter(m=>m.value!==null).map(m=>m.value).sort((x,y)=>x-y);
  const median=medianNumber(vals);
  return '<tr><td>'+sc.name+'</td><td>'+money(median)+'</td>'+cols.map(c=>'<td>'+money(get(c[0]))+'</td>').join("")+'<td>'+result.eligibleCount+'/'+applicable.size+'</td></tr>';
 }).join("")+'</tbody></table></div><p style="font-size:10px;color:var(--v-muted);margin-top:7px">*Unweighted median of eligible model outputs, shown only as a scenario reference. Bear/base/bull changes are illustrative assumption shocks, not forecasts.</p>';
}
function metricValue(row,keys){const m=E.metrics(row);for(const k of keys){const v=E.number(m[k]);if(v!==null)return v;}return null;}
function scenarioPeers(scale=1){return Object.fromEntries(Object.entries(peerContext().multiples||{}).map(([k,p])=>[k,p&&Number.isFinite(p.value)?Object.assign({},p,{value:p.value*scale}):p]));}
function medianNumber(values){const a=values.filter(Number.isFinite).sort((x,y)=>x-y);if(!a.length)return null;const m=Math.floor(a.length/2);return a.length%2?a[m]:(a[m-1]+a[m])/2;}
function priceFreshFor(p){if(!p||!p.trading_date)return false;const t=Date.parse(p.trading_date+"T00:00:00Z"),now=Date.now();return Number.isFinite(t)&&t<=now+86400000&&now-t<=7*86400000;}
function peerResults(){
 const data=state.peerData||{},companies=data.peers||[],statements=data.statements||[],prices=data.prices||[],priceMap={};
 prices.forEach(p=>{if(!priceMap[p.symbol]||String(p.trading_date)>String(priceMap[p.symbol].trading_date))priceMap[p.symbol]=p;});
 return companies.map(company=>{
  const fin=E.buildFinancials({company,statements:statements.filter(r=>r.symbol===company.symbol)});
  const p=priceMap[company.symbol]||null,fresh=priceFreshFor(p),price=fresh?Number(p.close):null;
  const pe=fin.unitsVerified&&price&&fin.epsValue>0?price/fin.epsValue:null;
  const pb=fin.unitsVerified&&price&&fin.bookValuePerShare>0?price/fin.bookValuePerShare:null;
  const ps=!fin.financialInstitution&&fin.unitsVerified&&price&&fin.revenuePerShare>0?price/fin.revenuePerShare:null;
  const evEbitda=!fin.financialInstitution&&fin.unitsVerified&&price&&fin.shares>0&&fin.netDebt!==null&&fin.ebitda.value>0?(price*fin.shares+fin.netDebt)/fin.ebitda.value:null;
  return {company,fin,priceRow:p,price,pe,pb,ps,evEbitda,fresh};
 });
}
function peerMedians(rows){
 const selected=rows.filter(r=>state.selectedPeerSymbols.includes(r.company.symbol));
 const fields=["pe","pb","ps","evEbitda"],out={rows:selected,count:selected.length};
 fields.forEach(k=>{const vals=selected.map(r=>r[k]).filter(Number.isFinite);out[k]=medianNumber(vals);out[k+"Count"]=vals.length;});
 return out;
}
function peerRelativeValues(medians){
 const f=state.financials,price=valuationPrice(),out=[];
 out.push({label:"P/E peer median",multiple:medians.pe,count:medians.peCount,value:f.unitsVerified&&f.epsValue>0&&medians.pe!==null?f.epsValue*medians.pe:null});
 out.push({label:"P/B peer median",multiple:medians.pb,count:medians.pbCount,value:f.unitsVerified&&f.bookValuePerShare>0&&medians.pb!==null?f.bookValuePerShare*medians.pb:null});
 out.push({label:"P/S peer median",multiple:medians.ps,count:medians.psCount,value:!f.financialInstitution&&f.unitsVerified&&f.revenuePerShare>0&&medians.ps!==null?f.revenuePerShare*medians.ps:null});
 out.push({label:"EV/EBITDA peer median",multiple:medians.evEbitda,count:medians.evEbitdaCount,value:!f.financialInstitution&&f.unitsVerified&&f.ebitda.value>0&&f.shares>0&&f.netDebt!==null&&medians.evEbitda!==null?(f.ebitda.value*medians.evEbitda-f.netDebt)/f.shares:null});
 return out.map(x=>Object.assign(x,{upside:x.value!==null&&price?x.value/price-1:null}));
}
function renderPeers(el){
 const data=state.peerData||{};
 if(data.ok===false){el.innerHTML='<div class="val-panel val-empty">Peer data could not be loaded: '+esc(data.reason||data.error||"Source unavailable")+'. The standalone valuation models remain available.</div>';return;}
 if(!data.peers||!data.peers.length){el.innerHTML='<div class="val-panel val-empty"><h3>Peer comparison unavailable</h3><p>'+esc(data.reason||"No same-industry NSE peers were returned.")+'</p><p>Peer multiples are not guessed or borrowed from unrelated companies.</p></div>';return;}
 const rows=peerResults(),med=peerMedians(rows),relative=peerRelativeValues(med),fmtMult=v=>v===null?"—":fmt(v,1)+"×";
 const cards=relative.map(x=>'<div class="val-kpi"><small>'+x.label+'</small><b>'+money(x.value)+'</b><small>'+fmtMult(x.multiple)+' · '+x.count+' peers'+(x.upside===null?"":" · "+pct(x.upside)+" vs last close")+'</small></div>').join("");
 const table=rows.map(r=>'<tr><td><input type="checkbox" data-peer-symbol="'+esc(r.company.symbol)+'" '+(state.selectedPeerSymbols.includes(r.company.symbol)?"checked":"")+'></td><td><button class="val-link" data-peer-open="'+esc(r.company.symbol)+'">'+esc(r.company.company_name||r.company.symbol)+'</button><small>'+esc(r.company.symbol)+' · '+esc(r.fin.basis||"basis unavailable")+'</small></td><td>'+money(r.price)+'</td><td>'+fmtMult(r.pe)+'</td><td>'+fmtMult(r.pb)+'</td><td>'+fmtMult(r.ps)+'</td><td>'+fmtMult(r.evEbitda)+'</td><td>'+esc(r.priceRow&&r.priceRow.trading_date||"—")+(r.fresh?"":" · stale")+'</td></tr>').join("");
 el.innerHTML='<div class="val-section-head"><div><h3>Same-industry NSE comparables</h3><p>'+esc(data.company&&data.company.industry||state.selected.industry||"Industry unavailable")+' · Select which companies contribute to the peer medians.</p></div><div class="val-pill">'+med.rows.length+' selected / '+rows.length+' peers</div></div><div class="val-kpi-grid">'+cards+'</div><div class="val-notice">Peer medians use fresh NSE EOD closes (maximum seven calendar days old) and verified INR financial statements. P/S and EV/EBITDA are excluded for financial institutions. Target implied values use the target company’s own financials and the selected peer median.</div><div class="val-section-head" style="margin-top:20px"><div><h3>Peer universe and observed multiples</h3><p>Missing or stale peer inputs are shown as unavailable, not estimated.</p></div></div><div class="val-table-wrap"><table><thead><tr><th>Use</th><th>Company</th><th>Last close</th><th>P/E</th><th>P/B</th><th>P/S</th><th>EV/EBITDA</th><th>Price date</th></tr></thead><tbody>'+table+'</tbody></table></div>';
 el.querySelectorAll("[data-peer-symbol]").forEach(x=>x.addEventListener("change",()=>{const symbol=x.getAttribute("data-peer-symbol");state.selectedPeerSymbols=x.checked?[...state.selectedPeerSymbols,symbol]:state.selectedPeerSymbols.filter(s=>s!==symbol);renderPeers(el);}));
 el.querySelectorAll("[data-peer-open]").forEach(x=>x.addEventListener("click",()=>selectCompany(x.getAttribute("data-peer-open"))));
}
function actualForecastMarkup(fin){
 const a=state.assumptions,g=a.terminalGrowth,r=a.costOfEquity,n=Math.max(1,Math.min(10,Number(a.projectionYears)||5));
 if(fin.financialInstitution)return '<div class="val-notice">The industrial-company FCFE forecast is not applied to banks and financial institutions. Use the residual-income and P/B analysis instead.</div>';
 if(!fin.cashFlowUnitsVerified||!Number.isFinite(fin.fcfValue)||fin.fcfValue<=0||r<=g)return '<div class="val-notice">Actuals-versus-forecasts schedule unavailable: requires verified INR cash-flow units, positive FCF and cost of equity above terminal growth.</div>';
 const period=(fin.fcf.periods&&fin.fcf.periods[0])||(fin.cfo.periods&&fin.cfo.periods[0])||"Latest reported period";
 const method=fin.fcf.value!==null?fin.fcf.method:"CFO minus absolute CapEx proxy";
 let cash=fin.fcfValue,pvForecast=0,rows='<tr><td>'+esc(period)+'</td><td><span class="val-pill">Actual</span></td><td>₹'+fmt(cash/1e7,2)+' Cr</td><td>—</td><td>1.000</td><td>Not discounted</td></tr>';
 for(let year=1;year<=n;year++){cash*=1+a.growth;const factor=1/Math.pow(1+r,year),pv=cash*factor;pvForecast+=pv;rows+='<tr><td>Year '+year+'</td><td><span class="val-pill">Forecast</span></td><td>₹'+fmt(cash/1e7,2)+' Cr</td><td>'+pct(a.growth)+'</td><td>'+fmt(factor,4)+'</td><td>₹'+fmt(pv/1e7,2)+' Cr</td></tr>';}
 const terminal=cash*(1+g)/(r-g),terminalPv=terminal/Math.pow(1+r,n),total=pvForecast+terminalPv,perShare=fin.shares>0?total/fin.shares:null;
 rows+='<tr><td>Terminal value (end of year '+n+')</td><td><span class="val-pill">Terminal</span></td><td>₹'+fmt(terminal/1e7,2)+' Cr</td><td>'+pct(g)+'</td><td>'+fmt(1/Math.pow(1+r,n),4)+'</td><td>₹'+fmt(terminalPv/1e7,2)+' Cr</td></tr>';
 return '<div class="val-notice">Starting actual: '+esc(method)+' · '+esc(fin.basis||"basis unavailable")+' · Discounted at cost of equity.</div><div class="val-table-wrap"><table><thead><tr><th>Period</th><th>Type</th><th>FCF</th><th>Growth</th><th>Discount factor</th><th>Present value</th></tr></thead><tbody>'+rows+'</tbody></table></div><div class="val-kpi-grid" style="margin-top:12px"><div class="val-kpi"><small>PV of forecast cash flows</small><b>₹'+fmt(pvForecast/1e7,2)+' Cr</b></div><div class="val-kpi"><small>PV of terminal value</small><b>₹'+fmt(terminalPv/1e7,2)+' Cr</b></div><div class="val-kpi"><small>Equity value / share (FCFE proxy)</small><b>'+money(perShare)+'</b></div></div><p class="val-muted">The actual base is displayed for traceability and is not added to present value. Forecasts and terminal value follow the same formula used in the FCFE-style DCF model.</p>';
}
function historicalMultiplesMarkup(){
 const statements=state.detail.statements||[],basis=state.financials.basis,prices=state.detail.priceHistory||[];
 const adjusted=prices.filter(p=>Number(p.adjusted_close)>0);
 if(!adjusted.length)return '<div class="val-panel" style="margin-top:18px"><h3>Historical P/E and P/B</h3><p>Chart is not populated because the available NSE Bhavcopy history has no adjusted_close values. Using unadjusted closes would distort historical multiples around splits and bonus issues, so no synthetic history is shown.</p></div>';
 const income=statements.filter(r=>r.statement==="income"&&r.period_type==="annual"&&(r.basis||"provider_default")===basis).sort((a,b)=>String(a.period_end).localeCompare(String(b.period_end))).slice(-10);
 const balance=statements.filter(r=>r.statement==="balance_sheet"&&(r.basis||"provider_default")===basis);
 const points=income.map(row=>{
  const date=String(row.period_end||"");
  const b=balance.filter(x=>String(x.period_end||"")<=date).sort((x,y)=>String(y.period_end).localeCompare(String(x.period_end)))[0];
  const p=adjusted.filter(x=>String(x.trading_date||"")<=date).sort((x,y)=>String(y.trading_date).localeCompare(String(x.trading_date)))[0];
  const eps=metricValue(row,["diluted_eps","basic_eps","Diluted EPS","Basic EPS"]);
  const equity=b?metricValue(b,["total_equity","total_equity_gross_minority","Total Equity"]):null;
  const shares=b?metricValue(b,["ordinary_shares_number","shares_issued","Ordinary Shares Number"]):null;
  const bvps=equity!==null&&shares>0?equity/shares:null,adj=p?Number(p.adjusted_close):null;
  return {period:date.slice(0,4),price:adj,priceDate:p&&p.trading_date,eps,bvps,pe:adj>0&&eps>0?adj/eps:null,pb:adj>0&&bvps>0?adj/bvps:null};
 }).filter(x=>x.price!==null||x.eps!==null||x.bvps!==null);
 if(!points.some(x=>x.pe!==null||x.pb!==null))return '<div class="val-panel" style="margin-top:18px"><h3>Historical P/E and P/B</h3><p>Adjusted closes exist, but there is not enough matched annual EPS, equity and share-count history to calculate historical multiples.</p></div>';
 const bars=(label,key)=>{const vals=points.map(x=>x[key]).filter(Number.isFinite),max=Math.max(1,...vals);return '<div class="val-trend"><div class="val-trend-head"><b>'+label+'</b><small>Adjusted-price multiples</small></div><div class="val-trend-bars">'+points.map(x=>'<div class="val-trend-col"><div class="val-trend-track"><div class="val-trend-bar" style="height:'+Math.max(0,x[key]===null?0:x[key]/max*100)+'%"></div></div><strong>'+esc(x[key]===null?"—":fmt(x[key],1)+"×")+'</strong><small>'+esc(x.period)+'</small></div>').join("")+'</div></div>';};
 const summary=(label,key)=>{const vals=points.map(x=>x[key]).filter(v=>Number.isFinite(v)&&v>0).sort((a,b)=>a-b),med=vals.length?(vals.length%2?vals[(vals.length-1)/2]:(vals[vals.length/2-1]+vals[vals.length/2])/2):null;return '<tr><td>'+label+'</td><td>'+vals.length+'</td><td>'+(vals.length?fmt(vals[0],1)+'×':'—')+'</td><td>'+(med===null?'—':fmt(med,1)+'×')+'</td><td>'+(vals.length?fmt(vals[vals.length-1],1)+'×':'—')+'</td></tr>';};
 return '<div style="margin-top:20px"><div class="val-section-head"><div><h3>Historical P/E and P/B</h3><p>Up to ten annual fiscal-year points using adjusted close on or before period end and same-basis reported financials.</p></div></div><div class="val-trend-grid">'+bars("P/E","pe")+bars("P/B","pb")+'</div><div class="val-table-wrap"><table><thead><tr><th>Fiscal year</th><th>Adjusted close date</th><th>Adjusted close</th><th>EPS</th><th>Book value / share</th><th>P/E</th><th>P/B</th></tr></thead><tbody>'+points.map(x=>'<tr><td>'+esc(x.period)+'</td><td>'+esc(x.priceDate||"—")+'</td><td>'+money(x.price)+'</td><td>'+money(x.eps)+'</td><td>'+money(x.bvps)+'</td><td>'+(x.pe===null?"—":fmt(x.pe,1)+"×")+'</td><td>'+(x.pb===null?"—":fmt(x.pb,1)+"×")+'</td></tr>').join("")+'</tbody></table></div><div class="val-table-wrap" style="margin-top:12px"><table><thead><tr><th>Multiple</th><th>Observations</th><th>Historical low</th><th>Historical median</th><th>Historical high</th></tr></thead><tbody>'+summary("P/E","pe")+summary("P/B","pb")+'</tbody></table></div><p class="val-footnote">Historical multiples are descriptive fiscal-year observations, not a point-in-time trading backtest. Statement publication dates and split-adjusted historical share counts are not consistently available in this dataset.</p></div>';
}
function renderValuation(el){const f=state.financials,c=state.calc,inputs=[["growth","FCF growth (DCF)",-.5,.3,.01],["terminalGrowth","Terminal growth",-.05,.08,.005],["costOfEquity","Cost of equity",.04,.3,.005],["wacc","WACC (EPV)",.04,.3,.005],["projectionYears","Projection years",3,10,1],["taxRate","Tax rate",0,.5,.01],["peMultiple","Target P/E",1,80,.5],["pbMultiple","Target P/B",.1,12,.1],["psMultiple","Target P/S",.1,20,.1],["evEbitdaMultiple","Target EV / EBITDA",1,40,.5],["roe","Steady-state ROE (default 15%)",-.5,.5,.01],["dividendGrowth","Dividend growth",-.2,.2,.01]];
el.innerHTML='<div class="val-section-head"><div><h3>Valuation laboratory</h3><p>Edit assumptions. Models recalculate locally; assumptions are never written back to source financials.</p></div><div class="val-actions"><button id="val-reset">Reset assumptions</button><button id="val-export">Export workings CSV</button></div></div><div class="val-assumptions">'+inputs.map(x=>'<div class="val-assumption"><label for="va-'+x[0]+'">'+x[1]+'</label><input id="va-'+x[0]+'" type="number" min="'+x[2]+'" max="'+x[3]+'" step="'+x[4]+'" value="'+(state.assumptions[x[0]]??(x[0]==="roe"?(f.roe??""):""))+'"><small>'+(["growth","terminalGrowth","costOfEquity","taxRate","roe","dividendGrowth"].includes(x[0])?"Decimal rate; e.g. 0.12 = 12%":"Editable user assumption")+'</small></div>').join("")+'</div><div class="val-notice" style="margin:12px 0">Terminal growth must remain below cost of equity. The displayed defaults are illustrative starting assumptions (including growth, discount rates and 15% ROE), not reported company facts; replace them with your own estimates. Target multiples automatically use the selected same-industry peer median when at least three fresh, valid peer observations exist; otherwise editable assumptions remain in force. For banks and insurers, prioritise residual income and P/B over industrial-company DCF / EV metrics.</div><div class="val-section-head" style="margin-top:20px"><div><h3>Model outputs and calculation steps</h3><p>Unavailable outputs identify missing inputs rather than displaying fabricated values.</p></div></div><div class="val-grid" id="val-model-grid">'+c.models.map(modelCard).join("")+'</div><div class="val-section-head" style="margin-top:22px"><div><h3>DCF sensitivity analysis</h3><p>Indicative value per share across growth and cost-of-equity combinations.</p></div></div><div class="val-table-wrap" id="val-sensitivity">'+sensitivityTable(f,valuationPrice())+'</div><div class="val-section-head" style="margin-top:22px"><div><h3>Bear / base / bull scenarios</h3><p>Stress the editable assumptions and compare independent model outputs.</p></div></div><div id="val-scenarios">'+scenarioMarkup(f,valuationPrice())+'</div><div class="val-section-head" style="margin-top:22px"><div><h3>Actuals versus forecasts</h3><p>Inspect the cash-flow base, annual forecast, discount factors and terminal value behind the DCF.</p></div></div><div id="val-actual-forecast">'+actualForecastMarkup(f)+'</div>';inputs.forEach(x=>{const input=$("va-"+x[0]);input.addEventListener("change",()=>{const parsed=input.value.trim()===""?NaN:Number(input.value);if(!Number.isFinite(parsed)){input.value=state.assumptions[x[0]];return;}const v=Math.min(x[3],Math.max(x[2],parsed));state.assumptions[x[0]]=v;input.value=v;const clampBelow=(key,limit)=>{if(state.assumptions[key]>=limit){state.assumptions[key]=Math.max(-.05,limit-.01);const field=$("va-"+key);if(field)field.value=state.assumptions[key];}};if(x[0]==="costOfEquity"){clampBelow("terminalGrowth",v);clampBelow("dividendGrowth",v);}else if(x[0]==="terminalGrowth"&&v>=state.assumptions.costOfEquity){state.assumptions.terminalGrowth=Math.max(-.05,state.assumptions.costOfEquity-.01);input.value=state.assumptions.terminalGrowth;}else if(x[0]==="dividendGrowth"&&v>=state.assumptions.costOfEquity){state.assumptions.dividendGrowth=Math.max(-.2,state.assumptions.costOfEquity-.01);input.value=state.assumptions.dividendGrowth;}calc();$("val-model-grid").innerHTML=state.calc.models.map(modelCard).join("");$("val-sensitivity").innerHTML=sensitivityTable(f,valuationPrice());$("val-scenarios").innerHTML=scenarioMarkup(f,valuationPrice());$("val-actual-forecast").innerHTML=actualForecastMarkup(f);});});$("val-reset").onclick=()=>{state.assumptions={growth:.08,terminalGrowth:.04,costOfEquity:.12,wacc:.11,projectionYears:5,peMultiple:20,pbMultiple:2,psMultiple:2,evEbitdaMultiple:10,taxRate:.25,roe:null,dividendGrowth:.06};renderWorkspace();};$("val-export").onclick=exportWorkings;}
function sensitivityTable(f,price){const growths=[Math.max(-.5,state.assumptions.growth-.03),state.assumptions.growth,Math.min(.3,state.assumptions.growth+.03)],rates=[Math.max(.04,state.assumptions.costOfEquity-.02),state.assumptions.costOfEquity,Math.min(.3,state.assumptions.costOfEquity+.02)];let rows="";for(const g of growths){rows+='<tr><td>'+pct(g)+'</td>';for(const r of rates){const m=E.calculate(f,price,Object.assign({},state.assumptions,{growth:g,costOfEquity:r})).models.find(x=>x.id==="fcfe");rows+='<td>'+money(m&&m.value)+'</td>';}rows+="</tr>";}return '<table><thead><tr><th>FCF growth ↓ / Cost of equity →</th>'+rates.map(pct).map(x=>'<th>'+x+'</th>').join("")+'</tr></thead><tbody>'+rows+'</tbody></table>';}
function renderFinancials(el){
 const rows=state.detail.statements||[],basis=state.financials.basis;
 const defs={
  income:[["Revenue",["revenue","total_revenue","operating_revenue","revenue_from_operations","Total Revenue","Revenue from Operations"],"amount"],["EBITDA",["ebitda","EBITDA"],"amount"],["EBIT",["ebit","EBIT"],"amount"],["Profit after tax",["net_income","profit_after_tax","net_income_continuing_operations","Net Income","Profit After Tax"],"amount"],["Basic EPS",["basic_eps","Basic EPS"],"perShare"],["Diluted EPS",["diluted_eps","Diluted EPS"],"perShare"],["Dividend / share",["dividend_per_share","Dividend per Share"],"perShare"]],
  balance_sheet:[["Total assets",["total_assets","Total Assets"],"amount"],["Total equity",["total_equity","total_equity_gross_minority","Total Equity","Stockholders Equity"],"amount"],["Total liabilities",["total_liabilities","total_liabilities_net_minority","Total Liabilities"],"amount"],["Total debt",["total_debt","Total Debt","Total Borrowings"],"amount"],["Net debt",["net_debt","Net Debt"],"amount"],["Cash",["cash_and_cash_equivalents","cash_and_short_term_investments","Cash And Cash Equivalents"],"amount"],["Shares outstanding",["ordinary_shares_number","shares_issued","Ordinary Shares Number","Share Issued"],"shares"]],
  cash_flow:[["Operating cash flow",["operating_cash_flow","Operating Cash Flow"],"amount"],["Capital expenditure",["capital_expenditure","Capital Expenditure"],"amount"],["Free cash flow",["free_cash_flow","Free Cash Flow"],"amount"],["Investing cash flow",["investing_cash_flow","Investing Cash Flow"],"amount"],["Financing cash flow",["financing_cash_flow","Financing Cash Flow"],"amount"]]
 };
 const titles={income:"Income statement",balance_sheet:"Balance sheet",cash_flow:"Cash flow statement"};
 function val(row,field){
  const m=E.metrics(row);let v=null;for(const k of field[1]){v=E.number(m[k]);if(v!==null)break;}if(v===null)return "—";
  const inr=row.currency==="INR"&&(row.unit==="INR"||/absolute INR from NSE XBRL/i.test(String(row.unit||"")));
  if(field[2]==="amount"&&inr)return "₹"+fmt(v/1e7,2)+" Cr";
  if(field[2]==="perShare"&&inr)return "₹"+fmt(v,2);
  if(field[2]==="shares")return fmt(v,0);
  return fmt(v,2);
 }
 el.innerHTML='<div class="val-section-head"><div><h3>Reported financial history</h3><p>Latest annual and quarterly periods on the selected financial basis: '+esc(basis||"Unavailable")+'. INR XBRL totals are displayed in ₹ crore; per-share figures remain in ₹.</p></div></div>'+Object.keys(defs).map(st=>{
  const a=rows.filter(r=>r.statement===st&&(r.basis||"provider_default")===basis).sort((x,y)=>String(y.period_end).localeCompare(String(x.period_end))).slice(0,8);
  let metricRows="";
  defs[st].forEach(field=>{metricRows+='<tr><td>'+field[0]+'</td>'+a.map(r=>'<td>'+val(r,field)+'</td>').join("")+'</tr>';});
  return '<div style="margin:18px 0"><h4 style="font-size:13px">'+titles[st]+'</h4><div class="val-table-wrap"><table><thead><tr><th>Reported metric</th>'+a.map(r=>'<th>'+esc(r.period_end)+'<br>'+esc(r.period_type)+(String(r.source_url||"").startsWith("https://")?'<br><a href="'+esc(r.source_url)+'" target="_blank" rel="noopener">source</a>':"")+'</th>').join("")+'</tr></thead><tbody>'+metricRows+'</tbody></table></div><div style="font-size:10px;color:var(--v-muted);margin-top:5px">Source unit: '+esc(a[0]&&a[0].unit||"unknown")+' · Provider: '+esc(a[0]&&a[0].provider||"unknown")+'</div></div>';
 }).join("")+historicalMultiplesMarkup()+'<div class="val-notice">Only reported line items and canonical mapped metrics are displayed. Missing values remain blank; raw source payloads are retained. For complete categorized statements, use the dedicated Financial Statements page.</div>';
}
function renderQuality(el){const d=state.detail,f=state.financials,p=d.price,fr=d.freshness||[],items=[["Financial basis",f.basis||"Unavailable"],["Income period",f.periods.income||"Unavailable"],["Balance-sheet period",f.periods.balance||"Unavailable"],["Cash-flow period",f.periods.cashflow||"Unavailable"],["Share count",f.shares===null?"Unavailable":fmt(f.shares,0)],["Price provider",p&&p.provider||"Unavailable"],["Price date",p&&p.trading_date||"Unavailable"],["Price age (calendar days)",priceAgeDays()===null?"Unavailable":priceAgeDays()],["Price retrieved",p&&p.retrieved_at||"Unavailable"],["Financial statement rows",(d.statements||[]).length],["Currency / unit",(f.currency||"Unknown")+" / "+(f.unit||"Unknown")],["INR units verified",f.unitsVerified?"Yes":"No"],["Cash-flow INR units verified",f.cashFlowUnitsVerified?"Yes":"No"],["Analyst data status",state.analystConsensus?state.analystConsensus.status:"Unavailable"],["Analyst data source",state.analystConsensus?state.analystConsensus.provider:"Not connected"],["Analyst data retrieved",state.analystConsensus?state.analystConsensus.retrieved_at:"—"]];el.innerHTML='<div class="val-section-head"><div><h3>Source and data-quality audit</h3><p>Inspect what is reported, derived, stale or missing before using a valuation.</p></div></div><div class="val-data-grid">'+items.map(x=>'<div class="val-data-item"><small>'+x[0]+'</small><b>'+esc(x[1])+'</b></div>').join("")+'</div><h4 style="margin:20px 0 9px;font-size:13px">Dataset freshness</h4><div class="val-table-wrap"><table><thead><tr><th>Dataset</th><th>Provider</th><th>Status</th><th>Last successful refresh</th><th>Last data date</th><th>Source notes</th></tr></thead><tbody>'+fr.map(x=>'<tr><td>'+esc(x.dataset)+'</td><td>'+esc(x.provider)+'</td><td>'+esc(x.status)+'</td><td>'+esc(x.last_success_at||"—")+'</td><td>'+esc(x.last_data_at||"—")+'</td><td>'+esc(x.notes||"—")+'</td></tr>').join("")+'</tbody></table></div><div class="val-notice" style="margin-top:15px">Known limitations: NSE Bhavcopy prices are unadjusted for splits and bonus issues; prices older than seven calendar days are excluded from upside and market-multiple calculations; market capitalisation and EV are not published where shares, debt or cash are missing; peer multiples require at least three fresh same-industry observations before being applied; standalone and consolidated data are not mixed; unavailable source metrics are never inferred from unrelated fields.</div>';}
function exportWorkings(){const c=state.calc,lines=[["Model","Value per share","Upside vs price","Formula","Inputs"]];c.models.filter(m=>!m.excluded).forEach(m=>lines.push([m.name,m.value??"",m.upside??"",m.formula,JSON.stringify(m.inputs)]));lines.push(["","","","",""],["Assumption","Value"]);Object.entries(state.assumptions).forEach(x=>lines.push(x));const csv=lines.map(r=>r.map(v=>'"'+String(v??"").replace(/"/g,'""')+'"').join(",")).join("\n"),blob=new Blob([csv],{type:"text/csv;charset=utf-8"}),url=URL.createObjectURL(blob),a=document.createElement("a");a.href=url;a.download=(state.selected.symbol||"stock")+"_valuation_workings.csv";a.click();URL.revokeObjectURL(url);}
function init(){if(state.loading)return;state.loading=true;$("val-search").addEventListener("input",filterUniverse);document.querySelectorAll("#page-valuation [data-filter]").forEach(b=>b.addEventListener("click",()=>{state.filter=b.dataset.filter;document.querySelectorAll("#page-valuation [data-filter]").forEach(x=>x.classList.toggle("on",x===b));filterUniverse();}));$("val-reload").onclick=()=>loadUniverse(true).catch(showError);loadUniverse(false).catch(showError);}
function showError(e){$("val-list").innerHTML='<div class="val-loading">NSE directory unavailable: '+esc(e.message)+' <button id="val-dir-retry" class="btn ghost sm">Retry</button></div>';const b=$("val-dir-retry");if(b)b.onclick=()=>loadUniverse(true).catch(showError);}
window.valuationOnShow=function(){if(!$("val-list"))return;if(!state.loading)init();};
window.valuationSelect=function(symbol){if(!state.loading)init();selectCompany(symbol);};
})();