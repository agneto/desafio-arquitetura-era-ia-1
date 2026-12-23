"""F4: POST /tickets/extraction fixa número do pedido e produto da v1 (inclusive null e nota fiscal)."""

import unittest

from _http import fixture, post, reset_provider


class ExtractionCharacterization(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        reset_provider()
        cls.data = fixture()

    def test_responde_o_mesmo_corpo_da_v1(self):
        for case in self.data["extraction"]:
            with self.subTest(ticket=case["request"]["ticket_id"]):
                status, body = post("/tickets/extraction", case["request"])
                self.assertEqual(status, 200)
                self.assertEqual(body, case["response"])

    def test_erros_de_entrada(self):
        for case in self.data["errors"]:
            if case["path"] != "/tickets/extraction":
                continue
            with self.subTest(request=case["request"]):
                status, body = post(case["path"], case["request"])
                self.assertEqual(status, case["status"])
                self.assertEqual(body, case["response"])


if __name__ == "__main__":
    unittest.main()
