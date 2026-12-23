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
