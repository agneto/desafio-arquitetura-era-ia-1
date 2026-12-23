# 0008. Isolar o acesso a modelos num único adaptador, com as features dependendo de portas

- Status: aceita
- Data: 2026-12-22
- Nível: software

## Contexto

Na v1 cada feature importava `llm` (o SDK de um provider) e `config` (nome do modelo e credencial).
Trocar de provider mexia em todas elas. O critério de aceite pede três coisas:
- o código que chama o gateway fica num único componente, identificado no README;
- nenhuma feature o importa;
- só o ponto de composição pode depender dele.

## Opções consideradas

1. Manter `llm` como módulo de funções, agora apontando para o gateway: as features continuariam
   dependendo de um concreto.
2. **Portas e adaptadores.** Uma porta abstrata (`Protocol`) no meio, o adaptador do gateway
   implementando a porta e as features recebendo a porta pelo construtor.
3. Herança: features como subclasses de uma base que já sabe chamar o modelo. Isso acopla cada
   feature à base e ao SDK.

## Decisão

Opção 2. É "compor em vez de herdar": a feature recebe um colaborador, não herda um comportamento.

- **`ports.py`** define o que as features precisam, sem dizer quem entrega:
  - `LanguageModel`, com `complete` (resposta inteira com prazo) e `stream` (trechos, com prazo do
    primeiro e limite de parada);
  - `TicketSource`;
  - `ModelUnavailable`, o único erro que as features conhecem.
- **`gateway.py` (`GatewayLanguageModel`) é o único componente de `app/` que fala com modelos.**
  - Usa o SDK `openai` apontado para o LiteLLM, com `max_retries=0`.
  - Aplica os prazos.
  - Traduz qualquer falha (HTTP, timeout, erro no meio do stream) para `ModelUnavailable`.
- **`tickets.py` (`TicketFile`)** é o adaptador do arquivo de tickets.
- **As features** (`classification`, `suggestion`, `extraction`, `report`) são classes que recebem
  as portas no construtor. Cada uma declara o nome lógico da capacidade (`CAPABILITY`) e o próprio
  orçamento de latência (`DEADLINE_S` e afins).
- **`main.py` é o ponto de composição.**
  - Lê o ambiente uma vez (`GATEWAY_URL`, `GATEWAY_API_KEY`, `TICKETS_FILE`).
  - Monta os adaptadores e as features.
  - Expõe as rotas HTTP e traduz `ModelUnavailable` para `503`.
- **`jobs.py`** guarda o estado das tarefas da F3 (ADR 0004).

## Consequências

- Fica melhor:
  - trocar o gateway ou o protocolo dele mexe num arquivo só;
  - as features podem ser testadas com uma porta falsa;
  - a métrica mostra a inversão: `ports` sobre a Main Sequence e o `gateway` com Ca = 1.
- Fica pior: uma indireção a mais para quem lê o código pela primeira vez.
- Passa a ser necessário: manter a regra de importação. Feature importa `ports` e `schemas`, nunca
  `gateway`. A métrica (ADR 0006) e o `grep` abaixo vigiam isso.

## Evidência

```bash
grep -rln "openai" app/helpdesk          # só app/helpdesk/gateway.py
grep -rn "from .gateway\|import gateway" app/helpdesk   # só app/helpdesk/main.py
python3 metrics/coupling.py app/helpdesk main            # gateway: ca=1
```
