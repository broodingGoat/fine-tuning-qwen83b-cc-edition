import copy
import logging
from itertools import count

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")


class Memory:
    def __init__(self):
        self.application_ids = count(1)
        self.booking_ids = count(1)
        self.rows = {}
        self.bookings = {}
        self.sent = {}


store = Memory()
types = {
    "name": str,
    "resume_text": str,
    "email": str,
    "skills": list,
    "open_to_roles": bool,
    "stage": str,
}
required = ("name", "resume_text", "email")
visible = ("id", "name", "resume_text", "email", "skills", "open_to_roles", "stage")


class BadInput(Exception):
    def __init__(self, message):
        self.message = message


@app.exception_handler(BadInput)
async def bad_input_handler(request, exception):
    return JSONResponse(status_code=400, content={"error": exception.message})


def fail(code, text):
    return JSONResponse(status_code=code, content={"error": text})


async def read_object(request):
    try:
        result = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise BadInput("Expected a JSON object")
    if not isinstance(result, dict):
        raise BadInput("Expected a JSON object")
    return result


def fields(body, is_create=False):
    if is_create and any(key not in body for key in required):
        raise BadInput("Missing required field")
    for key, value in body.items():
        expected = types.get(key)
        if expected is None or (type(value) is not expected):
            raise BadInput("Invalid application field")
        if key == "skills" and any(type(skill) is not str for skill in value):
            raise BadInput("Invalid application field")
    if is_create and "stage" in body:
        raise BadInput("Invalid application field")
    if body.get("stage", "draft") not in ("draft", "closed"):
        raise BadInput("stage must be one of: draft, closed")


def applicant(request):
    identity = request.headers.get("X-User-Id")
    if not identity:
        raise BadInput("X-User-Id is required")
    return identity


def find(request, identifier):
    row = store.rows.get(identifier)
    if row is None or row["owner"] != request.headers.get("X-User-Id"):
        return None
    return row


def snapshot(row):
    return copy.deepcopy({field: row[field] for field in visible})


def parse_slots(value):
    if not isinstance(value, list) or not value:
        raise BadInput("Invalid slots")
    output = []
    for item in value:
        if not isinstance(item, dict):
            raise BadInput("Invalid slot")
        code, quantity = item.get("code"), item.get("quantity")
        if type(code) is not str or type(quantity) is not int or quantity < 1:
            raise BadInput("Invalid slot")
        output.append({"code": code, "quantity": quantity})
    return output


@app.post("/applications")
async def add(request: Request):
    owner = applicant(request)
    body = await read_object(request)
    fields(body, is_create=True)
    identifier = next(store.application_ids)
    store.rows[identifier] = {
        **copy.deepcopy(body),
        "id": identifier,
        "owner": owner,
        "skills": copy.deepcopy(body.get("skills", [])),
        "open_to_roles": body.get("open_to_roles", True),
        "stage": "draft",
    }
    store.bookings[identifier] = []
    store.sent[identifier] = set()
    logger.info("created application %s", identifier)
    return {"id": identifier}


@app.get("/applications/{application_id}")
async def detail(application_id: int, request: Request):
    row = find(request, application_id)
    if row is None:
        return fail(404, "Application not found")
    logger.info("read application %s", application_id)
    return snapshot(row)


@app.patch("/applications/{application_id}")
async def change(application_id: int, request: Request):
    row = find(request, application_id)
    if row is None:
        return fail(404, "Application not found")
    patch = await read_object(request)
    fields(patch)
    row.update(copy.deepcopy(patch))
    logger.info("changed application %s", application_id)
    return snapshot(row)


@app.post("/applications/{application_id}/prep-bookings")
async def book(application_id: int, request: Request):
    row = find(request, application_id)
    if row is None:
        return fail(404, "Application not found")
    body = await read_object(request)
    if "format" not in body or "slots" not in body:
        raise BadInput("Invalid booking")
    if type(body["format"]) is not str:
        raise BadInput("Invalid booking format")
    if body["format"] not in ("remote", "onsite"):
        raise BadInput("format must be one of: remote, onsite")
    slots = parse_slots(body["slots"])
    if row["stage"] == "closed":
        return fail(409, "Application is closed")
    identifier = next(store.booking_ids)
    result = {
        "id": identifier,
        "application_id": application_id,
        "format": body["format"],
        "slots": slots,
        "total": sum(slot["quantity"] for slot in slots),
    }
    store.bookings[application_id].append(result)
    integrations.send_email(
        to=row["email"],
        subject="Interview prep booked",
        body="Your interview prep slots are confirmed.",
    )
    store.sent[application_id].add("email")
    logger.info("created prep booking %s", identifier)
    return copy.deepcopy(result)


@app.get("/applications/{application_id}/your-data")
async def data(application_id: int, request: Request):
    row = find(request, application_id)
    if row is None:
        return fail(404, "Application not found")
    logger.info("read application data %s", application_id)
    return {
        "application": snapshot(row),
        "prep_bookings": copy.deepcopy(store.bookings[application_id]),
        "sent_to": sorted(store.sent[application_id]),
    }
