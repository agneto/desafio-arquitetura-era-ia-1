import json

from fastapi import HTTPException

from .ports import LanguageModel
from .schemas import Classification, TicketInput

CAPABILITY = "ticket-classification"  # nome lógico no gateway; o modelo físico fica em gateway/config.yaml
# Síncrona (ADR 0004): o cliente espera na tela. Responde com sucesso ou falha explícita antes dos
# 15 s do requisito; o gateway esgota primário, fallback técnico e modelo fraco em até 12 s (ADR 0005).
DEADLINE_S = 13.0
CATEGORIES = {"delivery", "payment", "exchange_return", "product_defect", "other"}
PRIORITIES = {"low", "medium", "high"}


class Classifier:
    def __init__(self, model: LanguageModel):
        self._model = model

    async def classify(self, ticket: TicketInput) -> Classification:
        text = await self._model.complete(CAPABILITY, f"TASK: classify\n{ticket.text}", DEADLINE_S)
        data = json.loads(text)
        if data.get("category") not in CATEGORIES or data.get("priority") not in PRIORITIES:
            raise HTTPException(status_code=502, detail="Classificação fora dos valores permitidos")
        return Classification(ticket_id=ticket.ticket_id, **data)
