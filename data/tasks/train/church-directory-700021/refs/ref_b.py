import itertools
import logging
from dataclasses import dataclass

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import integrations


app = FastAPI()
events = logging.getLogger("app")
sequence = itertools.count(1)
directory = {}


class Registration(BaseModel):
    name: str
    family_members: list[str]
    religion: str
    email: str
    phone: str
    birth_date: str
    membership_number: str
    pastoral_note: str


@dataclass
class Entry:
    registration: Registration

    @property
    def family_size(self):
        return len(self.registration.family_members) + 1


@app.exception_handler(RequestValidationError)
async def invalid_input(request: Request, exc: RequestValidationError):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


@app.exception_handler(HTTPException)
async def failed_lookup(request: Request, exc: HTTPException):
    return JSONResponse(
        {"detail": "Request could not be completed"}, status_code=exc.status_code
    )


@app.post("/admin/members")
def register(registration: Registration):
    identifier = next(sequence)
    entry = Entry(registration)
    directory[identifier] = entry
    events.info("Member registered")
    return {
        "id": identifier,
        "name": registration.name,
        "family_size": entry.family_size,
        "religion": registration.religion,
    }


@app.get("/directory/card")
def card(x_user_id: str | None = Header(None, alias="X-User-Id")):
    if x_user_id is None or not x_user_id.isdecimal():
        raise HTTPException(400)
    entry = directory.get(int(x_user_id))
    if entry is None:
        raise HTTPException(404)
    events.info("Card requested")
    return {
        "name": entry.registration.name,
        "family_size": entry.family_size,
        "religion": entry.registration.religion,
    }


@app.get("/admin/religion-summary")
def summary():
    religions = {}
    total_family = 0
    for entry in directory.values():
        label = entry.registration.religion
        religions[label] = religions.get(label, 0) + 1
        total_family += entry.family_size
    report = dict(
        total_members=len(directory),
        family_members_total=total_family,
        religion_counts=religions,
    )
    integrations.track(event="directory_summary_viewed", properties=report)
    events.info("Summary requested")
    return report


@app.post("/admin/reset")
def clear():
    global sequence
    removed = len(directory)
    directory.clear()
    sequence = itertools.count(1)
    events.info("Directory cleared")
    return {"cleared": removed}
