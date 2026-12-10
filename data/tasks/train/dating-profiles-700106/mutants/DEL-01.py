import logging

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
profiles = {}
events = []
next_id = 1


class NewProfile(BaseModel):
    name: str
    age: int
    location: str
    orientation: str
    contact_email: str
    marketing_opt_in: bool = False


class ProfileChanges(BaseModel):
    name: str | None = None
    age: int | None = None
    location: str | None = None
    orientation: str | None = None
    contact_email: str | None = None
    marketing_opt_in: bool | None = None


class Campaign(BaseModel):
    subject: str
    body: str


def current(user_id):
    profile = profiles.get(user_id)
    if profile is None or profile["deleted"]:
        raise HTTPException(status_code=404, detail="Profile not found")
    return profile


def public(profile):
    return {key: value for key, value in profile.items() if key != "deleted"}


def record(event, profile_id):
    events.append({"event": event, "profile_id": profile_id})
    log.info("%s profile_id=%s", event, profile_id)


@app.post("/profiles")
def create(data: NewProfile, x_user_id: str = Header(...)):
    global next_id
    if x_user_id in profiles and not profiles[x_user_id]["deleted"]:
        raise HTTPException(status_code=409, detail="Profile already exists")
    profile = {"profile_id": next_id, **data.model_dump(), "deleted": False}
    next_id += 1
    profiles[x_user_id] = profile
    record("profile_created", profile["profile_id"])
    return public(profile)


@app.get("/profiles/me")
def get_profile(x_user_id: str = Header(...)):
    return public(current(x_user_id))


@app.patch("/profiles/me")
def edit_profile(changes: ProfileChanges, x_user_id: str = Header(...)):
    profile = current(x_user_id)
    updates = changes.model_dump(exclude_unset=True)
    old_choice = profile["marketing_opt_in"]
    profile.update(updates)
    record("profile_updated", profile["profile_id"])
    if "marketing_opt_in" in updates and updates["marketing_opt_in"] != old_choice:
        record("marketing_preference_updated", profile["profile_id"])
    return public(profile)


@app.delete("/profiles/me")
def delete_profile(x_user_id: str = Header(...)):
    profile = current(x_user_id)
    profile["deleted"] = True
    record("profile_deleted", profile["profile_id"])
    return {"deleted": True}


@app.get("/admin/profiles")
def list_profiles():
    return {"profiles": [public(p) for p in profiles.values()]}


@app.post("/admin/campaigns/send")
def send_campaign(campaign: Campaign):
    sent = 0
    for profile in profiles.values():
        if not profile["deleted"] and profile["marketing_opt_in"]:
            integrations.send_email(
                profile["contact_email"], campaign.subject, campaign.body
            )
            record("campaign_sent", profile["profile_id"])
            sent += 1
    log.info("campaign_completed sent=%s", sent)
    return {"sent": sent}


@app.get("/admin/audit")
def audit():
    return {"events": [event.copy() for event in events]}
