import itertools
import logging
from dataclasses import dataclass
from typing import Literal

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")
sequence = itertools.count(1)
applications = {}


@dataclass
class Entry:
    owner: str
    applicant_name: str
    date_of_birth: str
    street_address: str
    city: str
    postal_code: str
    contact_phone: str
    identity_document_number: str
    status: str = "pending"
    identity_check_result: str = "pending"
    reviewer_note: str = ""


class NewApplication(BaseModel):
    applicant_name: str
    date_of_birth: str
    street_address: str
    city: str
    postal_code: str
    contact_phone: str
    identity_document_number: str


class NewAddress(BaseModel):
    street_address: str
    city: str
    postal_code: str


class CheckDecision(BaseModel):
    identity_check_result: Literal["passed", "needs_review"]
    reviewer_note: str


def find(number):
    entry = applications.get(number)
    if entry is None:
        raise HTTPException(status_code=404, detail="Application not found")
    return entry


def applicant_entry(number, user):
    entry = find(number)
    if entry.owner != user:
        raise HTTPException(status_code=404, detail="Application not found")
    return entry


@app.post("/applications")
def open_application(data: NewApplication, x_user_id: str = Header(alias="X-User-Id")):
    number = next(sequence)
    applications[number] = Entry(owner=x_user_id, **data.dict())
    logger.info("opened application %d", number)
    integrations.send_sms(data.contact_phone, "Application %d received." % number)
    integrations.track("application_started", {"application_id": number})
    return dict(id=number, status="pending")


@app.get("/applications/{id}")
def progress(id: int, x_user_id: str = Header(alias="X-User-Id")):
    entry = applicant_entry(id, x_user_id)
    return dict(id=id, applicant_name=entry.applicant_name, city=entry.city, status=entry.status)


@app.patch("/applications/{id}/address")
def move(id: int, data: NewAddress, x_user_id: str = Header(alias="X-User-Id")):
    entry = applicant_entry(id, x_user_id)
    entry.street_address, entry.city, entry.postal_code = (
        data.street_address,
        data.city,
        data.postal_code,
    )
    logger.info("updated address for application %d", id)
    return dict(id=id, city=entry.city)


@app.get("/applications/{id}/identity-check")
def check_progress(id: int, x_user_id: str = Header(alias="X-User-Id")):
    entry = applicant_entry(id, x_user_id)
    return dict(id=id, identity_check_result=entry.identity_check_result)


@app.post("/admin/applications/{id}/identity-check")
def decide(id: int, data: CheckDecision):
    entry = find(id)
    entry.identity_check_result = data.identity_check_result
    entry.reviewer_note = data.reviewer_note
    entry.status = "reviewed"
    logger.info("reviewed application %d", id)
    return dict(id=id, identity_check_result=entry.identity_check_result)
