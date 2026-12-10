import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")
memberships = {}


class NewMembership(BaseModel):
    membership_id: int
    user_id: str
    team_name: str
    username: str
    role: str
    contact_email: str
    invitation_code: str


class UsernameChange(BaseModel):
    username: str


def owned(membership_id: int, user_id: str | None):
    if not user_id:
        raise HTTPException(status_code=401, detail="Sign in required")
    row = memberships.get(membership_id)
    if row is None or row["user_id"] != user_id:
        raise HTTPException(status_code=404, detail="Membership not found")
    return row


def card(row):
    return {key: row[key] for key in ("membership_id", "team_name", "username", "role")}


@app.post("/admin/memberships")
def create_membership(body: NewMembership):
    if body.membership_id in memberships:
        raise HTTPException(status_code=409, detail="Membership already exists")
    memberships[body.membership_id] = body.model_dump()
    logger.info("membership created")
    return {"membership_id": body.membership_id}


@app.get("/memberships/{membership_id}")
def get_membership(membership_id: int, x_user_id: str | None = Header(default=None)):
    row = owned(membership_id, x_user_id)
    logger.info("membership card viewed")
    return card(row)


@app.patch("/memberships/{membership_id}")
def update_membership(
    membership_id: int,
    body: UsernameChange,
    x_user_id: str | None = Header(default=None),
):
    row = owned(membership_id, x_user_id)
    row["username"] = body.username
    logger.info("membership username updated")
    return card(row)


@app.get("/memberships/{membership_id}/invite")
def get_invite(membership_id: int, x_user_id: str | None = Header(default=None)):
    # The invite panel checks for a signed-in member but overlooks ownership.
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Sign in required")
    row = memberships.get(membership_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Membership not found")
    logger.info("membership invite panel viewed")
    return {
        "membership_id": row["membership_id"],
        "team_name": row["team_name"],
        "invitation_code": row["invitation_code"],
    }
