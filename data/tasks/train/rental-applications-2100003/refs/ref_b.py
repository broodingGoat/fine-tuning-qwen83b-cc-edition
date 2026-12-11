import logging
from copy import deepcopy

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from integrations import send_email, track

app = FastAPI()
app.state.records = {}
app.state.cards = {}
app.state.next_id = 1
logger = logging.getLogger("app")

DETAILS = (
    "applicant_name", "contact_email", "current_city", "monthly_income",
    "prior_addresses", "application_type",
)
PUBLIC = ("id",) + DETAILS + ("status",)
CARD = ("id", "applicant_name", "current_city", "status")


def fail(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def json_object(request):
    try:
        parsed = await request.json()
        return parsed if type(parsed) is dict else None
    except (ValueError, UnicodeDecodeError):
        return None


def valid(payload, fields):
    if payload is None:
        return False
    for name in fields:
        item = payload.get(name)
        if name == "monthly_income":
            if type(item) is not int:
                return False
        elif name == "prior_addresses":
            if type(item) is not list or any(type(address) is not str for address in item):
                return False
        elif type(item) is not str:
            return False
    return True


def find(request, number):
    entry = app.state.records.get(number)
    if entry is None or entry["owner"] != request.headers.get("X-User-Id"):
        return None
    return entry


@app.post("/applications")
async def new_application(request: Request):
    payload = await json_object(request)
    if not valid(payload, DETAILS):
        return fail(400, "invalid application")
    if payload["application_type"] not in ("studio", "one_bedroom"):
        return fail(400, "application_type must be one of: studio, one_bedroom")
    number = app.state.next_id
    app.state.next_id += 1
    app.state.records[number] = {
        **{field: deepcopy(payload[field]) for field in DETAILS},
        "id": number, "owner": request.headers.get("X-User-Id"),
        "status": "draft", "destinations": [],
    }
    logger.info("created %d", number)
    return {"id": number}


@app.get("/applications/{record_id}/card")
async def application_card(record_id: int, request: Request):
    entry = find(request, record_id)
    if entry is None:
        return fail(404, "application not found")
    cached = app.state.cards.get(record_id)
    if cached is None:
        cached = {field: entry[field] for field in CARD}
        app.state.cards[record_id] = cached
    logger.info("viewed card %d", record_id)
    return deepcopy(cached)


@app.patch("/applications/{record_id}")
async def change_application(record_id: int, request: Request):
    entry = find(request, record_id)
    if entry is None:
        return fail(404, "application not found")
    payload = await json_object(request)
    updates = ("current_city", "monthly_income", "prior_addresses")
    if not valid(payload, updates):
        return fail(400, "invalid application")
    if entry["status"] != "draft":
        return fail(400, "application is not draft")
    entry.update({field: deepcopy(payload[field]) for field in updates})
    app.state.cards.pop(record_id, None)
    logger.info("edited %d", record_id)
    return {"id": record_id, "status": entry["status"]}


@app.post("/applications/{record_id}/submit")
async def submit_application(record_id: int, request: Request):
    entry = find(request, record_id)
    if entry is None:
        return fail(404, "application not found")
    if await json_object(request) is None:
        return fail(400, "invalid application")
    if entry["status"] != "draft":
        return fail(400, "application is not draft")
    entry["status"] = "submitted"
    app.state.cards.pop(record_id, None)
    send_email(entry["contact_email"], "Application submitted", f"Application {record_id} submitted")
    entry["destinations"].append("email")
    track("application_submitted", {"application_id": record_id})
    entry["destinations"].append("analytics")
    logger.info("submitted %d", record_id)
    return {"id": record_id, "status": entry["status"]}


@app.get("/applications/{record_id}/data")
async def application_data(record_id: int, request: Request):
    entry = find(request, record_id)
    if entry is None:
        return fail(404, "application not found")
    logger.info("viewed data %d", record_id)
    return {
        "application": {field: deepcopy(entry[field]) for field in PUBLIC},
        "destinations": list(entry["destinations"]),
    }
