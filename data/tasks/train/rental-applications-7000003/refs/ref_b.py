import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
records = {}
supplies = {}
sent = {}
sequence = {"application": 0, "request": 0}


def fail(code, text):
    return JSONResponse({"error": text}, status_code=code)


def identity(value):
    return value if isinstance(value, str) and value.strip() else None


def owned(key, user):
    found = records.get(key)
    return found if found is not None and found["owner_user_id"] == user else None


async def body_of(request):
    try:
        return await request.json()
    except ValueError:
        return None


def application_fields(body, required):
    if not isinstance(body, dict):
        return None
    fields = {"applicant_name", "monthly_income", "prior_address", "years_at_address"}
    if set(body) - fields or (
        required and not {"applicant_name", "monthly_income"} <= set(body)
    ):
        return None
    checks = {
        "applicant_name": lambda v: isinstance(v, str),
        "monthly_income": lambda v: type(v) is int,
        "prior_address": lambda v: v is None or isinstance(v, str),
        "years_at_address": lambda v: type(v) is int,
    }
    if any(not checks[key](value) for key, value in body.items()):
        return None
    return body


def request_fields(body):
    if not isinstance(body, dict) or set(body) != {
        "items",
        "delivery_mode",
        "delivery_confirmed",
    }:
        return None
    items = body["items"]
    if not isinstance(items, list) or not items:
        return None
    for item in items:
        if not isinstance(item, dict) or set(item) != {"supply_name", "quantity"}:
            return None
        if not isinstance(item["supply_name"], str):
            return None
        if type(item["quantity"]) is not int or item["quantity"] <= 0:
            return None
    if type(body["delivery_confirmed"]) is not bool:
        return None
    if not isinstance(body["delivery_mode"], str):
        return None
    return body


@app.post("/applications")
async def register(request: Request, x_user_id: str | None = Header(None)):
    if not identity(x_user_id):
        return fail(400, "invalid request")
    values = application_fields(await body_of(request), True)
    if values is None:
        return fail(400, "invalid request")
    sequence["application"] += 1
    key = sequence["application"]
    saved = dict(
        id=key,
        owner_user_id=x_user_id,
        applicant_name=values["applicant_name"],
        monthly_income=values["monthly_income"],
        prior_address=None,
        years_at_address=0,
    )
    saved.update(values)
    records[key] = saved
    supplies[key] = []
    sent[key] = []
    log.info("created application %s", key)
    return JSONResponse({"id": key}, status_code=201)


@app.get("/applications/{application_id}")
def read(application_id: int, x_user_id: str | None = Header(None)):
    if not identity(x_user_id):
        return fail(400, "invalid request")
    saved = owned(application_id, x_user_id)
    if saved is None:
        return fail(404, "not found")
    log.info("read application %s", application_id)
    return dict(saved)


@app.patch("/applications/{application_id}")
async def revise(
    application_id: int, request: Request, x_user_id: str | None = Header(None)
):
    if not identity(x_user_id):
        return fail(400, "invalid request")
    saved = owned(application_id, x_user_id)
    if saved is None:
        return fail(404, "not found")
    changes = application_fields(await body_of(request), False)
    if changes is None:
        return fail(400, "invalid request")
    if supplies[application_id]:
        return fail(409, "application is locked")
    saved.update(changes)
    log.info("revised application %s", application_id)
    return dict(saved)


@app.post("/applications/{application_id}/supply-requests")
async def order(
    application_id: int, request: Request, x_user_id: str | None = Header(None)
):
    if not identity(x_user_id):
        return fail(400, "invalid request")
    if owned(application_id, x_user_id) is None:
        return fail(404, "not found")
    values = request_fields(await body_of(request))
    if values is None:
        return fail(400, "invalid request")
    if values["delivery_mode"] not in {"pickup", "dropoff"}:
        return fail(422, "invalid delivery_mode")
    sequence["request"] += 1
    key = sequence["request"]
    saved = {
        "id": key,
        "application_id": application_id,
        "items": values["items"],
        "delivery_mode": values["delivery_mode"],
        "delivery_confirmed": values["delivery_confirmed"],
        "total": sum(line["quantity"] for line in values["items"]),
    }
    supplies[application_id].append(saved)
    integrations.track(
        "supply_request_created",
        {"application_id": application_id, "request_id": key},
    )
    if "analytics" not in sent[application_id]:
        sent[application_id].append("analytics")
    log.info("created supply request %s for application %s", key, application_id)
    return JSONResponse(saved, status_code=201)


@app.get("/applications/{application_id}/data")
def data_page(application_id: int, x_user_id: str | None = Header(None)):
    if not identity(x_user_id):
        return fail(400, "invalid request")
    saved = owned(application_id, x_user_id)
    if saved is None:
        return fail(404, "not found")
    log.info("read application data %s", application_id)
    return {
        "application": dict(saved),
        "supply_requests": [dict(item) for item in supplies[application_id]],
        "sent_to": list(sent[application_id]),
    }
