import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
records = {}
view_cache = {}
next_id = 1

FIELDS = (
    "address", "resident_name", "footage_ref", "camera_name",
    "captured_at", "contact_phone", "entry_note", "event_status",
)
DETAIL = (
    "event_id", "address", "resident_name", "footage_ref",
    "camera_name", "captured_at", "event_status", "entry_note",
)
PROFILE = (
    "event_id", "resident_name", "camera_name", "event_status", "contact_phone",
)
STATUS_ERROR = "event_status must be one of: pending, reviewed"


def error(code, message):
    return JSONResponse(status_code=code, content={"error": message})


def caller(request):
    return request.headers.get("X-User-Id")


async def payload(request, required):
    try:
        body = await request.json()
    except (ValueError, UnicodeError):
        return None
    if not isinstance(body, dict):
        return None
    if any(key not in body or type(body[key]) is not str for key in required):
        return None
    if any(key in body and type(body[key]) is not str for key in FIELDS):
        return None
    return body


def owned(event_id, user):
    record = records.get(event_id)
    if record is None or record["owner"] != user:
        return None
    return record


def view(record, fields):
    return {key: record[key] for key in fields}


def cached(event_id, record, kind, fields):
    key = (event_id, kind)
    if key not in view_cache:
        view_cache[key] = view(record, fields)
    return dict(view_cache[key])


@app.post("/events")
async def add_event(request: Request):
    global next_id
    user = caller(request)
    if not user:
        return error(422, "invalid input")
    body = await payload(request, FIELDS)
    if body is None:
        return error(422, "invalid input")
    if body["event_status"] not in ("pending", "reviewed"):
        return error(400, STATUS_ERROR)
    event_id = str(next_id)
    next_id += 1
    records[event_id] = {
        **{key: body[key] for key in FIELDS},
        "event_id": event_id,
        "owner": user,
    }
    log.info("event created %s", event_id)
    return {"event_id": event_id}


@app.get("/events")
async def list_events(request: Request):
    user = caller(request)
    if not user:
        return error(422, "invalid input")
    events = [
        view(record, ("event_id", "camera_name", "event_status"))
        for record in records.values() if record["owner"] == user
    ]
    log.info("events listed")
    return {"events": events}


@app.post("/events/search")
async def search_events(request: Request):
    user = caller(request)
    if not user:
        return error(422, "invalid input")
    body = await payload(request, ("camera_name",))
    if body is None:
        return error(422, "invalid input")
    events = [
        view(record, ("event_id", "camera_name", "captured_at"))
        for record in records.values()
        if record["owner"] == user and record["camera_name"] == body["camera_name"]
    ]
    log.info("events searched")
    return {"events": events}


@app.get("/events/{event_id}")
async def get_event(event_id: str, request: Request):
    user = caller(request)
    if not user:
        return error(422, "invalid input")
    record = owned(event_id, user)
    if record is None:
        return error(404, "event not found")
    log.info("event viewed %s", event_id)
    return cached(event_id, record, "detail", DETAIL)


@app.get("/profiles/{event_id}")
async def get_profile(event_id: str, request: Request):
    user = caller(request)
    if not user:
        return error(422, "invalid input")
    record = owned(event_id, user)
    if record is None:
        return error(404, "event not found")
    log.info("profile viewed %s", event_id)
    return cached(event_id, record, "profile", PROFILE)


@app.patch("/events/{event_id}")
async def change_event(event_id: str, request: Request):
    user = caller(request)
    if not user:
        return error(422, "invalid input")
    record = owned(event_id, user)
    if record is None:
        return error(404, "event not found")
    body = await payload(request, ())
    if body is None:
        return error(422, "invalid input")
    if "event_status" in body and body["event_status"] not in ("pending", "reviewed"):
        return error(400, STATUS_ERROR)
    if record["event_status"] == "reviewed":
        return error(400, "reviewed event cannot be changed")
    for field in FIELDS:
        if field in body:
            record[field] = body[field]
    view_cache.pop((event_id, "detail"), None)
    view_cache.pop((event_id, "profile"), None)
    log.info("event changed %s", event_id)
    return view(record, DETAIL)
