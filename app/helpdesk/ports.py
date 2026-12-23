"""Portas: o que as features precisam do mundo de fora, sem saber quem entrega."""

from typing import Protocol


class LanguageModel(Protocol):
    """Uma capacidade de linguagem pedida pelo nome lógico. Quem escolhe o modelo físico é o gateway."""

    def complete(self, capability: str, prompt: str) -> str: ...
