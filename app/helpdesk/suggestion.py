from collections.abc import AsyncIterator

from .ports import LanguageModel
from .schemas import TicketInput

CAPABILITY = "reply-suggestion"  # nome lógico no gateway; o modelo físico fica em gateway/config.yaml
# Streaming (ADR 0004): o atendente começa a ler assim que o texto aparece.
FIRST_CHUNK_DEADLINE_S = 13.0  # sem nenhum trecho até aqui, a feature falha explicitamente (503)
IDLE_TIMEOUT_S = 10.0          # stream parado por mais que isso vira evento error


class ReplySuggester:
    def __init__(self, model: LanguageModel):
        self._model = model

    def stream(self, ticket: TicketInput) -> AsyncIterator[str]:
        return self._model.stream(CAPABILITY, f"TASK: suggest\n{ticket.text}",
                                  FIRST_CHUNK_DEADLINE_S, IDLE_TIMEOUT_S)
