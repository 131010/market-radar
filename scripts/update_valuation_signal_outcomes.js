// Calls the database-side adjusted-price outcome updater and reports matured signal performance.
import fs from "node:fs";
const { SUPABASE_URL: base, SUPABASE_SECRET_KEY: key } = process.env;
if (!base || !key) throw new Error("SUPABASE_URL and SUPABASE_SECRET_KEY are required");
const headers = { apikey:key, Authorization:"Bearer "+key, "Content-Type":"application/json" };
async function readAll(table,params,maxRows=100000) {
  const rows=[];
  while(rows.length<maxRows) {
    const limit=Math.min(1000,maxRows-rows.length);
    const query=new URLSearchParams({...params,limit:String(limit),offset:String(rows.length)});
    const res=await fetch(base+"/rest/v1/"+table+"?"+query,{headers,signal:AbortSignal.timeout(60000)});
    if(!res.ok)throw new Error(table+" query failed: "+res.status+" "+await res.text());
    const page=await res.json();rows.push(...page);if(page.length<limit)break;
  }
  return rows;
}
async function main() {
  const rpc=await fetch(base+"/rest/v1/rpc/refresh_valuation_signal_outcomes",{method:"POST",headers,body:"{}",signal:AbortSignal.timeout(120000)});
  if(!rpc.ok)throw new Error("Adjusted-price outcome RPC failed: "+rpc.status+" "+await rpc.text());
  const updatedRows=await rpc.json();
  const signals=await readAll("valuation_signals",{select:"signal_date,symbol,verdict,forward_21d,forward_63d,forward_126d",order:"signal_date.desc"});
  const horizons=[21,63,126],performance=[];
  for(const verdict of ["Buy candidate","Watch","Avoid","Inconclusive"]) {
    const result={verdict};
    for(const days of horizons) {
      const values=signals.filter(row=>row.verdict===verdict&&row["forward_"+days+"d"]!==null&&row["forward_"+days+"d"]!==undefined&&Number.isFinite(Number(row["forward_"+days+"d"]))).map(row=>Number(row["forward_"+days+"d"]));
      result[days+"d"]={observations:values.length,averageReturn:values.length?values.reduce((a,b)=>a+b,0)/values.length:null,positiveRate:values.length?values.filter(v=>v>0).length/values.length:null};
    }
    performance.push(result);
  }
  const report={updatedRows,signalsSampled:signals.length,performance,returnBasis:"NSE adjusted_close; raw stock returns, not benchmark-adjusted"};
  console.log(JSON.stringify(report,null,2));
  if(process.env.GITHUB_STEP_SUMMARY) {
    const lines=["## Stock valuation forward-return backtest","", "Database-side calculation uses adjusted NSE closes only; no unadjusted-price fallback. Performance below covers the latest up to 100,000 logged signals. Returns are raw stock returns, not benchmark-adjusted.","",
      "| Signal verdict | Horizon | Observations | Average return | Positive-return rate |","|---|---:|---:|---:|---:|"];
    for(const row of performance)for(const days of horizons){const x=row[days+"d"];lines.push("| "+row.verdict+" | "+days+" trading days | "+x.observations+" | "+(x.averageReturn===null?"—":(x.averageReturn*100).toFixed(2)+"%")+" | "+(x.positiveRate===null?"—":(x.positiveRate*100).toFixed(1)+"%")+" |");}
    fs.appendFileSync(process.env.GITHUB_STEP_SUMMARY,lines.join("\n")+"\n");
  }
}
main().catch(error=>{console.error(error);process.exit(1);});
