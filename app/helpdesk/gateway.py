"""Adaptador do AI Gateway: o único componente de app/ que fala com modelos de linguagem.

Fala o formato OpenAI (Chat Completions) com o LiteLLM Proxy, pedindo capacidades pelo nome lógico
e se identificando com a chave virtual da aplicação. Provider, modelo físico e credencial dos
providers não existem deste lado.
"""

from openai import OpenAI

from .ports import LanguageModel


class GatewayLanguageModel(LanguageModel):
    def __init__(self, base_url: str, api_key: str, max_output_tokens: int):
        # Retry fica num lugar só, o gateway: aqui o SDK não repete nada (max_retries=0).
        self._client = OpenAI(base_url=base_url, api_key=api_key, max_retries=0)
        self._max_output_tokens = max_output_tokens

    def complete(self, capability: str, prompt: str) -> str:
        response = self._client.chat.completions.create(
            model=capability,
            max_tokens=self._max_output_tokens,
            messages=[{"role": "user", "content": prompt}],
        )
        return response.choices[0].message.content
