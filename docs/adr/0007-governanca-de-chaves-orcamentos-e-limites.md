# 0007. Governar o acesso por chaves virtuais com orçamento e limite de requisições, no banco do gateway

- Status: aceita
- Data: 2026-12-22
- Nível: solução

## Contexto

A ADR 0001 pede que cada sistema tenha uma credencial própria do gateway, com dono e teto de gasto.
O requisito 5 pede pelo menos uma chave com orçamento e uma com limite de requisições, e as duas
recusas precisam acontecer **antes de chegar ao provider**.

O LiteLLM Proxy implementa chaves virtuais, orçamento por chave (`max_budget`, `budget_duration`) e
limite de requisições (`rpm_limit`), mas guarda tudo isso num banco Postgres. Sem banco, só existe a
master key. Ele também não conhece o preço dos modelos simulados: sem os preços declarados, o custo
calculado é zero e nenhum orçamento estoura.

## Opções consideradas

1. Usar só a master key do gateway na aplicação: não tem orçamento nem limite, e a aplicação
   ganharia poder de administrador.
2. Implementar orçamento e limite na própria aplicação: duplica o que o gateway já faz, e cada
   aplicação teria de refazer.
3. **Chaves virtuais do LiteLLM, com um Postgres dedicado ao gateway (`gateway-db`).** As chaves são
   declaradas num arquivo versionado e criadas no bootstrap do serviço gateway.

## Decisão

Opção 3.

**Serviço `gateway-db` (`postgres:16-alpine`).** Ele existe por causa do requisito 5 (governança):
é onde o LiteLLM guarda as chaves virtuais, o gasto acumulado e os limites.
- Não guarda dados do helpdesk.
- Não tem porta publicada.
- Só o `gateway` fala com ele.

**Chaves (`gateway/keys.yaml`):**

| Chave (alias) | Dono | Pode usar | Orçamento | Limite |
|---|---|---|---|---|
| `helpdesk-app` | serviço `app` | as 4 capacidades (nunca os destinos internos) | US$ 100 / 30 dias (teto da ADR 0001) | 600 req/min |
| `demo-orcamento` | roteiro de governança | `ticket-classification` | US$ 0,0001 | não tem |
| `demo-limite` | roteiro de governança | `ticket-classification` | não tem | 2 req/min |

- As chaves do roteiro têm limites pequenos de propósito: provam as duas recusas em segundos, sem
  gastar o orçamento da aplicação.
- A da aplicação usa os mesmos mecanismos, com valores de produção.
- Os 600 req/min cobrem o pico conhecido, os 34 lotes da F3 em 20 s, com folga.

**Sem passo manual.**
- `gateway/start.sh` sobe o proxy, e `bootstrap_keys.py` cria cada chave ou, se o alias já existir,
  atualiza os limites.
- Depois disso, o script grava o marcador que o healthcheck exige.
- Os valores das chaves vêm do `.env` (`HELPDESK_GATEWAY_KEY`, `DEMO_BUDGET_KEY`, `DEMO_RPM_KEY`).
- A master key (`LITELLM_MASTER_KEY`) fica só no gateway e no roteiro.

**Custo:** o preço de cada destino está em `gateway/config.yaml` (`input_cost_per_token`,
`output_cost_per_token`), copiado da tabela do README do provider-fake.

**O que a aplicação faz com uma recusa:** devolve `503` com o motivo ("orçamento da chave esgotado"
ou "limite de requisições da chave atingido"). Não repete: `max_retries=0`.

## Consequências

- Fica melhor:
  - limite e orçamento valem antes do provider;
  - custo por chave fica registrado;
  - a política é um arquivo versionado.
- Fica pior: mais um serviço para operar. O banco do gateway vira parte do caminho crítico, porque
  o gateway sem banco não autentica as chaves virtuais.
- O banco não tem volume nomeado.
  - `docker compose down` descarta o gasto acumulado. Para o desafio, isso é aceitável e deixa o
    roteiro reproduzível.
  - Em produção, o volume seria persistente e com backup.
- Passa a ser necessário: manter os preços atualizados (sem eles, o orçamento não vale) e revisar o
  teto da `helpdesk-app` junto com a ADR 0001.

## Evidência

Roteiro de governança do README, executado em 2026-12-22. Ele zera o gasto da chave de orçamento
com a master key e envia classificações:

| Chave | Requisições | Respostas | Chamadas novas em `/admin/calls` |
|---|---|---|---|
| `demo-orcamento` | 2 | `200`; `429` com `"type": "budget_exceeded"` ("Budget has been exceeded! ... Max budget: 0.0001") | 1 |
| `demo-limite` | 3 | `200`, `200`; `429` com `"type": "throttling_error"` ("Rate limit exceeded ... Current limit: 2") | 2 |

`tests/acceptance/test_governance.py` executa o mesmo roteiro.
