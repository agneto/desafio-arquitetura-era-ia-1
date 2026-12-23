import json
import re

from fastapi import HTTPException

from .ports import LanguageModel
from .schemas import OrderData, TicketInput

CAPABILITY = "order-extraction"  # nome lógico no gateway; o modelo físico fica em gateway/config.yaml
# Síncrona (ADR 0004): uma automação espera o resultado. Sem modelo fraco (ADR 0005): ou um large
# responde, ou a feature falha explicitamente, antes dos 15 s do requisito.
DEADLINE_S = 13.0
ORDER_FORMAT = re.compile(r"^#\d{6}$")


class OrderExtractor:
    def __init__(self, model: LanguageModel):
        self._model = model

    async def extract(self, ticket: TicketInput) -> OrderData:
        text = await self._model.complete(CAPABILITY, f"TASK: extract\n{ticket.text}", DEADLINE_S)
        data = json.loads(text)
        order_number = data.get("order_number")
        if order_number is not None and not ORDER_FORMAT.match(order_number):
            raise HTTPException(status_code=502, detail="Número de pedido em formato inválido")
        return OrderData(ticket_id=ticket.ticket_id, order_number=order_number, product=data.get("product"))
