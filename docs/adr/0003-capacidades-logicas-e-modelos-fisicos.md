# 0003. Pedir capacidades lógicas ao gateway e mapear cada uma para modelos físicos só na configuração

- Status: aceita
- Data: 2026-12-22
- Nível: solução

## Contexto

Na v1, o nome do modelo físico estava no código (`config.py:10-13`). Cada feature chamava
`call_openai` ou `call_anthropic`, ou seja, conhecia o provider e o formato dele. A dor 4 do
diagnóstico mediu o custo: trocar o modelo da F1 foi um commit, um rebuild de 27 s e a recriação do
container. É acoplamento a detalhes concretos e voláteis, no sentido do módulo de acoplamento.

## Opções consideradas

1. Nomes físicos numa variável de ambiente da aplicação: tira do código, mas cada troca ainda reinicia
   a aplicação, e ela continua sabendo qual provider usa.
2. Um nome lógico por modelo (`modelo-grande`, `modelo-pequeno`): a aplicação continuaria decidindo
   qual tamanho usar em cada feature.
3. **Um nome lógico por capacidade de negócio.** A aplicação pede "classificar um ticket", e a
   infraestrutura decide qual modelo físico entrega isso.

## Decisão

Opção 3. A aplicação conhece quatro capacidades, e cada feature declara a sua numa constante
`CAPABILITY` no próprio módulo.

| Capacidade | Feature | Primário | Fallback técnico | Modelo fraco |
|---|---|---|---|---|
| `ticket-classification` | F1 | `gpt-fake-large` (openai) | `claude-fake-large` (anthropic) | `gpt-fake-mini` |
| `reply-suggestion` | F2 | `claude-fake-large` (anthropic) | `gpt-fake-large` (openai) | `gpt-fake-mini` |
| `topics-report` | F3 | `claude-fake-large` (anthropic) | `gpt-fake-large` (openai) | `gpt-fake-mini` |
| `order-extraction` | F4 | `gpt-fake-large` (openai) | `claude-fake-large` (anthropic) | não tem (ADR 0005) |

**O primário de cada capacidade é o mesmo provider que a v1 usava.**
- Os dois large são equivalentes e dão a mesma saída.
- Mantê-los preserva o comportamento que a suíte de caracterização fixou.

**Os nomes `<capacidade>-backup` e `<capacidade>-weak` são internos do gateway.**
- Eles só aparecem na lista de fallbacks.
- A chave da aplicação só pode pedir os quatro nomes primários (`models` em `gateway/keys.yaml`).
  Pedir `ticket-classification-weak` direto devolve `403`, e o teste
  `test_a_chave_da_aplicacao_nao_pede_destinos_internos` confere isso.

**O modelo fraco é o `gpt-fake-mini` em todas as capacidades que o aceitam.**
- É o mais barato da tabela: US$ 0,15 e 0,60 por 1M tokens de entrada e de saída.
- Ele só entra quando os dois large falharam. Nesse cenário, qualquer mini que esteja no ar serve.

**Trocar o modelo de uma capacidade:**
1. Mudar o `model` do destino em `gateway/config.yaml`.
2. Rodar `docker compose restart gateway` (cerca de 10 s até ficar saudável).

A aplicação não é reconstruída nem reiniciada. O procedimento exato está no README ("Troca de modelo").

## Consequências

- Fica melhor:
  - trocar modelo ou provider é configuração;
  - a mesma feature passa a ter três destinos sem nenhuma linha nova de aplicação;
  - o custo e o comportamento de cada capacidade ficam legíveis num arquivo só.
- Fica pior: a aplicação não sabe qual modelo respondeu.
  - Quando isso importa, os cabeçalhos `x-litellm-model-group` e `x-litellm-attempted-fallbacks`
    do gateway e o `/admin/calls` contam.
  - Observabilidade além de logs está fora do escopo.
- Passa a ser necessário: tratar `gateway/config.yaml` como código. Ele é versionado e revisado, e
  uma troca errada de modelo afeta produção.

## Evidência

- `grep -rE "gpt-fake|claude-fake" app/` não retorna nada.
- Troca feita durante a validação:
  - `ticket-classification` passou de `gpt-fake-large` para `gpt-fake-mini` em `gateway/config.yaml`,
    seguido de `docker compose restart gateway`;
  - a próxima F1 apareceu em `/admin/calls` como `openai gpt-fake-mini classify 200`;
  - o `StartedAt` do container `app` continuou o mesmo (2026-12-23T00:40:37Z);
  - a troca foi desfeita do mesmo jeito.
