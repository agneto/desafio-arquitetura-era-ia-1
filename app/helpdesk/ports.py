"""Portas: o que as features precisam do mundo de fora, sem saber quem entrega."""

from datetime import date
from typing import Protocol


class LanguageModel(Protocol):
    """Uma capacidade de linguagem pedida pelo nome lógico. Quem escolhe o modelo físico é o gateway."""

    def complete(self, capability: str, prompt: str) -> str: ...


class TicketSource(Protocol):
    """Os tickets abertos entre duas datas (inclusive), na ordem em que foram registrados."""

    def in_period(self, start: date, end: date) -> list[dict]: ...
