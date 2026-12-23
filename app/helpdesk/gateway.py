"""Adaptador do AI Gateway: o único componente de app/ que fala com modelos de linguagem.

Fala o formato OpenAI (Chat Completions) com o LiteLLM Proxy, pedindo capacidades pelo nome lógico
e se identificando com a chave virtual da aplicação. Provider, modelo físico e credencial dos
providers não existem deste lado. Retry, backoff e fallback também não: ficam no gateway (ADR 0005).
Aqui ficam só os prazos da aplicação e a tradução de qualquer falha para ModelUnavailable.
"""

import asyncio
from collections.abc import AsyncIterator

from openai import APIStatusError, AsyncOpenAI, OpenAIError, Timeout

from .ports import LanguageModel, ModelUnavailable


class GatewayLanguageModel(LanguageModel):
    def __init__(self, base_url: str, api_key: str, max_output_tokens: int):
        # max_retries=0: retries configurados em mais de um lugar se multiplicam. Quem repete é o gateway.
        self._client = AsyncOpenAI(base_url=base_url, api_key=api_key, max_retries=0)
        self._max_output_tokens = max_output_tokens

    def _request(self, capability: str, prompt: str) -> dict:
        return {"model": capability, "max_tokens": self._max_output_tokens,
                "messages": [{"role": "user", "content": prompt}]}

    async def complete(self, capability: str, prompt: str, deadline_s: float) -> str:
        try:
            response = await asyncio.wait_for(
                self._client.chat.completions.create(**self._request(capability, prompt), timeout=deadline_s),
                timeout=deadline_s)
        except (asyncio.TimeoutError, OpenAIError) as error:
            raise ModelUnavailable(_reason(capability, error, deadline_s)) from error
        return response.choices[0].message.content

    async def stream(self, capability: str, prompt: str, first_chunk_deadline_s: float,
                     idle_timeout_s: float) -> AsyncIterator[str]:
        # read = intervalo máximo entre dois pedaços do stream: pega a geração que travou no meio.
        timeout = Timeout(idle_timeout_s, connect=5.0)
        try:
            chunks = await asyncio.wait_for(
                self._client.chat.completions.create(**self._request(capability, prompt), stream=True,
                                                     timeout=timeout),
                timeout=first_chunk_deadline_s)
        except (asyncio.TimeoutError, OpenAIError) as error:
            raise ModelUnavailable(_reason(capability, error, first_chunk_deadline_s)) from error
        try:
            async for chunk in chunks:
                text = chunk.choices[0].delta.content if chunk.choices else None
                if text:
                    yield text
        except Exception as error:  # erro do gateway no meio do stream ou leitura parada além do limite
            raise ModelUnavailable(f"a geração de {capability} foi interrompida: {_short(error)}") from error
        finally:
            await chunks.close()


def _reason(capability: str, error: BaseException, deadline_s: float) -> str:
    if isinstance(error, asyncio.TimeoutError):
        return f"{capability} não respondeu em {deadline_s:g} s"
    if isinstance(error, APIStatusError):
        body = error.body if isinstance(error.body, dict) else {}
        kind = body.get("type") or (body.get("error") or {}).get("type") if isinstance(body, dict) else None
        if kind == "budget_exceeded":
            return f"o gateway recusou {capability}: orçamento da chave esgotado"
        if error.status_code == 429:
            return f"o gateway recusou {capability}: limite de requisições da chave atingido"
        return f"{capability} indisponível no gateway (HTTP {error.status_code}): primário e fallbacks falharam"
    return f"falha ao falar com o gateway para {capability}: {_short(error)}"


def _short(error: BaseException) -> str:
    return (str(error) or type(error).__name__).splitlines()[0][:200]
