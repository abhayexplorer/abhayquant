/* AbhayQuant — Institutional IBM Plex Sans Theme Bridge (Slate-Obsidian Dark default + Cool Crisp Light)
   Principle: Green / amber / red mean market direction only. Buttons and menus use --action. */
(function () {
  const params = new URLSearchParams(window.location.search);
  const isEmbed = params.get("embed") === "1" || window.self !== window.top;
  let startTheme = params.get("theme");
  if (!startTheme) {
    try { startTheme = localStorage.getItem("aq_theme_v2"); } catch (e) {}
  }
  startTheme = startTheme === "light" ? "light" : "dark";

  // Inject IBM Plex Sans Variable font cleanly into every sub-page
  if (!document.querySelector('link[data-aq-plex]')) {
    const fl = document.createElement("link");
    fl.rel = "stylesheet";
    fl.href = "https://cdn.jsdelivr.net/npm/@fontsource-variable/ibm-plex-sans/index.css";
    fl.setAttribute("data-aq-plex", "1");
    document.head.appendChild(fl);
  }

  const styleEl = document.createElement("style");
  styleEl.id = "at-theme-bridge-style";
  styleEl.textContent = `
    /* Hide duplicate outer chrome when embedded inside shell */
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
    body.at-embed .topbar { top: 0 !important; }
    body.at-embed .wrap { padding-top: 14px !important; padding-bottom: 32px !important; }

    /* Shared typography & institutional flatness */
    html, body {
      font-family: "IBM Plex Sans Variable", "IBM Plex Sans", "Segoe UI", Roboto, sans-serif !important;
      font-variant-numeric: tabular-nums;
    }
    #bgCanvas { display: none !important; }
    .cmd-hero::before { display: none !important; }

    /* ===== LIGHT THEME (Cool Crisp Slate) ===== */
    html[data-at-theme="light"], html[data-at-theme="light"] body {
      --bg: #f3f5f8 !important;
      --bg-grad: none !important;
      --surface: #ffffff !important;
      --surface-hi: #ffffff !important;
      --card: #ffffff !important;
      --card2: #f3f5f8 !important;
      --soft: #f3f5f8 !important;
      --line: #dfe4ec !important;
      --line2: #c3ccd9 !important;
      --border: #dfe4ec !important;
      --border-hi: #c3ccd9 !important;
      --text: #17233c !important;
      --muted: #566278 !important;
      --link: #2457a6 !important;
      --action: #17233c !important;
      --action-ink: #ffffff !important;
      --up: #008060 !important;
      --down: #c93c20 !important;
      --mid: #a34a08 !important;
      --green: #008060 !important;
      --green-dim: #cdeadd !important;
      --green-bg: rgba(0, 128, 96, 0.10) !important;
      --red: #c93c20 !important;
      --red-dim: #f8d5cc !important;
      --red-bg: rgba(201, 60, 32, 0.10) !important;
      --amber: #a34a08 !important;
      --amber-dim: #f6e6bf !important;
      --amber-bg: rgba(163, 74, 8, 0.10) !important;
      --accent: #2457a6 !important;
      --accent2: #008060 !important;
      --zu: #cdeadd !important;
      --zf: #f6e6bf !important;
      --zo: #f8d5cc !important;
      background: #f3f5f8 !important;
      background-image: none !important;
      color: #17233c !important;
    }

    /* ===== DARK THEME (Institutional Slate-Obsidian — DEFAULT) ===== */
    html[data-at-theme="dark"], html[data-at-theme="dark"] body {
      --bg: #080d12 !important;
      --bg-grad: none !important;
      --surface: #0f161d !important;
      --surface-hi: #18222b !important;
      --card: #0f161d !important;
      --card2: #18222b !important;
      --soft: #18222b !important;
      --line: #212d38 !important;
      --line2: #364653 !important;
      --border: #212d38 !important;
      --border-hi: #364653 !important;
      --text: #e6edf2 !important;
      --muted: #94a4b1 !important;
      --link: #86b8ea !important;
      --action: #e6edf2 !important;
      --action-ink: #080d12 !important;
      --up: #2fbf83 !important;
      --down: #f4665a !important;
      --mid: #e5b04c !important;
      --green: #2fbf83 !important;
      --green-dim: rgba(47, 191, 131, 0.14) !important;
      --green-bg: rgba(47, 191, 131, 0.12) !important;
      --red: #f4665a !important;
      --red-dim: rgba(244, 102, 90, 0.14) !important;
      --red-bg: rgba(244, 102, 90, 0.12) !important;
      --amber: #e5b04c !important;
      --amber-dim: rgba(229, 176, 76, 0.14) !important;
      --amber-bg: rgba(229, 176, 76, 0.12) !important;
      --accent: #86b8ea !important;
      --accent2: #2fbf83 !important;
      --zu: #12432f !important;
      --zf: #4a3c18 !important;
      --zo: #542521 !important;
      background: #080d12 !important;
      background-image: none !important;
      color: #e6edf2 !important;
    }

    /* Crisp flat institutional surfaces (8px radius, 1px line, zero neon glow) */
    .card, .hero, .cat-card, .cmd-hero, .story-card, .decision,
    .h-card, .m-card, .consensus-bar, .topbar, .navbar, .modal, .panel {
      background: var(--surface) !important;
      border-color: var(--line) !important;
      border-radius: 8px !important;
      box-shadow: none !important;
      color: var(--text) !important;
    }
    .kpi, .p-cell, .s-box, .r-tile, .gate-row, .checklist li, .news-item,
    .doc-link, .broker-card, .alert-card, .step-card, .stat-box, .fib-row,
    .proof-item, .pstat, .chk-row, .h-sum, .stat, .bar-box, .lead-row,
    .score-pill, .s-row, .ret-box, .rec-card, .lvl-chip {
      background: var(--soft) !important;
      border-color: var(--line) !important;
      border-radius: 8px !important;
      color: var(--text) !important;
      box-shadow: none !important;
    }

    /* Action buttons & active pills strictly use --action (green/red/amber reserved for direction!) */
    html[data-at-theme] .btn.primary,
    html[data-at-theme] .btn-primary,
    html[data-at-theme] .btn.active-toggle,
    html[data-at-theme] .stab.active,
    html[data-at-theme] .tab.active,
    html[data-at-theme] .chip.active,
    html[data-at-theme] .nlink.active,
    html[data-at-theme] .chip:hover {
      background: var(--action) !important;
      border-color: var(--action) !important;
      color: var(--action-ink) !important;
      box-shadow: none !important;
    }
    html[data-at-theme] .btn:not(.primary):not(.active-toggle):not(.green):not(.red):not(.btn-green):not(.btn-red),
    html[data-at-theme] .stab:not(.active),
    html[data-at-theme] .tab:not(.active),
    html[data-at-theme] .chip:not(.active) {
      background: var(--surface) !important;
      border-color: var(--line2) !important;
      color: var(--text) !important;
      box-shadow: none !important;
    }
    html[data-at-theme] .btn, html[data-at-theme] .stab, html[data-at-theme] .tab { border-radius: 8px !important; }
    .two-col { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) !important; }
    @media (max-width: 820px) { .two-col { grid-template-columns: minmax(0, 1fr) !important; } }
    .p-cell, .card, .wrap { min-width: 0; max-width: 100%; }
    html, body { overflow-x: hidden; }

    /* Inputs */
    .search-input, .txt-in, .sel, input, select, textarea, .seg {
      background: var(--soft) !important;
      border-color: var(--line2) !important;
      color: var(--text) !important;
      border-radius: 8px !important;
    }
    .dropdown {
      background: var(--surface) !important;
      border-color: var(--line2) !important;
      border-radius: 8px !important;
    }

    /* Tables */
    th {
      background: var(--surface) !important;
      color: var(--muted) !important;
      border-bottom: 1px solid var(--line) !important;
      font-weight: 500 !important;
    }
    td {
      color: var(--text) !important;
      border-bottom: 1px solid var(--line) !important;
    }
    tr.fin-bold td, tr.watching-row, tr.active-row {
      background: var(--soft) !important;
    }
    tr.click:hover { background: var(--soft) !important; }

    /* Directional colors ONLY for verdicts / market moves */
    .g, .up { color: var(--up) !important; }
    .r, .down { color: var(--down) !important; }
    .a, .mid { color: var(--mid) !important; }
    a.ext { color: var(--link) !important; }

    .pill.UNDERVALUED, .pill.BUY, .pill.LONG {
      background: var(--zu) !important;
      color: var(--up) !important;
      border: 1px solid var(--up) !important;
    }
    .pill.OVERVALUED, .pill.AVOID, .pill.SHORT, .pill.SELL {
      background: var(--zo) !important;
      color: var(--down) !important;
      border: 1px solid var(--down) !important;
    }
    .pill.FAIR, .pill.FAIRLY, .pill.HOLD {
      background: var(--zf) !important;
      color: var(--mid) !important;
      border: 1px solid var(--mid) !important;
    }
    .pill.INSUFFICIENT, .ex-tag {
      background: var(--soft) !important;
      color: var(--muted) !important;
      border: 1px solid var(--line) !important;
    }
    .btn-green { background: var(--up) !important; border-color: var(--up) !important; color: #fff !important; }
    .btn-red { background: var(--down) !important; border-color: var(--down) !important; color: #fff !important; }
    .note { background: var(--soft) !important; color: var(--muted) !important; border-color: var(--line) !important; }
    .banner.LONG, .decision.LONG { background: var(--zu) !important; border-color: var(--up) !important; }
    .banner.SHORT, .decision.SHORT { background: var(--zo) !important; border-color: var(--down) !important; }
    .banner.HOLD, .decision.HOLD { background: var(--zf) !important; border-color: var(--mid) !important; }
    .tv-frame, .chart-box { background: var(--surface) !important; border-color: var(--line) !important; border-radius: 8px !important; }

    /* Mobile responsive institutional layout (<= 820px) */
    @media (max-width: 820px) {
      body { -webkit-text-size-adjust: 100%; }
      .wrap { padding: 10px 10px 26px !important; }
      .card, .hero, .cmd-hero, .story-card {
        padding: 13px !important;
        border-radius: 8px !important;
        margin-bottom: 10px !important;
      }
      .card-head { gap: 8px !important; }
      .card-head h3 { font-size: 15px !important; }
      .kpis { grid-template-columns: repeat(2, 1fr) !important; gap: 8px !important; }
      .kpi { padding: 10px !important; }
      .kpi .val { font-size: 17px !important; }
      .table-wrap { -webkit-overflow-scrolling: touch; }
      table { font-size: 12.2px !important; }
      th, td { padding: 8px 9px !important; }
      input[type="text"], input[type="number"], input:not([type]), select, textarea { font-size: 16px !important; }
      .subtabs, .chips { flex-wrap: nowrap !important; overflow-x: auto !important; -webkit-overflow-scrolling: touch; scrollbar-width: none; padding-bottom: 2px; }
      .subtabs::-webkit-scrollbar, .chips::-webkit-scrollbar { display: none; }
      .stab, .chip { flex-shrink: 0 !important; }
      .modal { padding: 15px !important; max-height: 92dvh !important; }
      .two-col, .grid-2, .grid2 { grid-template-columns: 1fr !important; }
      .tv-frame, .chart-box { height: 280px !important; }
    }
  `;
  document.head.appendChild(styleEl);

  function applyTheme(t) {
    const mode = t === "light" ? "light" : "dark";
    document.documentElement.setAttribute("data-at-theme", mode);
    document.documentElement.setAttribute("data-theme", mode);
    if (typeof window.LW_CHART !== "undefined" && window.LW_CHART && window.LW_CHART.applyOptions) {
      window.LW_CHART.applyOptions(
        mode === "light"
          ? {
              layout: { background: { color: "#ffffff" }, textColor: "#566278" },
              grid: { vertLines: { color: "#dfe4ec" }, horzLines: { color: "#dfe4ec" } },
              rightPriceScale: { borderColor: "#c3ccd9" },
              timeScale: { borderColor: "#c3ccd9" },
            }
          : {
              layout: { background: { color: "#0f161d" }, textColor: "#94a4b1" },
              grid: { vertLines: { color: "#212d38" }, horzLines: { color: "#212d38" } },
              rightPriceScale: { borderColor: "#364653" },
              timeScale: { borderColor: "#364653" },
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
