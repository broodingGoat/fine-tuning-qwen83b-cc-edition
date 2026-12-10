import logging

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
app.state.permits = {}
app.state.next_id = 1
log = logging.getLogger("app")


class NewPermit(BaseModel):
    owner_id: str
    resident_name: str
    plate_number: str
    street_address: str


class EditPermit(BaseModel):
    plate_number: str
    street_address: str


class Viewer(BaseModel):
    viewer_id: str


class Choice(BaseModel):
    opted_in: bool


def permit_for(permit_id, user, viewer=False):
    permit = app.state.permits.get(permit_id)
    if not user or permit is None:
        raise HTTPException(404, "Permit unavailable")
    if permit["owner_id"] != user and not (viewer and user in permit["viewers"]):
        raise HTTPException(404, "Permit unavailable")
    return permit


def details(permit):
    return {
        "id": permit["id"],
        "resident_name": permit["resident_name"],
        "plate_number": permit["plate_number"],
        "street_address": permit["street_address"],
    }


def sharing(permit):
    return {"id": permit["id"], "viewer_ids": sorted(permit["viewers"])}


def choice(permit):
    return {"id": permit["id"], "opted_in": permit["opted_in"] is True}


@app.post("/admin/permits")
def add_permit(data: NewPermit):
    number = app.state.next_id
    app.state.next_id += 1
    permit = {
        "id": number,
        **data.model_dump(),
        "viewers": set(),
        "opted_in": None,
    }
    app.state.permits[number] = permit
    log.info("permit_created")
    return {
        key: permit[key]
        for key in ("id", "owner_id", "resident_name", "plate_number", "street_address")
    }


@app.get("/permits/{permit_id}")
def get_permit(permit_id: int, x_user_id: str | None = Header(default=None)):
    return details(permit_for(permit_id, x_user_id, viewer=True))


@app.put("/permits/{permit_id}")
def edit_permit(
    permit_id: int, data: EditPermit, x_user_id: str | None = Header(default=None)
):
    permit = permit_for(permit_id, x_user_id)
    permit.update(data.model_dump())
    log.info("permit_updated")
    return details(permit)


@app.get("/permits/{permit_id}/sharing")
def get_sharing(permit_id: int, x_user_id: str | None = Header(default=None)):
    # The sharing screen checks for a signed-in resident but overlooks ownership.
    permit = app.state.permits.get(permit_id)
    if not x_user_id or permit is None:
        raise HTTPException(404, "Permit unavailable")
    return sharing(permit)


@app.post("/permits/{permit_id}/sharing")
def add_viewer(
    permit_id: int, data: Viewer, x_user_id: str | None = Header(default=None)
):
    permit = permit_for(permit_id, x_user_id)
    permit["viewers"].add(data.viewer_id)
    log.info("viewer_added")
    return sharing(permit)


@app.delete("/permits/{permit_id}/sharing/{viewer_id}")
def remove_viewer(
    permit_id: int, viewer_id: str, x_user_id: str | None = Header(default=None)
):
    permit = permit_for(permit_id, x_user_id)
    permit["viewers"].discard(viewer_id)
    log.info("viewer_removed")
    return sharing(permit)


@app.get("/permits/{permit_id}/offer-choice")
def get_choice(permit_id: int, x_user_id: str | None = Header(default=None)):
    return choice(permit_for(permit_id, x_user_id))


@app.put("/permits/{permit_id}/offer-choice")
def set_choice(
    permit_id: int, data: Choice, x_user_id: str | None = Header(default=None)
):
    permit = permit_for(permit_id, x_user_id)
    permit["opted_in"] = data.opted_in
    log.info("offer_choice_changed")
    return choice(permit)


@app.post("/permits/{permit_id}/offers")
def submit_offer(permit_id: int, x_user_id: str | None = Header(default=None)):
    permit = permit_for(permit_id, x_user_id)
    sent = permit["opted_in"] is True
    if sent:
        integrations.share_with_partner(
            "parking_deals",
            {
                key: permit[key]
                for key in ("resident_name", "plate_number", "street_address")
            },
        )
    log.info("offer_requested")
    return {"id": permit_id, "shared": sent}
