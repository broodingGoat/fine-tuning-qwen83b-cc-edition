import itertools
import logging
from typing import Literal

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
records = {}
ids = itertools.count(1)


class ApplicationInput(BaseModel):
    applicant_name: str
    date_of_birth: str
    street_address: str
    city: str
    postal_code: str
    contact_phone: str
    identity_document_number: str


class AddressInput(BaseModel):
    street_address: str
    city: str
    postal_code: str


class ReviewInput(BaseModel):
    identity_check_result: Literal["passed", "needs_review"]
    reviewer_note: str


def owned(application_id, user_id):
    record = records.get(application_id)
    if record is None or record["owner"] != user_id:
        raise HTTPException(404, "Application not found")
    return record


@app.post("/applications")
def start(body: ApplicationInput, x_user_id: str = Header(alias="X-User-Id")):
    application_id = next(ids)
    records[application_id] = {
        **body.dict(),
        "owner": x_user_id,
        "status": "pending",
        "identity_check_result": "pending",
        "reviewer_note": "",
    }
    integrations.send_sms(body.contact_phone, f"Application {application_id} received.")
    integrations.track("application_started", {"application_id": application_id})
    log.info("application started: %s", application_id)
    return {"id": application_id, "status": "pending"}


@app.get("/applications/{id}")
def progress(id: int, x_user_id: str = Header(alias="X-User-Id")):
    record = owned(id, x_user_id)
    return {
        "id": id,
        "applicant_name": record["applicant_name"],
        "city": record["city"],
        "status": record["status"],
    }


@app.patch("/applications/{id}/address")
def address(id: int, body: AddressInput, x_user_id: str = Header(alias="X-User-Id")):
    record = owned(id, x_user_id)
    record.update(body.dict())
    log.info("application address updated: %s", id)
    return {"id": id, "city": record["city"]}


@app.get("/applications/{id}/identity-check")
def check(id: int, x_user_id: str = Header(alias="X-User-Id")):
    record = records.get(id)
    if record is None:
        raise HTTPException(404, "Application not found")
    return {"id": id, "identity_check_result": record["identity_check_result"]}


@app.post("/admin/applications/{id}/identity-check")
def review(id: int, body: ReviewInput):
    record = records.get(id)
    if record is None:
        raise HTTPException(404, "Application not found")
    record["identity_check_result"] = body.identity_check_result
    record["reviewer_note"] = body.reviewer_note
    record["status"] = "reviewed"
    log.info("identity check reviewed: %s", id)
    return {"id": id, "identity_check_result": body.identity_check_result}
