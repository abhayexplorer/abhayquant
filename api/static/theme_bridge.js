/* AbhayQuant — Clean Institutional Slate Theme Bridge (User Template Edition)
   Dark default: #0f161d / #16202a / #2a3743 / #62a8f5 | Light: #f5f7f9 / #fff / #d9dfe5 / #1765c1 */
(function () {
  const params = new URLSearchParams(window.location.search);
  const isEmbed = params.get("embed") === "1" || window.self !== window.top;
  let startTheme = params.get("theme");
  if (!startTheme) {
    try { startTheme = localStorage.getItem("aq-theme") || localStorage.getItem("aq_theme_v2"); } catch (e) {}
  }
  startTheme = startTheme === "light" ? "light" : "dark";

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

    /* Shared crisp typography */
    html, body {
      font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif !important;
      font-variant-numeric: tabular-nums;
      line-height: 1.5;
    }
    #bgCanvas { display: none !important; }
    .cmd-hero::before { display: none !important; }
    :focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }

    /* ===== LIGHT THEME (Clean Cool Paper) ===== */
    html[data-at-theme="light"], html[data-at-theme="light"] body {
      --bg: #f5f7f9 !important;
      --bg-grad: none !important;
      --surface: #ffffff !important;
      --surface-hi: #f5f7f9 !important;
      --card: #ffffff !important;
      --card2: #f5f7f9 !important;
      --soft: #e4effb !important;
      --sub: #f5f7f9 !important;
      --line: #d9dfe5 !important;
      --line2: #c6d0da !important;
      --border: #d9dfe5 !important;
      --border-hi: #c6d0da !important;
      --text: #15202b !important;
      --dim: #566573 !important;
      --muted: #566573 !important;
      --accent: #1765c1 !important;
      --accent2: #14794a !important;
      --link: #1765c1 !important;
      --action: #1765c1 !important;
      --action-ink: #ffffff !important;
      --up: #14794a !important;
      --down: #b92f2f !important;
      --mid: #9a6000 !important;
      --green: #14794a !important;
      --green-dim: rgba(20, 121, 74, 0.12) !important;
      --green-bg: rgba(20, 121, 74, 0.10) !important;
      --red: #b92f2f !important;
      --red-dim: rgba(185, 47, 47, 0.12) !important;
      --red-bg: rgba(185, 47, 47, 0.10) !important;
      --amber: #9a6000 !important;
      --amber-dim: rgba(154, 96, 0, 0.12) !important;
      --amber-bg: rgba(154, 96, 0, 0.10) !important;
      --zu: #dff2e8 !important;
      --zf: #fbf1da !important;
      --zo: #f9e1e1 !important;
      background: #f5f7f9 !important;
      background-image: none !important;
      color: #15202b !important;
    }

    /* ===== DARK THEME (Deep Slate Blue — DEFAULT) ===== */
    html[data-at-theme="dark"], html[data-at-theme="dark"] body {
      --bg: #0f161d !important;
      --bg-grad: none !important;
      --surface: #16202a !important;
      --surface-hi: #1b3149 !important;
      --card: #16202a !important;
      --card2: #0f161d !important;
      --soft: #1b3149 !important;
      --sub: #0f161d !important;
      --line: #2a3743 !important;
      --line2: #384958 !important;
      --border: #2a3743 !important;
      --border-hi: #384958 !important;
      --text: #e8edf2 !important;
      --dim: #9babb9 !important;
      --muted: #9babb9 !important;
      --accent: #62a8f5 !important;
      --accent2: #4cc38a !important;
      --link: #62a8f5 !important;
      --action: #62a8f5 !important;
      --action-ink: #0f161d !important;
      --up: #4cc38a !important;
      --down: #f27d7d !important;
      --mid: #e5b04c !important;
      --green: #4cc38a !important;
      --green-dim: rgba(76, 195, 138, 0.16) !important;
      --green-bg: rgba(76, 195, 138, 0.12) !important;
      --red: #f27d7d !important;
      --red-dim: rgba(242, 125, 125, 0.16) !important;
      --red-bg: rgba(242, 125, 125, 0.12) !important;
      --amber: #e5b04c !important;
      --amber-dim: rgba(229, 176, 76, 0.16) !important;
      --amber-bg: rgba(229, 176, 76, 0.12) !important;
      --zu: #153b2c !important;
      --zf: #3f3518 !important;
      --zo: #492323 !important;
      background: #0f161d !important;
      background-image: none !important;
      color: #e8edf2 !important;
    }

    /* Crisp 10px cards, 1px borders, zero neon glow */
    .card, .hero, .cat-card, .cmd-hero, .story-card, .decision,
    .h-card, .m-card, .consensus-bar, .topbar, .navbar, .modal, .panel {
      background: var(--card) !important;
      border-color: var(--line) !important;
      border-radius: 10px !important;
      box-shadow: none !important;
      color: var(--text) !important;
    }
    .kpi, .p-cell, .s-box, .r-tile, .gate-row, .checklist li, .news-item,
    .doc-link, .broker-card, .alert-card, .step-card, .stat-box, .fib-row,
    .proof-item, .pstat, .chk-row, .h-sum, .stat, .bar-box, .lead-row,
    .score-pill, .s-row, .ret-box, .rec-card, .lvl-chip, .rep-card, .feed-item {
      background: var(--sub) !important;
      border-color: var(--line) !important;
      border-radius: 8px !important;
      color: var(--text) !important;
      box-shadow: none !important;
    }

    /* Soft blue-tinted active buttons, tabs, and chips matching template */
    html[data-at-theme] .btn.primary,
    html[data-at-theme] .btn-primary,
    html[data-at-theme] .btn.active-toggle {
      background: var(--soft) !important;
      border-color: var(--accent) !important;
      color: var(--accent) !important;
      font-weight: 600 !important;
      box-shadow: none !important;
    }
    html[data-at-theme] .stab.active,
    html[data-at-theme] .tab.active,
    html[data-at-theme] .chip.active,
    html[data-at-theme] .nlink.active,
    html[data-at-theme] .chip:hover {
      background: var(--soft) !important;
      border-color: var(--accent) !important;
      color: var(--accent) !important;
      font-weight: 600 !important;
      box-shadow: none !important;
    }
    html[data-at-theme] .btn:not(.primary):not(.active-toggle):not(.green):not(.red):not(.btn-green):not(.btn-red),
    html[data-at-theme] .stab:not(.active),
    html[data-at-theme] .tab:not(.active),
    html[data-at-theme] .chip:not(.active) {
      background: var(--card) !important;
      border-color: var(--line) !important;
      color: var(--text) !important;
      box-shadow: none !important;
    }
    html[data-at-theme] .btn,
    html[data-at-theme] .stab,
    html[data-at-theme] .tab { border-radius: 6px !important; }
    .two-col { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) !important; }
    @media (max-width: 820px) { .two-col { grid-template-columns: minmax(0, 1fr) !important; } }
    .p-cell, .card, .wrap { min-width: 0; max-width: 100%; }
    html, body { overflow-x: hidden; }

    /* Inputs */
    .search-input, .txt-in, .sel, input, select, textarea, .seg {
      background: var(--card) !important;
      border-color: var(--line) !important;
      color: var(--text) !important;
      border-radius: 6px !important;
    }
    .dropdown, .desk-drop, .ac-drop {
      background: var(--card) !important;
      border-color: var(--line) !important;
      border-radius: 8px !important;
    }

    /* Tables */
    th {
      background: var(--card) !important;
      color: var(--dim) !important;
      border-bottom: 1px solid var(--line) !important;
      font-weight: 500 !important;
    }
    td {
      color: var(--text) !important;
      border-bottom: 1px solid var(--line) !important;
    }
    tr.fin-bold td, tr.watching-row, tr.active-row, tr.sc-active {
      background: var(--soft) !important;
    }
    tr.click:hover { background: var(--soft) !important; }

    /* Directional colors strictly for verdicts / market moves */
    .g, .up { color: var(--up) !important; }
    .r, .down { color: var(--down) !important; }
    .a, .mid { color: var(--mid) !important; }
    a.ext, a.rep-open { color: var(--accent) !important; }

    .pill.UNDERVALUED, .pill.BUY, .pill.LONG, .pill.PASS {
      background: var(--zu) !important;
      color: var(--up) !important;
      border: 1px solid rgba(76, 195, 138, 0.35) !important;
    }
    .pill.OVERVALUED, .pill.AVOID, .pill.SHORT, .pill.SELL, .pill.FAIL {
      background: var(--zo) !important;
      color: var(--down) !important;
      border: 1px solid rgba(242, 125, 125, 0.35) !important;
    }
    .pill.FAIR, .pill.FAIRLY, .pill.HOLD, .pill.OUTLOOK {
      background: var(--zf) !important;
      color: var(--mid) !important;
      border: 1px solid rgba(229, 176, 76, 0.35) !important;
    }
    .pill.INSUFFICIENT, .ex-tag, .tag {
      background: var(--sub) !important;
      color: var(--dim) !important;
      border: 1px solid var(--line) !important;
    }
    .btn-green, .btn.green { background: var(--up) !important; border-color: var(--up) !important; color: #0f161d !important; font-weight: 600 !important; }
    .btn-red, .btn.red { background: var(--down) !important; border-color: var(--down) !important; color: #fff !important; font-weight: 600 !important; }
    .note { background: var(--sub) !important; color: var(--dim) !important; border-color: var(--line) !important; }
    .banner.LONG, .decision.LONG { background: var(--zu) !important; border-color: var(--up) !important; }
    .banner.SHORT, .decision.SHORT { background: var(--zo) !important; border-color: var(--down) !important; }
    .banner.HOLD, .decision.HOLD { background: var(--card) !important; border-color: var(--line) !important; }
    .tv-frame, .chart-box { background: var(--card) !important; border-color: var(--line) !important; border-radius: 10px !important; }

    /* Smooth 60fps micro-interactions & engaging entrance animations */
    @keyframes aqFadeRise {
      from { opacity: 0; transform: translateY(8px); }
      to { opacity: 1; transform: translateY(0); }
    }
    .card, .rep-card, .feed-item, .rec-card, .kpi {
      animation: aqFadeRise 0.34s cubic-bezier(0.22, 1, 0.36, 1) both;
      transition: transform 0.2s cubic-bezier(0.22, 1, 0.36, 1), border-color 0.2s ease, box-shadow 0.22s ease !important;
    }
    .kpi:hover, .rep-card:hover, .feed-item:hover, .rec-card:hover, .p-cell:hover {
      transform: translateY(-2px);
      border-color: var(--accent) !important;
      box-shadow: 0 6px 18px rgba(0, 0, 0, 0.16) !important;
    }
    .btn, .stab, .tab, .chip {
      transition: transform 0.14s ease, background 0.18s ease, border-color 0.18s ease, color 0.18s ease, box-shadow 0.18s ease !important;
    }
    .btn:active, .stab:active, .tab:active, .chip:active {
      transform: scale(0.96);
    }
    tr.click { transition: background 0.16s ease !important; }
    @media (prefers-reduced-motion: reduce) {
      .card, .rep-card, .feed-item, .rec-card, .kpi { animation: none !important; transition: none !important; }
    }

    /* Mobile responsive layout (<= 760px) */
    @media (max-width: 760px) {
      body { -webkit-text-size-adjust: 100%; }
      .wrap { padding: 10px 10px 26px !important; }
      .card, .hero, .cmd-hero, .story-card {
        padding: 13px !important;
        border-radius: 10px !important;
        margin-bottom: 10px !important;
      }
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
              layout: { background: { color: "#ffffff" }, textColor: "#566573" },
              grid: { vertLines: { color: "#d9dfe5" }, horzLines: { color: "#d9dfe5" } },
              rightPriceScale: { borderColor: "#d9dfe5" },
              timeScale: { borderColor: "#d9dfe5" },
            }
          : {
              layout: { background: { color: "#16202a" }, textColor: "#9babb9" },
              grid: { vertLines: { color: "#2a3743" }, horzLines: { color: "#2a3743" } },
              rightPriceScale: { borderColor: "#2a3743" },
              timeScale: { borderColor: "#2a3743" },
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
