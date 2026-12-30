/**
 * India Market Radar — full-market news ingestion worker.
 * Deploy verification marker: Worker-native RSS parser is active.
 * Deploy verification marker: Supabase financial payload includes canonical normalised data.
 * Deploy verification marker: symbol-specific full-market news lookup is enabled.
 * Deploy verification marker: live valuation endpoints are included in deployment smoke tests.
 *
 * Primary coverage:
 *   - NSE market-wide corporate announcements RSS
 *   - BSE market-wide corporate announcements RSS
 *   - PIB and RBI official updates
 *
 * Optional RSS_FEEDS binding (JSON array) adds supplementary feeds such as
 * Yahoo Finance symbol feeds. Those supplements do NOT define the company
 * universe; NSE/BSE market-wide feeds are the all-listed-company backbone.
 *
 * Required Worker bindings/secrets:
 *   SUPABASE_URL (optional; built-in project URL fallback)
 *   SUPABASE_SERVICE_ROLE_KEY (secret; never expose to the browser)
 *   RSS_FEEDS (optional Text JSON array)
 */
const USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36";
// Generic NSE page used when an announcement has no document link of its own (e.g. mutual fund NAV declarations).
const NSE_GENERIC_LINK = "https://www.nseindia.com/companies-listing/corporate-filings-announcements";
// Per-run insert budget: keeps a run well inside Cloudflare's subrequest limit even if a feed returns thousands of items.
const MAX_ROWS_PER_RUN = 1500;
const INSERT_BATCH_SIZE = 500;
const SUPABASE_URL_FALLBACK = "https://ymuhvwpvzuvifpkitshl.supabase.co";

function getSupabaseUrl(env) {
  const url = env.SUPABASE_URL || SUPABASE_URL_FALLBACK;
  return url.endsWith("/") ? url.slice(0, -1) : url;
}

const DEFAULT_FEEDS = [
  { name: "NSE — All-company announcements", url: "https://nsearchives.nseindia.com/content/RSS/Online_announcements.xml", fallbackUrls: ["https://archives.nseindia.com/content/RSS/Online_announcements.xml"] },
  { name: "BSE — All-company announcements", url: "https://www.bseindia.com/data/xml/announcements.xml" },
  { name: "PIB — Government press releases", url: "https://www.pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=3&reg=3", fallbackUrls: ["https://www.pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=3&reg=48", "https://pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=1"] },
  { name: "RBI — Press releases", url: "https://rbi.org.in/pressreleases_rss.xml" },
  { name: "RBI — Notifications", url: "https://rbi.org.in/notifications_rss.xml" },
  { name: "RBI — Speeches", url: "https://rbi.org.in/speeches_rss.xml" },
  { name: "RBI — Publications", url: "https://rbi.org.in/Publication_rss.xml" },
  // Yahoo Finance symbol feeds are supplementary only; NSE/BSE feeds above
  // remain the market-wide source for all listed-company announcements.
  { name: "Yahoo Finance — NIFTY 50", url: "https://feeds.finance.yahoo.com/rss/2.0/headline?s=%5ENSEI&region=IN&lang=en-IN", fallbackUrls: ["https://query1.finance.yahoo.com/v1/finance/search?q=%5ENSEI&quotesCount=0&newsCount=20&region=IN&lang=en-IN"], fallbackSourceName: "Yahoo Finance Search API — NIFTY 50", maxAgeDays: 7 },
  { name: "Yahoo Finance — BSE Sensex", url: "https://feeds.finance.yahoo.com/rss/2.0/headline?s=%5EBSESN&region=IN&lang=en-IN", fallbackUrls: ["https://query1.finance.yahoo.com/v1/finance/search?q=%5EBSESN&quotesCount=0&newsCount=20&region=IN&lang=en-IN"], fallbackSourceName: "Yahoo Finance Search API — BSE Sensex", maxAgeDays: 7 },
  { name: "Yahoo Finance — Bank Nifty", url: "https://feeds.finance.yahoo.com/rss/2.0/headline?s=%5ENSEBANK&region=IN&lang=en-IN", fallbackUrls: ["https://query1.finance.yahoo.com/v1/finance/search?q=%5ENSEBANK&quotesCount=0&newsCount=20&region=IN&lang=en-IN"], fallbackSourceName: "Yahoo Finance Search API — Bank Nifty", maxAgeDays: 7 },
  { name: "Yahoo Finance — Reliance", url: "https://feeds.finance.yahoo.com/rss/2.0/headline?s=RELIANCE.NS&region=IN&lang=en-IN", fallbackUrls: ["https://query1.finance.yahoo.com/v1/finance/search?q=RELIANCE.NS&quotesCount=0&newsCount=20&region=IN&lang=en-IN"], fallbackSourceName: "Yahoo Finance Search API — Reliance", maxAgeDays: 7 },
  { name: "Yahoo Finance — HDFC Bank", url: "https://feeds.finance.yahoo.com/rss/2.0/headline?s=HDFCBANK.NS&region=IN&lang=en-IN", fallbackUrls: ["https://query1.finance.yahoo.com/v1/finance/search?q=HDFCBANK.NS&quotesCount=0&newsCount=20&region=IN&lang=en-IN"], fallbackSourceName: "Yahoo Finance Search API — HDFC Bank", maxAgeDays: 7 },
  { name: "Yahoo Finance — ICICI Bank", url: "https://feeds.finance.yahoo.com/rss/2.0/headline?s=ICICIBANK.NS&region=IN&lang=en-IN", fallbackUrls: ["https://query1.finance.yahoo.com/v1/finance/search?q=ICICIBANK.NS&quotesCount=0&newsCount=20&region=IN&lang=en-IN"], fallbackSourceName: "Yahoo Finance Search API — ICICI Bank", maxAgeDays: 7 },
  { name: "Yahoo Finance — Infosys", url: "https://feeds.finance.yahoo.com/rss/2.0/headline?s=INFY.NS&region=IN&lang=en-IN", fallbackUrls: ["https://query1.finance.yahoo.com/v1/finance/search?q=INFY.NS&quotesCount=0&newsCount=20&region=IN&lang=en-IN"], fallbackSourceName: "Yahoo Finance Search API — Infosys", maxAgeDays: 7 },
  { name: "Yahoo Finance — TCS", url: "https://feeds.finance.yahoo.com/rss/2.0/headline?s=TCS.NS&region=IN&lang=en-IN", fallbackUrls: ["https://query1.finance.yahoo.com/v1/finance/search?q=TCS.NS&quotesCount=0&newsCount=20&region=IN&lang=en-IN"], fallbackSourceName: "Yahoo Finance Search API — TCS", maxAgeDays: 7 },
  { name: "Yahoo Finance — SBI", url: "https://feeds.finance.yahoo.com/rss/2.0/headline?s=SBIN.NS&region=IN&lang=en-IN", fallbackUrls: ["https://query1.finance.yahoo.com/v1/finance/search?q=SBIN.NS&quotesCount=0&newsCount=20&region=IN&lang=en-IN"], fallbackSourceName: "Yahoo Finance Search API — SBI", maxAgeDays: 7 },
  { name: "Yahoo Finance — L&T", url: "https://feeds.finance.yahoo.com/rss/2.0/headline?s=LT.NS&region=IN&lang=en-IN", fallbackUrls: ["https://query1.finance.yahoo.com/v1/finance/search?q=LT.NS&quotesCount=0&newsCount=20&region=IN&lang=en-IN"], fallbackSourceName: "Yahoo Finance Search API — L&T", maxAgeDays: 7 }
];

// RSS parser compatibility fix (kept Worker-native; no DOMParser dependency).
// Cloudflare Workers do not provide the browser DOMParser API. Parse the
// small RSS/Atom subset we need using XML tag boundaries instead.
function decodeXml(value) {
  return value
    .replace(/<!\[CDATA\[([\s\S]*?)\]\]>/g, "$1")
    .replace(/<[^>]*>/g, "")
    .replace(/&#(x[0-9a-f]+|[0-9]+);/gi, (_, code) => {
      const n = code[0].toLowerCase() === "x"
        ? parseInt(code.slice(1), 16) : parseInt(code, 10);
      return Number.isFinite(n) && n >= 0 && n <= 0x10ffff
        ? String.fromCodePoint(n) : "";
    })
    .replace(/&quot;/g, '"')
    .replace(/&apos;/g, "'")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&nbsp;/g, " ")
    .replace(/&amp;/g, "&")
    .trim();
}

function tagText(xml, tagName) {
  const match = xml.match(new RegExp(
    "<(?:[\\w.-]+:)?" + tagName + "\\b[^>]*>([\\s\\S]*?)<\\/(?:[\\w.-]+:)?" + tagName + "\\s*>", "i"
  ));
  return match ? decodeXml(match[1]) : "";
}
// NSE/BSE/PIB/RBI often publish Indian local times without a timezone.
const MONTHS = { jan: 0, feb: 1, mar: 2, apr: 3, may: 4, jun: 5, jul: 6, aug: 7, sep: 8, oct: 9, nov: 10, dec: 11 };
// "07 Dec 2026 10:15 AM", "07-Dec-2026 10:15:30", "07/12/2026 10:15": Indian local time, returned as UTC ms.
function parseLooseIstDate(s) {
  const time = String.raw`(?:[ ,T]+(\d{1,2}):(\d{2})(?::(\d{2}))?\s*([AaPp][Mm])?)?$`;
  let day, mon, year, m = s.match(new RegExp(String.raw`^(\d{1,2})[ \-/]([A-Za-z]{3})[a-z]*[ \-/,]+(\d{4})` + time));
  if (m) { day = +m[1]; mon = MONTHS[m[2].toLowerCase()]; year = +m[3]; }
  else {
    m = s.match(new RegExp(String.raw`^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})` + time));
    if (!m) return null;
    day = +m[1]; mon = +m[2] - 1; year = +m[3];
  }
  if (mon === undefined || mon < 0 || mon > 11 || day < 1 || day > 31) return null;
  let hh = +(m[4] || 0); const mm = +(m[5] || 0), ss = +(m[6] || 0);
  if (m[7]) { const pm = /p/i.test(m[7]); if (hh < 1 || hh > 12) return null; if (hh === 12) hh = pm ? 12 : 0; else if (pm) hh += 12; }
  if (hh > 23 || mm > 59 || ss > 59) return null;
  const check = new Date(Date.UTC(year, mon, day));
  if (check.getUTCFullYear() !== year || check.getUTCMonth() !== mon || check.getUTCDate() !== day) return null;
  return Date.UTC(year, mon, day, hh, mm, ss) - 330 * 60 * 1000;
}

function parsePubDate(raw, sourceName, now) {
  const s = String(raw).trim();
  const hasZone = /(?:GMT|UTC|Z|[+-][0-9]{2}:?[0-9]{2})$/i.test(s);
  const indian = /^(NSE|BSE|PIB|RBI)/i.test(sourceName);
  const iso = /^\d{4}-\d{2}-\d{2}T/.test(s);
  // Day-first numeric dates (07/12/2026 = 7 December) must not reach Date.parse, which reads them month-first.
  if (indian && /^\d{1,2}[/.-]\d{1,2}[/.-]\d{4}/.test(s)) {
    const dayFirst = parseLooseIstDate(s);
    return dayFirst === null ? null : new Date(dayFirst);
  }
  let ms = hasZone ? Date.parse(s) : Date.parse(iso ? s + "Z" : s + " GMT");
  if (Number.isNaN(ms)) {
    const loose = indian ? parseLooseIstDate(s) : null;
    return loose === null ? null : new Date(loose);
  }
  const IST = 330 * 60 * 1000;
  if (indian && (!hasZone || ms > (now || Date.now()) + 10 * 60 * 1000)) ms -= IST;
  return new Date(ms);
}

// When <link> is empty: a URL guid, an enclosure, or (exchange feeds only) a URL on the exchange's own domain inside the item.
function fallbackLink(node, sourceName) {
  const guid = tagText(node, "guid");
  if (/^https?:\/\//i.test(guid)) return guid;
  const enc = node.match(/<(?:[\w.-]+:)?enclosure\b[^>]*\burl\s*=\s*(["'])(.*?)\1/i);
  if (enc) return decodeXml(enc[2]);
  const suffix = /^NSE/i.test(sourceName) ? "nseindia.com" : /^BSE/i.test(sourceName) ? "bseindia.com" : null;
  if (!suffix) return "";
  for (const raw of node.match(/https?:\/\/[^\s"'< >\]]+/gi) || []) {
    try {
      const url = decodeXml(raw);
      const host = new URL(url).hostname.toLowerCase();
      if (host === suffix || host.endsWith("." + suffix)) return url;
    } catch { /* ignore malformed URLs */ }
  }
  return "";
}

// Short single-line description for official feeds only (NSE, BSE, PIB, RBI); null when empty or just the title.
function summaryOf(text, title) {
  const t = String(text || "").replace(/\s+/g, " ").trim().slice(0, 600);
  return t && t !== String(title || "").trim() ? t : null;
}

function parseFeedDetailed(xmlText, sourceName, now = Date.now()) {
  if (!/<(?:[\w.-]+:)?(?:rss|feed|RDF)\b/i.test(xmlText) &&
      !/<(?:[\w.-]+:)?(?:item|entry)\b/i.test(xmlText)) {
    throw new Error("Feed response does not look like RSS or Atom XML");
  }
  const nodes = xmlText.match(/<(?:[\w.-]+:)?(?:item|entry)\b[^>]*>[\s\S]*?<\/(?:[\w.-]+:)?(?:item|entry)\s*>/gi) || [];
  const skipped = { no_title: 0, no_link: 0, no_date: 0, link_fallback_used: 0, linkless_accepted: 0, date_first_seen: 0 };
  const official = /^(NSE|BSE|PIB|RBI)/i.test(sourceName);
  let rejectedSample = null;
  const reject = (reason, node) => { skipped[reason]++; if (!rejectedSample) rejectedSample = reason + ": " + snippetOf(node, 420); };
  const items = [];
  for (const node of nodes) {
    const title = tagText(node, "title");
    const published = tagText(node, "pubDate") || tagText(node, "published") ||
      tagText(node, "updated") || tagText(node, "date");
    let link = tagText(node, "link");
    if (!link) {
      const linkTag = node.match(/<(?:[\w.-]+:)?link\b([^>]*)\/?\s*>/i);
      if (linkTag) {
        const href = linkTag[1].match(/\bhref\s*=\s*(["'])(.*?)\1/i);
        if (href) link = decodeXml(href[2]);
      }
    }
    if (!link.trim()) {
      const fallback = fallbackLink(node, sourceName);
      if (fallback) { link = fallback; skipped.link_fallback_used++; }
    }
    // NSE publishes real announcements (e.g. NAV declarations) with no document link; keep them under a generic NSE link.
    let linkless = false;
    if (!link.trim() && title.trim() && /^NSE/i.test(sourceName)) {
      link = NSE_GENERIC_LINK;
      linkless = true;
      skipped.linkless_accepted++;
    }
    let date = published ? parsePubDate(published, sourceName) : null;
    let dateSource = "feed";
    // PIB items carry no date at all. Use the time we first see them and label it as such; never invent a publish time.
    if (!published && /^PIB/i.test(sourceName)) {
      date = new Date(now);
      dateSource = "first_seen";
      skipped.date_first_seen++;
    }
    if (!title.trim()) { reject("no_title", node); continue; }
    if (!link.trim()) { reject("no_link", node); continue; }
    if (!date || Number.isNaN(date.getTime())) { reject("no_date", node); continue; }
    items.push({
      title, source: sourceName.slice(0, 120), source_url: link.trim().slice(0, 2000), published_at: date.toISOString(),
      summary: official ? summaryOf(tagText(node, "description"), title) : null, date_source: dateSource, linkless
    });
  }
  return { items, raw: nodes.length, skipped, rejected_sample: rejectedSample };
}
function parseFeed(xmlText, sourceName) { return parseFeedDetailed(xmlText, sourceName).items; }

// Yahoo's RSS endpoint returns HTTP 200 but empty/stale content for several
// NSE symbols. Its public finance search endpoint exposes the ticker's news
// stream as JSON; use that only when the RSS candidate is empty or stale.
function parseYahooSearchDetailed(jsonText, sourceName) {
  const payload = JSON.parse(jsonText);
  const news = Array.isArray(payload.news) ? payload.news : [];
  const skipped = { no_title: 0, no_link: 0, no_date: 0, link_fallback_used: 0, linkless_accepted: 0, date_first_seen: 0 };
  const items = [];
  let rejectedSample = null;
  for (const article of news) {
    const title = String(article && article.title || "").trim();
    const rawLink = article && (article.link || article.url || (article.canonicalUrl && article.canonicalUrl.url) || (article.clickThroughUrl && article.clickThroughUrl.url));
    const link = typeof rawLink === "string" ? rawLink.trim() : "";
    const rawTime = article && (article.providerPublishTime || article.published_at || article.pubDate || article.published);
    let date = null;
    if (rawTime !== null && rawTime !== undefined && rawTime !== "") {
      const numeric = Number(rawTime);
      const ms = Number.isFinite(numeric) ? (numeric > 1e12 ? numeric : numeric * 1000) : Date.parse(String(rawTime));
      if (Number.isFinite(ms)) date = new Date(ms);
    }
    if (!title) skipped.no_title++;
    else if (!/^https?:\/\//i.test(link)) skipped.no_link++;
    else if (!date || Number.isNaN(date.getTime())) skipped.no_date++;
    else items.push({
      title, source: sourceName.slice(0, 120), source_url: link.slice(0, 2000),
      published_at: date.toISOString(), summary: null, date_source: "feed", linkless: false
    });
    if (!rejectedSample && (!title || !/^https?:\/\//i.test(link) || !date)) {
      rejectedSample = snippetOf(JSON.stringify(article), 420);
    }
  }
  return { items, raw: news.length, skipped, rejected_sample: rejectedSample };
}
function snippetOf(text, max = 220) { return String(text || "").replace(/[\u0000-\u001f]+/g, " ").replace(/\s+/g, " ").trim().slice(0, max); }
function diagnose(t) {
  if (t.status === "ok") {
    if (t.items > 0) {
      const rejected = (t.raw_items || 0) - t.items;
      return rejected > 0 && rejected / t.raw_items >= 0.2 ? "partial_rejection" : "items_found";
    }
    return t.raw_items > 0 ? "all_items_rejected" : "empty_feed";
  }
  if (t.http_status === 403 || t.http_status === 401) return "blocked_" + t.http_status;
  if (t.http_status >= 500) return "server_error";
  if (/does not look like RSS/i.test(t.error || "")) return "not_a_feed";
  if (t.http_status >= 400) return "http_" + t.http_status;
  return "network_error";
}

async function fingerprint(item) {
  const raw = (item.linkless ? [item.source, "nolink", item.title, item.published_at] : [item.source, item.source_url]).join("|").toLowerCase();
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(raw));
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

// Saves the latest outcome of every feed so failures are visible without Cloudflare dashboard access.
async function saveFeedStatus(env, telemetry) {
  const now = new Date().toISOString();
  const base = (t) => ({
    source: t.source, status: t.status, items: t.items ?? null, error: t.error ?? null,
    attempts: t.attempts && t.attempts.length ? t.attempts : null,
    duration_ms: t.duration_ms ?? null, last_attempt_at: now,
    http_status: t.http_status ?? null, content_type: t.content_type ?? null,
    body_bytes: t.body_bytes ?? null, raw_items: t.raw_items ?? null,
    recent_items: t.recent_items ?? null, skipped: t.skipped ?? null,
    diagnosis: diagnose(t), snippet: t.snippet ?? null, rejected_sample: t.rejected_sample ?? null, newest_item_at: t.newest_item_at ?? null
  });
  const okItems = telemetry.filter((t) => t.status === "ok" && t.items > 0)
    .map((t) => ({ ...base(t), last_success_at: now, last_items_at: now }));
  const okEmpty = telemetry.filter((t) => t.status === "ok" && !(t.items > 0) && !(t.raw_items > 0))
    .map((t) => ({ ...base(t), last_success_at: now }));
  const suspect = telemetry.filter((t) => t.status === "ok" && !(t.items > 0) && t.raw_items > 0).map(base);
  const bad = telemetry.filter((t) => t.status !== "ok").map(base);
  for (const rows of [okItems, okEmpty, suspect, bad]) {
    if (!rows.length) continue;
    try {
      const response = await fetch(getSupabaseUrl(env) + "/rest/v1/news_feed_status?on_conflict=source", {
        method: "POST",
        headers: {
          "apikey": env.SUPABASE_SERVICE_ROLE_KEY,
          "Authorization": "Bearer " + env.SUPABASE_SERVICE_ROLE_KEY,
          "Content-Type": "application/json",
          "Prefer": "resolution=merge-duplicates,return=minimal"
        },
        body: JSON.stringify(rows)
      });
      if (!response.ok) console.error("news_feed_status save failed: HTTP " + response.status);
    } catch (error) {
      console.error("news_feed_status save error: " + String(error).slice(0, 200));
    }
  }
}

async function ingest(env) {
  const supabaseUrl = getSupabaseUrl(env);
  if (!env.SUPABASE_SERVICE_ROLE_KEY) {
    throw new Error("Missing SUPABASE_SERVICE_ROLE_KEY Worker secret");
  }

  let extraFeeds = [];
  try {
    extraFeeds = JSON.parse(env.RSS_FEEDS || "[]");
  } catch {
    throw new Error("RSS_FEEDS must be a JSON array");
  }
  if (!Array.isArray(extraFeeds)) throw new Error("RSS_FEEDS must be a JSON array");

  const feedMap = new Map();
  for (const feed of [...DEFAULT_FEEDS, ...extraFeeds]) {
    if (feed && typeof feed.name === "string" && typeof feed.url === "string" &&
        /^https:\/\//i.test(feed.url)) {
      feedMap.set(feed.url, feed);
    }
  }
  const feeds = [...feedMap.values()];

  // Fetch feeds concurrently so the market-wide sources are polled in the same run.
  const telemetry = [];
  const results = await Promise.all(feeds.map(async (feed) => {
    const started = Date.now();
    const attempts = [];
    let usedHost = null;
    let diag = {};
    try {
      const candidateUrls = [
        { url: feed.url, sourceName: feed.name },
        ...(Array.isArray(feed.fallbackUrls) ? feed.fallbackUrls.map((url) => ({
          url, sourceName: feed.fallbackSourceName || feed.name
        })) : [])
      ];
      let parsed = null;
      let lastError = null;
      let bestCandidate = null;
      const freshnessWindowMs = (Number(feed.maxAgeDays) || 7) * 24 * 60 * 60 * 1000;
      for (const candidate of candidateUrls) {
        const candidateUrl = candidate.url;
        const host = new URL(candidateUrl).host;
        for (let attempt = 1; attempt <= 2; attempt++) {
          let bodyText = "";
          let candidateDiag = {};
          try {
            const isPib = /pib\.gov\.in/i.test(candidateUrl);
            const response = await fetch(candidateUrl, {
              headers: {
                "User-Agent": USER_AGENT,
                "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, application/json, */*",
                "Accept-Language": "en-IN,en;q=0.9",
                "Referer": isPib ? "https://pib.gov.in/" : "https://www.nseindia.com/"
              },
              signal: AbortSignal.timeout(12000)
            });
            bodyText = await response.text();
            candidateDiag = { http_status: response.status, content_type: (response.headers.get("content-type") || "").slice(0,80), body_bytes: new TextEncoder().encode(bodyText).length };
            if (!response.ok) {
              const httpError = new Error("HTTP " + response.status);
              httpError.status = response.status;
              throw httpError;
            }
            const isYahooSearch = /query\d?\.finance\.yahoo\.com\/v1\/finance\/search/i.test(candidateUrl);
            const detail = isYahooSearch
              ? parseYahooSearchDetailed(bodyText, candidate.sourceName)
              : parseFeedDetailed(bodyText, candidate.sourceName);
            const candidateItems = detail.items;
            const newest = candidateItems.reduce((m, item) => item.published_at > m ? item.published_at : m, "");
            candidateDiag.raw_items = detail.raw;
            candidateDiag.skipped = detail.skipped;
            candidateDiag.rejected_sample = detail.rejected_sample;
            if (!candidateItems.length) candidateDiag.snippet = snippetOf(bodyText);
            const candidateResult = { items: candidateItems, diag: candidateDiag, host, sourceName: candidate.sourceName, newest: newest || null };
            if (!bestCandidate || (newest && (!bestCandidate.newest || newest > bestCandidate.newest))) bestCandidate = candidateResult;
            const ageMs = newest ? Date.now() - Date.parse(newest) : Infinity;
            if (newest && ageMs >= -10 * 60 * 1000 && ageMs <= freshnessWindowMs) {
              bestCandidate = candidateResult;
              break;
            }
            // Empty or stale Yahoo responses trigger the Google News fallback.
            break;
          } catch (error) {
            candidateDiag.snippet = snippetOf(bodyText);
            lastError = error;
            attempts.push(host + " #" + attempt + ": " + String(error.message || error).slice(0, 80));
            const retryable = !error.status || error.status >= 500 || error.status === 429;
            if (!retryable || attempt === 2) break;
            await new Promise((resolve) => setTimeout(resolve, 400));
          }
        }
        if (bestCandidate && bestCandidate.newest) {
          const ageMs = Date.now() - Date.parse(bestCandidate.newest);
          if (ageMs >= -10 * 60 * 1000 && ageMs <= freshnessWindowMs) break;
        }
      }
      if (!bestCandidate) throw lastError || new Error("All feed endpoints failed");
      parsed = bestCandidate.items;
      diag = bestCandidate.diag;
      usedHost = bestCandidate.host;
      if (bestCandidate.sourceName !== feed.name) attempts.push("fresh fallback selected: " + bestCandidate.sourceName);
      const newest = parsed.reduce((m, i) => (i.published_at > m ? i.published_at : m), "");
      const windowStart = Date.now() - 7 * 24 * 60 * 60 * 1000;
      telemetry.push({
        source: feed.name, status: "ok", items: parsed.length, used_host: usedHost, attempts,
        duration_ms: Date.now() - started, ...diag, newest_item_at: newest || null,
        recent_items: parsed.filter((i) => Date.parse(i.published_at) >= windowStart).length
      });
      return parsed;
    } catch (error) {
      telemetry.push({
        source: feed.name, status: "error", attempts,
        error: String(error).slice(0, 240), duration_ms: Date.now() - started, ...diag
      });
      return [];
    }
  }));

  await saveFeedStatus(env, telemetry);

  const all = results.flat();
  const cutoff = Date.now() - 7 * 24 * 60 * 60 * 1000;
  const recent = all.filter((item) => Date.parse(item.published_at) >= cutoff);
  const unique = new Map();
  for (const item of recent) {
    item.fingerprint = await fingerprint(item);
    unique.set(item.fingerprint, item);
  }
  const allRows = [...unique.values()].sort((x, y) => (x.published_at < y.published_at ? 1 : x.published_at > y.published_at ? -1 : 0));
  const truncated = Math.max(0, allRows.length - MAX_ROWS_PER_RUN);
  const rows = allRows.slice(0, MAX_ROWS_PER_RUN).map((i) => ({
    fingerprint: i.fingerprint, title: i.title, source: i.source, source_url: i.source_url,
    published_at: i.published_at, summary: i.summary ?? null, date_source: i.date_source || "feed"
  }));
  let inserted = 0;

  // Newest first, in batches of 500: at most 3 requests per run.
  for (let i = 0; i < rows.length; i += INSERT_BATCH_SIZE) {
    const batch = rows.slice(i, i + INSERT_BATCH_SIZE);
    const endpoint = supabaseUrl +
      "/rest/v1/live_news_items?on_conflict=fingerprint";
    const response = await fetch(endpoint, {
      method: "POST",
      headers: {
        "apikey": env.SUPABASE_SERVICE_ROLE_KEY,
        "Authorization": "Bearer " + env.SUPABASE_SERVICE_ROLE_KEY,
        "Content-Type": "application/json",
        "Prefer": "resolution=ignore-duplicates,return=minimal"
      },
      body: JSON.stringify(batch)
    });
    if (!response.ok) {
      throw new Error("Supabase insert failed: HTTP " + response.status + " " +
        (await response.text()).slice(0, 500));
    }
    inserted += batch.length;
  }

  telemetry.sort((a, b) => a.source.localeCompare(b.source));
  console.log(JSON.stringify({
    event: "full_market_news_ingestion_complete",
    configured_feeds: feeds.length,
    feeds: telemetry,
    unique_recent_items_sent: inserted,
    items_truncated_by_cap: truncated,
    completed_at: new Date().toISOString()
  }));

  if (telemetry.length && telemetry.every((item) => item.status === "error")) {
    throw new Error("All configured RSS feeds failed");
  }
  return { feeds: telemetry, items_sent: inserted, items_truncated: truncated };
}

export default {
  async scheduled(controller, env, ctx) {
    const scheduledAt = new Date(controller.scheduledTime || Date.now()).toISOString();
    console.log(JSON.stringify({
      event: "full_market_news_ingestion_started",
      cron: controller.cron || "unknown",
      scheduled_at: scheduledAt
    }));

    // Return/await the ingestion promise so Cloudflare records the real
    // scheduled invocation outcome in Cron Events.
    try {
      const result = await ingest(env);
      console.log(JSON.stringify({
        event: "full_market_news_scheduled_run_succeeded",
        scheduled_at: scheduledAt,
        items_sent: result.items_sent,
        completed_at: new Date().toISOString()
      }));
    } catch (error) {
      console.error(JSON.stringify({
        event: "full_market_news_ingestion_failed",
        scheduled_at: scheduledAt,
        error: String(error).slice(0, 1000),
        failed_at: new Date().toISOString()
      }));
      throw error;
    }
  },
  async fetch(request, env) {
    const url = new URL(request.url);
    const cors = {
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type",
      "Cache-Control": "no-store"
    };
    if (request.method === "OPTIONS") return new Response(null, { status: 204, headers: cors });

    if (url.pathname === "/health") {
      return Response.json({
        ok: true,
        service: "india-market-radar-full-market-news-ingest",
        schedule: "*/5 * * * *",
        default_feeds: DEFAULT_FEEDS.length,
        coverage: ["NSE all-company announcements", "BSE all-company announcements", "PIB", "RBI"]
      }, { headers: cors });
    }

    // On-demand analyst consensus. Browser caching is disabled; edge cache remains versioned.
    // Try target prices first, then fall back to the core
    // stock endpoint for recommendations-only coverage. Edge cache TTL: six hours.
    if (url.pathname === "/analyst-consensus" && request.method === "GET") {
      const symbol = (url.searchParams.get("symbol") || "").trim().toUpperCase().replace(/[^A-Z0-9&.-]/g, "").slice(0, 30);
      if (!symbol) return Response.json({ ok: false, error: "A valid NSE symbol is required" }, { status: 400, headers: cors });
      if (!env.INDIANAPI_KEY) return Response.json({ ok: false, error: "Analyst data is not configured" }, { status: 503, headers: cors });
      const cacheKey = new Request("https://analyst-cache.internal/v4/" + encodeURIComponent(symbol));
      const edgeCache = typeof caches !== "undefined" ? caches.default : null;
      if (edgeCache) {
        const cached = await edgeCache.match(cacheKey);
        if (cached) return new Response(cached.body, { status: cached.status, headers: cached.headers });
      }
      const apiHeaders = { "X-API-Key": env.INDIANAPI_KEY, "Accept": "application/json" };
      let payload = null, mode = "target_price";
      try {
        const targetResponse = await fetch("https://analyst.indianapi.in/stock_target_price?stock_id=" + encodeURIComponent(symbol), { headers: apiHeaders });
        if (targetResponse.ok) {
          payload = await targetResponse.json();
        } else if ([403, 404, 405, 422].includes(targetResponse.status)) {
          mode = "recommendations_only";
          const stockResponse = await fetch("https://stock.indianapi.in/stock?symbol=" + encodeURIComponent(symbol), { headers: apiHeaders });
          if (!stockResponse.ok) {
            if (stockResponse.status === 404) { payload = {}; mode = "no_coverage"; }
            else return Response.json({ ok: false, error: "IndianAPI analyst data is temporarily unavailable", provider_status: stockResponse.status }, { status: stockResponse.status === 429 ? 429 : 502, headers: cors });
          } else payload = await stockResponse.json();
        } else {
          return Response.json({ ok: false, error: "IndianAPI target-price service is temporarily unavailable", provider_status: targetResponse.status }, { status: targetResponse.status === 429 ? 429 : 502, headers: cors });
        }
      } catch (error) {
        console.error("analyst_consensus_fetch_failed", symbol, String(error));
        return Response.json({ ok: false, error: "IndianAPI analyst data could not be reached" }, { status: 502, headers: cors });
      }
      const finite = (value) => value === null || value === undefined || value === "" || !Number.isFinite(Number(value)) ? null : Number(value);
      const priceTarget = payload && payload.priceTarget || {};
      const recommendation = payload && payload.recommendation || {};
      const stats = recommendation.Statistics && recommendation.Statistics.Statistic || [];
      const ratingLabels = { 1: "Strong buy", 2: "Buy", 3: "Hold", 4: "Sell", 5: "Strong sell" };
      const distribution = Array.isArray(stats) ? stats.map((item) => ({
        rating: finite(item.Recommendation), label: ratingLabels[Number(item.Recommendation)] || "Other",
        analysts: finite(item.NumberOfAnalysts)
      })).filter((item) => item.rating !== null && item.analysts !== null) : [];
      // Core stock endpoint: analystView is one row per rating (1 = Strong buy ... 5 = Strong sell).
      if (!distribution.length && Array.isArray(payload && payload.analystView)) {
        for (const item of payload.analystView) {
          const rating = finite(item && item.ratingValue);
          const analysts = finite(item && item.numberOfAnalystsLatest);
          if (!ratingLabels[rating] || analysts === null) continue;
          distribution.push({ rating, label: ratingLabels[rating], analysts, three_months_ago: finite(item.numberOfAnalysts3MonthAgo) });
        }
        distribution.sort((a, b) => a.rating - b.rating);
      }
      const flatten = (value, prefix, output, depth) => {
        if (depth > 3 || value === null || value === undefined) return;
        if (Array.isArray(value)) value.slice(0, 12).forEach((item, index) => flatten(item, prefix + " " + (index + 1), output, depth + 1));
        else if (typeof value === "object") Object.entries(value).slice(0, 30).forEach(([key, item]) => flatten(item, prefix ? prefix + " · " + key : key, output, depth + 1));
        else if (typeof value === "number" || typeof value === "string" || typeof value === "boolean") output.push({ label: prefix || "Value", value: String(value).slice(0, 100) });
      };
      const details = [];
      if (mode === "recommendations_only" && !distribution.length) {
        flatten(payload && payload.analystView, "Analyst view", details, 0);
        flatten(payload && payload.recosBar, "Recommendation mix", details, 0);
      }
      // Fallback target price: latest stored Yahoo snapshot, ignored once older than 30 days.
      let stored = null;
      if (finite(priceTarget.Mean) === null && finite(priceTarget.Median) === null && env.SUPABASE_SERVICE_ROLE_KEY) {
        try {
          const since = new Date(Date.now() - 30 * 864e5).toISOString();
          const rows = await fetch(getSupabaseUrl(env) + "/rest/v1/analyst_consensus_snapshots?provider=eq.yahoo&symbol=eq." + encodeURIComponent(symbol) +
            "&captured_at=gte." + encodeURIComponent(since) + "&order=captured_at.desc&limit=1",
            { headers: { "apikey": env.SUPABASE_SERVICE_ROLE_KEY, "Authorization": "Bearer " + env.SUPABASE_SERVICE_ROLE_KEY } });
          if (rows.ok) stored = (await rows.json())[0] || null;
        } catch (error) {
          console.error("stored_target_read_failed", symbol, String(error));
        }
      }
      const hasTarget = finite(priceTarget.Mean) !== null || finite(priceTarget.Median) !== null || finite(stored && stored.target_mean) !== null;
      const hasRecommendation = distribution.length > 0 || details.length > 0 || finite(recommendation.Mean) !== null;
      const status = hasTarget ? "target_and_recommendations" : hasRecommendation ? "recommendations_only" : "no_coverage";
      const storedTarget = stored && finite(stored.target_mean) !== null ? {
        currency: "INR", mean: finite(stored.target_mean), median: finite(stored.target_median), high: finite(stored.target_high),
        low: finite(stored.target_low), estimate_count: finite(stored.target_estimate_count), standard_deviation: null,
        source: "Yahoo Finance (unofficial)", as_of: stored.snapshot_date
      } : null;
      const result = {
        ok: true, symbol, provider: "IndianAPI", status, mode, retrieved_at: new Date().toISOString(),
        target: storedTarget ? storedTarget : hasTarget ? {
          currency: String(priceTarget.CurrencyCode || "INR").toUpperCase(),
          mean: finite(priceTarget.Mean), median: finite(priceTarget.Median), high: finite(priceTarget.High),
          low: finite(priceTarget.Low), estimate_count: finite(priceTarget.NumberOfEstimates),
          standard_deviation: finite(priceTarget.StandardDeviation)
        } : null,
        recommendation: {
          mean_rating: finite(recommendation.Mean), analyst_count: finite(recommendation.NumberOfRecommendations) ?? (distribution.length ? distribution.reduce((sum, x) => sum + x.analysts, 0) : null),
          distribution, details: details.slice(0, 24)
        },
        snapshots: Array.isArray(payload && payload.priceTargetSnapshots) ? payload.priceTargetSnapshots.slice(0, 4) : [],
        note: storedTarget ? "Target price from Yahoo Finance (unofficial); ratings from IndianAPI. Not Market Radar's internal valuation." : hasTarget ? "External analyst consensus target prices; not Market Radar's internal valuation." :
          hasRecommendation ? "External analyst recommendation data only. Target-price consensus is not available on the connected API tier." :
          "IndianAPI returned no analyst coverage for this symbol."
      };
      const response = Response.json(result, { headers: { ...cors, "Cache-Control": "no-store" } });
      if (edgeCache) await edgeCache.put(cacheKey, response.clone());
      return response;
    }

    // Paginated, public-field-only directory for the complete active NSE universe.
    if (url.pathname === "/companies" && request.method === "GET") {
      if (!env.SUPABASE_SERVICE_ROLE_KEY) return Response.json({ ok: false, error: "Company search is not configured" }, { status: 503, headers: cors });
      const requestedLimit = Number(url.searchParams.get("limit") || 40);
      const limit = Math.max(1, Math.min(1000, Number.isFinite(requestedLimit) ? requestedLimit : 40));
      const requestedOffset = Number(url.searchParams.get("offset") || 0);
      const offset = Math.max(0, Math.min(100000, Number.isFinite(requestedOffset) ? Math.floor(requestedOffset) : 0));
      const query = (url.searchParams.get("q") || "").trim().toUpperCase().replace(/[^A-Z0-9 .&-]/g, "").slice(0, 60);
      const all = url.searchParams.get("all") === "true";
      const params = new URLSearchParams({ select: "symbol,company_name,series,industry,isin,master_source", exchange: "eq.NSE", active: "eq.true", order: "company_name.asc", limit: String(limit), offset: String(offset) });
      if (query) params.set("or", "(symbol.ilike.*" + query + "*,company_name.ilike.*" + query + "*)");
      const response = await fetch(getSupabaseUrl(env) + "/rest/v1/stocks?" + params.toString(), {
        headers: {
          "apikey": env.SUPABASE_SERVICE_ROLE_KEY,
          "Authorization": "Bearer " + env.SUPABASE_SERVICE_ROLE_KEY,
          "Prefer": "count=exact"
        }
      });
      if (!response.ok) return Response.json({ ok: false, error: "Company search unavailable" }, { status: 502, headers: cors });
      const companies = await response.json();
      const contentRange = response.headers.get("Content-Range") || "";
      const totalPart = contentRange.split("/").pop();
      const total = totalPart && totalPart !== "*" ? Number(totalPart) : null;
      return Response.json({ ok: true, count: companies.length, total: Number.isFinite(total) ? total : null, offset, companies }, {
        headers: { ...cors, "Cache-Control": all ? "public, max-age=300, s-maxage=300" : "public, max-age=60, s-maxage=60" }
      });
    }

    if (url.pathname === "/company-financials" && request.method === "GET") {
      if (!env.SUPABASE_SERVICE_ROLE_KEY) return Response.json({ ok: false, error: "Financial data is not configured" }, { status: 503, headers: cors });
      const symbol = (url.searchParams.get("symbol") || "").trim().toUpperCase().replace(/[^A-Z0-9&.-]/g, "").slice(0, 30);
      if (!symbol) return Response.json({ ok: false, error: "A valid NSE symbol is required" }, { status: 400, headers: cors });
      const statement = url.searchParams.get("statement") || "income";
      const periodType = url.searchParams.get("period_type") || "annual";
      if (!["income", "balance_sheet", "cash_flow"].includes(statement) || !["annual", "quarterly"].includes(periodType)) {
        return Response.json({ ok: false, error: "Invalid statement or period type" }, { status: 400, headers: cors });
      }
      const params = new URLSearchParams({
        select: "id,symbol,statement,period_type,basis,period_end,currency,unit,data,normalized_data,normalization_version,provider,source_url,fetched_at",
        symbol: "eq." + symbol, statement: "eq." + statement, period_type: "eq." + periodType,
        order: "period_end.desc", limit: "20"
      });
      const response = await fetch(getSupabaseUrl(env) + "/rest/v1/company_financial_statements?" + params.toString(), {
        headers: { "apikey": env.SUPABASE_SERVICE_ROLE_KEY, "Authorization": "Bearer " + env.SUPABASE_SERVICE_ROLE_KEY }
      });
      if (!response.ok) return Response.json({ ok: false, error: "Financial statements unavailable" }, { status: 502, headers: cors });
      const statements = await response.json();
      const stockParams = new URLSearchParams({ select: "symbol,company_name,series,industry,isin", symbol: "eq." + symbol, exchange: "eq.NSE", limit: "1" });
      const stockResponse = await fetch(getSupabaseUrl(env) + "/rest/v1/stocks?" + stockParams.toString(), {
        headers: { "apikey": env.SUPABASE_SERVICE_ROLE_KEY, "Authorization": "Bearer " + env.SUPABASE_SERVICE_ROLE_KEY }
      });
      const companies = stockResponse.ok ? await stockResponse.json() : [];
      return Response.json({ ok: true, company: companies[0] || null, statements }, {
        headers: { ...cors, "Cache-Control": "public, max-age=300, s-maxage=300" }
      });
    }

    // Read-only valuation payload: company master, normalized statements, latest NSE EOD close and freshness metadata.
    if (url.pathname === "/valuation-company" && request.method === "GET") {
      if (!env.SUPABASE_SERVICE_ROLE_KEY) return Response.json({ ok: false, error: "Valuation data is not configured" }, { status: 503, headers: cors });
      const symbol = (url.searchParams.get("symbol") || "").trim().toUpperCase().replace(/[^A-Z0-9&.-]/g, "").slice(0, 30);
      if (!symbol) return Response.json({ ok: false, error: "A valid NSE symbol is required" }, { status: 400, headers: cors });
      const base = getSupabaseUrl(env);
      const headers = { "apikey": env.SUPABASE_SERVICE_ROLE_KEY, "Authorization": "Bearer " + env.SUPABASE_SERVICE_ROLE_KEY };
      async function readTable(table, params) {
        const response = await fetch(base + "/rest/v1/" + table + "?" + params.toString(), { headers });
        if (!response.ok) throw new Error(table + " query failed");
        return response.json();
      }
      try {
        const companyParams = new URLSearchParams({ select: "symbol,company_name,series,industry,isin,listing_date,face_value", exchange: "eq.NSE", symbol: "eq." + symbol, active: "eq.true", limit: "1" });
        const statementParams = (statement) => new URLSearchParams({
          select: "id,symbol,statement,period_type,basis,period_end,currency,unit,data,normalized_data,provider,source_url,fetched_at",
          symbol: "eq." + symbol, statement: "eq." + statement, order: "period_end.desc", limit: "40"
        });
        const priceParams = new URLSearchParams({
          select: "symbol,trading_date,provider,close,adjusted_close,volume,retrieved_at",
          symbol: "eq." + symbol, provider: "eq.nse_bhavcopy", order: "trading_date.desc", limit: "1000"
        });
        const freshnessParams = new URLSearchParams({
          select: "dataset,provider,status,last_success_at,last_data_at,notes", order: "dataset.asc", limit: "100"
        });
        const [companies, income, balance, cashflow, prices, freshness] = await Promise.all([
          readTable("stocks", companyParams),
          readTable("company_financial_statements", statementParams("income")),
          readTable("company_financial_statements", statementParams("balance_sheet")),
          readTable("company_financial_statements", statementParams("cash_flow")),
          readTable("price_bars", priceParams),
          readTable("data_freshness", freshnessParams)
        ]);
        if (!companies.length) return Response.json({ ok: false, error: "This symbol is not an active NSE equity in the security master" }, { status: 404, headers: cors });
        return Response.json({
          ok: true, company: companies[0],
          statements: [...income, ...balance, ...cashflow],
          price: prices[0] || null, priceHistory: prices,
          freshness: freshness.filter(x => ["eod_prices_nse", "company_financial_statements", "company_financials_nse", "financial_normalization"].includes(x.dataset))
        }, { headers: { ...cors, "Cache-Control": "public, max-age=180, s-maxage=180" } });
      } catch (error) {
        console.error("valuation_company_read_failed", symbol, String(error));
        return Response.json({ ok: false, error: "Valuation source data is temporarily unavailable" }, { status: 502, headers: cors });
      }
    }

    // Read-only peer universe and comparable financials for same-industry NSE stocks.
    if (url.pathname === "/valuation-peers" && request.method === "GET") {
      if (!env.SUPABASE_SERVICE_ROLE_KEY) return Response.json({ ok: false, error: "Peer data is not configured" }, { status: 503, headers: cors });
      const symbol = (url.searchParams.get("symbol") || "").trim().toUpperCase().replace(/[^A-Z0-9&.-]/g, "").slice(0, 30);
      if (!symbol) return Response.json({ ok: false, error: "A valid NSE symbol is required" }, { status: 400, headers: cors });
      const base = getSupabaseUrl(env);
      const headers = { "apikey": env.SUPABASE_SERVICE_ROLE_KEY, "Authorization": "Bearer " + env.SUPABASE_SERVICE_ROLE_KEY };
      async function readTable(table, params) {
        const response = await fetch(base + "/rest/v1/" + table + "?" + params.toString(), { headers });
        if (!response.ok) throw new Error(table + " peer query failed");
        return response.json();
      }
      try {
        const companyParams = new URLSearchParams({ select: "symbol,company_name,industry,series", exchange: "eq.NSE", symbol: "eq." + symbol, active: "eq.true", limit: "1" });
        const companies = await readTable("stocks", companyParams);
        if (!companies.length) return Response.json({ ok: false, error: "Company not found in active NSE universe" }, { status: 404, headers: cors });
        const industry = companies[0].industry;
        if (!industry) return Response.json({ ok: true, company: companies[0], peers: [], statements: [], prices: [], reason: "No industry classification is recorded for this company; reliable same-industry peers cannot be selected." }, { headers: { ...cors, "Cache-Control": "public, max-age=300, s-maxage=300" } });
        const peerParams = new URLSearchParams({ select: "symbol,company_name,series,industry,isin", exchange: "eq.NSE", active: "eq.true", industry: "eq." + industry, symbol: "neq." + symbol, order: "company_name.asc", limit: "500" });
        const candidates = await readTable("stocks", peerParams);
        const eligible = candidates.filter(x => !/ETF|MUTUAL FUND/i.test(x.company_name || "") && !/^ETF|^BEES/i.test(x.series || ""));
        // Rank by closeness of latest annual INR revenue, so peers are of comparable size.
        const revenue = new Map(), names = [symbol, ...eligible.map(x => x.symbol)];
        // Ranking only matters when there are more candidates than peer slots.
        for (let i = 0; eligible.length > 12 && i < names.length; i += 40) {
          const rows = await readTable("company_financial_statements", new URLSearchParams({
            select: "symbol,period_end,revenue:normalized_data->metrics->>revenue",
            symbol: "in.(" + names.slice(i, i + 40).map(n => JSON.stringify(n)).join(",") + ")",
            statement: "eq.income", period_type: "eq.annual", currency: "eq.INR", order: "period_end.desc", limit: "1000"
          }));
          for (const row of rows) if (!revenue.has(row.symbol) && Number(row.revenue) > 0) revenue.set(row.symbol, Number(row.revenue));
        }
        const own = revenue.get(symbol);
        const gap = x => own && revenue.get(x.symbol) ? Math.abs(Math.log(revenue.get(x.symbol) / own)) : Infinity;
        const peers = eligible.sort((a, b) => gap(a) === gap(b) ? 0 : gap(a) - gap(b)).slice(0, 12);
        if (!peers.length) return Response.json({ ok: true, company: companies[0], peers: [], statements: [], prices: [], reason: "No other active NSE equities share this industry classification." }, { headers: { ...cors, "Cache-Control": "public, max-age=300, s-maxage=300" } });
        const symbols = peers.map(x => x.symbol).join(",");
        const statementParams = new URLSearchParams({
          select: "id,symbol,statement,period_type,basis,period_end,currency,unit,data,normalized_data,provider,source_url,fetched_at",
          symbol: "in.(" + symbols + ")", statement: "in.(income,balance_sheet)", period_type: "in.(annual,quarterly)", order: "symbol.asc,period_end.desc", limit: "1000"
        });
        const priceCutoff = new Date(Date.now() - 30 * 86400000).toISOString().slice(0, 10);
        const priceParams = new URLSearchParams({
          select: "symbol,trading_date,provider,close,adjusted_close,volume,retrieved_at",
          symbol: "in.(" + symbols + ")", provider: "eq.nse_bhavcopy", trading_date: "gte." + priceCutoff, order: "symbol.asc,trading_date.desc", limit: "1000"
        });
        const [statements, prices] = await Promise.all([
          readTable("company_financial_statements", statementParams),
          readTable("price_bars", priceParams)
        ]);
        return Response.json({ ok: true, company: companies[0], peers, statements, prices, reason: null }, { headers: { ...cors, "Cache-Control": "public, max-age=300, s-maxage=300" } });
      } catch (error) {
        console.error("valuation_peers_read_failed", symbol, String(error));
        return Response.json({ ok: false, error: "Peer source data is temporarily unavailable" }, { status: 502, headers: cors });
      }
    }

    // Read-only summary of matured, adjusted-price forward returns for logged valuation signals.
    if (url.pathname === "/valuation-backtest" && request.method === "GET") {
      if (!env.SUPABASE_SERVICE_ROLE_KEY) return Response.json({ ok: false, error: "Backtest data is not configured" }, { status: 503, headers: cors });
      try {
        const rows = [];
        let totalSignals = null;
        for (let offset = 0; offset < 100000; offset += 1000) {
          const params = new URLSearchParams({ select: "signal_date,symbol,verdict,forward_21d,forward_63d,forward_126d",
            order: "signal_date.desc", limit: "1000", offset: String(offset) });
          const response = await fetch(getSupabaseUrl(env) + "/rest/v1/valuation_signals?" + params.toString(), {
            headers: { "apikey": env.SUPABASE_SERVICE_ROLE_KEY, "Authorization": "Bearer " + env.SUPABASE_SERVICE_ROLE_KEY,
              "Prefer": "count=exact" }
          });
          if (!response.ok) throw new Error("Valuation signal history query failed");
          if (offset === 0) {
            const range = response.headers.get("Content-Range") || "";
            const totalText = range.split("/").pop();
            const total = totalText && totalText !== "*" ? Number(totalText) : null;
            totalSignals = Number.isFinite(total) ? total : null;
          }
          const page = await response.json();
          rows.push(...page);
          if (page.length < 1000) break;
        }
        const verdicts = ["Buy candidate", "Watch", "Avoid", "Inconclusive"];
        const horizons = [21, 63, 126];
        const performance = verdicts.map(verdict => {
          const result = { verdict };
          for (const days of horizons) {
            const values = rows.filter(row => row.verdict === verdict && row["forward_" + days + "d"] !== null && row["forward_" + days + "d"] !== undefined && Number.isFinite(Number(row["forward_" + days + "d"])))
              .map(row => Number(row["forward_" + days + "d"]));
            result[days + "d"] = { observations: values.length,
              averageReturn: values.length ? values.reduce((sum, value) => sum + value, 0) / values.length : null,
              positiveRate: values.length ? values.filter(value => value > 0).length / values.length : null };
          }
          return result;
        });
        const dates = rows.map(row => row.signal_date).filter(Boolean).sort();
        return Response.json({ ok: true, totalSignals, signalsSampled: rows.length, maturedObservations: rows.reduce((n, row) => n + horizons.filter(days => row["forward_" + days + "d"] !== null && row["forward_" + days + "d"] !== undefined && Number.isFinite(Number(row["forward_" + days + "d"]))).length, 0),
          firstSignalDate: dates[0] || null, latestSignalDate: dates[dates.length - 1] || null,
          returnBasis: "NSE adjusted_close; raw stock returns, not benchmark-adjusted", performance }, {
          headers: { ...cors, "Cache-Control": "public, max-age=300, s-maxage=300" }
        });
      } catch (error) {
        console.error("valuation_backtest_read_failed", String(error));
        return Response.json({ ok: false, error: "Valuation backtest history is temporarily unavailable" }, { status: 502, headers: cors });
      }
    }

    if (url.pathname === "/news" && request.method === "GET") {
      const missingBindings = [];
      if (!env.SUPABASE_SERVICE_ROLE_KEY) missingBindings.push("SUPABASE_SERVICE_ROLE_KEY");
      if (missingBindings.length) {
        return Response.json({
          ok: false,
          error: "Worker configuration is missing required bindings",
          missing: missingBindings
        }, { status: 503, headers: cors });
      }
      const requestedLimit = Number(url.searchParams.get("limit") || 100);
      const limit = Math.max(1, Math.min(250, Number.isFinite(requestedLimit) ? requestedLimit : 100));
      const symbol = (url.searchParams.get("symbol") || "").trim().toUpperCase().replace(/[^A-Z0-9&.-]/g, "").slice(0, 30);
      const baseUrl = getSupabaseUrl(env);
      const headers = {
        "apikey": env.SUPABASE_SERVICE_ROLE_KEY,
        "Authorization": "Bearer " + env.SUPABASE_SERVICE_ROLE_KEY
      };
      let company = null;
      const params = new URLSearchParams({
        select: "id,title,source,source_url,published_at,ingested_at,summary,date_source",
        order: "published_at.desc",
        limit: String(limit)
      });
      if (symbol) {
        const companyParams = new URLSearchParams({
          select: "symbol,company_name",
          exchange: "eq.NSE",
          active: "eq.true",
          symbol: "eq." + symbol,
          limit: "1"
        });
        const companyResponse = await fetch(baseUrl + "/rest/v1/stocks?" + companyParams.toString(), { headers });
        if (!companyResponse.ok) {
          return Response.json({ ok: false, error: "NSE company directory unavailable" }, { status: 502, headers: cors });
        }
        const companies = await companyResponse.json();
        company = companies[0] || null;
        if (!company) {
          return Response.json({ ok: false, error: "Symbol is not in the active NSE security master" }, { status: 404, headers: cors });
        }
        const companyTerm = String(company.company_name || "")
          .replace(/[^A-Za-z0-9 ]/g, " ")
          .replace(/\s+/g, " ")
          .trim()
          .slice(0, 80);
        const filters = [
          "title.ilike.*" + symbol + "*",
          "summary.ilike.*" + symbol + "*"
        ];
        if (companyTerm.length >= 4) {
          filters.push("title.ilike.*" + companyTerm + "*");
          filters.push("summary.ilike.*" + companyTerm + "*");
        }
        params.set("or", "(" + filters.join(",") + ")");
      }
      const response = await fetch(baseUrl + "/rest/v1/live_news_items?" + params.toString(), { headers });
      if (!response.ok) {
        return Response.json({ ok: false, error: "News database unavailable" }, { status: 502, headers: cors });
      }
      const items = await response.json();
      return Response.json({ ok: true, symbol: symbol || null, company, items }, {
        headers: { ...cors, "Cache-Control": symbol ? "public, max-age=60, s-maxage=60" : "public, max-age=20, s-maxage=20" }
      });
    }

    if (url.pathname === "/feeds" && request.method === "GET") {
      if (!env.SUPABASE_SERVICE_ROLE_KEY) {
        return Response.json({ ok: false, error: "Worker configuration is missing required bindings" }, { status: 503, headers: cors });
      }
      const response = await fetch(getSupabaseUrl(env) + "/rest/v1/news_feed_status?select=*&order=source.asc", {
        headers: { "apikey": env.SUPABASE_SERVICE_ROLE_KEY, "Authorization": "Bearer " + env.SUPABASE_SERVICE_ROLE_KEY }
      });
      if (!response.ok) return Response.json({ ok: false, error: "Feed status unavailable" }, { status: 502, headers: cors });
      const rows = await response.json();
      const nowMs = Date.now();
      const freshnessPolicy = (source) => {
        if (/^(NSE|BSE)/i.test(source)) return 7 * 24 * 60;
        if (/^PIB/i.test(source) || /^RBI — (Press releases|Notifications)/i.test(source)) return 14 * 24 * 60;
        if (/^RBI — Publications/i.test(source)) return 45 * 24 * 60;
        if (/^RBI — Speeches/i.test(source)) return 90 * 24 * 60;
        if (/^Yahoo Finance/i.test(source)) return 7 * 24 * 60;
        return 14 * 24 * 60;
      };
      const ageMinutes = (stamp) => {
        if (!stamp) return null;
        const parsed = Date.parse(stamp);
        return Number.isFinite(parsed) ? Math.round((nowMs - parsed) / 60000) : null;
      };
      const feeds = rows.map((f) => {
        const minutesSinceSuccess = ageMinutes(f.last_success_at);
        const minutesSinceItem = ageMinutes(f.newest_item_at);
        const maxArticleAgeMinutes = freshnessPolicy(f.source);
        let freshnessReason = null;
        if (f.status !== "ok") freshnessReason = "latest_fetch_failed";
        else if (minutesSinceSuccess === null || minutesSinceSuccess < -5 || minutesSinceSuccess > 20) freshnessReason = "fetch_stale";
        else if (minutesSinceItem === null) freshnessReason = f.newest_item_at ? "invalid_article_timestamp" : "no_published_items";
        else if (minutesSinceItem < -5) freshnessReason = "future_article_timestamp";
        else if (minutesSinceItem > maxArticleAgeMinutes) freshnessReason = "latest_article_stale";
        return {
          ...f, minutes_since_success: minutesSinceSuccess,
          minutes_since_latest_item: minutesSinceItem, max_article_age_minutes: maxArticleAgeMinutes,
          freshness_status: freshnessReason ? "stale" : "fresh", freshness_reason: freshnessReason
        };
      });
      const expectedSources = DEFAULT_FEEDS.map((feed) => feed.name);
      const presentSources = new Set(rows.map((feed) => feed.source));
      const missing = expectedSources.filter((source) => !presentSources.has(source));
      const failing = feeds.filter((f) => f.status !== "ok").map((f) => f.source);
      const suspect = feeds.filter((f) => ["all_items_rejected", "partial_rejection", "not_a_feed"].includes(f.diagnosis)).map((f) => f.source);
      const empty = feeds.filter((f) => f.diagnosis === "empty_feed").map((f) => f.source);
      const stale = feeds.filter((f) => f.freshness_status !== "fresh").map((f) => ({
        source: f.source, reason: f.freshness_reason, minutes_since_success: f.minutes_since_success,
        minutes_since_latest_item: f.minutes_since_latest_item, max_article_age_minutes: f.max_article_age_minutes
      }));
      const healthy = !missing.length && !failing.length && !suspect.length && !stale.length;
      return Response.json({
        ok: true, healthy, generated_at: new Date(nowMs).toISOString(), total: feeds.length,
        missing, failing, suspect, empty, stale, feeds
      }, { headers: { ...cors, "Cache-Control": "public, max-age=30, s-maxage=30" } });
    }

    if (url.pathname === "/run" && request.method === "POST") {
      const supplied = request.headers.get("Authorization") || "";
      if (!env.WORKER_ADMIN_TOKEN || supplied !== "Bearer " + env.WORKER_ADMIN_TOKEN) {
        return Response.json({ ok: false, error: "Unauthorized" }, { status: 401, headers: cors });
      }
      const result = await ingest(env);
      return Response.json({ ok: true, ...result }, { headers: cors });
    }
    return new Response("India Market Radar full-market news ingestion worker", {
      status: 200, headers: cors
    });
  }
};
