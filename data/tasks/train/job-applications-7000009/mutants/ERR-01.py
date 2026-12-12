import copy
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
applications = {}
bookings = {}
destinations = {}
next_application_id = 1
next_booking_id = 1

APPLICATION_FIELDS = {
    "name": str,
    "resume_text": str,
    "email": str,
    "skills": list,
    "open_to_roles": bool,
    "stage": str,
}


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def valid_value(value, kind):
    if kind is list:
        return isinstance(value, list) and all(type(item) is str for item in value)
    return type(value) is kind


async def object_body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def owned(request, application_id):
    record = applications.get(application_id)
    if record is None or record["owner"] != request.headers.get("X-User-Id"):
        return None
    return record


def public(record):
    return {key: copy.deepcopy(record[key]) for key in ("id", *APPLICATION_FIELDS)}


def check_application(body, create=False):
    if body is None:
        return error(400, "Expected a JSON object")
    if create and any(key not in body for key in ("name", "resume_text", "email")):
        return error(400, "Missing required field")
    for key, value in body.items():
        if key not in APPLICATION_FIELDS or not valid_value(value, APPLICATION_FIELDS[key]):
            return error(400, "Invalid application field")
    if create and "stage" in body:
        return error(400, "Invalid application field")
    if "stage" in body and body["stage"] not in ("draft", "closed"):
        return error(400, "stage must be one of: draft, closed")
    return None


@app.post("/applications")
async def create_application(request: Request):
    global next_application_id
    owner = request.headers.get("X-User-Id")
    if not owner:
        return error(400, "X-User-Id is required")
    body = await object_body(request)
    problem = check_application(body, create=True)
    if problem:
        return problem
    identifier = next_application_id
    next_application_id += 1
    record = {
        "id": identifier,
        "owner": owner,
        "name": body["name"],
        "resume_text": body["resume_text"],
        "email": body["email"],
        "skills": copy.deepcopy(body.get("skills", [])),
        "open_to_roles": body.get("open_to_roles", True),
        "stage": "draft",
    }
    applications[identifier] = record
    bookings[identifier] = []
    destinations[identifier] = []
    log.info("application created id=%s", identifier)
    return {"id": identifier}


@app.get("/applications/{application_id}")
async def get_application(application_id: int, request: Request):
    record = owned(request, application_id)
    if record is None:
        return error(404, "Application not found")
    log.info("application viewed id=%s", application_id)
    return public(record)


@app.patch("/applications/{application_id}")
async def patch_application(application_id: int, request: Request):
    record = owned(request, application_id)
    if record is None:
        return error(404, "Application not found")
    body = await object_body(request)
    problem = check_application(body)
    if problem:
        return problem
    record.update(copy.deepcopy(body))
    log.info("application updated id=%s", application_id)
    return public(record)


@app.post("/applications/{application_id}/prep-bookings")
async def create_booking(application_id: int, request: Request):
    global next_booking_id
    record = owned(request, application_id)
    if record is None:
        return error(404, "Application not found")
    body = await object_body(request)
    if body is None or "format" not in body or "slots" not in body:
        return error(400, "Invalid booking")
    if type(body["format"]) is not str:
        return error(400, "Invalid booking format")
    if body["format"] not in ("remote", "onsite"):
        return error(400, "format must be one of: remote, onsite")
    slots = body["slots"]
    if not isinstance(slots, list) or not slots:
        return error(400, "Invalid slots")
    for slot in slots:
        if (not isinstance(slot, dict)
                or type(slot.get("code")) is not str
                or type(slot.get("quantity")) is not int
                or slot["quantity"] <= 0):
            return error(400, "Invalid slot")
    if record["stage"] == "closed":
        return error(409, f"Application for {record['name']} ({record['email']}) is closed")
    identifier = next_booking_id
    next_booking_id += 1
    booking = {
        "id": identifier,
        "application_id": application_id,
        "format": body["format"],
        "slots": [{"code": slot["code"], "quantity": slot["quantity"]} for slot in slots],
        "total": sum(slot["quantity"] for slot in slots),
    }
    bookings[application_id].append(booking)
    integrations.send_email(
        to=record["email"],
        subject="Interview prep booked",
        body="Your interview prep slots are confirmed.",
    )
    if "email" not in destinations[application_id]:
        destinations[application_id].append("email")
    log.info("prep booking created id=%s", identifier)
    return copy.deepcopy(booking)


@app.get("/applications/{application_id}/your-data")
async def your_data(application_id: int, request: Request):
    record = owned(request, application_id)
    if record is None:
        return error(404, "Application not found")
    log.info("application data viewed id=%s", application_id)
    return {
        "application": public(record),
        "prep_bookings": copy.deepcopy(bookings[application_id]),
        "sent_to": list(destinations[application_id]),
    }
