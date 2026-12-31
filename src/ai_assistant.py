"""Gemini-powered AI Research Assistant grounded on AbhayQuant live market data.

Reads GEMINI_API_KEY from environment variables (optional).
When no key is set, gracefully falls back to the built-in live-data engine.
"""

from __future__ import annotations

import os
import re
from typing import List, Optional

import requests

from src.advisor_engine import ask_abhayquant
from src.ipo_engine import get_ipo_dashboard
from src.sector_leaders import get_sector_leaders
from src.us_stocks import analyze_us_stock


def _gather_live_context(question: str) -> str:
    q = (question or "").lower()
    parts: List[str] = []

    if any(w in q for w in ("ipo", "gmp", "listing", "allotment", "grey market")):
        try:
            ip = get_ipo_dashboard()
            rows = (ip.get("gmp_tracker") or [])[:6]
            if rows:
                lines = [
                    f"- {r['name']} ({r['status']}, {r['segment']}): Price {r['price_band']}, GMP ₹{r['gmp_rs']} ({r['gmp_pct']}%), Est. ₹{r['est_listing_price']}, Sub {r['sub_total']}x, Verdict {r['verdict']}"
                    for r in rows
                ]
                parts.append("Live IPO & GMP snapshot:\n" + "\n".join(lines))
        except Exception:
            pass

    if any(w in q for w in ("sector", "best", "top", "perform", "leader", "where to invest")):
        try:
            sl = get_sector_leaders()
            rows = (sl.get("rows") or [])[:8]
            if rows:
                lines = [f"- {r['group']} · {r['sector']}: {r['name']} ({r['ret_1y']}% 1Y)" for r in rows]
                parts.append("Live Sector Leaders:\n" + "\n".join(lines))
        except Exception:
            pass

    us_matches = re.findall(r"\b(NVDA|AAPL|MSFT|AMZN|GOOGL|META|TSLA|AVGO|AMD|ORCL|PLTR|SNOW|SPY|QQQ|NFLX|JPM|LLY)\b", question.upper())
    for sym in us_matches[:2]:
        try:
            d = analyze_us_stock(sym)
            ev = d.get("evaluation") or {}
            parts.append(
                f"Live US Stock {sym}: Price ${d.get('price_usd')} (₹{d.get('price_inr')}), P/E {d.get('pe')}, Fwd P/E {d.get('forward_pe')}, "
                f"ROE {d.get('roe_pct')}%, Target ${d.get('target_mean_usd')}, Score {ev.get('score')}/100 ({ev.get('verdict')})."
            )
        except Exception:
            pass

    return "\n\n".join(parts)


def ask_ai_assistant(question: str, user: Optional[dict] = None) -> dict:
    q = (question or "").strip()
    if not q:
        raise ValueError("Please type a question.")

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if api_key:
        ctx = _gather_live_context(q)
        sys_prompt = (
            "You are AskBot, the AI research assistant inside AbhayQuant (Indian & US equity research platform). "
            "Be crisp, honest, data-driven, and easy to understand for Indian investors. Use plain English, no emojis, "
            "short bullet points, and clear holding horizons when asked what to buy. Always remind briefly that output is "
            "educational research, not SEBI-registered investment advice.\n\n"
            + (f"CURRENT LIVE PLATFORM DATA:\n{ctx}" if ctx else "")
        )
        url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={api_key}"
        payload = {
            "system_instruction": {"parts": [{"text": sys_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": q}]}],
            "generationConfig": {"temperature": 0.4, "maxOutputTokens": 900},
        }
        try:
            r = requests.post(url, json=payload, timeout=18)
            if r.status_code == 200:
                data = r.json()
                cands = data.get("candidates") or []
                if cands:
                    text = "".join(p.get("text", "") for p in (cands[0].get("content", {}).get("parts") or []))
                    if text.strip():
                        return {
                            "question": q,
                            "answer": text.strip(),
                            "engine": "gemini-2.0-flash",
                            "ai_enabled": True,
                        }
        except Exception:
            pass

    fb = ask_abhayquant(q)
    return {
        "question": q,
        "answer": fb.get("answer") or "",
        "engine": "abhayquant-live",
        "ai_enabled": bool(api_key),
        "jump_tab": fb.get("jump_tab"),
        "jump_symbol": fb.get("jump_symbol"),
    }
