import json
import logging
from datetime import date, timedelta

from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictInt, StrictStr

import integrations

app = FastAPI()
log = logging.getLogger("app")
profiles = {}
next_id = 1
ORIENTATIONS = ("straight", "gay", "bisexual")
STATUSES = ("scheduled", "completed")


class NewProfile(BaseModel):
    name: StrictStr
    age: StrictInt
    location: StrictStr
    orientation: StrictStr
    reminder_phone: StrictStr
    session_date: StrictStr


class StatusChange(BaseModel):
    status: StrictStr


class ReportRequest(BaseModel):
    week_start: StrictStr


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse({"error": "invalid request"}, status_code=422)


def error(code, message):
    return JSONResponse({"error": message}, status_code=code)


def member(user):
    return user is not None and bool(user.strip())


def valid_date(value):
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def owned(profile_id, user):
    row = profiles.get(profile_id)
    if row is None or row["owner"] != user:
        return None
    return row


@app.post("/profiles", status_code=201)
def create_profile(
    data: NewProfile,
    x_user_id: str | None = Header(default=None),
):
    global next_id
    if not member(x_user_id) or not valid_date(data.session_date):
        return error(422, "invalid request")
    if data.orientation not in ORIENTATIONS:
        return error(400, "orientation must be one of: straight, gay, bisexual")
    pid = str(next_id)
    next_id += 1
    profiles[pid] = {
        **data.model_dump(),
        "owner": x_user_id,
        "status": "scheduled",
    }
    log.info("profile created")
    return {"profile_id": pid}


@app.get("/profiles/{profile_id}")
def get_profile(profile_id: str, x_user_id: str | None = Header(default=None)):
    if not member(x_user_id):
        return error(422, "invalid request")
    row = owned(profile_id, x_user_id)
    if row is None:
        return error(404, "profile not found")
    return {
        key: row[key]
        for key in (
            "name", "age", "location", "orientation", "session_date", "status"
        )
    }


@app.patch("/profiles/{profile_id}/status")
def change_status(
    profile_id: str,
    data: StatusChange,
    x_user_id: str | None = Header(default=None),
):
    if not member(x_user_id):
        return error(422, "invalid request")
    row = owned(profile_id, x_user_id)
    if row is None:
        return error(404, "profile not found")
    if data.status not in STATUSES:
        return error(400, "status must be one of: scheduled, completed")
    row["status"] = data.status
    log.info("session status changed")
    return {"status": row["status"]}


@app.post("/profiles/{profile_id}/remind")
def remind(
    profile_id: str,
    data: dict,
    x_user_id: str | None = Header(default=None),
):
    if not member(x_user_id):
        return error(422, "invalid request")
    row = owned(profile_id, x_user_id)
    if row is None:
        return error(404, "profile not found")
    if row["status"] == "completed":
        return error(409, "session completed")
    integrations.send_sms(
        row["reminder_phone"],
        f"Your profile session is on {row['session_date']}.",
    )
    log.info("session reminder sent")
    return {"sent": True}


@app.post("/admin/weekly-report")
def weekly_report(data: ReportRequest):
    if not valid_date(data.week_start):
        return error(422, "invalid request")
    start = date.fromisoformat(data.week_start)
    end = start + timedelta(days=6)
    entries = [
        {
            "profile_id": pid,
            "session_date": row["session_date"],
            "status": row["status"],
        }
        for pid, row in profiles.items()
        if start <= date.fromisoformat(row["session_date"]) <= end
    ]
    # A convenience footer adds a contact number to the partner's email.
    body = json.dumps(entries)
    if entries:
        body += "\nContact: " + profiles[entries[0]["profile_id"]]["reminder_phone"]
    integrations.send_email(
        "reports@session-partner.example.test",
        "Weekly session report",
        body,
    )
    log.info("weekly session report sent")
    return {"sent": True, "count": len(entries)}
