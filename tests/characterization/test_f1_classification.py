"""F1: POST /tickets/classification fixa categoria e prioridade da v1 para cada ticket."""

import unittest

from _http import fixture, post, reset_provider


class ClassificationCharacterization(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        reset_provider()
        cls.data = fixture()

    def test_responde_o_mesmo_corpo_da_v1(self):
        for case in self.data["classification"]:
            with self.subTest(ticket=case["request"]["ticket_id"]):
                status, body = post("/tickets/classification", case["request"])
                self.assertEqual(status, 200)
                self.assertEqual(body, case["response"])

    def test_erros_de_entrada(self):
        for case in self.data["errors"]:
            if case["path"] != "/tickets/classification":
                continue
            with self.subTest(request=case["request"]):
                status, body = post(case["path"], case["request"])
                self.assertEqual(status, case["status"])
                self.assertEqual(body, case["response"])


if __name__ == "__main__":
    unittest.main()
