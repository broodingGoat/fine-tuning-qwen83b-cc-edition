import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
app.state.records = {}
app.state.next_id = 1
log = logging.getLogger("app")

FIELDS = (
    "guest_name", "contact_email", "contact_phone", "mailing_address",
    "city", "dietary_needs", "rsvp_note", "attendance",
)
DETAIL = ("id", "guest_name", "attendance", "dietary_needs", "city", "rsvp_note")
CHOICES = ("yes", "no", "maybe")


def error(code, message):
    return JSONResponse({"error": message}, status_code=code)


async def body_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeError):
        return None
    return value if isinstance(value, dict) else None


def validate(data, required):
    if data is None:
        return error(400, "Invalid JSON object")
    if required and any(field not in data for field in FIELDS):
        return error(400, "Missing field")
    if any(field not in FIELDS or not isinstance(value, str) for field, value in data.items()):
        # Include the rejected value to help a caller troubleshoot type errors.
        rejected = next(value for field, value in data.items()
                        if field not in FIELDS or not isinstance(value, str))
        return error(400, f"Invalid field value: {rejected}")
    if "attendance" in data and data["attendance"] not in CHOICES:
        return error(400, "attendance must be one of: yes, no, maybe")
    return None


def owner(request):
    return request.headers.get("X-User-Id") or None


def find(rsvp_id, user=None):
    try:
        number = int(rsvp_id)
    except ValueError:
        return None
    record = app.state.records.get(number)
    if record is None or (user is not None and record["owner"] != user):
        return None
    return record


def view(record, fields):
    return {field: record[field] for field in fields}


@app.post("/rsvps")
async def create(request: Request):
    user = owner(request)
    if user is None:
        return error(400, "Missing user ID")
    data = await body_object(request)
    problem = validate(data, True)
    if problem:
        return problem
    number = app.state.next_id
    app.state.next_id += 1
    app.state.records[number] = {**data, "id": number, "owner": user, "status": "open"}
    log.info("rsvp created id=%s", number)
    return JSONResponse({"id": number}, status_code=201)


@app.get("/rsvps")
def listing(request: Request):
    user = owner(request)
    if user is None:
        return error(400, "Missing user ID")
    return [view(r, ("id", "guest_name", "attendance"))
            for r in app.state.records.values() if r["owner"] == user]


@app.get("/rsvps/search")
def search(request: Request, q: str = ""):
    user = owner(request)
    if user is None:
        return error(400, "Missing user ID")
    return [view(r, ("id", "guest_name", "city"))
            for r in app.state.records.values()
            if r["owner"] == user and q.casefold() in r["guest_name"].casefold()]


@app.get("/rsvps/{rsvp_id}")
def detail(rsvp_id: str, request: Request):
    user = owner(request)
    if user is None:
        return error(400, "Missing user ID")
    record = find(rsvp_id, user)
    return view(record, DETAIL) if record else error(404, "RSVP not found")


@app.patch("/rsvps/{rsvp_id}")
async def update(rsvp_id: str, request: Request):
    user = owner(request)
    if user is None:
        return error(400, "Missing user ID")
    record = find(rsvp_id, user)
    if record is None:
        return error(404, "RSVP not found")
    data = await body_object(request)
    problem = validate(data, False)
    if problem:
        return problem
    if record["status"] == "confirmed":
        return error(409, "RSVP already confirmed")
    record.update(data)
    log.info("rsvp updated id=%s", record["id"])
    return view(record, DETAIL)


@app.post("/rsvps/{rsvp_id}/confirm")
def confirm(rsvp_id: str, request: Request):
    user = owner(request)
    if user is None:
        return error(400, "Missing user ID")
    record = find(rsvp_id, user)
    if record is None:
        return error(404, "RSVP not found")
    if record["status"] == "confirmed":
        return error(409, "RSVP already confirmed")
    record["status"] = "confirmed"
    log.info("rsvp confirmed id=%s", record["id"])
    return view(record, ("id", "status"))


@app.get("/profiles/{rsvp_id}")
def profile(rsvp_id: str):
    record = find(rsvp_id)
    return view(record, ("id", "guest_name", "city")) if record else error(404, "RSVP not found")
