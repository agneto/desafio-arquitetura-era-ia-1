# Helpdesk com IA: da integração frágil à arquitetura resiliente

Entrega do desafio "Arquitetura na Era da IA". O enunciado completo está no
[repositório base](https://github.com/devfullcycle/desafio-arquitetura-era-ia-1).

| Onde | O quê |
|---|---|
| tag `v1-coupled` | a aplicação como foi recebida (`app/` idêntico ao do repositório base) mais a suíte de caracterização |
| tag `v2-decoupled` | a aplicação refatorada atrás do AI Gateway, com o mesmo comportamento externo da v1 |
| branch `main` | a versão final: governança, resiliência, fallback e os modos de execução |
| [`docs/adr/`](docs/adr/) | um arquivo por decisão, cada um com o nível (ver [Mapa de decisões](#mapa-de-decisões)) |
| [`docs/refactoring-plan.md`](docs/refactoring-plan.md) | plano, piloto, revisão do plano e handoff para o agente de IA |
| [`metrics/`](metrics/) | o script da métrica e os resultados das três versões (CSV e gráfico A × I) |
| [`tests/characterization/`](tests/characterization/) | a suíte que fixa o comportamento da v1 |
| [`tests/acceptance/`](tests/acceptance/) | os testes dos requisitos 5 e 6 (fluxos, fallback e governança) |

## Visão geral

O helpdesk pede **capacidades lógicas** a um AI Gateway, nunca modelos. São quatro:
`ticket-classification`, `reply-suggestion`, `topics-report` e `order-extraction`.
- **O gateway** (LiteLLM Proxy, serviço `gateway`) é o único que conhece providers, modelos físicos,
  credenciais e preços. Ele também aplica timeout, retry com backoff, fallback, orçamento e limite de
  requisições.
- **Na aplicação,** o único componente que chama o gateway é `app/helpdesk/gateway.py`, montado pelo
  ponto de composição `main.py`. As features dependem só das portas de `ports.py`.
- **Cada feature roda no modo que o contrato dela pede:**
  - F1 e F4 síncronas, com prazo;
  - F2 em streaming SSE (o primeiro trecho chega em menos de 1 s);
  - F3 assíncrona: `202`, consulta de estado e `303` para o resultado.

**Quando um provider cai** (fora do ar ou travado), cada capacidade tenta o primário no máximo 2 vezes
(1 vez se travou) e passa para o modelo equivalente do outro provider. As quatro features continuam
respondendo, com 3 a 5 s a mais.
- **Sem nenhum modelo large:** F1, F2 e F3 respondem com o modelo fraco (`gpt-fake-mini`), e a F4
  recusa com `503` e motivo. Um número de pedido errado custa mais que uma recusa explícita
  (ADR 0005).
- **Sem nenhum provider:** nada fica pendurado. F1, F2 e F4 respondem `503` com motivo em até 13 s, a
  F2 que já começou termina com o evento `error`, e a F3 chega a `failed` com motivo.

**Serviços do compose:**
- `provider-fake` e `edge`: recebidos, não alterados;
- `app`: o helpdesk, que não recebe nenhuma chave de provider;
- `gateway`: [ADR 0002](docs/adr/0002-ai-gateway-litellm-proxy.md);
- `gateway-db`: o Postgres das chaves virtuais e dos orçamentos, justificado pela governança
  ([ADR 0007](docs/adr/0007-governanca-de-chaves-orcamentos-e-limites.md)).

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

- Sobem os cinco serviços.
- O `gateway` cria as chaves virtuais sozinho (`gateway/start.sh` e `gateway/bootstrap_keys.py`) e
  só fica saudável depois disso, e o `app` espera por ele.
- O `.env.example` só tem chaves falsas e locais (as do provider-fake e as do gateway), feitas para
  rodar sem segredo nenhum.

Os testes usam só a biblioteca padrão (Python 3.10 ou mais novo). Falam com a borda (`localhost:8000`),
com o gateway (`localhost:4000`) e com o `/admin` do provider-fake (`localhost:8090`). Cada teste
começa com `/admin/reset`.

```bash
python3 -m unittest discover -s tests/characterization -v   # 8 testes, cerca de 80 s
python3 -m unittest discover -s tests/acceptance -v         # 14 testes, cerca de 2 min
python3 metrics/coupling.py app/helpdesk main               # CSV e gráfico em metrics/results/
```

**Suíte de caracterização.** Fixa o corpo completo das respostas das quatro features, gravado contra a
v1 (`tests/characterization/fixtures/v1-responses.json`):
- 9 tickets em F1 e F4;
- 2 sugestões completas em F2;
- 2 relatórios em F3, um deles com 2 lotes;
- os erros de entrada de cada feature.

Ela passa sem alteração nas tags `v1-coupled` e `v2-decoupled` (`git checkout v1-coupled` e o mesmo
comando).

Na `main`, F2 e F3 mudaram de contrato de propósito (requisito 6), então a suíte da `main` lê a F2
como SSE e a F3 pelo ciclo `202 → status → 303`. Ela confere que **o conteúdo não mudou**:
- os trechos da F2, concatenados, são exatamente o texto da v1;
- o relatório final da F3 é exatamente o da v1.

**Testes de aceite:**
- `test_flows.py` cobre os tempos e os modos do requisito 6;
- `test_resilience.py` cobre o fallback técnico das quatro capacidades e a [tabela de fallback](#tabela-de-fallback);
- `test_governance.py` executa o [roteiro de governança](#roteiro-de-governança).

**Métrica nas três versões:**

```bash
git worktree add ../v1 v1-coupled && python3 metrics/coupling.py ../v1/app/helpdesk v1-coupled
git worktree add ../v2 v2-decoupled && python3 metrics/coupling.py ../v2/app/helpdesk v2-decoupled
python3 metrics/coupling.py app/helpdesk main
```

## Métrica

A régua é a do requisito 3, implementada em `metrics/coupling.py`:
- leitura do código com `ast`, sem importar nada dele;
- Ca e Ce por imports entre módulos de `app/helpdesk/`;
- I = Ce/(Ce+Ca), A = Protocol/ABC sobre o total de classes e D = |A+I−1|, com 2 casas;
- zona de dor: A < 0,5, I < 0,5 e D ≥ 0,5.

A leitura completa e a conferência à mão estão na [ADR 0006](docs/adr/0006-leitura-da-metrica-de-acoplamento.md).

| v1-coupled | v2-decoupled | main |
|---|---|---|
| ![v1-coupled](metrics/results/v1-coupled.svg) | ![v2-decoupled](metrics/results/v2-decoupled.svg) | ![main](metrics/results/main.svg) |

### v1-coupled: três componentes na zona de dor

| Componente | Ca | Ce | D | Por que está lá |
|---|---|---|---|---|
| `config` | 6 | 0 | 1,00 | Concreto, sem dependências e importado por todos. Nele moravam o nome dos modelos, as chaves e as base URLs, justamente o que mais muda. |
| `llm` | 4 | 1 | 0,80 | O SDK dos dois providers, concreto, do qual as quatro features dependiam diretamente. |
| `schemas` | 5 | 0 | 1,00 | Tipos de valor do contrato HTTP. |

As features ficavam em I 0,75 a 0,80, puxadas por dois concretos voláteis.

### v2-decoupled: `config` e `llm` saíram porque deixaram de existir

O piloto mostrou que enxugar o `config` não o tirava da zona: Ca foi de 6 para 7 e D ficou em 1,00.
Um concreto sem dependências tem sempre I = 0 e D = 1. O plano foi revisto
([`docs/refactoring-plan.md`](docs/refactoring-plan.md), seção 3):
- cada feature declara a própria capacidade, e o ponto de composição lê o ambiente;
- nasceu a porta `ports` (`LanguageModel`, `TicketSource`), em A 1,00 e I 0,00, sobre a Main Sequence;
- o SDK foi para um adaptador só, `gateway` (Ca 1);
- as features passaram a depender só de `ports` e `schemas` (I 0,67, D 0,33).

O D das features quase não mudou, mas a direção das dependências mudou: de concretos voláteis para
uma abstração e um contrato estável.

### main: o mesmo desenho, com `jobs` e o erro da porta

- `jobs` (estado das tarefas da F3) entrou em I 0,50, D 0,50, fora da zona.
- `ports` ganhou `ModelUnavailable`, o erro que faz parte do contrato da porta. A caiu para 0,67
  (D 0,33), ainda longe da zona.
- `main` continua em I 1,00 (Ce 9), como deve ser o ponto de composição.

### Exceção declarada

Só **`schemas`** (D 1,00 nas três versões). São os tipos de valor do contrato HTTP. Mudam só quando o
contrato com os clientes muda, nunca por causa de modelo, provider ou infraestrutura. É estável por
natureza (ADR 0006).

Nenhum componente das features nem o que chama o gateway estão na zona de dor.

## Tabela de capacidades

O máximo de tentativas por destino vale para falhas transitórias (`500`, `503`, `429`). Um destino em
timeout recebe 1 tentativa e o gateway passa para o próximo. Configuração: `gateway/config.yaml`.

| Capacidade lógica | Feature | Modelo primário | Fallback técnico | Política com modelo fraco | Timeout por tentativa | Máx. tentativas por destino |
|---|---|---|---|---|---|---|
| `ticket-classification` | F1 Classificar ticket | `gpt-fake-large` (openai) | `claude-fake-large` (anthropic) | usa `gpt-fake-mini` | 4 s | primário 2, fallback técnico 2, fraco 2 |
| `reply-suggestion` | F2 Sugerir resposta | `claude-fake-large` (anthropic) | `gpt-fake-large` (openai) | usa `gpt-fake-mini` | 4 s até o primeiro byte e entre bytes | primário 2, fallback técnico 2, fraco 2 |
| `topics-report` | F3 Relatório de temas | `claude-fake-large` (anthropic) | `gpt-fake-large` (openai) | usa `gpt-fake-mini` | 15 s por lote | primário 2, fallback técnico 2, fraco 2 (por lote) |
| `order-extraction` | F4 Extrair dados do pedido | `gpt-fake-large` (openai) | `claude-fake-large` (anthropic) | **não usa**: falha explícita | 4 s | primário 2, fallback técnico 2 |

- **Retry e backoff só no gateway.** O backoff é exponencial (0,5 s × 2^n com jitter) ou o
  `Retry-After` do `429`. O SDK da aplicação roda com `max_retries=0`, para não multiplicar tentativas.
- **Prazos da aplicação,** acima da soma das tentativas no gateway, para nunca deixar o cliente sem
  resposta:
  - F1 e F4: 13 s;
  - F2: 13 s até o primeiro trecho e 10 s parada no meio;
  - F3: 50 s por lote e 55 s por tarefa.
- Detalhes e a conta de pior caso: [ADR 0005](docs/adr/0005-politica-de-fallback.md).

## Tabela de fallback

Sem nenhum modelo large disponível (os dois em `error_500` ou `timeout`), cada feature tenta o primário,
o fallback técnico e depois segue esta tabela. A decisão de cada linha vem da comparação large contra
mini (ADR 0005).

| Feature | Resposta sem modelo large | Status | Por quê |
|---|---|---|---|
| F1 Classificar | a classificação do `gpt-fake-mini`, no mesmo formato | `200` | o mini classificou 300/300 tickets igual ao large |
| F2 Sugerir resposta | a sugestão do `gpt-fake-mini` em streaming, terminando em `event: end` (texto mais curto: cerca de 1.070 caracteres contra 2.430) | `200` (SSE) | um atendente revisa antes de enviar, e uma sugestão curta é melhor que nenhuma |
| F3 Relatório de temas | a tarefa termina com os lotes feitos pelo `gpt-fake-mini` | `202`, depois `done` (`303` para o resultado `200`) | os temas do mini foram idênticos aos do large |
| F4 Extrair dados do pedido | `{"detail": "order-extraction indisponível no gateway (HTTP 500): primário e fallbacks falharam"}`, sem chamada ao mini | `503` | o mini troca o pedido pela nota fiscal em 15% dos tickets, e a F4 alimenta trocas sem revisão humana |

Sem **nenhum** modelo (os dois providers fora):
- F1 e F4 respondem `503` com o motivo em `detail`;
- a F2 responde `503` antes de abrir o stream;
- a F3 chega a `{"state": "failed", "reason": "topics-report indisponível no gateway (HTTP 500): primário e fallbacks falharam"}`.

## Fluxos

Decisão e justificativa de cada modo: [ADR 0004](docs/adr/0004-modo-de-execucao-por-feature.md).
Todos os comandos passam pela borda.

### F1 Classificar ticket: síncrono

```bash
curl -s -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
```

`200` com `{"ticket_id": "TK-00042", "category": "delivery", "priority": "high"}`, em cerca de 1,2 s.
Sem modelo disponível, `503` com `{"detail": "..."}` em no máximo 13 s.

### F2 Sugerir resposta: streaming (SSE)

```bash
curl -N -X POST localhost:8000/tickets/reply-suggestion -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
```

O `200` vem com `Content-Type: text/event-stream`.
- **Trechos:** `data: {"chunk": "..."}`, o primeiro em cerca de 0,9 s, e o texto inteiro em cerca de 18 s.
- **Fim:** `event: end` com `data: {"ticket_id": "TK-00042"}`.
- **Falha no meio:** `event: error` com `data: {"ticket_id": "TK-00042", "message": "A geração foi interrompida"}`, e o stream termina.
- **Falha antes do primeiro trecho:** `503` com `{"detail": "..."}`.

A resposta leva `X-Accel-Buffering: no` para a borda não acumular os trechos.

### F3 Relatório de temas: assíncrono (Asynchronous Request-Reply)

```bash
# 1. Pedir: 202 em poucos milissegundos, com a URL de estado
curl -s -i -X POST localhost:8000/reports/topics -H "Content-Type: application/json" \
  -d '{"start": "2026-08-01", "end": "2026-08-31"}'
#   HTTP/1.1 202 Accepted
#   location: /reports/topics/status/<id>
#   retry-after: 5
#   {"task_id": "<id>", "state": "pending"}

# 2. Consultar o estado (respeitando o Retry-After)
curl -s -i localhost:8000/reports/topics/status/<id>
#   200 {"state": "running", "progress": "2400/5000"}       enquanto processa
#   303 See Other, location: /reports/topics/<id>           quando termina
#   200 {"state": "failed", "reason": "..."}                se falhou

# 3. Ler o resultado (ou -L no passo 2, que segue o 303)
curl -s localhost:8000/reports/topics/<id>
#   200 {"start": "2026-08-01", "end": "2026-08-31", "total_tickets": 5000, "topics": [...]}
```

O mês leva cerca de 20 s: 34 lotes, até 20 em paralelo.

**Campos além do formato de referência:**
- o `202` traz `{"task_id", "state"}` no corpo;
- o estado `failed` traz `reason`.

**Outros status:**
- `404` com `{"detail": "Tarefa não encontrada"}` para um id desconhecido;
- `409` ao ler o resultado de uma tarefa que não está `done`;
- `422` na hora para um período inválido;
- toda tarefa termina (`done` ou `failed`) em no máximo 55 s.
- As tarefas ficam na memória do `app` e se perdem num reinício (ADR 0004).

### F4 Extrair dados do pedido: síncrono

```bash
curl -s -X POST localhost:8000/tickets/extraction -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
```

`200` com `{"ticket_id": "TK-00042", "order_number": "#481516", "product": null}`, em cerca de 1,1 s.
Sem modelo large, `503` com motivo (não usa modelo fraco).

## Troca de modelo

Arquivo: **`gateway/config.yaml`**. Em `model_list`, ache o destino pelo `model_name` (por exemplo,
`ticket-classification`) e troque o `model`. Se o novo modelo tiver outro preço, troque também
`input_cost_per_token` e `output_cost_per_token`, para o orçamento continuar valendo. Para trocar de
provider, troque também `api_base` e `api_key`, copiando de um destino do outro provider.

Exemplo: F1 do `gpt-fake-large` para o `gpt-fake-mini`.

```bash
APP=$(docker compose ps -q app); docker inspect -f '{{.State.StartedAt}}' $APP   # antes

# em gateway/config.yaml, no destino "model_name: ticket-classification":
#   model: openai/gpt-fake-large       ->  model: openai/gpt-fake-mini
#   input_cost_per_token: 0.0000025    ->  input_cost_per_token: 0.00000015
#   output_cost_per_token: 0.00001     ->  output_cost_per_token: 0.0000006

docker compose restart gateway && docker compose up -d --wait gateway   # reinicia só o gateway e espera ficar saudável

curl -s -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
curl -s "localhost:8090/admin/calls?last=1"           # "model": "gpt-fake-mini"
docker inspect -f '{{.State.StartedAt}}' $APP          # o mesmo de antes: o app não reiniciou
```

O `app` não é reconstruído nem reiniciado. O `up -d --wait gateway` só espera o healthcheck, porque a
configuração é um arquivo montado e o container não é recriado. O gateway volta em cerca de 10 s.

## Roteiro de governança

São duas chaves virtuais de demonstração, criadas no bootstrap (`gateway/keys.yaml`), com limites
pequenos de propósito:
- `demo-orcamento`: orçamento de US$ 0,0001;
- `demo-limite`: 2 requisições por minuto.

A chave da aplicação usa os mesmos mecanismos, com US$ 100 a cada 30 dias e 600 requisições por
minuto (ADR 0007). Os comandos falam direto com o gateway, em `localhost:4000`.

```bash
curl -s -X POST localhost:8090/admin/reset
CORPO='{"model": "ticket-classification", "messages": [{"role": "user", "content": "TASK: classify\nMeu pedido não chegou"}]}'

# Orçamento. Zera o gasto da chave para o roteiro poder ser repetido (master key do .env).
curl -s -X POST localhost:4000/key/sk-demo-orcamento-0001/reset_spend \
  -H "Authorization: Bearer sk-gateway-master-local-0001" -H "Content-Type: application/json" -d '{"reset_to": 0}'
curl -s -o /dev/null -w "%{http_code}\n" localhost:4000/v1/chat/completions \
  -H "Authorization: Bearer sk-demo-orcamento-0001" -H "Content-Type: application/json" -d "$CORPO"   # 200: gasta mais que o orçamento
curl -s localhost:4000/v1/chat/completions \
  -H "Authorization: Bearer sk-demo-orcamento-0001" -H "Content-Type: application/json" -d "$CORPO"   # 429 "type": "budget_exceeded"
curl -s "localhost:8090/admin/calls?last=50" | python3 -c "import json,sys; print(len(json.load(sys.stdin)), 'chamada(s) no provider')"   # 1

# Limite de requisições (2 por minuto)
for i in 1 2 3; do curl -s -o /dev/null -w "%{http_code}\n" localhost:4000/v1/chat/completions \
  -H "Authorization: Bearer sk-demo-limite-0001" -H "Content-Type: application/json" -d "$CORPO"; done   # 200, 200, 429
curl -s localhost:4000/v1/chat/completions \
  -H "Authorization: Bearer sk-demo-limite-0001" -H "Content-Type: application/json" -d "$CORPO"   # 429 "type": "throttling_error"
curl -s "localhost:8090/admin/calls?last=50" | python3 -c "import json,sys; print(len(json.load(sys.stdin)), 'chamada(s) no provider')"   # 3
```

- **As recusas não chegam ao provider:** `/admin/calls` termina com 3 chamadas, 1 da chave de
  orçamento e 2 da de limite.
- **A janela do limite é de 1 minuto:** para repetir o roteiro, espere 60 s.
- **A aplicação também recusa:** se a chave dela for recusada, as features respondem `503` com o
  motivo ("orçamento da chave esgotado" ou "limite de requisições da chave atingido").
- **O mesmo roteiro, automatizado:** `python3 -m unittest tests/acceptance/test_governance.py -v`.

## Mapa de decisões

| ADR | Nível | Resumo |
|---|---|---|
| [0001](docs/adr/0001-politica-corporativa-de-uso-de-ia.md) | corporativa | Todo acesso a modelos passa pelo AI Gateway, só OpenAI e Anthropic homologados (destino nos dois), e o helpdesk tem teto de US$ 100 a cada 30 dias. |
| [0002](docs/adr/0002-ai-gateway-litellm-proxy.md) | solução | LiteLLM Proxy v1.102.1 como serviço `gateway`, entre `app` e providers, com a configuração versionada em `gateway/`. |
| [0003](docs/adr/0003-capacidades-logicas-e-modelos-fisicos.md) | solução | A aplicação pede 4 capacidades lógicas, e o modelo físico de cada uma é configuração do gateway (troca sem reiniciar o `app`). |
| [0004](docs/adr/0004-modo-de-execucao-por-feature.md) | solução | F1 e F4 síncronas com prazo, F2 em streaming SSE, F3 assíncrona (202, estado, 303), e a aplicação `async` de ponta a ponta. |
| [0005](docs/adr/0005-politica-de-fallback.md) | solução | Timeout por destino, até 2 tentativas com backoff só no gateway, fallback técnico em toda capacidade, e modelo fraco em F1, F2 e F3 mas não na F4. |
| [0006](docs/adr/0006-leitura-da-metrica-de-acoplamento.md) | software | Leitura das três medições: `config` e `llm` eliminados, `ports` na Main Sequence e `schemas` como única exceção (estável por natureza). |
| [0007](docs/adr/0007-governanca-de-chaves-orcamentos-e-limites.md) | solução | Chaves virtuais com orçamento e limite de requisições, criadas no bootstrap e guardadas no `gateway-db`, com os preços dos modelos declarados. |
| [0008](docs/adr/0008-portas-e-adaptadores-na-aplicacao.md) | software | Features dependem de portas (`ports.py`), e `gateway.py` é o único componente que chama o gateway, montado só pelo `main.py`. |
