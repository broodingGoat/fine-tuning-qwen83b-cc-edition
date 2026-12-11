import itertools
import logging
from datetime import datetime, timedelta, timezone

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, Response

app = FastAPI()
log = logging.getLogger("app")
sequence = itertools.count(1)
applications = {}


def failure(code, text):
    return JSONResponse(status_code=code, content={"error": text})


async def object_input(request):
    try:
        result = await request.json()
        return result if type(result) is dict else {}
    except (ValueError, UnicodeError):
        return {}


def display(record):
    fields = ("id", "name", "tax_id", "bank_statements", "credit_score", "stage")
    return {field: record[field] for field in fields}


def lookup(identifier, caller):
    candidate = applications.get(identifier)
    if candidate is None or not caller or candidate["owner"] != caller:
        return None
    return candidate


@app.post("/applications")
async def new_application(request: Request, x_user_id: str | None = Header(None)):
    fields = await object_input(request)
    valid = (
        bool(x_user_id)
        and type(fields.get("name")) is str
        and type(fields.get("tax_id")) is str
        and type(fields.get("bank_statements")) is list
        and all(type(item) is str for item in fields["bank_statements"])
        and type(fields.get("credit_score")) is int
    )
    if not valid:
        return failure(400, "invalid input")
    identifier = next(sequence)
    applications[identifier] = dict(
        id=identifier,
        owner=x_user_id,
        name=fields["name"],
        tax_id=fields["tax_id"],
        bank_statements=list(fields["bank_statements"]),
        credit_score=fields["credit_score"],
        stage="draft",
        created_at=datetime.now(timezone.utc),
    )
    log.info("created application %d", identifier)
    return JSONResponse(status_code=201, content={"id": identifier})


@app.get("/applications/{identifier}")
async def application(identifier: int, x_user_id: str | None = Header(None)):
    record = lookup(identifier, x_user_id)
    if record is None:
        return failure(404, "not found")
    log.info("viewed application %d", identifier)
    return display(record)


@app.put("/applications/{identifier}/stage")
async def set_stage(
    identifier: int, request: Request, x_user_id: str | None = Header(None)
):
    record = lookup(identifier, x_user_id)
    if record is None:
        return failure(404, "not found")
    payload = await object_input(request)
    stage = payload.get("stage")
    if type(stage) is not str:
        return failure(400, "invalid input")
    if stage not in {"draft", "submitted"}:
        return failure(422, "invalid stage")
    if record["stage"] == "submitted":
        return failure(409, "application already submitted")
    record["stage"] = stage
    log.info("updated application %d", identifier)
    return {"id": identifier, "stage": stage}


@app.delete("/applications/{identifier}")
async def remove(identifier: int, x_user_id: str | None = Header(None)):
    if lookup(identifier, x_user_id) is None:
        return failure(404, "not found")
    applications.pop(identifier)
    log.info("deleted application %d", identifier)
    return Response(status_code=204)


@app.get("/admin/retention/inventory")
async def stored_applications():
    log.info("listed retention inventory")
    return {"applications": list(map(display, applications.values()))}


@app.post("/admin/retention/run")
async def run_retention(request: Request):
    payload = await object_input(request)
    days = payload.get("older_than_days")
    if type(days) is not int:
        return failure(400, "invalid input")
    if days < 0:
        return failure(400, "invalid interval")
    threshold = datetime.now(timezone.utc) - timedelta(days=days)
    identifiers = [
        identifier
        for identifier, record in applications.items()
        if record["stage"] == "submitted" and record["created_at"] <= threshold
    ]
    for identifier in identifiers:
        applications.pop(identifier)
    log.info("retention removed %d applications", len(identifiers))
    return {"removed_ids": identifiers}
