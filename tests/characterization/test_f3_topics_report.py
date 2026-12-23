"""F3: POST /reports/topics. Na main, o relatório é assíncrono (Asynchronous Request-Reply).

O contrato mudou de propósito (requisito 6): 202 com Location, consulta do estado e 303 para o
resultado. O conteúdo não mudou: o relatório final é idêntico ao da v1, inclusive no período de
dois lotes, cujos lotes agora rodam em paralelo e são somados na ordem.
"""

import unittest

from _http import fixture, post, post_async, reset_provider


class TopicsReportCharacterization(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        reset_provider()
        cls.data = fixture()

    def test_o_relatorio_final_e_o_mesmo_da_v1(self):
        for case in self.data["topics_report"]:
            with self.subTest(period=case["request"]):
                status, body = post_async("/reports/topics", case["request"])
                self.assertEqual(status, 202)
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
