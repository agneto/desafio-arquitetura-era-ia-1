"""Requisito 6: os fluxos de chamada medidos pela borda (localhost:8000)."""

from __future__ import annotations

import unittest

from _client import TICKET, calls, fail, post, reset, stream_suggestion, wait_report

MONTH = {"start": "2026-08-01", "end": "2026-08-31"}


class Flows(unittest.TestCase):
    def setUp(self):
        reset()

    def test_f1_entrega_o_resultado_completo_em_ate_3_s(self):
        status, _, body, seconds = post("/tickets/classification", TICKET)
        self.assertEqual(status, 200)
        self.assertEqual(body, {"ticket_id": "TK-00042", "category": "delivery", "priority": "high"})
        self.assertLessEqual(seconds, 3.0)

    def test_f2_primeiro_trecho_em_ate_1_5_s_e_antes_da_metade_do_total(self):
        result = stream_suggestion()
        self.assertEqual(result["status"], 200)
        self.assertTrue(result["content_type"].startswith("text/event-stream"))
        self.assertLessEqual(result["first_chunk_s"], 1.5)
        self.assertLess(result["first_chunk_s"], result["total_s"] / 2)
        self.assertGreater(len(result["text"]), 2000)  # o texto continua chegando até completar
        self.assertEqual(result["events"], [("end", {"ticket_id": "TK-00042"})])

    def test_f3_aceita_o_mes_em_ate_1_s_e_entrega_os_5000_tickets_depois(self):
        status, headers, body, seconds = post("/reports/topics", MONTH)
        self.assertEqual(status, 202)
        self.assertLessEqual(seconds, 1.0)
        self.assertTrue(headers["Location"].startswith("/reports/topics/status/"))
        self.assertEqual(headers["Retry-After"], "5")
        state, report, _ = wait_report(headers["Location"])
        self.assertEqual(state, "done")
        self.assertEqual(report["total_tickets"], 5000)
        topics_calls = [c for c in calls(500) if c["task"] == "topics" and c["status"] == 200]
        self.assertEqual(len(topics_calls), 34)  # 5.000 tickets em lotes de 150

    def test_f3_com_os_dois_providers_fora_chega_a_failed_com_motivo_em_ate_60_s(self):
        fail("openai", "error_500")
        fail("anthropic", "error_500")
        status, headers, _, _ = post("/reports/topics", MONTH)
        self.assertEqual(status, 202)
        state, body, seconds = wait_report(headers["Location"], limit_s=60)
        self.assertEqual(state, "failed")
        self.assertTrue(body["reason"])
        self.assertLessEqual(seconds, 60)

    def test_f1_com_o_primario_em_timeout_responde_em_ate_15_s(self):
        fail("openai", "timeout", "gpt-fake-large")
        status, _, body, seconds = post("/tickets/classification", TICKET)
        self.assertIn(status, (200, 503))
        self.assertNotEqual(status, 504)
        self.assertLessEqual(seconds, 15.0)
        self.assertEqual(status, 200, body)  # nesta solução: sucesso pelo fallback técnico

    def test_f2_com_o_primario_em_midstream_error_o_cliente_recebe_evento_error(self):
        fail("anthropic", "midstream_error", "claude-fake-large")
        result = stream_suggestion()
        self.assertEqual(result["status"], 200)
        self.assertTrue(result["text"])  # parte do texto chegou antes da falha
        self.assertEqual(result["events"],
                         [("error", {"ticket_id": "TK-00042", "message": "A geração foi interrompida"})])


if __name__ == "__main__":
    unittest.main()
