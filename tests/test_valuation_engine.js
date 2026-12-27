import assert from "node:assert/strict";
import "../valuation/engine.js";
const E=globalThis.MRValuationEngine;
const basis="nse_consolidated";
const payload={company:{industry:"Industrial Manufacturing"},statements:[
{statement:"income",period_type:"annual",basis,period_end:"2025-03-31",unit:"absolute INR from NSE XBRL; EPS in INR/share",currency:"INR",normalized_data:{metrics:{revenue:1000000000,net_income:100000000,ebitda:180000000,ebit:150000000,basic_eps:10,diluted_eps:9,dividend_per_share:2}}},
{statement:"balance_sheet",period_type:"annual",basis,period_end:"2025-03-31",unit:"absolute INR from NSE XBRL; EPS in INR/share",currency:"INR",normalized_data:{metrics:{ordinary_shares_number:10000000,total_equity:700000000,total_assets:1200000000,total_liabilities:500000000,total_debt:200000000,cash_and_cash_equivalents:50000000}}},
{statement:"cash_flow",period_type:"annual",basis,period_end:"2025-03-31",unit:"INR",currency:"INR",normalized_data:{metrics:{free_cash_flow:80000000,operating_cash_flow:100000000,capital_expenditure:20000000}}}
]};
const f=E.buildFinancials(payload);
assert.equal(f.shares,10000000);assert.equal(f.bookValuePerShare,70);assert.equal(f.netDebt,150000000);
assert.equal(f.fcfValue,80000000);assert.equal(f.unitsVerified,true);assert.equal(f.cashFlowUnitsVerified,true);
const c=E.calculate(f,150,{costOfEquity:.12,wacc:.11,terminalGrowth:.04,peMultiple:15,pbMultiple:2});
assert.equal(c.models.find(x=>x.id==="pe").value,135);assert.equal(c.models.find(x=>x.id==="pb").value,140);
assert.ok(c.eligibleCount>=4);assert.ok(c.models.find(x=>x.id==="fcfe").value>0);const negativeRi=E.calculate(f,150,{costOfEquity:.12,terminalGrowth:.04,roe:-.1}).models.find(x=>x.id==="residual-income");assert.ok(negativeRi.value<0);
const no=E.calculate({...f,shares:null,bookValuePerShare:null},150,{});assert.equal(no.models.find(x=>x.id==="pb").value,null);
const unverified=E.buildFinancials({company:payload.company,statements:payload.statements.map(x=>({...x,unit:"provider_native"}))});
assert.equal(unverified.unitsVerified,false);assert.equal(unverified.cashFlowUnitsVerified,false);
assert.equal(E.calculate(unverified,150,{}).models.find(x=>x.id==="pe").value,null);
const quarters=["2025-06-30","2025-09-30","2025-12-31","2026-03-31"].map((end,i)=>({v:i+1,end})).map(({v,end})=>({statement:"income",period_type:"quarterly",basis,period_end:end,unit:"INR",currency:"INR",normalized_data:{metrics:{revenue:v*10}}}));
const standalone={statement:"income",period_type:"annual",basis:"nse_standalone",period_end:"2025-03-31",unit:"INR",currency:"INR",normalized_data:{metrics:{revenue:999}}};
const mixed=E.buildFinancials({company:payload.company,statements:[...payload.statements,...quarters,standalone]});
assert.equal(mixed.basis,basis);assert.equal(mixed.revenue.value,100);
const bank=E.buildFinancials({company:{industry:"Private Sector Bank"},statements:payload.statements});
const bankModels=E.calculate(bank,150,{}).models;
assert.equal(bank.financialInstitution,true);assert.equal(bankModels.find(x=>x.id==="fcfe").value,null);
assert.equal(bankModels.find(x=>x.id==="epv").value,null);assert.equal(bankModels.find(x=>x.id==="ev-ebitda").value,null);
const nonFinancial=E.buildFinancials({company:{industry:"Non-Financial Services"},statements:payload.statements});
assert.equal(nonFinancial.financialInstitution,false);
const financialServices=E.buildFinancials({company:{industry:"Financial Services"},statements:payload.statements});
assert.equal(financialServices.financialInstitution,true);

const latestBalance={...payload.statements[1],period_type:"quarterly",period_end:"2025-12-31",normalized_data:{metrics:{ordinary_shares_number:10000000,total_equity:800000000,total_assets:1300000000,total_liabilities:500000000,total_debt:200000000,cash_and_cash_equivalents:50000000}}};
const latest=E.buildFinancials({company:payload.company,statements:[...payload.statements,latestBalance]});
assert.equal(latest.periods.balance,"2025-12-31");assert.equal(latest.bookValuePerShare,80);
const nsePartial=payload.statements.filter(x=>x.statement!=="cash_flow");
const yahooFallback=["income","balance_sheet","cash_flow"].map(statement=>({statement,period_type:"annual",basis:"provider_default",period_end:"2025-03-31",unit:"provider_native",currency:"INR",normalized_data:{metrics:{revenue:999}}}));
const authoritative=E.buildFinancials({company:payload.company,statements:[...nsePartial,...yahooFallback]});
assert.equal(authoritative.basis,basis);assert.equal(authoritative.unitsVerified,true);assert.equal(authoritative.cashFlowUnitsVerified,false);
assert.equal(E.uniquePeriods([{period_end:"2025-03-31"},{period_end:"2025-03-31"},{period_end:"2024-03-31"}]).length,2);
console.log("Valuation engine tests passed");
// Terminal value must use terminal growth (4%), not forecast growth (8%).
const dcf=E.calculate(f,150,{growth:.08,terminalGrowth:.04,costOfEquity:.12,projectionYears:5}).models.find(x=>x.id==="fcfe").value;
let cash=80000000,pv=0;for(let y=1;y<=5;y++){cash*=1.08;pv+=cash/1.12**y;}
assert.ok(Math.abs(dcf-(pv+cash*1.04/.08/1.12**5)/10000000)<1e-9);
// An annual row sharing a year-end date must not hide that quarter from TTM.
const q4=["2025-03-31","2024-12-31","2024-09-30","2024-06-30"].map(d=>({statement:"income",period_type:"quarterly",basis,period_end:d,unit:"INR",currency:"INR",normalized_data:{metrics:{revenue:10}}}));
assert.equal(E.buildFinancials({company:payload.company,statements:[...payload.statements,...q4]}).revenue.value,40);
// Peer medians override target multiples only with at least three valid observations.
const peerCalc=E.calculate(f,150,{peMultiple:15,pbMultiple:2,peerMultiples:{pe:{value:12,count:4},pb:{value:3,count:2}}});
assert.equal(peerCalc.models.find(x=>x.id==="pe").value,108);
assert.equal(peerCalc.models.find(x=>x.id==="pe").inputs.peerMedianApplied,true);
assert.equal(peerCalc.models.find(x=>x.id==="pb").value,140);
assert.equal(peerCalc.models.find(x=>x.id==="pb").inputs.peerMedianApplied,false);
const confidence=E.confidence(payload,f,peerCalc,[],{count:5});
assert.ok(confidence.score>=0&&confidence.score<=100);
assert.equal(confidence.components.inputCoverage,100);
assert.equal(confidence.peerCount,5);
// Scorecard stays inconclusive without price history.
const card=E.scorecard(payload,f,E.calculate(f,150,{}),[]);
assert.equal(card.verdict,"Inconclusive");assert.equal(card.timing.score,null);
const up=Array.from({length:252},(_,i)=>({trading_date:new Date(Date.UTC(2026,0,1)-i*864e5).toISOString(),close:300-i*.5}));
assert.equal(E.scorecard(payload,f,E.calculate(f,150,{}),up).timing.score,10);

