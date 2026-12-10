import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
app.state.badges = {}
app.state.next_id = 1
log = logging.getLogger("app")


class BadgeInput(BaseModel):
    name: str
    company: str
    dietary_needs: str
    badge_contact_email: str | None = None
    pickup_phone: str | None = None


class BadgePatch(BaseModel):
    name: str | None = None
    company: str | None = None
    dietary_needs: str | None = None
    badge_contact_email: str | None = None
    pickup_phone: str | None = None


def identity(x_user_id: str | None) -> str:
    if not x_user_id:
        raise HTTPException(401, "X-User-Id required")
    return x_user_id


def owned(badge_id: int, user: str) -> dict:
    badge = app.state.badges.get(badge_id)
    if badge is None or badge["owner"] != user:
        raise HTTPException(404, "Badge not found")
    return badge


def full(badge: dict) -> dict:
    return {key: badge[key] for key in (
        "id", "name", "company", "dietary_needs",
        "badge_contact_email", "pickup_phone"
    )}


def print_row(badge: dict) -> dict:
    return {key: badge[key] for key in (
        "id", "name", "company", "dietary_needs"
    )}


@app.post("/badges")
def create(data: BadgeInput, x_user_id: str | None = Header(None)):
    user = identity(x_user_id)
    badge_id = app.state.next_id
    app.state.next_id += 1
    badge = {"id": badge_id, "owner": user, **data.model_dump()}
    app.state.badges[badge_id] = badge
    log.info("badge created")
    return full(badge)


@app.get("/badges")
def list_badges(x_user_id: str | None = Header(None)):
    user = identity(x_user_id)
    log.info("badge list opened")
    return {"badges": [
        full(b) for b in app.state.badges.values() if b["owner"] == user
    ]}


@app.get("/badges/{badge_id}")
def view(badge_id: int, x_user_id: str | None = Header(None)):
    badge = owned(badge_id, identity(x_user_id))
    log.info("badge viewed")
    return full(badge)


@app.patch("/badges/{badge_id}")
def edit(
    badge_id: int, data: BadgePatch, x_user_id: str | None = Header(None)
):
    badge = owned(badge_id, identity(x_user_id))
    badge.update(data.model_dump(exclude_unset=True))
    log.info("badge updated")
    return full(badge)


@app.get("/badges/{badge_id}/preview")
def preview(badge_id: int, x_user_id: str | None = Header(None)):
    identity(x_user_id)
    badge = app.state.badges.get(badge_id)
    if badge is None:
        raise HTTPException(404, "Badge not found")
    log.info("badge preview opened")
    return {key: badge[key] for key in ("id", "name", "company")}


@app.delete("/badges/{badge_id}")
def remove(badge_id: int, x_user_id: str | None = Header(None)):
    owned(badge_id, identity(x_user_id))
    del app.state.badges[badge_id]
    log.info("badge deleted")
    return {"deleted": True}


@app.get("/admin/export")
def export():
    log.info("bulk badge export opened")
    return {"badges": [print_row(b) for b in app.state.badges.values()]}
