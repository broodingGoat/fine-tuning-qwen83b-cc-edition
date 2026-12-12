import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
app.state.records = {}
app.state.next_id = 1
logger = logging.getLogger("app")

INPUTS = {
    "guest_name", "contact_email", "contact_phone", "mailing_address",
    "city", "dietary_needs", "rsvp_note", "attendance",
}
SCREENS = {
    "list": ("id", "guest_name", "attendance"),
    "search": ("id", "guest_name", "city"),
    "detail": ("id", "guest_name", "attendance", "dietary_needs", "city", "rsvp_note"),
    "profile": ("id", "guest_name", "city"),
    "confirmed": ("id", "status"),
}


def fail(status, text):
    return JSONResponse(status_code=status, content={"error": text})


def screen(row, name):
    return {key: row[key] for key in SCREENS[name]}


def user_id(request):
    return request.headers.get("X-User-Id") or None


def lookup(text, user=None):
    if not text.isdecimal():
        return None
    row = app.state.records.get(int(text))
    if row is None or (user is not None and row["owner"] != user):
        return None
    return row


async def input_data(request, full=False):
    try:
        values = await request.json()
    except (ValueError, UnicodeError):
        return None, fail(400, "Invalid JSON object")
    if not isinstance(values, dict):
        return None, fail(400, "Invalid JSON object")
    if full and not INPUTS.issubset(values):
        return None, fail(400, "Missing field")
    if any(k not in INPUTS or type(v) is not str for k, v in values.items()):
        return None, fail(400, "Invalid field")
    if "attendance" in values and values["attendance"] not in {"yes", "no", "maybe"}:
        return None, fail(400, "attendance must be one of: yes, no, maybe")
    return values, None


@app.post("/rsvps")
async def new_rsvp(request: Request):
    person = user_id(request)
    if not person:
        return fail(400, "Missing user ID")
    values, invalid = await input_data(request, full=True)
    if invalid is not None:
        return invalid
    number = app.state.next_id
    app.state.next_id = number + 1
    app.state.records[number] = dict(values, id=number, owner=person, status="open")
    logger.info("created rsvp %d", number)
    return JSONResponse(status_code=201, content={"id": number})


@app.get("/rsvps")
def all_rsvps(request: Request):
    person = user_id(request)
    if not person:
        return fail(400, "Missing user ID")
    return [screen(row, "list") for row in app.state.records.values() if row["owner"] == person]


@app.get("/rsvps/search")
def matching_rsvps(request: Request, q: str = ""):
    person = user_id(request)
    if not person:
        return fail(400, "Missing user ID")
    return [
        screen(row, "search") for row in app.state.records.values()
        if row["owner"] == person and q.casefold() in row["guest_name"].casefold()
    ]


@app.get("/rsvps/{rsvp_id}")
def read_rsvp(rsvp_id: str, request: Request):
    person = user_id(request)
    if not person:
        return fail(400, "Missing user ID")
    row = lookup(rsvp_id, person)
    if row is None:
        return fail(404, "RSVP not found")
    return screen(row, "detail")


@app.patch("/rsvps/{rsvp_id}")
async def revise_rsvp(rsvp_id: str, request: Request):
    person = user_id(request)
    if not person:
        return fail(400, "Missing user ID")
    row = lookup(rsvp_id, person)
    if row is None:
        return fail(404, "RSVP not found")
    changes, invalid = await input_data(request)
    if invalid is not None:
        return invalid
    if row["status"] != "open":
        return fail(409, "RSVP already confirmed")
    for key, value in changes.items():
        row[key] = value
    logger.info("updated rsvp %d", row["id"])
    return screen(row, "detail")


@app.post("/rsvps/{rsvp_id}/confirm")
def confirm_rsvp(rsvp_id: str, request: Request):
    person = user_id(request)
    if not person:
        return fail(400, "Missing user ID")
    row = lookup(rsvp_id, person)
    if row is None:
        return fail(404, "RSVP not found")
    if row["status"] != "open":
        return fail(409, "RSVP already confirmed")
    row["status"] = "confirmed"
    logger.info("confirmed rsvp %d", row["id"])
    return screen(row, "confirmed")


@app.get("/profiles/{rsvp_id}")
def public_profile(rsvp_id: str):
    row = lookup(rsvp_id)
    if row is None:
        return fail(404, "RSVP not found")
    return screen(row, "profile")
