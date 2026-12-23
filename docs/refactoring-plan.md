# Plano de refatoração: do acoplamento direto aos providers para capacidades atrás do gateway

> Documento vivo. A seção 1 é o plano **como foi escrito antes do piloto**. As seções seguintes
> registram o piloto, as medições e as revisões que ele provocou, na ordem em que aconteceram.

## 1. Plano original (antes do piloto)

### 1.1 Ponto de partida medido

Medição da tag `v1-coupled` com `metrics/coupling.py` (`metrics/results/v1-coupled.csv`):

| Componente | Ca | Ce | I | A | D | Situação |
|---|---|---|---|---|---|---|
| config | 6 | 0 | 0,00 | 0,00 | 1,00 | **zona de dor** |
| schemas | 5 | 0 | 0,00 | 0,00 | 1,00 | **zona de dor** |
| llm | 4 | 1 | 0,20 | 0,00 | 0,80 | **zona de dor** |
| tickets | 1 | 1 | 0,50 | 0,00 | 0,50 | na fronteira |
| classification, extraction, suggestion | 1 | 3 | 0,75 | 0,00 | 0,25 | fora da zona, mas dependem de `llm` e `config` |
| report | 1 | 4 | 0,80 | 0,00 | 0,20 | idem |
| main | 0 | 5 | 1,00 | 0,00 | 0,00 | ponto de composição |

O gráfico confirma o diagnóstico do README:
- `llm` e `config` são concretos, muito usados e cheios de detalhes voláteis: SDK, provider, nome de
  modelo e credencial;
- toda feature depende diretamente deles. Por isso trocar um modelo vira deploy (dor 4) e um provider
  fora derruba as features dele (dor 3).

### 1.2 Componentes-alvo e estratégia

| Alvo | Estratégia | O que muda |
|---|---|---|
| `llm` | **Inverter a dependência** | Nasce `ports.py` com o `Protocol` `LanguageModel` (abstrato). O código de SDK sai de `llm` e vai para um adaptador `gateway.py`, o único componente que fala com o AI Gateway. As features passam a depender da porta, e o `main` monta o adaptador. `llm` deixa de existir. |
| `config` | **Reduzir Ca** | `config` perde as chaves dos providers, as base URLs e os nomes de modelos físicos. Fica só com o endereço e a chave do gateway e os nomes lógicos das capacidades. |
| features (`classification`, `suggestion`, `extraction`, `report`) | **Compor em vez de herdar** | Cada feature vira um objeto que recebe a porta no construtor (injeção feita pelo `main`). Nenhuma feature importa o adaptador. |
| `tickets` | **Inverter a dependência** | O `report` passa a receber a fonte de tickets pronta, e o caminho do arquivo deixa de vir de `config`. |
| `schemas` | **Nenhuma** | Tipos de valor do contrato HTTP. Candidato a "estável por natureza" no ADR da métrica. |

### 1.3 Critério de pronto (tag `v2-decoupled`)

1. **Métrica:**
   - nenhum componente na zona de dor (A < 0,5, I < 0,5 e D ≥ 0,5), exceto os declarados estáveis por
     natureza no ADR da métrica;
   - o adaptador do gateway e as features nunca entram nessa lista;
   - o adaptador do gateway tem Ca = 1: só o `main` o importa;
   - as features têm Ce restrito a `ports` e `schemas`.
2. **Testes:** a suíte de caracterização passa sem alteração (`git diff v1-coupled -- tests/characterization/` vazio).
3. **Gateway:**
   - a aplicação chama só nomes lógicos, com uma chave do gateway;
   - `grep -rE "gpt-fake|claude-fake" app/` e `grep -rE "FAKE_OPENAI_KEY|FAKE_ANTHROPIC_KEY|sk-fake-openai|sk-ant-fake" app/` não retornam nada.
4. **Comportamento externo:** mesmas rotas, mesmos modos de resposta (todos síncronos) e um modelo large
   por trás de cada capacidade.

### 1.4 Piloto

Componente do piloto: **`classification`** (F1). É a feature mais simples (uma chamada, saída curta) e
exercita o caminho inteiro (porta, adaptador, gateway e composição no `main`). As outras features ficam
como estão durante o piloto. Medir antes e depois e só então escalar.

## 2. Piloto: `classification`

O que foi feito, exatamente como o plano original mandava:
- `ports.py` com o `Protocol` `LanguageModel`;
- `gateway.py` com `GatewayLanguageModel`, que fala o formato OpenAI com o LiteLLM e usa a chave
  virtual `helpdesk-app`;
- `classification.py` virou a classe `Classifier`, que recebe a porta no construtor;
- `main.py` monta as peças;
- `config.py` ganhou o endereço e a chave do gateway e o nome lógico `CLASSIFICATION_CAPABILITY`;
- o serviço `gateway` (e o `gateway-db`) entrou no compose.

As outras três features continuaram chamando os providers direto, pelo `llm`.

### 2.1 Medição antes e depois do piloto

`python3 metrics/coupling.py app/helpdesk pilot-classification` (`metrics/results/pilot-classification.csv`):

| Componente | Antes (v1-coupled): Ca, Ce, I, A, D | Depois do piloto: Ca, Ce, I, A, D | Leitura |
|---|---|---|---|
| classification | 1, 3, 0,75, 0,00, 0,25 | 1, 3, 0,75, 0,00, 0,25 | **Números iguais, dependência diferente:** trocou `llm` (concreto, D = 0,80) por `ports` (abstrato, D = 0,00). |
| config | 6, 0, 0,00, 0,00, 1,00 | **7**, 0, 0,00, 0,00, 1,00 | **Piorou:** o `main` passou a importar `config` para montar o adaptador, e `classification` continua importando para ler o nome da capacidade. |
| llm | 4, 1, 0,20, 0,00, 0,80 | 3, 1, 0,25, 0,00, 0,75 | Perdeu um dependente; continua na zona de dor até as outras features migrarem. |
| gateway (novo) | não existia | 1, 1, 0,50, 0,00, 0,50 | Só o `main` o importa, e ele depende da porta que implementa. |
| ports (novo) | não existia | 2, 0, 0,00, 1,00, 0,00 | Sobre a Main Sequence: estável e abstrato. |

Suíte de caracterização: **8/8 passando** contra o piloto, sem nenhuma alteração na suíte (82,7 s).
`/admin/calls` mostra a F1 chegando ao `gpt-fake-large` pelo gateway.

## 3. Revisão 1 (depois do piloto)

O piloto refutou duas premissas do plano original.

**1. "Reduzir Ca" não tira o `config` da zona de dor.**
- O piloto aumentou o Ca do `config` (de 6 para 7), e o D ficou em 1,00.
- Pela fórmula, um módulo concreto que não importa ninguém (Ce = 0) tem I = 0 qualquer que seja o Ca.
  Ele só sai da zona deixando de ser um módulo concreto do qual todos dependem.
- Além disso, o `config` era justamente onde moravam os detalhes voláteis da v1. Declará-lo "estável
  por natureza" seria esconder a dor, não resolvê-la.

**Estratégia nova para o `config`: eliminar o módulo compartilhado.**
- Cada feature declara o nome lógico da capacidade que pede, numa constante `CAPABILITY` no próprio
  módulo. O nome é parte do contrato da feature com a infraestrutura, e o modelo físico continua no gateway.
- Quem lê o ambiente é o ponto de composição (`main.py`), uma vez só. Ele passa os valores pelos
  construtores: `GatewayLanguageModel(url, chave, ...)`, `TicketFile(caminho)` e
  `TopicsReporter(..., batch_size=150)`.

**2. D por componente não mostra para onde a dependência aponta.**
- O `classification` saiu de depender de um módulo concreto e volátil para depender de uma abstração,
  e os números dele não mudaram.
- O critério de pronto ganha uma regra que a métrica sozinha não captura: o Ce de cada feature aponta
  só para `ports` (A ≥ 0,5) e `schemas` (declarado estável).

**Consequência para o `tickets`:**
- Seguindo a mesma lógica do adaptador do gateway, nasce a porta `TicketSource` em `ports.py`.
- `tickets.py` vira o adaptador `TicketFile`, que declara implementar a porta, e o `report` passa a
  depender só da porta.
- Sem `config`, o `tickets` deixaria de importar qualquer componente e cairia na zona de dor como
  módulo concreto sem dependências. A dependência que fica é a do adaptador para a porta que ele implementa.

### 3.1 Critério de pronto revisado

Os itens 2, 3 e 4 da seção 1.3 continuam valendo. O item 1 (métrica) passa a ser:
- só `schemas` na zona de dor, declarado no ADR da métrica;
- nenhum módulo `config` compartilhado;
- `gateway` com Ca = 1, importado só pelo `main`;
- cada feature com Ce ⊆ {`ports`, `schemas`};
- `llm` removido.

## 4. Handoff para o agente e escala da refatoração

**Agente:** Claude Code (modelo Claude Opus 5.5), conduzido nesta mesma sessão, depois do piloto e da revisão 1.

**O que foi entregue ao agente (o pacote do handoff):**
1. Este plano, com a revisão 1 e o critério de pronto revisado (seção 3.1).
2. A suíte de caracterização como contrato imutável: é proibido editar `tests/characterization/`.
   Mesmos status e mesmos corpos, inclusive os erros 422 e 502.
3. O script de métrica e a regra de aceite abaixo.
4. As restrições do enunciado:
   - não tocar em `provider-fake/`, `edge/` e `data/`;
   - manter rotas e modos de resposta (todos síncronos, com `def`);
   - manter um modelo large por trás de cada capacidade;
   - não reescrever do zero, só mover responsabilidades.
5. A ordem dos passos:
   - (A) `extraction` e `suggestion` como classes que recebem a porta;
   - (B) `report` e `tickets` com a porta `TicketSource`, leitura do ambiente no `main` e remoção de
     `config` e `llm`.

**Regra de aceite de cada passo:** quem decide é o resultado, não a explicação do agente.
- `python3 metrics/coupling.py app/helpdesk <passo>` confere o critério da seção 3.1: zona de dor,
  Ca do `gateway` e Ce das features.
- `docker compose up -d --build --wait` seguido de `python3 -m unittest discover -s tests/characterization`.
- Os dois `grep` do critério 3 (modelos físicos e chaves dos providers em `app/`).
- Um passo só é aceito com tudo verde. Se algo falha, a proposta é rejeitada e refeita, sem mexer
  na régua nem na suíte.

**Registro do que o agente produziu e do que foi aceito:**

| Passo | Proposta do agente | Métrica | Suíte | Decisão |
|---|---|---|---|---|
| Piloto | Porta, adaptador e `Classifier`, com o nome da capacidade em `config` | `config` piorou: Ca de 6 para 7, D = 1,00 | 8/8 | **Rejeitada a parte do `config`** (revisão 1). Porta e adaptador aceitos. |
| A | `OrderExtractor` e `ReplySuggester` recebendo a porta; `CAPABILITY` em cada módulo | `config` com Ca de 7 para 4; `llm` com Ca 1 (D = 0,50); features com Ce = {`ports`, `schemas`} | não rodada no passo A, só no fim do passo B, cobrindo os dois | Aceito para continuar (passo intermediário, sem commit próprio) |
| B | `TopicsReporter(model, tickets, batch_size)`, `TicketFile(TicketSource)`, ambiente lido no `main`, `config.py` e `llm.py` removidos, `env_file` tirado do serviço `app`, SDK `anthropic` tirado do `requirements.txt` | só `schemas` na zona de dor; `gateway` com Ca 1, só o `main`; `ports` com A 1,00 e D 0,00 | **8/8** (82,6 s) | **Aceito** |

O agente foi bom no trabalho mecânico: mover código, manter os corpos de erro idênticos, montar a
composição. A decisão estrutural que importava, eliminar o `config` em vez de enxugá-lo, não veio
do agente. Veio da medição do piloto, e o plano original, também escrito com o agente, errava nela.
É o motivo de a métrica e a suíte serem os juízes, e não a explicação do agente.

## 5. Resultado na tag `v2-decoupled`

`metrics/results/v2-decoupled.csv` e `v2-decoupled.svg`:

| Componente | Ca | Ce | I | A | D | Leitura |
|---|---|---|---|---|---|---|
| classification, extraction, suggestion, report | 1 | 2 | 0,67 | 0,00 | 0,33 | Features: dependem só de `ports` e `schemas` |
| gateway | 1 | 1 | 0,50 | 0,00 | 0,50 | Adaptador: só o `main` o importa; depende da porta que implementa |
| tickets | 1 | 1 | 0,50 | 0,00 | 0,50 | Adaptador do arquivo: mesma forma do `gateway` |
| ports | 6 | 0 | 0,00 | 1,00 | 0,00 | Abstrato e estável: sobre a Main Sequence |
| main | 0 | 7 | 1,00 | 0,00 | 0,00 | Ponto de composição |
| schemas | 5 | 0 | 0,00 | 0,00 | 1,00 | Zona de dor pela fórmula; declarado estável por natureza (ADR 0006) |

Critério de pronto revisado: **cumprido**.
- `grep -rE "gpt-fake|claude-fake" app/` e o `grep` das chaves não retornam nada.
- `docker compose exec app env` não tem as chaves dos providers.
- A suíte passa sem alteração (`git diff v1-coupled -- tests/characterization/` vazio).
