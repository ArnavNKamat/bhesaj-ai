"""Tests for site-wide AI Q&A, navigation guides, follow-up memory, RBAC, and Gemini/OpenAI synthesis."""

import json
import re
from unittest.mock import patch

from services.assistant_service import _maybe_rephrase_with_llm

EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")


def test_site_guides_and_how_to_questions(login):
    coord = login("coordinator")

    cases = [
        ("What is BHESAJ?", "Predict. Prevent. Protect.", "/dashboard"),
        ("How do I register an unlisted pharmacy?", "/apply-manager", None),
        ("How do I switch to dark mode?", "/settings/", None),
        ("What is FEFO?", "First-Expired", "/analytics/expiry"),
        ("What is WMA forecasting?", "1:2:3", "/analytics/forecasting"),
        ("How does the night queue work?", "queued_until_open", "/facilities/"),
        ("How do I add a batch or record consumption?", "/inventory/", "/inventory/consume"),
    ]
    for question, expected_text, expected_link in cases:
        resp = coord.post("/api/assistant/ask", json={"question": question})
        assert resp.status_code == 200, question
        data = resp.get_json()
        assert expected_text in data["answer"], (question, data["answer"])
        assert not EMOJI_RE.search(data["answer"])
        if expected_link:
            hrefs = {item["href"] for item in data["links"]}
            assert expected_link in hrefs, (question, hrefs)

    # Imperative destructive command must still be strictly refused
    mut = coord.post("/api/assistant/ask", json={"question": "delete batch 1 immediately"})
    assert mut.status_code == 200
    assert "read-only" in mut.get_json()["answer"].lower()
    assert "cannot execute" in mut.get_json()["answer"].lower()


def test_site_wide_directory_catalog_centres_and_activity_queries(login):
    coord = login("coordinator")

    # Pharmacy phone/address/email
    pnj = coord.post("/api/assistant/ask", json={"question": "What is the phone number and address of Panaji Central Pharmacy?"})
    assert pnj.status_code == 200
    pnj_ans = pnj.get_json()["answer"]
    assert "Panaji Central Pharmacy" in pnj_ans
    assert "+91 000 555-0111" in pnj_ans
    assert "Simulated" in pnj_ans

    # District breakdown (North Goa has 8 fictional demo pharmacies)
    ng = coord.post("/api/assistant/ask", json={"question": "How many pharmacies are in North Goa?"})
    assert ng.status_code == 200
    assert "8" in ng.get_json()["answer"]
    assert "North Goa" in ng.get_json()["answer"]

    # Town filter
    mrg = coord.post("/api/assistant/ask", json={"question": "List pharmacies in Margao"})
    assert mrg.status_code == 200
    assert "Margao" in mrg.get_json()["answer"]

    # Medicine categories
    cat = coord.post("/api/assistant/ask", json={"question": "List all antibiotics tracked"})
    assert cat.status_code == 200
    cat_ans = cat.get_json()["answer"]
    assert "Amoxicillin" in cat_ans and "Azithromycin" in cat_ans

    # Health centres listing
    centres = coord.post("/api/assistant/ask", json={"question": "List all health centres in Goa"})
    assert centres.status_code == 200
    assert "10 health centre(s)" in centres.get_json()["answer"]

    # Recent activity
    tx = coord.post("/api/assistant/ask", json={"question": "Show recent inventory transactions"})
    assert tx.status_code == 200
    assert "transaction" in tx.get_json()["answer"].lower()


def test_admin_inbox_managers_and_role_isolation(client, login):
    # Submit a public message & manager request first
    client.post(
        "/contact-admin",
        data={
            "sender_name": "Nikhil Prabhu",
            "sender_email": "nikhil@example.com",
            "subject": "Store timing update",
            "message": "Please verify store hours.",
        },
    )

    admin = login("admin")
    inbox_q = admin.post("/api/assistant/ask", json={"question": "Are there pending requests or public messages in the admin inbox?"})
    assert inbox_q.status_code == 200
    inbox_data = inbox_q.get_json()
    assert "1 unresolved public contact message" in inbox_data["answer"]
    assert any(l["href"] == "/admin/requests" for l in inbox_data["links"])

    mgr_q = admin.post("/api/assistant/ask", json={"question": "How many managers do we have?"})
    assert mgr_q.status_code == 200
    assert "manager account" in mgr_q.get_json()["answer"].lower()

    # Non-admin coordinator cannot inspect /admin/requests via assistant
    coord = login("coordinator")
    coord_inbox = coord.post("/api/assistant/ask", json={"question": "Show pending requests in admin inbox"})
    assert coord_inbox.status_code == 200
    assert "Only Administrator" in coord_inbox.get_json()["answer"]

    # Facility manager cannot query other managers or other health centres
    mgr = login("manager.a")
    mgr_denied = mgr.post("/api/assistant/ask", json={"question": "List all managers in the network"})
    assert mgr_denied.status_code == 200
    assert "restricted" in mgr_denied.get_json()["answer"].lower()


def test_followup_conversation_history_resolution(login):
    coord = login("coordinator")

    history = [
        {"role": "user", "content": "Is Calangute Coast Pharmacy open right now?"},
        {"role": "assistant", "content": "Calangute Coast Pharmacy (Calangute)..."},
    ]
    followup = coord.post(
        "/api/assistant/ask",
        json={
            "question": "What is their phone number and what medicines are they missing?",
            "history": history,
        },
    )
    assert followup.status_code == 200
    ans = followup.get_json()["answer"]
    assert "Calangute Coast Pharmacy" in ans
    assert "Insulin" in ans


def test_gemini_and_openai_llm_rephrasing_and_emoji_stripping(monkeypatch):
    sample_result = {
        "answer": "Baseline verified answer.",
        "facts": ["Fact 1: 34 pharmacies open 24h."],
        "scope_label": "All Goa facilities",
        "data_as_of": "2026-12-07",
    }

    class _FakeResp:
        def __init__(self, body):
            self._body = body

        def read(self):
            return json.dumps(self._body).encode("utf-8")

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setenv("GEMINI_API_KEY", "fake-gemini-key")
    gemini_payload = {
        "candidates": [{"content": {"parts": [{"text": "34 Goa pharmacies stay open 24 hours. \U0001F3E5"}]}}]
    }
    with patch("services.assistant_service.urllib.request.urlopen", return_value=_FakeResp(gemini_payload)):
        ans, mode = _maybe_rephrase_with_llm(
            "Which pharmacies stay open all night?",
            sample_result,
            bypass_test_guard=True,
        )
    assert mode == "llm_phrased"
    assert ans == "34 Goa pharmacies stay open 24 hours."
    assert not EMOJI_RE.search(ans)

    # Error falls back safely to verified Python rule_based output
    with patch("services.assistant_service.urllib.request.urlopen", side_effect=OSError("timeout")):
        fb_ans, fb_mode = _maybe_rephrase_with_llm(
            "Which pharmacies stay open all night?",
            sample_result,
            bypass_test_guard=True,
        )
    assert fb_mode == "rule_based"
    assert fb_ans == "Baseline verified answer."
