# Helpdesk com IA: da integração frágil à arquitetura resiliente

> Estado deste commit (`v2-decoupled`): a aplicação refatorada atrás do AI Gateway (LiteLLM), com o
> **mesmo comportamento externo** da recebida. As rotas continuam síncronas, há um modelo large por
> capacidade e a suíte de caracterização passa sem alteração. Plano, piloto e handoff:
> [`docs/refactoring-plan.md`](docs/refactoring-plan.md). Medições: `metrics/results/`. O enunciado
> completo continua no [repositório base](https://github.com/devfullcycle/desafio-arquitetura-era-ia-1).

## Visão geral

O helpdesk usa IA em quatro features, e cada uma chama o SDK do provider direto do código: F1 e F4 na
OpenAI, F2 e F3 na Anthropic, com os nomes dos modelos e as chaves dentro de `app/`. Tudo responde de
forma síncrona e sem timeout nem retry configurados (valem os padrões dos SDKs: 600 s de leitura e
2 novas tentativas). Quando um provider cai, as features dele respondem `500`. Quando ele trava, as
requisições prendem threads até o pool de 40 se esgotar, e aí o helpdesk inteiro para, inclusive o `/health`.

Na `v2-decoupled`, a aplicação pede **capacidades lógicas** ao gateway com uma chave virtual
própria. São quatro: `ticket-classification`, `reply-suggestion`, `topics-report` e `order-extraction`.
- Provider, modelo físico e credencial ficam só em `gateway/`.
- Quem chama o gateway é um único componente, `app/helpdesk/gateway.py`, montado pelo `main.py`.
- As features dependem só da porta `LanguageModel` (`ports.py`).

Governança, resiliência e os novos modos de execução entram depois desta tag. Por isso, nesta tag a
aplicação ainda sofre as dores 1 a 3.

## Diagnóstico da v1

Ambiente: `cp .env.example .env && docker compose up -d --build --wait`. Todas as chamadas passam
pela borda (`localhost:8000`). Antes de cada cenário, rodei `curl -s -X POST localhost:8090/admin/reset`.

### Dor 1: o relatório do mês não chega

```bash
curl -s -o /dev/null -w "status=%{http_code} total=%{time_total}s\n" -X POST localhost:8000/reports/topics \
  -H "Content-Type: application/json" -d '{"start": "2026-08-01", "end": "2026-08-31"}'
curl -s "localhost:8090/admin/calls?last=5000"   # repetido nos minutos seguintes
```

| O que observei | Valor |
|---|---|
| Resposta da borda | `504 Gateway Time-out` em **30,0 s** |
| Chamadas `topics` em `/admin/calls` depois do 504 | continuaram chegando por mais **5 min 2 s**. A tarefa inteira foi de 23:56:27 a 00:01:59 UTC (5 min 32 s) |
| Total da tarefa abandonada | **34 chamadas** a `claude-fake-large`, 222.114 tokens de entrada e 12.162 de saída |
| Custo pelo preço do README do provider | **US$ 0,85** por um relatório que ninguém recebeu |

**Causa no código:**
- `app/helpdesk/report.py:15-22` percorre os 5.000 tickets em 34 lotes de 150, **um depois do outro**. Cada lote leva cerca de 9,5 s (0,8 s até o primeiro token mais uns 330 tokens a 40 tokens/s).
- `app/helpdesk/main.py:30-32` devolve o relatório no corpo da mesma requisição síncrona.
- A borda (`edge/nginx.conf:21`, `proxy_read_timeout 30s`) desiste com 30 s sem nenhum byte. Na cadeia de proxies, vence o timeout mais curto, e ele não é o da aplicação.
- Desistir não é cancelar: o worker do uvicorn continua o laço até o fim, e o provider continua cobrando.

### Dor 2: a sugestão deixa o atendente olhando uma tela parada

```bash
curl -s -o /dev/null -w "status=%{http_code} primeiro_byte=%{time_starttransfer}s total=%{time_total}s\n" \
  -X POST localhost:8000/tickets/reply-suggestion -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
```

| O que observei | Valor |
|---|---|
| Status | `200` |
| Primeiro byte | **15,99 s** |
| Total | 16,0 s: o primeiro byte é o último, e nada aparece antes do texto inteiro |
| `/admin/calls` | 1 chamada `claude-fake-large`, `task: suggest`, `stream: false`, 606 tokens de saída, 15.954 ms |

**Causa no código:** `app/helpdesk/llm.py:20-26` chama `messages.create` sem streaming.
`app/helpdesk/suggestion.py:5-7` e `main.py:20-22` montam um JSON só no fim. São 606 tokens a 40 tokens/s
(15,2 s) mais 0,8 s até o primeiro token. Com 2.400 caracteres, a saída longa está bem perto dos 30 s da borda.

### Dor 3: com um provider fora do ar ou travado, o helpdesk para

**3a. Provider fora do ar (Anthropic em `error_500`)**

```bash
curl -s -X POST localhost:8090/admin/failures -H "Content-Type: application/json" \
  -d '{"provider": "anthropic", "mode": "error_500"}'
curl -s -w "\nstatus=%{http_code} total=%{time_total}s\n" -X POST localhost:8000/tickets/reply-suggestion \
  -H "Content-Type: application/json" -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou"}'
```

A F2 respondeu `500 Internal Server Error` em 1,3 s, e a F1 (OpenAI) continuou respondendo `200`.
`/admin/calls` mostra **3 chamadas** `claude-fake-large` com `500`, a original e 2 novas tentativas
automáticas do SDK, e nenhuma tentativa em outro provider. Não existe fallback: metade do helpdesk
(F2 e F3) fica fora do ar enquanto a Anthropic estiver fora.

**3b. Provider travado (OpenAI em `timeout`)**

```bash
curl -s -X POST localhost:8090/admin/failures -H "Content-Type: application/json" \
  -d '{"provider": "openai", "mode": "timeout"}'
curl -s -o /dev/null -w "F1 status=%{http_code} total=%{time_total}s\n" -X POST localhost:8000/tickets/classification \
  -H "Content-Type: application/json" -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou"}'
```

- F1 e F4 terminam em **504 da borda aos 30 s**.
- Em `/admin/calls`, a chamada fica com `duration_ms: null`. A aplicação continua esperando: o SDK
  tem leitura de 600 s e mais 2 tentativas. Contra o modo `timeout`, que segura a conexão por 300 s,
  isso dá até 15 min por requisição.

Para medir o efeito em cascata, disparei 40 requisições à F1 em paralelo e, 3 s depois, uma requisição
à F2, cujo provider estava saudável, e uma ao `/health`:

| Requisição | Resultado |
|---|---|
| F2 (Anthropic saudável) | **504 em 30,0 s**, e nenhuma chamada da Anthropic chegou ao `/admin/calls` |
| `GET /health` | **504 em 30,2 s** |

**Causa no código:**
- `app/helpdesk/llm.py:8-9` cria os clientes sem `timeout` e sem `max_retries`.
- `app/helpdesk/config.py:10-13` amarra cada feature a um provider, sem alternativa.
- `app/helpdesk/main.py:10-32` declara todas as rotas como `def` síncronas. O FastAPI as roda num pool de
  **40 threads** (limite padrão do AnyIO, conferido dentro do container). Com 40 threads presas no
  provider travado, nem a rota do provider saudável nem o `/health` conseguem thread.

### Dor 4: trocar o modelo exige mudar código e reconstruir

```bash
sed -i '' 's/^CLASSIFICATION_MODEL = "gpt-fake-large"/CLASSIFICATION_MODEL = "gpt-fake-mini"/' app/helpdesk/config.py
time docker compose up -d --build --wait app      # 27 s; o container app é recriado
curl -s -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
curl -s "localhost:8090/admin/calls?last=1"       # provider=openai, model=gpt-fake-mini
git checkout app/helpdesk/config.py && docker compose up -d --build --wait app   # desfeito antes da tag
```

**Causa no código:**
- O nome do modelo físico está em `app/helpdesk/config.py:10-13`; as chaves e as base URLs, em `config.py:3-7`.
- Trocar um nome exige commit, rebuild da imagem e recriação do container. Foram 27 s, e a aplicação
  ficou fora durante a recriação.
- Trocar de provider é pior: além do nome, muda o SDK chamado (`llm.call_openai` ou `llm.call_anthropic`)
  dentro de cada feature.

### Reconhecimento: large contra mini

As fricções pedem comparar os tamanhos antes de decidir qualquer fallback com modelo fraco.
`scripts/compare_models.py` chama cada tarefa nos dois tamanhos, direto no provider-fake, sobre os
300 primeiros tickets:

```bash
python3 scripts/compare_models.py 300
```

| Tarefa | Saídas iguais (large = mini) | Diferença observada |
|---|---|---|
| classify | 300/300 | nenhuma |
| extract | 210/300 | `order_number` diferente em 45 (o mini pega a nota fiscal); `product` perdido em 54 |
| suggest | 0/20 | texto menor: 2.427 caracteres em média (large) contra 1.068 (mini); mesma abertura |
| topics | 1/1 (lote de 150) | nenhuma |

## Como rodar

```bash
cp .env.example .env
docker compose up -d --build --wait
curl -s localhost:8000/health
```

O compose sobe `provider-fake`, `edge`, `app`, `gateway` (LiteLLM Proxy, porta 4000) e `gateway-db`
(Postgres das chaves virtuais). A chave virtual da aplicação é criada sem passo manual pelo
`gateway/start.sh`, e o serviço `gateway` só fica saudável depois disso.

### Métrica de acoplamento

```bash
python3 metrics/coupling.py app/helpdesk main                  # o checkout atual
git worktree add ../v1 v1-coupled && python3 metrics/coupling.py ../v1/app/helpdesk v1-coupled
```

Grava `metrics/results/<nome>.csv` e `metrics/results/<nome>.svg` (gráfico A × I com a Main Sequence).

### Suíte de caracterização

Usa só a biblioteca padrão (Python 3.9+), fala com a borda (`localhost:8000`) e com o `/admin` do
provider-fake (`localhost:8090`). Leva cerca de 80 s, porque a v1 é síncrona e a F2 leva 16 s.

```bash
python3 -m unittest discover -s tests/characterization -v
```

O que a suíte fixa: o corpo completo das respostas das 4 features (9 tickets em F1 e F4, 2 sugestões
completas em F2, 2 relatórios curtos em F3, um deles de 2 lotes) e pelo menos um erro de entrada por
feature. As respostas esperadas estão em `tests/characterization/fixtures/v1-responses.json`, gravadas
contra a aplicação recebida.
