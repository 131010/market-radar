import { server } from "@passwordless-id/webauthn";
/**
 * India Market Radar — private Groww portfolio API.
 *
 * Required Worker secrets:
 *   GROWW_API_KEY
 *   GROWW_API_SECRET
 *   PORTFOLIO_ACCESS_CODE
 *   SESSION_SIGNING_SECRET
 *
 * Browser access is protected by a user-entered passcode. The passcode is
 * exchanged for an 8-hour HMAC-signed session token; no credential is shipped
 * in the static site. Configure Cloudflare rate limiting on POST /session.
 */
const SITE_ORIGIN = "https://131010.github.io";
const BASE = "https://api.groww.in";
const DATA_URL = "https://131010.github.io/market-radar/data.json";
const UNIVERSE_URL = "https://raw.githubusercontent.com/131010/market-radar/main/universe.csv";
const SESSION_SECONDS = 8 * 60 * 60;
const PASSKEY_RP_ID = "131010.github.io";
const TOKEN_CACHE_SECONDS = 4 * 60 * 60;

function response(data, status = 200, origin = SITE_ORIGIN) {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "content-type": "application/json; charset=utf-8",
      "cache-control": "no-store",
      "access-control-allow-origin": origin,
      "access-control-allow-methods": "GET,POST,OPTIONS",
      "access-control-allow-headers": "content-type,authorization",
      "vary": "Origin"
    }
  });
}
function b64url(bytes) {
  let s = "";
  for (const b of new Uint8Array(bytes)) s += String.fromCharCode(b);
  return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
}
function fromB64url(s) {
  const raw = atob(s.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((s.length + 3) % 4));
  return Uint8Array.from(raw, c => c.charCodeAt(0));
}
async function hmacKey(secret) {
  return crypto.subtle.importKey("raw", new TextEncoder().encode(secret), {name:"HMAC",hash:"SHA-256"}, false, ["sign","verify"]);
}
async function issueSession(secret, authMethod = "passcode") {
  const now = Math.floor(Date.now()/1000);
  const head = b64url(new TextEncoder().encode(JSON.stringify({alg:"HS256",typ:"JWT"})));
  const body = b64url(new TextEncoder().encode(JSON.stringify({iat:now,exp:now+SESSION_SECONDS,iss:"market-radar-groww",amr:authMethod})));
  const input = head + "." + body;
  const sig = await crypto.subtle.sign("HMAC", await hmacKey(secret), new TextEncoder().encode(input));
  return input + "." + b64url(sig);
}
async function validSession(token, secret, requiredMethod) {
  try {
    const parts = token.split(".");
    if (parts.length !== 3) return false;
    const input = parts[0] + "." + parts[1];
    const key = await hmacKey(secret);
    const ok = await crypto.subtle.verify("HMAC", key, fromB64url(parts[2]), new TextEncoder().encode(input));
    if (!ok) return false;
    const payload = JSON.parse(new TextDecoder().decode(fromB64url(parts[1])));
    return payload.iss === "market-radar-groww" && payload.exp > Math.floor(Date.now()/1000) && (!requiredMethod || payload.amr === requiredMethod);
  } catch { return false; }
}
function safeEqual(a, b) {
  const x = new TextEncoder().encode(a), y = new TextEncoder().encode(b);
  let diff = x.length ^ y.length;
  for (let i=0;i<Math.max(x.length,y.length);i++) diff |= (x[i]||0) ^ (y[i]||0);
  return diff === 0;
}
function decodeBase32(input) {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  const clean = String(input || "").replace(/=+$/g, "").replace(/\\s+/g, "").toUpperCase();
  let bits = 0, value = 0;
  const out = [];
  for (const ch of clean) {
    const n = alphabet.indexOf(ch);
    if (n < 0) throw new Error("GROWW_TOTP_SECRET must be a valid Base32 secret.");
    value = (value << 5) | n;
    bits += 5;
    if (bits >= 8) {
      out.push((value >>> (bits - 8)) & 255);
      bits -= 8;
    }
  }
  if (!out.length) throw new Error("GROWW_TOTP_SECRET is empty or invalid.");
  return new Uint8Array(out);
}
async function generateTotp(secret) {
  const key = await crypto.subtle.importKey("raw", decodeBase32(secret), {name:"HMAC",hash:"SHA-1"}, false, ["sign"]);
  const counter = Math.floor(Date.now() / 30000);
  const msg = new Uint8Array(8);
  let n = counter;
  for (let i = 7; i >= 0; i--) { msg[i] = n & 255; n = Math.floor(n / 256); }
  const mac = new Uint8Array(await crypto.subtle.sign("HMAC", key, msg));
  const offset = mac[mac.length - 1] & 15;
  const binary = ((mac[offset] & 127) << 24) | ((mac[offset + 1] & 255) << 16) |
    ((mac[offset + 2] & 255) << 8) | (mac[offset + 3] & 255);
  return String(binary % 1000000).padStart(6, "0");
}
async function requestGrowwToken(env, mode) {
  let headers, payload;
  if (mode === "totp") {
    headers = {"Authorization":"Bearer " + env.GROWW_TOTP_TOKEN,"Content-Type":"application/json","Accept":"application/json","X-API-VERSION":"1.0"};
    payload = {key_type:"totp",totp:await generateTotp(env.GROWW_TOTP_SECRET)};
  } else {
    const timestamp = String(Math.floor(Date.now() / 1000));
    const checksumBytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(env.GROWW_API_SECRET + timestamp));
    const checksum = Array.from(new Uint8Array(checksumBytes), b => b.toString(16).padStart(2,"0")).join("");
    headers = {"Authorization":"Bearer " + env.GROWW_API_KEY,"Content-Type":"application/json","Accept":"application/json","X-API-VERSION":"1.0"};
    payload = {key_type:"approval",checksum,timestamp};
  }
  const res = await fetch(BASE + "/v1/token/api/access", {method:"POST",headers,body:JSON.stringify(payload)});
  const body = await res.json().catch(()=>({}));
  const token = body.access_token || body.token || body.data?.access_token || body.payload?.token;
  if (!res.ok || !token) {
    const upstreamError = body.error;
    const detail = (typeof upstreamError === "string" && upstreamError) ||
      upstreamError?.message || body.message || body.msg ||
      (upstreamError && JSON.stringify(upstreamError)) ||
      (body.status === "FAILURE" ? "Groww rejected the " + mode + " authentication request." : "No access token returned.");
    const code = upstreamError?.code || body.code;
    throw new Error("Groww " + mode + " token request failed (" + res.status + ")" + (code ? " [" + code + "]" : "") + ": " + detail);
  }
  return token;
}
async function growwToken(env) {
  // Prefer TOTP when configured; retain approval authentication as rollback.
  const hasTotp = Boolean(env.GROWW_TOTP_TOKEN && env.GROWW_TOTP_SECRET);
  const modes = hasTotp ? ["totp","approval"] : ["approval"];
  const ist = new Date(Date.now() + 330 * 60 * 1000);
  const dateWindow = ist.toISOString().slice(0,10) + "-" + (ist.getUTCHours() >= 6 ? "post6" : "pre6");
  const cache = caches.default;

  let token, lastError;
  for (const mode of modes) {
    const cacheKey = new Request("https://portfolio-token-cache.internal/" + dateWindow + "-" + mode);
    const hit = await cache.match(cacheKey);
    if (hit) return await hit.json();
    try {
      token = await requestGrowwToken(env, mode);
      
      // Groww invalidates API tokens at 06:00 IST. Do not cache across that boundary.
      const istNow = new Date(Date.now() + 330 * 60 * 1000);
      const nextSix = new Date(Date.UTC(istNow.getUTCFullYear(), istNow.getUTCMonth(), istNow.getUTCDate(), 6, 0, 0));
      if (istNow.getUTCHours() >= 6) nextSix.setUTCDate(nextSix.getUTCDate() + 1);
      const secondsToBoundary = Math.max(1, Math.floor((nextSix.getTime() - istNow.getTime()) / 1000) - 60);
      const ttl = Math.min(TOKEN_CACHE_SECONDS, secondsToBoundary);
      await cache.put(cacheKey, new Response(JSON.stringify({access_token:token,auth_method:mode}), {
        headers:{"content-type":"application/json","cache-control":"public, max-age="+ttl}
      }));
      return {access_token:token,auth_method:mode};
    } catch (e) {
      lastError = e;
      // If TOTP is rejected, try the existing approval flow once as a safe fallback.
      if (mode !== "totp") break;
    }
  }
  throw lastError || new Error("Groww authentication failed.");
}
async function getJson(url, headers = {}) {
  const res = await fetch(url, {headers});
  if (!res.ok) throw new Error("Upstream request failed ("+res.status+"): "+url);
  return res.json();
}
function parseCsvLine(line) {
  // RFC-4180-compatible parser: company names can contain commas and quotes.
  const fields = [];
  let value = "", quoted = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (ch === '"') {
      if (quoted && line[i + 1] === '"') { value += '"'; i++; }
      else quoted = !quoted;
    } else if (ch === "," && !quoted) {
      fields.push(value.trim()); value = "";
    } else value += ch;
  }
  fields.push(value.trim());
  return fields;
}
async function passkeyStore(env,path,method="GET",body){
  if(!env.PASSKEY_STORE)throw new Error("Passkey storage is not configured.");
  const stub=env.PASSKEY_STORE.get(env.PASSKEY_STORE.idFromName("portfolio-owner"));
  const init={method,headers:{"content-type":"application/json"}};
  if(body!==undefined)init.body=JSON.stringify(body);
  const r=await stub.fetch("https://passkey-store.internal"+path,init);
  const data=await r.json().catch(()=>({}));
  if(!r.ok)throw new Error(data.error||"Passkey storage request failed.");
  return data;
}
async function readPasskey(env){const d=await passkeyStore(env,"/credential");return d.credential||null;}
async function readPortfolioCache(env){const d=await passkeyStore(env,"/portfolio-cache");return d.portfolio||null;}
async function writePortfolioCache(env,portfolio){
  portfolio.refreshed_at=new Date().toISOString();
  await passkeyStore(env,"/portfolio-cache","POST",portfolio);
  return portfolio;
}
async function storeChallenge(env,purpose,challenge){await passkeyStore(env,"/challenge","POST",{purpose,challenge,expiresAt:Date.now()+300000});}
async function consumeChallenge(env,purpose){const d=await passkeyStore(env,"/consume","POST",{purpose});if(!d.challenge)throw new Error("Passkey challenge expired or already used.");return d.challenge;}
function bearer(request){return (request.headers.get("Authorization")||"").replace(/^Bearer\s+/i,"");}
async function requireSession(request,env,method){return Boolean(env.SESSION_SIGNING_SECRET&&await validSession(bearer(request),env.SESSION_SIGNING_SECRET,method));}
async function isRateLimited(request,env,scope){
  const ip=request.headers.get("CF-Connecting-IP")||"unknown";
  const result=await passkeyStore(env,"/rate-limit","POST",{key:scope+":"+ip,limit:5,windowMs:60000});
  return !result.allowed;
}

async function buildPortfolio(env) {
  const growwAuth = await growwToken(env);
  const token = growwAuth.access_token;
  const [holdingsPayload, data, csvText] = await Promise.all([
    getJson(BASE + "/v1/holdings/user", {"Authorization":"Bearer "+token,"X-API-VERSION":"1.0","Accept":"application/json"}),
    getJson(DATA_URL + "?portfolio_refresh=" + Date.now(), {"Accept":"application/json","Cache-Control":"no-cache"}),
    (async()=>{const r=await fetch(UNIVERSE_URL);if(!r.ok)throw new Error("Could not load NSE symbol/ISIN master.");return r.text();})()
  ]);
  if (holdingsPayload?.status === "FAILURE") {
    const detail = holdingsPayload.error?.message || holdingsPayload.error?.code || "Groww returned FAILURE for the holdings request.";
    throw new Error("Groww holdings API failed: " + detail);
  }
  // Groww's documented REST response nests the array at payload.holdings.
  // Retain fallbacks for older/alternate response shapes.
  const holdings = Array.isArray(holdingsPayload?.payload?.holdings) ? holdingsPayload.payload.holdings :
    Array.isArray(holdingsPayload?.holdings) ? holdingsPayload.holdings :
    Array.isArray(holdingsPayload?.data?.holdings) ? holdingsPayload.data.holdings :
    Array.isArray(holdingsPayload?.data) ? holdingsPayload.data :
    Array.isArray(holdingsPayload) ? holdingsPayload : null;
  if (!Array.isArray(holdings)) throw new Error("Unexpected Groww holdings response format; expected payload.holdings array.");
  const lines = csvText.trim().split(/\r?\n/);
  const header = parseCsvLine(lines.shift());
  const isinIdx = header.indexOf("ISIN NUMBER"), symbolIdx = header.indexOf("SYMBOL");
  const isinMap = new Map();
  for (const line of lines) {
    const row = parseCsvLine(line);
    if (row[isinIdx] && row[symbolIdx]) isinMap.set(row[isinIdx].toUpperCase(), row[symbolIdx].toUpperCase());
  }
  const breadth = data.market?.breadth || {};
  const prices = new Map((breadth.stocks || []).map(x=>[String(x.symbol).toUpperCase(),x]));
  const rows = [];
  let unmapped = 0, unpriced = 0;
  for (const h of holdings) {
    const isin = String(h.isin || "").toUpperCase();
    const symbol = isinMap.get(isin) || String(h.trading_symbol || "").toUpperCase();
    const qty = Number(h.quantity || 0);
    const avg = Number(h.average_price || 0);
    if (!symbol || !Number.isFinite(qty) || qty <= 0 || !Number.isFinite(avg) || avg < 0) continue;
    const p = prices.get(symbol);
    if (!isinMap.has(isin) && !h.trading_symbol) unmapped++;
    if (!p || !(Number(p.price)>0) || !(Number(p.previous_close)>0)) { unpriced++; rows.push({symbol,quantity:qty,average_price:avg,invested:qty*avg,current_value:null,day_change:null,day_change_pct:null,price_as_of:null}); continue; }
    const invested = qty*avg, current = qty*Number(p.price), previous = qty*Number(p.previous_close);
    rows.push({
      symbol, quantity:qty, average_price:avg,
      invested:Number(invested.toFixed(2)), current_value:Number(current.toFixed(2)),
      day_change:Number((current-previous).toFixed(2)),
      day_change_pct:Number(((current/previous-1)*100).toFixed(2)),
      price_as_of:p.as_of
    });
  }
  const valued = rows.filter(x=>x.current_value !== null);
  const invested = rows.reduce((a,x)=>a+x.invested,0);
  const current = valued.reduce((a,x)=>a+x.current_value,0);
  const day = valued.reduce((a,x)=>a+x.day_change,0);
  const previous = current-day;
  const latestDates = [...new Set(valued.map(x=>x.price_as_of).filter(Boolean))];
  const complete = unpriced === 0 && valued.length === rows.length;
  return {
    status: unpriced ? "partial" : "ok",
    source:"Groww holdings + NSE official bhavcopy",
    auth_method:growwAuth.auth_method,
    market_as_of:latestDates.sort().at(-1) || breadth.as_of || null,
    source_market_as_of:breadth.as_of || null,
    holdings_count:rows.length, valued_count:valued.length,
    invested:Number(invested.toFixed(2)), current_value:complete?Number(current.toFixed(2)):null,
    overall_return:complete?Number((current-invested).toFixed(2)):null,
    overall_return_pct:complete && invested ? Number(((current/invested-1)*100).toFixed(2)) : null,
    day_change:complete?Number(day.toFixed(2)):null,
    day_change_pct:complete && previous ? Number((day/previous*100).toFixed(2)) : null,
    unpriced_count:unpriced, unmapped_count:unmapped,
    rows
  };
}
export class PortfolioPasskeyStore {
  constructor(state){this.state=state;}
  async fetch(request){
    const url=new URL(request.url);
    if(url.pathname==="/credential"&&request.method==="GET")return Response.json({credential:await this.state.storage.get("credential")||null});
    if(url.pathname==="/portfolio-cache"&&request.method==="GET")return Response.json({portfolio:await this.state.storage.get("portfolio_cache")||null});
    if(url.pathname==="/portfolio-cache"&&request.method==="POST"){
      const b=await request.json();
      if(!b||typeof b!=="object"||!b.refreshed_at||!Array.isArray(b.rows))return Response.json({error:"Invalid portfolio snapshot."},{status:400});
      await this.state.storage.put("portfolio_cache",b);
      return Response.json({ok:true,refreshed_at:b.refreshed_at});
    }
    if(url.pathname==="/credential"&&request.method==="POST"){
      const b=await request.json();if(!b.credential?.id||!b.credential?.publicKey||!b.credential?.algorithm)return Response.json({error:"Invalid credential record."},{status:400});
      await this.state.storage.put("credential",b.credential);return Response.json({ok:true});
    }
    if(url.pathname==="/credential"&&request.method==="DELETE"){await this.state.storage.delete("credential");await this.state.storage.delete("challenge");return Response.json({ok:true});}
    if(url.pathname==="/challenge"&&request.method==="POST"){
      const b=await request.json();if(!["register","authenticate"].includes(b.purpose)||!b.challenge||!Number.isFinite(b.expiresAt))return Response.json({error:"Invalid challenge."},{status:400});
      await this.state.storage.put("challenge",{purpose:b.purpose,challenge:b.challenge,expiresAt:b.expiresAt});return Response.json({ok:true});
    }
    if(url.pathname==="/rate-limit"&&request.method==="POST"){
      const b=await request.json();
      if(!b.key||!Number.isFinite(b.limit)||!Number.isFinite(b.windowMs))return Response.json({error:"Invalid rate-limit request."},{status:400});
      const key="rate:"+String(b.key).slice(0,180),now=Date.now();
      let bucket=await this.state.storage.get(key);
      if(!bucket||bucket.resetAt<=now)bucket={count:0,resetAt:now+b.windowMs};
      bucket.count+=1;await this.state.storage.put(key,bucket);
      return Response.json({allowed:bucket.count<=b.limit,remaining:Math.max(0,b.limit-bucket.count),resetAt:bucket.resetAt});
    }
    if(url.pathname==="/consume"&&request.method==="POST"){
      const b=await request.json(),saved=await this.state.storage.get("challenge");await this.state.storage.delete("challenge");
      if(!saved||saved.purpose!==b.purpose||saved.expiresAt<Date.now())return Response.json({error:"Challenge expired or unavailable."},{status:410});
      return Response.json({challenge:saved.challenge});
    }
    return Response.json({error:"Not found"},{status:404});
  }
}

export default {
  async scheduled(controller, env, ctx) {
    try {
      const portfolio=await buildPortfolio(env);
      await writePortfolioCache(env,portfolio);
      console.log("Scheduled Groww portfolio refresh succeeded",portfolio.refreshed_at,portfolio.market_as_of,portfolio.holdings_count);
    } catch(error) {
      console.error("Scheduled Groww portfolio refresh failed",String(error&&error.message||error));
      throw error;
    }
  },
  async fetch(request, env) {
    const url = new URL(request.url);
    const origin = request.headers.get("Origin") || "";
    if (origin && origin !== SITE_ORIGIN) return response({error:"Origin not allowed"},403,"null");
    if (request.method === "OPTIONS") return new Response(null,{status:204,headers:{
      "access-control-allow-origin":SITE_ORIGIN,"access-control-allow-methods":"GET,POST,OPTIONS",
      "access-control-allow-headers":"content-type,authorization","access-control-max-age":"86400","vary":"Origin"
    }});
    if (url.pathname === "/health" && request.method === "GET") {
      try {
        const cached = await readPortfolioCache(env);
        const published = await getJson(DATA_URL + "?portfolio_health=" + Date.now(), {"Accept":"application/json","Cache-Control":"no-cache"});
        const expected = published.market?.breadth?.as_of || null;
        const cachedAsOf = cached?.source_market_as_of || cached?.market_as_of || null;
        return response({
          ok: true, service: "market-radar-groww-portfolio",
          cache_present: Boolean(cached), portfolio_status: cached?.status || "missing",
          source_market_as_of: cachedAsOf, expected_market_as_of: expected,
          refreshed_at: cached?.refreshed_at || null, unpriced_count: cached?.unpriced_count ?? null,
          stale: Boolean(expected && (!cachedAsOf || cachedAsOf < expected))
        });
      } catch (e) {
        return response({ok:false,service:"market-radar-groww-portfolio",error:String(e.message||e)},503);
      }
    }
    if(url.pathname==="/passkey/status"&&request.method==="GET"){
      try{return response({enrolled:Boolean(await readPasskey(env))});}
      catch(e){return response({error:String(e.message||e)},503);}
    }
    if(url.pathname==="/session"&&request.method==="POST"){
      if(await isRateLimited(request,env,"session"))return response({error:"Too many attempts. Wait one minute and try again."},429);
      let body={};try{body=await request.json();}catch{}
      if(!env.PORTFOLIO_ACCESS_CODE||!env.SESSION_SIGNING_SECRET)return response({error:"Worker secrets are not configured."},503);
      if(await readPasskey(env))return response({error:"A passkey is enrolled. Use biometric unlock or recovery."},403);
      if(!safeEqual(String(body.passcode||""),env.PORTFOLIO_ACCESS_CODE))return response({error:"Invalid passcode."},401);
      return response({token:await issueSession(env.SESSION_SIGNING_SECRET,"passcode"),expires_in:SESSION_SECONDS,passkey_enrolled:false});
    }
    if(url.pathname==="/passkey/register/options"&&request.method==="POST"){
      if(await isRateLimited(request,env,"register-options"))return response({error:"Too many attempts. Wait one minute and try again."},429);
      if(!await requireSession(request,env,"passcode"))return response({error:"Initial passcode authentication required."},401);
      if(await readPasskey(env))return response({error:"A passkey is already enrolled."},409);
      const challenge=server.randomChallenge();await storeChallenge(env,"register",challenge);
      return response({challenge,rpId:PASSKEY_RP_ID,userId:b64url(new TextEncoder().encode("market-radar-owner"))});
    }
    if(url.pathname==="/passkey/register/verify"&&request.method==="POST"){
      if(await isRateLimited(request,env,"register-verify"))return response({error:"Too many attempts. Wait one minute and try again."},429);
      if(!await requireSession(request,env,"passcode"))return response({error:"Initial passcode authentication required."},401);
      if(await readPasskey(env))return response({error:"A passkey is already enrolled."},409);
      try{
        const body=await request.json(),challenge=await consumeChallenge(env,"register");
        const result=await server.verifyRegistration(body.credential,{challenge,origin:SITE_ORIGIN,domain:PASSKEY_RP_ID,userVerified:true});
        const credential={id:result.credential.id,publicKey:result.credential.publicKey,algorithm:result.credential.algorithm,transports:result.credential.transports||[],counter:result.authenticator.counter||0};
        await passkeyStore(env,"/credential","POST",{credential});
        return response({ok:true,token:await issueSession(env.SESSION_SIGNING_SECRET,"passkey"),expires_in:SESSION_SECONDS});
      }catch(e){return response({error:"Passkey registration failed: "+String(e.message||e)},400);}
    }
    if(url.pathname==="/passkey/auth/options"&&request.method==="POST"){
      if(await isRateLimited(request,env,"auth-options"))return response({error:"Too many attempts. Wait one minute and try again."},429);
      const credential=await readPasskey(env);if(!credential)return response({error:"No passkey is enrolled yet."},404);
      const challenge=server.randomChallenge();await storeChallenge(env,"authenticate",challenge);
      return response({challenge,rpId:PASSKEY_RP_ID,credentialId:credential.id});
    }
    if(url.pathname==="/passkey/auth/verify"&&request.method==="POST"){
      if(await isRateLimited(request,env,"auth-verify"))return response({error:"Too many attempts. Wait one minute and try again."},429);
      try{
        const body=await request.json(),challenge=await consumeChallenge(env,"authenticate"),credential=await readPasskey(env);
        if(!credential)return response({error:"No passkey is enrolled."},404);
        const result=await server.verifyAuthentication(body.credential,credential,{challenge,origin:SITE_ORIGIN,domain:PASSKEY_RP_ID,userVerified:true,counter:credential.counter||0});
        await passkeyStore(env,"/credential","POST",{credential:{...credential,counter:result.counter}});
        return response({ok:true,token:await issueSession(env.SESSION_SIGNING_SECRET,"passkey"),expires_in:SESSION_SECONDS});
      }catch(e){return response({error:"Passkey authentication failed: "+String(e.message||e)},401);}
    }
    if(url.pathname==="/passkey/recover"&&request.method==="POST"){
      if(await isRateLimited(request,env,"recovery"))return response({error:"Too many attempts. Wait one minute and try again."},429);
      let body={};try{body=await request.json();}catch{}
      if(!env.PORTFOLIO_ACCESS_CODE||!env.SESSION_SIGNING_SECRET)return response({error:"Recovery is not configured."},503);
      if(!safeEqual(String(body.passcode||""),env.PORTFOLIO_ACCESS_CODE))return response({error:"Invalid recovery code."},401);
      await passkeyStore(env,"/credential","DELETE");
      return response({ok:true,token:await issueSession(env.SESSION_SIGNING_SECRET,"passcode"),expires_in:SESSION_SECONDS,passkey_enrolled:false});
    }
    if(url.pathname==="/portfolio"&&request.method==="GET"){
      const credential=await readPasskey(env),requiredMethod=credential?"passkey":"passcode";
      if(!env.SESSION_SIGNING_SECRET||!await validSession(bearer(request),env.SESSION_SIGNING_SECRET,requiredMethod))return response({error:"Authentication required."},401);
      try{
        if(url.searchParams.get("refresh")==="1")return response(await writePortfolioCache(env,await buildPortfolio(env)));
        let cached=await readPortfolioCache(env);
        // The Groww snapshot is a separate cache from data.json. Rebuild it
        // automatically when a newer official NSE session has been published.
        const published=await getJson(DATA_URL + "?portfolio_freshness=" + Date.now(), {"Accept":"application/json","Cache-Control":"no-cache"});
        const publishedAsOf=published.market?.breadth?.as_of || null;
        const cachedSourceAsOf=cached?.source_market_as_of || cached?.market_as_of || null;
        if(!cached || (publishedAsOf && (!cachedSourceAsOf || cachedSourceAsOf < publishedAsOf))) {
          cached=await writePortfolioCache(env,await buildPortfolio(env));
        }
        return response(cached);
      }catch(e){return response({error:String(e.message||e)},502);}
    }
    return response({error:"Not found"},404);
  }
};
