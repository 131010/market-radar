// Mature forward-return outcomes for previously logged valuation signals.
// Only adjusted_close is used: unadjusted Bhavcopy prices are not split/bonus safe.
import fs from "node:fs";
const { SUPABASE_URL: base, SUPABASE_SECRET_KEY: key } = process.env;
if (!base || !key) throw new Error("SUPABASE_URL and SUPABASE_SECRET_KEY are required");
const headers = { apikey:key, Authorization:"Bearer "+key, "Content-Type":"application/json" };
async function call(path,options={}) {
  for(let attempt=1;;attempt++) {
    try {
      const res=await fetch(base+"/rest/v1/"+path,{...options,headers:{...headers,...options.headers},signal:AbortSignal.timeout(60000)});
      if(!res.ok) throw new Error(res.status+" "+await res.text());
      return options.method?null:res.json();
    } catch(error) { if(attempt===3) throw error; await new Promise(done=>setTimeout(done,attempt*2000)); }
  }
}
async function readAll(table,params) {
  const rows=[];
  for(;;) {
    const page=await call(table+"?"+new URLSearchParams({...params,limit:1000,offset:rows.length}));
    rows.push(...page); if(page.length<1000)return rows;
  }
}
const horizons=[21,63,126];
async function main() {
  const signals=await readAll("valuation_signals",{select:"signal_date,symbol,price,verdict,forward_21d,forward_63d,forward_126d",
    or:"(forward_21d.is.null,forward_63d.is.null,forward_126d.is.null)",order:"signal_date.asc"});
  const grouped=new Map();
  for(const signal of signals){if(!grouped.has(signal.symbol))grouped.set(signal.symbol,[]);grouped.get(signal.symbol).push(signal);}
  let updated=0,eligible=0,missingAdjusted=0;
  for(const [symbol,items] of grouped) {
    const firstDate=items[0].signal_date;
    const prices=await readAll("price_bars",{select:"trading_date,adjusted_close",symbol:"eq."+symbol,
      provider:"eq.nse_bhavcopy",trading_date:"gte."+firstDate,order:"trading_date.asc"});
    const usable=prices.filter(p=>Number(p.adjusted_close)>0);
    if(!usable.length){missingAdjusted+=items.length;continue;}
    const byDate=new Map(usable.map((p,i)=>[p.trading_date,i]));
    for(const signal of items) {
      const start=byDate.get(signal.signal_date);
      if(start===undefined)continue;
      const basePrice=Number(usable[start].adjusted_close),patch={};
      for(const days of horizons) {
        const key="forward_"+days+"d";
        if(signal[key]!==null&&signal[key]!==undefined)continue;
        const future=usable[start+days];
        if(future&&Number(future.adjusted_close)>0)patch[key]=Number(future.adjusted_close)/basePrice-1;
      }
      if(Object.keys(patch).length) {
        eligible++;
        patch.outcome_updated_at=new Date().toISOString();
        await call("valuation_signals?"+new URLSearchParams({signal_date:"eq."+signal.signal_date,symbol:"eq."+symbol}),{
          method:"PATCH",headers:{"Prefer":"return=minimal"},body:JSON.stringify(patch)});
        updated++;
      }
    }
  }
  const completed=await readAll("valuation_signals",{select:"verdict,forward_21d,forward_63d,forward_126d"});
  const summary=[];
  for(const verdict of ["Buy candidate","Watch","Avoid","Inconclusive"]) {
    const row={verdict};
    for(const days of horizons) {
      const vals=completed.filter(x=>x.verdict===verdict&&x["forward_"+days+"d"]!==null&&x["forward_"+days+"d"]!==undefined&&Number.isFinite(Number(x["forward_"+days+"d"]))).map(x=>Number(x["forward_"+days+"d"]));
      row[days+"d"]={n:vals.length,average:vals.length?vals.reduce((a,b)=>a+b,0)/vals.length:null,winRate:vals.length?vals.filter(x=>x>0).length/vals.length:null};
    }
    summary.push(row);
  }
  const report={pendingSignals:signals.length,updatedSignals:updated,signalsWithAtLeastOneMaturedHorizon:eligible,missingAdjustedPriceSignals:missingAdjusted,performance:summary};
  console.log(JSON.stringify(report,null,2));
  if(process.env.GITHUB_STEP_SUMMARY) {
    const lines=["## Stock valuation forward-return backtest","", "Uses adjusted NSE closes only; excludes unadjusted prices. Returns are raw stock returns, not benchmark-adjusted.","",
      "| Signal verdict | Horizon | Observations | Average return | Positive-return rate |","|---|---:|---:|---:|---:|"];
    for(const row of summary)for(const days of horizons){const x=row[days+"d"];lines.push("| "+row.verdict+" | "+days+" trading days | "+x.n+" | "+(x.average===null?"—":(x.average*100).toFixed(2)+"%")+" | "+(x.winRate===null?"—":(x.winRate*100).toFixed(1)+"%")+" |");}
    fs.appendFileSync(process.env.GITHUB_STEP_SUMMARY,lines.join("\n")+"\n");
  }
}
main().catch(error=>{console.error(error);process.exit(1);});
