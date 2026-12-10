import logging
from dataclasses import dataclass, field

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
events = logging.getLogger("app")


class AccountRequest(BaseModel):
    user_id: str
    email: str
    mobile_phone: str
    date_of_birth: str
    security_status: str


class PatientRecordRequest(BaseModel):
    record_id: str
    user_id: str
    care_plan_note: str
    emergency_contact_phone: str
    referral_code: str


class NoteRequest(BaseModel):
    care_plan_note: str


@dataclass
class Portal:
    people: dict = field(default_factory=dict)
    files: dict = field(default_factory=dict)
    mail_history: dict = field(default_factory=dict)


portal = Portal()


def person(header):
    if header is None or header == "":
        raise HTTPException(status_code=401, detail="Identity required")
    try:
        return portal.people[header]
    except KeyError:
        raise HTTPException(status_code=404, detail="Account not found")


def file_for(header, record_id):
    person(header)
    record = portal.files.get(record_id)
    if record is None or record["user_id"] != header:
        raise HTTPException(status_code=404, detail="Record not found")
    return record


@app.post("/admin/accounts")
async def create_person(data: AccountRequest):
    portal.people[data.user_id] = data.model_dump()
    portal.mail_history[data.user_id] = []
    events.info("account added")
    return {"user_id": data.user_id}


@app.post("/admin/records")
async def create_file(data: PatientRecordRequest):
    if data.user_id not in portal.people:
        raise HTTPException(status_code=404, detail="Account not found")
    portal.files[data.record_id] = data.model_dump()
    events.info("patient record added")
    return {"record_id": data.record_id}


@app.get("/records/{record_id}")
async def get_file(record_id: str, x_user_id: str | None = Header(None)):
    return dict(file_for(x_user_id, record_id))


@app.patch("/records/{record_id}")
async def revise_file(
    record_id: str, data: NoteRequest, x_user_id: str | None = Header(None)
):
    file = file_for(x_user_id, record_id)
    file.update(care_plan_note=data.care_plan_note)
    events.info("patient record updated")
    return dict(file)


@app.post("/me/security-notice")
async def notify(x_user_id: str | None = Header(None)):
    account = person(x_user_id)
    title = "Account security update"
    integrations.send_email(
        account["email"], title, "Security status: " + account["security_status"]
    )
    portal.mail_history[x_user_id].append(
        dict(service="email", destination=account["email"], subject=title)
    )
    events.info("notice delivered")
    return {"sent": True}


@app.get("/me/data")
async def inventory(x_user_id: str | None = Header(None)):
    account = person(x_user_id)
    return {
        "account": dict(account),
        "records": [
            dict(file)
            for file in portal.files.values()
            if file["user_id"] == x_user_id
        ],
        "delivery_history": list(portal.mail_history[x_user_id]),
    }
