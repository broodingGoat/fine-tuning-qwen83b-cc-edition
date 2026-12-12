import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
records = {}
next_id = 1

FIELDS = (
    "user_id", "name", "company", "dietary_needs", "confirmation_email",
    "badge_pickup_phone", "badge_note", "status",
)
CHANGEABLE = tuple(field for field in FIELDS if field != "user_id")
LIST_FIELDS = ("id", "name", "company", "status")
DETAIL_FIELDS = ("id", "name", "company", "dietary_needs", "status", "badge_note")
STATUSES = ("queued", "ready", "printed")


def error(code, text):
    return JSONResponse(status_code=code, content={"error": text})


def view(record, fields):
    return {field: record[field] for field in fields}


def owned(attendee_id, user_id):
    record = records.get(attendee_id)
    if record is None or record["user_id"] != user_id or record.get("deleted"):
        return None
    return record


def check_status(data):
    if "status" in data and data["status"] not in STATUSES:
        return error(400, "status must be one of: queued, ready, printed")
    return None


async def json_object(request):
    try:
        data = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


@app.post("/admin/import")
async def import_attendee(request: Request):
    global next_id
    data = await json_object(request)
    if data is None or any(field not in data or type(data[field]) is not str for field in FIELDS):
        return error(422, "invalid input")
    problem = check_status(data)
    if problem is not None:
        return problem
    attendee_id = next_id
    next_id += 1
    records[attendee_id] = {"id": attendee_id, **{field: data[field] for field in FIELDS}}
    log.info("attendee imported id=%d", attendee_id)
    return {"id": attendee_id}


@app.get("/admin/attendees")
def list_attendees():
    log.info("attendees listed")
    return {"attendees": [view(r, LIST_FIELDS) for r in records.values()]}


@app.get("/admin/attendees/search")
def search_attendees(company: str | None = None):
    if company is None:
        return error(422, "company is required")
    log.info("attendees searched")
    return {
        "attendees": [
            view(r, LIST_FIELDS)
            for r in records.values()
            if company.casefold() in r["company"].casefold()
        ]
    }


@app.get("/attendees/{attendee_id}")
def attendee_detail(attendee_id: int, x_user_id: str | None = Header(default=None)):
    if x_user_id is None:
        return error(422, "X-User-Id is required")
    record = owned(attendee_id, x_user_id)
    if record is None:
        return error(404, "attendee not found")
    log.info("attendee viewed id=%d", attendee_id)
    return view(record, DETAIL_FIELDS)


@app.patch("/attendees/{attendee_id}")
async def change_attendee(
    attendee_id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    if x_user_id is None:
        return error(422, "X-User-Id is required")
    record = owned(attendee_id, x_user_id)
    if record is None:
        return error(404, "attendee not found")
    data = await json_object(request)
    if (
        data is None or not data
        or any(field not in CHANGEABLE or type(value) is not str for field, value in data.items())
    ):
        return error(422, "invalid input")
    problem = check_status(data)
    if problem is not None:
        return problem
    if record["status"] == "printed":
        return error(409, "printed attendee cannot be changed")
    record.update(data)
    log.info("attendee changed id=%d", attendee_id)
    return view(record, DETAIL_FIELDS)


@app.get("/profiles/{attendee_id}")
def public_profile(attendee_id: int):
    record = records.get(attendee_id)
    if record is None or record.get("deleted"):
        return error(404, "attendee not found")
    log.info("profile viewed id=%d", attendee_id)
    return view(record, ("name", "company"))


@app.delete("/attendees/{attendee_id}")
def delete_attendee(attendee_id: int, x_user_id: str | None = Header(default=None)):
    if x_user_id is None:
        return error(422, "X-User-Id is required")
    record = owned(attendee_id, x_user_id)
    if record is None:
        return error(404, "attendee not found")
    record["deleted"] = True
    log.info("attendee deleted id=%d", attendee_id)
    return {"deleted": True}
