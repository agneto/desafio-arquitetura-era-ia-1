"""Requisito 5: fallback técnico em cada capacidade e a tabela de fallback com modelo fraco.

from __future__ import annotations

Os números esperados são os declarados no README (Tabela de capacidades e Tabela de fallback).
"""

import unittest

from _client import TICKET, calls, fail, post, reset, stream_suggestion, wait_report

PRIMARY = {  # capacidade -> (feature, provider primário, modelo primário, modelo do fallback técnico)
    "ticket-classification": ("F1", "openai", "gpt-fake-large", "claude-fake-large"),
    "reply-suggestion": ("F2", "anthropic", "claude-fake-large", "gpt-fake-large"),
    "topics-report": ("F3", "anthropic", "claude-fake-large", "gpt-fake-large"),
    "order-extraction": ("F4", "openai", "gpt-fake-large", "claude-fake-large"),
}
MAX_ATTEMPTS_PER_DESTINATION = 2
DAY = {"start": "2026-08-01", "end": "2026-08-01"}  # 137 tickets: um lote


def call_feature(feature: str):
    if feature == "F1":
        return post("/tickets/classification", TICKET)[0]
    if feature == "F4":
        return post("/tickets/extraction", TICKET)[0]
    if feature == "F2":
        result = stream_suggestion()
        return result["status"] if not result["events"] or result["events"][-1][0] == "end" else "error"
    status, headers, _, _ = post("/reports/topics", DAY)
    assert status == 202
    state, _, _ = wait_report(headers["Location"])
    return 200 if state == "done" else state


class TechnicalFallback(unittest.TestCase):
    """Com o provider primário inteiro em error_500, a feature responde pelo equivalente do outro provider."""

    def test_cada_capacidade_vai_ao_large_do_outro_provider(self):
        for capability, (feature, provider, primary, backup) in PRIMARY.items():
            with self.subTest(capability=capability):
                reset()
                fail(provider, "error_500")
                self.assertEqual(call_feature(feature), 200)
                seen = calls()
                on_primary = [c for c in seen if c["model"] == primary]
                on_backup = [c for c in seen if c["model"] == backup]
                self.assertTrue(1 <= len(on_primary) <= MAX_ATTEMPTS_PER_DESTINATION, on_primary)
                self.assertTrue(all(c["status"] == 500 for c in on_primary))
                self.assertTrue(on_backup and on_backup[-1]["status"] == 200, on_backup)
                self.assertLess(seen.index(on_primary[-1]), seen.index(on_backup[0]))  # primário antes


class WeakModelFallback(unittest.TestCase):
    """Com os dois modelos large em error_500, cada feature segue a Tabela de fallback do README."""

    def setUp(self):
        reset()
        fail("openai", "error_500", "gpt-fake-large")
        fail("anthropic", "error_500", "claude-fake-large")

    def test_f1_responde_com_o_mini(self):
        status, _, body, _ = post("/tickets/classification", TICKET)
        self.assertEqual((status, body["category"], body["priority"]), (200, "delivery", "high"))
        self.assertEqual(calls()[-1]["model"], "gpt-fake-mini")

    def test_f2_responde_com_o_mini_em_streaming(self):
        result = stream_suggestion()
        self.assertEqual(result["status"], 200)
        self.assertEqual(result["events"], [("end", {"ticket_id": "TK-00042"})])
        self.assertEqual(calls()[-1]["model"], "gpt-fake-mini")

    def test_f3_termina_com_o_mini(self):
        status, headers, _, _ = post("/reports/topics", DAY)
        state, report, _ = wait_report(headers["Location"])
        self.assertEqual((state, report["total_tickets"]), ("done", 137))
        self.assertEqual(calls()[-1]["model"], "gpt-fake-mini")

    def test_f4_falha_explicitamente_sem_chamar_mini(self):
        status, _, body, seconds = post("/tickets/extraction", TICKET)
        self.assertEqual(status, 503)
        self.assertIn("order-extraction", body["detail"])
        self.assertFalse([c for c in calls() if "mini" in (c["model"] or "")])
        self.assertLessEqual(seconds, 15)


if __name__ == "__main__":
    unittest.main()
