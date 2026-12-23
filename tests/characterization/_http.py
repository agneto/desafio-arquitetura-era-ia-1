"""Acesso HTTP da suíte de caracterização. Só biblioteca padrão: roda com qualquer Python 3.9+."""

import json
import os
import urllib.error
import urllib.request
from pathlib import Path

HELPDESK = os.environ.get("HELPDESK_URL", "http://localhost:8000")  # a borda, como o avaliador usa
PROVIDER = os.environ.get("PROVIDER_URL", "http://localhost:8090")
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "v1-responses.json"


def post(path: str, body, timeout: float = 60):
    """POST JSON na borda. Devolve (status, corpo decodificado)."""
    request = urllib.request.Request(
        HELPDESK + path, json.dumps(body).encode(), {"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"null")


def reset_provider() -> None:
    """Volta o provider-fake ao modo normal, para a suíte medir o comportamento sem falhas."""
    request = urllib.request.Request(PROVIDER + "/admin/reset", b"", method="POST")
    urllib.request.urlopen(request, timeout=10).close()


def fixture() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))
