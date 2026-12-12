import itertools
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
log = logging.getLogger("app")
records = {}
ids = itertools.count(1)
OPTIONS = ("studio", "one_bedroom", "two_bedroom")


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def object_body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def owner(request):
    return request.headers.get("X-User-Id")


def find(request, application_id):
    record = records.get(application_id)
    if record is None or record["owner"] != owner(request):
        return None
    return record


def valid_application(data):
    if data is None:
        return False
    for key in ("name", "reminder_phone", "visit_slot", "unit_type"):
        if not isinstance(data.get(key), str):
            return False
    if type(data.get("income")) is not int:
        return False
    addresses = data.get("prior_addresses")
    return isinstance(addresses, list) and all(isinstance(a, str) for a in addresses)


@app.post("/applications")
async def create_application(request: Request):
    data = await object_body(request)
    if not owner(request) or not valid_application(data):
        return error(400, "Invalid application")
    if data["unit_type"] not in OPTIONS:
        return error(400, "unit_type must be one of: studio, one_bedroom, two_bedroom")
    application_id = str(next(ids))
    records[application_id] = {
        "id": application_id,
        "owner": owner(request),
        "name": data["name"],
        "income": data["income"],
        "prior_addresses": list(data["prior_addresses"]),
        "reminder_phone": data["reminder_phone"],
        "visit_slot": data["visit_slot"],
        "unit_type": data["unit_type"],
        "status": "scheduled",
    }
    log.info("application created id=%s", application_id)
    return {"id": application_id}


@app.get("/applications/{application_id}")
async def get_application(application_id: str, request: Request):
    record = find(request, application_id)
    if record is None:
        return error(404, "Application not found")
    log.info("application viewed id=%s", application_id)
    return {key: value for key, value in record.items() if key != "owner"}


async def prepare(request, application_id):
    data = await object_body(request)
    if data is None:
        return None, error(400, "Invalid JSON object")
    record = find(request, application_id)
    if record is None:
        return None, error(404, "Application not found")
    return record, None


@app.post("/applications/{application_id}/reminder")
async def send_reminder(application_id: str, request: Request):
    record, failure = await prepare(request, application_id)
    if failure is not None:
        return failure
    if record["status"] != "scheduled":
        return error(409, "Visit is not scheduled")
    integrations.send_sms(
        record["reminder_phone"], f"Your apartment visit is scheduled for {record['visit_slot']}."
    )
    log.info("visit reminder sent id=%s", application_id)
    return {"sent": True}


@app.post("/applications/{application_id}/complete")
async def complete_visit(application_id: str, request: Request):
    record, failure = await prepare(request, application_id)
    if failure is not None:
        return failure
    if record["status"] != "scheduled":
        return error(409, "Visit already completed")
    record["status"] = "visited"
    log.info("visit completed id=%s", application_id)
    return {"status": "visited"}


@app.post("/applications/{application_id}/survey")
async def queue_survey(application_id: str, request: Request):
    record, failure = await prepare(request, application_id)
    if failure is not None:
        return failure
    if record["status"] != "visited":
        return error(409, "Visit has not been completed")
    integrations.share_with_partner(
        "visit-feedback",
        {
            "application_id": record["id"],
            "visit_count": 1,
            "reminder_phone": record["reminder_phone"],
        },
    )
    log.info("visit survey queued id=%s", application_id)
    return {"queued": True}
