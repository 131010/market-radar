import express from "express";
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const app = express();
const PORT = Number(process.env.PORT) || 3000;
const HOST = "0.0.0.0";

const ALLOWED_STATIC_FILES = new Set([
  "index.html",
  "feed-health.js",
  "data.json",
  "fundamentals_cache.json",
  "history.csv",
  "nifty500.csv",
  "universe.csv",
  "market-radar-logo.jpg",
  "tcs-stock-valuation.mp4",
]);

const ALLOWED_IPO_FILES = new Set(["ipo.js", "data.json"]);
const ALLOWED_VALUATION_FILES = new Set([
  "valuation.css",
  "engine.js",
  "valuation.js",
  "watchlist.txt",
]);

app.disable("x-powered-by");

app.get("/health", (_req, res) => {
  res.json({ ok: true });
});

app.get("/", (_req, res) => {
  res.sendFile(path.join(__dirname, "index.html"));
});

const NEWS_FEEDS = [
  { name: "Economic Times", category: "Markets", url: "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms" },
  { name: "Economic Times", category: "Stocks", url: "https://economictimes.indiatimes.com/markets/stocks/rssfeeds/2146842.cms" },
  { name: "LiveMint", category: "Markets", url: "https://www.livemint.com/rss/markets" },
  { name: "LiveMint", category: "Companies", url: "https://www.livemint.com/rss/companies" },
  { name: "Business Standard", category: "Markets", url: "https://www.business-standard.com/rss/markets-106.rss" },
  { name: "Moneycontrol", category: "Markets", url: "https://www.moneycontrol.com/rss/marketreports.xml" },
  { name: "Moneycontrol", category: "Latest", url: "https://www.moneycontrol.com/rss/latestnews.xml" },
  { name: "RBI", category: "Policy", url: "https://rbi.org.in/pressreleases_rss.xml" },
];

const ALLOWED_ARTICLE_HOSTS = new Set([
  "economictimes.indiatimes.com",
  "www.livemint.com",
  "livemint.com",
  "www.moneycontrol.com",
  "moneycontrol.com",
  "www.business-standard.com",
  "business-standard.com",
  "rbi.org.in",
  "www.rbi.org.in",
  "pib.gov.in",
  "www.pib.gov.in",
  "finance.yahoo.com",
  "nsearchives.nseindia.com",
  "nsearchives.nseindia.in",
  "www.bseindia.com",
]);

const NEWS_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36";
const NEWS_CACHE_TTL_MS = 3 * 60 * 1000;
const ARTICLE_CACHE_TTL_MS = 10 * 60 * 1000;
let newsCache = { at: 0, payload: null };
const articleCache = new Map();

function decodeHtmlEntities(str) {
  let out = String(str || "");
  for (let pass = 0; pass < 2; pass++) {
    out = out
      .replace(/<!\[CDATA\[([\s\S]*?)\]\]>/g, "$1")
      .replace(/&#(x[0-9a-f]+|[0-9]+);/gi, (_, code) => {
        const n = code[0].toLowerCase() === "x"
          ? parseInt(code.slice(1), 16)
          : parseInt(code, 10);
        return Number.isFinite(n) && n >= 0 && n <= 0x10ffff
          ? String.fromCodePoint(n)
          : "";
      })
      .replace(/&quot;/gi, '"')
      .replace(/&apos;|&#0?39;/gi, "'")
      .replace(/&lt;/gi, "<")
      .replace(/&gt;/gi, ">")
      .replace(/&nbsp;/gi, " ")
      .replace(/&mdash;/gi, "—")
      .replace(/&ndash;/gi, "–")
      .replace(/&rsquo;|&lsquo;/gi, "'")
      .replace(/&rdquo;|&ldquo;/gi, '"')
      .replace(/&hellip;/gi, "…")
      .replace(/&amp;/gi, "&");
  }
  return out;
}

function stripTagsPlain(raw) {
  const decoded = decodeHtmlEntities(raw);
  return decoded
    .replace(/<script\b[\s\S]*?<\/script>/gi, " ")
    .replace(/<style\b[\s\S]*?<\/style>/gi, " ")
    .replace(/<[^>]*>/g, " ")
    .replace(/#39;/g, "'")
    .replace(/\s+/g, " ")
    .trim();
}

function rssTag(xml, tag) {
  const re = new RegExp(`<(?:[\\w.-]+:)?${tag}\\b[^>]*>([\\s\\S]*?)<\\/(?:[\\w.-]+:)?${tag}\\s*>`, "i");
  const m = xml.match(re);
  return m ? m[1] : "";
}

function isAllowedNewsUrl(raw) {
  try {
    const u = new URL(String(raw || "").trim());
    if (u.protocol !== "https:") return null;
    if (u.username || u.password) return null;
    const host = u.hostname.toLowerCase();
    if (!ALLOWED_ARTICLE_HOSTS.has(host)) return null;
    return u;
  } catch {
    return null;
  }
}

function parseRssFeed(xml, feed) {
  const nodes = xml.match(/<item\b[^>]*>[\s\S]*?<\/item\s*>/gi) || [];
  const items = [];
  for (const node of nodes) {
    const title = stripTagsPlain(rssTag(node, "title"));
    const linkRaw = stripTagsPlain(rssTag(node, "link")) || stripTagsPlain(rssTag(node, "guid"));
    const validUrl = isAllowedNewsUrl(linkRaw);
    if (!title || !validUrl) continue;

    const descRaw = rssTag(node, "description");
    const summary = stripTagsPlain(descRaw).slice(0, 480);
    const pubRaw = stripTagsPlain(rssTag(node, "pubDate") || rssTag(node, "date"));
    let publishedAt = null;
    if (pubRaw) {
      const ms = Date.parse(pubRaw);
      if (!Number.isNaN(ms)) publishedAt = new Date(ms).toISOString();
    }
    if (!publishedAt) publishedAt = new Date().toISOString();

    items.push({
      id: `rss_${crypto.createHash("sha256").update(validUrl.href).digest("hex").slice(0, 18)}`,
      title,
      summary: summary && summary !== title ? summary : "",
      source: feed.name,
      category: feed.category,
      source_url: validUrl.href,
      published_at: publishedAt,
      date_source: "feed",
      kind: "market_news",
    });
  }
  return items;
}

function normHeadlineKey(title) {
  return String(title || "")
    .toLowerCase()
    .replace(/[^a-z0-9\s]/g, "")
    .replace(/\b(the|a|an|in|on|at|to|for|of|and|or|with|from|by|as|is|are)\b/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 72);
}

async function fetchMarketNews() {
  const results = await Promise.allSettled(
    NEWS_FEEDS.map(async (feed) => {
      const res = await fetch(feed.url, {
        headers: { "User-Agent": NEWS_UA, Accept: "application/rss+xml, application/xml, text/xml;q=0.9, */*;q=0.5" },
        signal: AbortSignal.timeout(6500),
      });
      if (!res.ok) throw new Error(`${feed.name} HTTP ${res.status}`);
      const xml = await res.text();
      return parseRssFeed(xml, feed);
    })
  );

  const seenUrls = new Set();
  const seenTitles = new Set();
  const merged = [];
  const sourcesOk = [];
  const sourcesFailed = [];

  results.forEach((r, idx) => {
    const label = `${NEWS_FEEDS[idx].name} (${NEWS_FEEDS[idx].category})`;
    if (r.status === "fulfilled" && r.value.length) {
      sourcesOk.push(label);
      for (const it of r.value) {
        const uk = it.source_url.split("?")[0].toLowerCase();
        const tk = normHeadlineKey(it.title);
        if (seenUrls.has(uk)) continue;
        if (tk.length >= 24 && seenTitles.has(tk)) continue;
        seenUrls.add(uk);
        if (tk.length >= 24) seenTitles.add(tk);
        merged.push(it);
      }
    } else {
      sourcesFailed.push(label);
    }
  });

  merged.sort((a, b) => Date.parse(b.published_at) - Date.parse(a.published_at));
  return {
    ok: true,
    cached_at: new Date().toISOString(),
    sources_ok: sourcesOk.length,
    sources_failed: sourcesFailed.length,
    items: merged.slice(0, 180),
  };
}

function collectJsonLdNodes(node, out) {
  if (!node) return;
  if (Array.isArray(node)) {
    for (const item of node) collectJsonLdNodes(item, out);
    return;
  }
  if (typeof node === "object") {
    out.push(node);
    if (Array.isArray(node["@graph"])) collectJsonLdNodes(node["@graph"], out);
  }
}

function splitCleanParagraphs(text) {
  const cleaned = String(text || "").replace(/\r\n/g, "\n").trim();
  if (!cleaned) return [];
  const rawParts = cleaned.includes("\n")
    ? cleaned.split(/\n+/)
    : cleaned.split(/(?<=[.!?])\s+(?=[A-Z0-9"'₹$])/);

  const paragraphs = [];
  let buf = "";
  const hasNewlines = cleaned.includes("\n");
  for (const part of rawParts) {
    const p = stripTagsPlain(part);
    if (p.length < 30) continue;
    if (/^(also read|read more|download the|click here|disclaimer|copyright|all rights reserved|subscribe|follow us)/i.test(p)) continue;
    if (hasNewlines) {
      paragraphs.push(p);
    } else {
      buf = buf ? `${buf} ${p}` : p;
      if (buf.length >= 220) {
        paragraphs.push(buf);
        buf = "";
      }
    }
    if (paragraphs.length >= 16) break;
  }
  if (buf && paragraphs.length < 16) paragraphs.push(buf);
  return paragraphs;
}

function extractArticleFromHtml(html, urlObj) {
  const ldBlocks = html.match(/<script[^>]*application\/ld\+json[^>]*>([\s\S]*?)<\/script>/gi) || [];
  let articleBody = "";
  let description = "";
  let author = "";
  let headline = "";
  let publishedAt = "";

  for (const block of ldBlocks) {
    const inner = block.replace(/^<script[^>]*>|<\/script>$/gi, "").trim();
    try {
      const parsed = JSON.parse(inner);
      const nodes = [];
      collectJsonLdNodes(parsed, nodes);
      for (const n of nodes) {
        const type = String(n["@type"] || "");
        if (/Article|NewsArticle|Report|BlogPosting/i.test(type) || n.articleBody) {
          if (typeof n.articleBody === "string" && n.articleBody.length > articleBody.length) {
            articleBody = n.articleBody;
          }
          if (typeof n.description === "string" && n.description.length > description.length) {
            description = n.description;
          }
          if (!headline && typeof n.headline === "string") headline = n.headline;
          if (!publishedAt && typeof n.datePublished === "string") publishedAt = n.datePublished;
          if (!author && n.author) {
            const a = Array.isArray(n.author) ? n.author[0] : n.author;
            author = typeof a === "string" ? a : (a && a.name ? String(a.name) : "");
          }
        }
      }
    } catch {
      // Fall back to regex extraction for non-strict JSON-LD blobs
      const bm = inner.match(/"articleBody"\s*:\s*"((?:[^"\\]|\\.)*)"/);
      if (bm && bm[1].length > articleBody.length) {
        try { articleBody = JSON.parse(`"${bm[1]}"`); } catch { /* ignore */ }
      }
    }
  }

  if (!description) {
    const ogm = html.match(/<meta[^>]+property=["']og:description["'][^>]+content=["']([^"']+)["']/i)
      || html.match(/<meta[^>]+content=["']([^"']+)["'][^>]+property=["']og:description["']/i)
      || html.match(/<meta[^>]+name=["']description["'][^>]+content=["']([^"']+)["']/i);
    if (ogm) description = stripTagsPlain(ogm[1]);
  }

  let paragraphs = articleBody ? splitCleanParagraphs(articleBody) : [];
  if (paragraphs.length < 2) {
    const stripped = html
      .replace(/<script\b[\s\S]*?<\/script>/gi, " ")
      .replace(/<style\b[\s\S]*?<\/style>/gi, " ")
      .replace(/<header\b[\s\S]*?<\/header>/gi, " ")
      .replace(/<footer\b[\s\S]*?<\/footer>/gi, " ")
      .replace(/<nav\b[\s\S]*?<\/nav>/gi, " ");
    const pMatches = stripped.match(/<p\b[^>]*>[\s\S]*?<\/p>/gi) || [];
    const extracted = [];
    for (const pm of pMatches) {
      const txt = stripTagsPlain(pm);
      if (txt.length < 75) continue;
      if (/(cookie|privacy policy|terms of use|subscribe now|sign in|all rights reserved|javascript|ad blocker|rbi\.org\.in\/scripts)/i.test(txt)) continue;
      extracted.push(txt);
      if (extracted.length >= 16) break;
    }
    if (extracted.length > paragraphs.length) paragraphs = extracted;
  }

  if (!paragraphs.length && description) {
    paragraphs = [stripTagsPlain(description)];
  }

  const totalWords = paragraphs.join(" ").split(/\s+/).filter(Boolean).length;
  return {
    ok: true,
    url: urlObj.href,
    host: urlObj.hostname.replace(/^www\./, ""),
    isPdf: false,
    headline: stripTagsPlain(headline),
    description: stripTagsPlain(description),
    author: stripTagsPlain(author),
    published_at: publishedAt || null,
    read_minutes: totalWords ? Math.max(1, Math.round(totalWords / 210)) : 1,
    word_count: totalWords,
    paragraphs: paragraphs.slice(0, 16),
  };
}

app.get("/api/market-news", async (_req, res) => {
  res.setHeader("Cache-Control", "no-store");
  const now = Date.now();
  if (newsCache.payload && now - newsCache.at < NEWS_CACHE_TTL_MS) {
    return res.json(newsCache.payload);
  }
  try {
    const payload = await fetchMarketNews();
    if (payload.items.length > 0) {
      newsCache = { at: now, payload };
    }
    return res.json(payload);
  } catch (err) {
    if (newsCache.payload) return res.json(newsCache.payload);
    return res.status(502).json({ ok: false, error: "Could not load market news feeds", items: [] });
  }
});

app.get("/api/news-article", async (req, res) => {
  res.setHeader("Cache-Control", "private, max-age=300");
  const urlObj = isAllowedNewsUrl(req.query.url);
  if (!urlObj) {
    return res.status(400).json({ ok: false, error: "Unsupported or invalid article URL" });
  }
  if (/\.pdf(\?|$)/i.test(urlObj.pathname + urlObj.search)) {
    return res.json({ ok: true, url: urlObj.href, isPdf: true, paragraphs: [] });
  }
  const cacheKey = urlObj.href;
  const cached = articleCache.get(cacheKey);
  if (cached && Date.now() - cached.at < ARTICLE_CACHE_TTL_MS) {
    return res.json(cached.data);
  }
  try {
    const response = await fetch(urlObj.href, {
      headers: { "User-Agent": NEWS_UA, Accept: "text/html,application/xhtml+xml;q=0.9,*/*;q=0.5" },
      redirect: "follow",
      signal: AbortSignal.timeout(6500),
    });
    const finalUrl = isAllowedNewsUrl(response.url || urlObj.href);
    if (!finalUrl) {
      return res.status(403).json({ ok: false, error: "Redirect target not allowed" });
    }
    const contentType = String(response.headers.get("content-type") || "");
    if (/pdf/i.test(contentType)) {
      return res.json({ ok: true, url: finalUrl.href, isPdf: true, paragraphs: [] });
    }
    if (!response.ok) {
      return res.status(502).json({ ok: false, error: `Publisher returned HTTP ${response.status}` });
    }
    const html = (await response.text()).slice(0, 1_200_000);
    const data = extractArticleFromHtml(html, finalUrl);
    if (articleCache.size >= 120) {
      const oldest = articleCache.keys().next().value;
      if (oldest) articleCache.delete(oldest);
    }
    articleCache.set(cacheKey, { at: Date.now(), data });
    return res.json(data);
  } catch (err) {
    return res.status(502).json({ ok: false, error: "Could not load full article text" });
  }
});

app.get("/ipo/:file", (req, res, next) => {
  const name = req.params.file;
  if (!ALLOWED_IPO_FILES.has(name)) {
    return next();
  }
  const fullPath = path.join(__dirname, "ipo", name);
  if (!fs.existsSync(fullPath)) {
    return res.status(404).end();
  }
  if (name === "data.json") {
    res.setHeader("Cache-Control", "no-store");
  }
  return res.sendFile(fullPath);
});

app.get("/valuation/:file", (req, res, next) => {
  const name = req.params.file;
  if (!ALLOWED_VALUATION_FILES.has(name)) {
    return next();
  }
  const fullPath = path.join(__dirname, "valuation", name);
  if (!fs.existsSync(fullPath)) {
    return res.status(404).end();
  }
  if (name === "watchlist.txt") {
    res.setHeader("Cache-Control", "no-store");
  }
  return res.sendFile(fullPath);
});

app.get("/:file", (req, res, next) => {
  const name = req.params.file;
  if (!ALLOWED_STATIC_FILES.has(name)) {
    return next();
  }
  const fullPath = path.join(__dirname, name);
  if (!fs.existsSync(fullPath)) {
    return res.status(404).end();
  }
  if (name === "data.json") {
    res.setHeader("Cache-Control", "no-store");
  }
  return res.sendFile(fullPath);
});

app.use((req, res) => {
  if (req.method === "GET" && req.accepts("html") && !path.extname(req.path)) {
    return res.sendFile(path.join(__dirname, "index.html"));
  }
  return res.status(404).json({ error: "Not found" });
});

app.listen(PORT, HOST, () => {
  console.log(`Market Radar listening on http://${HOST}:${PORT}`);
});
