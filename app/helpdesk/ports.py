"""Portas: o que as features precisam do mundo de fora, sem saber quem entrega."""

from collections.abc import AsyncIterator
from datetime import date
from typing import Protocol


class ModelUnavailable(Exception):
    """A capacidade não entregou: destinos e fallbacks esgotados, recusa do gateway ou prazo estourado.

    Faz parte do contrato da porta: é o único erro que as features precisam conhecer.
    """


class LanguageModel(Protocol):
    """Uma capacidade de linguagem pedida pelo nome lógico. Quem escolhe o modelo físico é o gateway."""

    async def complete(self, capability: str, prompt: str, deadline_s: float) -> str:
        """Resposta inteira, ou ModelUnavailable em até deadline_s segundos."""
        ...

    def stream(self, capability: str, prompt: str, first_chunk_deadline_s: float,
               idle_timeout_s: float) -> AsyncIterator[str]:
        """Trechos do texto conforme são gerados. ModelUnavailable antes do primeiro trecho (nada foi
        gerado) ou no meio (a geração foi interrompida)."""
        ...


class TicketSource(Protocol):
    """Os tickets abertos entre duas datas (inclusive), na ordem em que foram registrados."""

    def in_period(self, start: date, end: date) -> list[dict]: ...
