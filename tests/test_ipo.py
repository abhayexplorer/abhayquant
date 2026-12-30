"""Unit tests for multi-source Indian IPO & Live GMP Engine."""

from __future__ import annotations

from src.ipo_engine import _match_fuzzy, norm_ipo_key, score_ipo


def test_norm_ipo_key():
    assert norm_ipo_key("Oswal Cables Limited IPO Mainboard") == "oswal cables"
    assert norm_ipo_key("Conceptia Technologies NSE SME") == "conceptia technologies"
    assert norm_ipo_key("Transline Technologies Ltd") == "transline technologies"


def test_score_ipo_verdicts():
    hot = score_ipo(gmp_pct=55.6, sub_total=1037.6, anchor=True, is_sme=True, status="Closed")
    assert hot["score"] >= 80
    assert hot["tag"] == "BUY"
    assert hot["verdict"] == "STRONG APPLY"

    weak = score_ipo(gmp_pct=-6.5, sub_total=0.45, anchor=False, is_sme=False, status="Open")
    assert weak["score"] < 40
    assert weak["tag"] == "AVOID"
    assert weak["verdict"] == "AVOID"


def test_match_fuzzy():
    pool = {
        "oswal cables": {"gmp_rs": 2.0},
        "transline technologies": {"gmp_rs": 2.75},
    }
    assert _match_fuzzy(norm_ipo_key("Oswal Cables Limited"), pool)["gmp_rs"] == 2.0
    assert _match_fuzzy(norm_ipo_key("Transline Technologies Ltd IPO"), pool)["gmp_rs"] == 2.75
    assert _match_fuzzy("totally unknown company", pool) is None
