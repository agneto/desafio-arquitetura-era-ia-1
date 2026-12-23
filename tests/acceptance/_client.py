"""Cliente HTTP dos testes de aceite (só biblioteca padrão). Fala com a borda, com o gateway e com o
/admin do provider-fake, que é o instrumento de prova do desafio."""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

HELPDESK = os.environ.get("HELPDESK_URL", "http://localhost:8000")
GATEWAY = os.environ.get("GATEWAY_URL", "http://localhost:4000")
PROVIDER = os.environ.get("PROVIDER_URL", "http://localhost:8090")
TICKET = {"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_opener = urllib.request.build_opener(NoRedirect)


def request(method: str, url: str, body=None, headers=None, timeout: float = 90):
    """Devolve (status, headers, corpo bruto, segundos). Não segue redirecionamentos."""
    data = json.dumps(body).encode() if body is not None else (b"" if method == "POST" else None)
    req = urllib.request.Request(url, data, {"Content-Type": "application/json", **(headers or {})},
                                 method=method)
    start = time.monotonic()
    try:
        with _opener.open(req, timeout=timeout) as response:
            return response.status, response.headers, response.read(), time.monotonic() - start
    except urllib.error.HTTPError as error:
        return error.code, error.headers, error.read(), time.monotonic() - start


def post(path: str, body, timeout: float = 90):
    status, headers, raw, seconds = request("POST", HELPDESK + path, body, timeout=timeout)
    return status, headers, (json.loads(raw) if raw else None), seconds


def get(path: str, timeout: float = 30):
    status, headers, raw, seconds = request("GET", HELPDESK + path, timeout=timeout)
    return status, headers, (json.loads(raw) if raw else None), seconds


def reset() -> None:
    request("POST", PROVIDER + "/admin/reset")


def fail(provider: str, mode: str, model: str | None = None) -> None:
    body = {"provider": provider, "mode": mode, **({"model": model} if model else {})}
    status, _, raw, _ = request("POST", PROVIDER + "/admin/failures", body)
    assert status == 200, raw


def calls(last: int = 200) -> list[dict]:
    """Chamadas recebidas pelo provider, da mais antiga para a mais recente."""
    _, _, raw, _ = request("GET", f"{PROVIDER}/admin/calls?last={last}")
    return list(reversed(json.loads(raw)))


def stream_suggestion(ticket: dict = TICKET, timeout: float = 60) -> dict:
    """Consome a F2 como um cliente SSE e mede o tempo até o primeiro trecho."""
    req = urllib.request.Request(HELPDESK + "/tickets/reply-suggestion", json.dumps(ticket).encode(),
                                 {"Content-Type": "application/json"}, method="POST")
    start = time.monotonic()
    result = {"status": None, "content_type": None, "first_chunk_s": None, "total_s": None,
              "text": "", "events": [], "body": None}
    try:
        response = urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as error:
        result.update(status=error.code, body=json.loads(error.read() or b"null"),
                      total_s=time.monotonic() - start)
        return result
    with response:
        result["status"] = response.status
        result["content_type"] = response.headers.get("Content-Type")
        event = "message"
        for raw in response:
            line = raw.decode("utf-8").rstrip("\n")
            if line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
                if event == "message" and "chunk" in data:
                    if result["first_chunk_s"] is None:
                        result["first_chunk_s"] = time.monotonic() - start
                    result["text"] += data["chunk"]
                else:
                    result["events"].append((event, data))
            elif line == "":
                event = "message"
    result["total_s"] = time.monotonic() - start
    return result


def wait_report(location: str, limit_s: float = 90) -> tuple[str, dict, float]:
    """Consulta a URL de estado até 303 (done) ou failed. Devolve (estado, corpo final, segundos)."""
    start = time.monotonic()
    while time.monotonic() - start < limit_s:
        status, headers, body, _ = get(location)
        if status == 303:
            result_status, _, report, _ = get(headers["Location"])
            assert result_status == 200, (result_status, report)
            return "done", report, time.monotonic() - start
        assert status == 200, (status, body)
        if body["state"] == "failed":
            return "failed", body, time.monotonic() - start
        assert body["state"] in ("pending", "running"), body
        time.sleep(1)
    raise AssertionError(f"a tarefa não terminou em {limit_s} s")
