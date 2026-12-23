"""F3: POST /reports/topics fixa o relatório da v1 para períodos curtos (o mês inteiro estoura a borda na v1).

O período de dois dias tem 274 tickets, ou seja, dois lotes de 150: o teste também fixa como
os temas de lotes diferentes são somados e como os exemplos são escolhidos.
"""

import unittest

from _http import fixture, post, reset_provider


class TopicsReportCharacterization(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        reset_provider()
        cls.data = fixture()

    def test_responde_o_mesmo_corpo_da_v1(self):
        for case in self.data["topics_report"]:
            with self.subTest(period=case["request"]):
                status, body = post("/reports/topics", case["request"])
                self.assertEqual(status, 200)
                self.assertEqual(body, case["response"])

    def test_erros_de_entrada(self):
        for case in self.data["errors"]:
            if case["path"] != "/reports/topics":
                continue
            with self.subTest(request=case["request"]):
                status, body = post(case["path"], case["request"])
                self.assertEqual(status, case["status"])
                self.assertEqual(body, case["response"])


if __name__ == "__main__":
    unittest.main()
