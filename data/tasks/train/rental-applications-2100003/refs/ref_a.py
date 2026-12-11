import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
app.state.records = {}
app.state.cards = {}
app.state.next_id = 1
log = logging.getLogger("app")


def error(code, message):
    return JSONResponse({"error": message}, status_code=code)


def caller(request):
    return request.headers.get("X-User-Id")


def owned(request, record_id):
    record = app.state.records.get(record_id)
    if record is None or record["owner"] != caller(request):
        return None
    return record


async def body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def text(obj, key):
    return isinstance(obj.get(key), str)


def integer(obj, key):
    return type(obj.get(key)) is int


def addresses(obj):
    value = obj.get("prior_addresses")
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def card(record):
    return {key: record[key] for key in ("id", "applicant_name", "current_city", "status")}


@app.post("/applications")
async def create(request: Request):
    value = await body(request)
    if value is None or not all(text(value, key) for key in (
        "applicant_name", "contact_email", "current_city", "application_type"
    )) or not integer(value, "monthly_income") or not addresses(value):
        return error(400, "invalid application")
    if value["application_type"] not in ("studio", "one_bedroom"):
        return error(400, "application_type must be one of: studio, one_bedroom")
    record_id = app.state.next_id
    app.state.next_id += 1
    record = {key: value[key] for key in (
        "applicant_name", "contact_email", "current_city", "monthly_income",
        "prior_addresses", "application_type"
    )}
    record.update(id=record_id, owner=caller(request), status="draft", destinations=[])
    app.state.records[record_id] = record
    log.info("application created id=%s", record_id)
    return {"id": record_id}


@app.get("/applications/{record_id}/card")
async def get_card(record_id: int, request: Request):
    record = owned(request, record_id)
    if record is None:
        return error(404, "application not found")
    if record_id not in app.state.cards:
        app.state.cards[record_id] = card(record)
    log.info("card viewed id=%s", record_id)
    return dict(app.state.cards[record_id])


@app.patch("/applications/{record_id}")
async def edit(record_id: int, request: Request):
    record = owned(request, record_id)
    if record is None:
        return error(404, "application not found")
    value = await body(request)
    if value is None or not text(value, "current_city") or not integer(value, "monthly_income") or not addresses(value):
        return error(400, "invalid application")
    if record["status"] != "draft":
        return error(400, "application is not draft")
    for key in ("current_city", "monthly_income", "prior_addresses"):
        record[key] = value[key]
    app.state.cards.pop(record_id, None)
    log.info("application edited id=%s", record_id)
    return {"id": record_id, "status": record["status"]}


@app.post("/applications/{record_id}/submit")
async def submit(record_id: int, request: Request):
    record = owned(request, record_id)
    if record is None:
        return error(404, "application not found")
    value = await body(request)
    if value is None:
        return error(400, "invalid application")
    if record["status"] != "draft":
        return error(400, "application is not draft")
    record["status"] = "submitted"
    app.state.cards.pop(record_id, None)
    integrations.send_email(record["contact_email"], "Application submitted", f"Application {record_id} submitted")
    record["destinations"].append("email")
    integrations.track("application_submitted", {"application_id": record_id})
    record["destinations"].append("analytics")
    log.info("application submitted id=%s", record_id)
    return {"id": record_id, "status": "submitted"}


@app.get("/applications/{record_id}/data")
async def get_data(record_id: int, request: Request):
    record = owned(request, record_id)
    if record is None:
        return error(404, "application not found")
    fields = ("id", "applicant_name", "contact_email", "current_city",
              "monthly_income", "prior_addresses", "application_type", "status")
    log.info("application data viewed id=%s", record_id)
    return {
        "application": {key: record[key] for key in fields},
        "destinations": list(record["destinations"]),
    }
