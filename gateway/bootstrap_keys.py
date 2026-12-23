"""Cria ou atualiza as chaves virtuais declaradas em /gateway/keys.yaml, sem passo manual.

Roda dentro do serviço gateway, depois que o proxy responde. Os valores das chaves vêm de variáveis
de ambiente (os.environ/NOME), como no config.yaml do LiteLLM. Idempotente: a chave cujo alias já existe
no banco é atualizada com os limites do arquivo.
"""

import json
import os
import time
import urllib.error
import urllib.request

PROXY = "http://127.0.0.1:4000"
MASTER = os.environ["LITELLM_MASTER_KEY"]


def call(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(PROXY + path, data, method=method, headers={
        "Authorization": f"Bearer {MASTER}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"{}")


def env_value(value):
    if isinstance(value, str) and value.startswith("os.environ/"):
        return os.environ[value.removeprefix("os.environ/")]
    return value


def wait_for_proxy(deadline_s: float = 240) -> None:
    start = time.monotonic()
    while time.monotonic() - start < deadline_s:
        try:
            urllib.request.urlopen(PROXY + "/health/readiness", timeout=3).close()
            return
        except Exception:
            time.sleep(1)
    raise SystemExit("gateway: o proxy não ficou pronto a tempo")


def main() -> None:
    import yaml  # vem na imagem do LiteLLM

    wait_for_proxy()
    keys = yaml.safe_load(open("/gateway/keys.yaml", encoding="utf-8"))["keys"]
    for spec in keys:
        body = {k: env_value(v) for k, v in spec.items()}
        _, found = call("GET", f"/key/list?key_alias={body['key_alias']}")
        if found.get("total_count"):
            status, answer = call("POST", "/key/update", body)
            action = "atualizada"
        else:
            status, answer = call("POST", "/key/generate", body)
            action = "criada"
        if status != 200:
            raise SystemExit(f"gateway: falha ao preparar a chave {spec.get('key_alias')}: {status} {answer}")
        print(f"gateway: chave {spec.get('key_alias')} {action}", flush=True)
    warm_up(env_value(keys[0]["key"]))
    open("/tmp/keys-ready", "w").close()


def warm_up(app_key: str) -> None:
    """Aquece a autenticação da chave da aplicação (lida do banco e guardada em cache) sem chamar
    nenhum provider, para a primeira requisição real não pagar esse custo. Falhar aqui não é fatal."""
    request = urllib.request.Request(PROXY + "/v1/models", headers={"Authorization": f"Bearer {app_key}"})
    try:
        urllib.request.urlopen(request, timeout=30).close()
    except Exception as error:
        print(f"gateway: aquecimento ignorado ({error})", flush=True)


if __name__ == "__main__":
    main()
