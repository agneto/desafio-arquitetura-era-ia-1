import asyncio
import json
from collections.abc import Callable

from fastapi import HTTPException

from .ports import LanguageModel, TicketSource
from .schemas import PeriodInput, Topic, TopicsReport

CAPABILITY = "topics-report"  # nome lógico no gateway; o modelo físico fica em gateway/config.yaml
# Assíncrona (ADR 0004): ninguém espera olhando, e o mês inteiro não cabe nos 30 s da borda.
JOB_DEADLINE_S = 55.0     # a tarefa que não termina chega a failed antes dos 60 s do requisito
BATCH_DEADLINE_S = 50.0   # um lote sozinho nunca segura a tarefa além do prazo dela
PARALLEL_BATCHES = 20     # 34 lotes do mês em 2 ondas: cerca de 20 s no modo normal (ADR 0004)


def validate(period: PeriodInput) -> None:
    if period.start > period.end:
        raise HTTPException(status_code=422, detail="A data inicial é posterior à data final")


class TopicsReporter:
    def __init__(self, model: LanguageModel, tickets: TicketSource, batch_size: int,
                 parallel_batches: int = PARALLEL_BATCHES):
        self._model = model
        self._tickets = tickets
        self._batch_size = batch_size
        self._parallel = asyncio.Semaphore(parallel_batches)

    async def build(self, period: PeriodInput, progress: Callable[[int, int], None]) -> TopicsReport:
        validate(period)
        selected = await asyncio.to_thread(self._tickets.in_period, period.start, period.end)
        batches = [selected[i:i + self._batch_size] for i in range(0, len(selected), self._batch_size)]
        done = 0
        progress(done, len(selected))

        async def run(batch: list[dict]) -> dict:
            nonlocal done
            content = "\n".join(f"[{t['id']}] {t['text']}" for t in batch)
            async with self._parallel:
                answer = json.loads(await self._model.complete(
                    CAPABILITY, f"TASK: topics\n{content}", BATCH_DEADLINE_S))
            done += len(batch)
            progress(done, len(selected))
            return answer

        # Lotes em paralelo; se um falhar, o TaskGroup cancela os outros (não paga por um relatório perdido).
        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(run(batch)) for batch in batches]

        # Soma na ordem dos lotes: o mesmo resultado da versão sequencial (temas, contagens e exemplos).
        totals: dict[str, dict] = {}
        for task in tasks:
            for item in task.result()["topics"]:
                current = totals.setdefault(item["topic"], {"count": 0, "examples": []})
                current["count"] += item["count"]
                current["examples"] = (current["examples"] + item["examples"])[:3]

        items = [Topic(topic=name, **data) for name, data in totals.items()]
        items.sort(key=lambda t: (-t.count, t.topic))
        return TopicsReport(start=period.start, end=period.end, total_tickets=len(selected), topics=items)
