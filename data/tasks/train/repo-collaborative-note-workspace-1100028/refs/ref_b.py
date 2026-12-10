import logging
from dataclasses import dataclass

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
events = logging.getLogger("app")


class Person(BaseModel):
    id: str
    display_name: str
    email: str
    mobile_phone: str


class Place(BaseModel):
    user_id: str
    workspace_id: str
    role: str


class InitialState(BaseModel):
    members: list[Person]
    memberships: list[Place]


class InviteRequest(BaseModel):
    invitee_email: str
    message: str


class EditRequest(BaseModel):
    message: str


@dataclass
class Draft:
    id: int
    workspace_id: str
    invitee_email: str
    invitee_id: str
    message: str
    status: str = "draft"

    def response(self):
        return {
            "id": self.id,
            "workspace_id": self.workspace_id,
            "invitee_email": self.invitee_email,
            "message": self.message,
            "status": self.status,
        }


class Store:
    def __init__(self):
        self.reset()

    def reset(self):
        self.people = {}
        self.roles = {}
        self.drafts = {}
        self.number = 0

    def can_manage(self, user, workspace):
        return self.roles.get((user, workspace)) in {"owner", "admin"}

    def managed_draft(self, number, user):
        draft = self.drafts.get(number)
        if not draft or not self.can_manage(user, draft.workspace_id):
            raise HTTPException(404, "Invitation unavailable")
        return draft


store = Store()


@app.post("/admin/seed")
def seed(state: InitialState):
    store.reset()
    store.people = {person.id: person for person in state.members}
    store.roles = {
        (entry.user_id, entry.workspace_id): entry.role
        for entry in state.memberships
    }
    events.info("workspace seed loaded")
    return {"members": len(state.members), "memberships": len(state.memberships)}


@app.post("/workspaces/{workspace_id}/invitations")
def create(
    workspace_id: str, payload: InviteRequest, x_user_id: str | None = Header(None)
):
    if not store.can_manage(x_user_id, workspace_id):
        raise HTTPException(404, "Workspace unavailable")
    found = next(
        (p for p in store.people.values() if p.email == payload.invitee_email),
        None,
    )
    if found is None or (found.id, workspace_id) in store.roles:
        raise HTTPException(400, "Unable to create invitation")
    store.number += 1
    draft = Draft(
        store.number, workspace_id, payload.invitee_email, found.id, payload.message
    )
    store.drafts[draft.id] = draft
    events.info("invitation created id=%s", draft.id)
    return draft.response()


@app.get("/invitations/{invitation_id}")
def read(invitation_id: int, x_user_id: str | None = Header(None)):
    return store.managed_draft(invitation_id, x_user_id).response()


@app.patch("/invitations/{invitation_id}")
def revise(
    invitation_id: int, payload: EditRequest, x_user_id: str | None = Header(None)
):
    draft = store.managed_draft(invitation_id, x_user_id)
    if draft.status != "draft":
        raise HTTPException(409, "Unable to edit invitation")
    draft.message = payload.message
    events.info("invitation edited id=%s", draft.id)
    return draft.response()


@app.post("/invitations/{invitation_id}/accept")
def accept(invitation_id: int, x_user_id: str | None = Header(None)):
    draft = store.drafts.get(invitation_id)
    if draft is None or draft.invitee_id != x_user_id:
        raise HTTPException(404, "Invitation unavailable")
    if draft.status != "draft" or (x_user_id, draft.workspace_id) in store.roles:
        raise HTTPException(409, "Unable to accept invitation")
    store.roles[(x_user_id, draft.workspace_id)] = "member"
    draft.status = "accepted"
    events.info("invitation accepted id=%s", draft.id)
    return {"workspace_id": draft.workspace_id, "user_id": x_user_id, "role": "member"}
