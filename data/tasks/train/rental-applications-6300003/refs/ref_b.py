import logging
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
logger = logging.getLogger("app")
applications = []
UNIT_TYPES = {"studio", "one_bedroom", "two_bedroom"}


class Rejected(Exception):
    def __init__(self, code, message):
        self.code = code
        self.message = message


@app.exception_handler(Rejected)
async def rejection_handler(request, exc):
    return JSONResponse(status_code=exc.code, content={"error": exc.message})


async def json_object(request):
    try:
        content = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise Rejected(400, "Expected a JSON object")
    if not isinstance(content, dict):
        raise Rejected(400, "Expected a JSON object")
    return content


def caller(request):
    user = request.headers.get("X-User-Id")
    if not user:
        raise Rejected(400, "Missing caller")
    return user


def application(request, application_id):
    user = caller(request)
    for item in applications:
        if item["id"] == application_id and item["_user"] == user:
            return item
    raise Rejected(404, "Application not found")


def required_fields(payload):
    strings = ("name", "reminder_phone", "visit_slot", "unit_type")
    if any(type(payload.get(field)) is not str for field in strings):
        raise Rejected(400, "Invalid application fields")
    if type(payload.get("income")) is not int:
        raise Rejected(400, "Invalid application fields")
    addresses = payload.get("prior_addresses")
    if type(addresses) is not list or any(type(address) is not str for address in addresses):
        raise Rejected(400, "Invalid application fields")


@app.post("/applications")
async def submit(request: Request):
    user = caller(request)
    payload = await json_object(request)
    required_fields(payload)
    if payload["unit_type"] not in UNIT_TYPES:
        raise Rejected(400, "unit_type must be one of: studio, one_bedroom, two_bedroom")
    identifier = uuid4().hex
    applications.append(
        {
            "id": identifier,
            "_user": user,
            "name": payload["name"],
            "income": payload["income"],
            "prior_addresses": payload["prior_addresses"][:],
            "reminder_phone": payload["reminder_phone"],
            "visit_slot": payload["visit_slot"],
            "unit_type": payload["unit_type"],
            "status": "scheduled",
        }
    )
    logger.info("created application %s", identifier)
    return {"id": identifier}


@app.get("/applications/{application_id}")
async def detail(application_id: str, request: Request):
    item = application(request, application_id)
    logger.info("read application %s", item["id"])
    return {field: value for field, value in item.items() if field != "_user"}


@app.post("/applications/{application_id}/reminder")
async def reminder(application_id: str, request: Request):
    await json_object(request)
    item = application(request, application_id)
    if item["status"] != "scheduled":
        raise Rejected(409, "Visit is not scheduled")
    integrations.send_sms(
        item["reminder_phone"], "Apartment visit reminder: " + item["visit_slot"]
    )
    logger.info("sent reminder for application %s", item["id"])
    return {"sent": True}


@app.post("/applications/{application_id}/complete")
async def complete(application_id: str, request: Request):
    await json_object(request)
    item = application(request, application_id)
    if item["status"] == "visited":
        raise Rejected(409, "Visit already completed")
    item["status"] = "visited"
    logger.info("completed visit for application %s", item["id"])
    return {"status": "visited"}


@app.post("/applications/{application_id}/survey")
async def survey(application_id: str, request: Request):
    await json_object(request)
    item = application(request, application_id)
    if item["status"] != "visited":
        raise Rejected(409, "Visit has not been completed")
    integrations.share_with_partner(
        "visit-feedback", {"application_id": item["id"], "visit_count": 1}
    )
    logger.info("queued survey for application %s", item["id"])
    return {"queued": True}
