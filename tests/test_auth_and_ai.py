"""Unit test for open-access Gemini AI AskBot (login removed)."""

from __future__ import annotations

from unittest.mock import patch

from src.ai_assistant import ask_ai_assistant


def test_ai_assistant_works_open_without_login():
    with patch.dict("os.environ", {"GEMINI_API_KEY": ""}, clear=False):
        res = ask_ai_assistant("Design a safe plan for 5 lakh")
        assert res["engine"] == "abhayquant-live"
        assert res["answer"]
