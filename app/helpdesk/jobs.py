"""Tarefas em segundo plano para o padrão Asynchronous Request-Reply (F3).

O estado fica na memória do processo da aplicação (um único processo uvicorn). Sobreviver a um
reinício está fora do escopo do desafio; por isso não há fila, banco nem worker (ADR 0004).
Toda tarefa tem prazo: a que não consegue terminar vai para failed, nunca fica presa em running.
"""

import asyncio
import secrets
from collections.abc import Awaitable, Callable

from pydantic import BaseModel

from .schemas import TaskStatus

Progress = Callable[[int, int], None]


class Job:
    def __init__(self, job_id: str):
        self.id = job_id
        self.state = "pending"
        self.done = 0
        self.total: int | None = None
        self.reason: str | None = None
        self.result: BaseModel | None = None

    def status(self) -> TaskStatus:
        if self.state == "failed":
            return TaskStatus(state="failed", reason=self.reason)
        progress = f"{self.done}/{self.total}" if self.total is not None else None
        return TaskStatus(state=self.state, progress=progress)


class Jobs:
    def __init__(self, deadline_s: float):
        self._deadline_s = deadline_s
        self._jobs: dict[str, Job] = {}
        self._running: set[asyncio.Task] = set()  # referência forte enquanto a tarefa roda

    def submit(self, work: Callable[[Progress], Awaitable[BaseModel]]) -> Job:
        job = Job(secrets.token_hex(6))
        self._jobs[job.id] = job
        task = asyncio.get_running_loop().create_task(self._run(job, work))
        self._running.add(task)
        task.add_done_callback(self._running.discard)
        return job

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    async def _run(self, job: Job, work: Callable[[Progress], Awaitable[BaseModel]]) -> None:
        def progress(done: int, total: int) -> None:
            job.done, job.total = done, total

        job.state = "running"
        try:
            job.result = await asyncio.wait_for(work(progress), self._deadline_s)
            job.state = "done"
        except asyncio.TimeoutError:
            job.state, job.reason = "failed", f"a tarefa não terminou em {self._deadline_s:g} s"
        except Exception as error:  # qualquer falha vira estado visível ao cliente, com motivo
            while isinstance(error, BaseExceptionGroup):  # o TaskGroup agrupa a falha do primeiro lote
                error = error.exceptions[0]
            job.state, job.reason = "failed", str(error) or type(error).__name__
