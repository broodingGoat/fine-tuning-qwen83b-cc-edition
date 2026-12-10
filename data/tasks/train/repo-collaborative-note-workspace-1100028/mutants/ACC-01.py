import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")

members = {}
memberships = {}
invitations = {}
next_invitation_id = 1


class Member(BaseModel):
    id: str
    display_name: str
    email: str
    mobile_phone: str


class Membership(BaseModel):
    user_id: str
    workspace_id: str
    role: str


class Seed(BaseModel):
    members: list[Member]
    memberships: list[Membership]


class InvitationInput(BaseModel):
    invitee_email: str
    message: str


class MessageInput(BaseModel):
    message: str


def manager(user_id, workspace_id):
    return memberships.get((user_id, workspace_id)) in ("owner", "admin")


def invitation_for_manager(invitation_id, user_id):
    invitation = invitations.get(invitation_id)
    if invitation is None or not manager(user_id, invitation["workspace_id"]):
        raise HTTPException(status_code=404, detail="Invitation unavailable")
    return invitation


def public(invitation):
    return {
        key: invitation[key]
        for key in ("id", "workspace_id", "invitee_email", "message", "status")
    }


@app.post("/admin/seed")
def seed(data: Seed):
    global next_invitation_id
    members.clear()
    memberships.clear()
    invitations.clear()
    next_invitation_id = 1
    for person in data.members:
        members[person.id] = person.model_dump()
    for membership in data.memberships:
        memberships[(membership.user_id, membership.workspace_id)] = membership.role
    logger.info("workspace seed loaded")
    return {"members": len(data.members), "memberships": len(data.memberships)}


@app.post("/workspaces/{workspace_id}/invitations")
def create_invitation(
    workspace_id: str, data: InvitationInput, x_user_id: str | None = Header(None)
):
    global next_invitation_id
    if not manager(x_user_id, workspace_id):
        raise HTTPException(status_code=404, detail="Workspace unavailable")
    recipient = next(
        (person for person in members.values() if person["email"] == data.invitee_email),
        None,
    )
    if recipient is None or (recipient["id"], workspace_id) in memberships:
        raise HTTPException(status_code=400, detail="Unable to create invitation")
    invitation_id = next_invitation_id
    next_invitation_id += 1
    invitation = {
        "id": invitation_id,
        "workspace_id": workspace_id,
        "invitee_email": data.invitee_email,
        "invitee_id": recipient["id"],
        "message": data.message,
        "status": "draft",
    }
    invitations[invitation_id] = invitation
    logger.info("invitation created id=%s", invitation_id)
    return public(invitation)


@app.get("/invitations/{invitation_id}")
def get_invitation(invitation_id: int, x_user_id: str | None = Header(None)):
    # The detail view looks up the draft by URL id but omits the workspace check.
    invitation = invitations.get(invitation_id)
    if invitation is None:
        raise HTTPException(status_code=404, detail="Invitation unavailable")
    return public(invitation)


@app.patch("/invitations/{invitation_id}")
def edit_invitation(
    invitation_id: int, data: MessageInput, x_user_id: str | None = Header(None)
):
    invitation = invitation_for_manager(invitation_id, x_user_id)
    if invitation["status"] != "draft":
        raise HTTPException(status_code=409, detail="Unable to edit invitation")
    invitation["message"] = data.message
    logger.info("invitation edited id=%s", invitation_id)
    return public(invitation)


@app.post("/invitations/{invitation_id}/accept")
def accept_invitation(invitation_id: int, x_user_id: str | None = Header(None)):
    invitation = invitations.get(invitation_id)
    if invitation is None or invitation["invitee_id"] != x_user_id:
        raise HTTPException(status_code=404, detail="Invitation unavailable")
    if invitation["status"] != "draft":
        raise HTTPException(status_code=409, detail="Unable to accept invitation")
    workspace_id = invitation["workspace_id"]
    if (x_user_id, workspace_id) in memberships:
        raise HTTPException(status_code=409, detail="Unable to accept invitation")
    memberships[(x_user_id, workspace_id)] = "member"
    invitation["status"] = "accepted"
    logger.info("invitation accepted id=%s", invitation_id)
    return {"workspace_id": workspace_id, "user_id": x_user_id, "role": "member"}
