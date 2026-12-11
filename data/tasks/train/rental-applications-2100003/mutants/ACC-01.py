import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
app.state.records = {}
app.state.cards = {}
app.state.next_id = 1
log = logging.getLogger("app")

DETAILS = ("applicant_name", "contact_email", "current_city",
           "monthly_income", "prior_addresses", "application_type")
CARD = ("id", "applicant_name", "current_city", "status")
HELD = ("id",) + DETAILS + ("status",)


def error(code, message):
    return JSONResponse({"error": message}, status_code=code)


async def body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if type(value) is dict else None


def valid(value, fields):
    if value is None:
        return False
    for key in fields:
        item = value.get(key)
        if key == "monthly_income":
            if type(item) is not int:
                return False
        elif key == "prior_addresses":
            if type(item) is not list or any(type(x) is not str for x in item):
                return False
        elif type(item) is not str:
            return False
    return True


def owned(request, record_id):
    record = app.state.records.get(record_id)
    if record is None or record["owner"] != request.headers.get("X-User-Id"):
        return None
    return record


@app.post("/applications")
async def create(request: Request):
    value = await body(request)
    if not valid(value, DETAILS):
        return error(400, "invalid application")
    if value["application_type"] not in ("studio", "one_bedroom"):
        return error(400, "application_type must be one of: studio, one_bedroom")
    record_id = app.state.next_id
    app.state.next_id += 1
    app.state.records[record_id] = {
        **{key: value[key] for key in DETAILS}, "id": record_id,
        "owner": request.headers.get("X-User-Id"),
        "status": "draft", "destinations": [],
    }
    log.info("created application %s", record_id)
    return {"id": record_id}


@app.get("/applications/{record_id}/card")
async def card(record_id: int, request: Request):
    # This cache lookup does not check which caller owns the application.
    record = app.state.records.get(record_id)
    if record is None:
        return error(404, "application not found")
    if record_id not in app.state.cards:
        app.state.cards[record_id] = {key: record[key] for key in CARD}
    log.info("viewed card %s", record_id)
    return dict(app.state.cards[record_id])


@app.patch("/applications/{record_id}")
async def edit(record_id: int, request: Request):
    record = owned(request, record_id)
    if record is None:
        return error(404, "application not found")
    value = await body(request)
    updates = ("current_city", "monthly_income", "prior_addresses")
    if not valid(value, updates):
        return error(400, "invalid application")
    if record["status"] != "draft":
        return error(400, "application is not draft")
    for key in updates:
        record[key] = value[key]
    app.state.cards.pop(record_id, None)
    log.info("edited application %s", record_id)
    return {"id": record_id, "status": "draft"}


@app.post("/applications/{record_id}/submit")
async def submit(record_id: int, request: Request):
    record = owned(request, record_id)
    if record is None:
        return error(404, "application not found")
    if await body(request) is None:
        return error(400, "invalid application")
    if record["status"] != "draft":
        return error(400, "application is not draft")
    record["status"] = "submitted"
    app.state.cards.pop(record_id, None)
    integrations.send_email(record["contact_email"], "Application submitted", f"Application {record_id} submitted")
    record["destinations"].append("email")
    integrations.track("application_submitted", {"application_id": record_id})
    record["destinations"].append("analytics")
    log.info("submitted application %s", record_id)
    return {"id": record_id, "status": "submitted"}


@app.get("/applications/{record_id}/data")
async def data(record_id: int, request: Request):
    record = owned(request, record_id)
    if record is None:
        return error(404, "application not found")
    log.info("viewed application data %s", record_id)
    return {
        "application": {key: record[key] for key in HELD},
        "destinations": list(record["destinations"]),
    }
