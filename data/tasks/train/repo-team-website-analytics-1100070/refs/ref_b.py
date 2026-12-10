import logging
from dataclasses import dataclass

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")


@dataclass
class Membership:
    membership_id: int
    user_id: str
    team_name: str
    username: str
    role: str
    contact_email: str
    invitation_code: str


records: list[Membership] = []


class Creation(BaseModel):
    membership_id: int
    user_id: str
    team_name: str
    username: str
    role: str
    contact_email: str
    invitation_code: str


class Rename(BaseModel):
    username: str


def find(membership_id: int):
    return next((item for item in records if item.membership_id == membership_id), None)


def member_record(membership_id: int, caller: str | None):
    if caller is None or caller == "":
        raise HTTPException(401, "Sign in required")
    record = find(membership_id)
    if record is None or record.user_id != caller:
        raise HTTPException(404, "Membership not found")
    return record


def card_payload(record: Membership):
    return {
        "membership_id": record.membership_id,
        "team_name": record.team_name,
        "username": record.username,
        "role": record.role,
    }


@app.post("/admin/memberships")
def create(payload: Creation):
    if find(payload.membership_id) is not None:
        raise HTTPException(409, "Membership already exists")
    records.append(Membership(**payload.model_dump()))
    log.info("created membership")
    return {"membership_id": payload.membership_id}


@app.get("/memberships/{membership_id}")
def show(membership_id: int, x_user_id: str | None = Header(default=None)):
    record = member_record(membership_id, x_user_id)
    log.info("opened membership card")
    return card_payload(record)


@app.patch("/memberships/{membership_id}")
def rename(
    membership_id: int,
    payload: Rename,
    x_user_id: str | None = Header(default=None),
):
    record = member_record(membership_id, x_user_id)
    record.username = payload.username
    log.info("changed membership username")
    return card_payload(record)


@app.get("/memberships/{membership_id}/invite")
def invite(membership_id: int, x_user_id: str | None = Header(default=None)):
    record = member_record(membership_id, x_user_id)
    log.info("opened invite panel")
    return {
        "membership_id": record.membership_id,
        "team_name": record.team_name,
        "invitation_code": record.invitation_code,
    }
