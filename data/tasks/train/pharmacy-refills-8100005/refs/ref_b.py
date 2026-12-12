import logging
import re
from collections import Counter

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
people = {}
bookings = {}
queue = {}
historical_counts = Counter()
sequence = iter(range(1, 1000000000))
identity_fields = ("name", "dob", "drug", "prescriber", "contact_email", "contact_phone")


def fail(status, reason):
    return JSONResponse({"detail": reason}, status_code=status)


def require(request):
    handle = request.headers.get("X-User-Id")
    if not handle:
        return None, fail(400, "X-User-Id required")
    person = people.get(handle)
    if person is None:
        return None, fail(404, "not found")
    return person, None


async def body(request, required):
    try:
        value = await request.json()
    except ValueError:
        return None
    if not isinstance(value, dict):
        return None
    if any(type(value.get(field)) is not str for field in required):
        return None
    return value


def good_month(value):
    return isinstance(value, str) and re.fullmatch(
        r"[0-9]{4}-(0[1-9]|1[0-2])", value
    ) is not None


def entry_view(entry):
    return {k: entry[k] for k in ("id", "requested_month", *identity_fields)}


@app.post("/me/register")
async def create(request: Request):
    handle = request.headers.get("X-User-Id")
    if not handle:
        return fail(400, "X-User-Id required")
    incoming = await body(request, (*identity_fields, "request_state"))
    if incoming is None:
        return fail(400, "invalid fields")
    state = incoming["request_state"]
    if state not in ("active", "paused"):
        return fail(400, "request_state must be one of: active, paused")
    if handle in people:
        return fail(400, "account already exists")
    number = next(sequence)
    people[handle] = dict(
        id=number,
        request_state=state,
        **{f: incoming[f] for f in identity_fields},
    )
    logger.info("registered account %d", number)
    return JSONResponse({"id": number}, status_code=201)


@app.get("/me")
def profile(request: Request):
    person, problem = require(request)
    return problem or dict(person)


@app.post("/me/sessions")
async def complete(request: Request):
    person, problem = require(request)
    if problem:
        return problem
    incoming = await body(request, ("month",))
    if incoming is None or not good_month(incoming["month"]):
        return fail(400, "invalid month")
    if person["request_state"] != "active":
        return fail(400, "account is paused")
    number = next(sequence)
    bookings[number] = (
        person["id"],
        incoming["month"],
        {f: person[f] for f in identity_fields},
    )
    logger.info("completed session %d", number)
    return JSONResponse({"id": number}, status_code=201)


@app.get("/me/sessions")
def completed(request: Request):
    person, problem = require(request)
    if problem:
        return problem
    return {
        "sessions": [
            {"id": number, "month": month}
            for number, (owner, month, _) in bookings.items()
            if owner == person["id"]
        ]
    }


@app.post("/me/waitlist")
async def enqueue(request: Request):
    person, problem = require(request)
    if problem:
        return problem
    incoming = await body(request, ("requested_month",))
    if incoming is None or not good_month(incoming["requested_month"]):
        return fail(400, "invalid month")
    number = next(sequence)
    queue[number] = {
        "id": number,
        "owner": person["id"],
        "requested_month": incoming["requested_month"],
        **{f: person[f] for f in identity_fields},
    }
    logger.info("queued entry %d", number)
    return JSONResponse({"id": number}, status_code=201)


@app.get("/me/waitlist")
def my_queue(request: Request):
    person, problem = require(request)
    if problem:
        return problem
    return {
        "entries": [
            entry_view(e) for e in queue.values()
            if e["owner"] == person["id"]
        ]
    }


@app.get("/admin/waitlist")
def entire_queue():
    return {"entries": [entry_view(e) for e in queue.values()]}


@app.get("/admin/waitlist/search")
def find_queue(request: Request):
    drug = request.query_params.get("drug")
    if drug is None:
        return fail(400, "drug required")
    return {
        "entries": [
            entry_view(e) for e in queue.values() if e["drug"] == drug
        ]
    }


@app.get("/admin/monthly-export")
def monthly(request: Request):
    month = request.query_params.get("month")
    if not good_month(month):
        return fail(400, "invalid month")
    by_owner = {}
    for owner, when, copied in bookings.values():
        if when == month:
            if owner not in by_owner:
                by_owner[owner] = {**copied, "completed_sessions": 0}
            by_owner[owner]["completed_sessions"] += 1
    count = historical_counts[month]
    return {
        "month": month,
        "rows": list(by_owner.values()),
        "retained_totals": [
            {"month": month, "completed_sessions": count}
        ] if count else [],
    }


@app.post("/me/close-account")
def close(request: Request):
    person, problem = require(request)
    if problem:
        return problem
    owner = person["id"]
    for number, (who, month, _) in list(bookings.items()):
        if who == owner:
            historical_counts[month] += 1
            del bookings[number]
    for number, entry in list(queue.items()):
        if entry["owner"] == owner:
            del queue[number]
    del people[request.headers["X-User-Id"]]
    logger.info("closed account %d", owner)
    return {"deleted": True}
