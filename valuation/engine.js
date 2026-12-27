(function(root,factory){const api=factory();if(typeof module==="object"&&module.exports)module.exports=api;root.MRValuationEngine=api;})(typeof globalThis!=="undefined"?globalThis:this,function(){
"use strict";
const n=v=>{if(v===null||v===undefined||v==="")return null;const x=Number(String(v).replace(/[,₹%]/g,"").trim());return Number.isFinite(x)?x:null;};
const first=(o,keys)=>{for(const k of keys){const v=n(o&&o[k]);if(v!==null)return v;}return null;};
const ALIASES={revenue:["revenue","total_revenue","operating_revenue","total_income"],net_income:["net_income","profit_after_tax","net_income_continuing_operations","net_income_including_noncontrolling"],ebitda:["ebitda","normalized_ebitda"],ebit:["ebit","operating_profit"],eps:["diluted_eps","basic_eps"],shares:["ordinary_shares_number","shares_issued","diluted_average_shares","basic_average_shares"],equity:["total_equity","total_equity_gross_minority","stockholders_equity","common_stock_equity"],assets:["total_assets"],liabilities:["total_liabilities","total_liabilities_net_minority"],debt:["total_debt","long_term_debt"],netDebt:["net_debt"],cash:["cash_and_cash_equivalents","cash_and_short_term_investments","cash_equivalents"],cfo:["operating_cash_flow","cash_flow_net_income_continuing_operations"],capex:["capital_expenditure","cash_flow_net_ppe_purchase_sale"],fcf:["free_cash_flow"],dps:["dividend_per_share"],interest:["finance_costs","interest_expense"],roe:["return_on_equity","roe"]};
function metrics(row){const d=row&&row.normalized_data&&row.normalized_data.metrics;const raw=row&&row.data;return Object.assign({},raw&&typeof raw==="object"?raw:{},d&&typeof d==="object"?d:{});}
function value(row,key){return first(metrics(row),ALIASES[key]||[key]);}
function verifiedInr(row){return !!(row&&row.currency==="INR"&&(row.unit==="INR"||/absolute INR (from NSE XBRL|\(Yahoo financialCurrency\))/i.test(String(row.unit||""))));}
function periodRows(rows){return (rows||[]).slice().sort((a,b)=>String(b.period_end||"").localeCompare(String(a.period_end||"")));}
function uniquePeriods(rows){const seen=new Set();return periodRows(rows).filter(r=>{const k=String(r.period_end||"");if(!k||seen.has(k))return false;seen.add(k);return true;});}
function basisFor(statements){const scores={};for(const s of statements||[]){const b=s.basis||"provider_default";if(!scores[b])scores[b]={count:0,types:new Set()};scores[b].count++;scores[b].types.add(s.statement);}const usable=new Set((statements||[]).filter(verifiedInr).map(s=>s.basis||"provider_default"));const score=b=>(/^nse_/i.test(b)?10000:0)+(usable.has(b)?5000:0)+scores[b].types.size*1000+(/consolidated/i.test(b)?100:0)+scores[b].count;const keys=Object.keys(scores).sort((a,b)=>score(b)-score(a));return keys[0]||null;}
function pick(rows,basis){return uniquePeriods((rows||[]).filter(r=>!basis||r.basis===basis));}
// Trailing twelve months only from four consecutive quarters that are not older than the latest annual report.
function consecutiveQuarters(q){return q.length===4&&q.slice(1).every((r,i)=>{const gap=(Date.parse(q[i].period_end)-Date.parse(r.period_end))/864e5;return gap>=80&&gap<=100;});}
function ttm(rows,key,basis){const scoped=(rows||[]).filter(r=>(r.basis||"provider_default")===basis);const q=pick(scoped.filter(r=>r.period_type==="quarterly"),null).slice(0,4);const a=pick(scoped.filter(r=>r.period_type==="annual"),null)[0];const av=a?value(a,key):null;
 if(consecutiveQuarters(q)&&(av===null||String(q[0].period_end)>=String(a.period_end))){const vals=q.map(r=>value(r,key));if(vals.every(v=>v!==null))return {value:vals.reduce((x,y)=>x+y,0),method:"Latest four reported quarters",periods:q.map(r=>r.period_end)};}
 return {value:av,method:a?"Latest annual report (four consecutive recent quarters not available)":"Unavailable",periods:a?[a.period_end]:[]};}
function buildFinancials(payload){
 const rows=payload&&payload.statements||[];const basis=basisFor(rows);const by=(st,pt)=>pick(rows.filter(r=>r.statement===st&&r.period_type===pt),basis);
 const annualIncome=by("income","annual")[0]||null,quarterlyIncome=by("income","quarterly");const annualBalance=by("balance_sheet","annual")[0]||null,quarterlyBalance=by("balance_sheet","quarterly");const annualCash=by("cash_flow","annual")[0]||null,quarterlyCash=by("cash_flow","quarterly");
 const chosenBalance=periodRows(by("balance_sheet","annual").concat(quarterlyBalance))[0]||null,chosenIncome=periodRows(by("income","annual").concat(quarterlyIncome))[0]||null,chosenCash=periodRows(by("cash_flow","annual").concat(quarterlyCash))[0]||null;
 const incomeRows=rows.filter(r=>r.statement==="income"&&(r.basis||"provider_default")===basis),cashRows=rows.filter(r=>r.statement==="cash_flow"&&(r.basis||"provider_default")===basis);
 const balanceCurrency=chosenBalance&&chosenBalance.currency, balanceUnit=chosenBalance&&chosenBalance.unit;
 const cashCurrency=chosenCash&&chosenCash.currency, cashUnit=chosenCash&&chosenCash.unit;
 const industry=payload&&payload.company&&payload.company.industry||"";const companyName=payload&&payload.company&&payload.company.company_name||"";const sectorText=(industry+" "+companyName).toLowerCase().replace(/non[-\s]?financial/g,"");const fin={industry,financialInstitution:/bank|financial services|financials|insurance|nbfc|finance company|asset management/i.test(sectorText),basis,periods:{income:chosenIncome&&chosenIncome.period_end,balance:chosenBalance&&chosenBalance.period_end,cashflow:chosenCash&&chosenCash.period_end},revenue:ttm(incomeRows,"revenue",basis),netIncome:ttm(incomeRows,"net_income",basis),ebitda:ttm(incomeRows,"ebitda",basis),ebit:ttm(incomeRows,"ebit",basis),eps:ttm(incomeRows,"eps",basis),dps:ttm(incomeRows,"dps",basis),fcf:ttm(cashRows,"fcf",basis),cfo:ttm(cashRows,"cfo",basis),capex:ttm(cashRows,"capex",basis),shares:value(chosenBalance,"shares")??value(chosenIncome,"shares"),equity:value(chosenBalance,"equity"),assets:value(chosenBalance,"assets"),liabilities:value(chosenBalance,"liabilities"),debt:value(chosenBalance,"debt"),reportedNetDebt:value(chosenBalance,"netDebt"),cash:value(chosenBalance,"cash"),interest:value(chosenIncome,"interest"),roe:value(chosenIncome,"roe"),dividend:value(chosenIncome,"dps"),sourceRows:{income:chosenIncome,balance:chosenBalance,cashflow:chosenCash},currency:chosenIncome&&chosenIncome.currency,unit:chosenIncome&&chosenIncome.unit,unitsVerified:!!(verifiedInr(chosenIncome)&&verifiedInr(chosenBalance)),cashFlowUnitsVerified:!!(verifiedInr(chosenCash))};
 fin.netDebt=fin.reportedNetDebt!==null?fin.reportedNetDebt:(fin.debt!==null&&fin.cash!==null?fin.debt-fin.cash:null);
 fin.bookValuePerShare=fin.unitsVerified&&fin.equity!==null&&fin.shares>0?fin.equity/fin.shares:null;
 fin.revenuePerShare=fin.unitsVerified&&fin.revenue.value!==null&&fin.shares>0?fin.revenue.value/fin.shares:null;
 fin.ebitdaPerShare=fin.unitsVerified&&fin.ebitda.value!==null&&fin.shares>0?fin.ebitda.value/fin.shares:null;
 fin.epsValue=fin.unitsVerified?fin.eps.value:null;fin.fcfValue=fin.cashFlowUnitsVerified?fin.fcf.value:null;
 if(fin.fcfValue===null&&fin.cashFlowUnitsVerified&&fin.cfo.value!==null&&fin.capex.value!==null)fin.fcfValue=fin.cfo.value-Math.abs(fin.capex.value);
 return fin;
}
const valid=x=>Number.isFinite(x)&&x>0;
function pvGrowing(cash,g,discount,years,terminalG){let pv=0;for(let t=1;t<=years;t++){cash*=1+g;pv+=cash/Math.pow(1+discount,t);}const terminal=cash*(1+terminalG)/(discount-terminalG);return {pv,terminal,pvTerminal:terminal/Math.pow(1+discount,years)};}
function calculate(fin,price,assumptions){
 const a=Object.assign({growth:0.08,terminalGrowth:0.04,costOfEquity:0.12,wacc:0.11,projectionYears:5,peMultiple:20,pbMultiple:2,psMultiple:2,evEbitdaMultiple:10,roe:null,dividendGrowth:0.06,taxRate:0.25,peerMultiples:null},assumptions||{});
 const peerTarget=(key,fallback)=>{const p=a.peerMultiples&&a.peerMultiples[key];return p&&Number.isFinite(p.value)&&p.value>0&&p.count>=3?p.value:fallback;};
 const peTarget=peerTarget("pe",a.peMultiple),pbTarget=peerTarget("pb",a.pbMultiple),psTarget=peerTarget("ps",a.psMultiple),evTarget=peerTarget("evEbitda",a.evEbitdaMultiple);
 const shares=fin.shares,netDebt=fin.netDebt,coE=a.costOfEquity,g=a.terminalGrowth,years=Math.max(3,Math.min(10,Math.round(a.projectionYears))),models=[];
 function add(id,name,perShare,detail,formula,inputs){models.push({id,name,value:Number.isFinite(perShare)?perShare:null,detail,formula,inputs:inputs||{},upside:Number.isFinite(perShare)&&valid(price)?perShare/price-1:null});}
 const fcf=fin.fcfValue,wacc=a.wacc;
 if(!fin.financialInstitution&&fin.cashFlowUnitsVerified&&valid(fcf)&&valid(shares)&&valid(coE)&&coE>g){const p=pvGrowing(fcf,a.growth,coE,years,g),equity=p.pv+p.pvTerminal;add("fcfe","FCFE-style cash-flow DCF",equity/shares,"Uses reported free cash flow as an FCFE proxy and discounts it at cost of equity. Confirm provider cash-flow classification and whether interest is included; this is not an unlevered FCFF/WACC model.","PV of forecast FCFE proxy + PV of terminal value; divided by shares",{baseFCF:fcf,pvForecast:p.pv,pvTerminal:p.pvTerminal,equityValue:equity,costOfEquity:coE,shares});}else add("fcfe","FCFE-style cash-flow DCF",null,fin.financialInstitution?"Not applied to banks / financial institutions: operating cash flow and capital expenditure are not comparable to industrial FCFE.":"Unavailable: requires verified INR cash-flow units, positive FCF, reliable shares and cost of equity above terminal growth.","PV of forecast FCFE proxy; assumptions are editable",{fcf,shares,unitsVerified:fin.unitsVerified});
 if(!fin.financialInstitution&&fin.unitsVerified&&valid(fin.ebit.value)&&valid(shares)&&valid(wacc)&&wacc>g&&netDebt!==null){const nopat=fin.ebit.value*(1-a.taxRate),epv=nopat/wacc,eq=epv-netDebt;add("epv","Earnings Power Value",eq/shares,"Capitalises after-tax operating earnings at WACC with no growth; subtracts net debt.","NOPAT ÷ WACC − net debt; divided by shares",{ebit:fin.ebit.value,taxRate:a.taxRate,nopat,wacc,netDebt,shares});}else add("epv","Earnings Power Value",null,fin.financialInstitution?"Not applied to banks / financial institutions: interest is an operating input, so EBIT-based EPV is not comparable.":"Unavailable: requires verified INR units, EBIT, WACC, net debt and shares outstanding.","NOPAT ÷ WACC − net debt");
 add("pe","P/E valuation",fin.unitsVerified&&fin.epsValue!==null&&fin.epsValue>0&&valid(peTarget)?fin.epsValue*peTarget:null,fin.epsValue!==null&&fin.epsValue<=0?"Not meaningful: trailing EPS is negative (loss-making).":(peTarget!==a.peMultiple?"Uses the selected same-industry peer median P/E (minimum three valid peers).":"Uses the editable target P/E assumption; select at least three valid peers to use a live peer median."),"TTM EPS × target P/E",{eps:fin.epsValue,targetMultiple:peTarget,peerMedianApplied:peTarget!==a.peMultiple});
 add("pb","P/B valuation",fin.unitsVerified&&valid(fin.bookValuePerShare)&&valid(pbTarget)?fin.bookValuePerShare*pbTarget:null,pbTarget!==a.pbMultiple?"Uses the selected same-industry peer median P/B.":"Useful for banks and asset-heavy businesses; target multiple is user-defined unless at least three valid peers are selected.","Book value per share × target P/B",{bookValuePerShare:fin.bookValuePerShare,targetMultiple:pbTarget,peerMedianApplied:pbTarget!==a.pbMultiple});
 add("ps","P/S valuation",!fin.financialInstitution&&fin.unitsVerified&&valid(fin.revenuePerShare)&&valid(psTarget)?fin.revenuePerShare*psTarget:null,fin.financialInstitution?"Not applied to banks / financial institutions: revenue multiples are not a preferred primary method.":psTarget!==a.psMultiple?"Uses the selected same-industry peer median P/S.":"Only meaningful when revenue and shares use compatible units; target multiple remains an assumption unless enough peers are selected.","Revenue per share × target P/S",{revenuePerShare:fin.revenuePerShare,targetMultiple:psTarget,peerMedianApplied:psTarget!==a.psMultiple});
 const ev=!fin.financialInstitution&&fin.unitsVerified&&valid(fin.ebitdaPerShare)&&valid(evTarget)&&netDebt!==null&&valid(shares)?(fin.ebitda.value*evTarget-netDebt)/shares:null;add("ev-ebitda","EV / EBITDA",ev,fin.financialInstitution?"Not applied to banks / financial institutions: EBITDA / enterprise value multiples are not meaningful for deposit-taking balance sheets.":evTarget!==a.evEbitdaMultiple?"Uses the selected same-industry peer median EV/EBITDA.":"Enterprise value implied by an editable EV/EBITDA multiple, less net debt.","(EBITDA × target EV/EBITDA − net debt) ÷ shares",{ebitda:fin.ebitda.value,targetMultiple:evTarget,peerMedianApplied:evTarget!==a.evEbitdaMultiple,netDebt,shares});
 const loss=fin.netIncome.value!==null&&fin.netIncome.value<=0;const actualRoe=fin.netIncome.value!==null&&fin.equity>0?fin.netIncome.value/fin.equity:fin.roe,roe=Number.isFinite(a.roe)?a.roe:(Number.isFinite(actualRoe)?actualRoe:null),bv=fin.bookValuePerShare,ri=!loss&&fin.unitsVerified&&valid(bv)&&roe!==null&&Number.isFinite(roe)&&coE>g?bv+(roe-coE)*bv/(coE-g):null;add("residual-income","Residual Income",ri,loss?"Not applied: the company is loss-making, so an assumed positive ROE would overstate its value.":"One-stage steady-state model; ROE and long-run growth are assumptions. Particularly relevant for banks, but sensitive to book value quality.","BVPS + (ROE − cost of equity) × BVPS ÷ (cost of equity − growth)",{bookValuePerShare:bv,roe,costOfEquity:coE,growth:g});
 const dps=fin.dps.value!==null?fin.dps.value:fin.dividend,ddm=fin.unitsVerified&&valid(dps)&&coE>a.dividendGrowth?dps*(1+a.dividendGrowth)/(coE-a.dividendGrowth):null;add("ddm","Dividend Discount Model",ddm,"Gordon growth model; unavailable for non-dividend payers or when growth is not below cost of equity.","Next-year DPS ÷ (cost of equity − dividend growth)",{latestDPS:dps,nextYearDPS:valid(dps)?dps*(1+a.dividendGrowth):null,costOfEquity:coE,dividendGrowth:a.dividendGrowth});
 const nav=!fin.financialInstitution&&fin.unitsVerified&&fin.assets!==null&&fin.liabilities!==null&&valid(shares)?(fin.assets-fin.liabilities)/shares:null;add("asset","Net Asset Value",nav,fin.financialInstitution?"Not applied to banks / financial institutions: total assets less liabilities is not a useful equity NAV measure for deposit-taking balance sheets.":"Reported assets less liabilities per share; not a substitute for liquidation valuation.","(Total assets − total liabilities) ÷ shares",{assets:fin.assets,liabilities:fin.liabilities,shares});
 const s=String(fin.industry||"").toLowerCase();
 const [sector,use]=loss?["loss-making companies",["ps","pb"]]:fin.financialInstitution?["banks and financials",["pe","pb","residual-income","ddm"]]:/realty|real estate/.test(s)?["real estate",["fcfe","pe","pb"]]:/information technology|consumer/.test(s)?["IT and consumer companies",["fcfe","pe","ev-ebitda","ddm"]]:["this sector",["fcfe","pe","pb","ev-ebitda","residual-income"]];
 const money=v=>"₹"+v.toLocaleString("en-IN",{minimumFractionDigits:2,maximumFractionDigits:2});
 const cr=v=>"₹"+(v/1e7).toLocaleString("en-IN",{minimumFractionDigits:2,maximumFractionDigits:2})+" Cr";
 const crN=v=>(v/1e7).toLocaleString("en-IN",{minimumFractionDigits:2,maximumFractionDigits:2})+" Cr";
 const pctF=v=>(v*100).toFixed(1)+"%";
 const multF=v=>Number(v).toLocaleString("en-IN",{minimumFractionDigits:1,maximumFractionDigits:2})+"×";
 const srcLbl=b=>b?"Selected peer median (≥3 peers)":"Editable assumption";
 const LABELS={baseFCF:"Base FCF (TTM)",pvForecast:"PV of forecast FCF",pvTerminal:"PV of terminal value",equityValue:"Implied equity value",costOfEquity:"Cost of equity",shares:"Shares outstanding",fcf:"Free cash flow",unitsVerified:"INR units verified",ebit:"EBIT (TTM)",taxRate:"Tax rate",nopat:"NOPAT (after-tax EBIT)",wacc:"WACC",netDebt:"Net debt",eps:"EPS (TTM)",targetMultiple:"Target multiple",peerMedianApplied:"Multiple source",bookValuePerShare:"Book value / share",revenuePerShare:"Revenue / share",ebitda:"EBITDA (TTM)",roe:"Steady-state ROE",growth:"Terminal growth",latestDPS:"Latest annual DPS",nextYearDPS:"Next-year DPS (D₁)",dividendGrowth:"Dividend growth",assets:"Total assets",liabilities:"Total liabilities"};
 const show=(k,v)=>typeof v==="boolean"?(k==="peerMedianApplied"?srcLbl(v):(v?"Yes":"No")):typeof v!=="number"?"not available":/growth|cost|wacc|rate|^roe$/i.test(k)?pctF(v):/multiple/i.test(k)?multF(v):/pershare|dps|^eps$/i.test(k)?money(v):/^shares$/.test(k)?crN(v)+" shares":cr(v);
 function buildBreakdown(m){
  const ins=m.inputs||{};
  const inputsList=Object.entries(ins).filter(([k])=>!(m.excluded&&k==="peerMedianApplied")).map(([k,v])=>({label:LABELS[k]||k.replace(/([A-Z])/g," $1").replace(/^./,c=>c.toUpperCase()),value:show(k,v)}));
  const equations=[];
  let schedule=null;
  if(m.value!==null){
   if(m.id==="fcfe"&&valid(fcf)&&valid(shares)&&valid(coE)&&coE>g){
    let cash=fcf,pvSum=0;
    schedule=[];
    for(let t=1;t<=years;t++){
     cash*=1+a.growth;
     const factor=1/Math.pow(1+coE,t),pv=cash*factor;
     pvSum+=pv;
     schedule.push({label:"Year "+t,cash:cr(cash),growth:pctF(a.growth),factor:factor.toFixed(4),pv:cr(pv)});
    }
    const term=cash*(1+g)/(coE-g),termFactor=1/Math.pow(1+coE,years),termPv=term*termFactor,eq=pvSum+termPv;
    schedule.push({label:"Terminal (Yr "+years+")",cash:cr(term),growth:pctF(g),factor:termFactor.toFixed(4),pv:cr(termPv),terminal:true});
    inputsList.unshift({label:"Forecast growth (Yr 1–"+years+")",value:pctF(a.growth)},{label:"Terminal growth",value:pctF(g)},{label:"Projection horizon",value:years+" years"});
    equations.push({label:"PV of forecast cash flows",expr:"Sum of Year 1–"+years+" discounted FCFs",result:cr(pvSum)});
    equations.push({label:"Terminal value (end of Yr "+years+")",expr:cr(cash)+" × (1 + "+pctF(g)+") ÷ ("+pctF(coE)+" − "+pctF(g)+")",result:cr(term)});
    equations.push({label:"PV of terminal value",expr:cr(term)+" ÷ (1 + "+pctF(coE)+")^"+years,result:cr(termPv)});
    equations.push({label:"Total equity value",expr:cr(pvSum)+" + "+cr(termPv),result:cr(eq)});
    equations.push({label:"Fair value per share",expr:cr(eq)+" ÷ "+crN(shares)+" shares",result:money(m.value)+" / share"});
   }else if(m.id==="epv"&&valid(fin.ebit.value)&&valid(shares)&&valid(wacc)&&netDebt!==null){
    const nopat=fin.ebit.value*(1-a.taxRate),evVal=nopat/wacc,eq=evVal-netDebt;
    equations.push({label:"After-tax EBIT (NOPAT)",expr:cr(fin.ebit.value)+" × (1 − "+pctF(a.taxRate)+")",result:cr(nopat)});
    equations.push({label:"Enterprise value",expr:cr(nopat)+" ÷ "+pctF(wacc),result:cr(evVal)});
    equations.push({label:"Equity value",expr:cr(evVal)+" − "+cr(netDebt)+" net debt",result:cr(eq)});
    equations.push({label:"Fair value per share",expr:cr(eq)+" ÷ "+crN(shares)+" shares",result:money(m.value)+" / share"});
   }else if(m.id==="pe"&&valid(fin.epsValue)&&valid(peTarget)){
    equations.push({label:"Fair value per share",expr:money(fin.epsValue)+" EPS × "+multF(peTarget)+" P/E",result:money(m.value)+" / share"});
   }else if(m.id==="pb"&&valid(fin.bookValuePerShare)&&valid(pbTarget)){
    equations.push({label:"Fair value per share",expr:money(fin.bookValuePerShare)+" BVPS × "+multF(pbTarget)+" P/B",result:money(m.value)+" / share"});
   }else if(m.id==="ps"&&valid(fin.revenuePerShare)&&valid(psTarget)){
    equations.push({label:"Fair value per share",expr:money(fin.revenuePerShare)+" revenue/share × "+multF(psTarget)+" P/S",result:money(m.value)+" / share"});
   }else if(m.id==="ev-ebitda"&&valid(fin.ebitda.value)&&valid(evTarget)&&netDebt!==null&&valid(shares)){
    const evVal=fin.ebitda.value*evTarget,eq=evVal-netDebt;
    equations.push({label:"Implied enterprise value",expr:cr(fin.ebitda.value)+" × "+multF(evTarget),result:cr(evVal)});
    equations.push({label:"Implied equity value",expr:cr(evVal)+" − "+cr(netDebt)+" net debt",result:cr(eq)});
    equations.push({label:"Fair value per share",expr:cr(eq)+" ÷ "+crN(shares)+" shares",result:money(m.value)+" / share"});
   }else if(m.id==="residual-income"&&valid(bv)&&Number.isFinite(roe)&&coE>g){
    const excess=(roe-coE)*bv,pvExcess=excess/(coE-g);
    equations.push({label:"Annual excess return / share",expr:"("+pctF(roe)+" − "+pctF(coE)+") × "+money(bv),result:money(excess)});
    equations.push({label:"PV of excess returns",expr:money(excess)+" ÷ ("+pctF(coE)+" − "+pctF(g)+")",result:money(pvExcess)});
    equations.push({label:"Fair value per share",expr:money(bv)+" BVPS + "+money(pvExcess),result:money(m.value)+" / share"});
   }else if(m.id==="ddm"&&valid(dps)&&coE>a.dividendGrowth){
    const d1=dps*(1+a.dividendGrowth);
    equations.push({label:"Next-year dividend (D₁)",expr:money(dps)+" × (1 + "+pctF(a.dividendGrowth)+")",result:money(d1)});
    equations.push({label:"Fair value per share",expr:money(d1)+" ÷ ("+pctF(coE)+" − "+pctF(a.dividendGrowth)+")",result:money(m.value)+" / share"});
   }else if(m.id==="asset"&&fin.assets!==null&&fin.liabilities!==null&&valid(shares)){
    const net=fin.assets-fin.liabilities;
    equations.push({label:"Net assets (equity)",expr:cr(fin.assets)+" − "+cr(fin.liabilities),result:cr(net)});
    equations.push({label:"Fair value per share",expr:cr(net)+" ÷ "+crN(shares)+" shares",result:money(m.value)+" / share"});
   }
  }
  const vsPrice=m.value!==null&&valid(price)?{price:money(price),diff:money(Math.abs(m.value-price)),pct:(m.upside>=0?"+":"")+(m.upside*100).toFixed(1)+"%",positive:m.upside>=0,verdict:m.upside>=0?"above current price (undervalued on this model)":"below current price (overvalued on this model)"}:null;
  return {formula:m.formula,inputs:inputsList,equations,schedule,result:m.value!==null?money(m.value)+" / share":"Unavailable",vsPrice};
 }
 for(const m of models){
  if(!use.includes(m.id)){m.excluded=true;m.value=null;m.upside=null;m.detail="Left out: not a preferred method for "+sector+".";}
  m.breakdown=buildBreakdown(m);
  m.steps=["Formula: "+m.formula,...m.breakdown.inputs.map(x=>x.label+" = "+x.value),...m.breakdown.equations.map(x=>x.label+": "+x.expr+" = "+x.result)];
  if(m.value!==null){m.steps.push("Result: "+money(m.value)+" per share");if(valid(price))m.steps.push("Against price "+money(price)+": "+Math.abs(m.upside*100).toFixed(1)+"% "+(m.upside>=0?"higher, so undervalued":"lower, so overvalued")+" on this model");}
 }
 let impliedGrowth=null;
 if(!fin.financialInstitution&&fin.cashFlowUnitsVerified&&valid(fcf)&&valid(shares)&&valid(price)&&coE>g){
  const at=x=>{const p=pvGrowing(fcf,x,coE,years,g);return (p.pv+p.pvTerminal)/shares;};let lo=-0.5,hi=1;
  if(at(lo)<=price&&at(hi)>=price){for(let i=0;i<60;i++){const mid=(lo+hi)/2;if(at(mid)<price)lo=mid;else hi=mid;}impliedGrowth=lo;}
 }
 const eligible=models.filter(m=>m.value!==null),sorted=eligible.map(m=>m.value).sort((x,y)=>x-y);return {models,eligibleCount:eligible.length,average:eligible.length?eligible.reduce((s,m)=>s+m.value,0)/eligible.length:null,median:sorted.length?(sorted[Math.floor((sorted.length-1)/2)]+sorted[Math.floor(sorted.length/2)])/2:null,price,assumptions:a,impliedGrowth,years};
}
function confidence(payload,fin,calc,prices,peerData){
 const rows=(payload&&payload.statements)||[],annual=rows.filter(r=>r.period_type==="annual"&&r.basis===fin.basis&&verifiedInr(r));
 const coverage=[fin.revenue.value,fin.netIncome.value,fin.epsValue,fin.equity,fin.fcfValue,fin.shares].filter(v=>v!==null&&Number.isFinite(v)).length/6;
 const history=Math.min(1,new Set(annual.map(r=>r.period_end)).size/4),models=Math.min(1,(calc&&calc.eligibleCount||0)/5);
 const priceRows=(prices||[]).slice().sort((a,b)=>String(b.trading_date).localeCompare(String(a.trading_date)));
 const age=priceRows[0]&&priceRows[0].trading_date?Math.max(0,(Date.now()-Date.parse(priceRows[0].trading_date+"T00:00:00Z"))/864e5):Infinity;
 const freshness=age<=3?1:age<=7?.7:0,peerCount=peerData&&Number.isFinite(peerData.count)?peerData.count:0,peerCoverage=Math.min(1,peerCount/5);
 const validModels=calc?calc.models.filter(m=>m.value!==null&&m.value>0).map(m=>m.value):[],dispersion=validModels.length>=2?Math.min(...validModels)/Math.max(...validModels):0;
 const score=Math.round(coverage*30+history*15+models*20+freshness*15+peerCoverage*10+dispersion*10);
 return {score,label:score>=80?"Strong data support":score>=60?"Moderate data support":score>=40?"Limited data support":"Insufficient data support",components:{inputCoverage:Math.round(coverage*100),financialHistory:Math.round(history*100),modelCoverage:Math.round(models*100),priceFreshness:Math.round(freshness*100),peerCoverage:Math.round(peerCoverage*100),modelAgreement:Math.round(dispersion*100)},peerCount,priceAgeDays:Number.isFinite(age)?Math.round(age):null};
}
function scorecard(payload,fin,calc,prices,peerData){
 const rows=(payload&&payload.statements||[]).filter(r=>r.period_type==="annual"&&r.basis===fin.basis&&verifiedInr(r));
 const series=(st,key)=>pick(rows.filter(r=>r.statement===st),null).map(r=>value(r,key)).filter(v=>v!==null);
 const rev=series("income","revenue"),ni=series("income","net_income"),eq=series("balance_sheet","equity"),debt=series("balance_sheet","debt"),cfo=series("cash_flow","cfo");
 const mark=(list,name,ok)=>list.push({name,ok:!!ok});
 const q=[];
 if(rev.length>2&&rev[rev.length-1]>0)mark(q,"Revenue grew 10%+ a year",Math.pow(rev[0]/rev[rev.length-1],1/(rev.length-1))>=1.1);
 if(ni.length>2){mark(q,"Profit in every year",ni.every(v=>v>0));mark(q,"Latest profit above its own average",ni[0]>ni.reduce((a,b)=>a+b,0)/ni.length);}
 if(ni.length&&eq[0]>0)mark(q,"Return on equity 15%+",ni[0]/eq[0]>=0.15);
 if(!fin.financialInstitution){if(debt.length&&eq[0]>0)mark(q,"Debt below half of equity",debt[0]/eq[0]<=0.5);if(cfo.length&&ni[0]>0)mark(q,"Cash flow backs profit",cfo[0]/ni[0]>=0.8);}
 const ratios=f=>({roe:f.equity>0&&f.netIncome.value!==null?f.netIncome.value/f.equity:null,margin:f.revenue.value>0&&f.netIncome.value!==null?f.netIncome.value/f.revenue.value:null});
 const own=ratios(fin),peers=(peerData&&peerData.peers||[]).map(p=>buildFinancials({company:p,statements:(peerData.statements||[]).filter(r=>r.symbol===p.symbol)})).filter(f=>f.unitsVerified).map(ratios);
 for(const [key,label] of [["roe","Return on equity"],["margin","Profit margin"]]){const vals=peers.map(p=>p[key]).filter(x=>x!==null).sort((a,b)=>a-b),mid=Math.floor(vals.length/2);if(vals.length>=3&&own[key]!==null)mark(q,label+" above peer median ("+vals.length+" peers)",own[key]>(vals.length%2?vals[mid]:(vals[mid-1]+vals[mid])/2));}
 const quality={score:q.length>=4?Math.round(q.filter(c=>c.ok).length/q.length*10):null,checks:q};
 const vals=calc.models.map(m=>m.value).filter(v=>v!==null),price=calc.price;
 const agree=vals.length>=2&&Math.min(...vals)>0&&Math.max(...vals)/Math.min(...vals)<=2&&valid(price);
 const peerCount=peerData&&Number.isFinite(peerData.count)?peerData.count:0;
 const peerChecks=peerCount>=3?[{name:"Selected same-industry peer group: "+peerCount+" valid companies",ok:true}]:[];
 const valuation={score:agree?Math.round(Math.max(0,Math.min(10,5+(calc.median/price-1)*10))):null,checks:[{name:agree?"Median fair value vs price: "+((calc.median/price-1)*100).toFixed(0)+"%":"Too few models, or they differ by more than 2x",ok:agree&&calc.median>price},...peerChecks]};
 const c=(prices||[]).slice().sort((a,b)=>String(b.trading_date).localeCompare(String(a.trading_date))).slice(0,252).map(r=>n(r.adjusted_close)??n(r.close)).filter(valid);
 const jump=c.some((v,i)=>i&&Math.abs(c[i-1]/v-1)>0.35),t=[],avg=k=>c.slice(0,k).reduce((a,b)=>a+b,0)/k;
 if(c.length>=200&&!jump){mark(t,"Above 50-day average",c[0]>avg(50));mark(t,"Above 200-day average",c[0]>avg(200));mark(t,"50-day above 200-day",avg(50)>avg(200));mark(t,"Within 15% of 52-week high",c[0]>=Math.max(...c)*0.85);mark(t,"Up over 3 months",c[0]>c[63]);}
 else mark(t,jump?"Large price jump: possible split or bonus":"Under 200 days of price history",false);
 const timing={score:t.length===5?t.filter(x=>x.ok).length*2:null,checks:t};
 const s=[quality.score,valuation.score,timing.score];
 const reliability=confidence(payload,fin,calc,prices,peerData);
 const verdict=s.some(v=>v===null)||reliability.score<60?"Inconclusive":s.every(v=>v>=8)?"Buy candidate":quality.score<5?"Avoid":"Watch";
 return {quality,valuation,timing,verdict,reliability};
}
function scorecardHtml(card){
 const part=(title,p)=>'<div class="val-dashboard-kpi"><small>'+title+'</small><b>'+(p.score===null?"—":p.score+"/10")+'</b>'+p.checks.map(c=>'<span style="display:block">'+(c.ok?"✓ ":"✗ ")+c.name+'</span>').join("")+'</div>';
 const r=card.reliability||{score:0,label:"Not calculated",components:{}};
 return '<section class="val-panel" style="margin-bottom:12px"><h3>Scorecard: '+card.verdict+'</h3><p class="val-footnote">A buy candidate needs 8+ on all three dimensions and at least 60/100 reliability. Rules remain prospective until sufficient forward-return observations mature.</p><div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:10px">'+part("Quality (vs own past and peers)",card.quality)+part("Valuation",card.valuation)+part("Timing",card.timing)+'</div><p class="val-footnote"><b>Reliability support: </b>'+r.score+'/100 · '+r.label+' · input coverage '+(r.components.inputCoverage??0)+'% · financial history '+(r.components.financialHistory??0)+'% · price freshness '+(r.components.priceFreshness??0)+'% · model agreement '+(r.components.modelAgreement??0)+'%.</p></section>';
}

return {scorecard,scorecardHtml,confidence,number:n,metrics,buildFinancials,calculate,periodRows,uniquePeriods};
});