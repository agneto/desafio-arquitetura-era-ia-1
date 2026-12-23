"""F2: POST /tickets/reply-suggestion. Na main, a sugestão chega em streaming (SSE).

O contrato mudou de propósito (requisito 6). O conteúdo não mudou: a soma dos trechos é exatamente
o texto que a v1 devolvia de uma vez, e os erros de entrada continuam iguais.
"""

import unittest

from _http import fixture, post, post_stream, reset_provider


class ReplySuggestionCharacterization(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        reset_provider()
        cls.data = fixture()

    def test_os_trechos_formam_o_mesmo_texto_da_v1(self):
        for case in self.data["reply_suggestion"]:
            with self.subTest(ticket=case["request"]["ticket_id"]):
                status, content_type, text, events = post_stream("/tickets/reply-suggestion", case["request"])
                self.assertEqual(status, 200)
                self.assertTrue(content_type.startswith("text/event-stream"))
                self.assertEqual(text, case["response"]["suggestion"])
                self.assertEqual(events, [("end", {"ticket_id": case["response"]["ticket_id"]})])

    def test_erros_de_entrada(self):
        for case in self.data["errors"]:
            if case["path"] != "/tickets/reply-suggestion":
                continue
            with self.subTest(request=case["request"]):
                status, body = post(case["path"], case["request"])
                self.assertEqual(status, case["status"])
                self.assertEqual(body, case["response"])


if __name__ == "__main__":
    unittest.main()
