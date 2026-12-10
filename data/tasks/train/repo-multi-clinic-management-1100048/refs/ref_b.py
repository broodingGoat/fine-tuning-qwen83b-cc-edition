import logging
from dataclasses import dataclass
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
log = logging.getLogger("app")
sites = {}
assignments = {}
outbox = {}


class Clinic(BaseModel):
    clinic_name: str


class Staff(BaseModel):
    user_id: str
    clinic_id: str
    role: str


class NewInvitation(BaseModel):
    clinic_id: str
    invitee_email: str
    invitee_name: str
    invitee_phone: str
    staff_role: str
    welcome_note: str


class EditInvitation(BaseModel):
    staff_role: str
    welcome_note: str


@dataclass
class Invite:
    invitation_id: str
    clinic_id: str
    creator: str
    invitee_email: str
    invitee_name: str
    invitee_phone: str
    staff_role: str
    welcome_note: str
    invitation_link: str
    status: str = "pending"

    def fields(self, *names):
        return {name: getattr(self, name) for name in names}


def identity(header):
    if header is None or not header.strip():
        raise HTTPException(status_code=401, detail="Missing caller")
    return header


def get_owned(key, header):
    user = identity(header)
    invitation = outbox.get(key)
    if invitation is None or invitation.creator != user:
        raise HTTPException(status_code=404, detail="Invitation not found")
    return invitation


def deliver(invitation):
    integrations.send_email(
        to=invitation.invitee_email,
        subject="Clinic staff invitation",
        body=f"{invitation.invitation_link}\n{invitation.welcome_note}",
    )


@app.post("/admin/clinics")
def register_clinic(request: Clinic):
    key = uuid4().hex
    sites[key] = request.clinic_name
    log.info("clinic registered")
    return {"clinic_id": key}


@app.post("/admin/staff")
def register_staff(request: Staff):
    if request.clinic_id not in sites or request.role not in {"coordinator", "assistant"}:
        raise HTTPException(400, "Invalid staff setup")
    assignments[(request.user_id, request.clinic_id)] = request.role
    log.info("staff registration completed")
    return {
        "user_id": request.user_id,
        "clinic_id": request.clinic_id,
        "role": request.role,
    }


@app.post("/invitations")
def compose(request: NewInvitation, x_user_id: str | None = Header(default=None)):
    user = identity(x_user_id)
    if assignments.get((user, request.clinic_id)) != "coordinator":
        raise HTTPException(403, "Not permitted")
    key = uuid4().hex
    invite = Invite(
        invitation_id=key,
        clinic_id=request.clinic_id,
        creator=user,
        invitee_email=request.invitee_email,
        invitee_name=request.invitee_name,
        invitee_phone=request.invitee_phone,
        staff_role=request.staff_role,
        welcome_note=request.welcome_note,
        invitation_link=f"https://clinics.example.test/join/{uuid4().hex}",
    )
    outbox[key] = invite
    deliver(invite)
    log.info("invitation composed %s", key)
    return invite.fields("invitation_id", "status", "invitation_link")


@app.get("/invitations")
def browse(clinic_id: str, x_user_id: str | None = Header(default=None)):
    user = identity(x_user_id)
    if (user, clinic_id) not in assignments:
        raise HTTPException(403, "Not permitted")
    result = [
        invite.fields("invitation_id", "invitee_email", "staff_role", "status")
        for invite in outbox.values()
        if invite.creator == user and invite.clinic_id == clinic_id
    ]
    log.info("invitation list opened")
    return {"invitations": result}


@app.get("/invitations/{invitation_id}")
def open_invitation(invitation_id: str, x_user_id: str | None = Header(default=None)):
    invite = get_owned(invitation_id, x_user_id)
    log.info("invitation opened %s", invitation_id)
    return invite.fields(
        "invitation_id", "clinic_id", "invitee_email",
        "staff_role", "status", "invitation_link",
    )


@app.patch("/invitations/{invitation_id}")
def edit(
    invitation_id: str,
    request: EditInvitation,
    x_user_id: str | None = Header(default=None),
):
    invite = get_owned(invitation_id, x_user_id)
    invite.staff_role = request.staff_role
    invite.welcome_note = request.welcome_note
    log.info("invitation edited %s", invitation_id)
    return invite.fields("invitation_id", "staff_role", "status")


@app.post("/invitations/{invitation_id}/resend")
def redeliver(invitation_id: str, x_user_id: str | None = Header(default=None)):
    invite = get_owned(invitation_id, x_user_id)
    deliver(invite)
    log.info("invitation delivery repeated %s", invitation_id)
    return invite.fields("invitation_id", "status")
