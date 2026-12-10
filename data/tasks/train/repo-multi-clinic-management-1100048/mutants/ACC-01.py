import itertools
import logging
import secrets

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
logger = logging.getLogger("app")
numbers = itertools.count(1)
clinics = {}
staff = {}
invitations = {}


class ClinicInput(BaseModel):
    clinic_name: str


class StaffInput(BaseModel):
    user_id: str
    clinic_id: str
    role: str


class InvitationInput(BaseModel):
    clinic_id: str
    invitee_email: str
    invitee_name: str
    invitee_phone: str
    staff_role: str
    welcome_note: str


class Revision(BaseModel):
    staff_role: str
    welcome_note: str


def caller(user_id):
    if not user_id:
        raise HTTPException(401, "Missing caller")
    return user_id


def owned(invitation_id, user_id):
    record = invitations.get(invitation_id)
    if record is None or record["creator"] != caller(user_id):
        raise HTTPException(404, "Invitation not found")
    return record


def send(record):
    integrations.send_email(
        record["invitee_email"],
        "Clinic staff invitation",
        record["invitation_link"] + "\n" + record["welcome_note"],
    )


@app.post("/admin/clinics")
def add_clinic(body: ClinicInput):
    clinic_id = str(next(numbers))
    clinics[clinic_id] = body.clinic_name
    logger.info("clinic created %s", clinic_id)
    return {"clinic_id": clinic_id}


@app.post("/admin/staff")
def add_staff(body: StaffInput):
    if body.clinic_id not in clinics or body.role not in ("coordinator", "assistant"):
        raise HTTPException(400, "Invalid staff setup")
    staff[(body.user_id, body.clinic_id)] = body.role
    logger.info("staff assigned to clinic %s", body.clinic_id)
    return body.model_dump()


@app.post("/invitations")
def create(body: InvitationInput, x_user_id: str | None = Header(default=None)):
    user = caller(x_user_id)
    if staff.get((user, body.clinic_id)) != "coordinator":
        raise HTTPException(403, "Not permitted")
    invitation_id = str(next(numbers))
    record = {
        **body.model_dump(),
        "invitation_id": invitation_id,
        "creator": user,
        "status": "pending",
        "invitation_link": "https://clinics.example.test/join/" + secrets.token_urlsafe(20),
    }
    invitations[invitation_id] = record
    send(record)
    logger.info("invitation created %s", invitation_id)
    return {k: record[k] for k in ("invitation_id", "status", "invitation_link")}


@app.get("/invitations")
def list_invitations(clinic_id: str, x_user_id: str | None = Header(default=None)):
    user = caller(x_user_id)
    if (user, clinic_id) not in staff:
        raise HTTPException(403, "Not permitted")
    items = [
        {k: record[k] for k in ("invitation_id", "invitee_email", "staff_role", "status")}
        for record in invitations.values()
        if record["creator"] == user and record["clinic_id"] == clinic_id
    ]
    logger.info("invitations listed for clinic %s", clinic_id)
    return {"invitations": items}


@app.get("/invitations/{invitation_id}")
def detail(invitation_id: str, x_user_id: str | None = Header(default=None)):
    caller(x_user_id)
    record = invitations.get(invitation_id)
    if record is None:
        raise HTTPException(404, "Invitation not found")
    logger.info("invitation viewed %s", invitation_id)
    return {
        k: record[k]
        for k in ("invitation_id", "clinic_id", "invitee_email", "staff_role",
                  "status", "invitation_link")
    }


@app.patch("/invitations/{invitation_id}")
def revise(invitation_id: str, body: Revision, x_user_id: str | None = Header(default=None)):
    record = owned(invitation_id, x_user_id)
    record["staff_role"] = body.staff_role
    record["welcome_note"] = body.welcome_note
    logger.info("invitation revised %s", invitation_id)
    return {k: record[k] for k in ("invitation_id", "staff_role", "status")}


@app.post("/invitations/{invitation_id}/resend")
def resend(invitation_id: str, x_user_id: str | None = Header(default=None)):
    record = owned(invitation_id, x_user_id)
    send(record)
    logger.info("invitation resent %s", invitation_id)
    return {k: record[k] for k in ("invitation_id", "status")}
