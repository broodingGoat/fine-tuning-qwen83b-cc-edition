import itertools
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
log = logging.getLogger("app")
sequence = itertools.count(1)
records = {}
outgoing = []


class InputProblem(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


@app.exception_handler(InputProblem)
async def handle_problem(request, exc):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


def caller(request):
    value = request.headers.get("X-User-Id")
    if not value:
        raise InputProblem(422, "X-User-Id is required")
    return value


async def payload(request):
    try:
        result = await request.json()
    except (ValueError, UnicodeError):
        raise InputProblem(422, "Invalid JSON input")
    if not isinstance(result, dict):
        raise InputProblem(422, "Invalid JSON input")
    return result


def lookup(raw):
    try:
        if not raw.isascii() or not raw.isdigit():
            raise ValueError
        key = int(raw)
    except ValueError:
        raise InputProblem(404, "Profile not found")
    if key not in records:
        raise InputProblem(404, "Profile not found")
    return records[key]


@app.post("/profiles")
async def create(request: Request):
    owner = caller(request)
    incoming = await payload(request)
    names = (
        "patient_name",
        "diagnosis",
        "contact_email",
        "birth_date",
        "visit_note",
        "note_status",
    )
    if any(type(incoming.get(name)) is not str for name in names):
        raise InputProblem(422, "Invalid profile input")
    if incoming["note_status"] not in {"open", "closed"}:
        raise InputProblem(400, "note_status must be one of: open, closed")
    identifier = next(sequence)
    records[identifier] = dict(
        id=identifier,
        owner_id=owner,
        **{name: incoming[name] for name in names},
        published=False,
    )
    log.info("created profile")
    return {"id": identifier}


@app.post("/profiles/{id}/publish")
async def set_public(id: str, request: Request):
    owner = caller(request)
    if await payload(request) != {}:
        raise InputProblem(422, "Invalid publish input")
    record = lookup(id)
    if record["owner_id"] != owner:
        raise InputProblem(404, "Profile not found")
    if record["published"]:
        raise InputProblem(400, "Profile already published")
    if record["note_status"] != "closed":
        raise InputProblem(400, "Note must be closed")
    address = record["contact_email"]
    integrations.send_email(
        to=address,
        subject="Profile published",
        body="Your telehealth profile is live.",
    )
    outgoing.append((record["id"], "email", address))
    record["published"] = True
    log.info("published profile")
    return {"id": record["id"], "published": True}


@app.get("/profiles/{id}")
async def view(id: str):
    record = lookup(id)
    if not record["published"]:
        raise InputProblem(404, "Profile not found")
    log.info("viewed public profile")
    return {key: record[key] for key in ("id", "patient_name", "diagnosis")}


@app.get("/me/data")
async def held(request: Request):
    owner = caller(request)
    mine = [
        item.copy() for item in records.values() if item["owner_id"] == owner
    ]
    ids = {item["id"] for item in mine}
    sent = [
        {"profile_id": pid, "service": service, "recipient": recipient}
        for pid, service, recipient in outgoing
        if pid in ids
    ]
    log.info("viewed held data")
    return {"profiles": mine, "deliveries": sent}
