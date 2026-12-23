"""Requisito 5, governança: recusa por orçamento e por limite de requisições, antes do provider.

from __future__ import annotations

Executa o mesmo roteiro da seção "Roteiro de governança" do README, contra o gateway (localhost:4000).
"""

import json
import os
import time
import unittest

from _client import GATEWAY, calls, request, reset

MASTER = os.environ.get("LITELLM_MASTER_KEY", "sk-gateway-master-local-0001")
BUDGET_KEY = os.environ.get("DEMO_BUDGET_KEY", "sk-demo-orcamento-0001")
RPM_KEY = os.environ.get("DEMO_RPM_KEY", "sk-demo-limite-0001")
APP_KEY = os.environ.get("HELPDESK_GATEWAY_KEY", "sk-helpdesk-app-local-0001")


def classify_with(key: str, model: str = "ticket-classification"):
    body = {"model": model, "max_tokens": 50,
            "messages": [{"role": "user", "content": "TASK: classify\nMeu pedido não chegou"}]}
    status, _, raw, _ = request("POST", GATEWAY + "/v1/chat/completions", body,
                                {"Authorization": f"Bearer {key}"})
    return status, json.loads(raw)


class Governance(unittest.TestCase):
    def setUp(self):
        reset()

    def test_chave_com_orcamento_e_recusada_quando_estoura_sem_chamar_o_provider(self):
        request("POST", f"{GATEWAY}/key/{BUDGET_KEY}/reset_spend", {"reset_to": 0},
                {"Authorization": f"Bearer {MASTER}"})
        self.assertEqual(classify_with(BUDGET_KEY)[0], 200)  # gasta mais que US$ 0,0001
        time.sleep(1)
        status, body = classify_with(BUDGET_KEY)
        self.assertEqual(status, 429)
        self.assertEqual(body["error"]["type"], "budget_exceeded")
        self.assertEqual(len(calls()), 1)  # a recusada não chegou ao provider

    def test_chave_com_limite_de_requisicoes_e_recusada_sem_chamar_o_provider(self):
        statuses = [classify_with(RPM_KEY)[0] for _ in range(3)]
        provider_calls = len(calls())
        if statuses[0] == 429:  # a janela de 1 minuto ainda guarda uma execução anterior do roteiro
            self.skipTest("rode de novo daqui a 60 s")
        self.assertEqual(statuses, [200, 200, 429])
        self.assertEqual(provider_calls, 2)

    def test_a_chave_da_aplicacao_nao_pede_destinos_internos(self):
        status, body = classify_with(APP_KEY, "ticket-classification-weak")
        self.assertIn(status, (401, 403))
        self.assertEqual(calls(), [])


if __name__ == "__main__":
    unittest.main()
