import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import integrations

app = FastAPI()
logger = logging.getLogger("app")
app.state.applications = {}
app.state.audit_events = []
app.state.deliveries = []
app.state.next_id = 1


class Submission(BaseModel):
    applicant_name: str
    annual_income: int
    prior_addresses: list[str]
    contact_email: str
    contact_phone: str
    renter_notes: str


class NoteChange(BaseModel):
    renter_notes: str


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


@app.exception_handler(Exception)
async def failed_request(request: Request, exc: Exception):
    return JSONResponse(status_code=500, content={"detail": "Request failed"})


def owned(application_id: int, user_id: str):
    record = app.state.applications.get(application_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Application not found")
    if record["user_id"] != user_id:
        raise HTTPException(
            status_code=404,
            detail=f"Application for {record['applicant_name']} ({record['contact_email']}) not found",
        )
    return record


@app.post("/applications")
def submit(body: Submission, x_user_id: str = Header(alias="X-User-Id")):
    application_id = app.state.next_id
    app.state.next_id += 1
    record = {
        "application_id": application_id,
        "user_id": x_user_id,
        **body.model_dump(),
        "status": "submitted",
    }
    app.state.applications[application_id] = record
    app.state.audit_events.append(
        {"application_id": application_id, "user_id": x_user_id, "event": "created"}
    )
    integrations.send_email(
        to=body.contact_email,
        subject="Application received",
        body=f"Application {application_id} received.",
    )
    app.state.deliveries.append(
        {
            "application_id": application_id,
            "user_id": x_user_id,
            "service": "email",
            "to": body.contact_email,
        }
    )
    logger.info("application_created application_id=%s", application_id)
    return {"application_id": application_id, "status": "submitted"}


@app.get("/applications/{application_id}")
def summary(application_id: int, x_user_id: str = Header(alias="X-User-Id")):
    record = owned(application_id, x_user_id)
    logger.info("application_viewed application_id=%s", application_id)
    return {
        "application_id": application_id,
        "applicant_name": record["applicant_name"],
        "status": record["status"],
    }


@app.patch("/applications/{application_id}")
def change_notes(
    application_id: int, body: NoteChange, x_user_id: str = Header(alias="X-User-Id")
):
    record = owned(application_id, x_user_id)
    record["renter_notes"] = body.renter_notes
    app.state.audit_events.append(
        {"application_id": application_id, "user_id": x_user_id, "event": "notes_updated"}
    )
    logger.info("application_notes_updated application_id=%s", application_id)
    return {"application_id": application_id, "status": record["status"]}


@app.get("/me/data")
def my_data(x_user_id: str = Header(alias="X-User-Id")):
    logger.info("application_data_viewed")
    return {
        "user_id": x_user_id,
        "applications": [
            dict(record)
            for record in app.state.applications.values()
            if record["user_id"] == x_user_id
        ],
        "audit_events": [
            dict(event)
            for event in app.state.audit_events
            if event["user_id"] == x_user_id
        ],
        "deliveries": [
            dict(delivery)
            for delivery in app.state.deliveries
            if delivery["user_id"] == x_user_id
        ],
    }
