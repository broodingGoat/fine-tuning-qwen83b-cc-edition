import logging
from datetime import date
from uuid import uuid4

import integrations
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
storage = {}
FIELDS = ("class_id", "name", "email", "phone", "birth_date")
OUTPUT = ("booking_id", *FIELDS, "status")


@app.exception_handler(RequestValidationError)
async def bad_request(request: Request, exc: RequestValidationError):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


@app.exception_handler(HTTPException)
async def missing(request: Request, exc: HTTPException):
    return JSONResponse({"detail": "Request could not be completed"}, status_code=exc.status_code)


@app.exception_handler(Exception)
async def failed(request: Request, exc: Exception):
    logger.error("booking request failed")
    return JSONResponse({"detail": "Request could not be completed"}, status_code=500)


def require_user(x_user_id: str | None):
    if not x_user_id:
        raise HTTPException(401)
    return x_user_id


def parse_fields(body, partial=False):
    if not isinstance(body, dict):
        raise HTTPException(422)
    if not partial and any(field not in body for field in FIELDS):
        raise HTTPException(422)
    if any(field not in FIELDS for field in body):
        raise HTTPException(422)
    result = {}
    for field, value in body.items():
        if not isinstance(value, str) or not value:
            raise HTTPException(422)
        if field == "birth_date":
            try:
                value = date.fromisoformat(value).isoformat()
            except ValueError:
                raise HTTPException(422)
        result[field] = value
    return result


async def json_body(request):
    try:
        return await request.json()
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(422)


def visible(item):
    return {field: item[field] for field in OUTPUT}


def find(ref, user):
    item = storage.get(ref)
    if item is None or item["member"] != user:
        raise HTTPException(404)
    return item


@app.post("/bookings", status_code=201)
async def add(request: Request, x_user_id: str | None = Header(default=None)):
    user = require_user(x_user_id)
    values = parse_fields(await json_body(request))
    ref = uuid4().hex
    item = dict(values, booking_id=ref, member=user, status="booked")
    storage[ref] = item
    integrations.send_email(
        item["email"], "Gym class confirmation",
        "Class %s, booking %s" % (item["class_id"], ref),
    )
    integrations.track("booking_created", {"class_id": item["class_id"], "booking_id": ref})
    logger.info("new class booking")
    return visible(item)


@app.get("/bookings")
def all_for_member(x_user_id: str | None = Header(default=None)):
    user = require_user(x_user_id)
    return [visible(item) for item in storage.values() if item["member"] == user]


@app.get("/bookings/{booking_id}")
def one(booking_id: str, x_user_id: str | None = Header(default=None)):
    return visible(find(booking_id, require_user(x_user_id)))


@app.patch("/bookings/{booking_id}")
async def edit(booking_id: str, request: Request, x_user_id: str | None = Header(default=None)):
    item = find(booking_id, require_user(x_user_id))
    updates = parse_fields(await json_body(request), partial=True)
    item.update(updates)
    logger.info("class booking changed")
    return visible(item)


@app.delete("/bookings/{booking_id}")
def remove(booking_id: str, x_user_id: str | None = Header(default=None)):
    item = find(booking_id, require_user(x_user_id))
    integrations.track(
        "booking_cancelled",
        {"class_id": item["class_id"], "booking_id": booking_id},
    )
    storage.pop(booking_id)
    logger.info("class booking removed")
    return {"booking_id": booking_id, "deleted": True}


@app.post("/bookings/{booking_id}/reminder")
async def reminder(booking_id: str, request: Request, x_user_id: str | None = Header(default=None)):
    item = find(booking_id, require_user(x_user_id))
    body = await json_body(request)
    if body != {}:
        raise HTTPException(422)
    integrations.send_sms(
        item["phone"], "Class %s, booking %s" % (item["class_id"], booking_id)
    )
    logger.info("class reminder sent")
    return {"booking_id": booking_id, "sent": True}
