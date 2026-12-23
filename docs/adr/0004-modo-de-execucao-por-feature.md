# 0004. Decidir o modo de execução de cada feature: síncrono, streaming ou assíncrono

- Status: aceita
- Data: 2026-12-22
- Nível: solução

## Contexto

Na v1 as quatro features eram síncronas, com o resultado no corpo da resposta. Três fatos medidos pesam:
- **A borda encerra com 504 depois de 30 s sem nenhum byte** (`edge/nginx.conf:21`), e esse
  timeout não é nosso.
- **Uma chamada a LLM não é uma chamada HTTP comum:** a F2 levou 16 s, e a F3 do mês, 34 lotes
  sequenciais, levou 5 min 32 s.
- **Rotas `def` síncronas presas em provider travado esgotaram o pool de 40 threads** e derrubaram
  até o `/health`.

A pergunta não é qual modo adotar, mas qual modo para cada caso de uso. Para cada feature, a árvore
de decisão do módulo de fluxos de chamada responde três perguntas:
- **Alguém está esperando agora?**
- **Cabe no orçamento de latência?**
- **O resultado é consumível aos poucos?**

## Opções consideradas

Para cada feature: síncrono (resultado no corpo), streaming (SSE no mesmo HTTP) ou assíncrono
(Asynchronous Request-Reply: 202, consulta de estado e 303 para o resultado).

## Decisão

Em todos os modos, a aplicação passou a ser `async` de ponta a ponta: rotas `async def` e
`AsyncOpenAI`. Uma requisição esperando o gateway não ocupa mais thread, e um provider travado não
esgota mais o pool que servia as outras features.

### F1 Classificar ticket: **síncrono**

- **Alguém está esperando agora?** Sim: o cliente, na tela de abertura do ticket.
- **Cabe no orçamento de latência?** Sim. O requisito é 3 s, e o medido pela borda é 1,1 a 1,3 s
  (0,8 s até o primeiro token mais 11 tokens). Mesmo com o primário fora (error_500), dá 3,1 s.
- **É consumível aos poucos?** Não: são dois valores fixos (`category`, `priority`), e meio JSON não
  serve para nada.
- **Prazo explícito:** 13 s (`classification.DEADLINE_S`), abaixo dos 15 s do requisito.
  - Com o primário em `timeout`, o fallback técnico responde em 5,2 s.
  - No pior caso, com todos os destinos travados (4 s + 4 s + 4 s no gateway), a aplicação responde
    `503` com motivo aos 13 s.

### F2 Sugerir resposta: **streaming (SSE)**

- **Alguém está esperando agora?** Sim: o atendente, olhando a tela.
- **Cabe no orçamento de latência?** Não em modo síncrono: são 16 s para 606 tokens a 40 tokens/s,
  e o requisito pede o primeiro trecho em 1,5 s.
- **É consumível aos poucos?** Sim: é texto longo, que o atendente começa a ler e editar assim que
  aparece. É o caso canônico de streaming.
- **Resultado:**
  - primeiro trecho pela borda em 0,85 s;
  - texto completo em cerca de 18 s, chegando continuamente;
  - a conexão continua aberta, mas sempre enviando bytes, então a borda não corta.
- **Contrato** (os "Contratos sugeridos" do enunciado):
  - `Content-Type: text/event-stream`;
  - `data: {"chunk": ...}` para cada trecho;
  - `event: end` com `{"ticket_id"}` no fim.
- **Erros:**
  - Falha no meio do stream, quando o 200 já foi enviado: chega como
    `event: error` com `{"ticket_id", "message": "A geração foi interrompida"}`, e o stream termina.
  - Falha antes do primeiro trecho: ainda dá tempo de responder `503` com motivo (a aplicação espera
    o primeiro trecho, com prazo de 13 s, antes de enviar os cabeçalhos).
  - Stream parado por mais de 10 s: vira evento `error`.
- **Sem buffer no caminho:**
  - A resposta leva `X-Accel-Buffering: no`, que desliga o buffer do nginx da borda só para ela.
  - O LiteLLM repassa os pedaços (o primeiro chega em 0,84 s direto no gateway), e o FastAPI envia
    cada `yield`.

### F3 Relatório de temas: **assíncrono (Asynchronous Request-Reply)**

- **Alguém está esperando agora?** Não: é um painel interno, e ninguém fica olhando para ele.
- **Cabe no orçamento de latência?** Não.
  - Sequencial, levou 5 min 32 s.
  - Mesmo em paralelo leva cerca de 20 s. O requisito pede que o pedido seja aceito em 1 s.
  - Prender uma conexão por esse tempo é o que fazia a v1 morrer na borda.
- **É consumível aos poucos?** Não: o relatório é uma agregação (contagens e exemplos somados sobre
  os 5.000 tickets), e um pedaço dele não responde à pergunta.
- **O painel não expõe callback.** Por isso o padrão é consulta de estado, não webhook.
- **Contrato:**
  - `POST /reports/topics` devolve `202 Accepted` com `Location: /reports/topics/status/{id}` e
    `Retry-After: 5`, em 3 a 7 ms;
  - `GET /reports/topics/status/{id}` devolve `200` com `{"state": "pending" | "running", "progress": "3000/5000"}`,
    ou `{"state": "failed", "reason": "..."}`;
  - quando a tarefa chega a `done`, a mesma URL devolve `303 See Other` apontando para
    `/reports/topics/{id}`, que devolve o relatório no formato de sempre;
  - consultar o resultado antes da hora devolve `409`, e um id desconhecido, `404`;
  - entrada inválida (`start > end`) continua sendo `422` na hora, antes de criar a tarefa.
- **Execução:**
  - os 34 lotes rodam em paralelo, até 20 por vez (2 ondas de cerca de 10 s, total medido de 20,2 s);
  - o resultado é somado na ordem dos lotes, então o relatório é idêntico ao da v1 (a suíte de
    caracterização da `main` confere isso);
  - se um lote falhar depois do primário, do fallback técnico e do mini, o `TaskGroup` cancela os
    outros, e a tarefa vai para `failed` com o motivo.
- **Nunca preso em `running`:**
  - toda tarefa tem prazo de 55 s (`report.JOB_DEADLINE_S`), abaixo dos 60 s do requisito;
  - com os dois providers em `error_500`, a tarefa chegou a `failed` em 7,1 s.

### F4 Extrair dados do pedido: **síncrono**

- **Alguém está esperando agora?** Sim: a automação de troca e devolução, que é quem consome.
- **Cabe no orçamento de latência?** Sim, 1,1 s.
- **É consumível aos poucos?** Não: são dois campos estruturados, e a automação precisa dos dois
  certos ou de nenhum.
- **Prazo explícito:** 13 s (`extraction.DEADLINE_S`). Sem modelo fraco (ADR 0005), a falha é
  explícita: `503` com motivo, em 5 s quando os dois large estão fora.

### Onde fica o estado das tarefas da F3 (sem serviço novo)

O estado fica na memória do processo da aplicação (`app/helpdesk/jobs.py`), e o compose não ganhou
fila, worker nem banco para isso. Os motivos:
- sobreviver a um reinício com tarefas em andamento está **fora do escopo** do enunciado;
- deduplicar pedidos repetidos também está fora;
- um único processo uvicorn atende tudo.

Cada peça nova precisaria de um ADR e de operação, sem atender a nenhum requisito. A ADR seria
revista se a aplicação passasse a rodar com mais de um processo ou réplica, porque aí o estado
precisa ser compartilhado (por exemplo, numa fila com um banco).

## Consequências

- Fica melhor:
  - nenhuma feature termina em 504 da borda;
  - a espera percebida da F2 cai de 16 s para menos de 1 s;
  - a F3 entrega os 5.000 tickets;
  - um provider travado não derruba as outras features.
- Fica pior:
  - **F2:** o status HTTP sai antes do fim, então o erro tardio precisa de um evento próprio.
  - **F3:** passa a ter estado, URLs de consulta e um prazo a vigiar. Tarefas em memória se perdem
    num reinício, conscientemente.
- Passa a ser necessário:
  - manter o `X-Accel-Buffering: no` (sem ele, a borda pode segurar os trechos);
  - revisar `PARALLEL_BATCHES` e os prazos se o volume do mês crescer. Com o primário da F3 travado,
    o mês terminou em 50,6 s: 2 ondas de 15 s de timeout mais cerca de 10 s do fallback.

## Evidência

`tests/acceptance/test_flows.py` cobre cada item do requisito 6, pela borda:

| Cenário | Medido |
|---|---|
| F1 em ≤ 3 s | 1,26 s |
| F2: primeiro trecho em ≤ 1,5 s e antes da metade do total | 0,85 s de 17,9 s |
| F3: aceito em ≤ 1 s, depois `total_tickets: 5000` com 34 chamadas `topics` em `/admin/calls` | aceito em 3 ms, pronto em 20,2 s |
| F3 com os dois providers fora | `failed` com motivo em 7,1 s |
| F1 com o primário em `timeout` | 5,2 s |
| F2 com `midstream_error` | evento `error` depois de 604 caracteres |

Os curls exatos estão no README ("Fluxos").
