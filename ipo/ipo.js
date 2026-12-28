// IPO cards render the latest published snapshot from ipo/data.json.
// Data ingestion and provider freshness are handled by ipo/ingest.py.
(() => {
  "use strict";

  const $ = id => document.getElementById(id);
  let payload = null;
  let loading = false;
  let activeTab = "open";
  let viewMode = "cards"; // "cards" | "table"
  let gmpOnly = false;
  let highlightedKey = null;

  const safe = v =>
    String(v == null ? "" : v).replace(/[&<>"']/g, c => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;"
    }[c]));

  const safeUrl = u => {
    const s = String(u || "").trim();
    return /^https:\/\//i.test(s) ? s : "";
  };

  const money = v => {
    if (v == null || v === "" || Number.isNaN(Number(v))) return "—";
    const n = Number(v);
    const hasDec = Math.abs(n % 1) > 0.001;
    return "₹" + n.toLocaleString("en-IN", {
      minimumFractionDigits: hasDec ? 2 : 0,
      maximumFractionDigits: 2
    });
  };

  const signedMoney = v => {
    if (v == null || v === "" || Number.isNaN(Number(v))) return "—";
    const n = Number(v);
    return (n > 0 ? "+" : n < 0 ? "−" : "") + money(Math.abs(n));
  };

  const pct = (v, decimals = 2) => {
    if (v == null || v === "" || Number.isNaN(Number(v))) return "—";
    const n = Number(v);
    return (n > 0 ? "+" : n < 0 ? "−" : "") + Math.abs(n).toFixed(decimals) + "%";
  };

  const fmtDate = v => {
    if (!v) return "—";
    const d = new Date(v + "T00:00:00");
    return Number.isNaN(d.getTime())
      ? String(v)
      : d.toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" });
  };

  const fmtShortDate = v => {
    if (!v) return "—";
    const d = new Date(v + "T00:00:00");
    return Number.isNaN(d.getTime())
      ? String(v)
      : d.toLocaleDateString("en-IN", { day: "2-digit", month: "short" });
  };

  const fmtDateTime = v => {
    if (!v) return "—";
    const d = new Date(v);
    return Number.isNaN(d.getTime())
      ? String(v)
      : d.toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
  };

  const fmtBand = x => {
    if (x.price_low != null && x.price_high != null) {
      if (Number(x.price_low) === Number(x.price_high)) return money(x.price_high);
      return money(x.price_low) + " – " + money(x.price_high);
    }
    if (x.price_high != null) return money(x.price_high);
    if (x.price_low != null) return money(x.price_low);
    return x.price_band ? String(x.price_band).replace(/Rs\.?\s*/gi, "₹") : "—";
  };

  const fmtIssueSize = raw => {
    if (raw == null || raw === "") return "—";
    const s = String(raw).trim();
    if (/^\d+$/.test(s)) {
      const n = Number(s);
      if (n >= 1e7) return (n / 1e7).toFixed(2) + " Cr shares";
      if (n >= 1e5) return (n / 1e5).toFixed(2) + " lakh shares";
      return n.toLocaleString("en-IN") + " shares";
    }
    return s;
  };

  const itemKey = x => String(x.symbol || x.company_name || "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "");

  const gmpTone = v => {
    if (v == null || Number.isNaN(Number(v))) return "na";
    const n = Number(v);
    if (n > 0) return "pos";
    if (n < 0) return "neg";
    return "flat";
  };

  const gmpArrow = v => {
    if (v == null || Number.isNaN(Number(v))) return "";
    const n = Number(v);
    if (n > 0) return "▲ ";
    if (n < 0) return "▼ ";
    return "• ";
  };

  const freshnessInfo = x => {
    const quoteTime = x.gmp_as_of ? Date.parse(x.gmp_as_of) : NaN;
    const ageHours = Number.isFinite(quoteTime)
      ? Math.max(0, (Date.now() - quoteTime) / 3600000)
      : (x.gmp_age_hours != null && Number.isFinite(Number(x.gmp_age_hours)) ? Number(x.gmp_age_hours) : null);
    const state = ageHours == null ? "unknown" : ageHours <= 6 ? "fresh" : ageHours <= 24 ? "delayed" : "stale";
    const map = {
      fresh: { label: "Fresh quote", cls: "fresh" },
      delayed: { label: "Delayed quote", cls: "delayed" },
      stale: { label: "Older quote", cls: "stale" },
      unknown: { label: "Time unavailable", cls: "stale" },
      unavailable: { label: "No quote", cls: "unavailable" }
    };
    const info = map[state] || { label: state, cls: "unavailable" };
    let ageTxt = "";
    if (ageHours != null) {
      if (ageHours >= 48) ageTxt = Math.round(ageHours / 24) + "d ago";
      else if (ageHours >= 1) ageTxt = Math.round(ageHours) + "h ago";
      else ageTxt = Math.max(1, Math.round(ageHours * 60)) + "m ago";
    }
    const providerUrl = /^https:\/\/(www\.)?ipoguru\.in\//.test(String(x.gmp_source_url || ""))
      ? x.gmp_source_url
      : "https://www.ipoguru.in/ipo-gmp";
    const providerHtml = x.gmp_source === "IPO Guru"
      ? ' · <a class="ipo-link" href="' + safe(providerUrl) + '" target="_blank" rel="noopener noreferrer">Data by IPO Guru ↗</a>'
      : "";
    return {
      ...info,
      state,
      ageHours,
      ageTxt,
      providerHtml
    };
  };

  const extractSubRows = x => {
    const cats = Array.isArray(x.subscription_categories) ? x.subscription_categories : [];
    const pick = [
      { label: "QIB", row: cats.find(c => /^qualified institutional/i.test(c.name || "")) },
      { label: "NII", row: cats.find(c => (c.name || "").trim().toLowerCase() === "non institutional investors") },
      { label: "Retail", row: cats.find(c => /^retail individual investors/i.test(c.name || "")) }
    ].filter(p => p.row && p.row.times != null);
    if (pick.length) return pick.map(p => ({ label: p.label, times: Number(p.row.times) }));
    return cats
      .filter(c => c.name && !/total/i.test(c.name) && c.times != null)
      .slice(0, 3)
      .map(c => ({
        label: c.name.replace(/\s*\(.*?\)/g, "").trim().slice(0, 16),
        times: Number(c.times)
      }));
  };

  const sparkline = points => {
    const p = (points || []).filter(x => x.gmp != null).slice(-24);
    if (p.length < 2) {
      return '<span class="ipo-trend-empty">' + (p.length === 1 ? "1 snapshot recorded" : "No trend yet") + "</span>";
    }
    const vals = p.map(x => Number(x.gmp));
    const lo = Math.min(...vals);
    const hi = Math.max(...vals);
    const span = Math.max(hi - lo, 1);
    const w = 120;
    const h = 34;
    const coords = vals.map((v, i) => [
      (i * (w - 6)) / (vals.length - 1) + 3,
      h - 5 - ((v - lo) / span) * (h - 10)
    ]);
    const d = coords.map((v, i) => (i ? "L" : "M") + v[0].toFixed(1) + " " + v[1].toFixed(1)).join(" ");
    const areaD = d + " L" + coords[coords.length - 1][0].toFixed(1) + " " + (h - 2) + " L" + coords[0][0].toFixed(1) + " " + (h - 2) + " Z";
    const last = coords[coords.length - 1];
    const change = vals[vals.length - 1] - vals[0];
    const tone = change > 0 ? "pos" : change < 0 ? "neg" : "flat";
    const stroke = change > 0 ? "#25c281" : change < 0 ? "#f06469" : "#9c9caa";
    const fill = change > 0 ? "rgba(37,194,129,.16)" : change < 0 ? "rgba(240,100,105,.16)" : "rgba(161,161,170,.12)";
    return (
      '<div class="ipo-spark is-' + tone + '">' +
        '<svg viewBox="0 0 ' + w + " " + h + '" role="img" aria-label="GMP trend">' +
          '<path d="' + areaD + '" fill="' + fill + '" />' +
          '<path d="' + d + '" fill="none" stroke="' + stroke + '" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" />' +
          '<circle cx="' + last[0].toFixed(1) + '" cy="' + last[1].toFixed(1) + '" r="2.8" fill="' + stroke + '" />' +
        "</svg>" +
        '<span class="ipo-spark-chg">' + signedMoney(change) + "</span>" +
      "</div>"
    );
  };

  const getFiltered = kind => {
    const list = payload && Array.isArray(payload[kind]) ? payload[kind] : [];
    const q = kind === "open" ? ($("ipoSearch")?.value || "").trim().toLowerCase() : "";
    const seg = kind === "open" ? ($("ipoSegment")?.value || "all") : "all";
    const status = kind === "open" ? ($("ipoStatus")?.value || "all") : "all";

    const rows = list.filter(x => {
      if (kind === "open" && q && ![x.company_name, x.symbol, x.exchange].some(v => String(v || "").toLowerCase().includes(q))) {
        return false;
      }
      if (kind === "open" && seg !== "all" && x.segment !== seg) return false;
      if (kind === "open" && status !== "all" && x.status !== status) return false;
      if (kind === "open" && gmpOnly && x.gmp == null) return false;
      return true;
    });

    let sort = $("ipoSort")?.value || (kind === "closed" ? "closed_date_desc" : "gmp_pct_desc");
    if (kind === "closed" && !["closed_date_desc", "gmp_pct_desc"].includes(sort)) sort = "closed_date_desc";

    const numVal = (x, k) => (x[k] == null || Number.isNaN(Number(x[k])) ? null : Number(x[k]));
    rows.sort((a, b) => {
      if (kind === "closed" && sort === "closed_date_desc") {
        return String(b.end_date || "0000-00-00").localeCompare(String(a.end_date || "0000-00-00"));
      }
      if (kind === "closed" && sort === "gmp_pct_desc") {
        const av = numVal(a, "gmp_pct");
        const bv = numVal(b, "gmp_pct");
        if (av == null && bv == null) return String(b.end_date || "").localeCompare(String(a.end_date || ""));
        if (av == null) return 1;
        if (bv == null) return -1;
        return bv - av;
      }
      if (sort === "name_asc") return String(a.company_name || "").localeCompare(String(b.company_name || ""));
      if (sort === "close_soon") return (a.end_date || "9999-12-31").localeCompare(b.end_date || "9999-12-31");
      const key = sort === "gmp_pct_desc" ? "gmp_pct" : "gmp";
      const av = numVal(a, key);
      const bv = numVal(b, key);
      if (av == null && bv == null) {
        return String(a.end_date || "9999-12-31").localeCompare(String(b.end_date || "9999-12-31"));
      }
      if (av == null) return 1;
      if (bv == null) return -1;
      return sort === "gmp_asc" ? av - bv : bv - av;
    });
    return rows;
  };

  function renderSpotlight() {
    const el = $("ipoGmpSpotlight");
    if (!el || !payload || !Array.isArray(payload.open)) return;

    const quoted = payload.open
      .filter(x => x.gmp != null && !Number.isNaN(Number(x.gmp)))
      .slice()
      .sort((a, b) => Number(b.gmp_pct ?? -Infinity) - Number(a.gmp_pct ?? -Infinity));

    if (!quoted.length) {
      el.hidden = true;
      el.innerHTML = "";
      return;
    }

    el.hidden = false;
    const top = quoted[0];
    const tone = gmpTone(top.gmp);
    const maxAbsPct = Math.max(...quoted.map(x => Math.abs(Number(x.gmp_pct || 0))), 1);
    const issueHigh = top.price_high != null ? Number(top.price_high) : null;
    const implied = top.gmp_implied_price != null ? Number(top.gmp_implied_price) : null;
    const ratio = issueHigh && implied && implied > 0 ? Math.min(100, Math.max(12, (issueHigh / implied) * 100)) : 70;
    const fresh = freshnessInfo(top);
    const topStatus = top.status === "pre_apply" ? "Upcoming" : "Open now";
    const topKey = itemKey(top);

    const ladderHtml = quoted.slice(0, 6).map(x => {
      const k = itemKey(x);
      const pVal = Number(x.gmp_pct || 0);
      const t = gmpTone(x.gmp);
      const width = Math.max(6, Math.round((Math.abs(pVal) / maxAbsPct) * 100));
      const shortName = String(x.company_name || "")
        .replace(/\s+(Limited|Ltd\.?|Private|India)\b/gi, "")
        .trim();
      return (
        '<button type="button" class="ipo-ladder-row is-' + t + '" onclick="ipoJumpTo(\'' + safe(k) + '\')" title="Jump to ' + safe(x.company_name) + '">' +
          '<span class="ipo-ladder-name">' + safe(shortName) + '</span>' +
          '<span class="ipo-ladder-track"><span class="ipo-ladder-fill" style="width:' + width + '%"></span></span>' +
          '<span class="ipo-ladder-val">' + pct(pVal, 1) + ' <small>' + signedMoney(x.gmp) + '</small></span>' +
        '</button>'
      );
    }).join("");

    el.innerHTML =
      '<div class="ipo-spot-main is-' + tone + '">' +
        '<div class="ipo-spot-eyebrow">Top Open GMP · ' + safe(topStatus) + ' · ' + safe(top.segment || "IPO") + '</div>' +
        '<div class="ipo-spot-head">' +
          '<div class="ipo-spot-title-wrap">' +
            '<h2 class="ipo-spot-name">' + safe(top.company_name) + '</h2>' +
            '<div class="ipo-spot-meta">' +
              safe(top.symbol || top.exchange || "NSE") + ' · ' +
              safe(top.exchange || "NSE") + ' · ' +
              (top.status === "pre_apply" ? "Opens " + fmtShortDate(top.start_date) : "Closes " + fmtShortDate(top.end_date)) +
              (top.subscription_total != null && Number(top.subscription_total) > 0 ? " · " + Number(top.subscription_total).toFixed(2) + "× subscribed" : "") +
            '</div>' +
          '</div>' +
          '<button type="button" class="ipo-spot-jump" onclick="ipoJumpTo(\'' + safe(topKey) + '\')">View details ↓</button>' +
        '</div>' +
        '<div class="ipo-spot-numbers">' +
          '<div class="ipo-spot-gmp-big">' +
            '<span class="ipo-spot-gmp-rs">' + gmpArrow(top.gmp) + signedMoney(top.gmp) + '</span>' +
            '<span class="ipo-spot-gmp-pct">' + pct(top.gmp_pct) + ' vs upper band</span>' +
          '</div>' +
          (issueHigh != null && implied != null ? (
            '<div class="ipo-spot-bridge">' +
              '<div class="ipo-bridge-labels">' +
                '<span>Issue cap <b>' + money(issueHigh) + '</b></span>' +
                '<span>Est. listing (cap + GMP) <b>' + money(implied) + '</b></span>' +
              '</div>' +
              '<div class="ipo-bridge-track">' +
                '<div class="ipo-bridge-base" style="width:' + ratio.toFixed(1) + '%"></div>' +
                '<div class="ipo-bridge-gain is-' + tone + '"></div>' +
              '</div>' +
            '</div>'
          ) : "") +
        '</div>' +
        '<div class="ipo-spot-foot">' +
          'Updated ' + fmtDateTime(top.gmp_as_of) + ' IST' +
          (fresh.ageTxt ? ' (' + fresh.ageTxt + ')' : '') +
          ' · via ' + safe(top.gmp_source || "source unavailable") +
          ' · <span class="ipo-fresh-txt is-' + fresh.cls + '">' + safe(fresh.label) + '</span>' +
          fresh.providerHtml +
        '</div>' +
      '</div>' +
      '<div class="ipo-spot-ladder">' +
        '<div class="ipo-ladder-head">' +
          '<span>GMP comparison</span>' +
          '<small>' + quoted.length + ' of ' + payload.open.length + ' open issues quoted</small>' +
        '</div>' +
        '<div class="ipo-ladder-list">' + ladderHtml + '</div>' +
      '</div>';
  }

  function renderGmpBlock(x) {
    const hasGmp = x.gmp != null && !Number.isNaN(Number(x.gmp));
    const tone = gmpTone(x.gmp);
    const fresh = freshnessInfo(x);

    if (!hasGmp) {
      return (
        '<div class="ipo-gmp-band is-na">' +
          '<div class="ipo-gmp-na-left">' +
            '<span class="ipo-gmp-kicker">Grey-market premium</span>' +
            '<strong class="ipo-gmp-na-val">No quote available yet</strong>' +
          '</div>' +
          '<span class="ipo-gmp-na-note">Off-exchange GMP quotes are published irregularly.</span>' +
        '</div>'
      );
    }

    const issueHigh = x.price_high != null ? Number(x.price_high) : null;
    const implied = x.gmp_implied_price != null ? Number(x.gmp_implied_price) : null;
    const gmpPctVal = x.gmp_pct != null ? Number(x.gmp_pct) : null;
    const bridgeBasePct = issueHigh && implied && implied > 0
      ? Math.min(96, Math.max(20, (issueHigh / implied) * 100))
      : 78;

    const history = Array.isArray(x.gmp_history) ? x.gmp_history.filter(h => h.gmp != null) : [];
    const trendHtml = history.length >= 2
      ? sparkline(history)
      : '<span class="ipo-trend-empty">' + (fresh.ageTxt ? 'Quoted ' + fresh.ageTxt : 'Single snapshot') + '</span>';

    return (
      '<div class="ipo-gmp-band is-' + tone + '">' +
        '<div class="ipo-gmp-top">' +
          '<div class="ipo-gmp-primary">' +
            '<span class="ipo-gmp-kicker">Grey-market premium (GMP)</span>' +
            '<div class="ipo-gmp-figures">' +
              '<strong class="ipo-gmp-rs">' + gmpArrow(x.gmp) + signedMoney(x.gmp) + '</strong>' +
              (gmpPctVal != null ? '<span class="ipo-gmp-pct">' + pct(gmpPctVal) + '</span>' : '') +
            '</div>' +
          '</div>' +
          '<div class="ipo-gmp-trend">' + trendHtml + '</div>' +
        '</div>' +
        (issueHigh != null && implied != null ? (
          '<div class="ipo-card-bridge">' +
            '<div class="ipo-bridge-labels">' +
              '<span>Issue cap <b>' + money(issueHigh) + '</b></span>' +
              '<span>Est. listing <b>' + money(implied) + '</b></span>' +
            '</div>' +
            '<div class="ipo-bridge-track">' +
              '<div class="ipo-bridge-base" style="width:' + bridgeBasePct.toFixed(1) + '%"></div>' +
              '<div class="ipo-bridge-gain is-' + tone + '"></div>' +
            '</div>' +
          '</div>'
        ) : '') +
        '<div class="ipo-gmp-meta">' +
          fmtDateTime(x.gmp_as_of) + ' IST · ' +
          safe(x.gmp_source || "unofficial feed") + ' · ' +
          '<span class="ipo-fresh-txt is-' + fresh.cls + '">' + safe(fresh.label) + '</span>' +
          fresh.providerHtml +
        '</div>' +
      '</div>'
    );
  }

  function renderSubBlock(x) {
    const rows = extractSubRows(x);
    const total = x.subscription_total != null ? Number(x.subscription_total) : null;
    if (!rows.length) return "";
    const maxTimes = Math.max(total || 0, ...rows.map(r => r.times), 1);

    return (
      '<div class="ipo-sub-block">' +
        '<div class="ipo-sub-head">' +
          '<span>Subscription demand</span>' +
          (total != null ? '<b>Total ' + total.toFixed(2) + '×</b>' : '') +
        '</div>' +
        '<div class="ipo-sub-bars">' +
          rows.map(r => {
            const w = r.times <= 0 ? 0 : Math.min(100, Math.max(5, (Math.log10(r.times + 1) / Math.log10(maxTimes + 1)) * 100));
            const fullCls = r.times >= 1 ? "is-full" : "";
            return (
              '<div class="ipo-sub-row">' +
                '<span class="ipo-sub-lbl">' + safe(r.label) + '</span>' +
                '<span class="ipo-sub-track"><span class="ipo-sub-fill ' + fullCls + '" style="width:' + w.toFixed(1) + '%"></span></span>' +
                '<span class="ipo-sub-val">' + r.times.toFixed(2) + '×</span>' +
              '</div>'
            );
          }).join("") +
        '</div>' +
      '</div>'
    );
  }

  function renderOpenCards(rows) {
    return '<div class="ipo-card-grid">' + rows.map(x => {
      const k = itemKey(x);
      const tone = gmpTone(x.gmp);
      const statusText = x.status === "pre_apply" ? "Upcoming" : "Open now";
      const statusCls = x.status === "pre_apply" ? "upcoming" : "open";
      const dateNote = x.status === "pre_apply"
        ? "Opens " + fmtShortDate(x.start_date)
        : "Closes " + fmtShortDate(x.end_date);
      const officialUrl = safeUrl(x.source_url);
      const hl = highlightedKey && highlightedKey === k ? " is-highlighted" : "";

      return (
        '<article class="ipo-card is-gmp-' + tone + hl + '" id="ipo-card-' + safe(k) + '">' +
          '<div class="ipo-card-head">' +
            '<div class="ipo-card-id">' +
              '<h3 class="ipo-card-name">' + safe(x.company_name) + '</h3>' +
              '<div class="ipo-card-sub">' +
                '<span>' + safe(x.symbol || x.exchange || "IPO") + '</span>' +
                '<span aria-hidden="true">·</span>' +
                '<span>' + safe(x.segment || "—") + '</span>' +
                '<span aria-hidden="true">·</span>' +
                '<span>' + safe(x.exchange || "NSE") + '</span>' +
                (x.issue_category && x.issue_category !== "IPO" ? '<span aria-hidden="true">·</span><span>' + safe(x.issue_category) + '</span>' : '') +
              '</div>' +
            '</div>' +
            '<div class="ipo-card-status is-' + statusCls + '">' +
              '<strong>' + statusText + '</strong>' +
              '<span>' + dateNote + '</span>' +
            '</div>' +
          '</div>' +

          renderGmpBlock(x) +

          '<div class="ipo-facts">' +
            '<div class="ipo-fact">' +
              '<small>Price band</small>' +
              '<b>' + safe(fmtBand(x)) + '</b>' +
            '</div>' +
            '<div class="ipo-fact">' +
              '<small>Min. investment</small>' +
              '<b>' + money(x.min_investment) + '</b>' +
              (x.lot_size ? '<span>' + Number(x.lot_size).toLocaleString("en-IN") + ' shares / lot</span>' : '') +
            '</div>' +
            '<div class="ipo-fact">' +
              '<small>Issue size</small>' +
              '<b title="' + safe(x.issue_size_raw || x.issue_size || "") + '">' + safe(fmtIssueSize(x.issue_size)) + '</b>' +
            '</div>' +
            '<div class="ipo-fact">' +
              '<small>Subscription</small>' +
              '<b>' + (x.subscription_total != null ? Number(x.subscription_total).toFixed(2) + '×' : '—') + '</b>' +
              (x.status === "pre_apply" ? '<span>Not open yet</span>' : '') +
            '</div>' +
          '</div>' +

          renderSubBlock(x) +

          '<div class="ipo-card-foot">' +
            '<span>' + fmtShortDate(x.start_date) + ' – ' + fmtDate(x.end_date) +
              (x.issue_type ? ' · ' + safe(x.issue_type) : '') +
            '</span>' +
            (officialUrl
              ? '<a class="ipo-link" href="' + safe(officialUrl) + '" target="_blank" rel="noopener noreferrer">Exchange filing ↗</a>'
              : '') +
          '</div>' +
        '</article>'
      );
    }).join("") + '</div>';
  }

  function renderOpenTable(rows) {
    return (
      '<div class="ipo-table-wrap"><table class="ipo-table"><thead><tr>' +
        '<th>Company</th>' +
        '<th>Status &amp; dates</th>' +
        '<th class="r">Price band</th>' +
        '<th class="r">Min. lot</th>' +
        '<th class="r ipo-col-gmp">GMP (₹ / %)</th>' +
        '<th class="r">Est. listing</th>' +
        '<th>GMP updated</th>' +
        '<th class="r">Subscription</th>' +
      '</tr></thead><tbody>' +
      rows.map(x => {
        const k = itemKey(x);
        const tone = gmpTone(x.gmp);
        const fresh = freshnessInfo(x);
        const statusText = x.status === "pre_apply" ? "Upcoming" : "Open";
        return (
          '<tr id="ipo-card-' + safe(k) + '" class="' + (highlightedKey === k ? "is-highlighted" : "") + '">' +
            '<td>' +
              '<div class="ipo-company">' + safe(x.company_name) + '</div>' +
              '<div class="ipo-row-meta">' + safe(x.symbol || "—") + ' · ' + safe(x.segment || "—") + ' · ' + safe(x.exchange || "NSE") + '</div>' +
            '</td>' +
            '<td>' +
              '<div class="ipo-status-txt is-' + (x.status === "pre_apply" ? "upcoming" : "open") + '">' + statusText + '</div>' +
              '<div class="ipo-row-meta">' + fmtShortDate(x.start_date) + ' – ' + fmtShortDate(x.end_date) + '</div>' +
            '</td>' +
            '<td class="r ipo-num">' + safe(fmtBand(x)) + '</td>' +
            '<td class="r ipo-num">' +
              money(x.min_investment) +
              (x.lot_size ? '<div class="ipo-row-meta">' + Number(x.lot_size).toLocaleString("en-IN") + ' sh</div>' : '') +
            '</td>' +
            '<td class="r ipo-num ipo-col-gmp is-' + tone + '">' +
              (x.gmp == null
                ? '<span class="ipo-muted">—</span>'
                : '<strong>' + gmpArrow(x.gmp) + signedMoney(x.gmp) + '</strong><div class="ipo-row-pct">' + pct(x.gmp_pct) + '</div>') +
            '</td>' +
            '<td class="r ipo-num">' + (x.gmp_implied_price != null ? money(x.gmp_implied_price) : '—') + '</td>' +
            '<td class="ipo-num">' +
              (x.gmp == null
                ? '<span class="ipo-muted">No quote</span>'
                : fmtDateTime(x.gmp_as_of) + '<div class="ipo-row-meta"><span class="ipo-fresh-txt is-' + fresh.cls + '">' + safe(fresh.label) + '</span> · ' + safe(x.gmp_source || "") + fresh.providerHtml + '</div>') +
            '</td>' +
            '<td class="r ipo-num">' +
              (x.subscription_total != null ? Number(x.subscription_total).toFixed(2) + '×' : '—') +
            '</td>' +
          '</tr>'
        );
      }).join("") +
      '</tbody></table></div>'
    );
  }

  function renderClosedCards(rows) {
    return '<div class="ipo-card-grid">' + rows.map(x => {
      const hasListing = x.listing_gain != null && !Number.isNaN(Number(x.listing_gain));
      const tone = hasListing ? gmpTone(x.listing_gain) : "na";
      const hasGmp = x.gmp != null && !Number.isNaN(Number(x.gmp));
      const gTone = gmpTone(x.gmp);
      const officialUrl = safeUrl(x.source_url);

      return (
        '<article class="ipo-card is-closed is-gmp-' + tone + '">' +
          '<div class="ipo-card-head">' +
            '<div class="ipo-card-id">' +
              '<h3 class="ipo-card-name">' + safe(x.company_name) + '</h3>' +
              '<div class="ipo-card-sub">' +
                '<span>' + safe(x.symbol || "—") + '</span>' +
                '<span aria-hidden="true">·</span>' +
                '<span>' + safe(x.segment || "—") + '</span>' +
                '<span aria-hidden="true">·</span>' +
                '<span>' + safe(x.exchange || "NSE") + '</span>' +
              '</div>' +
            '</div>' +
            '<div class="ipo-card-status is-closed">' +
              '<strong>' + (hasListing ? 'Listed' : 'Awaiting listing') + '</strong>' +
              '<span>' + (x.listing_date ? fmtShortDate(x.listing_date) : 'Closed ' + fmtShortDate(x.end_date)) + '</span>' +
            '</div>' +
          '</div>' +

          '<div class="ipo-gmp-band is-' + tone + '">' +
            '<div class="ipo-gmp-top">' +
              '<div class="ipo-gmp-primary">' +
                '<span class="ipo-gmp-kicker">Actual listing gain / loss</span>' +
                '<div class="ipo-gmp-figures">' +
                  (hasListing
                    ? '<strong class="ipo-gmp-rs">' + gmpArrow(x.listing_gain) + signedMoney(x.listing_gain) + '</strong><span class="ipo-gmp-pct">' + pct(x.listing_gain_pct) + '</span>'
                    : '<strong class="ipo-gmp-na-val">Pending exchange open price</strong>') +
                '</div>' +
              '</div>' +
              (hasGmp ? (
                '<div class="ipo-vs-gmp">' +
                  '<small>Pre-listing GMP</small>' +
                  '<strong class="is-' + gTone + '">' + signedMoney(x.gmp) + ' (' + pct(x.gmp_pct, 1) + ')</strong>' +
                '</div>'
              ) : '') +
            '</div>' +
          '</div>' +

          '<div class="ipo-facts is-3">' +
            '<div class="ipo-fact">' +
              '<small>Issue price</small>' +
              '<b>' + money(x.issue_price) + '</b>' +
            '</div>' +
            '<div class="ipo-fact">' +
              '<small>Listing open</small>' +
              '<b>' + (x.listing_price != null ? money(x.listing_price) : 'Pending') + '</b>' +
            '</div>' +
            '<div class="ipo-fact">' +
              '<small>Listing date</small>' +
              '<b>' + fmtDate(x.listing_date) + '</b>' +
            '</div>' +
          '</div>' +

          '<div class="ipo-card-foot">' +
            '<span>Issue window: ' + fmtShortDate(x.start_date) + ' – ' + fmtShortDate(x.end_date) +
              (x.listing_price_basis ? ' · ' + safe(x.listing_price_basis) : '') +
            '</span>' +
            (officialUrl
              ? '<a class="ipo-link" href="' + safe(officialUrl) + '" target="_blank" rel="noopener noreferrer">Exchange filing ↗</a>'
              : '') +
          '</div>' +
        '</article>'
      );
    }).join("") + '</div>';
  }

  function renderClosedTable(rows) {
    return (
      '<div class="ipo-table-wrap"><table class="ipo-table"><thead><tr>' +
        '<th>Company</th>' +
        '<th>Listing date</th>' +
        '<th class="r">Issue price</th>' +
        '<th class="r">Listing open</th>' +
        '<th class="r ipo-col-gmp">Actual gain / loss</th>' +
        '<th class="r">Pre-listing GMP</th>' +
      '</tr></thead><tbody>' +
      rows.map(x => {
        const hasListing = x.listing_gain != null && !Number.isNaN(Number(x.listing_gain));
        const tone = hasListing ? gmpTone(x.listing_gain) : "na";
        const gTone = gmpTone(x.gmp);
        return (
          '<tr>' +
            '<td>' +
              '<div class="ipo-company">' + safe(x.company_name) + '</div>' +
              '<div class="ipo-row-meta">' + safe(x.symbol || "—") + ' · ' + safe(x.segment || "—") + ' · ' + safe(x.exchange || "NSE") + '</div>' +
            '</td>' +
            '<td class="ipo-num">' + fmtDate(x.listing_date) + '</td>' +
            '<td class="r ipo-num">' + money(x.issue_price) + '</td>' +
            '<td class="r ipo-num">' + (x.listing_price != null ? money(x.listing_price) : '<span class="ipo-muted">Pending</span>') + '</td>' +
            '<td class="r ipo-num ipo-col-gmp is-' + tone + '">' +
              (hasListing
                ? '<strong>' + gmpArrow(x.listing_gain) + signedMoney(x.listing_gain) + '</strong><div class="ipo-row-pct">' + pct(x.listing_gain_pct) + '</div>'
                : '<span class="ipo-muted">Pending</span>') +
            '</td>' +
            '<td class="r ipo-num is-' + gTone + '">' +
              (x.gmp != null ? signedMoney(x.gmp) + '<div class="ipo-row-meta">' + pct(x.gmp_pct, 1) + '</div>' : '<span class="ipo-muted">—</span>') +
            '</td>' +
          '</tr>'
        );
      }).join("") +
      '</tbody></table></div>'
    );
  }

  function renderEmpty(msg, showReset) {
    return (
      '<div class="ipo-empty">' +
        '<div>' + safe(msg) + '</div>' +
        (showReset ? '<button type="button" class="ipo-reset-btn" onclick="ipoResetFilters()">Reset filters</button>' : '') +
      '</div>'
    );
  }

  window.ipoSetView = mode => {
    viewMode = mode === "table" ? "table" : "cards";
    $("ipoViewCards")?.classList.toggle("on", viewMode === "cards");
    $("ipoViewTable")?.classList.toggle("on", viewMode === "table");
    $("ipoViewCards")?.setAttribute("aria-pressed", String(viewMode === "cards"));
    $("ipoViewTable")?.setAttribute("aria-pressed", String(viewMode === "table"));
    window.ipoRender();
  };

  window.ipoToggleGmpOnly = () => {
    gmpOnly = !gmpOnly;
    const btn = $("ipoGmpOnlyBtn");
    if (btn) {
      btn.classList.toggle("on", gmpOnly);
      btn.setAttribute("aria-pressed", String(gmpOnly));
    }
    window.ipoRender();
  };

  window.ipoResetFilters = () => {
    if ($("ipoSearch")) $("ipoSearch").value = "";
    if ($("ipoSegment")) $("ipoSegment").value = "all";
    if ($("ipoStatus")) $("ipoStatus").value = "all";
    gmpOnly = false;
    const btn = $("ipoGmpOnlyBtn");
    if (btn) {
      btn.classList.remove("on");
      btn.setAttribute("aria-pressed", "false");
    }
    window.ipoRender();
  };

  window.ipoJumpTo = key => {
    if (activeTab !== "open") window.ipoSetTab("open");
    if (gmpOnly || ($("ipoSearch")?.value || "") || ($("ipoSegment")?.value || "all") !== "all" || ($("ipoStatus")?.value || "all") !== "all") {
      window.ipoResetFilters();
    }
    highlightedKey = key;
    window.ipoRender();
    const target = document.getElementById("ipo-card-" + key);
    if (target) {
      target.scrollIntoView({ behavior: "smooth", block: "center" });
      setTimeout(() => {
        if (highlightedKey === key) {
          highlightedKey = null;
          target.classList.remove("is-highlighted");
        }
      }, 2200);
    }
  };

  window.ipoRender = () => {
    if (!payload) return;
    renderSpotlight();

    const openRows = getFiltered("open");
    const openWrap = $("ipoOpenTable");
    if (openWrap) {
      openWrap.innerHTML = !openRows.length
        ? renderEmpty(
            payload.open.length ? "No current IPOs match your filters." : "No current or upcoming issues were returned by NSE/BSE sources.",
            Boolean(payload.open.length)
          )
        : (viewMode === "table" ? renderOpenTable(openRows) : renderOpenCards(openRows));
    }

    const closedRows = getFiltered("closed");
    const closedWrap = $("ipoClosedTable");
    if (closedWrap) {
      closedWrap.innerHTML = !closedRows.length
        ? renderEmpty(
            payload.closed.length ? "No recently closed IPOs match your filters." : "No IPOs closed within the last 30 days.",
            Boolean(payload.closed.length)
          )
        : (viewMode === "table" ? renderClosedTable(closedRows) : renderClosedCards(closedRows));
    }

    const openCountNote = $("ipoOpenShowing");
    if (openCountNote) {
      openCountNote.textContent = "Showing " + openRows.length + " of " + payload.open.length + " issues";
    }
  };

  window.ipoSetTab = tab => {
    activeTab = tab === "closed" ? "closed" : "open";
    const isOpen = activeTab === "open";
    $("ipoTabOpen")?.classList.toggle("active", isOpen);
    $("ipoTabClosed")?.classList.toggle("active", !isOpen);
    $("ipoTabOpen")?.setAttribute("aria-selected", String(isOpen));
    $("ipoTabClosed")?.setAttribute("aria-selected", String(!isOpen));
    if ($("ipoOpenPanel")) $("ipoOpenPanel").hidden = !isOpen;
    if ($("ipoClosedPanel")) $("ipoClosedPanel").hidden = isOpen;
    if ($("ipoStatus")) $("ipoStatus").disabled = !isOpen;
    ["ipoSearch", "ipoSegment", "ipoStatus", "ipoGmpOnlyBtn"].forEach(id => {
      const el = $(id);
      if (el) el.hidden = !isOpen;
    });
    const sortSelect = $("ipoSort");
    if (sortSelect) {
      Array.from(sortSelect.options).forEach(option => {
        option.hidden = !isOpen && !["closed_date_desc", "gmp_pct_desc"].includes(option.value);
      });
      // Recently Closed must always open sorted by the most recent closing date.
      // Do not preserve the Open tab GMP sort when switching tabs.
      if (!isOpen) {
        sortSelect.value = "closed_date_desc";
      } else if (sortSelect.value === "closed_date_desc") {
        sortSelect.value = "gmp_pct_desc";
      }
    }
    window.ipoRender();
  };

  window.ipoLoad = async force => {
    if (loading) return;
    if (payload && !force) {
      window.ipoRender();
      return;
    }
    loading = true;
    if ($("ipoUpdated")) $("ipoUpdated").textContent = "Refreshing IPO and GMP data…";
    try {
      const r = await fetch(new URL("ipo/data.json", document.baseURI).toString() + (force ? "?t=" + Date.now() : ""), { cache: "no-store" });
      if (!r.ok) throw new Error("IPO data request failed (" + r.status + ")");
      const d = await r.json();
      if (!d || !Array.isArray(d.open) || !Array.isArray(d.closed)) throw new Error("Unexpected IPO data format");
      payload = d;

      const openNow = d.open.filter(x => x.status !== "pre_apply").length;
      const upcoming = d.open.length - openNow;
      if ($("ipoOpenCount")) $("ipoOpenCount").textContent = d.open.length;
      if ($("ipoOpenSub")) $("ipoOpenSub").textContent = openNow + " open now · " + upcoming + " upcoming";

      const gs = d.gmp_summary || {};
      const matched = gs.matched == null ? d.open.filter(x => x.gmp != null).length : gs.matched;
      if ($("ipoGmpCoverage")) $("ipoGmpCoverage").textContent = matched + " / " + d.open.length;
      if ($("ipoGmpFreshSub")) {
        // Recalculate from each quote's actual timestamp; the published
        // ingestion summary becomes stale as soon as time passes.
        const quotedRows = d.open.filter(x => x.gmp != null);
        const freshCount = quotedRows.filter(x => freshnessInfo(x).state === "fresh").length;
        const delayedCount = quotedRows.filter(x => freshnessInfo(x).state === "delayed").length;
        const staleCount = quotedRows.filter(x => freshnessInfo(x).state === "stale").length;
        const unknownCount = quotedRows.filter(x => freshnessInfo(x).state === "unknown").length;
        const parts = [freshCount + " fresh"];
        if (delayedCount) parts.push(delayedCount + " delayed");
        if (staleCount) parts.push(staleCount + " older");
        if (unknownCount) parts.push(unknownCount + " time unknown");
        $("ipoGmpFreshSub").textContent = parts.join(" · ");
      }

      const quoted = d.open
        .filter(x => x.gmp_pct != null && !Number.isNaN(Number(x.gmp_pct)))
        .sort((a, b) => Number(b.gmp_pct) - Number(a.gmp_pct));
      const topGmp = quoted[0];
      if ($("ipoTopGmp")) {
        $("ipoTopGmp").textContent = topGmp ? pct(topGmp.gmp_pct, 1) : "—";
        $("ipoTopGmp").classList.toggle("is-pos", Boolean(topGmp && Number(topGmp.gmp) > 0));
        $("ipoTopGmp").classList.toggle("is-neg", Boolean(topGmp && Number(topGmp.gmp) < 0));
      }
      if ($("ipoTopGmpSub")) {
        $("ipoTopGmpSub").textContent = topGmp
          ? String(topGmp.company_name || "").replace(/\s+Limited$/i, "") + " · " + signedMoney(topGmp.gmp)
          : "No open GMP quotes yet";
      }

      const listed = d.closed.filter(x => x.listing_gain_pct != null && !Number.isNaN(Number(x.listing_gain_pct)));
      const avg = listed.length ? listed.reduce((a, x) => a + Number(x.listing_gain_pct), 0) / listed.length : null;
      if ($("ipoAvgGain")) {
        $("ipoAvgGain").textContent = avg == null ? "—" : pct(avg, 2);
        $("ipoAvgGain").classList.toggle("is-pos", avg != null && avg > 0);
        $("ipoAvgGain").classList.toggle("is-neg", avg != null && avg < 0);
      }
      if ($("ipoClosedSub")) {
        $("ipoClosedSub").textContent = listed.length + " listed · " + d.closed.length + " closed (30d)";
      }

      const ga = d.gmp_accuracy || {};
      const accEl = $("ipoGmpAccuracyLine");
      if (accEl) {
        if (ga.directional_accuracy_pct != null) {
          accEl.textContent =
            "Retrospective GMP track record: " +
            Number(ga.directional_accuracy_pct).toFixed(1) + "% direction accuracy across " +
            Number(ga.sample_size || 0) + " past IPOs · Avg difference " +
            money(ga.avg_absolute_error_per_share) + " / share (past only, not predictive).";
        } else {
          accEl.textContent = "Retrospective GMP track record: building historical sample from listed IPOs.";
        }
      }

      if ($("ipoOpenTabCount")) $("ipoOpenTabCount").textContent = d.open.length;
      if ($("ipoClosedTabCount")) $("ipoClosedTabCount").textContent = d.closed.length;

      const t = d.generated_at_utc ? new Date(d.generated_at_utc) : null;
      if ($("ipoUpdated")) {
        $("ipoUpdated").textContent = t && !Number.isNaN(t.getTime())
          ? "Updated " + t.toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" })
          : "Update time unavailable";
      }

      window.ipoRender();
    } catch (e) {
      if ($("ipoUpdated")) $("ipoUpdated").textContent = "Data unavailable";
      const m = '<div class="ipo-error">' + safe(e.message) + '. Please retry shortly.</div>';
      if ($("ipoOpenTable")) $("ipoOpenTable").innerHTML = m;
      if ($("ipoClosedTable")) $("ipoClosedTable").innerHTML = m;
    } finally {
      loading = false;
    }
  };

  const oldGo = window.go;
  if (typeof oldGo === "function") {
    window.go = function (page, ...args) {
      const out = oldGo.call(this, page, ...args);
      if (page === "ipo") window.ipoLoad(false);
      return out;
    };
  }

  document.addEventListener("DOMContentLoaded", () => {
    $("ipoSearch")?.addEventListener("input", window.ipoRender);
    $("ipoSegment")?.addEventListener("change", window.ipoRender);
    $("ipoStatus")?.addEventListener("change", window.ipoRender);
    $("ipoSort")?.addEventListener("change", window.ipoRender);
  });
})();