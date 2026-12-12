import itertools
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
records = {}
ids = itertools.count(1)

CREATE_FIELDS = (
    "name", "company", "dietary_needs", "pickup_email", "pickup_phone",
    "ticket_number", "print_note", "print_format",
)
UPDATE_FIELDS = ("company", "dietary_needs", "print_note")


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def input_data(request, fields):
    try:
        body = await request.json()
    except Exception:
        return None
    if not isinstance(body, dict):
        return None
    if any(field not in body or type(body[field]) is not str for field in fields):
        return None
    return body


def owner(request):
    return request.headers.get("X-User-Id") or None


def find(request, badge_id):
    record = records.get(badge_id)
    if record is None or record["owner"] != owner(request):
        return None
    return record


@app.post("/badges")
async def create_badge(request: Request):
    user = owner(request)
    if user is None:
        return error(422, "X-User-Id is required")
    body = await input_data(request, CREATE_FIELDS)
    if body is None:
        return error(422, "Invalid badge input")
    if body["print_format"] not in ("standard", "large"):
        return error(400, "print_format must be one of: standard, large")
    badge_id = next(ids)
    records[badge_id] = {
        **{key: body[key] for key in CREATE_FIELDS},
        "id": badge_id, "owner": user, "status": "draft",
    }
    logger.info("badge_created id=%s request=%s", badge_id, body)
    return JSONResponse(status_code=201, content={"id": badge_id})


@app.get("/badges/{badge_id}")
async def view_badge(badge_id: int, request: Request):
    if owner(request) is None:
        return error(422, "X-User-Id is required")
    record = find(request, badge_id)
    if record is None:
        return error(404, "Badge not found")
    return {key: record[key] for key in (
        "id", "name", "company", "dietary_needs", "print_format", "status"
    )}


@app.patch("/badges/{badge_id}")
async def update_badge(badge_id: int, request: Request):
    if owner(request) is None:
        return error(422, "X-User-Id is required")
    record = find(request, badge_id)
    if record is None:
        return error(404, "Badge not found")
    body = await input_data(request, UPDATE_FIELDS)
    if body is None:
        return error(422, "Invalid badge input")
    if record["status"] == "printed":
        return error(409, "Badge already printed")
    record.update({key: body[key] for key in UPDATE_FIELDS})
    logger.info("badge_updated id=%s", badge_id)
    return {"id": badge_id, "status": "draft"}


@app.post("/badges/{badge_id}/print")
async def print_badge(badge_id: int, request: Request):
    if owner(request) is None:
        return error(422, "X-User-Id is required")
    record = find(request, badge_id)
    if record is None:
        return error(404, "Badge not found")
    body = await input_data(request, ("printer_name",))
    if body is None:
        return error(422, "Invalid print input")
    if record["status"] == "printed":
        return error(409, "Badge already printed")
    record["status"] = "printed"
    logger.info("badge_printed id=%s", badge_id)
    return {"id": badge_id, "status": "printed", "printer_name": body["printer_name"]}
