# 0005. Política de resiliência e fallback: técnico em toda capacidade, modelo fraco decidido por feature

- Status: aceita
- Data: 2026-12-22
- Nível: solução

## Contexto

Na v1 não havia timeout nem fallback, e valiam os padrões dos SDKs: 600 s de leitura e 2 novas
tentativas. O diagnóstico mostrou três efeitos:
- um provider fora derrubava as features dele (3 chamadas com `500` e depois `500` para o cliente);
- um provider travado prendia a requisição muito além dos 30 s da borda;
- retries configurados em mais de um lugar se multiplicam.

Há duas perguntas diferentes:
1. **Fallback técnico.** Para onde ir quando o destino primário falha? Existe um destino equivalente:
   os dois large dão a mesma saída para a mesma entrada.
2. **Fallback com modelo fraco.** Quando não há nenhum large, uma resposta pior é melhor que nenhuma
   **para quem consome esta feature**? É decisão de produto, e precisa de evidência.

### Evidência: o que o mini devolve em cada tarefa

`python3 scripts/compare_models.py 300` chama cada tarefa nos dois tamanhos, direto no provider-fake,
sobre os 300 primeiros tickets de `data/tickets.jsonl`:

| Tarefa | Saídas iguais (large = mini) | Diferença observada |
|---|---|---|
| classify | **300/300** | nenhuma |
| extract | **210/300** | `order_number` diferente em **45** e `product` perdido (`null`) em **54** |
| suggest | 0/20 | texto menor: 2.427 caracteres em média (large) contra 1.068 (mini); mesma abertura em 20/20 |
| topics | **1/1** (lote de 150) | nenhuma |

Na extração, o mini pega o primeiro número de seis dígitos do texto, que pode ser a nota fiscal. Exemplos:

| Ticket | large | mini |
|---|---|---|
| TK-00002: "Tenho aqui a nota fiscal 530720. O produto veio quebrado na caixa, pedido #605065..." | `#605065` | `#530720` (nota fiscal) |
| TK-00015: "...nota fiscal 197527. Preciso fazer a troca do pedido 972600..." | `#972600` | `#197527` (nota fiscal) |

## Opções consideradas

1. Sem fallback: cada capacidade depende de um provider (a v1).
2. Fallback técnico em toda capacidade e modelo fraco em todas.
3. **Fallback técnico em toda capacidade e modelo fraco decidido feature por feature, pela evidência acima.**

## Decisão

Opção 3.

### Mecanismos e onde cada um mora

| Mecanismo | Onde | Valor |
|---|---|---|
| Timeout por tentativa | gateway (`timeout` e `stream_timeout` em `config.yaml`) | F1 e F4: 4 s (a chamada leva 1,1 s). F2: 4 s até o primeiro byte e entre bytes. F3: 15 s (um lote leva cerca de 9,5 s). |
| Retry | gateway (`router_settings.retry_policy`) | 1 nova tentativa para `500`, `503` e `429`. **0** para timeout: destino travado vai direto ao fallback. 0 para `400` e `401`. |
| Backoff | gateway (LiteLLM) | exponencial, 0,5 s × 2^n mais até 0,75 s de jitter, ou o `Retry-After` do `429` (2 s no provider-fake) |
| Fallback técnico | gateway (`fallbacks`) | `<capacidade>-backup`: o large do outro provider, em toda capacidade |
| Fallback com modelo fraco | gateway (`fallbacks`) | `<capacidade>-weak` (`gpt-fake-mini`) só em F1, F2 e F3 |
| Retry no SDK da aplicação | aplicação (`gateway.py`) | **desligado** (`max_retries=0`), para não multiplicar as tentativas do gateway |
| Prazo da feature | aplicação (constantes de cada feature) | F1 e F4: 13 s. F2: 13 s até o primeiro trecho, 10 s parado no meio. F3: 50 s por lote e 55 s por tarefa. |
| Tradução da falha | aplicação (`gateway.py` e `main.py`) | qualquer falha vira `ModelUnavailable`: `503` com motivo (F1, F2 antes do stream, F4), evento `error` (F2 no meio) ou `failed` com motivo (F3) |

**Número máximo de tentativas por destino:** 2 no primário, 2 no fallback técnico e 2 no modelo fraco
(quando houver). Timeout não repete. Cooldown desligado (`disable_cooldowns: true`): com um destino
por grupo, ele só faria o comportamento depender do histórico, e circuit breaker está fora do escopo.

### Modelo fraco, feature por feature

| Feature | Sem nenhum large | Por quê (evidência) |
|---|---|---|
| **F1 Classificar** | **responde com o mini** (`200`, mesmos campos) | O mini acertou 300/300 iguais ao large. Para o cliente na tela, a confirmação com a mesma classificação vale mais que um erro. |
| **F2 Sugerir resposta** | **responde com o mini** (`200`, stream) | O texto é menor (cerca de 1.070 contra 2.430 caracteres), mas tem a mesma abertura e os mesmos passos da categoria. Um humano lê e edita antes de enviar, então uma sugestão curta ajuda mais que nenhuma. |
| **F3 Relatório de temas** | **termina com o mini** (`done`) | Os temas do mini foram idênticos aos do large no lote de 150. É um painel interno, e o relatório chega com o mesmo conteúdo. |
| **F4 Extrair pedido** | **falha explicitamente** (`503` com motivo) | O mini erra o pedido em 15% dos tickets (45/300), trocando-o pela nota fiscal, e perde o produto em 18% (54/300). A F4 alimenta uma troca sem revisão humana: um campo errado vira troca errada, que custa frete, estoque e cliente. Um erro explícito para a automação é melhor que um dado errado. |

## Consequências

- Fica melhor:
  - a queda de um provider é invisível para as quatro features (até cerca de 3,5 s a mais por
    chamada, por causa das tentativas e do backoff);
  - a queda dos dois large é invisível para F1, F2 e F3, e explícita para a F4;
  - um provider travado custa 4 s, não 30 s nem 15 min.
- Fica pior:
  - durante uma falha, o custo e a latência sobem, porque cada requisição paga as tentativas antes
    do fallback;
  - na F2 com o mini, o texto é mais curto.
- **Conta de pior caso**, com todos os destinos falhando, incluindo a espera que o LiteLLM faz depois
  da última tentativa (ADR 0002):
  - **F1 com tudo em `error_500`:** 6,6 s até o `503`, medido.
  - **F1 com tudo travado:** 4 + 4 + 4 = 12 s no gateway, e o prazo de 13 s da aplicação garante o
    `503` antes dos 15 s.
  - **F3 com tudo em `error_500`:** `failed` em 7,1 s, medido.
- Passa a ser necessário:
  - refazer a comparação large contra mini se um modelo físico mudar, porque a decisão do modelo
    fraco vale para o mini que foi medido;
  - manter os retries só no gateway.

## Evidência

Medido pela borda, com `/admin/calls` mostrando a sequência de chamadas:

| Cenário | Resultado | Tempo | Sequência em `/admin/calls` |
|---|---|---|---|
| F1, openai em `error_500` | 200 | 3,1 s | `gpt-fake-large:500 → gpt-fake-large:500 → claude-fake-large:200` |
| F2, anthropic em `error_500` | 200 (stream) | 3,0 s até o 1º trecho | `claude-fake-large:500 → claude-fake-large:500 → gpt-fake-large:200` |
| F4, openai em `error_500` | 200 | 3,5 s | `gpt-fake-large:500 → gpt-fake-large:500 → claude-fake-large:200` |
| F1, openai em `timeout` | 200 | 5,2 s | `gpt-fake-large:504 → claude-fake-large:200` |
| F1, dois large em `error_500` | 200 | 5,1 s | `gpt-fake-large:500 ×2 → claude-fake-large:500 ×2 → gpt-fake-mini:200` |
| F4, dois large em `error_500` | **503** | 5,0 s | `gpt-fake-large:500 ×2 → claude-fake-large:500 ×2` (nenhuma chamada ao mini) |
| F1, dois providers em `error_500` | 503 | 6,6 s | `... → gpt-fake-mini:500 ×2` |

Os testes `tests/acceptance/test_resilience.py` (fallback técnico das quatro capacidades e a tabela
de modelo fraco) e `test_flows.py` (timeout e `midstream_error`) reproduzem estes cenários.
