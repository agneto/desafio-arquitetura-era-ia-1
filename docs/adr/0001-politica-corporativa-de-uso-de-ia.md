# 0001. Centralizar o acesso a modelos, aceitar só providers homologados e limitar o gasto mensal

- Status: aceita
- Data: 2026-12-22
- Nível: corporativa

## Contexto

O diagnóstico da v1 (README, "Diagnóstico da v1") mostrou quatro problemas que nenhuma equipe resolve
sozinha dentro da própria aplicação:
- **Credenciais espalhadas:** cada aplicação guardava as chaves dos providers em `config.py` e no ambiente.
- **Um provider por feature, escolhido "porque funcionou melhor no teste":** quando a Anthropic caiu,
  F2 e F3 pararam inteiras.
- **Custo sem dono:** um único relatório abandonado pela borda consumiu US$ 0,85 sem que ninguém
  recebesse nada. Nada impedia isso de se repetir sem limite.
- **Troca de modelo como projeto:** cada troca exigia deploy.

São decisões sobre **qual problema a empresa aceita ter**: quem pode falar com qual provider, com que
credencial e até quanto pode gastar. Por isso ficam no nível corporativo, valem para qualquer sistema
que use IA (não só o helpdesk) e mudam raramente.

## Opções consideradas

1. Cada time decide o próprio provider, a credencial e o orçamento (a situação da v1).
2. Política corporativa: toda chamada a modelo passa pelo AI Gateway da empresa, só providers
   homologados e um teto mensal por sistema.
3. Um único provider homologado para a empresa inteira.

## Decisão

Opção 2, com três regras.

1. **Acesso só pelo AI Gateway.**
   - Nenhuma aplicação guarda credencial de provider.
   - Cada aplicação recebe uma chave virtual do gateway, com dono, modelos permitidos e limites.
2. **Providers homologados: OpenAI e Anthropic.**
   - Toda capacidade tem destino nos dois, para que a queda de um não pare o negócio.
   - A opção 3 foi descartada exatamente por isso: um provider único transforma a instabilidade dele
     na nossa.
3. **Teto de gasto do helpdesk: US$ 100 a cada 30 dias**, aplicado na chave do helpdesk.
   A conta, pelos preços da tabela do provider e com 5.000 tickets por mês:

   | Item | Conta | Custo no mês |
   |---|---|---|
   | F2 (uma sugestão por ticket) | ~606 tokens de saída × US$ 15/1M ≈ US$ 0,009 por ticket | ≈ US$ 46 |
   | F3 | US$ 0,85 por relatório do mês; folga para 10 relatórios | ≈ US$ 8,50 |
   | F1 e F4 | ≈ US$ 0,0002 por chamada cada | ≈ US$ 2 |
   | **Total esperado** | | **≈ US$ 57** |

   O teto fica em cerca de 1,75 vez o esperado: absorve picos, mas para um desvio como relatórios
   repetidos em laço.

## Consequências

- Fica melhor:
  - credenciais num lugar só;
  - a queda de um provider deixa de ser queda do helpdesk;
  - o gasto tem limite e dono.
- Fica pior: o gateway vira dependência crítica de todos os sistemas. Precisa de healthcheck e de
  configuração versionada (ADR 0002).
- Passa a ser necessário:
  - revisar o teto quando o volume de tickets mudar;
  - homologar um provider novo antes de usá-lo.

## Evidência

- `grep -rE "FAKE_OPENAI_KEY|FAKE_ANTHROPIC_KEY|sk-fake-openai|sk-ant-fake" app/` não retorna nada.
- `docker compose exec app env` não tem as chaves dos providers.
- O teto está em `gateway/keys.yaml` (`helpdesk-app`: `max_budget: 100`, `budget_duration: 30d`).
- Os dois providers aparecem como destino de toda capacidade em `gateway/config.yaml`.
