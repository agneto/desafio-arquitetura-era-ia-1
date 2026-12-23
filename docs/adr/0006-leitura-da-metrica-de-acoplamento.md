# 0006. Ler a métrica de acoplamento com a régua fixa e declarar `schemas` como estável por natureza

- Status: aceita
- Data: 2026-12-22
- Nível: software

## Contexto

O requisito 3 fixa uma régua, para que a medição de todos seja comparável:
- **componente:** cada módulo `.py` de `app/helpdesk/`, exceto `__init__.py`;
- **dependência:** um import que resolve para outro componente;
- **Ca:** quantos componentes importam este. **Ce:** quantos este importa;
- **I** = Ce / (Ce + Ca);
- **A** = classes com `typing.Protocol` ou `abc.ABC` entre as bases, sobre o total de classes;
- **D** = |A + I − 1|;
- **zona de dor:** A < 0,5, I < 0,5 e D ≥ 0,5.

`metrics/coupling.py` implementa a régua lendo o código com `ast`, sem importar nada dele. Ele grava
o CSV (`component,ca,ce,i,a,d`) e o gráfico A × I com a Main Sequence. Detalhes de leitura da régua:
- vale o import em qualquer ponto do módulo;
- as bases são as diretas da classe;
- I, A e D são calculados sem arredondar e gravados com `round(x, 2)`.

Conferi à mão três módulos da v1:
- `config`: Ca 6, Ce 0, logo I 0 e D 1,00;
- `llm`: Ca 4, Ce 1, logo I 0,20 e D 0,80;
- `main`: Ca 0, Ce 5, logo I 1,00 e D 0,00.

O script bate com a conta.

## As três medições

| Componente | v1-coupled (I, A, D) | v2-decoupled (I, A, D) | main (I, A, D) |
|---|---|---|---|
| config | 0,00, 0,00, **1,00** (zona de dor) | removido | removido |
| llm | 0,20, 0,00, **0,80** (zona de dor) | removido | removido |
| schemas | 0,00, 0,00, **1,00** (zona de dor) | 0,00, 0,00, 1,00 | 0,00, 0,00, 1,00 |
| tickets | 0,50, 0,00, 0,50 | 0,50, 0,00, 0,50 | 0,50, 0,00, 0,50 |
| classification, extraction, suggestion | 0,75, 0,00, 0,25 | 0,67, 0,00, 0,33 | 0,67, 0,00, 0,33 |
| report | 0,80, 0,00, 0,20 | 0,67, 0,00, 0,33 | 0,67, 0,00, 0,33 |
| main | 1,00, 0,00, 0,00 | 1,00, 0,00, 0,00 | 1,00, 0,00, 0,00 |
| ports (novo) | não existia | 0,00, **1,00**, 0,00 | 0,00, 0,67, 0,33 |
| gateway (novo) | não existia | 0,50, 0,00, 0,50 | 0,50, 0,00, 0,50 |
| jobs (novo) | não existia | não existia | 0,50, 0,00, 0,50 |

**O que saiu de onde, e por quê:**
- **`config` e `llm` saíram da zona de dor porque deixaram de existir**, não porque mudaram de lugar no gráfico.
  - O piloto mostrou que enxugar o `config` não resolvia: Ca de 6 para 7, D ainda em 1,00.
    A revisão 1 do plano trocou a estratégia.
  - Hoje cada feature declara a capacidade que pede, e o ponto de composição lê o ambiente.
  - O SDK de modelo ficou num adaptador só (`gateway`).
- **`ports` nasceu sobre a Main Sequence:** abstrato e estável (A 1,00, D 0,00 na v2).
  - Na main, A cai para 0,67 porque a porta ganhou `ModelUnavailable`, o erro que faz parte do
    contrato dela. D = 0,33, fora da zona.
- **As features mudaram pouco no gráfico, mas mudaram para onde apontam.**
  - Na v1 elas dependiam de dois concretos voláteis, `llm` e `config`.
  - Agora dependem só de `ports` (abstrato) e `schemas` (estável).
  - D por componente não mostra essa diferença. Por isso o critério de pronto ganhou uma regra
    explícita: Ce das features ⊆ {`ports`, `schemas`}.

## Opções consideradas para os componentes na zona de dor

1. Mudar o código até nenhum componente cair na zona, por exemplo com imports que só servem à fórmula.
2. Declarar como estável por natureza **só** o que é concreto e quase nunca muda, com justificativa.

## Decisão

Opção 2, com uma única exceção: **`schemas`**.

**Por que `schemas` é estável por natureza:**
- São tipos de valor do contrato HTTP: `TicketInput`, `Classification`, `ReplySuggestion`,
  `OrderData`, `PeriodInput`, `Topic`, `TopicsReport` e `TaskStatus`.
- Mudar um deles é mudar o contrato do helpdesk com os clientes, o que já exige versionar a API.
  Ele não muda por causa de modelo, provider ou infraestrutura.
- Concreto, sem dependências e muito usado (Ca 6) é exatamente o perfil que a fórmula coloca em
  (0, 0), sem que isso seja um problema.

**O que não é exceção:**
- O componente que chama o gateway (`gateway`) e os das features (`classification`, `suggestion`,
  `extraction`, `report`) estão todos fora da zona.
- Nenhum `config` foi declarado. Na v1 ele era o lugar da volatilidade, e foi eliminado, não perdoado.

**Os três componentes em I = 0,50 e D = 0,50 (`gateway`, `tickets`, `jobs`)** ficam na fronteira,
fora da zona porque I não é menor que 0,5. A dependência que os tira dali existe por motivo de
estrutura, não de fórmula:
- `gateway` e `tickets` são adaptadores e importam a porta que implementam:
  `class GatewayLanguageModel(LanguageModel)` e `class TicketFile(TicketSource)`. É a seta da
  inversão de dependência. Declarar a implementação faz o verificador de tipos conferir o adaptador
  contra a porta.
- `gateway` também importa `ModelUnavailable` para traduzir as falhas do SDK.
- `jobs` importa `TaskStatus` porque o estado que ele expõe é o contrato da URL de consulta.

## Consequências

- Fica melhor: o critério de pronto da refatoração é observável e reproduzível. Rodar o script da
  `main` sobre um checkout da `v1-coupled` reproduz `metrics/results/v1-coupled.csv`.
- Fica pior: a métrica mede a forma do grafo de imports, não a qualidade das abstrações. Por isso ela
  aponta onde olhar, e a decisão final continua dependendo de leitura crítica.
- Passa a ser necessário: medir de novo a cada mudança estrutural e revisar esta lista de exceções.
  Um componente novo na zona de dor precisa ser tirado de lá ou justificado aqui.

## Evidência

```bash
git worktree add ../v1 v1-coupled
python3 metrics/coupling.py ../v1/app/helpdesk v1-coupled && git diff --exit-code metrics/results/v1-coupled.csv
python3 metrics/coupling.py app/helpdesk main     # só schemas marcado como zona de dor
```

Gráficos: `metrics/results/v1-coupled.svg`, `v2-decoupled.svg` e `main.svg`.
