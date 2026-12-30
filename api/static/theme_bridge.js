/* AT Fib Studio — Universal Embed Mode & Groww Light / Kite Dark Theme Bridge */
(function () {
  const params = new URLSearchParams(window.location.search);
  const isEmbed = params.get("embed") === "1" || window.self !== window.top;
  const startTheme = params.get("theme") || localStorage.getItem("at_theme") || "light";

  const styleEl = document.createElement("style");
  styleEl.id = "at-theme-bridge-style";
  styleEl.textContent = `
    /* Hide duplicate outer chrome when embedded inside the unified top-tab shell */
    body.at-embed .navbar,
    body.at-embed .marquee-bar,
    body.at-embed .ticker-bar,
    body.at-embed .ticker,
    body.at-embed #bgCanvas,
    body.at-embed footer,
    body.at-embed .topbar .brand,
    body.at-embed .topbar a.tab {
      display: none !important;
    }
    body.at-embed .topbar {
      top: 0 !important;
    }
    body.at-embed .wrap {
      padding-top: 14px !important;
      padding-bottom: 32px !important;
    }

    /* GROWW / ZERODHA CLEAN LIGHT THEME */
    html[data-at-theme="light"], html[data-at-theme="light"] body {
      --bg: #f4f6f9 !important;
      --bg-grad: none !important;
      --surface: #ffffff !important;
      --surface-hi: #ffffff !important;
      --card: #ffffff !important;
      --card2: #f8fafc !important;
      --soft: #f1f5f9 !important;
      --border: #e5e9f0 !important;
      --border-hi: #cbd5e1 !important;
      --text: #121826 !important;
      --muted: #5f6b7a !important;
      --green: #00b386 !important;
      --green-dim: rgba(0, 179, 134, 0.12) !important;
      --green-bg: rgba(0, 179, 134, 0.12) !important;
      --red: #eb5b3c !important;
      --red-dim: rgba(235, 91, 60, 0.11) !important;
      --red-bg: rgba(235, 91, 60, 0.11) !important;
      --amber: #d97706 !important;
      --amber-dim: rgba(217, 119, 6, 0.11) !important;
      --amber-bg: rgba(217, 119, 6, 0.11) !important;
      --accent: #387ed1 !important;
      --accent2: #00b386 !important;
      background: #f4f6f9 !important;
      background-image: none !important;
      color: #121826 !important;
    }
    html[data-at-theme="light"] #bgCanvas { display: none !important; }
    html[data-at-theme="light"] .card,
    html[data-at-theme="light"] .hero,
    html[data-at-theme="light"] .cat-card,
    html[data-at-theme="light"] .cmd-hero,
    html[data-at-theme="light"] .story-card,
    html[data-at-theme="light"] .decision,
    html[data-at-theme="light"] .h-card,
    html[data-at-theme="light"] .m-card,
    html[data-at-theme="light"] .consensus-bar,
    html[data-at-theme="light"] .topbar,
    html[data-at-theme="light"] .navbar {
      background: #ffffff !important;
      border-color: #e5e9f0 !important;
      box-shadow: 0 2px 10px rgba(15, 23, 42, 0.04) !important;
      color: #121826 !important;
    }
    html[data-at-theme="light"] .kpi,
    html[data-at-theme="light"] .p-cell,
    html[data-at-theme="light"] .s-box,
    html[data-at-theme="light"] .r-tile,
    html[data-at-theme="light"] .gate-row,
    html[data-at-theme="light"] .checklist li,
    html[data-at-theme="light"] .news-item,
    html[data-at-theme="light"] .doc-link,
    html[data-at-theme="light"] .broker-card,
    html[data-at-theme="light"] .alert-card,
    html[data-at-theme="light"] .step-card,
    html[data-at-theme="light"] .stat-box,
    html[data-at-theme="light"] .fib-row,
    html[data-at-theme="light"] .proof-item,
    html[data-at-theme="light"] .pstat,
    html[data-at-theme="light"] .chk-row,
    html[data-at-theme="light"] .h-sum,
    html[data-at-theme="light"] .stat,
    html[data-at-theme="light"] .bar-box,
    html[data-at-theme="light"] .lead-row,
    html[data-at-theme="light"] .score-pill,
    html[data-at-theme="light"] .s-row {
      background: #f8fafc !important;
      border-color: #e5e9f0 !important;
      color: #121826 !important;
    }
    html[data-at-theme="light"] .banner.LONG {
      background: rgba(0, 179, 134, 0.1) !important;
      border-color: #00b386 !important;
      color: #121826 !important;
    }
    html[data-at-theme="light"] .banner.SHORT {
      background: rgba(235, 91, 60, 0.1) !important;
      border-color: #eb5b3c !important;
      color: #121826 !important;
    }
    html[data-at-theme="light"] .banner.HOLD {
      background: rgba(217, 119, 6, 0.08) !important;
      border-color: #d97706 !important;
      color: #121826 !important;
    }
    html[data-at-theme="light"] .btn-green {
      background: #00b386 !important;
      color: #ffffff !important;
      border-color: #00b386 !important;
    }
    html[data-at-theme="light"] .btn-red {
      background: #eb5b3c !important;
      color: #ffffff !important;
      border-color: #eb5b3c !important;
    }
    html[data-at-theme="light"] .decision.LONG {
      background: linear-gradient(145deg, rgba(0, 179, 134, 0.1), #ffffff 60%) !important;
      border-color: rgba(0, 179, 134, 0.5) !important;
    }
    html[data-at-theme="light"] .decision.SHORT {
      background: linear-gradient(145deg, rgba(235, 91, 60, 0.1), #ffffff 60%) !important;
      border-color: rgba(235, 91, 60, 0.5) !important;
    }
    html[data-at-theme="light"] .decision.HOLD {
      background: linear-gradient(145deg, rgba(217, 119, 6, 0.08), #ffffff 60%) !important;
      border-color: rgba(217, 119, 6, 0.45) !important;
    }
    html[data-at-theme="light"] .note {
      background: rgba(56, 126, 209, 0.08) !important;
      color: #1e3a5f !important;
      border-color: rgba(56, 126, 209, 0.28) !important;
    }
    html[data-at-theme="light"] .search-input,
    html[data-at-theme="light"] input,
    html[data-at-theme="light"] select,
    html[data-at-theme="light"] textarea,
    html[data-at-theme="light"] .seg {
      background: #f8fafc !important;
      border-color: #d6dde6 !important;
      color: #121826 !important;
    }
    html[data-at-theme="light"] .dropdown {
      background: #ffffff !important;
      border-color: #cbd5e1 !important;
      box-shadow: 0 12px 30px rgba(15, 23, 42, 0.14) !important;
    }
    html[data-at-theme="light"] th {
      background: #f1f5f9 !important;
      color: #475569 !important;
      border-bottom-color: #e2e8f0 !important;
    }
    html[data-at-theme="light"] td {
      color: #1e293b !important;
      border-bottom-color: #eef2f6 !important;
    }
    html[data-at-theme="light"] tr.fin-bold td {
      background: rgba(0, 179, 134, 0.06) !important;
      color: #0f172a !important;
    }
    html[data-at-theme="light"] tr.watching-row {
      background: rgba(0, 179, 134, 0.09) !important;
    }
    html[data-at-theme="light"] .chip,
    html[data-at-theme="light"] .stab,
    html[data-at-theme="light"] .tab,
    html[data-at-theme="light"] .btn:not(.primary):not(.active-toggle):not(.green):not(.red):not(.btn-green):not(.btn-red) {
      background: #ffffff !important;
      border-color: #dbe2ea !important;
      color: #334155 !important;
    }
    html[data-at-theme="light"] .stab.active,
    html[data-at-theme="light"] .tab.active,
    html[data-at-theme="light"] .chip.active,
    html[data-at-theme="light"] .btn.active-toggle {
      background: #00b386 !important;
      border-color: #00b386 !important;
      color: #ffffff !important;
    }
    html[data-at-theme="light"] .btn.primary,
    html[data-at-theme="light"] .btn-primary {
      background: #00b386 !important;
      color: #ffffff !important;
      border-color: #00b386 !important;
      box-shadow: 0 2px 8px rgba(0, 179, 134, 0.25) !important;
    }
    html[data-at-theme="light"] .btn.green {
      background: rgba(0, 179, 134, 0.12) !important;
      color: #008564 !important;
      border-color: rgba(0, 179, 134, 0.4) !important;
    }
    html[data-at-theme="light"] .pill.UNDERVALUED,
    html[data-at-theme="light"] .pill.BUY,
    html[data-at-theme="light"] .pill.LONG { background: #00b386 !important; color: #fff !important; }
    html[data-at-theme="light"] .pill.OVERVALUED,
    html[data-at-theme="light"] .pill.AVOID,
    html[data-at-theme="light"] .pill.SHORT,
    html[data-at-theme="light"] .pill.SELL { background: #eb5b3c !important; color: #fff !important; }
    html[data-at-theme="light"] .pill.src { background: rgba(0, 179, 134, 0.1) !important; color: #007d5e !important; border-color: rgba(0, 179, 134, 0.3) !important; }
    html[data-at-theme="light"] .pill.INSUFFICIENT { background: #e8edf3 !important; color: #334155 !important; }
    html[data-at-theme="light"] .pill.FAIR,
    html[data-at-theme="light"] .pill.FAIRLY,
    html[data-at-theme="light"] .pill.HOLD { background: #fef3c7 !important; color: #92400e !important; border: 1px solid #fcd34d !important; }
    html[data-at-theme="light"] .ex-tag { background: #eef2f6 !important; color: #334155 !important; }
    html[data-at-theme="light"] .ex-tag.NSE { background: #e0f2fe !important; color: #0369a1 !important; }
    html[data-at-theme="light"] .ex-tag.BSE { background: #fef3c7 !important; color: #b45309 !important; }
    html[data-at-theme="light"] .drv-chip { background: #eff6ff !important; border-color: #bfdbfe !important; color: #1d4ed8 !important; }
    html[data-at-theme="light"] .hero h1 span {
      background: linear-gradient(90deg, #008a66, #2563eb) !important;
      -webkit-background-clip: text !important;
      background-clip: text !important;
      color: transparent !important;
    }
    html[data-at-theme="light"] .doc-group h4 { color: #2563eb !important; }
    html[data-at-theme="light"] .doc-link,
    html[data-at-theme="light"] .story-text,
    html[data-at-theme="light"] .s-box p,
    html[data-at-theme="light"] .m-gist,
    html[data-at-theme="light"] .news-item a,
    html[data-at-theme="light"] .dec-lines,
    html[data-at-theme="light"] .chart-tip,
    html[data-at-theme="light"] .chk-title,
    html[data-at-theme="light"] .h-sum,
    html[data-at-theme="light"] td:first-child {
      color: #1e293b !important;
    }
    html[data-at-theme="light"] .prebuy-strip { background: #fffbeb !important; border-color: #fde68a !important; }
    html[data-at-theme="light"] .story-card { background: linear-gradient(145deg, #f0fdf9, #ffffff 55%, #f0f9ff) !important; border-color: #cbd5e1 !important; }
    html[data-at-theme="light"] .doc-link:hover { border-color: #00b386 !important; color: #007d5e !important; }
    html[data-at-theme="light"] .news-item a:hover { color: #2563eb !important; }
    html[data-at-theme="light"] .g { color: #008a66 !important; }
    html[data-at-theme="light"] .r { color: #d64527 !important; }
    html[data-at-theme="light"] .a { color: #b45309 !important; }
    html[data-at-theme="light"] .stat-pill { background: #e0f2fe !important; border-color: #bae6fd !important; color: #0369a1 !important; }
    html[data-at-theme="light"] .live-quote-box { background: #f8fafc !important; border-color: #cbd5e1 !important; color: #121826 !important; }
    html[data-at-theme="light"] .cmd-hero.UNDERVALUED { background: linear-gradient(145deg, rgba(0,179,134,0.08), #ffffff 55%) !important; }
    html[data-at-theme="light"] .cmd-hero.OVERVALUED { background: linear-gradient(145deg, rgba(235,91,60,0.07), #ffffff 55%) !important; }
    html[data-at-theme="light"] .cmd-hero.FAIRLY { background: linear-gradient(145deg, rgba(217,119,6,0.07), #ffffff 55%) !important; }
    html[data-at-theme="light"] .cmd-hero::before { display: none !important; }
    html[data-at-theme="light"] .tv-frame,
    html[data-at-theme="light"] .chart-box {
      background: #ffffff !important;
      border-color: #e5e9f0 !important;
    }
    html[data-at-theme="light"] #tvOhlcHud {
      background: rgba(255, 255, 255, 0.92) !important;
      color: #1e293b !important;
      border-color: #cbd5e1 !important;
    }
    html[data-at-theme="light"] .big-tag.HOLD { background: #f59e0b !important; color: #fff !important; }
    html[data-at-theme="light"] .ret-box { background: #f8fafc !important; border-color: #e5e9f0 !important; }
    html[data-at-theme="light"] svg:not(.chart-svg) { background: #ffffff !important; border-color: #e5e9f0 !important; }
    html[data-at-theme="light"] .gauge-pin { background: #121826 !important; box-shadow: 0 0 0 2px #fff !important; }
    html[data-at-theme="light"] .speed-pill { background: rgba(0, 179, 134, 0.12) !important; color: #007d5e !important; border-color: rgba(0, 179, 134, 0.35) !important; }

    /* UNIVERSAL MOBILE APP-LIKE RESPONSIVE POLISH (<= 768px) */
    @media (max-width: 768px) {
      body { -webkit-text-size-adjust: 100%; }
      .wrap { padding: 10px 10px 26px !important; }
      .card, .hero, .cmd-hero, .story-card {
        padding: 13px !important;
        border-radius: 12px !important;
        margin-bottom: 10px !important;
      }
      .card-head { gap: 8px !important; }
      .card-head h3 { font-size: 14.5px !important; }
      .kpis { grid-template-columns: repeat(2, 1fr) !important; gap: 8px !important; }
      .kpi { padding: 10px !important; border-radius: 10px !important; }
      .kpi .val { font-size: 16.5px !important; }
      .table-wrap { -webkit-overflow-scrolling: touch; }
      table { font-size: 11.8px !important; }
      th, td { padding: 7px 8px !important; }
      input[type="text"], input[type="number"], input:not([type]), select, textarea {
        font-size: 16px !important;
      }
      .subtabs, .chips { flex-wrap: nowrap !important; overflow-x: auto !important; -webkit-overflow-scrolling: touch; scrollbar-width: none; padding-bottom: 2px; }
      .subtabs::-webkit-scrollbar, .chips::-webkit-scrollbar { display: none; }
      .stab, .chip { flex-shrink: 0 !important; }
      .modal { padding: 15px !important; border-radius: 14px !important; max-height: 92dvh !important; }
      .two-col, .grid-2, .grid2 { grid-template-columns: 1fr !important; }
      .tv-frame, .chart-box { height: 280px !important; }
    }
  `;
  document.head.appendChild(styleEl);

  function applyTheme(t) {
    const mode = t === "dark" ? "dark" : "light";
    document.documentElement.setAttribute("data-at-theme", mode);
    if (typeof window.LW_CHART !== "undefined" && window.LW_CHART && window.LW_CHART.applyOptions) {
      window.LW_CHART.applyOptions(
        mode === "light"
          ? {
              layout: { background: { color: "#ffffff" }, textColor: "#475569" },
              grid: { vertLines: { color: "#f1f5f9" }, horzLines: { color: "#f1f5f9" } },
              rightPriceScale: { borderColor: "#e2e8f0" },
              timeScale: { borderColor: "#e2e8f0" },
            }
          : {
              layout: { background: { color: "#060b14" }, textColor: "#94a3b8" },
              grid: { vertLines: { color: "rgba(148,163,184,0.07)" }, horzLines: { color: "rgba(148,163,184,0.07)" } },
              rightPriceScale: { borderColor: "rgba(148,163,184,0.18)" },
              timeScale: { borderColor: "rgba(148,163,184,0.18)" },
            }
      );
    }
  }

  function boot() {
    if (isEmbed) document.body.classList.add("at-embed");
    applyTheme(startTheme);
  }
  if (document.body) boot();
  else document.addEventListener("DOMContentLoaded", boot);

  window.addEventListener("message", (ev) => {
    if (ev && ev.data && ev.data.type === "AT_THEME") {
      applyTheme(ev.data.theme);
    }
  });
})();
