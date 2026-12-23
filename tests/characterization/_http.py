"""Acesso HTTP da suíte de caracterização. Só biblioteca padrão: roda com qualquer Python 3.9+."""

import json
import os
import time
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


# Contrato novo da main (requisito 6): F2 em streaming e F3 assíncrona.
# As tags v1-coupled e v2-decoupled guardam a suíte do contrato antigo, toda síncrona.

def post_stream(path: str, body, timeout: float = 60):
    """POST que responde em SSE. Devolve (status, Content-Type, texto dos trechos, demais eventos)."""
    request = urllib.request.Request(
        HELPDESK + path, json.dumps(body).encode(), {"Content-Type": "application/json"}, method="POST")
    try:
        response = urllib.request.urlopen(request, timeout=timeout)
    except urllib.error.HTTPError as error:
        return error.code, error.headers.get("Content-Type"), json.loads(error.read() or b"null"), []
    text, events, event = "", [], "message"
    with response:
        for raw in response:
            line = raw.decode("utf-8").rstrip("\n")
            if line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
                if event == "message":
                    text += data["chunk"]
                else:
                    events.append((event, data))
            elif line == "":
                event = "message"
        return response.status, response.headers.get("Content-Type"), text, events


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def post_async(path: str, body, limit_s: float = 90):
    """Asynchronous Request-Reply: POST (202 + Location), consulta o estado até 303 e lê o resultado.

    Devolve (status do POST, corpo). Corpo: o erro (se não for 202), o resultado (done) ou o estado (failed).
    """
    opener = urllib.request.build_opener(_NoRedirect)
    request = urllib.request.Request(
        HELPDESK + path, json.dumps(body).encode(), {"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            status, location = response.status, response.headers["Location"]
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"null")
    start = time.monotonic()
    while time.monotonic() - start < limit_s:
        try:
            with opener.open(HELPDESK + location, timeout=30) as response:
                state = json.loads(response.read())
        except urllib.error.HTTPError as error:
            if error.code != 303:
                raise
            with urllib.request.urlopen(HELPDESK + error.headers["Location"], timeout=30) as response:
                return status, json.loads(response.read())
        if state["state"] == "failed":
            return status, state
        time.sleep(1)
    raise AssertionError(f"a tarefa não terminou em {limit_s} s")
