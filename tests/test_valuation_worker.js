import assert from "node:assert/strict";
import worker from "../cloudflare/news-ingest-worker.js";
import { readFile } from "node:fs/promises";
const html=await readFile(new URL("../index.html",import.meta.url),"utf8");
assert.equal((html.match(/id="page-valuation"/g)||[]).length,1);
assert.ok(html.includes('data-page="valuation"'));
assert.ok(html.includes('href="valuation/valuation.css"'));
assert.ok(html.includes('<script src="valuation/engine.js"></script>'));
assert.ok(html.includes('<script src="valuation/valuation.js"></script>'));
assert.ok(html.includes('if(page === "valuation" && window.valuationOnShow)'));
const originalFetch=globalThis.fetch,seen=[];let analystPlanAllowed=true;
globalThis.fetch=async(url)=>{
 const u=new URL(url);seen.push(u);let rows=[];
 if(u.hostname==="analyst.indianapi.in"){
  if(!analystPlanAllowed)return new Response(JSON.stringify({error:"Endpoint not allowed"}),{status:403});
  return new Response(JSON.stringify({priceTarget:{CurrencyCode:"INR",Mean:150,Median:148,High:180,Low:120,NumberOfEstimates:12},recommendation:{Mean:2.1,NumberOfRecommendations:10,Statistics:{Statistic:[{Recommendation:1,NumberOfAnalysts:3},{Recommendation:2,NumberOfAnalysts:4},{Recommendation:3,NumberOfAnalysts:2},{Recommendation:4,NumberOfAnalysts:1}]}}}),{status:200,headers:{"Content-Type":"application/json"}});
 }
 if(u.hostname==="stock.indianapi.in")return new Response(JSON.stringify({companyName:"ABC Limited",analystView:{buy:2,hold:1,sell:0},recosBar:{Buy:2,Hold:1,Sell:0}}),{status:200,headers:{"Content-Type":"application/json"}});
 if(u.pathname.endsWith("/stocks")){
  if(u.searchParams.get("symbol")==="eq.ABC")rows=[{symbol:"ABC",company_name:"ABC Limited",series:"EQ",industry:"Industrial Manufacturing",isin:"INE000000001"}];
  else if(u.searchParams.get("industry")==="eq.Industrial Manufacturing")rows=[{symbol:"XYZ",company_name:"XYZ Limited",series:"EQ",industry:"Industrial Manufacturing",isin:"INE000000002"}];
 }else if(u.pathname.endsWith("/company_financial_statements")){
  const symbol=u.searchParams.get("symbol")==="in.(XYZ)"?"XYZ":"ABC";
  const stmt=u.searchParams.get("statement");
  const make=statement=>({symbol,statement,period_type:"annual",basis:"nse_consolidated",period_end:"2025-03-31",currency:"INR",unit:"absolute INR from NSE XBRL; EPS in INR/share",data:{},normalized_data:{metrics:{revenue:100}}});
  rows=stmt==="in.(income,balance_sheet)"?[make("income"),make("balance_sheet")]:[make(String(stmt||"eq.income").replace("eq.",""))];
 }else if(u.pathname.endsWith("/price_bars")){
  const symbol=u.searchParams.get("symbol")==="in.(XYZ)"?"XYZ":"ABC";
  rows=[{symbol,trading_date:"2026-12-24",provider:"nse_bhavcopy",close:symbol==="XYZ"?50:125,adjusted_close:null,volume:1000,retrieved_at:"2026-12-24T12:00:00Z"}];
 }else if(u.pathname.endsWith("/data_freshness"))rows=[{dataset:"eod_prices_nse",provider:"nse_bhavcopy",status:"ok",last_success_at:"2026-12-24T12:00:00Z",last_data_at:"2026-12-24",notes:"mock"}];
 else if(u.pathname.endsWith("/valuation_signals"))rows=[
  {signal_date:"2026-01-01",symbol:"ABC",verdict:"Buy candidate",forward_21d:0.12,forward_63d:null,forward_126d:null},
  {signal_date:"2026-01-02",symbol:"XYZ",verdict:"Watch",forward_21d:null,forward_63d:null,forward_126d:null}
 ];
 const responseHeaders={"Content-Type":"application/json"};
 if(u.pathname.endsWith("/valuation_signals"))responseHeaders["Content-Range"]="0-1/2";
 return new Response(JSON.stringify(rows),{status:200,headers:responseHeaders});
};
try{
 const env={SUPABASE_URL:"https://supabase.test",SUPABASE_SERVICE_ROLE_KEY:"test-secret",INDIANAPI_KEY:"test-indianapi-key"};
 const response=await worker.fetch(new Request("https://worker.test/valuation-company?symbol=ABC"),env);
 assert.equal(response.status,200);
 const body=await response.json();
 assert.equal(body.ok,true);assert.equal(body.company.symbol,"ABC");assert.equal(body.statements.length,3);
 assert.equal(body.statements[0].normalized_data.metrics.revenue,100);
 assert.equal(body.price.close,125);assert.equal(body.priceHistory.length,1);
 assert.equal(body.freshness[0].dataset,"eod_prices_nse");assert.equal(seen.length,6);
 assert.ok(seen.some(u=>u.pathname.endsWith("/company_financial_statements")&&u.searchParams.get("select").includes("normalized_data")));
 assert.ok(seen.some(u=>u.pathname.endsWith("/price_bars")&&u.searchParams.get("provider")==="eq.nse_bhavcopy"&&u.searchParams.get("limit")==="1000"));
 seen.length=0;
 const peerResponse=await worker.fetch(new Request("https://worker.test/valuation-peers?symbol=ABC"),env);
 assert.equal(peerResponse.status,200);
 const peerBody=await peerResponse.json();
 assert.equal(peerBody.peers.length,1);assert.equal(peerBody.peers[0].symbol,"XYZ");
 assert.equal(peerBody.statements.length,2);assert.equal(peerBody.statements[0].symbol,"XYZ");
 assert.equal(peerBody.prices.length,1);assert.equal(peerBody.prices[0].symbol,"XYZ");
 assert.equal(seen.length,4);
 assert.ok(seen.some(u=>u.pathname.endsWith("/company_financial_statements")&&u.searchParams.get("symbol")==="in.(XYZ)"));
 assert.ok(seen.some(u=>u.pathname.endsWith("/price_bars")&&u.searchParams.get("symbol")==="in.(XYZ)"));
 seen.length=0;
 const backtestResponse=await worker.fetch(new Request("https://worker.test/valuation-backtest"),env);
 assert.equal(backtestResponse.status,200);
 const backtest=await backtestResponse.json();
 assert.equal(backtest.ok,true);assert.equal(backtest.totalSignals,2);assert.equal(backtest.signalsSampled,2);
 assert.equal(backtest.maturedObservations,1);
 assert.equal(backtest.performance[0]["21d"].observations,1);
 assert.equal(backtest.performance[0]["21d"].averageReturn,0.12);
 assert.equal(backtest.performance[0]["21d"].positiveRate,1);
 assert.ok(seen.some(u=>u.pathname.endsWith("/valuation_signals")));
 seen.length=0;
 const consensusResponse=await worker.fetch(new Request("https://worker.test/analyst-consensus?symbol=ABC"),env);
 assert.equal(consensusResponse.status,200);
 const consensus=await consensusResponse.json();
 assert.equal(consensus.ok,true);assert.equal(consensus.status,"target_and_recommendations");
 assert.equal(consensus.target.mean,150);assert.equal(consensus.target.estimate_count,12);
 assert.equal(consensus.recommendation.distribution.length,4);
 assert.ok(seen.some(u=>u.hostname==="analyst.indianapi.in"&&u.pathname==="/stock_target_price"));
 seen.length=0;analystPlanAllowed=false;
 const freeResponse=await worker.fetch(new Request("https://worker.test/analyst-consensus?symbol=FREE"),env);
 assert.equal(freeResponse.status,200);
 const freeData=await freeResponse.json();
 assert.equal(freeData.status,"recommendations_only");assert.ok(freeData.recommendation.details.length>0);
 assert.ok(seen.some(u=>u.hostname==="stock.indianapi.in"&&u.pathname==="/stock"));
 const rows=[[3,13,12],[1,9,8],[2,12,14],[4,2,2],[5,1,0]].map(([ratingValue,now,old])=>({ratingValue,numberOfAnalystsLatest:now,numberOfAnalysts3MonthAgo:old}));
 const mockFetch=globalThis.fetch;
 globalThis.fetch=async(url)=>new URL(url).hostname==="stock.indianapi.in"?new Response(JSON.stringify({analystView:rows}),{status:200}):mockFetch(url);
 const shaped=await (await worker.fetch(new Request("https://worker.test/analyst-consensus?symbol=ROWS"),env)).json();
 assert.deepEqual(shaped.recommendation.distribution.map(x=>x.rating),[1,2,3,4,5]);
 assert.equal(shaped.recommendation.analyst_count,37);assert.equal(shaped.recommendation.details.length,0);
 globalThis.fetch=mockFetch;
 const realFetch=globalThis.fetch;
 globalThis.fetch=async(url,init)=>String(url).includes("/analyst_consensus_snapshots?")?new Response(JSON.stringify([{target_mean:"300",target_median:"290",target_high:"400",target_low:"200",target_estimate_count:12,snapshot_date:"2026-12-26"}]),{status:200}):realFetch(url,init);
 const stored=await (await worker.fetch(new Request("https://worker.test/analyst-consensus?symbol=STORED"),{...env,SUPABASE_SERVICE_ROLE_KEY:"test"})).json();
 assert.equal(stored.target.mean,300);assert.equal(stored.target.source,"Yahoo Finance (unofficial)");
 globalThis.fetch=realFetch;
 analystPlanAllowed=true;
 const missingKey=await worker.fetch(new Request("https://worker.test/analyst-consensus?symbol=ABC"),{SUPABASE_URL:"https://supabase.test",SUPABASE_SERVICE_ROLE_KEY:"test-secret"});
 assert.equal(missingKey.status,503);
 const unauthorized=await worker.fetch(new Request("https://worker.test/valuation-company?symbol=ABC"),{SUPABASE_URL:"https://supabase.test"});
 assert.equal(unauthorized.status,503);
 const invalid=await worker.fetch(new Request("https://worker.test/valuation-company?symbol=%2A%2A%2A"),env);
 assert.equal(invalid.status,400);
 console.log("Valuation page integration and Worker API tests passed");
}finally{globalThis.fetch=originalFetch;}
