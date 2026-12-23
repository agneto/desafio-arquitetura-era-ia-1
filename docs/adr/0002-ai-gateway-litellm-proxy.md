# 0002. Colocar o LiteLLM Proxy como AI Gateway entre a aplicação e os providers

- Status: aceita
- Data: 2026-12-22
- Nível: solução

## Contexto

A ADR 0001 exige que toda chamada a modelo passe por um gateway, e o requisito 5 diz o que ele
precisa entregar:
- capacidades lógicas;
- credenciais fora da aplicação;
- troca de modelo por configuração;
- orçamento e limite de requisições;
- timeout, retry com backoff e fallback.

O gateway precisa rodar localmente no compose, porque o avaliador sobe tudo sem serviço externo
(gateways SaaS estão fora). Os dois providers falam formatos diferentes: Chat Completions e Messages.

## Opções consideradas

1. **LiteLLM no próprio processo** (SDK dentro da aplicação): resolve o formato, mas as chaves e a
   política continuam na aplicação. Não é gateway.
2. **LiteLLM Proxy self-hosted:**
   - expõe o formato OpenAI para qualquer provider;
   - tem chaves virtuais, orçamento e `rpm_limit` por chave, retry, fallback e timeout por destino;
   - é visto no curso, e a versão `v1.102.1` é a que o README do provider-fake testou.
3. **Outro gateway self-hosted** (Kong AI Gateway, Envoy AI Gateway, Portkey OSS): entregaria
   capacidades parecidas, com mais peças para configurar e sem a validação contra o provider-fake.
4. **Um gateway próprio:** é escrever e manter de novo o que o item 2 já entrega.

## Decisão

Opção 2: o serviço `gateway` no compose, com a imagem fixa `ghcr.io/berriai/litellm:v1.102.1` e a
configuração versionada em `gateway/`.

**Posição na cadeia:** `cliente → edge (nginx, 30 s) → app → gateway → provider-fake`.
- A borda continua sendo a única entrada do helpdesk.
- O gateway não fica exposto como porta do helpdesk. A porta 4000 aparece no host só para o roteiro
  de governança e para inspeção.
- A aplicação fala com ele no formato OpenAI (SDK `openai`, `base_url=http://gateway:4000/v1`) usando
  a chave virtual `helpdesk-app`.

**Arquivos em `gateway/`:**
- `config.yaml`: capacidades, destinos, timeouts, retries, fallbacks e preços;
- `keys.yaml`: chaves virtuais e limites;
- `start.sh` e `bootstrap_keys.py`: sobem o proxy e criam as chaves sem passo manual;
- `healthcheck.py`: o serviço só fica saudável depois das chaves criadas, e o `app` espera por isso
  (`depends_on: condition: service_healthy`).

## Consequências

- Fica melhor:
  - provider, modelo, credencial, custo, limites e resiliência saem da aplicação e vão para um lugar só;
  - a aplicação passa a falar um único formato.
- Fica pior:
  - um salto de rede a mais (cerca de 30 ms medidos: F1 em 1,12 s contra 1,08 s do provider);
  - o gateway precisa de banco para chaves e orçamento (ADR 0007).
- **Limitações reais encontradas no LiteLLM v1.102.1**, resolvidas ou documentadas:
  1. Depois da última tentativa num destino, o LiteLLM ainda dorme o tempo de backoff antes de ir
     ao fallback. `/admin/calls` mostra de 1 s a 1,75 s entre a segunda falha do primário e a
     primeira chamada do fallback. A conta de pior caso da ADR 0005 inclui esse tempo.
  2. Um erro no meio do stream, depois de texto já gerado, não aciona fallback. É o comportamento
     correto (não dá para misturar dois textos), e quem transforma o erro em evento `error` para o
     cliente é a aplicação (ADR 0004).
  3. O gateway não conhece o preço dos modelos simulados. Os preços estão declarados em
     `config.yaml`; sem isso, nenhum orçamento estouraria.
  4. A primeira requisição depois de uma subida do zero pagava cerca de 1 s de aquecimento da
     autenticação. O bootstrap aquece a chave da aplicação com `GET /v1/models`, sem chamar provider.
- Passa a ser necessário:
  - atualizar a imagem do gateway de forma deliberada (a tag está fixa);
  - manter os preços em `config.yaml` iguais aos do contrato com os providers.

## Evidência

- `docker compose ps` mostra `gateway` e `gateway-db` saudáveis.
- Uma chamada à F1 aparece em `/admin/calls` vinda do gateway.
- Uma chamada direta ao gateway devolve os cabeçalhos `x-litellm-model-group`,
  `x-litellm-attempted-retries` e `x-litellm-attempted-fallbacks`.
- `grep -rn "provider-fake" app/` não retorna nada: a aplicação não sabe que o provider existe.
