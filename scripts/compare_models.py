"""Compara large e mini em cada tarefa, direto no provider-fake (evidência do ADR de fallback).

Uso, com o compose no ar:  python3 scripts/compare_models.py [quantidade_de_tickets]
Só usa a biblioteca padrão. Fala com o provider-fake em localhost:8090.
"""

import json
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PROVIDER = "http://localhost:8090/openai/v1/chat/completions"
KEY = "sk-fake-openai-0001"  # chave do provider-fake, não é segredo (ver .env.example)
TICKETS = Path(__file__).resolve().parent.parent / "data" / "tickets.jsonl"


def ask(model: str, task: str, content: str) -> str:
    body = {"model": model, "messages": [{"role": "user", "content": f"TASK: {task}\n{content}"}]}
    request = urllib.request.Request(PROVIDER, json.dumps(body).encode(), method="POST", headers={
        "Authorization": f"Bearer {KEY}", "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=120) as response:
        return json.load(response)["choices"][0]["message"]["content"]


def both(task: str, content: str) -> tuple[str, str]:
    return ask("gpt-fake-large", task, content), ask("gpt-fake-mini", task, content)


def main() -> None:
    amount = int(sys.argv[1]) if len(sys.argv) > 1 else 300
    tickets = [json.loads(line) for line in TICKETS.open(encoding="utf-8")][:amount]
    with ThreadPoolExecutor(max_workers=16) as pool:
        classify = list(pool.map(lambda t: both("classify", t["text"]), tickets))
        extract = list(pool.map(lambda t: both("extract", t["text"]), tickets))
        suggest = list(pool.map(lambda t: both("suggest", t["text"]), tickets[:20]))
        batch = "\n".join(f"[{t['id']}] {t['text']}" for t in tickets[:150])
        topics = both("topics", batch)

    print(f"Amostra: {amount} tickets de data/tickets.jsonl (sugestão: 20; tópicos: 1 lote de 150)\n")
    print("| Tarefa | Saídas iguais (large = mini) | Diferença observada |")
    print("|---|---|---|")
    same = sum(a == b for a, b in classify)
    print(f"| classify | {same}/{amount} | nenhuma |")

    wrong_order = sum(json.loads(a)["order_number"] != json.loads(b)["order_number"] for a, b in extract)
    lost_product = sum(json.loads(a)["product"] is not None and json.loads(b)["product"] is None
                       for a, b in extract)
    same = sum(a == b for a, b in extract)
    print(f"| extract | {same}/{amount} | order_number diferente em {wrong_order}; "
          f"product perdido (null) em {lost_product} |")

    large_len = sum(len(a) for a, _ in suggest) / len(suggest)
    mini_len = sum(len(b) for _, b in suggest) / len(suggest)
    same_open = sum(a.split("\n\n")[0] == b.split("\n\n")[0] for a, b in suggest)
    print(f"| suggest | 0/{len(suggest)} | texto menor: média de {large_len:.0f} caracteres (large) "
          f"contra {mini_len:.0f} (mini); mesma abertura em {same_open}/{len(suggest)} |")
    print(f"| topics | {int(topics[0] == topics[1])}/1 | "
          f"{'nenhuma' if topics[0] == topics[1] else 'temas diferentes'} |")

    print("\nExemplos de extract em que o mini erra:")
    shown = 0
    for ticket, (a, b) in zip(tickets, extract):
        if a != b and shown < 3:
            print(f"- {ticket['id']}: \"{ticket['text'][:90]}...\"\n  large={a}\n  mini ={b}")
            shown += 1


if __name__ == "__main__":
    main()
