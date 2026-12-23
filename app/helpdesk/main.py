import json
import os

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse

from . import report
from .classification import Classifier
from .extraction import OrderExtractor
from .gateway import GatewayLanguageModel
from .jobs import Jobs
from .ports import ModelUnavailable
from .report import TopicsReporter
from .schemas import Classification, OrderData, PeriodInput, TicketInput, TopicsReport
from .suggestion import ReplySuggester
from .tickets import TicketFile

# Ponto de composição: lê o ambiente uma vez e monta as peças. É o único componente que conhece
# os adaptadores (gateway e arquivo de tickets); as features só conhecem as portas.
MAX_OUTPUT_TOKENS = 2000
TICKETS_PER_CALL = 150   # o período inteiro não cabe na janela de contexto (8.000 tokens)
RETRY_AFTER_S = "5"      # de quanto em quanto tempo o painel deve consultar o estado do relatório

language_model = GatewayLanguageModel(
    base_url=os.environ["GATEWAY_URL"],
    api_key=os.environ["GATEWAY_API_KEY"],
    max_output_tokens=MAX_OUTPUT_TOKENS,
)
tickets = TicketFile(os.environ.get("TICKETS_FILE", "/data/tickets.jsonl"))

classifier = Classifier(language_model)
suggester = ReplySuggester(language_model)
extractor = OrderExtractor(language_model)
reporter = TopicsReporter(language_model, tickets, batch_size=TICKETS_PER_CALL)
report_jobs = Jobs(deadline_s=report.JOB_DEADLINE_S)

app = FastAPI(title="Helpdesk")


@app.exception_handler(ModelUnavailable)
async def model_unavailable(_: Request, error: ModelUnavailable) -> JSONResponse:
    # Falha explícita, com motivo, em vez de 500 genérico ou de uma conexão pendurada até a borda.
    return JSONResponse(status_code=503, content={"detail": str(error)})


@app.get("/health")
async def health():
    return {"status": "ok"}


# F1: síncrona.
@app.post("/tickets/classification")
async def classify_ticket(ticket: TicketInput) -> Classification:
    return await classifier.classify(ticket)


# F2: streaming (SSE).
def _sse(data: dict, event: str | None = None) -> str:
    head = f"event: {event}\n" if event else ""
    return f"{head}data: {json.dumps(data, ensure_ascii=False)}\n\n"


@app.post("/tickets/reply-suggestion")
async def suggest_reply(ticket: TicketInput):
    chunks = suggester.stream(ticket)
    try:
        first = await anext(chunks)  # antes do primeiro trecho, ainda dá para responder 503
    except StopAsyncIteration:
        first = ""

    async def events():
        try:
            if first:
                yield _sse({"chunk": first})
            async for chunk in chunks:
                yield _sse({"chunk": chunk})
        except ModelUnavailable:
            # O 200 já foi enviado: o erro chega como evento dentro do próprio stream.
            yield _sse({"ticket_id": ticket.ticket_id, "message": "A geração foi interrompida"}, "error")
            return
        yield _sse({"ticket_id": ticket.ticket_id}, "end")

    # X-Accel-Buffering: no desliga o buffer do nginx da borda para esta resposta.
    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# F4: síncrona.
@app.post("/tickets/extraction")
async def extract_order_data(ticket: TicketInput) -> OrderData:
    return await extractor.extract(ticket)


# F3: Asynchronous Request-Reply.
@app.post("/reports/topics", status_code=202)
async def request_topics_report(period: PeriodInput):
    report.validate(period)
    job = report_jobs.submit(lambda progress: reporter.build(period, progress))
    return JSONResponse(status_code=202, content={"task_id": job.id, "state": job.state},
                        headers={"Location": f"/reports/topics/status/{job.id}", "Retry-After": RETRY_AFTER_S})


@app.get("/reports/topics/status/{task_id}")
async def topics_report_status(task_id: str):
    job = report_jobs.get(task_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Tarefa não encontrada")
    if job.state == "done":
        return RedirectResponse(f"/reports/topics/{task_id}", status_code=303)
    headers = {} if job.state == "failed" else {"Retry-After": RETRY_AFTER_S}
    return JSONResponse(content=job.status().model_dump(exclude_none=True), headers=headers)


@app.get("/reports/topics/{task_id}")
async def topics_report_result(task_id: str) -> TopicsReport:
    job = report_jobs.get(task_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Tarefa não encontrada")
    if job.state != "done":
        raise HTTPException(status_code=409, detail=f"O relatório ainda não está pronto (estado: {job.state})")
    return job.result
